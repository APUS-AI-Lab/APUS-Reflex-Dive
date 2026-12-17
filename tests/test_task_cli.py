import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from reflexdive import cli
from reflexdive.config import Config
from reflexdive.recipes.dual_brain import DoResult


@pytest.fixture
def task(monkeypatch):
    monkeypatch.setattr(cli, "load_config", lambda: Config())
    monkeypatch.setattr(cli, "make_client", Mock())
    result = DoResult(True, True, status="completed", acted=True, turns=2, evidence="verified")

    def run(*a, **kw):
        print("internal diagnostic")
        kw["log"]("task progress")
        return result

    h = SimpleNamespace(
        result=result,
        do=Mock(side_effect=run),
        voice=Mock(
            return_value=SimpleNamespace(transcript="click Finish", stt_ms=92, speech_gate_ms=60, task=result)
        ),
    )
    monkeypatch.setattr(cli, "run_do", h.do)
    monkeypatch.setattr(cli, "run_voice", h.voice)
    return h


def test_do_result_is_single_json_document(task, capsys):
    assert cli.main(["do", "Scroll", "-w", "11", "--max-turns", "16", "--json", "--foreground"]) == 0
    streams = capsys.readouterr()
    assert json.loads(streams.out)["evidence"] == "verified"
    assert "progress" in streams.err
    kw = task.do.call_args.kwargs
    assert kw["max_turns"] == 16 and kw["foreground"] and kw["allow_mouse"]


def test_voice_forwards_planner_and_real_file(task, capsys):
    assert cli.main(["voice", "--wav", "voice.wav", "-w", "4", "--force-planner", "--json"]) == 0
    output = json.loads(capsys.readouterr().out)
    assert output["transcript"] == "click Finish" and output["completed"]
    kw = task.voice.call_args.kwargs
    assert kw["wav_file"] == Path("voice.wav") and kw["force_planner"] and not kw["foreground"]
    assert kw["max_turns"] == 4


def test_action_alone_never_returns_success(task, capsys):
    task.result.status = "paused"
    task.result.completed = False
    assert cli.main(["voice", "--text", "click", "-w", "4", "--json"]) != 0
    assert json.loads(capsys.readouterr().out)["status"] == "paused"


@pytest.mark.parametrize(
    "error,status,code", [(KeyboardInterrupt(), "cancelled", 130), (RuntimeError("secret"), "failed", 1)]
)
def test_cli_termination_reports_status(task, capsys, error, status, code):
    task.do.side_effect = error
    assert cli.main(["do", "Click", "-w", "4", "--json"]) == code
    data = capsys.readouterr().out
    assert json.loads(data)["status"] == status and "secret" not in data


@pytest.mark.parametrize("n", ["0", "17", "nan"])
def test_budget_rejected_before_client(task, n):
    with pytest.raises(SystemExit):
        cli.main(["do", "goal", "--max-turns", n])
    assert not cli.make_client.called


def test_watch_verification_flags(task, monkeypatch, capsys):
    watch = Mock(return_value=SimpleNamespace(triggered=False, failed=True, reason="Failed export"))
    monkeypatch.setattr(cli, "run_watch", watch)
    assert cli.main(["watch", "-u", "done", "--verify-file", "f.json", "--failure-text", "FAILED"]) != 0
    assert watch.call_args.kwargs["failure_text"] == "FAILED"
    assert "Failed export" in capsys.readouterr().out


def test_catch_session_length(task, monkeypatch, capsys):
    catch = Mock(return_value=SimpleNamespace(saved=[], notes_path="file", skipped_duplicate=2, ocr_gaps=3))
    monkeypatch.setattr(cli, "run_catch", catch)
    assert cli.main(["catch", "--max-seconds", "25"]) == 0
    assert catch.call_args.kwargs["max_seconds"] == 25
    assert "ocr_gaps=3" in capsys.readouterr().out
