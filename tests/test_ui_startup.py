"""First launch must not block the menu on macOS module loading or model latency."""

import threading
from types import SimpleNamespace
from unittest.mock import Mock

from reflexdive import config
from reflexdive.ui import server as ui


def test_cold_status_is_nonblocking_and_checks_once(monkeypatch):
    release = threading.Event()
    native = threading.Event()
    model = threading.Event()

    def probe():
        native.set()
        return release.wait(3)

    def health():
        model.set()
        return release.wait(3), ["ready"], 1

    monkeypatch.setattr(ui, "load_config", lambda: config.Config(planner_provider="none"))
    monkeypatch.setattr(ui, "provider_dicts", lambda cfg: [])
    monkeypatch.setattr(ui, "make_client", lambda cfg: SimpleNamespace(health=health))
    screen = Mock(side_effect=probe)
    monkeypatch.setattr(ui, "screen_recording_granted", screen)
    monkeypatch.setattr(ui, "ax_is_trusted", lambda: True)
    runtime = ui.UIRuntime()
    output = []
    worker = threading.Thread(target=lambda: output.append(runtime.get_status()))
    worker.start()
    try:
        worker.join(1)
        assert not worker.is_alive()
        assert native.wait(1) and model.wait(1)
        assert output[0]["permissions"]["screen_recording"] is None
        assert runtime.get_status()["permissions"]["checking"]
        assert screen.call_count == 1
    finally:
        release.set()
        worker.join(3)
    assert runtime._permissions_ready.wait(2)
    assert runtime.get_status()["permissions"]["screen_recording"] is True
