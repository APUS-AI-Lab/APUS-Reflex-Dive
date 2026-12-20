"""视频帧只接收它出现之前已经完整采集的样本。"""

import struct

from reflexdive.mac.stream import WindowStream
from reflexdive.types import Rect, WindowInfo


def new_stream():
    window = WindowInfo(1, 1, "Player", "test", "", Rect(0, 0, 200, 150))
    return WindowStream(window, capture_audio=True, audio_sample_rate=1000)


def test_delayed_reader_rejects_samples_from_the_future():
    s = new_stream()
    s._publish_audio(struct.pack("<4f", 0.5, -1, 0.25, 0.5), 0, 10.0)
    s._publish_audio(struct.pack("<4f", 1, 1, 1, 1), 0, 10.004)
    assert s.recent_audio_pcm(through=10.0) == (b"", 1000)
    assert s.recent_audio_pcm(through=10.0025)[0] == struct.pack("<hh", 16383, -32767)
    assert len(s.recent_audio_pcm(through=10.0045)[0]) == 8
    assert len(s.recent_audio_pcm()[0]) == 16
    s.close()
    assert s.recent_audio_pcm()[0] == b""


def test_audio_gap_and_new_capture_discard_old_or_invalid_packets():
    s = new_stream()
    raw = struct.pack("<8f", *([0.5] * 8))
    s._publish_audio(raw, 0, 100.0)
    s._publish_audio(raw, 0, float("nan"))
    s._publish_audio(raw, 0, 99.9)
    assert len(s.recent_audio_pcm()[0]) == 16
    s._publish_audio(raw, 0, 103.0)
    assert len(s.recent_audio_pcm()[0]) == 16
    assert s.recent_audio_pcm(through=104.0)[0] == b""
    s._stop()
    s._publish_audio(raw, 0, 105.0)
    assert s.recent_audio_pcm()[0] == b""
