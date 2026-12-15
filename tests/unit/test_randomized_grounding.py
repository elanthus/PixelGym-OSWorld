"""Only local files, in-memory SQLite, fake clocks and explicit provider envelopes."""

import base64
import http.client
import itertools
import json
import shutil
import sqlite3
import subprocess
from collections import Counter
from datetime import UTC, datetime
from decimal import Decimal

import pytest

from pixelgym.grounding import randomized_routes as routes
from pixelgym.grounding.schema import TARGET_SPECS
from pixelgym.serialization import canonical_json_bytes
from scripts import prepare_randomized_grounding as prep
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


def approved(exp, phase="pilot", receipt=None):
    return dict(
        run.ticket(exp, phase, receipt),
        owner="test",
        approved_utc="2026-01-01T00:00:00Z",
        approved=True,
        max_overage_disabled=True,
        max_quota_rejections_to_retry=2,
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


def test_version_2_sends_the_version_1_requests_and_changes_only_handling(exp):
    old = json.loads((prep.PRIOR / "plan.json").read_bytes())
    new = exp.plan
    assert prep.digest(canonical_json_bytes(old)) == new["supersedes"]["plan_sha256"]
    changed = {
        k for k in old.keys() | new.keys() if old.get(k) != json.loads(json.dumps(new.get(k)))
    }
    assert changed == {"version", "supersedes", "envelope", "source_sha256"}
    sources = {
        k for k in new["source_sha256"] if new["source_sha256"][k] != old["source_sha256"][k]
    }
    assert sources == {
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
    assert report["proposal_coverage"] == {"covered": 12, "total": 12}
    run.run_phase(
        exp, db, "full", approved(exp, "full", result["pilot_receipt_sha256"]), lambda: fixture
    )
    all_rows = reporting.report(exp, db, "full")
    assert all_rows["models"][routes.GPT]["paired"]["mark_id_minus_raw_xy"] == {
        "wins": 0,
        "losses": 0,
        "percentage_points": 0.0,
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
