"""只在测试中提供离线网页片段。正式入口始终打开官网。"""

import asyncio

import pytest
from playwright.async_api import async_playwright

from rail_demo.__main__ import start
from rail_demo.browser import SEARCH, Handoff, Tickets, parse_live
from rail_demo.test_rail import example


def test_budget_depends_on_an_exact_price():
    t = example()
    cells = ["北京南", "上海虹桥", "G1", "08:00", "13:00", "当日到达", "有"]
    for price, cents in [
        ("¥600.00", 60000),
        ("￥560.5", 56050),
        ("¥500起", None),
        ("¥525 至 ¥600", None),
        ("", None),
    ]:
        assert parse_live([cells + [price]], t)[0]["price"] == cents
    assert not parse_live([cells[:5] + ["次日到达", "有", "¥300"]], t)


def test_station_change_and_auto_submit():
    async def run():
        async with async_playwright() as pw:
            browser = await pw.chromium.launch(channel="chrome", headless=True)
            ctx = await browser.new_context()
            page = await ctx.new_page()
            t = example()
            await page.route(
                "**/*",
                lambda r: r.fulfill(
                    content_type="text/html; charset=utf-8",
                    body=f"""
            <input id="fromStationText" value="{t.src}"><input id="toStationText" value="{t.dst}">
            <input id="fromStation" value="A"><input id="toStation" value="B">
            <input id="train_date" value="{t.day}"><input id="autoSubmit" type="checkbox" checked>
            <button id="query_ticket" onclick="window.clicked=1">查询</button>
            <table><tbody id="queryLeftTable"></tbody></table>""",
                ),
            )
            await page.goto(SEARCH)
            session = Tickets(page, t)
            session.codes = {"from": "A", "to": "B"}
            assert await session.matches()
            with pytest.raises(Handoff, match="自动提交"):
                await session.search()
            await page.uncheck("#autoSubmit")
            await page.fill("#toStation", "C")
            with pytest.raises(Handoff, match="查询条件"):
                await session.search()
            assert not await page.evaluate("Boolean(window.clicked)")
            await page.fill("#toStation", "B")
            session.query_started = True
            with pytest.raises(Handoff, match="不重复"):
                await session.search()
            await page.fill("#train_date", "2028-09-11")
            with pytest.raises(Handoff, match="撤销"):
                await session.read()
            await browser.close()

    asyncio.run(run())


def with_offers(app):
    from rail_demo.booking import Directory

    app.directory = Directory([(n, "", "") for n in ("北京西", "上海虹桥", "南京南", "固安", "固安东")])
    app.searches = []

    class Session:
        async def read(self):
            base = dict(src=self.t.src, dst=self.t.dst, day=self.t.day, dep=501, arr=560, state="有票")
            return dict(
                rows=[
                    dict(base, code="G101", seat="二等座", price=3200),
                    dict(base, code="G105", seat="一等座", price=4500),
                ],
                best="G101",
            )

        def live_rows(self):
            return app.page.locator(".empty")

    async def drive(login, resume):
        assert not login and not resume
        app.searches.append(app.trip.day)
        app.session = Session()
        app.session.t = app.trip
        async with app.changes:
            await app.update()

    app.drive = drive


def test_left_panel_and_text():
    async def run():
        async with async_playwright() as pw:
            b = await pw.chromium.launch(channel="chrome", headless=True)
            c = await b.new_context(viewport={"width": 1440, "height": 900})
            await c.route(
                "https://**/*",
                lambda r: r.fulfill(content_type="text/html; charset=utf-8", body="<h1>测试</h1>"),
            )
            a = await start(c)
            try:
                await a.opening
                with_offers(a)
                u = a.ui
                u.set_default_timeout(7000)
                await u.wait_for_selector("#screen:visible")
                assert (await u.locator("aside").bounding_box())["width"] <= 720
                assert (await u.locator("#screen").bounding_box())["width"] >= 720
                assert await u.is_disabled("#go")
                await u.click("#example")
                await u.wait_for_selector("#go:enabled")
                await u.fill("#text", "预算改成五百元，不想候补。")
                await u.click("#send")
                await u.locator("#summary", has_text="预算 500 元").wait_for()
                assert not a.trip.wait
                for msg in ["预算改成六元", "改成一等座"]:
                    await u.fill("#text", msg)
                    await u.click("#send")
                    await u.locator("#heard", has_text=msg).wait_for()
                    assert await u.is_disabled("#go") and await u.is_disabled("#public")
                await u.fill("#text", "六百元")
                await u.click("#send")
                await u.wait_for_selector("#go:enabled")
                assert a.trip.cap == 60000 and a.trip.seat == "一等座"
                await u.click("#large")
                assert (await u.locator("#screen").bounding_box())["width"] == 1440
                await u.keyboard.press("Escape")
                await u.click("#stop")
                await u.wait_for_selector("#screen", state="hidden")
                await u.click("#resume")
                await u.wait_for_selector("#screen:visible")
                await u.click("#clear")
                await u.wait_for_selector("#go:disabled")
                assert not a.trip.src
            finally:
                await a.close()
                await b.close()

    asyncio.run(run())


def test_microphone_errors_have_distinct_remedies():
    async def run():
        async with async_playwright() as pw:
            b = await pw.chromium.launch(channel="chrome", headless=True)
            c = await b.new_context()
            await c.route(
                "https://**/*",
                lambda r: r.fulfill(content_type="text/html; charset=utf-8", body="<h1>测试</h1>"),
            )
            a = await start(c)
            try:
                await a.opening
                with_offers(a)
                u = a.ui
                await u.click("#example")
                await u.wait_for_selector("#go:enabled")
                for code, fragment in [
                    ("NotFoundError", "没有找到"),
                    ("NotReadableError", "占用"),
                    ("NotAllowedError", "地址栏"),
                ]:
                    await u.evaluate(
                        "code=>{navigator.mediaDevices.getUserMedia=async()=>{throw new DOMException('test',code)}}",
                        code,
                    )
                    await u.click("#mic")
                    await u.wait_for_timeout(120)
                    assert fragment in await u.locator("#answer").inner_text()
                    assert await u.locator("#mic").get_attribute("aria-pressed") == "false"
                    assert (a.trip.src, a.trip.dst) == ("南京南", "上海虹桥") and not a.trip.cap
            finally:
                await a.close()
                await b.close()

    asyncio.run(run())


def test_partial_route_and_weekend_choice(monkeypatch):
    from rail_demo import trip
    from rail_demo.test_rail import TODAY

    monkeypatch.setattr(trip, "today", lambda: TODAY)

    async def run():
        async with async_playwright() as pw:
            b = await pw.chromium.launch(channel="chrome", headless=True)
            c = await b.new_context()
            await c.route(
                "https://**/*",
                lambda r: r.fulfill(content_type="text/html; charset=utf-8", body="<h1>测试</h1>"),
            )
            a = await start(c)
            try:
                await a.opening
                with_offers(a)
                u = a.ui
                u.set_default_timeout(3500)
                for s in ["这周末我要去固安", "这周末呀"]:
                    await u.fill("#text", s)
                    await u.click("#send")
                    await u.locator("#heard", has_text=s).wait_for()
                    assert "12月26日" in await u.locator("#answer").inner_text()
                    assert await u.locator("#summary").is_visible()
                    assert "固安" in await u.locator("#summary").inner_text()
                    assert await u.is_disabled("#go") and await u.is_disabled("#public")
                assert await u.locator("#answer legend").all_text_contents() == ["行程"]
                assert await u.locator("#answer button").count() == 4
                await u.get_by_role("button", name="固安站", exact=True).click()
                await u.wait_for_function("()=>!view.trip.dst_options.length")
                assert "席别" not in await u.locator("#answer").inner_text()
                await u.fill("#text", "后者，上午，北京西出发，二等座，最多一百元")
                await u.click("#send")
                await u.wait_for_selector("#go:enabled")
                assert a.trip.src == "北京西" and a.trip.dst == "固安" and a.trip.day == "2026-12-27"
                assert a.searches == ["2026-12-27"] and a.trip.seat == "二等座" and a.trip.cap == 10000
                await u.locator("#answer button", has_text="G101").click()
                await u.locator("#status", has_text="已选车次").wait_for()
                assert a.selected == "G101" and len(a.searches) == 1
            finally:
                await a.close()
                await b.close()

    asyncio.run(run())


def test_spoken_guide_and_stop(monkeypatch):
    from rail_demo import trip
    from rail_demo.test_rail import TODAY

    monkeypatch.setattr(trip, "today", lambda: TODAY)

    async def run():
        async with async_playwright() as pw:
            b = await pw.chromium.launch(channel="chrome", headless=True)
            c = await b.new_context()
            await c.route(
                "https://**/*",
                lambda r: r.fulfill(content_type="text/html; charset=utf-8", body="<h1>测试</h1>"),
            )
            a = await start(c)
            u = a.ui
            try:
                await a.opening
                with_offers(a)
                # 没有可用的自然声音时，系统朗读仍应支持完整对话。
                a.narrator.ready = False
                await u.evaluate("""() => {
                    window.lines=[];
                    speechSynthesis.getVoices=()=>[{lang:"zh-CN",localService:true,name:"本机"}];
                    window.SpeechSynthesisUtterance = class {constructor(text){this.text=text}};
                    speechSynthesis.speak=u=>lines.push(u.text);
                }""")
                await a.handle("text", "我要去固安")
                assert await u.evaluate("lines.length") == 0
                await a.handle("clear", "")
                await u.evaluate("mic=new MediaStream()")
                for text in ["我要去固安", "这周末呀", "周六，北京西出发", "去固安东"]:
                    await a.handle("text", text)
                await a.worker
                lines = await u.evaluate("lines")
                assert "固安站" in lines[0] and "固安东站" in lines[0] and "预算" not in lines[0]
                assert "周六" in lines[1] and "周日" in lines[1]
                assert "席别" not in lines[2] and "出发" not in lines[2]
                assert "32元" in lines[-1] and "45元" in lines[-1] and await u.evaluate("!!mic")
                await a.handle("text", "第一种")
                await a.handle("text", "一百块以内，最好靠窗")
                assert a.trip.cap == 10000 and a.trip.window and a.trip.seat == "二等座"
                await a.handle("text", "第一趟")
                assert a.selected == "G101" and len(a.searches) == 1
                assert "选的是" in await u.evaluate("lines.at(-1)")
                token = a.revision
                await a.handle("text", "改成周日，上午走")
                await a.worker
                assert a.searches == ["2026-12-26", "2026-12-27"] and not a.selected
                assert (a.trip.first, a.trip.last) == (360, 719)
                await a.handle("pick", dict(revision=token, reply="G101"))
                assert not a.selected
                await u.click("#speak")
                muted = await u.evaluate("lines.length")
                await a.handle("text", "第一趟")
                assert await u.evaluate("lines.length") == muted
                await u.click("#speak")
                await a.handle("stop", "")
                assert await u.evaluate("mic===null")
                await a.render("请核价", "watch")
                assert await u.evaluate("lines.length") == muted
            finally:
                await a.close()
                await b.close()

    asyncio.run(run())


def test_new_reply_rechecks_fares_without_waiting_for_a_second_screenshot():
    async def run():
        async with async_playwright() as pw:
            b = await pw.chromium.launch(channel="chrome", headless=True)
            p = await b.new_page()
            t = example()
            await p.route(
                "**/*",
                lambda r: r.fulfill(
                    content_type="text/html; charset=utf-8",
                    body=f"""
            <input id="fromStationText" value="{t.src}"><input id="toStationText" value="{t.dst}">
            <input id="fromStation" value="A"><input id="toStation" value="B"><input id="train_date" value="{t.day}">
            <table><tbody id="queryLeftTable"><tr id="ticket_42">
            <td><a class="number">G123</a><div class="cdz"><strong>{t.src}</strong><strong>{t.dst}</strong></div>
            <div class="cds"><strong>08:32</strong><strong>09:42</strong></div><div class="ls"><span>当日到达</span></div></td>
            <td id="ZE_42" aria-label="G123次列车，二等座票价30元，余票有">有</td></tr></tbody></table>""",
                ),
            )
            await p.goto(SEARCH)
            session = Tickets(p, t)
            session.query_started = True
            session.codes = {"from": "A", "to": "B"}
            shots = []
            capture = p.screenshot

            async def shot(**kw):
                shots.append(True)
                return await capture(**kw)

            p.screenshot = shot
            assert (await session.read())["rows"][0]["price"] == 3000
            assert not shots
            await session.read()
            assert shots
            shots.clear()
            await p.locator("#ZE_42").evaluate(
                "e=>e.setAttribute('aria-label','G123次列车，二等座票价42元，余票有')"
            )
            session.oldrows = None
            assert (await session.read())["rows"][0]["price"] == 4200 and not shots
            await p.fill("#train_date", "2027-02-02")
            with pytest.raises(Handoff):
                await session.read()
            await b.close()

    asyncio.run(run())


def test_recheck_prices_on_changed_cells_only():
    async def run():
        async with async_playwright() as pw:
            b = await pw.chromium.launch(channel="chrome", headless=True)
            p = await b.new_page()
            t = example()
            await p.set_content(f"""<table><tbody id="queryLeftTable"><tr id="ticket_1">
            <td><a class="number">G9</a><div class="cdz"><strong>{t.src}</strong><strong>{t.dst}</strong></div>
            <div class="cds"><strong>08:32</strong><strong>09:42</strong></div><div class="ls"><span>当日到达</span></div></td>
            <td id="ZE_1" aria-label="G9次列车，二等座票价42元，余票有">有</td></tr></tbody></table>""")
            service = Tickets(p, t)
            first = await service.table()
            assert first[0]["price"] == 4200 and first[0]["state"] == "有票"
            assert await service.table() is first
            await p.locator("#ZE_1").evaluate("td=>td.innerText='候补'")
            assert (await service.table())[0]["state"] == "候补"
            await p.locator("#ZE_1").evaluate(
                "td=>td.setAttribute('aria-label','G9次列车，二等座票价51元，余票候补')"
            )
            assert (await service.table())[0]["price"] == 5100
            await p.locator("#ticket_1").evaluate("tr=>tr.style.visibility='hidden'")
            assert await service.table() == []
            await b.close()

    asyncio.run(run())
