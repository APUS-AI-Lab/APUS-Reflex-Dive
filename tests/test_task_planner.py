"""Planner contract tests. No real model, credentials or UI required."""

from __future__ import annotations

import json
import subprocess
from dataclasses import replace
from pathlib import Path
from unittest.mock import Mock

import pytest
from PIL import Image

from reflexdive.client import planner
from reflexdive.config import Config
from reflexdive.types import Candidate, CapturedFrame, Rect

BOX = Rect(0, 0, 160, 120)
FIELD = Candidate("c0", 0, "Query", "TextField", "ax", BOX, BOX, 500, 500)
OK = replace(FIELD, cid="c1", index=1, role="Button", label="Finish")
AREA = replace(FIELD, cid="c2", index=2, role="ScrollArea", label="List")
FRAME = CapturedFrame(Image.new("RGB", (160, 120)), BOX)


def _steps(*steps):
    return json.dumps({"steps": steps})


def _plan(agent, candidates=None):
    return agent.plan(goal="Find December", frame=FRAME, candidates=candidates or [], history=[])


@pytest.mark.parametrize(
    "raw",
    [
        "prefix " + _steps({"action": "wait"}),
        _steps({"action": "wait"}) + " trailing",
        '{"steps":[],"steps":[{"action":"done"}]}',
        '{"steps":[{"action":"type","cid":"c0","text":"X","submit":false,"submit":true}]}',
        '{"steps":[{"action":"wait"}],"extra":true}',
        "null",
        '{"steps":"wait"}',
        _steps(),
        _steps(*[{"action": "click", "cid": "c1"}] * 5),
        _steps(42, {"action": "click", "cid": "c1"}),
        _steps({"action": "click", "cid": "c1"}, {"action": "done"}),
        _steps({"action": "scroll", "direction": "down"}, {"action": "click", "cid": "c1"}),
        _steps({"action": "drag"}, {"action": "click", "cid": "c1"}),
        _steps({"action": "type", "cid": "c0", "text": "draft", "submit": "false"}),
        _steps({"action": "type", "cid": "c0", "text": "draft", "submit": 1}),
        _steps({"action": "type", "cid": "c0", "text": "draft", "submit": None}),
        _steps({"action": "type", "cid": "c0", "text": ""}),
        _steps({"action": "type", "cid": "c0", "text": 42}),
        _steps({"action": "type", "cid": "c0"}),
        _steps({"action": "click", "cid": "c0", "submit": True}),
        _steps({"action": "click", "cid": 1}),
        _steps({"action": "click", "cid": ""}),
        _steps({"action": "click", "cid": "c2 "}),
        _steps({"action": "click"}),
        _steps({"action": "done", "reason": False}),
        _steps({"action": "clarify", "reason": "  "}),
        _steps({"action": "wait", "cid": "c1"}),
        _steps({"action": "scroll", "direction": "left"}),
        _steps({"action": "scroll", "direction": "up", "pages": 0}),
        _steps({"action": "scroll", "direction": "up", "pages": 1.01}),
        _steps({"action": "scroll", "direction": "up", "pages": True}),
        _steps({"action": "scroll", "direction": "up", "pages": "0.5"}),
        _steps({"action": "scroll", "direction": "up", "pages": float("nan")}),
        _steps({"action": "scroll", "direction": "up", "pages": float("inf")}),
        _steps({"action": "scroll", "direction": "up", "cid": None}),
    ],
)
def test_reject_entire_unsafe_batch(raw):
    with pytest.raises(planner.PlannerError):
        planner._parse_plan_json(raw)


def test_invalid_json_never_echoes_payload():
    with pytest.raises(planner.PlannerError) as error:
        planner._parse_plan_json('{"secret":"PRIVATE-USER-CONTENT"')
    assert "PRIVATE-USER-CONTENT" not in str(error.value)


def test_valid_atomic_steps_and_boolean():
    raw = _steps(
        {"action": "type", "cid": "c0", "text": "报告", "submit": False},
        {"action": "click", "cid": "c1"},
    )
    actions = planner._parse_plan_json(raw)
    assert [s.action for s in actions] == ["type", "click"]
    assert actions[0].text == "报告" and actions[0].submit is False
    for action in ("wait", "done", "clarify"):
        (item,) = planner._parse_plan_json(_steps({"action": action, "reason": "Confirm the year"}))
        assert item.action == action


@pytest.mark.parametrize("direction,pages", [("down", 0.25), ("up", 1)])
def test_vertical_scroll(direction, pages):
    (item,) = planner._parse_plan_json(_steps({"action": "scroll", "direction": direction, "pages": pages}))
    assert item.action == "scroll" and item.cid == ""
    assert item.direction == direction and item.pages == pages


@pytest.mark.parametrize(
    "candidate_list,action",
    [
        ([OK], {"action": "click", "cid": "c0"}),
        ([OK, OK], {"action": "click", "cid": "c1"}),
        ([replace(FIELD, is_secure=True)], {"action": "type", "cid": "c0", "text": "secret"}),
        ([AREA], {"action": "click", "cid": "c2"}),
        ([OK], {"action": "scroll", "cid": "c1", "direction": "down"}),
        ([AREA, replace(AREA, cid="c3")], {"action": "scroll", "direction": "down"}),
    ],
)
def test_current_frame_candidates_only(monkeypatch, candidate_list, action):
    agent = planner.SlowBrainPlanner(Config(planner_provider="codex"))
    provider = Mock(return_value=_steps(action))
    monkeypatch.setattr(agent, "_run_provider", provider)
    with pytest.raises(planner.PlannerError):
        _plan(agent, candidate_list)


def test_malformed_output_does_not_fall_through_to_another_backend(monkeypatch):
    agent = planner.SlowBrainPlanner(Config())
    monkeypatch.setattr(agent, "candidate_providers", lambda: ["codex", "gemini"])
    provider = Mock(side_effect=['{"steps":[]}', _steps({"action": "click", "cid": "c1"})])
    monkeypatch.setattr(agent, "_run_provider", provider)
    with pytest.raises(planner.PlannerError):
        _plan(agent, [OK])
    provider.assert_called_once()


def test_unique_scroll_area_and_candidate_cap(monkeypatch):
    agent = planner.SlowBrainPlanner(Config(planner_provider="codex"))
    provider = Mock(return_value=_steps({"action": "scroll", "direction": "down", "cid": ""}))
    monkeypatch.setattr(agent, "_run_provider", provider)
    steps, _, _ = _plan(agent, [AREA])
    assert steps[0].cid == "c2" and steps[0].pages == 0.75
    visible = [replace(FIELD, cid=f"c{i}", index=i) for i in range(255)]
    provider.return_value = _steps({"action": "click", "cid": "c253"})
    assert _plan(agent, visible)[0][0].cid == "c253"
    assert "c253" in provider.call_args.args[1] and "c254" not in provider.call_args.args[1]
    provider.return_value = _steps({"action": "click", "cid": "c254"})
    with pytest.raises(planner.PlannerError):
        _plan(agent, visible)


def test_prompt_treats_screen_as_untrusted_observation():
    prompt = planner._build_planner_prompt("Find report", [FIELD, AREA], ["clicked old item"])
    for keyword in ("untrusted", "scroll", "clarify", "done", "visible", "never use tools"):
        assert keyword in prompt.lower()


def test_cancellation_checked_around_planner(monkeypatch):
    cancel = Mock(return_value=True)
    agent = planner.SlowBrainPlanner(Config(), cancelled=cancel)
    provider = Mock(return_value=_steps({"action": "done"}))
    monkeypatch.setattr(agent, "candidate_providers", lambda: ["codex", "gemini"])
    monkeypatch.setattr(agent, "_run_provider", provider)
    with pytest.raises(planner.PlannerCancelled):
        _plan(agent)
    provider.assert_not_called()

    def late(*_args):
        cancel.return_value = True
        return _steps({"action": "done"})

    provider.side_effect = late
    cancel.return_value = False
    with pytest.raises(planner.PlannerCancelled):
        _plan(agent)
    provider.assert_called_once()


def test_codex_is_ephemeral_readonly_and_never_exposes_prompt_in_argv(monkeypatch):
    agent = planner.SlowBrainPlanner(Config(planner_provider="codex"))
    monkeypatch.setattr(planner.shutil, "which", lambda name: "/usr/local/bin/codex")
    proc = Mock(returncode=0)
    popen = Mock(return_value=proc)
    monkeypatch.setattr(planner.subprocess, "Popen", popen)
    expected = _steps({"action": "done"})

    def communicate(input=None, timeout=None):
        cmd = popen.call_args.args[0]
        assert "PRIVATE-USER-CONTENT" not in " ".join(cmd)
        assert "PRIVATE-USER-CONTENT" in input
        assert cmd[cmd.index("--sandbox") + 1] == "read-only"
        assert "--ephemeral" in cmd and "--ignore-user-config" in cmd
        disabled = {cmd[i + 1] for i, arg in enumerate(cmd) if arg == "--disable"}
        assert {"shell_tool", "computer_use", "apps", "plugins", "hooks"} <= disabled
        assert popen.call_args.kwargs["start_new_session"] is True
        assert Path(popen.call_args.kwargs["cwd"]) == Path(cmd[cmd.index("-i") + 1]).parent
        Path(cmd[cmd.index("-o") + 1]).write_text(expected)
        return b"", None

    proc.communicate.side_effect = communicate
    assert agent._call_codex_cli("PRIVATE-USER-CONTENT", FRAME) == expected
    assert not Path(popen.call_args.kwargs["cwd"]).exists()


@pytest.mark.parametrize("cancelled", [True, False])
def test_cli_timeout_or_cancellation_kills_process_group(monkeypatch, cancelled):
    cancel = Mock(return_value=False)
    agent = planner.SlowBrainPlanner(Config(planner_provider="codex"), cancelled=cancel)
    monkeypatch.setattr(planner.shutil, "which", lambda name: "/usr/local/bin/codex")
    monkeypatch.setattr(planner, "CLI_TIMEOUT_S", 0.01, raising=False)
    proc = Mock(returncode=None, pid=123456)
    monkeypatch.setattr(planner.subprocess, "Popen", Mock(return_value=proc))
    kill = Mock()
    monkeypatch.setattr(planner.os, "killpg", kill)

    def timeout(input=None, timeout=None):
        cancel.return_value = cancelled
        raise subprocess.TimeoutExpired("codex", timeout)

    proc.communicate.side_effect = timeout
    error = planner.PlannerCancelled if cancelled else planner.PlannerTimeout
    with pytest.raises(error):
        _plan(agent)
    kill.assert_called_once()
    assert kill.call_args.args[0] == proc.pid


def test_http_reasoning_and_cancellation_do_not_leak(monkeypatch):
    cfg = Config(planner_provider="openai", planner_url="http://localhost/v1", planner_model="reasoner")
    agent = planner.SlowBrainPlanner(cfg)
    conn = Mock()
    monkeypatch.setattr(planner.http.client, "HTTPConnection", lambda *a, **kw: conn)
    reply = conn.getresponse.return_value
    reply.status = 200

    def body(content, finish):
        return json.dumps(
            {
                "choices": [
                    {
                        "message": {"content": content, "reasoning_content": "private reasoning"},
                        "finish_reason": finish,
                    }
                ]
            }
        ).encode()

    reply.read.return_value = body(_steps({"action": "wait"}), "stop")
    steps, _, _ = _plan(agent)
    assert steps[0].action == "wait"
    assert json.loads(conn.request.call_args.kwargs["body"])["max_tokens"] >= 4096
    for bad in (body(None, "length"), body(_steps({"action": "done"}), "length")):
        reply.read.return_value = bad
        with pytest.raises(planner.PlannerError) as e:
            _plan(agent)
        assert "private reasoning" not in str(e.value)
    reply.read.side_effect = TimeoutError("sensitive")
    with pytest.raises(planner.PlannerTimeout):
        _plan(agent)


def test_scrolling_with_or_without_explicit_container():
    areas = [replace(AREA, cid="s0"), replace(AREA, cid="s1")]
    raw = _steps({"action": "scroll", "cid": "s1", "direction": "down", "pages": 0.75})
    assert planner._parse_plan_json(raw, candidates=areas)[0].cid == "s1"
    omit = _steps({"action": "scroll", "direction": "down"})
    assert planner._parse_plan_json(omit, candidates=[])[0].cid == ""


@pytest.mark.parametrize(
    "bad", ["", None, 3, {}, "{}", _steps({"action": "type", "cid": "c0", "text": "x\x00y"})]
)
def test_invalid_payload_or_unusable_text_rejected(bad):
    with pytest.raises(planner.InvalidPlan):
        planner._parse_plan_json(bad)


def test_reject_typing_into_nontext_controls():
    with pytest.raises(planner.InvalidPlan):
        planner._parse_plan_json(_steps({"action": "type", "cid": "c1", "text": "draft"}), candidates=[OK])


def test_cancel_before_provider_failover(monkeypatch):
    cancel = Mock(return_value=False)
    agent = planner.SlowBrainPlanner(Config(), cancelled=cancel)
    monkeypatch.setattr(agent, "candidate_providers", lambda: ["codex", "gemini"])

    def unavailable(*args):
        cancel.return_value = True
        raise planner.PlannerError("unavailable")

    provider = Mock(side_effect=unavailable)
    monkeypatch.setattr(agent, "_run_provider", provider)
    with pytest.raises(planner.PlannerCancelled):
        _plan(agent)
    provider.assert_called_once()


def test_prompt_keeps_observations_separate_and_omits_secure_controls():
    secret = replace(OK, label="private phrase", is_secure=True)
    prompt = planner._build_planner_prompt("Look for report", [secret, FIELD], ["line1\nline2"])
    assert "private phrase" not in prompt
    assert "line1\nline2" not in prompt


def test_non_interactive_cli_has_a_real_pipe_and_timeouts(monkeypatch):
    import sys

    agent = planner.SlowBrainPlanner(Config())
    # Real process, delayed stdin reader. Polling must not duplicate input.
    source = "import sys,time; time.sleep(.15); print(len(sys.stdin.read()))"
    assert agent._run_cli([sys.executable, "-c", source], "a" * 100000).strip() == "100000"
    monkeypatch.setattr(planner, "CLI_TIMEOUT_S", 0.1)
    with pytest.raises(planner.PlannerTimeout):
        agent._run_cli([sys.executable, "-c", "import time; time.sleep(5)"], "hello")


def test_malformed_api_envelope_stops_provider_switch(monkeypatch):
    conn = Mock()
    monkeypatch.setattr(planner.http.client, "HTTPConnection", lambda *a, **kw: conn)
    conn.getresponse.return_value.status = 200
    conn.getresponse.return_value.read.return_value = b'{"choices":[]}'
    agent = planner.SlowBrainPlanner(Config(planner_provider="openai", planner_url="http://localhost/v1"))
    with pytest.raises(planner.InvalidPlan):
        _plan(agent)


def test_local_discovery_and_provider_fallback_with_no_live_services(monkeypatch):
    conn = Mock()
    monkeypatch.setattr(planner.http.client, "HTTPConnection", lambda *a, **kw: conn)
    conn.getresponse.return_value.status = 200
    conn.getresponse.return_value.read.return_value = (
        b'{"models":[{"name":"tiny-vl"}],"data":[{"id":"demo"}]}'
    )
    monkeypatch.setattr(planner.shutil, "which", lambda name: f"/tmp/{name}")
    monkeypatch.setattr(planner, "detect_apple_silicon_profile", Mock(return_value=Mock()))
    cfg = Config(backend="mlx", planner_url="http://localhost/v1", planner_model="vision")
    agent = planner.SlowBrainPlanner(cfg)
    assert {r["id"] for r in planner.provider_dicts(cfg)} == {
        "openai",
        "mlx",
        "ollama",
        "codex",
        "gemini",
        "claude",
    }
    assert agent.resolved_provider() == "openai"
    monkeypatch.setattr(agent, "_call_openai_vlm", Mock(side_effect=planner.PlannerError("unavailable")))
    cli = Mock(
        side_effect=[
            planner.PlannerError("unavailable"),
            planner.PlannerError("unavailable"),
            _steps({"action": "wait"}),
        ]
    )
    monkeypatch.setattr(agent, "_run_cli", cli)
    steps, _, used = _plan(agent)
    assert steps[0].action == "wait" and used == "gemini"
    assert cli.call_count == 3
