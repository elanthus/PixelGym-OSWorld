"""Only local files, in-memory SQLite, fake clocks and explicit provider envelopes."""

import base64
import http.client
import itertools
import json
import shutil
import sqlite3
import subprocess
from collections import Counter
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from functools import partial

import pytest

from pixelgym.grounding import randomized_routes as routes
from pixelgym.grounding.schema import TARGET_SPECS
from pixelgym.serialization import canonical_json_bytes
from scripts import prepare_randomized_grounding as prep
from scripts import record_randomized_grounding_results as recorded
from scripts import run_randomized_grounding as run


@pytest.fixture(scope="module")
def exp():
    return prep.verify()


@pytest.fixture
def db():
    connection = sqlite3.connect(":memory:")
    run.journal(connection)
    yield connection
    connection.close()


def approved(exp, phase="pilot", receipt=None, lost=0):
    return dict(
        run.ticket(exp, phase, receipt),
        owner="test",
        approved_utc="2026-01-01T00:00:00Z",
        approved=True,
        max_overage_disabled=True,
        max_quota_rejections_to_retry=2,
        max_lost_calls=lost,
    )


def fixture(model, prompt, png):
    return routes.Reply(
        "bad output", {}, Decimal("0.002") if model == routes.GPT else Decimal(0), model
    )


def test_balanced_crossed_design_with_distinct_pilot(exp):
    assert len(exp.requests) == 1800
    assert len(exp.images) == 60
    assert len({r.case for r in exp.requests}) == 300
    first, rest = exp.requests[:72], exp.requests[72:]
    assert not {r.case for r in first} & {r.case for r in rest}
    assert {spec.semantic_id for spec in TARGET_SPECS} == {r.case.split("-")[-1] for r in first}
    cells = Counter((r.screen["family"], r.screen["state"]) for r in first)
    assert len(cells) == 6 and set(cells.values()) == {12}
    pairs = set(itertools.product(routes.MODELS, prep.CONDITIONS))
    for part in (first, rest):
        for pos in range(6):
            counts = Counter((r.model, r.condition) for r in part[pos::6])
            assert set(counts) == pairs and len(set(counts.values())) == 1
    for i in range(0, len(exp.requests), 6):
        block = exp.requests[i : i + 6]
        assert len({r.case for r in block}) == 1
        assert {(r.model, r.condition) for r in block} == pairs
        assert len({r.prompt for r in block}) == 3
        assert len({r.image for r in block if r.condition != "raw_xy"}) == 1
        assert len({r.image for r in block}) == 2


def test_every_frozen_box_and_mark_uses_the_right_parser(exp):
    for r in exp.requests:
        x, y, x1, y1 = r.bbox
        (mark,) = [m for m in r.screen["marks"] if m["bbox"] == r.bbox]
        xy = json.dumps({"x": x, "y": y})
        number = json.dumps({"mark_id": mark["mark_id"]})
        answer, wrong = (number, xy) if r.condition == "mark_id" else (xy, number)
        assert r.score(answer)["correct"]
        assert r.score(wrong)["status"] == "invalid"
        assert not r.score(json.dumps({"x": x1, "y": y1}))["correct"]


def test_version_4_sends_the_same_requests_as_every_earlier_plan(exp):
    new = json.loads(json.dumps(exp.plan))
    assert [entry["version"] for entry in new["supersedes"]] == [
        "grounding-randomized-v1",
        "grounding-randomized-v2",
        "grounding-randomized-v3",
    ]
    expected = {"version", "supersedes", "source_sha256", "cut_off_responses"}
    added = ({"envelope", "lost_calls"}, {"lost_calls"}, set())
    for entry, extra in zip(new["supersedes"], added, strict=True):
        path = prep.ROOT / "artifacts" / entry["version"] / "plan.json"
        old = json.loads(path.read_bytes())
        assert prep.digest(canonical_json_bytes(old)) == entry["plan_sha256"]
        changed = {k for k in old.keys() | new.keys() if old.get(k) != new.get(k)}
        assert changed == expected | extra
        sources = new["source_sha256"]
        assert {k for k in sources if sources[k] != old["source_sha256"][k]} == {
            "pixelgym/grounding/randomized_routes.py",
            "scripts/prepare_randomized_grounding.py",
            "scripts/report_randomized_grounding.py",
            "scripts/run_randomized_grounding.py",
        }


def test_one_surrounding_fence_is_removed_for_both_models_and_every_condition(exp):
    for r in exp.requests[:72]:
        x, y, *_ = r.bbox
        (mark,) = [m for m in r.screen["marks"] if m["bbox"] == r.bbox]
        value = {"mark_id": mark["mark_id"]} if r.condition == "mark_id" else {"x": x, "y": y}
        bare = r.score(json.dumps(value))
        assert bare["correct"] and bare["envelope"] == "none"
        for text in (
            f"```json\n{json.dumps(value, indent=2)}\n```",
            f"```\n{json.dumps(value)}\n```\n",
            f"```json\r\n{json.dumps(value)}\r\n```",
        ):
            assert r.score(text) == dict(bare, envelope="single_fence")


@pytest.mark.parametrize(
    "text",
    [
        "Answer:\n```json\n{answer}\n```",
        "```json\n{answer}\n```\nDone.",
        "```json\n{answer}\n```\n```json\n{answer}\n```",
        "```python\n{answer}\n```",
        "```json\n{answer}",
        "```json {answer} ```",
        "````json\n{answer}\n````",
        "```json\n{answer}\n{answer}\n```",
        "```json\n[{answer}]\n```",
        "```json\n\n```",
        "`{answer}`",
    ],
)
def test_other_wrappers_stay_invalid(exp, text):
    (request, *_) = [r for r in exp.requests if r.condition == "raw_xy"]
    x, y, *_ = request.bbox
    answer = json.dumps({"x": x, "y": y})
    assert request.score(answer)["correct"]
    assert request.score(text.replace("{answer}", answer))["status"] == "invalid"


def test_fence_does_not_relax_the_frozen_parser(exp):
    (request, *_) = [r for r in exp.requests if r.condition == "raw_xy"]
    for body in ('{"x": 1.5, "y": 2}', '{"x": 1, "y": 2, "z": 3}', '{"x": 99999, "y": 2}'):
        result = request.score(f"```json\n{body}\n```")
        assert (result["status"], result["envelope"]) == ("invalid", "single_fence")


def test_freeze_rejects_swapped_png_and_wrong_plan(tmp_path, exp):
    root, frames = tmp_path / "inputs", tmp_path / "frames"
    shutil.copytree(prep.DIRECTORY, root)
    shutil.copytree(prep.FRAMES, frames)
    with pytest.raises(FileExistsError):
        prep.freeze(root)
    a, b, *_ = sorted(frames.glob("*.png"))
    one, two = a.read_bytes(), b.read_bytes()
    a.write_bytes(two)
    b.write_bytes(one)
    with pytest.raises(ValueError, match="plan drift"):
        prep.verify(root, frames)
    a.write_bytes(one)
    b.write_bytes(two)
    plan = root / "plan.json"
    plan.write_text(json.dumps(dict(exp.plan, total_usd_cap="11")))
    with pytest.raises(ValueError, match="plan drift"):
        prep.verify(root, frames)


def _changed_source(tmp_path, monkeypatch, name="pixelgym/grounding/evaluation.py"):
    """Copy the frozen sources to another root and change one of them."""
    for source in prep.SOURCES:
        path = tmp_path / source
        path.parent.mkdir(parents=True, exist_ok=True)
        data = subprocess.run(
            ["git", "show", f"{prep.SOURCE_REVISION}:{source}"],
            cwd=prep.ROOT,
            capture_output=True,
            check=True,
        ).stdout
        path.write_bytes(data)
    monkeypatch.setattr(prep, "ROOT", tmp_path)
    assert prep.verify_live().identity
    (tmp_path / name).write_bytes((tmp_path / name).read_bytes() + b"# later edit\n")


def test_frozen_source_hashes_match_the_recorded_revision(exp):
    prep.verify_source_revision(exp.plan)
    name = prep.SOURCES[0]
    changed = dict(exp.plan, source_sha256=dict(exp.plan["source_sha256"], **{name: "0" * 64}))
    with pytest.raises(ValueError, match="differs from the frozen plan"):
        prep.verify_source_revision(changed)


def test_a_later_source_edit_blocks_sending_but_not_reading(exp, tmp_path, monkeypatch):
    _changed_source(tmp_path, monkeypatch)
    assert prep.verify().identity == exp.identity
    with pytest.raises(ValueError, match="source drift: pixelgym/grounding/evaluation.py"):
        prep.verify_live()


@pytest.mark.parametrize("action", ["ticket", "execute"])
def test_commands_that_lead_to_sending_need_the_frozen_source(
    exp, tmp_path, monkeypatch, capsys, action
):
    _changed_source(tmp_path, monkeypatch)
    monkeypatch.setattr(run, "PRIVATE", tmp_path)
    monkeypatch.setattr(routes, "LiveRoutes", lambda *args: pytest.fail("live"))
    (tmp_path / "pilot-approval.json").write_text(json.dumps(approved(exp)))
    monkeypatch.setattr("sys.argv", ["run", action, "--phase", "pilot"])
    with pytest.raises(ValueError, match="source drift"):
        run.main()
    assert not (tmp_path / "attempts.sqlite").exists()


@pytest.mark.parametrize(
    "sources", [{}, {"extra.py": "0" * 64}, None], ids=["empty", "other", "missing"]
)
def test_a_plan_with_another_source_list_is_rejected(exp, tmp_path, sources):
    plan = dict(exp.plan, source_sha256=sources)
    if sources is None:
        del plan["source_sha256"]
    (tmp_path / "plan.json").write_text(json.dumps(plan))
    with pytest.raises(ValueError, match="plan drift"):
        prep.verify(tmp_path)


def test_offline_rehearsal_never_constructs_live_routes(exp, monkeypatch):
    def blocked(*args, **kwargs):
        pytest.fail("live transport constructed")

    monkeypatch.setattr(routes, "LiveRoutes", blocked)
    report = run.rehearse(exp)
    assert report["model_calls_performed"] == 0
    assert report["offline_fixture_records"] == 1800
    assert exp.plan["maximum_reserved_usd"] == "9.00"


@pytest.mark.parametrize(
    "bad",
    [
        {"approved": False},
        {"approved": 1},
        {"owner": ""},
        {"max_overage_disabled": False},
        {"total_usd_cap": "11"},
        {"plan_sha256": "wrong"},
        {"phase": "full"},
        {"max_quota_rejections_to_retry": True},
        {"allocation": {"calls": 73}},
        {"max_lost_calls": None},
        {"max_lost_calls": True},
        {"max_lost_calls": -1},
        {"max_lost_calls": 72},
    ],
)
def test_no_approval_no_transport(db, exp, bad):
    with pytest.raises(ValueError):
        run.run_phase(exp, db, "pilot", dict(approved(exp), **bad), lambda: pytest.fail("live"))


def test_distinct_approval_receipt_and_no_repeat(db, exp):
    with pytest.raises(ValueError, match="completed pilot"):
        run.run_phase(exp, db, "full", approved(exp, "full"), lambda: fixture)
    result = run.run_phase(exp, db, "pilot", approved(exp), lambda: fixture)
    assert result["completed_total"] == result["attempts_total"] == 72
    assert Decimal(result["charged_usd"]) == Decimal("0.072")
    receipt = result["pilot_receipt_sha256"]
    assert run.run_phase(exp, db, "pilot", approved(exp), lambda: pytest.fail("replay")) == result
    with pytest.raises(ValueError, match="approval"):
        run.run_phase(exp, db, "full", approved(exp, "full", "other"), lambda: fixture)
    full = run.run_phase(exp, db, "full", approved(exp, "full", receipt), lambda: fixture)
    assert full["attempts_total"] == 1800 and full["pilot_receipt_sha256"] == receipt
    assert Decimal(full["charged_usd"]) == Decimal("1.80")


@pytest.mark.parametrize(
    ("start", "due"),
    [
        ("2026-12-14T07:00", "2026-12-14T11:05"),
        ("2026-12-14T11:05", "2026-12-15T11:05"),
        ("2026-03-08T09:59", "2026-03-08T10:05"),
        ("2026-11-01T08:40", "2026-11-01T11:05"),
    ],
)
def test_next_pacific_0305_across_both_dst_changes(start, due):
    assert run.next_restart(
        datetime.fromisoformat(start).replace(tzinfo=UTC)
    ) == datetime.fromisoformat(due).replace(tzinfo=UTC)


def test_quota_pause_survives_process_restart_and_retries_same_request_first(db, exp):
    events = []
    now = datetime(2026, 12, 14, 8, tzinfo=UTC)

    def send(model, prompt, png):
        events.append((model, prompt, png))
        if model == routes.HAIKU and len(events) == 2:
            raise routes.QuotaRejected
        return fixture(model, prompt, png)

    def stop(due):
        assert due == datetime(2026, 12, 14, 11, 5, tzinfo=UTC)
        raise KeyboardInterrupt

    def advance(due):
        nonlocal now
        assert len(events) == 2
        now = due

    with pytest.raises(KeyboardInterrupt):
        run.run_phase(exp, db, "pilot", approved(exp), lambda: send, now=lambda: now, wait=stop)
    assert [r[3] for r in run.history(db, exp.identity)] == ["done", "quota"]
    result = run.run_phase(
        exp, db, "pilot", approved(exp), lambda: send, now=lambda: now, wait=advance
    )
    assert events[1] == events[2] and len(events) == 73
    assert [events[0], *events[2:]] == [
        (r.model, r.prompt, exp.images[r.image]) for r in exp.requests[:72]
    ]
    assert result["completed_total"] == 72 and result["attempts_total"] == 73


def test_network_retries_bounded_even_across_restarts(db, exp):
    now = datetime(2026, 1, 1, tzinfo=UTC)
    delays = []

    def advance(due):
        nonlocal now
        delays.append((due - now).total_seconds())
        now = due

    def fail(*args):
        raise routes.BeforeSend

    for _ in range(2):
        with pytest.raises(ValueError, match="allowance"):
            run.run_phase(
                exp, db, "pilot", approved(exp), lambda: fail, now=lambda: now, wait=advance
            )
    assert delays == [2, 8]
    assert [r[3] for r in run.history(db, exp.identity)] == ["network"] * 3


@pytest.mark.parametrize("fault", [TimeoutError, ConnectionResetError, KeyboardInterrupt])
def test_unknown_dispatch_cannot_be_reissued(db, exp, fault):
    def fail(*args):
        raise fault

    with pytest.raises((RuntimeError, KeyboardInterrupt)):
        run.run_phase(exp, db, "pilot", approved(exp), lambda: fail)
    with pytest.raises(ValueError, match="reconciliation"):
        run.run_phase(exp, db, "pilot", approved(exp), lambda: pytest.fail("replay"))


@pytest.mark.parametrize(
    ("fault", "category"),
    [
        (routes.Unverified("openrouter_http_502"), "openrouter_http_502"),
        (TimeoutError("secret"), "timeout_after_send"),
        (subprocess.TimeoutExpired(["secret"], 180), "timeout_after_send"),
        (ConnectionResetError("secret"), "connection_lost_after_send"),
        (http.client.IncompleteRead(b"secret"), "connection_lost_after_send"),
        (json.JSONDecodeError("secret", "secret", 0), "malformed_json"),
        (KeyError("secret"), "missing_field"),
        (RuntimeError("secret"), "unclassified_RuntimeError"),
    ],
)
def test_failure_keeps_a_category_without_provider_text(db, exp, fault, category):
    def fail(*args):
        raise fault

    with pytest.raises(RuntimeError, match=f"attempt 1 \\({category}\\)") as caught:
        run.run_phase(exp, db, "pilot", approved(exp), lambda: fail)
    assert "secret" not in str(caught.value)
    ((status, record, failure),) = db.execute("SELECT status,record,failure FROM attempts")
    assert (status, record, failure) == ("pending", None, category)
    with pytest.raises(ValueError, match="reconciliation"):
        run.run_phase(exp, db, "pilot", approved(exp), lambda: pytest.fail("replay"))


@pytest.mark.parametrize(
    ("body", "category"),
    [
        ({"error": {"code": 502, "message": "secret"}}, "openrouter_error_502"),
        ({"error": {"code": "secret"}}, "openrouter_error_other"),
        ({"error": "secret"}, "openrouter_error_other"),
        ({"choices": [{"error": {"code": 429, "message": "secret"}}]}, "openrouter_error_429"),
    ],
)
def test_error_inside_a_successful_http_response_is_categorized(body, category):
    with pytest.raises(routes.Unverified) as caught:
        routes.router_reply(body)
    assert str(caught.value) == routes.failure_category(caught.value) == category


def test_model_input_has_only_image_and_prompt(exp):
    for r in exp.requests[:6]:
        png = exp.images[r.image]
        request = routes.payload(r.model, r.prompt, png)
        if r.model == routes.GPT:
            assert request["provider"]["allow_fallbacks"] is False
            assert request["provider"]["only"] == ["openai"]
            (msg,) = request["messages"]
            encoded = msg["content"][0]["image_url"]["url"].split(",", 1)[1]
        else:
            msg = request["message"]
            encoded = msg["content"][0]["source"]["data"]
        assert base64.b64decode(encoded) == png
        assert msg["role"] == "user" and len(msg["content"]) == 2
        assert msg["content"][1] == {"type": "text", "text": r.prompt}
        assert r.case not in json.dumps(request)


def test_only_zero_usage_rejections_qualify_for_automatic_quota_retry():
    events = [
        {
            "type": "rate_limit_event",
            "rate_limit_info": {"status": "rejected", "isUsingOverage": False},
        },
        {"type": "assistant", "error": "rate_limit", "message": {"model": "<synthetic>"}},
        {
            "type": "result",
            "is_error": True,
            "modelUsage": {},
            "total_cost_usd": 0,
            "usage": {"input_tokens": 0, "output_tokens": 0},
        },
    ]

    def parse():
        return routes.cli_reply("\n".join(map(json.dumps, events)), 1)

    with pytest.raises(routes.QuotaRejected):
        parse()
    events[-1]["usage"]["output_tokens"] = 1
    with pytest.raises(ValueError):
        parse()
    events[-1]["usage"]["output_tokens"] = 0
    events[0]["rate_limit_info"]["isUsingOverage"] = True
    with pytest.raises(ValueError, match="overage"):
        parse()


def test_cli_answer_is_not_a_quota_signal():
    text = "usage limit reached"
    events = [
        {"type": "system", "subtype": "init", "tools": [], "mcp_servers": []},
        {
            "type": "assistant",
            "message": {"model": routes.HAIKU, "content": [{"type": "text", "text": text}]},
        },
        {
            "type": "result",
            "is_error": False,
            "subtype": "success",
            "num_turns": 1,
            "result": text,
            "modelUsage": {routes.HAIKU: {}},
            "usage": {"input_tokens": 1064, "output_tokens": 5},
            "total_cost_usd": 0.003,
        },
    ]
    reply = routes.cli_reply("\n".join(map(json.dumps, events)), 0)
    assert reply.text == text and reply.cost == 0 and reply.informational_usd == Decimal("0.003")


def test_provider_cap_route_and_accounting():
    key = {"limit": 10, "limit_remaining": 10, "limit_reset": None}
    routes.check_key(key)
    with pytest.raises(ValueError, match="no spending limit"):
        routes.check_key({"limit": None, "limit_remaining": None, "limit_reset": None})
    for change in ({"limit": 11}, {"limit_remaining": 0}, {"limit_reset": "monthly"}):
        with pytest.raises(ValueError):
            routes.check_key(dict(key, **change))
    response = {
        "model": routes.GPT,
        "provider": "OpenAI",
        "usage": {"cost": 0.001},
        "choices": [{"finish_reason": "stop", "message": {"content": "invalid"}}],
    }
    assert routes.router_reply(response).text == "invalid"
    for change in (
        {"provider": "Azure"},
        {"model": "other"},
        {"usage": {"cost": 0.011}},
        {"usage": {"cost": "NaN"}},
        {"usage": {}},
    ):
        with pytest.raises((KeyError, ValueError)):
            routes.router_reply(dict(response, **change))


def test_paired_report_is_from_complete_stored_rows_only(db, exp):
    from scripts import report_randomized_grounding as reporting

    with pytest.raises(ValueError, match="incomplete"):
        reporting.report(exp, db, "pilot")
    result = run.run_phase(exp, db, "pilot", approved(exp), lambda: fixture)
    report = reporting.report(exp, db, "pilot")
    assert "bad output" not in json.dumps(report)
    assert report["models"][routes.HAIKU]["scores"]["raw_xy"]["invalid"] == 12
    assert report["models"][routes.HAIKU]["scores"]["raw_xy"]["single_fence"] == 0
    assert report["models"][routes.HAIKU]["scores"]["raw_xy"]["lost"] == 0
    assert report["held_usd"] == "0.00" and report["lost_by_failure"] == {}
    assert report["proposal_coverage"] == {"covered": 12, "total": 12}
    run.run_phase(
        exp, db, "full", approved(exp, "full", result["pilot_receipt_sha256"]), lambda: fixture
    )
    all_rows = reporting.report(exp, db, "full")
    assert all_rows["models"][routes.GPT]["paired"]["mark_id_minus_raw_xy"] == {
        "wins": 0,
        "losses": 0,
        "percentage_points": 0.0,
        "range_over_lost_calls": [0.0, 0.0],
        "direction_established_despite_lost_calls": True,
        "seed_clustered_95_percent_interval": [0, 0],
    }
    assert reporting.paired_interval([1] * 300, exp.requests[::6]) == [100, 100]
    assert reporting.report(exp, db, "pilot") == report


def test_pre_send_network_recovery_does_not_consume_a_case(db, exp):
    sent = []
    now = datetime(2026, 1, 1, tzinfo=UTC)

    def send(*args):
        sent.append(args)
        if len(sent) == 1:
            raise routes.BeforeSend
        return fixture(*args)

    def advance(until):
        nonlocal now
        now = until

    result = run.run_phase(
        exp, db, "pilot", approved(exp), lambda: send, now=lambda: now, wait=advance
    )
    assert result["attempts_total"] == 73
    assert sent[0] == sent[1]
    assert Decimal(result["charged_usd"]) == Decimal("0.072")


def test_repeated_quota_rejections_stop_at_approved_bound(db, exp):
    now = datetime(2026, 1, 1, tzinfo=UTC)

    def send(model, prompt, png):
        if model == routes.HAIKU:
            raise routes.QuotaRejected
        return fixture(model, prompt, png)

    def advance(until):
        nonlocal now
        now = until

    with pytest.raises(ValueError, match="allowance"):
        run.run_phase(exp, db, "pilot", approved(exp), lambda: send, now=lambda: now, wait=advance)
    assert [row[3] for row in run.history(db, exp.identity)] == ["done", "quota", "quota", "quota"]


def test_budget_stops_before_dispatch_across_resume(db, exp, monkeypatch):
    monkeypatch.setattr(routes, "CAP", Decimal("0.01"))
    sent = []

    def send(*args):
        sent.append(args)
        return fixture(*args)

    for _ in range(2):
        with pytest.raises(ValueError, match="remaining budget"):
            run.run_phase(exp, db, "pilot", approved(exp), lambda: send)
    assert [model for model, _, _ in sent].count(routes.GPT) == 1


class Clock:
    def __init__(self):
        self.value = datetime(2026, 1, 1, 12, tzinfo=UTC)
        self.waits = []

    def now(self):
        return self.value

    def wait(self, due):
        self.waits.append((due - self.value).total_seconds())
        self.value = due


def losing(indices, exp, sent, fault=TimeoutError):
    """Fail the scheduled requests at these positions. Keep every dispatch for inspection."""
    failing = {
        (exp.requests[i].model, exp.requests[i].prompt, exp.requests[i].image): i for i in indices
    }
    images = {data: name for name, data in exp.images.items()}

    def send(model, prompt, png):
        key = (model, prompt, images[png])
        sent.append(key)
        if key in failing:
            raise fault
        return fixture(model, prompt, png)

    return send


def positions(exp, model, count, start=0):
    return [i for i, r in enumerate(exp.requests) if r.model == model and i >= start][:count]


def execute(exp, db, send, clock, lost=0, phase="pilot", receipt=None):
    return run.run_phase(
        exp,
        db,
        phase,
        approved(exp, phase, receipt, lost),
        lambda: send,
        now=clock.now,
        wait=clock.wait,
    )


def decide(exp, db, clock, phase="pilot", **change):
    clock.value += timedelta(seconds=prep.OWNER_WAIT_SECONDS)
    template = run.decision_template(exp, db, phase)
    signed = dict(template, owner="test", decided_utc=clock.value.isoformat(), outcome="lost")
    return dict(signed, **change)


@pytest.mark.parametrize(
    ("category", "allowed"),
    [
        ("timeout_after_send", True),
        ("connection_lost_after_send", True),
        ("openrouter_http_408", True),
        ("openrouter_http_429", True),
        ("openrouter_http_500", True),
        ("openrouter_error_502", True),
        ("openrouter_http_599", True),
        ("openrouter_http_400", False),
        ("openrouter_http_401", False),
        ("openrouter_http_402", False),
        ("openrouter_http_403", False),
        ("openrouter_http_600", False),
        ("openrouter_http_5020", False),
        ("openrouter_error_other", False),
        ("openrouter_unexpected_route", False),
        ("openrouter_unverified_charge", False),
        ("openrouter_unconfirmed_completion", False),
        ("unverified_cost_or_model", False),
        ("claude_overage_active", False),
        ("claude_unverified_stream", False),
        ("malformed_json", False),
        ("missing_field", False),
        ("unclassified_OSError", False),
        ("a_new_category", False),
    ],
)
def test_only_listed_transport_failures_use_the_allowance(db, exp, category, allowed):
    assert routes.losable(category) is allowed
    clock, sent = Clock(), []
    send = losing([0], exp, sent, routes.Unverified(category))
    if allowed:
        assert execute(exp, db, send, clock, lost=5)["lost_total"] == 1
    else:
        with pytest.raises(RuntimeError, match=category):
            execute(exp, db, send, clock, lost=5)
        assert len(sent) == 1


def test_lost_call_is_kept_held_and_never_sent_again(db, exp):
    clock, sent = Clock(), []
    (gpt,) = positions(exp, routes.GPT, 1)
    (haiku,) = positions(exp, routes.HAIKU, 1)
    send = losing([gpt, haiku], exp, sent)
    result = execute(exp, db, send, clock, lost=2)
    assert len(sent) == len(set(sent)) == 72
    assert (result["completed_total"], result["attempts_total"], result["lost_total"]) == (
        72,
        72,
        2,
    )
    assert clock.waits == [prep.LOST_WAIT_SECONDS] * 2
    # Only the GPT call could have been charged.
    assert Decimal(result["held_usd"]) == routes.RESERVE
    assert Decimal(result["charged_usd"]) == Decimal("0.002") * 35
    rows = db.execute("SELECT status,record,failure FROM attempts WHERE status='pending'")
    assert rows.fetchall() == [("pending", None, "timeout_after_send")] * 2
    again = run.run_phase(
        exp, db, "pilot", approved(exp, lost=2), lambda: pytest.fail("replay"), now=clock.now
    )
    assert again == result


def test_restart_after_a_lost_call_keeps_the_wait_and_moves_on(db, exp):
    clock, sent = Clock(), []

    def stop(due):
        raise KeyboardInterrupt

    send = losing([0], exp, sent)
    with pytest.raises(KeyboardInterrupt):
        run.run_phase(
            exp, db, "pilot", approved(exp, lost=1), lambda: send, now=clock.now, wait=stop
        )
    assert len(sent) == 1
    execute(exp, db, send, clock, lost=1)
    assert clock.waits == [prep.LOST_WAIT_SECONDS]
    assert len(sent) == len(set(sent)) == 72


def test_crash_between_writes_leaves_an_unlabelled_pending_call(db, exp, monkeypatch):
    clock, sent = Clock(), []
    send = losing([0], exp, sent)
    real = run.resolve_lost

    def crash(*args):
        real(*args)
        raise KeyboardInterrupt

    monkeypatch.setattr(run, "resolve_lost", crash)
    with pytest.raises(KeyboardInterrupt):
        execute(exp, db, send, clock, lost=5)
    monkeypatch.setattr(run, "resolve_lost", real)
    assert db.execute("SELECT status,failure FROM attempts").fetchall() == [("pending", None)]
    assert db.execute("SELECT count(*) FROM resolutions").fetchone() == (0,)
    with pytest.raises(ValueError, match="reconciliation"):
        execute(exp, db, send, clock, lost=5)
    assert len(sent) == 1


def test_total_allowance_stops_the_run(db, exp):
    clock, sent = Clock(), []
    gpt = positions(exp, routes.GPT, 9)[::3]
    with pytest.raises(RuntimeError, match="unconfirmed"):
        execute(exp, db, losing(gpt, exp, sent), clock, lost=2)
    assert len(sent) == gpt[2] + 1
    assert db.execute("SELECT count(*) FROM resolutions").fetchone() == (2,)


@pytest.mark.parametrize("model", routes.MODELS)
def test_third_loss_in_a_row_for_one_model_stops_despite_the_other_model(db, exp, model):
    clock, sent = Clock(), []
    down = positions(exp, model, 36)
    with pytest.raises(RuntimeError, match="unconfirmed"):
        execute(exp, db, losing(down, exp, sent), clock, lost=71)
    assert len(sent) == down[2] + 1
    assert {key[0] for key in sent} == set(routes.MODELS)


def test_a_success_resets_the_row_of_losses(db, exp):
    clock, sent = Clock(), []
    gpt = positions(exp, routes.GPT, 5)
    result = execute(exp, db, losing([*gpt[:2], *gpt[3:]], exp, sent), clock, lost=4)
    assert result["lost_total"] == 4


def test_owner_resolves_one_call_beyond_the_allowance(db, exp, tmp_path):
    clock, sent = Clock(), []
    send = losing([0, 5], exp, sent, routes.Unverified("openrouter_http_403"))
    for attempt in (1, 6):
        with pytest.raises(RuntimeError, match=f"attempt {attempt} "):
            execute(exp, db, send, clock)
        # Without a saved decision nothing changes.
        run.apply_saved_decision(exp, db, "pilot", tmp_path)
        with pytest.raises(ValueError, match="reconciliation"):
            execute(exp, db, send, clock)
        decision = decide(exp, db, clock)
        assert decision["attempt"] == attempt and decision["failure"] == "openrouter_http_403"
        run.apply_decision(exp, db, "pilot", decision, now=clock.now)
    result = execute(exp, db, send, clock)
    assert result["lost_total"] == 2 and len(sent) == len(set(sent)) == 72
    assert [row[0] for row in db.execute("SELECT basis FROM resolutions")] == ["owner"] * 2


def test_interrupted_call_can_be_resolved_only_by_the_owner(db, exp):
    clock, sent = Clock(), []
    with pytest.raises(KeyboardInterrupt):
        execute(exp, db, losing([0], exp, sent, KeyboardInterrupt), clock, lost=5)
    with pytest.raises(ValueError, match="reconciliation"):
        execute(exp, db, losing([], exp, sent), clock, lost=5)
    decision = decide(exp, db, clock)
    assert decision["failure"] is None
    run.apply_decision(exp, db, "pilot", decision, now=clock.now)
    assert execute(exp, db, losing([], exp, sent), clock, lost=5)["lost_total"] == 1


@pytest.mark.parametrize(
    "change",
    [
        {"attempt": 2},
        {"plan_sha256": "other"},
        {"pending_sha256": "other"},
        {"phase": "full"},
        {"outcome": "retry"},
        {"outcome": None},
        {"owner": " "},
        {"decided_utc": None},
        {"decided_utc": "2026-01-01T12:00:01+00:00"},  # inside the five-minute wait
        {"decided_utc": "2026-01-02T12:00:00+00:00"},  # in the future
        {"decided_utc": "2026-01-01T05:05:00-07:00"},  # not UTC
        {"note": "extra"},
    ],
)
def test_decision_must_match_the_unresolved_attempt(db, exp, change):
    clock = Clock()
    with pytest.raises(RuntimeError):
        execute(exp, db, losing([0], exp, []), clock)
    with pytest.raises(ValueError):
        run.apply_decision(exp, db, "pilot", decide(exp, db, clock, **change), now=clock.now)
    assert db.execute("SELECT count(*) FROM resolutions").fetchone() == (0,)


def test_altered_attempt_or_stray_resolution_blocks_the_run(db, exp):
    clock = Clock()
    with pytest.raises(RuntimeError):
        execute(exp, db, losing([0], exp, []), clock)
    decision = decide(exp, db, clock)
    db.execute("UPDATE attempts SET failure='edited'")
    with pytest.raises(ValueError, match="does not match"):
        run.apply_decision(exp, db, "pilot", decision, now=clock.now)
    run.apply_decision(exp, db, "pilot", decide(exp, db, clock), now=clock.now)
    assert run.history(db, exp.identity)[0][3] == "lost"
    db.execute("UPDATE attempts SET failure='edited again'")
    with pytest.raises(ValueError, match="resolution does not match"):
        run.history(db, exp.identity)
    db.execute("DELETE FROM attempts")
    with pytest.raises(ValueError, match="without an attempt"):
        run.history(db, exp.identity)


def test_no_decision_is_offered_without_one_unresolved_attempt(db, exp):
    with pytest.raises(ValueError, match="exactly one"):
        run.decision_template(exp, db, "pilot")


def test_owner_wait_is_enforced_and_outlasts_the_claude_timeout():
    template = {"started_utc": "2026-01-01T12:00:00+00:00"}
    start = datetime(2026, 1, 1, 12, tzinfo=UTC)
    with pytest.raises(ValueError, match="in flight"):
        run.check_owner_wait(template, start + timedelta(seconds=299))
    run.check_owner_wait(template, start + timedelta(seconds=300))
    assert prep.OWNER_WAIT_SECONDS > 180


def test_one_runner_or_resolution_at_a_time(tmp_path):
    with (
        run.exclusive(tmp_path),
        pytest.raises(ValueError, match="another runner"),
        run.exclusive(tmp_path),
    ):
        pytest.fail("second lock acquired")
    with run.exclusive(tmp_path):
        pass


def test_held_reservations_count_toward_the_cap_across_restarts(db, exp, monkeypatch):
    clock, sent = Clock(), []
    first, second = positions(exp, routes.GPT, 2)
    monkeypatch.setattr(routes, "CAP", Decimal("0.019"))
    for _ in range(2):
        with pytest.raises(ValueError, match="remaining budget"):
            execute(exp, db, losing([first], exp, sent), clock, lost=1)
    assert len(sent) == second


def test_pilot_receipt_covers_resolutions_and_unlocks_the_full_phase(db, exp):
    clock, sent = Clock(), []
    result = execute(exp, db, losing([0], exp, sent), clock, lost=1)
    receipt = result["pilot_receipt_sha256"]
    full = positions(exp, routes.GPT, 1, start=72)
    done = execute(exp, db, losing(full, exp, sent), clock, 1, "full", receipt)
    # The pilot loss does not use the full-phase allowance.
    assert done["lost_total"] == 2 and done["completed_total"] == 1800
    assert done["pilot_receipt_sha256"] == receipt
    db.execute("UPDATE resolutions SET basis='owner' WHERE attempt=1")
    assert run.pilot_receipt(run.history(db, exp.identity)) != receipt


def test_report_keeps_lost_calls_and_bounds_their_effect(db, exp):
    from scripts import report_randomized_grounding as reporting

    clock, calls = Clock(), iter(exp.requests[:72])
    (lost,) = [
        i
        for i, r in enumerate(exp.requests[:6])
        if (r.model, r.condition) == (routes.GPT, "raw_xy")
    ]

    def send(model, prompt, png):
        request = next(calls)
        if request is exp.requests[lost]:
            raise TimeoutError
        (mark,) = [m for m in request.screen["marks"] if m["bbox"] == request.bbox]
        x, y, *_ = request.bbox
        answer = (
            {"mark_id": mark["mark_id"]} if request.condition == "mark_id" else {"x": x, "y": y}
        )
        return routes.Reply(json.dumps(answer), {}, Decimal(0), model)

    execute(exp, db, send, clock, lost=1)
    report = reporting.report(exp, db, "pilot")
    assert report["attempt_status"] == {"done": 71, "lost": 1}
    assert report["lost_by_failure"] == {"timeout_after_send": 1}
    assert report["held_usd"] == "0.01"
    gpt = report["models"][routes.GPT]
    assert gpt["scores"]["raw_xy"] == {
        "correct": 11,
        "total": 12,
        "invalid": 0,
        "lost": 1,
        "truncated": 0,
        "single_fence": 0,
    }
    paired = gpt["paired"]["marked_xy_minus_raw_xy"]
    assert paired["percentage_points"] == 8.333
    assert paired["range_over_lost_calls"] == [0.0, 8.333]
    assert paired["direction_established_despite_lost_calls"] is False
    other = report["models"][routes.HAIKU]["paired"]["marked_xy_minus_raw_xy"]
    assert other["direction_established_despite_lost_calls"] is True


def test_lost_range_covers_both_sides():
    from scripts.report_randomized_grounding import lost_range

    def side(*values):
        return [{"status": "lost" if v is None else "parsed", "correct": bool(v)} for v in values]

    assert lost_range(side(1, None, 0, 1), side(0, None, None, 1)) == [-25.0, 50.0]


def test_commands_stop_resolve_and_continue(exp, tmp_path, monkeypatch, capsys):
    clock, sent = Clock(), []
    send = losing([0], exp, sent, routes.Unverified("openrouter_http_403"))
    # Version 4 is complete and its sources have changed since. Exercise the commands as they
    # would run on an unchanged freeze.
    monkeypatch.setattr(prep, "verify_live", prep.verify)
    monkeypatch.setattr(run, "PRIVATE", tmp_path)
    monkeypatch.setattr(routes, "LiveRoutes", lambda directory: send)
    # One controlled clock for dispatch, the owner wait and the decision.
    monkeypatch.setattr(run, "utc_now", clock.now)
    monkeypatch.setattr(run, "run_phase", partial(run.run_phase, now=clock.now, wait=clock.wait))
    monkeypatch.setattr(run, "apply_decision", partial(run.apply_decision, now=clock.now))

    def command(*args):
        monkeypatch.setattr("sys.argv", ["run", *args, "--phase", "pilot"])
        capsys.readouterr()
        run.main()
        return json.loads(capsys.readouterr().out)

    (tmp_path / "pilot-approval.json").write_text(json.dumps(approved(exp)))
    with pytest.raises(RuntimeError, match="attempt 1 "):
        command("execute")
    clock.value += timedelta(seconds=prep.OWNER_WAIT_SECONDS - 1)
    with pytest.raises(ValueError, match="in flight"):
        command("resolve")
    clock.value += timedelta(seconds=1)
    template = command("resolve")
    assert template["outcome"] is None and template["owner"] is None
    with pytest.raises(ValueError, match="reconciliation"):
        command("execute")
    with run.exclusive(tmp_path), pytest.raises(ValueError, match="another runner"):
        command("resolve")
    signed = dict(template, owner="test", decided_utc=clock.now().isoformat(), outcome="lost")
    (tmp_path / "lost-1.json").write_text(json.dumps(signed))
    result = command("execute")
    assert (result["completed_total"], result["lost_total"]) == (72, 1)
    assert len(sent) == len(set(sent)) == 72


def cut_off_stream(*turns, gave_up=False):
    """Event structure recorded from two live streams with a low output limit, without text."""
    ids = iter(range(1000))

    def event(kind, **fields):
        return {"type": kind, "session_id": "s", "uuid": str(next(ids)), **fields}

    def thinking_tokens(total, delta):
        return event(
            "system",
            subtype="thinking_tokens",
            estimated_tokens=total,
            estimated_tokens_delta=delta,
        )

    events = [event("system", subtype="init", tools=[], mcp_servers=[], model=routes.HAIKU)]
    for number, text in enumerate(turns):
        if number:
            ask = {"type": "text", "text": routes.CONTINUE + ". Resume directly."}
            message = {"role": "user", "content": [ask]}
            events.append(event("user", isSynthetic=True, message=message))
        # The token estimate restarts on every turn.
        events += [thinking_tokens(50, 50), thinking_tokens(90, 40)]
        blocks = [{"type": "thinking", "thinking": ""}]
        blocks += [{"type": "text", "text": text}] if text is not None else []
        events += [
            event(
                "assistant",
                request_id=f"r{number}",
                message={"id": f"m{number}", "model": routes.HAIKU, "content": [block]},
            )
            for block in blocks
        ]
    final = turns[-1] or ""
    if gave_up:
        final = "API Error"
        message = {"model": "<synthetic>", "content": [{"type": "text", "text": final}]}
        events.append(event("assistant", error="max_output_tokens", message=message))
    events.append(
        event(
            "result",
            subtype="success",
            is_error=gave_up,
            num_turns=len(turns),
            result=final,
            modelUsage={routes.HAIKU: {}},
            usage={"input_tokens": 1623, "output_tokens": 552},
            total_cost_usd=0.008,
        )
    )
    return events


def read_stream(events, code=0):
    return routes.cli_reply("\n".join(map(json.dumps, events)), code)


ANSWER = '{"x": 5, "y": 5}'


@pytest.mark.parametrize(
    ("turns", "gave_up", "first"),
    [
        ((None, ANSWER), False, ""),
        ((None, ANSWER, ANSWER), False, ""),
        (("```json\n{", ANSWER), False, "```json\n{"),
        ((None, None, None, None), True, ""),
        (("partial", None, None, None), True, "partial"),
    ],
)
def test_cut_off_claude_response_keeps_only_its_first_turn(turns, gave_up, first):
    reply = read_stream(cut_off_stream(*turns, gave_up=gave_up), int(gave_up))
    assert reply.truncated and reply.text == first
    assert reply.cost == 0 and reply.resolved_model == routes.HAIKU
    assert reply.usage["output_tokens"] == 552


def test_uncut_claude_response_is_not_marked(exp):
    reply = read_stream(cut_off_stream(ANSWER)[:1] + cut_off_stream(ANSWER)[4:])
    assert reply.text == ANSWER and not reply.truncated


def _change(events, kind, **fields):
    for e in events:
        if e["type"] == kind:
            e.update(fields)
            return


@pytest.mark.parametrize(
    "edit",
    [
        lambda e: _change(e, "user", isSynthetic=False),
        lambda e: _change(e, "user", message={"content": [{"type": "text", "text": "Go on"}]}),
        lambda e: _change(
            e, "user", message={"content": [{"type": "tool_result", "text": routes.CONTINUE}]}
        ),
        lambda e: _change(e, "system", tools=["Bash"]),
        lambda e: _change(e, "system", mcp_servers=[{"name": "x"}]),
        lambda e: _change(e, "assistant", parent_tool_use_id="t"),
        lambda e: _change(e, "assistant", session_id="other"),
        lambda e: _change(
            e,
            "assistant",
            message={"model": "other", "content": [{"type": "thinking", "thinking": ""}]},
        ),
        lambda e: _change(
            e, "assistant", message={"model": routes.HAIKU, "content": [{"type": "tool_use"}]}
        ),
        lambda e: [event.pop("session_id") for event in e],
        lambda e: [event.update(session_id=" ") for event in e],
        lambda e: [event.update(session_id=7) for event in e],
        lambda e: e[-1].pop("session_id"),
        lambda e: _change(e, "result", num_turns=3),
        lambda e: _change(e, "result", is_error=True),
        lambda e: _change(e, "result", modelUsage={routes.HAIKU: {}, "other": {}}),
        lambda e: _change(e, "result", usage=None),
        lambda e: e.insert(1, dict(e[0], uuid="extra")),
    ],
)
def test_changed_cut_off_stream_stays_unverified(edit):
    events = cut_off_stream(None, ANSWER)
    assert read_stream(events).truncated
    edit(events)
    with pytest.raises((routes.Unverified, KeyError)):
        read_stream(events)


def test_cut_off_stream_must_match_its_exit_code_and_avoid_overage():
    with pytest.raises(routes.Unverified):
        read_stream(cut_off_stream(None, ANSWER), 1)
    with pytest.raises(routes.Unverified):
        read_stream(cut_off_stream(None, None, gave_up=True), 0)
    events = cut_off_stream(None, ANSWER)
    info = {"status": "allowed", "isUsingOverage": True}
    events.insert(2, dict(events[0], type="rate_limit_event", rate_limit_info=info, uuid="x"))
    with pytest.raises(routes.Unverified, match="overage"):
        read_stream(events)


def test_both_models_record_and_report_cut_off_responses(db, exp):
    from scripts import report_randomized_grounding as reporting

    body = {
        "model": routes.GPT,
        "provider": "OpenAI",
        "usage": {"cost": 0.001},
        "choices": [{"finish_reason": "length", "message": {"content": None}}],
    }
    gpt = routes.router_reply(body)
    haiku = read_stream(cut_off_stream(None, ANSWER))
    assert gpt.truncated and gpt.text == haiku.text == ""

    def send(model, prompt, png):
        return gpt if model == routes.GPT else haiku

    run.run_phase(exp, db, "pilot", approved(exp), lambda: send)
    report = reporting.report(exp, db, "pilot")
    for model in routes.MODELS:
        for counts in report["models"][model]["scores"].values():
            assert (counts["truncated"], counts["invalid"], counts["correct"]) == (12, 12, 0)


@pytest.mark.parametrize("model", routes.MODELS)
def test_a_reply_with_an_unpaired_surrogate_is_scored_and_kept(db, exp, model):
    text = '{"mark_id": 1} \ud83d'
    if model == routes.GPT:
        body = json.loads(
            json.dumps(
                {
                    "model": routes.GPT,
                    "provider": "OpenAI",
                    "usage": {"cost": 0.001},
                    "choices": [{"finish_reason": "stop", "message": {"content": text}}],
                }
            )
        )
        reply = routes.router_reply(body)
    else:
        reply = read_stream(cut_off_stream(text)[:1] + cut_off_stream(text)[4:])
    assert reply.text == text

    def send(name, prompt, png):
        return reply if name == model else fixture(name, prompt, png)

    result = run.run_phase(exp, db, "pilot", approved(exp), lambda: send)
    assert result["completed_total"] == prep.PILOT
    records = [json.loads(row[5]) for row in run.history(db, exp.identity)]
    kept = [r for r in records if r["model"] == model]
    assert len(kept) == prep.PILOT // 2 and {r["status"] for r in kept} == {"invalid"}
    assert {r["raw_response_encoding"] for r in kept} == {"json_ascii"}
    assert all(json.loads(r["raw_response"]) == text for r in kept)
    assert {r["raw_response_encoding"] for r in records if r not in kept} == {"utf-8"}


def test_pilot_report_ignores_an_unresolved_full_phase_call(db, exp):
    from scripts import report_randomized_grounding as reporting

    receipt = run.run_phase(exp, db, "pilot", approved(exp), lambda: fixture)[
        "pilot_receipt_sha256"
    ]
    before = reporting.report(exp, db, "pilot")

    def fail(*args):
        raise routes.Unverified("openrouter_http_403")

    with pytest.raises(RuntimeError, match="reconcile"):
        run.run_phase(exp, db, "full", approved(exp, "full", receipt), lambda: fail)
    assert reporting.report(exp, db, "pilot") == before
    with pytest.raises(ValueError, match="reconciliation"):
        reporting.report(exp, db, "full")
    with db:
        db.execute("UPDATE attempts SET record=NULL,status='pending' WHERE id=3")
    with pytest.raises(ValueError, match="reconciliation"):
        reporting.report(exp, db, "pilot")


@pytest.mark.parametrize("status", ["pending", "quota"])
@pytest.mark.parametrize("phase", ["pilot", "full"])
def test_an_attempt_beyond_the_schedule_is_never_skipped(db, exp, phase, status):
    for number, name in enumerate(("pilot", "full")):
        receipt = run.pilot_receipt(run.history(db, exp.identity)) if number else None
        run.run_phase(exp, db, name, approved(exp, name, receipt), lambda: fixture)
    end = prep.PILOT if phase == "pilot" else prep.TOTAL
    assert run.history(db, exp.identity, end)
    with db:
        db.execute(
            "INSERT INTO attempts VALUES(?,?,'x',?,'2026-12-15T00:00:00+00:00',?,NULL,NULL,NULL)",
            (prep.TOTAL + 1, exp.identity, prep.TOTAL, status),
        )
    with pytest.raises(ValueError, match="reconciliation"):
        run.history(db, exp.identity, end)


def _add_cut_off(results, model, condition, case):
    results["not_correct_or_cut_off_cases"][model][condition]["cut_off"].append(case)
    results["models"][model]["scores"][condition]["cut_off"] += 1


def test_recorded_results_follow_from_their_own_case_lists():
    results = recorded.verify()
    for model in results["models"].values():
        assert all(
            score["correct"] + sum(score[kind] for kind in recorded.MISSES) == score["total"] == 300
            for score in model["scores"].values()
        )


@pytest.mark.parametrize(
    "edit",
    [
        lambda r: r["models"][routes.HAIKU]["scores"]["mark_id"].update(correct=228),
        lambda r: r["models"][routes.GPT]["paired"]["mark_id_minus_raw_xy"].update(losses=0),
        lambda r: r["not_correct_or_cut_off_cases"][routes.HAIKU]["raw_xy"]["wrong"].pop(),
        lambda r: r["not_correct_or_cut_off_cases"][routes.GPT]["mark_id"]["lost"].append("x"),
        lambda r: r["not_correct_or_cut_off_cases"][routes.GPT]["raw_xy"]["invalid"].append(
            r["not_correct_or_cut_off_cases"][routes.GPT]["raw_xy"]["wrong"][0]
        ),
        # Counts are raised to match, so only the case-list rules can catch the next two.
        lambda r: _add_cut_off(r, routes.HAIKU, "raw_xy", "102-initial-company_name"),
        lambda r: _add_cut_off(r, routes.GPT, "mark_id", "109-initial-company_name"),
        lambda r: r["proposal_coverage"].update(covered=299),
        lambda r: r["proposal_coverage"].update(total=299),
        lambda r: r.update(plan_sha256="0" * 64),
    ],
)
def test_altered_results_are_rejected(tmp_path, edit):
    results = json.loads(recorded.RESULTS.read_text())
    edit(results)
    path = tmp_path / "results.json"
    path.write_text(json.dumps(results))
    with pytest.raises(ValueError):
        recorded.verify(path)


def test_case_lists_match_the_journal(db, exp):
    def send(model, prompt, png):
        text = "bad output" if model == routes.GPT else '{"mark_id": 1}'
        return routes.Reply(text, {}, Decimal(0), model, truncated=model == routes.GPT)

    run.run_phase(exp, db, "pilot", approved(exp), lambda: send)
    listed = recorded.exceptions(exp, db)
    gpt, haiku = listed[routes.GPT]["mark_id"], listed[routes.HAIKU]["mark_id"]
    assert len(gpt["invalid"]) == len(gpt["cut_off"]) == 12 and not gpt["wrong"]
    expected = [
        r.case
        for r in exp.requests[: prep.PILOT]
        if r.model == routes.HAIKU
        and r.condition == "mark_id"
        and not r.score('{"mark_id": 1}')["correct"]
    ]
    assert haiku["wrong"] == expected and not haiku["invalid"]
    assert len(listed[routes.HAIKU]["raw_xy"]["invalid"]) == 12


def test_approved_limits_must_match_the_journal(db, exp, tmp_path, monkeypatch):
    monkeypatch.setattr(run, "PRIVATE", tmp_path)
    approval = approved(exp, lost=1)
    run.run_phase(exp, db, "pilot", approval, lambda: fixture)
    path = tmp_path / "pilot-approval.json"
    path.write_text(json.dumps(approval))
    assert recorded.approved_limits(exp, db, "pilot")["max_lost_calls"] == 1
    path.write_text(json.dumps(dict(approval, max_lost_calls=2)))
    with pytest.raises(ValueError, match="does not match the journal"):
        recorded.approved_limits(exp, db, "pilot")
