"""把同日同路段的真实结果整理成可以直接选择的选项。"""

import re

from .booking import distinct, ordinal, summarize
from .trip import clean, rank, stamp


def price(cents):
    return f"{cents / 100:g}元"


def when(minutes):
    return f"{minutes // 60}点" + (f"{minutes % 60:02d}分" if minutes % 60 else "")


def choice(label, reply):
    return {"label": label, "reply": reply}


def compare(page, preference):
    """只比较当前展示的车次，顺序与“第二趟”等口头选择一致。"""
    first = page[0]
    if len(page) == 1:
        return (
            f"{first['code']}，{when(first['dep'])}出发，{first['seat']}{price(first['price'])}。这趟合适吗？"
        )
    times = [r["dep"] for r in page]
    early = all(a < b for a, b in zip(times, times[1:]))
    lead = "想早点走的话，" if early else ""
    if preference == "低价" and first["price"] < min(r["price"] for r in page[1:]):
        lead = "想省点钱的话，"
    lines = []
    for i, row in enumerate(page):
        clock = when(row["dep"])
        fare = price(row["price"])
        if any(r["price"] == row["price"] for r in page[:i]):
            fare = "也是" + fare
        if times.count(row["dep"]) > 1:
            line = f"{clock}的{row['code']}，{fare}"
        elif i == 0:
            line = f"{lead}{clock}那趟{fare}"
        elif i == 1:
            line = f"{clock}走也行，{fare}"
        elif early:
            line = f"再晚点，{clock}那趟{fare}"
        else:
            line = f"还有{clock}那趟，{fare}"
        lines.append(line + "。")
    return "".join(lines) + "你看哪趟方便？"


def panel(t, rows, selected="", offset=0):
    """同车次的不同席别独立计价。不默认接受超价或候补。"""
    valid = [
        r
        for r in distinct(rows)
        if (r["src"], r["dst"], r["day"]) == (t.src, t.dst, t.day)
        and (not t.fast or r["code"].startswith("G"))
        and t.first <= r["dep"] <= t.last
        and r["dep"] < r["arr"] < t.by
    ]
    options = []
    groups = summarize(valid)
    for g in groups:
        desc = [g.name, g.price_label()]
        if g.count:
            desc.append(f"{g.count}班有票")
        if g.pending and g.count:
            desc.append(f"{g.pending}班待核价")
        if g.wait and (g.pending or g.count):
            desc.append(f"{g.wait}班候补")
        options.append(choice(" · ".join(desc), g.name))
    accepted, _ = rank(t, valid)
    if t.rank == "低价":
        accepted.sort(key=lambda r: (r["price"], r["arr"]))
    present = [g for g in groups if g.count and (not t.cap or g.low <= t.cap)]
    current = [g for g in groups if not t.seat or g.name == t.seat]
    seats = [g for g in present if not t.seat or g.name == t.seat]
    result = {"categories": options, "trains": [], "more": [], "selected": "", "message": "", "listen": []}
    if not accepted:
        if not valid:
            msg = "这段行程没有符合时间和车型要求的直达车。换个出发时段或日期吗？"
        elif any(g.pending for g in current):
            msg = "有余票，但官网没给出可核实的价格。先看原页票价，还是换个席别？"
        elif t.cap and any(g.count for g in current):
            low = min(g.low for g in current if g.count)
            msg = f"能核实的现票最低{price(low)}，超过了你的{price(t.cap)}上限。要看其他席别或日期吗？"
        elif any(g.wait for g in current):
            msg = "目前只有候补，没把它算成现票。要看其他席别或日期吗？"
        else:
            msg = "这个条件下没查到现票。换个席别或时段吗？"
        if present:
            msg = msg.split("。")[0] + "。另有" + present[0].name + present[0].price_label() + "，要看吗？"
            result["listen"] = [present[0].name]
        if not t.seat and not present and not groups:
            msg = "当前没有符合条件的现票。可以换个时段或日期。"
        result["message"] = msg
        return result
    if not t.seat and len(seats) > 1:
        first = seats[0]
        lead = first.name + ("最低" if first.low != first.high else "") + price(first.low)
        others = [g.name + price(g.low) + ("起" if g.low != g.high else "") for g in seats[1:3]]
        result["message"] = "查到了，" + lead + "。" + "，".join(others) + "。你想先看哪种？"
        result["listen"] = [g.name for g in seats]
        return result
    if offset >= len(accepted):
        offset = 0
    result["count"] = len(accepted)
    page = accepted[offset : offset + 3]
    result["offset"] = offset
    for row in page:
        code = row["code"]
        label = f"{code}　{stamp(row['dep'])} → {stamp(row['arr'])}　{price(row['price'])}"
        result["trains"].append(choice(label, code))
        result["listen"].append(code)
    if offset:
        result["more"].append(choice("上一组", "上一组"))
    if offset + 3 < len(accepted):
        result["more"].append(choice("更多车次", "下一组"))
    chosen = next((r for r in accepted if r["code"] == selected), None)
    if chosen:
        result["selected"] = chosen["code"]
        result["message"] = (
            f"你选的是{selected}。{when(chosen['dep'])}走，{when(chosen['arr'])}到。"
            f"{chosen['seat']}{price(chosen['price'])}，到官网核对一下再办理吧。"
        )
    elif selected:
        result["message"] = "这趟车不在当前可选范围内，请按新结果重新选。"
    else:
        result["message"] = compare(page, t.rank)
    return result


def resolve_reply(entries, text):
    s = clean(text).strip("呀吧啊呢啦。，,！？!? ")
    idx = ordinal(s)
    if idx is not None:
        return entries[idx] if idx < len(entries) else None
    if (
        s in ("便宜的", "便宜点", "最便宜的", "就便宜的", "最便宜", "最便宜那种")
        and entries
        and entries[0].endswith("座")
    ):
        return entries[0]
    code = re.fullmatch(r"(?:就选|就|选|我要|要|坐)?([A-Za-z]?[0-9零一二三四五六七八九]{1,6})(?:次|那趟)?", s)
    if code:
        name = code[1].upper().translate(str.maketrans("零一二三四五六七八九", "0123456789"))
        hits = [c for c in entries if name == c or name == c.lstrip("ABCDEFGHIJKLMNOPQRSTUVWXYZ")]
        if len(hits) == 1:
            return hits[0]
    return s
