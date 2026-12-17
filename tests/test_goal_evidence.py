"""Reproductions from qa-codex-game: completion is a predicate, not a one-option choice."""

from unittest.mock import Mock

import pytest
from PIL import Image

from reflexdive.client.reflex import ReflexClient, ReflexError, ReflexResponse
from reflexdive.types import CapturedFrame, Rect


@pytest.fixture
def frame():
    return CapturedFrame(Image.new("RGB", (100, 100)), Rect(0, 0, 100, 100))


def test_verify_uses_only_predicate(frame):
    client = ReflexClient("http://localhost")
    client.ask = Mock(return_value=ReflexResponse({"already_done": {"noul": 0.0017}}, 33, "m", {}))
    prob, response = client.verify_completion(frame=frame, goal="open preview")
    assert prob == 0.0017 and response.latency_ms == 33
    sent = client.ask.call_args.kwargs
    assert list(sent["questions"]) == ["already_done"]
    assert sent["questions"]["already_done"]["type"] == "noul"
    assert len(sent["images"]) == 1


@pytest.mark.parametrize(
    "method,expected", [("decide_target", "already_done"), ("decide_sweep", "has_annoyance")]
)
def test_zero_candidates_never_creates_invalid_choice(frame, method, expected):
    client = ReflexClient("http://localhost")

    def ask(**kw):
        assert list(kw["questions"]) == [expected]
        return ReflexResponse({expected: {"noul": 0.87}}, 4, "test", {})

    client.ask = ask
    if method == "decide_target":
        c, conf, risk, done, _ = client.decide_target(frame=frame, goal="Look at status", candidates=[])
    else:
        done, c, conf, risk, _ = client.decide_sweep(frame=frame, candidates=[])
    assert (c, conf, risk, done) == (None, 0, 1, 0.87)


@pytest.mark.parametrize("value", [-1, 2, True, None, float("nan")])
def test_invalid_risk_and_false_success_cannot_pass(value):
    with pytest.raises(ReflexError):
        ReflexResponse({"risk": {"noul": value}}, 0, "test", {}).prob("risk")
