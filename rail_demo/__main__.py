"""本机购票对话。网页只向本进程发送用户操作，不启动对外服务。"""

import asyncio
import base64
import os
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict, replace
from functools import partial
from pathlib import Path
from threading import Lock
from urllib.parse import urlsplit

import numpy as np
from playwright.async_api import Error as BrowserError
from playwright.async_api import async_playwright

from reflexdive.audio.stt import LocalWhisperSTT

from .browser import HERE, RECIPE, Handoff, Tickets
from .mirror import HOME, Mirror
from .options import panel, resolve_reply
from .prepare import QUICK, correct
from .stations import match_places, station_directory
from .trip import Trip, control, day_label, parse
from .voice import Narrator, phrases

# 提供稳定的本地来源以支持 Chrome 的独立音频线程，不监听任何端口。
ORIGIN = "http://127.0.0.1:48961/"
UI = ORIGIN + "index.html"


async def assets(route):
    paths = {ORIGIN + name: HERE / name for name in ("index.html", "style.css", "app.js")}
    asset = paths.get(route.request.url)
    if asset is None:
        await route.abort()
    else:
        await route.fulfill(path=asset)


class Speech:
    def __init__(self):
        self.lock = Lock()
        self.engine = LocalWhisperSTT()
        self.loaded = False
        self.quick = None
        self.prepared = False

    def prepare(self):
        with self.lock:
            if self.prepared or os.getenv("RAIL_TEXT_ONLY") == "1":
                return
            self.prepared = True
            if self.quick is not None:
                return
            try:
                root = Path(os.environ["REFLEXDIVE_MODELS_DIR"]) / "sensevoice-int8"
                if not all(correct(root / name, QUICK) for name in QUICK):
                    return
                import sherpa_onnx

                self.quick = sherpa_onnx.OfflineRecognizer.from_sense_voice(
                    model=str(root / "model.int8.onnx"),
                    tokens=str(root / "tokens.txt"),
                    num_threads=2,
                    language="zh",
                    use_itn=True,
                )
            except Exception as exc:
                print("快速识别不可用，改用本机 Whisper", type(exc).__name__, flush=True)

    def decode(self, data):
        if os.environ.get("RAIL_TEXT_ONLY") == "1":
            raise RuntimeError("模型未通过校验")
        if len(data) < 3200:
            return ""
        self.prepare()
        with self.lock:
            if self.quick is not None:
                try:
                    samples = np.frombuffer(data, dtype="<i2").astype(np.float32) / 32768
                    stream = self.quick.create_stream()
                    stream.accept_waveform(16000, samples)
                    self.quick.decode_stream(stream)
                    text = stream.result.text.strip()
                    if text:
                        return text
                except Exception as exc:
                    self.quick = None
                    print("快速识别中断，改用本机 Whisper", type(exc).__name__, flush=True)
            if not self.loaded:
                self.engine.ensure_loaded()
                # 短中文回复容易被识别为其他语言。限定本次识别语言，保留 Dive 的采样与补静音逻辑。
                recognizer = self.engine._asr
                recognizer.recognize = partial(recognizer.recognize, language="zh")
                self.loaded = True
            return self.engine.transcribe_pcm(data)


CHECKING = "好，我查一下。"


def still_available(n):
    if n == 1:
        return "刚才那趟就合适。"
    return "刚才那" + ("两" if n == 2 else "三") + "趟都合适。"


class Assistant:
    def __init__(self, ui, page):
        self.ui, self.page = ui, page
        self.speech = Speech()
        self.narrator = Narrator()
        self.speaker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="rail-voice")
        self.prefetch = None
        self.line = ""
        self.trip = Trip()
        self.session = None
        self.worker = None
        self.latest = None
        self.phase = "draft"
        self.changes = asyncio.Lock()
        self.mirror = Mirror(page, ui)
        self.mirroring = None
        self.logged_in = False
        self.opening = None
        self.directory = self.board = None
        self.selected = ""
        self.offset = self.revision = 0

    async def read(self, text):
        return await asyncio.get_running_loop().run_in_executor(self.speaker, self.narrator.read, text)

    async def prepare_audio(self):
        if os.getenv("RAIL_TEXT_ONLY") == "1":
            return
        await asyncio.gather(
            asyncio.to_thread(self.speech.prepare),
            self.prime([Trip().questions()["行程"]["src"], CHECKING, Trip().questions()["行程"]["dst"]]),
        )

    async def prime(self, lines):
        if not self.narrator.ready:
            return
        for line in lines:
            try:
                await self.read(line)
            except Exception as exc:
                print("未能提前准备语音。", type(exc).__name__, flush=True)
                return

    def upcoming(self):
        # 只预备当前选项对应的首句。回答时仍重新核对网页、选项和完整句子。
        if self.phase != "watch" or not self.board or self.selected or not self.latest:
            return []
        choices = self.board["trains"]
        if choices:
            return [still_available(len(choices))] + [
                phrases(panel(self.trip, self.latest["rows"], item["reply"])["message"])[0]
                for item in choices
            ]
        return [
            phrases(panel(replace(self.trip, seat=seat), self.latest["rows"])["message"])[0]
            for seat in self.board["listen"][:3]
        ]

    def cancel_prefetch(self):
        if self.prefetch:
            self.prefetch.cancel()
            self.prefetch = None

    async def render(self, message="", phase=None, utterance=""):
        if phase:
            self.phase = phase
        self.cancel_prefetch()
        self.revision += 1
        self.line = message if RECIPE.speak and self.phase not in ("login", "working") else ""
        payload = dict(
            revision=self.revision,
            natural=self.narrator.ready,
            board=self.board if self.phase == "watch" else None,
            trip=asdict(self.trip),
            groups=self.trip.questions(),
            dates=[day_label(d) for d in self.trip.day_choices],
            summary=self.trip.summary(),
            question=self.trip.question(),
            phase=self.phase,
            message=message,
            said=utterance,
            speak=RECIPE.speak,
            loggedIn=self.logged_in,
        )
        if not self.ui.is_closed():
            await self.ui.evaluate("data=>window.render(data)", payload)

    async def halt(self):
        if self.worker:
            self.worker.cancel()
            await asyncio.gather(self.worker, return_exceptions=True)
            self.worker = None
        self.latest = self.session = self.board = None
        self.selected = ""
        self.offset = 0

    async def close(self):
        self.cancel_prefetch()
        await self.halt()
        if self.opening:
            self.opening.cancel()
            await asyncio.gather(self.opening, return_exceptions=True)
        if self.mirroring:
            self.mirroring.cancel()
            await asyncio.gather(self.mirroring, return_exceptions=True)

        self.speaker.shutdown(wait=False, cancel_futures=True)

    async def event(self, source, action, data=""):
        if source["frame"] != self.ui.main_frame or self.ui.url != UI:
            return None
        if action == "narrate":
            revision, part = (data.get("revision"), data.get("part")) if isinstance(data, dict) else (data, 0)
            if not self.narrator.ready or revision != self.revision or not self.line:
                return None
            pieces = phrases(self.line)
            if type(part) is not int or not 0 <= part < len(pieces):
                return None
            try:
                result = await self.read(pieces[part])
                if part + 1 < len(pieces):
                    result["more"] = True
                elif self.revision == revision and self.phase == "watch":
                    self.cancel_prefetch()
                    self.prefetch = asyncio.create_task(self.prime(self.upcoming()))
                return result if revision == self.revision else None
            except Exception as exc:
                print("本句改用本机系统语音", type(exc).__name__, flush=True)
                return None
        if action == "listening":
            self.mirror.transcribing = data is True and self.phase != "login"
            if self.mirror.transcribing:
                self.cancel_prefetch()
            return
        if action == "audio":
            self.cancel_prefetch()
            self.mirror.transcribing = False
            if self.phase == "login" or not isinstance(data, str) or len(data) > 800000:
                return ""
            try:
                self.mirror.transcribing = True
                pcm = base64.b64decode(data, validate=True)
                return await asyncio.to_thread(self.speech.decode, pcm)
            except Exception as e:
                print("语音模块未就绪", type(e).__name__, flush=True)
                return None
            finally:
                self.mirror.transcribing = False
        if action == "scroll":
            if isinstance(data, (float, int)) and await self.mirror.allowed():
                await self.page.evaluate("dy=>window.scrollBy(0,dy)", max(-2000, min(2000, data)))
            return
        async with self.changes:
            try:
                await self.handle(action, data)
            except (BrowserError, Handoff) as e:
                await self.failure(e)

    async def failure(self, e):
        self.board = self.latest = None
        message = (
            str(e) if isinstance(e, Handoff) else "官网暂时不可用，请检查原页和网络。未重复查询或提交订单。"
        )
        if not self.ui.is_closed():
            await self.render(message, "paused")

    async def handle(self, action, data):
        if action == "focus":
            await self.page.bring_to_front()
            return
        utterance = ""
        if action == "pick":
            if not isinstance(data, dict) or data.get("revision") != self.revision:
                return
            action, data = "text", data.get("reply")
        if action == "text":
            if not isinstance(data, str) or not data.strip() or len(data) > 500:
                return
            utterance = data.strip()
            action = control(utterance)
            if action == "edit":
                if self.phase not in ("login", "working"):
                    await self.edit(utterance)
                return
        if action in ("stop", "clear", "home"):
            await self.halt()
            if action == "stop":
                self.mirror.enabled = False
                await self.mirror.show("", "已停止镜像。点左侧“恢复镜像”可继续查看。")
                await self.render("查询和镜像已停止。行程已保留。", "paused", utterance)
            elif action == "home":
                if self.opening:
                    self.opening.cancel()
                self.opening = asyncio.create_task(self.home())
            else:
                self.trip = Trip()
                await self.render("已清空行程。想从哪里出发？", "draft")
            return
        if action == "resume":
            self.mirror.enabled = True
            await self.render("已恢复镜像。请确认行程后再查询。", "draft")
            return
        if action not in ("go", "continue", "public"):
            return
        if (
            self.phase in ("working", "quoting")
            or self.phase == "watch"
            and (action != "go" or self.logged_in or utterance)
        ):
            return
        if action == "continue" and self.phase != "login":
            return
        if self.phase == "login" and action == "go":
            return
        if not self.directory and not self.trip.question():
            await self.render("请先点官网首页加载车站目录。", "draft")
            return
        if self.trip.question():
            await self.render(self.trip.question(), "draft", utterance)
            return
        await self.halt()
        self.mirror.enabled = True
        login = action == "go" and not self.logged_in
        await self.render(
            "请本人在官网扫码，完成后回到镜像标签页。" if login else "正在官网填写车站和日期。",
            "working",
            utterance,
        )
        self.worker = asyncio.create_task(self.drive(login, action == "continue"))

    async def edit(self, utterance):
        if self.opening and not self.opening.done():
            await asyncio.shield(self.opening)
        old = self.trip
        reply = utterance
        if self.board and self.phase == "watch":
            entries = self.board["listen"]
            reply = resolve_reply(entries, utterance)
            if reply is None:
                await self.render("这组里没有这个选项，请再选一次。", "watch", utterance)
                return
            codes = [r["reply"] for r in self.board["trains"]]
            if reply in entries and "便宜" in utterance and reply.endswith("座"):
                reply += "，优先低价"
            if len(codes) == 1 and reply in ("就这趟", "就这个", "这趟", "好的", "可以"):
                reply = codes[0]
            elif len(entries) == 1 and reply in ("好", "好的", "可以", "要", "看看", "行"):
                reply = entries[0]
            if reply in codes or reply in [x["reply"] for x in self.board["more"]]:
                self.selected = reply if reply in codes else ""
                if not self.selected:
                    self.offset += 3 if reply == "下一组" else -3
                await self.update(utterance)
                return
        t = match_places(parse(old, reply, directory=self.directory), old, reply, self.directory)
        self.trip = t
        self.selected = ""
        self.offset = 0
        if t.question():
            await self.halt()
            await self.render(t.question(), "draft", utterance)
            return
        if (t.src, t.dst, t.day) == (old.src, old.dst, old.day) and self.phase in ("watch", "quoting"):
            if self.session:
                self.session.t = t
            if self.phase == "watch":
                await self.update(utterance)
            else:
                await self.render("正在查当天的票价和余票。", "quoting", utterance)
            return
        await self.halt()
        self.mirror.enabled = True
        await self.render(CHECKING, "quoting", utterance)
        self.worker = asyncio.create_task(self.drive(False, False))

    async def home(self):
        self.mirror.enabled = True
        self.directory = None
        catalog = []

        def collect(response):
            u = urlsplit(response.url)
            if (
                u.scheme == "https"
                and u.hostname == "www.12306.cn"
                and u.path.startswith("/index/script/core/common/station_name")
                and u.path.endswith(".js")
                and response.status == 200
            ):
                catalog.append(response)

        self.page.on("response", collect)
        try:
            await self.page.goto(HOME, wait_until="domcontentloaded", timeout=28000)
            if catalog:
                self.directory = station_directory(await catalog[-1].text())
            if self.directory and self.trip != Trip():
                self.trip = match_places(self.trip, self.trip, "", self.directory)
            if not self.directory:
                await self.render("官网车站目录暂未加载，请点官网首页重试。", "draft")
            elif self.trip != Trip():
                await self.render(self.trip.summary(), "draft")
            else:
                await self.render("想从哪儿出发，去哪里，哪天走？", "draft")
        except BrowserError as e:
            await self.failure(e)
        finally:
            self.page.remove_listener("response", collect)

    async def update(self, utterance=""):
        if utterance:
            self.session.oldrows = None
        result = await self.session.read()
        if result is None or not utterance and self.latest and result["rows"] == self.latest["rows"]:
            return
        changed = self.latest and result["rows"] != self.latest["rows"] and self.selected
        if changed:
            self.selected = ""
        self.latest = result
        previous = self.board
        self.board = panel(self.trip, result["rows"], self.selected, self.offset)
        self.selected = self.board["selected"]
        self.offset = self.board.get("offset", 0)
        msg = self.board["message"]
        if changed:
            msg = "官网结果有变化，请重新核对。" + msg
        elif (
            utterance
            and previous
            and not self.selected
            and self.board["trains"]
            and previous["trains"] == self.board["trains"]
            and previous.get("count") != self.board["count"]
        ):
            n = len(self.board["trains"])
            subject = still_available(n)
            question = "就选这趟吗？" if n == 1 else "你想坐哪趟？"
            msg = subject + question
            self.board["message"] = msg
        target = self.selected or (self.board["trains"] or [{"reply": result["best"]}])[0]["reply"]
        await self.render(msg, "watch", utterance)
        if target:
            await self.session.live_rows().evaluate_all(
                """(rows,code)=>{
                const found=rows.filter(r=>r.querySelector(".number")?.innerText.trim()===code);
                if(found.length===1)found[0].scrollIntoView({block:"center"});
            }""",
                target,
            )

    async def drive(self, login, resume):
        try:
            if self.opening and not self.opening.done():
                await asyncio.shield(self.opening)
            self.session = Tickets(self.page, self.trip)
            if login:
                self.mirror.enabled = False
                await self.mirror.show("", "扫码和核验请在官网原页完成。")
                await self.render("请本人在官网扫码。完成后回到这里点“已登录，继续”。", "login")
                await self.session.login()
                return
            await self.session.form()
            account = self.page.locator("#login_user")
            if resume or self.logged_in:
                if (
                    await account.count() != 1
                    or not await account.is_visible()
                    or "登录" in await account.inner_text()
                    or not (await account.inner_text()).strip()
                ):
                    self.logged_in = False
                    self.mirror.enabled = False
                    raise Handoff("未能确认登录。请重新扫码，或选择“直接查票”。")
                self.logged_in = True
            await self.session.fill()
            await self.session.search()
            async with self.changes:
                await self.update()
            while self.phase == "watch":
                await asyncio.sleep(RECIPE.interval)
                # 旅客说话时不启动额外轮询，回答前仍会读官网当前数据。
                if self.mirror.transcribing:
                    continue
                async with self.changes:
                    await self.update()
        except (BrowserError, Handoff) as e:
            await self.failure(e)
        except Exception as e:
            print("查询已暂停", type(e).__name__, flush=True)
            await self.failure(Handoff("无法确认页面内容，请重新核对。"))


async def start(ctx):
    page = await ctx.new_page()
    ui = await ctx.new_page()
    app = Assistant(ui, page)
    await ui.expose_binding("rail", app.event)
    await ui.route(ORIGIN + "**", assets)
    await ui.goto(UI)
    await app.render()
    await ui.bring_to_front()
    app.mirroring = asyncio.create_task(app.mirror.run())
    app.opening = asyncio.create_task(app.home())
    return app


async def main():
    async with async_playwright() as pw:
        browser = await pw.chromium.launch(channel="chrome", headless=False, args=["--window-size=1530,960"])
        ctx = await browser.new_context(no_viewport=True, locale="zh-CN", timezone_id="Asia/Shanghai")
        app = await start(ctx)
        warm = asyncio.create_task(app.prepare_audio())
        closed = asyncio.Event()
        app.ui.on("close", lambda _: closed.set())
        browser.on("disconnected", lambda _: closed.set())
        print("已打开官网原页和实时镜像。关闭镜像会停止监听，官网原页可继续使用。", flush=True)
        await closed.wait()
        await warm
        await app.close()
        if browser.is_connected() and ctx.pages:
            end = asyncio.Event()
            browser.on("disconnected", lambda _: end.set())
            ctx.on("page", lambda p: p.on("close", lambda _: end.set() if not ctx.pages else None))
            for p in ctx.pages:
                p.on("close", lambda _: end.set() if not ctx.pages else None)
            if ctx.pages:
                await end.wait()
        await browser.close()


if __name__ == "__main__":
    asyncio.run(main())
