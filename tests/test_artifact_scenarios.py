"""Evidence for Watch and Catch, with real files and no GUI, network or clicks."""

import io
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock
from zipfile import ZipFile

import pytest
from PIL import Image

from reflexdive.config import Config
from reflexdive.recipes import slide_catcher as catch
from reflexdive.recipes import watchdog as watch
from reflexdive.types import CapturedFrame, Rect, WindowInfo

WIN = WindowInfo(1, 2, "Demo", "fixture", "Exports", Rect(0, 0, 72, 72))
RESP = SimpleNamespace(latency_ms=3)
HIT = (True, 1.0, SimpleNamespace(cid="c0", label="Open"), 1.0, 0.0, RESP)


def snap(color):
    frame = CapturedFrame(Image.new("RGB", (72, 72), color), WIN.bounds, WIN)
    return SimpleNamespace(frame=frame, candidates=[])


@pytest.fixture
def session(monkeypatch):
    camera = MagicMock(active=False, discontinuous=False)
    camera.capture.return_value = snap("white")
    camera.__enter__.return_value = camera
    for module in (watch, catch):
        monkeypatch.setattr(module, "resolve_target_window", lambda _: WIN)
        monkeypatch.setattr(module, "PerceptionSession", lambda *a, **kw: camera)
    monkeypatch.setattr(watch, "notify_macos", Mock())
    monkeypatch.setattr(watch.time, "sleep", lambda _: None)
    return camera


def run_export(path, writer, **kwargs):
    client = Mock()

    def hit(**request):
        writer(path)
        return HIT

    client.decide_watch.side_effect = hit
    return watch.run_watch(
        client, Config(), condition="Complete", verify_file=path, once=True, show_halo=False, **kwargs
    )


@pytest.mark.parametrize("kind", ["old", "missing", "empty", "partial", "symlink", "directory", "temporary"])
def test_export_not_ready_never_notifies_or_clicks(tmp_path, session, kind):
    path = tmp_path / ("export.part" if kind == "temporary" else "export.png")
    valid = tmp_path / "sample.png"
    Image.new("RGB", (10, 10)).save(valid)
    if kind == "old":
        path.write_bytes(valid.read_bytes())

    def writer(p):
        if kind == "symlink":
            p.symlink_to(valid)
        if kind == "directory":
            p.mkdir()
        if kind in {"empty", "partial", "temporary"}:
            p.write_bytes(valid.read_bytes()[: {"empty": 0, "partial": -12, "temporary": 1000}[kind]])

    result = run_export(path, writer, then_action="Open")
    assert not result.triggered and not result.file_verified and result.reason
    assert not result.action_taken and not result.failed
    session.click.assert_not_called()
    watch.notify_macos.assert_not_called()


def test_export_pending_write_can_finish_on_static_screen(tmp_path, session):
    path = tmp_path / "export.png"
    client = Mock()

    def decide(**kwargs):
        if client.decide_watch.call_count == 1:
            path.write_bytes(b"partial")
        else:
            Image.new("RGB", (10, 10)).save(path)
        return HIT

    client.decide_watch.side_effect = decide
    result = watch.run_watch(client, Config(), condition="Done", verify_file=str(path), max_checks=2)
    assert result.triggered and result.file_verified and result.checks == 2
    watch.notify_macos.assert_called_once()
    assert str(path) not in str(client.decide_watch.call_args_list)


def test_export_changes_during_stability_window(tmp_path, session, monkeypatch):
    path = tmp_path / "export.png"
    monkeypatch.setattr(watch.time, "sleep", lambda _: Image.new("RGB", (200, 200)).save(path))
    result = run_export(path, lambda p: Image.new("RGB", (10, 10)).save(p))
    assert not result.triggered and not result.file_verified
    watch.notify_macos.assert_not_called()


@pytest.mark.parametrize("typ", ["ok", "truncated", "oversize", "unknown"])
def test_export_validates_format_and_budget(tmp_path, session, typ, monkeypatch):
    data = io.BytesIO()
    with ZipFile(data, "w") as archive:
        archive.writestr("demo.txt", b"example")
    if typ == "oversize":
        monkeypatch.setattr(watch, "MAX_VERIFY_BYTES", 10)
    path = tmp_path / ("demo.bin" if typ == "unknown" else "demo.zip")
    payload = data.getvalue()[:-4] if typ == "truncated" else data.getvalue()
    result = run_export(path, lambda p: p.write_bytes(payload))
    assert result.file_verified == result.triggered == (typ == "ok")
    if typ in {"unknown", "oversize"}:
        assert "unverified" in result.reason.lower()


def test_failure_takes_precedence_and_notifies_once(tmp_path, session, monkeypatch):
    monkeypatch.setattr(
        watch,
        "extract_ocr_candidates",
        lambda *a, **kw: [SimpleNamespace(label="Export complete"), SimpleNamespace(label="EXPORT   FAILED")],
    )
    notice = Mock()
    result = run_export(
        tmp_path / "report.png",
        lambda p: Image.new("RGB", (10, 10)).save(p),
        then_action="Open",
        failure_text="export failed",
        notify_fn=notice,
    )
    assert result.failed and not result.triggered and not result.action_taken
    assert result.reason and not result.file_verified
    session.click.assert_not_called()
    notice.assert_called_once()


def run_slides(out, session, colors, **kwargs):
    client = Mock()
    client.decide_slide.return_value = (1, 1, "slide", 1, RESP)
    session.capture.side_effect = [snap(color) for color in colors]
    return catch.run_catch(
        client, Config(), out_dir=out, notify=False, interval=0, max_checks=len(colors), **kwargs
    )


def test_catch_distinguishes_returning_slide_from_new_material(tmp_path, session, monkeypatch):
    monkeypatch.setattr(catch, "extract_ocr_candidates", lambda *a, **kw: [SimpleNamespace(label="课件")])
    result = run_slides(tmp_path, session, ["black", "white", "black", "red"])
    assert result.skipped_duplicate == 1 and result.ocr_gaps == 0
    assert len(result.saved) == len(list(tmp_path.glob("*.png"))) == 3
    notes = result.notes_path.read_text()
    assert notes.count("课件") == 3 and all(e.image_path.name in notes for e in result.saved)


def test_catch_ocr_errors_preserve_images_and_surface_gaps(tmp_path, session, monkeypatch):
    monkeypatch.setattr(catch, "extract_ocr_candidates", Mock(side_effect=[[], RuntimeError("OCR failed")]))
    result = run_slides(tmp_path, session, ["black", "white"])
    assert result.ocr_gaps == len(result.saved) == 2
    assert result.notes_path.read_text().count("OCR unavailable") == 2


def test_catch_time_budget_applies_even_to_static_frames(tmp_path, session, monkeypatch):
    monkeypatch.setattr(catch, "extract_ocr_candidates", lambda *a, **kw: [])
    ticks = iter(range(20))
    monkeypatch.setattr(catch, "time", SimpleNamespace(monotonic=lambda: next(ticks), sleep=lambda _: None))
    result = run_slides(tmp_path, session, ["white"] * 10, max_seconds=5)
    assert result.checks == 1 and result.skipped_static >= 1


@pytest.mark.parametrize(
    "tokens,missing,duplicates,invalid",
    [
        ([7001, 7002], [], [], []),
        ([7001, 7001], [2], [1], []),
        ([7002, 9000], [1], [], [2]),
    ],
)
def test_acceptance_scores_archive_independently(
    tmp_path, session, monkeypatch, tokens, missing, duplicates, invalid
):
    from scripts.verify_task_artifacts import score_catch

    monkeypatch.setattr(
        catch,
        "extract_ocr_candidates",
        Mock(side_effect=[[SimpleNamespace(label=f"Lesson 课程 {token}")] for token in tokens]),
    )
    result = run_slides(tmp_path, session, ["white", "black"])
    score = score_catch(result, 2)
    assert (score["missing"], score["duplicates"], score["invalid"]) == (missing, duplicates, invalid)
    assert score["passed"] == (not missing)
    result.saved[0].image_path.unlink()
    assert not score_catch(result, 2)["passed"]


def test_synthetic_corpus_has_thirty_unique_pages_and_replay():
    from scripts.verify_task_artifacts import TOPICS, schedule

    assert len(set(TOPICS)) == 30
    pages = schedule(30)
    assert len(pages) > 30 and set(pages) == set(range(1, 31))
    assert all(a != b for a, b in zip(pages, pages[1:], strict=False))


def test_unsupported_format_and_empty_failure_ocr_block_without_click(tmp_path, session, monkeypatch):
    monkeypatch.setattr(watch, "extract_ocr_candidates", lambda *a, **kw: [])
    result = run_export(tmp_path / "report.bin", lambda p: p.write_bytes(b"ok"), failure_text="FAILED")
    assert not result.triggered and result.failed
    session.click.assert_not_called()


@pytest.mark.parametrize("kind", ["png", "pdf", "jpeg"])
def test_real_local_file_formats(tmp_path, session, kind):
    if kind == "pdf":
        pytest.importorskip("Quartz")
    path = tmp_path / f"report.{kind}"
    result = run_export(path, lambda p: Image.new("RGB", (64, 64)).save(p))
    assert result.triggered and result.file_verified


def test_late_failure_after_apus_check_blocks_click(tmp_path, session, monkeypatch):
    monkeypatch.setattr(
        watch,
        "extract_ocr_candidates",
        Mock(side_effect=[[SimpleNamespace(label="Complete")], [SimpleNamespace(label="Failed")]]),
    )
    session.capture.side_effect = [snap("green"), snap("red")]
    result = run_export(
        tmp_path / "report.png",
        lambda p: Image.new("RGB", (10, 10)).save(p),
        then_action="Open",
        failure_text="FAILED",
    )
    assert not result.triggered and result.failed
    session.click.assert_not_called()


def test_unsupported_export_stops_after_proving_stable_readability(tmp_path, session):
    client = Mock()
    path = tmp_path / "untested.csv"

    def ready(**kwargs):
        path.write_bytes(b"example")
        return HIT

    client.decide_watch.side_effect = ready
    result = watch.run_watch(
        client, Config(), condition="Done", verify_file=path, max_checks=2, then_action="Open"
    )
    assert result.failed and result.checks == 1 and not result.triggered
    assert "format unverified" in result.reason
    session.click.assert_not_called()
    watch.notify_macos.assert_not_called()


def test_explicit_failure_guard_vetoes_action_if_vision_raises(tmp_path, session, monkeypatch):
    monkeypatch.setattr(watch, "extract_ocr_candidates", Mock(side_effect=RuntimeError("offline")))
    result = run_export(tmp_path / "report.png", lambda p: None, failure_text="FAILED", then_action="Open")
    assert result.failed and not result.triggered
    session.click.assert_not_called()


@pytest.mark.parametrize("seconds", [-1, float("inf"), float("nan")])
def test_catch_rejects_invalid_time_budgets(tmp_path, session, monkeypatch, seconds):
    monkeypatch.setattr(catch, "extract_ocr_candidates", lambda *a, **kw: [])
    with pytest.raises(ValueError, match="max_seconds"):
        run_slides(tmp_path, session, ["white"], max_seconds=seconds)


def test_catch_rejects_untrusted_category_as_filename(tmp_path, session):
    client = Mock()
    client.decide_slide.return_value = (1.0, 1.0, "../../bad", 1.0, RESP)
    result = catch.run_catch(client, Config(), out_dir=tmp_path, once=True, notify=False)
    assert not result.saved and not result.notes_path.exists()


@pytest.mark.parametrize(
    "new_color,new_text,duplicates",
    [
        ((2, 1, 2), "First slide", 1),  # SCK stream vs snapshot rounding drift.
        ((2, 1, 2), "New text", 0),
        ((28, 1, 2), "First slide", 0),
    ],
)
def test_replay_suppresses_only_matching_text_and_nearly_identical_pixels(
    tmp_path, session, monkeypatch, new_color, new_text, duplicates
):
    monkeypatch.setattr(
        catch,
        "extract_ocr_candidates",
        Mock(
            side_effect=[[SimpleNamespace(label=label)] for label in ("First slide", "Other slide", new_text)]
        ),
    )
    result = run_slides(tmp_path, session, ["black", "white", new_color])
    assert result.skipped_duplicate == duplicates
    assert len(result.saved) == len(list(tmp_path.glob("*.png"))) == 3 - duplicates


@pytest.mark.parametrize("color,success", [((2, 1, 2), True), ((2, 1, 10), False)])
def test_watch_handles_stream_color_rounding_but_stops_on_changed_pixels(
    tmp_path, session, monkeypatch, color, success
):
    monkeypatch.setattr(watch, "extract_ocr_candidates", lambda *a, **kw: [SimpleNamespace(label="Complete")])
    session.capture.side_effect = [snap("black"), snap(color)]
    result = run_export(
        tmp_path / "report.png", lambda p: Image.new("RGB", (10, 10)).save(p), failure_text="FAILED"
    )
    assert result.triggered == result.file_verified == success


def test_file_replaced_during_final_failure_guard_blocks_action(tmp_path, session, monkeypatch):
    path = tmp_path / "report.png"

    def inspect(frame, **kwargs):
        if path.exists():
            path.write_bytes(b"partial")
        return [SimpleNamespace(label="Complete")]

    monkeypatch.setattr(watch, "extract_ocr_candidates", inspect)
    result = run_export(
        path, lambda p: Image.new("RGB", (10, 10)).save(p), failure_text="FAILED", then_action="Open"
    )
    assert not result.triggered and not result.file_verified
    session.click.assert_not_called()
    watch.notify_macos.assert_not_called()
