"""按来源给出的地点和报价引导选择。保留来源标识，不在这里拼网址或猜价格。"""

import re
from collections import defaultdict
from dataclasses import dataclass


class Directory:
    """每一项由提供方给出名称、所属地点和可选读音。一个名称可属于多个查询范围。"""

    def __init__(self, entries):
        self.names = set()
        self.regions = defaultdict(set)
        self.sounds = defaultdict(set)
        self.areas = {}
        for name, area, sound in entries:
            self.names.add(name)
            self.areas[name] = area
            if area:
                self.regions[area].add(name)
            if sound:
                self.sounds[sound].add(name)

    def choices(self, place, specific=False):
        if not place:
            return ()
        if specific and place in self.names:
            return (place,)
        area = self.areas.get(place)
        hits = set(self.regions.get(place, ()))
        if not hits:
            hits = {s for s in self.names if s.startswith(place) and (not area or self.areas[s] == area)}
        if place in self.names:
            hits.add(place)
        return tuple(sorted(hits, key=lambda x: (x != place, not x.startswith(place), len(x), x)))


@dataclass(frozen=True)
class FareGroup:
    name: str
    low: int | None
    high: int | None
    count: int
    pending: int
    wait: int

    def price_label(self):
        if not self.low:
            return "票价待核实" if self.pending else "仅候补"
        price = f"{self.low / 100:g}"
        if self.high != self.low:
            price += f"至{self.high / 100:g}"
        return price + "元"


def distinct(offers):
    """同一班次、同一类别只能报一个价格。来源冲突时暂停推荐。"""
    index = {}
    for row in offers:
        key = tuple(row[k] for k in ("src", "dst", "day", "seat", "code", "dep"))
        prev = index.get(key)
        if not prev:
            index[key] = row
        elif any(prev.get(k) != row.get(k) for k in ("arr", "price", "state")):
            state = prev["state"] if prev["state"] == row["state"] else "待确认"
            index[key] = dict(prev, price=None, state=state)
    return list(index.values())


def summarize(offers):
    """范围只取可以购买且有确切价格的报价。"""
    groups = defaultdict(list)
    for row in distinct(offers):
        if row["state"] in ("有票", "候补"):
            groups[row["seat"]].append(row)
    result = []
    for name, rows in groups.items():
        active = [r for r in rows if r["state"] == "有票"]
        prices = [r["price"] for r in active if r["price"] and r["price"] > 0]
        result.append(
            FareGroup(
                name,
                min(prices, default=None),
                max(prices, default=None),
                len(prices),
                len(active) - len(prices),
                len(rows) - len(active),
            )
        )
    return sorted(result, key=lambda g: (not g.count, not (g.count or g.pending), g.low or 0, g.name))


def ordinal(s):
    s = s.strip("，,。！!?？吧呀啊呢啦 ")
    if s in ("前者", "第一个", "第一个选项"):
        return 0
    if s in ("后者", "第二个", "第二个选项"):
        return 1
    m = re.fullmatch(
        r"(?:我要|要|就|选|就选|那就|选第)?第?([一二三四五六七八九]|[1-9]\d?)(?:个|种|项|班|趟|档|个选项)", s
    )
    if m:
        n = m[1]
        return int(n) - 1 if n.isdecimal() else "一二三四五六七八九".index(n)
    return None
