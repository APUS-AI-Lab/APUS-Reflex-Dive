from datetime import date

import pytest

from rail_demo.trip import Trip, control, parse, rank

TODAY = date(2026, 12, 22)
TEXT = "2027年1月5日从北京南到上海虹桥，早上8点到10点出发，当天16点前到。只坐直达二等座，总价最多600元。优先早到，最好靠窗。没有票可以候补，不接受无座。"


def example():
    return parse(Trip(), TEXT, TODAY)


def test_dialogue():
    t = Trip()
    for s in [
        "帮我查二〇二七年一月五号从北京去上海虹桥的票，我一个人，早上八点到十点出发，下午四点前到",
        "北京南。只要直达二等座，五百以内，尽量靠窗",
        "等一下，预算改成六百，越早到越好。没票可以候补，不要无座",
    ]:
        t = parse(t, s, TODAY)
    assert (t.src, t.dst, t.day, t.first, t.last, t.by, t.cap, t.seat) == (
        "北京南",
        "上海虹桥",
        "2027-01-05",
        480,
        600,
        960,
        60000,
        "二等座",
    )
    assert t.wait and t.window and t.rank == "早到" and not t.question()
    assert example() == t


def test_revise():
    t = parse(example(), "预算改成五百五十元，改到一月六号，不候补", TODAY)
    assert t.cap == 55000 and t.day == "2027-01-06" and not t.wait and t.dst == "上海虹桥"
    assert parse(t, "到达站改成上海南", TODAY).dst == "上海南"
    assert parse(t, "出发站改成北京西", TODAY).src == "北京西"
    assert parse(t, "改成上午九点半到十一点", TODAY).first == 570
    assert parse(t, "十五号", TODAY).day == "2027-01-15"
    assert parse(t, "改成明天", TODAY).day == "2026-12-23"
    assert parse(t, "不要一等座", TODAY).seat == "二等座"
    assert parse(t, "改成一等座", TODAY).seat == "一等座"


@pytest.mark.parametrize(
    "bad",
    [
        "2027年二月三十号",
        "2026年1月5号",
        "必须靠窗",
        "我要两张票",
        "只能无座",
        "改成卧铺",
        "预算改成五百还是六百",
        "上午十点到八点出发",
    ],
)
def test_unsafe(bad):
    assert parse(example(), bad, TODAY).question()


def test_pause():
    assert control("停！") == "stop" and control("对，查吧。") == "go"
    assert control("别查了") == "stop"
    assert control("确认付款") != "go"


def test_options():
    t = example()
    assert [r["code"] for r in rank(t, sample(t, "normal"))[0]] == ["G9001", "G9003"]
    assert rank(t, sample(t, "rise"))[0][0]["code"] == "G9003"
    assert not rank(t, sample(t, "sold"))[0]
    rows = sample(t, "normal")
    for changes in [
        dict(price=None),
        dict(price=60001),
        dict(day="2027-01-06"),
        dict(src="北京站"),
        dict(seat="一等座"),
        dict(dep=601),
        dict(arr=960),
        dict(arr=960 + 1440),
        dict(state="候补"),
    ]:
        assert not rank(t, [dict(rows[0], **changes)])[0]
    assert rank(t, [dict(rows[0], price=60000)])[0]


def test_new_class_cannot_change_budget():
    assert parse(example(), "改成一等座", TODAY).cap == 60000
    assert parse(example(), "改成十月二十号", TODAY).cap == 60000


def test_voice_followup_with_bad_year():
    t = parse(Trip(), "2020年1月5號,從北京南到上海紅橋,上午8點到10點出發。", TODAY)
    t = parse(t, "直达二等座,预算500元,不要五座。", TODAY)
    assert t.question() and not t.day
    t = parse(t, "預算改成600元,可以後補,最好靠窗。", TODAY)
    t = parse(t, "一月五号", TODAY)
    assert (t.day, t.dst, t.first, t.last, t.cap, t.seat, t.wait) == (
        "2027-01-05",
        "上海虹桥",
        480,
        600,
        60000,
        "二等座",
        True,
    )
    assert not t.question()


def sample(t, mode):
    result = []
    for i, (dep, arr, price) in enumerate(
        [(500, 790, 560), (485, 770, 680), (550, 840, 540), (570, 850, None)]
    ):
        if mode == "rise" and i == 0:
            price = 680
        state = "候补" if i == 3 or mode == "sold" else "有票"
        result.append(
            dict(
                code=f"G900{i + 1}",
                src=t.src,
                dst=t.dst,
                day=t.day,
                seat=t.seat,
                dep=dep,
                arr=arr,
                price=price * 100 if price else None,
                state=state,
            )
        )
    return result[::-1] if mode == "rise" else result


def test_recheck_large_budget_change():
    t = parse(example(), "预算改成六元", TODAY)
    assert t.question() and t.cap == 600
    assert not parse(t, "预算改成六元", TODAY).question()
    assert parse(example(), "预算改成六千元", TODAY).question()


def test_pending_budget_survives_other_edits():
    t = parse(example(), "预算改成六元", TODAY)
    t = parse(t, "改成一等座", TODAY)
    assert t.seat == "一等座" and t.question()
    assert not rank(t, sample(t, "normal"))[0]
    revised = parse(t, "六百元", TODAY)
    assert not revised.question() and revised.cap == 60000
    assert not parse(t, "六", TODAY).question()
    assert parse(t, "八千元", TODAY).question()


def test_weekend_destination_dialogue():
    t = parse(Trip(), "这周末我要去固安", TODAY)
    assert t.dst == "固安" and t.src == "" and t.day == ""
    for followup in ["这周末呀", "就是这个周末啊", "本周末"]:
        t = parse(t, followup, TODAY)
        assert "12月26日" in t.question() and "12月27日" in t.question()
        assert not t.day and not t.src and t.dst == "固安"
    t = parse(t, "周六吧", TODAY)
    assert t.day == "2026-12-26" and "出发" in t.question()
    t = parse(t, "北京西出发，二等座，预算一百元", TODAY)
    assert t.src == "北京西" and t.dst == "固安" and t.cap == 10000 and not t.question()


@pytest.mark.parametrize(
    ("words", "expected"),
    [
        ("这周五", "2026-12-25"),
        ("周一", "2026-12-28"),
        ("下个礼拜二", "2026-12-29"),
        ("下下周日", "2027-01-10"),
        ("這個星期六吧", "2026-12-26"),
        ("下周5", "2027-01-01"),
    ],
)
def test_weekday(words, expected):
    t = parse(example(), words, TODAY)
    assert t.day == expected and t.dst == "上海虹桥" and not t.question()


def test_context_day_reference():
    t = parse(example(), "改成下周末吧", TODAY)
    assert t.day == "" and t.day_choices == ("2027-01-02", "2027-01-03") and t.question()
    assert parse(t, "那天上午", TODAY).day_choices == t.day_choices
    for reply in ("第二天", "后一天", "后者吧", "周日呀", "第二个", "3号"):
        assert parse(t, reply, TODAY).day == "2027-01-03", reply
    t = parse(t, "前一个", TODAY)
    assert t.day == "2027-01-02"
    assert parse(t, "那天上午九点出发", TODAY).day == t.day
    t = parse(t, "往后推一天", TODAY)
    assert t.day == "2027-01-03" and t.cap == 60000
    assert parse(t, "前一天", TODAY).day == "2027-01-02"
    assert parse(t, "第二天", TODAY).day == "2027-01-04"
    assert parse(Trip(), "那天呀", TODAY).question().find("日期") >= 0
    assert parse(Trip(), "后一天", TODAY).question().find("日期") >= 0


def test_ask_all_missing_in_groups_and_accept_fragments():
    t = parse(Trip(), "这周末我要去固安", TODAY)
    assert all(x in t.question() for x in ["出发", "12月26日", "12月27日"])
    assert "到哪" not in t.question()
    t = parse(t, "二等座吧", TODAY)
    assert "席别" not in t.question() and "预算" not in t.question() and t.seat == "二等座"
    t = parse(t, "一百吧", TODAY)
    assert t.cap == 10000 and "预算" not in t.question()
    assert list(t.questions()) == ["行程"]
    t = parse(t, "北京丰台", TODAY)
    assert t.src == "北京丰台" and t.dst == "固安" and t.day_choices
    t = parse(t, "后者吧", TODAY)
    assert t.day == "2026-12-27" and not t.question()
    assert parse(t, "改成周六", TODAY).seat == "二等座"


def test_open_questions_only():
    t = parse(Trip(), "从北京南走", TODAY)
    assert t.src == "北京南"
    assert list(t.questions()) == ["行程"]
    assert all(s in t.question() for s in ["去哪里", "日期"])
    assert "出发" not in t.question()
    t = parse(t, "固安", TODAY)
    assert t.dst == "固安"
    assert parse(Trip(), "这周末我要去那里", TODAY).dst == ""


@pytest.mark.parametrize(
    "words,source,target",
    [
        ("我明天去固安", "", "固安"),
        ("本周末去一趟固安", "", "固安"),
        ("下周六从天津到北京", "天津", "北京"),
        ("周末我从这里去固安", "", "固安"),
        ("我要去老家", "", ""),
        ("这周末去固安，周日吧", "", "固安"),
    ],
)
def test_relative_words_are_not_stations(words, source, target):
    t = parse(Trip(), words, TODAY)
    assert (t.src, t.dst) == (source, target)
    if "周日吧" in words:
        assert t.day == "2026-12-27"


def test_multi_field_reply_in_any_order():
    t = parse(Trip(), "这周末我要去固安", TODAY)
    t = parse(t, "北京丰台，二等座，100块", TODAY)
    assert t.src == "北京丰台" and t.seat == "二等座" and t.cap == 10000
    assert list(t.questions()) == ["行程"]
    t = parse(t, "周六还是周日都可以", TODAY)
    assert t.day_choices and not t.problem
    t = parse(t, "那就周日", TODAY)
    assert not t.question() and t.day == "2026-12-27"


@pytest.mark.parametrize("name", ["顧安", "古安", "故安", "固安"])
def test_station_homophones_keep_direction_and_require_review(name):
    from rail_demo.booking import Directory
    from rail_demo.stations import match_places

    cat = Directory([("固安", "廊坊", "guan"), ("固安东", "廊坊", "guandong")])

    def answer(old, s):
        return match_places(parse(old, s, TODAY, cat), old, s, cat)

    t = answer(Trip(), f"這週末，我要去{name}。")
    assert t.dst_options == ("固安", "固安东")
    assert t.dst == "固安" and not t.src and t.day_choices
    t = answer(t, f"目的地改成{name}東站，二等座")
    assert t.dst == "固安东" and t.seat == "二等座"
    assert parse(t, "目的地改为北京南", TODAY).dst == "北京南"


@pytest.mark.parametrize(
    "text", ["那就周六吧 北京西出發", "那就周六吧北京西出发", "星期六呀北京西出发", "周六，北京西出发"]
)
def test_spoken_day_before_departure(text):
    start = parse(Trip(), "这周末去固安", TODAY)
    t = parse(start, text, TODAY)
    assert (t.src, t.dst, t.day) == ("北京西", "固安", "2026-12-26")
    assert not parse(start, "那就周六吧这里出发", TODAY).src
