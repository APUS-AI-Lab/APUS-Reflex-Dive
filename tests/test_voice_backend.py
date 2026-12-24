"""Offline Whisper preparation and audio conversion, using synthetic PCM only."""

import sys
import wave
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from reflexdive.audio import stt


@pytest.fixture(autouse=True)
def isolated_audio(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("REFLEXDIVE_MODELS_DIR", str(tmp_path / "selected"))
    # The suite never loads real inference weights or an actual microphone driver.
    for name in ("sounddevice", "onnxruntime", "onnx_asr"):
        monkeypatch.setitem(sys.modules, name, None)
    return tmp_path


def write_model_metadata(folder):
    folder.mkdir(parents=True)
    for name in ("config.json", "vocab.json", "encoder_model_quantized.onnx"):
        (folder / name).touch()
    return folder


def test_custom_models_take_priority_and_incomplete_folders_are_skipped(isolated_audio):
    model = "test-language"
    custom = isolated_audio / "selected" / model
    local = isolated_audio / ".reflexdive/models" / model
    assert stt.find_local_model_dir(model) is None
    write_model_metadata(local)
    custom.mkdir(parents=True)
    (custom / "config.json").touch()
    assert stt.find_local_model_dir(model) == local
    (custom / "vocab.json").touch()
    (custom / "encoder_model_quantized.onnx").touch()
    assert stt.find_local_model_dir(model) == custom


def test_missing_voice_dependencies_report_install_action():
    with pytest.raises(stt.SpeechError, match="extra voice"):
        stt.LocalWhisperSTT().ensure_loaded()
    with pytest.raises(stt.SpeechError, match="sounddevice"):
        stt.record_utterance_vad()


@pytest.fixture
def offline(monkeypatch, isolated_audio):
    np = pytest.importorskip("numpy", reason="Install the voice extra to exercise waveform conversion")
    decoder = Mock()
    decoder.recognize.return_value = "  向下滚动一页  "
    load = Mock(return_value=decoder)
    monkeypatch.setitem(sys.modules, "onnx_asr", SimpleNamespace(load_model=load))
    monkeypatch.setitem(sys.modules, "onnxruntime", SimpleNamespace(SessionOptions=SimpleNamespace))
    model = "test-language"
    return SimpleNamespace(
        engine=stt.LocalWhisperSTT(model),
        decoder=decoder,
        np=np,
        load=load,
        folder=isolated_audio / "selected" / model,
    )


def test_missing_weights_never_trigger_a_remote_download(offline):
    with pytest.raises(stt.SpeechError, match="test-language") as exc:
        offline.engine.ensure_loaded()
    assert str(offline.folder) in str(exc.value)
    offline.load.assert_not_called()


def test_recognizer_reuses_local_quantized_cpu_session(offline):
    write_model_metadata(offline.folder)
    assert offline.engine.ensure_loaded() == offline.engine.ensure_loaded() == offline.folder
    offline.load.assert_called_once()
    kind, path = offline.load.call_args.args
    settings = offline.load.call_args.kwargs
    assert (kind, path) == ("whisper", str(offline.folder))
    assert settings["providers"] == ["CPUExecutionProvider"] and settings["quantization"] == "quantized"
    assert 1 <= settings["sess_options"].intra_op_num_threads <= 4


def test_microphone_pcm_discards_incomplete_frames_and_ignores_short_noise(offline):
    write_model_metadata(offline.folder)
    np = offline.np
    # Exactly 100 ms of alternating extrema with one incomplete final sample.
    pcm = np.tile(np.array([-32768, 32767], dtype=np.int16), 800).tobytes()
    assert offline.engine.transcribe_pcm(pcm + b"x") == "向下滚动一页"
    audio = offline.decoder.recognize.call_args.args[0]
    assert audio.dtype == np.float32
    np.testing.assert_allclose(audio[:2], [-1, 32767 / 32768])
    assert len(audio) == 1600 + 4000 and not np.any(audio[1600:])
    assert offline.engine.last_ms >= 0
    assert offline.engine.transcribe_pcm(pcm[:-2]) == ""
    assert offline.engine.last_ms == 0
    offline.decoder.recognize.assert_called_once()


def write_wav(path, *, channels, rate, width, data):
    with wave.open(str(path), "wb") as output:
        output.setnchannels(channels)
        output.setframerate(rate)
        output.setsampwidth(width)
        output.writeframes(data)
    return path


@pytest.mark.parametrize("rate,channels", [(8000, 2), (44100, 1), (48000, 2)])
def test_real_wav_read_downmix_resample_and_tail_padding(offline, tmp_path, rate, channels):
    write_model_metadata(offline.folder)
    np = offline.np
    # 200ms stereo with unequal channels should give the same result as the mono input.
    samples = np.tile(np.array([12000, -4000] if channels == 2 else [4000], dtype="<i2"), rate // 5)
    path = write_wav(
        tmp_path / "spoken input.wav", channels=channels, rate=rate, width=2, data=samples.tobytes()
    )
    assert offline.engine.transcribe_wav(path) == "向下滚动一页"
    call = offline.decoder.recognize.call_args
    audio = call.args[0]
    assert call.kwargs["sample_rate"] == 16_000
    assert audio.shape == (3200 + 4000,)
    np.testing.assert_allclose(audio[:3200], 4000 / 32768)
    assert not np.any(audio[3200:])
    offline.load.assert_called_once()


@pytest.mark.parametrize("width", [1, 3, 4])
def test_unusable_wav_format_rejected_before_loading_model(tmp_path, width):
    path = write_wav(
        tmp_path / "wrong width.wav", channels=1, rate=16000, width=width, data=bytes(width * 2400)
    )
    with pytest.raises(stt.SpeechError, match=f"16-bit PCM WAV, got {width * 8}-bit"):
        stt.LocalWhisperSTT().transcribe_wav(path)


def test_simulated_microphone_preserves_pre_roll_and_clips_samples(monkeypatch):
    np = pytest.importorskip("numpy", reason="Install the voice extra to exercise waveform conversion")
    # Eight silent blocks, two voiced blocks, then 100ms silence.
    levels = iter([0.0] * 8 + [1.2, -1.2, 0.0, 0.0])
    opened = []

    class Input:
        def __init__(self, **kw):
            assert kw["channels"] == 1 and kw["samplerate"] == 16000 and kw["blocksize"] == 800

        def __enter__(self):
            opened.append(True)
            return self

        def read(self, frames):
            return np.full((frames, 1), next(levels), dtype=np.float32), False

        def __exit__(self, *args):
            opened.append(False)

    monkeypatch.setitem(sys.modules, "sounddevice", SimpleNamespace(InputStream=Input))
    clock = iter(i * 0.05 for i in range(15))
    monkeypatch.setattr(stt, "time", SimpleNamespace(monotonic=lambda: next(clock)))
    onset = Mock()
    pcm = stt.record_utterance_vad(silence_seconds=0.075, on_speech_start=onset)
    onset.assert_called_once()
    assert opened == [True, False]
    blocks = np.frombuffer(pcm, dtype=np.int16).reshape(-1, 800)
    assert blocks.shape == (9, 800)
    assert not np.any(blocks[:5]) and not np.any(blocks[-2:])
    assert np.all(blocks[5] == 32767) and np.all(blocks[6] == -32767)


def test_find_local_model_dir_supports_legacy_whisper_ort_cache_and_atomic_download(
    isolated_audio, monkeypatch
):
    import io
    import urllib.request

    # 1. Legacy onnx-asr HuggingFace cache from earlier installs is detected and loaded via whisper-ort.
    snap = isolated_audio / ".cache/huggingface/hub/models--istupakov--whisper-base-onnx/snapshots/rev1"
    snap.mkdir(parents=True)
    for name in ("vocab.json", "added_tokens.json", "whisper-base_beamsearch.int8.onnx"):
        (snap / name).write_bytes(b"ok")
    assert stt.find_local_model_dir("whisper-small-quantized") == snap

    # 2. Explicit download populates persistent local directory with all required quantized files.
    seen_urls = []

    class FakeResp(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    def fake_urlopen(req, timeout=0):
        seen_urls.append(req.full_url)
        return FakeResp(b"model-bytes")

    monkeypatch.setenv("HF_ENDPOINT", "https://mirror.example.invalid")
    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    dest = stt.download_local_whisper_model("whisper-small-quantized")
    assert dest == isolated_audio / "selected/whisper-small-quantized"
    assert len(seen_urls) == len(stt.WHISPER_QUANTIZED_FILES)
    assert all(
        u.startswith("https://mirror.example.invalid/onnx-community/whisper-small/resolve/main/")
        for u in seen_urls
    )
    assert stt.find_local_model_dir("whisper-small-quantized") == dest
    assert not list(dest.glob("*.part"))
