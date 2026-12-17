"""Planner discovery and dispatch share an isolated PATH. Never launch a real CLI."""

import os
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from PIL import Image

from reflexdive import cli
from reflexdive.client import planner
from reflexdive.client.mlx_local import AppleSiliconProfile
from reflexdive.config import Config
from reflexdive.types import CapturedFrame, Rect

FRAME = CapturedFrame(Image.new("RGB", (12, 8)), Rect(0, 0, 12, 8))


@pytest.fixture
def tools(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    local = tmp_path / ".local/bin"
    node = tmp_path / ".nvm/versions/node/v22.22.0/bin"
    for folder in (local, node):
        folder.mkdir(parents=True)

    def install(name, *, executable=True):
        binary = (node if name == "codex" else local) / name
        binary.touch()
        binary.chmod(0o755 if executable else 0o644)
        return binary

    # Relative PATH entries are valid in shells. Codex changes cwd before launching.
    search = os.pathsep.join(str(d.relative_to(tmp_path)) for d in (local, node))
    monkeypatch.setattr(os, "environ", {"HOME": str(tmp_path), "PATH": search})
    probe = Mock(return_value=(False, []))
    monkeypatch.setattr(planner, "_probe_ollama", probe)
    monkeypatch.setattr(planner, "_probe_http_models", Mock(return_value=(False, [])))
    profile = AppleSiliconProfile(False, "simulated", 16, False, False, "")
    monkeypatch.setattr(planner, "detect_apple_silicon_profile", lambda: profile)
    monkeypatch.setattr(cli, "detect_apple_silicon_profile", lambda: profile)
    monkeypatch.setattr(planner.subprocess, "Popen", Mock(side_effect=AssertionError("Unexpected process")))
    return SimpleNamespace(install=install, probe=probe, local=local)


@pytest.mark.parametrize("name", ["claude", "codex", "gemini"])
def test_manual_cli_uses_same_executable_as_discovery_without_claiming_auth(tools, name, monkeypatch):
    expected = tools.install(name)
    cfg = Config(planner_provider=name)
    rows = planner.provider_dicts(cfg)
    selected = [p for p in rows if p["selected"]]
    assert len(selected) == 1 and selected[0]["id"] == name
    provider = selected[0]
    assert provider["available"] and provider["executable"] and not provider["auth_checked"]
    assert provider["path_or_url"] == str(expected)
    assert "免 API Key" not in provider["detail"] and not any(p["preferred"] for p in rows)
    agent = planner.SlowBrainPlanner(cfg)
    assert agent.resolved_provider() == name

    def capture(args, text, **options):
        assert args[0] == provider["path_or_url"]
        reply = '{"steps":[{"action":"wait"}]}'
        if name == "codex":
            Path(args[args.index("-o") + 1]).write_text(reply)
        return reply

    monkeypatch.setattr(agent, "_run_cli", capture)
    assert agent.plan(goal="Wait", frame=FRAME, candidates=[], history=[])[2] == name


@pytest.mark.parametrize("hidden", [True, False])
def test_missing_manual_cli_is_unavailable_without_an_automatic_fallback(tools, hidden, monkeypatch):
    tools.install("claude")
    tools.install("codex", executable=hidden)
    if hidden:
        monkeypatch.setenv("PATH", str(tools.local))
    cfg = Config(planner_provider="codex")
    agent = planner.SlowBrainPlanner(cfg)
    assert agent.resolved_provider() == "none"
    rows = {p["id"]: p for p in planner.provider_dicts(cfg)}
    assert rows["codex"]["selected"] and not rows["codex"]["executable"]
    assert not rows["codex"]["available"] and not rows["codex"]["path_or_url"]
    assert rows["claude"]["available"] and not rows["claude"]["preferred"]
    fallback = Mock()
    monkeypatch.setattr(agent, "_call_claude_cli", fallback)
    with pytest.raises(planner.PlannerError, match="codex"):
        agent.plan(goal="Wait", frame=FRAME, candidates=[], history=[])
    fallback.assert_not_called()


def test_automatic_preference_matches_attempt_order_not_display_or_path_order(tools):
    for name in ("gemini", "codex", "claude"):
        tools.install(name)
    cfg = Config()
    agent = planner.SlowBrainPlanner(cfg)
    assert agent.candidate_providers() == ["claude", "codex", "gemini"]
    for expected in ("claude", "ollama", "mlx", "openai"):
        if expected == "ollama":
            tools.probe.return_value = True, ["local"]
        if expected == "mlx":
            cfg.backend = "mlx"
        if expected == "openai":
            cfg.planner_url = "https://configured.invalid/v1"
            cfg.planner_model = "test-model"
        rows = planner.provider_dicts(cfg)
        assert [row["id"] for row in rows if row["preferred"]] == [agent.resolved_provider()] == [expected]
        assert not any(row["selected"] for row in rows)


@pytest.mark.parametrize(
    "mode,diagnostic,code",
    [
        ("auto", "preferred", 0),
        ("codex", "selected", 0),
        ("gemini", "unavailable", 1),
        ("none", "disabled", 0),
    ],
)
def test_doctor_reports_selection_independently_of_binaries_and_credentials(
    tools, mode, diagnostic, code, monkeypatch, capsys
):
    tools.install("codex")
    monkeypatch.setattr(
        cli, "make_client", lambda cfg: SimpleNamespace(health=lambda: (True, ["fixture"], 2))
    )
    monkeypatch.setattr(cli, "find_local_model_dir", lambda _: None)
    monkeypatch.setattr(cli, "screen_recording_granted", lambda: True)
    monkeypatch.setattr(cli, "ax_is_trusted", lambda: True)
    monkeypatch.setitem(sys.modules, "Vision", None)
    assert cli._cmd_doctor(Config(planner_provider=mode)) == code
    lines = capsys.readouterr().out.lower().splitlines()
    decision = next(line for line in lines if "slow planner" in line)
    assert diagnostic in decision
    assert ("gemini" if mode == "gemini" else "codex" if mode != "none" else "disabled") in decision
    assert any("codex" in line and "login not checked" in line for line in lines)
    tools.probe.assert_called_once()


@pytest.mark.parametrize(
    "url,secure,port,path",
    [
        ("http://127.0.0.1:11434", False, 11434, "/api/tags"),
        ("https://models.invalid/proxy/v1", True, 443, "/proxy/api/tags"),
        ("https://models.invalid:9011/dev", True, 9011, "/dev/api/tags"),
        ("http://models.invalid/proxy/", False, 80, "/proxy/api/tags"),
    ],
)
def test_ollama_discovery_uses_configured_origin_and_mount(monkeypatch, url, secure, port, path):
    http, https = Mock(), Mock()
    chosen = https if secure else http
    response = chosen.return_value.getresponse.return_value
    response.status = 200
    response.read.return_value = b'{"models":[{"name":"qa"}]}'
    monkeypatch.setattr(planner.http.client, "HTTPConnection", http)
    monkeypatch.setattr(planner.http.client, "HTTPSConnection", https)
    assert planner._probe_ollama(url) == (True, ["qa"])
    assert chosen.call_args.args[1] == port
    assert chosen.return_value.request.call_args.args[:2] == ("GET", path)
    chosen.return_value.close.assert_called_once()
    (http if secure else https).assert_not_called()
