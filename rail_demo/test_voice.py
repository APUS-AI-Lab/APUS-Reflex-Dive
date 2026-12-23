"""逐项核对语音中的数字、选项和语音打断。"""

from rail_demo.options import panel
from rail_demo.trip import Trip


def test_ask_for_actual_stations_without_reciting_the_directory():
    t = Trip(dst="南城", dst_options=("南城", "南城北", "东港", "景园"), day="2026-12-25")
    q = t.question()
    assert "南城站" in q and "南城北站" in q and "出发" in q
    assert "候选" not in q and "预算" not in q and "4个" not in q
    assert t.dst_options[-1] == "景园"


def test_time_and_fare_stay_together():
    t = Trip(src="甲地", dst="乙地", day="2026-12-23", seat="二等座")
    r = dict(
        src=t.src, dst=t.dst, day=t.day, dep=369, arr=392, code="G123", seat=t.seat, state="有票", price=3850
    )
    rows = [r, dict(r, dep=373, arr=396, price=4000, code="G1802")]
    b = panel(t, rows)
    assert "6点09分" in b["message"] and "6点13分" in b["message"]
    assert b["message"].index("38.5元") < b["message"].index("6点13分") < b["message"].index("40元")
    assert "，38.5元。6点13分，" not in b["message"]
    assert b["listen"] == ["G123", "G1802"]


def test_pronounce_money_time_train_numbers():
    from rail_demo.voice import spoken

    assert spoken("G1802，6点09分，38.5元。") == "G一八零二，六点零九分，三十八块五。"
    assert spoken("D005，十一点，102.05元。") == "D零零五，十一点，一百零二块零五分。"
    assert spoken("33至44元，超过40元。") == "三十三到四十四块，超过四十块。"
    assert spoken("2026年12月23日，10:07。") == "二零二六年十二月二十三日，十点零七分。"
    assert spoken("1100元，1010元，1001元。") == "一千一百块，一千零一十块，一千零一块。"


def test_muting_during_synthesis_discards_delayed_audio():
    import asyncio

    from playwright.async_api import async_playwright

    from rail_demo.__main__ import start

    async def run():
        async with async_playwright() as pw:
            b = await pw.chromium.launch(channel="chrome", headless=True)
            ctx = await b.new_context()
            await ctx.route("https://**/*", lambda r: r.fulfill(body="<h1>测试</h1>"))
            a = await start(ctx)
            u = a.ui
            try:
                await a.opening
                await u.evaluate("""()=>{
                    mic=new MediaStream();
                    window.played=0;
                    window.requested=0;
                    const binding=window.rail;
                    window.rail=(act,id)=>{
                        if(act!=='narrate')return binding(act,id);
                        window.requested++;
                        return new Promise(r=>window.resumeVoice=()=>r({pcm:btoa('ab'.repeat(2400)),rate:24000}))
                    };
                    speechSynthesis.speak=()=>window.played++;
                    window.addEventListener("rail-reading",e=>{if(e.detail.state==="start")window.played++});
                }""")
                await u.evaluate(
                    "()=>render({...view,natural:true,revision:101,said:'明天',message:'你想去哪里？'})"
                )
                assert await u.evaluate("requested") == 1
                await u.click("#speak")
                await u.evaluate("resumeVoice()")
                await u.wait_for_timeout(300)
                assert await u.evaluate("played") == 0
                await u.click("#speak")
                await u.evaluate("()=>render({...view,revision:102,said:'后天',message:'从哪里出发？'})")
                await u.evaluate("resumeVoice()")
                await u.wait_for_function("()=>played===1", timeout=3000)
                await u.click("#stop")
                assert await u.evaluate("mic===null")
            finally:
                await a.close()
                await b.close()

    asyncio.run(run())


def test_quote_readout_leads_with_comparable_minima():
    t = Trip(src="南港", dst="河口", day="2026-12-23")
    r = dict(
        src=t.src, dst=t.dst, day=t.day, dep=550, arr=640, code="D1", seat="二等座", state="有票", price=3700
    )
    b = panel(
        t,
        [
            r,
            dict(r, code="D9", price=4200),
            dict(r, seat="一等座", price=6900),
            dict(r, seat="一等座", code="D2", price=3000, state="候补"),
        ],
    )
    assert "二等座最低37元" in b["message"] and "一等座69元" in b["message"]
    assert "42元" not in b["message"] and "30元" not in b["message"]
    assert "37至42元" in b["categories"][0]["label"] and b["listen"] == ["二等座", "一等座"]


def test_readout_only_serves_current_assistant_line():
    import asyncio
    from types import SimpleNamespace

    from rail_demo.__main__ import UI, Assistant

    async def run():
        ui = SimpleNamespace(main_frame=object(), url=UI)
        source = {"frame": ui.main_frame}
        app = Assistant(ui, SimpleNamespace(on=lambda event, handler: None))
        seen = []
        app.narrator = SimpleNamespace(ready=True, read=lambda s: seen.append(s) or {"pcm": "abcd"})
        app.revision = 6
        app.line = "先看看二等座吗？"
        assert await app.event(source, "narrate", 5) is None
        assert await app.event({"frame": None}, "narrate", 6) is None
        assert await app.event(source, "narrate", "外部文字") is None
        assert seen == []
        assert await app.event(source, "narrate", 6) == {"pcm": "abcd"}
        assert seen == [app.line]
        app.line = ""
        assert await app.event(source, "narrate", 6) is None

    asyncio.run(run())


def test_tones_and_alternate_reading():
    from rail_demo.voice import phonemes

    assert "ㄋㄧ2" in phonemes("你好")
    assert "ㄅㄨ2" in phonemes("不到")
    assert "ㄧ2" in phonemes("一下")
    assert "ㄧ1" in phonemes("第一趟")
    assert phonemes("你去吗？").endswith("ㄇㄚ5?")
    assert "ㄔ中2" in phonemes("重庆北站")


def test_volume_guard_and_integrity_check(tmp_path):
    import numpy as np
    import pytest

    from rail_demo.voice import normalize, verified

    x = normalize(np.sin(np.arange(24000) * 0.07) * 1.3)
    assert np.max(np.abs(x)) < 0.91 and np.std(x) > 0.05
    with pytest.raises(ValueError):
        normalize(np.zeros(1000))
    with pytest.raises(ValueError):
        normalize(np.array([np.nan]))
    p = tmp_path / "voice.bin"
    p.write_bytes(b"bad")
    assert not verified(p, "0" * 64)


def test_stream_boundaries_preserve_money_and_times():
    from rail_demo.voice import phrases

    s = "二等座有15趟可选。6点09分那趟，38.5元。6点13分的，40元。你看哪趟合适？"
    parts = phrases(s)
    assert "".join(parts) == s and parts[0] == "二等座有15趟可选。"
    assert any("6点09分那趟，38.5元。" in p for p in parts)
    assert phrases("好，我查一下。") == ["好，我查一下。"]


def test_mic_waits_through_a_breath_but_not_a_whole_second():
    import asyncio

    from playwright.async_api import async_playwright

    from rail_demo.__main__ import start

    async def run():
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(channel="chrome", headless=True)
            ctx = await browser.new_context()
            await ctx.route("https://**/*", lambda r: r.fulfill(body="<h1>测试</h1>"))
            a = await start(ctx)
            u = a.ui
            try:
                await a.opening
                await u.evaluate("""() => {
                    const ctx = new AudioContext();
                    navigator.mediaDevices.getUserMedia = async () => ctx.createMediaStreamDestination().stream;
                    window.clips = [];
                    window.rail = async (name, data) => {
                        if (name === "audio") clips.push(atob(data).length / 2);
                        return "";
                    };
                }""")
                await u.click("#mic")
                await u.wait_for_function("()=>processor?.port.onmessage")
                # 按 64 毫秒一帧送入两段语音，中间停顿 256 毫秒。
                interim = await u.evaluate("""()=>{
                  const send=(v,n)=>{for(let i=0;i<n;++i)processor.port.onmessage({data:new Float32Array(1024).fill(v)})};
                  processor.clear();
                  quiet();
                  send(.12,10);send(0,4);send(.1,8);send(0,8);
                  return recognitionBusy;
                }""")
                assert interim == 1
                await u.wait_for_function("()=>recognitionBusy===0")
                clips = await u.evaluate("clips")
                assert len(clips) == 1 and clips[0] >= 22 * 1024
                # 前半句已经识别完，旅客又接着说。只有完整的要求能触发回复。
                result = await u.evaluate("""async()=>{
                  processor.clear();
                  const send=(v,n)=>{for(let i=0;i<n;++i)processor.port.onmessage({data:new Float32Array(1024).fill(v)})};
                  let calls=0;
                  const replies=[];
                  window.rail=async(name,data)=>{
                    if(name==="audio")return ++calls===1?"上午出发":"上午出发，最多四十块钱";
                    if(name==="text")replies.push(data);
                  };
                  send(.12,22);send(0,3);await Promise.resolve();
                  const early=calls;
                  send(.12,10);send(0,7);await queue;
                  return [early,calls,replies]
                }""")
                assert result == [1, 2, ["上午出发，最多四十块钱"]]
                # 真正停止播放时仍要挡住扬声器回声，重复清理也不能把保护提前解除。
                assert await u.evaluate("""()=>{
                  speaking=true;quiet();const until=playingUntil;
                  quiet();return until>performance.now()&&playingUntil===until
                }""")
            finally:
                await a.close()
                await browser.close()

    asyncio.run(run())


def test_short_speech_uses_ready_local_recognizer_and_keeps_whisper_fallback(monkeypatch):
    import numpy as np

    from rail_demo.__main__ import Speech

    monkeypatch.delenv("RAIL_TEXT_ONLY", raising=False)
    s = Speech()
    seen = []

    class Stream:
        def accept_waveform(self, rate, samples):
            seen.append((rate, len(samples)))

    class Reader:
        def create_stream(self):
            return Stream()

        def decode_stream(self, stream):
            from types import SimpleNamespace

            stream.result = SimpleNamespace(text="上午出发，最多40块钱。")

    s.quick = Reader()
    s.loaded = True
    s.engine.transcribe_pcm = lambda pcm: "慢速识别"
    data = np.full(8000, 1000, dtype=np.int16).tobytes()
    assert s.decode(data) == "上午出发，最多40块钱。"
    assert seen == [(16000, 8000)]
    assert s.decode(b"") == ""
    s.quick = None
    assert s.decode(data) == "慢速识别"
    monkeypatch.setenv("RAIL_TEXT_ONLY", "1")
    import pytest

    with pytest.raises(RuntimeError):
        s.decode(data)


def test_missing_punctuation_after_date_never_creates_departure():
    from rail_demo.trip import parse

    for phrase in ("明天啊想去苏州。", "后天呀我想去杭州。", "今天呢想去青岛"):
        trip = parse(Trip(), phrase)
        assert not trip.src and trip.dst in ("苏州", "杭州", "青岛")
    assert parse(Trip(), "明天从阿城到哈尔滨").src == "阿城"


def test_compare_departures_like_a_conversation_without_losing_order_or_fares():
    t = Trip(src="前湾", dst="松江", day="2026-12-26", seat="二等座")
    one = dict(
        src=t.src, dst=t.dst, day=t.day, seat=t.seat, state="有票", code="C12", dep=571, arr=620, price=2550
    )
    two = dict(one, code="D72", dep=585, arr=650, price=2700)
    three = dict(one, code="G10", dep=615, arr=680)
    b = panel(t, [one, two, three])
    msg = b["message"]
    assert "趟可选" not in msg and ("早点" in msg or "早一点" in msg)
    assert (
        msg.index("9点31分")
        < msg.index("25.5元")
        < msg.index("9点45分")
        < msg.index("27元")
        < msg.index("10点15分")
    )
    assert "也" in msg[msg.index("10点15分") :] and msg.count("25.5元") == 2
    assert b["count"] == 3 and b["listen"] == ["C12", "D72", "G10"]
    tied = panel(t, [one, dict(two, dep=571)])["message"]
    assert "C12" in tied and "D72" in tied and "早点" not in tied
    t.rank = "低价"
    cheaper = panel(t, [one, dict(two, price=2000)])
    assert cheaper["listen"] == ["D72", "C12"]
    assert "早点" not in cheaper["message"].split("。")[0] and "晚点" not in cheaper["message"]


def test_tts_reuses_only_identical_sentences_and_never_leaks_more(monkeypatch):
    import numpy as np

    from rail_demo.voice import Narrator

    calls = []

    class Reader:
        def render(self, text, speed):
            calls.append(text)
            return np.array([0.23])

    voice = Narrator()
    monkeypatch.setattr(voice, "load", lambda: Reader())
    one = "八点走，45元。"
    other = "八点走，46元。"
    voice.read(one)["more"] = True
    assert "more" not in voice.read(one)
    voice.read(other)
    assert calls == [one, other]


def test_prepare_next_answers_uses_current_choices_only():
    from types import SimpleNamespace

    from rail_demo.__main__ import Assistant
    from rail_demo.voice import phrases

    t = Trip(src="南港", dst="河口", day="2026-12-23")
    r = dict(
        src=t.src, dst=t.dst, day=t.day, dep=571, arr=690, code="D1", seat="二等座", state="有票", price=3700
    )
    rows = [r, dict(r, dep=600, arr=740, code="D2", price=3100), dict(r, seat="一等座", price=5100)]
    a = Assistant(None, SimpleNamespace(on=lambda event, handler: None))
    a.phase = "watch"
    a.trip = t
    a.latest = dict(rows=rows)
    a.board = panel(t, rows)
    t2 = Trip(src=t.src, dst=t.dst, day=t.day, seat="二等座")
    first = phrases(panel(t2, rows)["message"])[0]
    assert first in a.upcoming()
    a.trip = t2
    a.board = panel(t2, rows)
    assert all(phrases(panel(t2, rows, code)["message"])[0] in a.upcoming() for code in ("D1", "D2"))
    a.phase = "login"
    assert not a.upcoming()


def test_beginning_to_speak_interrupts_nonessential_work():
    import asyncio
    from types import SimpleNamespace

    from rail_demo.__main__ import UI, Assistant

    async def run():
        ui = SimpleNamespace(main_frame=object(), url=UI)
        a = Assistant(ui, SimpleNamespace(on=lambda *args: None))
        a.phase = "watch"
        pending = asyncio.create_task(asyncio.sleep(2))
        a.prefetch = pending
        try:
            await a.event({"frame": ui.main_frame}, "listening", True)
            await asyncio.sleep(0)
            assert pending.cancelled() and a.mirror.transcribing
            await a.event({"frame": ui.main_frame}, "listening", False)
            assert not a.mirror.transcribing
        finally:
            pending.cancel()
            await a.close()

    asyncio.run(run())
