"""从用户的地点、当天可见报价到选择。测试数据只在测试里构造。"""

import asyncio
from datetime import date

from playwright.async_api import async_playwright

from rail_demo import browser
from rail_demo.booking import Directory, summarize
from rail_demo.stations import match_places
from rail_demo.trip import Trip, parse

TODAY = date(2026, 12, 22)
CAT = Directory(
    [
        ("澄湖东", "澄湖", "chenghudong"),
        ("青岩", "青岩", "qingyan"),
        ("北港", "青岩", "beigang"),
        ("远山", "新州", "yuanshan"),
        ("远山北", "新州", "yuanshanbei"),
        ("临安", "新州", "linan"),
    ]
)


def change(t, s, cat=CAT):
    return match_places(parse(t, s, TODAY, cat), t, s, cat)


def test_lookup_before_asking():
    t = change(Trip(), "明天从澄湖到青岩")
    assert t.src == "澄湖东" and t.dst_options == ("青岩", "北港")
    assert "青岩站" in t.question() and "北港站" in t.question()
    assert "预算" not in t.question() and "席别" not in t.question()
    t = change(t, "第二个")
    assert (t.src, t.dst) == ("澄湖东", "北港") and not t.question()
    assert not t.seat and not t.cap
    assert change(t, "改到周六").dst == "北港"


def test_area_is_not_an_exact_terminal():
    t = change(Trip(), "我要去远山")
    assert t.dst_options == ("远山", "远山北") and not t.src
    t = change(t, "远山北站")
    assert not t.src and t.dst == "远山北" and not t.dst_options
    t = change(Trip(), "明天从青岩站到远山站")
    assert not t.question() and t.dst == "远山"
    assert change(Trip(), "从澄湖到不存在城").place_error
    assert change(Trip(), "明天从澄湖到青岩", None).place_error


def test_prices_are_per_service_and_category():
    base = dict(
        src="东岸", dst="西岸", day="2026-12-23", dep=375, seat="普通舱", code="A7", state="有票", price=2800
    )
    offers = [
        base,
        base,
        dict(base, code="A8", price=4050),
        dict(base, code="A9", price=None),
        dict(base, code="A6", state="候补", price=900),
        dict(base, seat="头等舱", price=6600),
        dict(base, seat="无票区", state="无票"),
    ]
    groups = summarize(offers)
    assert [(g.name, g.low, g.high, g.count, g.wait, g.pending) for g in groups] == [
        ("普通舱", 2800, 4050, 2, 1, 1),
        ("头等舱", 6600, 6600, 1, 0, 0),
    ]


def test_browser_reads_offers_without_expanding_or_requiring_seat():
    async def run():
        async with async_playwright() as pw:
            b = await pw.chromium.launch(channel="chrome", headless=True)
            page = await b.new_page()
            await page.set_content("""<table><tbody id="queryLeftTable"><tr id="ticket_42">
            <td><a class="number">D731</a><div class="cdz"><strong>甲城</strong><strong>乙城</strong></div>
            <div class="cds"><strong>08:32</strong><strong>09:42</strong></div><div class="ls"><span>当日到达</span></div></td>
            <td id="ZE_42" aria-label="D731次列车，二等座票价30.5元，余票有">有</td>
            <td id="ZY_42" aria-label="D731次列车，一等座票价57元，余票候补">候补</td>
            <td id="SWZ_42" aria-label="D732次列车，商务座票价80元，余票2">2</td>
            <td id="YZ_42" aria-label="D731次列车，软座票价12元，余票有">有</td></tr></tbody></table>""")
            t = Trip(src="甲城", dst="乙城", day="2026-12-23")
            rows = await browser.Tickets(page, t).table()
            found = {r["seat"]: (r["price"], r["state"]) for r in rows}
            assert found["二等座"] == (3050, "有票") and found["一等座"] == (5700, "候补")
            assert found["商务座"][0] is None and found["硬座"][0] is None
            await b.close()

    asyncio.run(run())


def test_options_stay_with_trip_and_price():
    from rail_demo.options import panel, resolve_reply

    t = Trip(src="东港", dst="西港", day="2026-12-23")
    r = dict(
        src=t.src, dst=t.dst, day=t.day, dep=550, arr=640, code="D1", seat="二等座", state="有票", price=3700
    )
    rows = [
        r,
        r,
        dict(r, day="2026-12-24", price=400),
        dict(r, dst="北港", price=100),
        dict(r, code="D2", price=None),
        dict(r, code="D3", price=2100, state="候补"),
        dict(r, code="G9", seat="一等座", price=6400),
    ]
    b = panel(t, rows)
    assert b["listen"] == ["二等座", "一等座"] and "37元" in b["message"] and "64元" in b["message"]
    assert resolve_reply(b["listen"], "便宜的") == "二等座"
    t.cap = 4000
    b = panel(t, rows)
    assert b["listen"] == ["D1"] and resolve_reply(b["listen"], "第二趟") is None
    assert panel(t, rows, "D1")["selected"] == "D1"
    t.cap = 3000
    assert not panel(t, rows, "D1")["selected"] and not panel(t, rows)["trains"]
    t.cap = 0
    assert "待核" in panel(t, [rows[4]])["categories"][0]["label"]
    assert not panel(t, [rows[5]])["trains"]


def test_same_service_conflicting_prices_are_unconfirmed():
    from rail_demo.options import panel

    t = Trip(src="南港", dst="河口", day="2026-12-23")
    r = dict(
        src=t.src, dst=t.dst, day=t.day, dep=550, arr=640, code="D1", seat="二等座", state="有票", price=3700
    )
    assert not panel(t, [r, dict(r, price=4600)])["trains"]
    assert not panel(t, [r, dict(r, state="候补")])["trains"]


def test_ordinal_needs_one_current_question():
    t = change(Trip(), "这周末去青岩")
    assert t.day_choices and t.dst_options
    t = change(t, "第二个")
    assert t.day_choices and t.dst_options and not t.day
    t = change(t, "北港站")
    assert t.dst == "北港" and not t.src
    assert change(t, "后者").day == "2026-12-27"


def test_directory_uses_provider_region_and_rejects_invalid():
    from rail_demo.stations import station_directory

    d = station_directory("@a|春城|ABC|chuncheng|a|1|10|春城|||@b|林港|DEF|lingang|b|2|10|春城|||")
    assert d.choices("春城") == ("春城", "林港")
    assert station_directory("@a|春城|ABC|chuncheng|a|1|10|春城|||@bad") is None


def test_numeric_spoken_classes_keep_price_separate():
    for s, seat in (("2等作吧", "二等座"), ("1等座", "一等座"), ("二等坐", "二等座"), ("２等做", "二等座")):
        t = parse(Trip(), s, TODAY)
        assert t.seat == seat and not t.cap
    assert parse(Trip(), "预算一百二十元", TODAY).cap == 12000


def test_spoken_options_include_alternatives_in_order():
    from rail_demo.options import panel

    t = Trip(src="南港", dst="河口", day="2026-12-23", seat="二等座")
    r = dict(
        src=t.src, dst=t.dst, day=t.day, dep=550, arr=640, code="D1", seat=t.seat, state="有票", price=3700
    )
    rows = [r, dict(r, code="D2", dep=560, arr=650, price=3000)]
    b = panel(t, rows)
    assert b["listen"] == ["D1", "D2"]
    assert "9点10分" in b["message"] and "9点20分" in b["message"]
    assert b["message"].index("37元") < b["message"].index("30元")
    assert panel(parse(t, "便宜的", TODAY), rows)["listen"] == ["D2", "D1"]
