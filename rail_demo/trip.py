"""个人直达票。语音和文字都更新同一份行程，金额按分、时刻按分钟计算。"""

import re
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from opencc import OpenCC

CC = OpenCC("t2s")
NUM = r"[零〇○一二两三四五六七八九十百千\d]+"
CLOCK = rf"(凌晨|早上|早晨|上午|中午|下午|晚上)?({NUM})(?:点|时|:)(半|一刻|三刻|{NUM})?分?"
STOPS = "北京 上海 南京 广州 深圳 天津 重庆 西安 成都 武汉 杭州 苏州 济南 郑州 哈尔滨 长沙 沈阳 福州 厦门 合肥 南昌 青岛 太原 贵阳 昆明 南宁 兰州 无锡 宁波 大连 长春 香港 石家庄 西宁 拉萨 乌鲁木齐".split()


def today():
    return datetime.now(ZoneInfo("Asia/Shanghai")).date()


def number(s):
    s = s.translate(str.maketrans("零〇○一二两三四五六七八九", "0001223456789"))
    if s.isdigit():
        return int(s)
    total = 0
    for name, base in [("千", 1000), ("百", 100), ("十", 10)]:
        if name in s:
            left, s = s.split(name, 1)
            total += int(left or "1") * base
    return total + int(s or "0")


def clock(m, pm=False):
    h = number(m[2])
    mins = {"半": 30, "一刻": 15, "三刻": 45}
    mm = mins[m[3]] if m[3] in mins else number(m[3] or "0")
    if h < 12 and (m[1] in ["下午", "晚上", "中午"] or (pm and not m[1])):
        h += 12
    if h > 23 or mm > 59:
        raise ValueError
    return h * 60 + mm


def stamp(value):
    return f"{value // 60:02d}:{value % 60:02d}"


def clean(text):
    s = re.sub(r"\s+", "", CC.convert(text))
    # 只改带席别标记的识别结果，金额、车次和选项序号保留原值。
    s = re.sub(
        r"(?<!\d)([12１２一二])等[坐座作做席]", lambda m: ("一" if m[1] in "1１一" else "二") + "等座", s
    )
    return (
        s.replace("：", ":")
        .replace("礼拜", "星期")
        .replace("虹桥站", "虹桥")
        .replace("上海红桥", "上海虹桥")
        .replace("不要五座", "不要无座")
    )


def control(text):
    s = re.sub(r"[，。！、,.!?？]", "", clean(text))
    if s in (
        "别查",
        "等等别查",
        "停止",
        "停",
        "先停",
        "暂停",
        "停一下",
        "停止查询",
        "等一下",
        "先别查",
        "别查了",
        "算了",
        "停止监听",
        "取消",
        "取消查询",
        "取消这次查询",
    ):
        return "stop"
    if s in ("重新开始", "清空行程", "重新来", "重新开始吧"):
        return "clear"
    if s in ("直接查票", "先查票", "直接查询", "暂不登录", "先不登录", "不用登录"):
        return "public"
    if s in (
        "确认查询",
        "确认查票",
        "查吧",
        "查一下吧",
        "开始查票",
        "开始查询",
        "对查吧",
        "好的查吧",
        "就这样查",
        "可以查了",
        "好查吧",
        "按这个查",
        "对的查吧",
    ):
        return "go"
    return "edit"


@dataclass
class Trip:
    src: str = ""
    dst: str = ""
    day: str = ""
    first: int = 0
    last: int = 1439
    by: int = 1440
    seat: str = ""
    cap: int = 0
    budget_reference: int = 0
    day_choices: tuple[str, ...] = ()
    date_note: str = ""
    wait: bool = False
    window: bool = False
    fast: bool = False
    rank: str = "早到"
    problem: str = ""
    src_options: tuple[str, ...] = ()
    dst_options: tuple[str, ...] = ()
    src_fixed: bool = False
    dst_fixed: bool = False
    place_error: str = ""

    def questions(self):
        """按购票决定分组。键同时供屏幕显示、语音回读与输入校验使用。"""
        route = {}
        ticket = {}
        if not self.src:
            route["src"] = "你从哪里出发呀？"
        if not self.dst:
            route["dst"] = "想去哪里？"
        if self.place_error:
            route["place"] = self.place_error
        for tag, side, choices in (
            ("src_options", "从", self.src_options),
            ("dst_options", "到", self.dst_options),
        ):
            if choices:
                pair = "还是".join(n + "站" for n in choices[:2])
                if len(choices) == 2:
                    route[tag] = f"你想{side}{pair}？"
                else:
                    where = self.src if tag == "src_options" else self.dst
                    names = "、".join(n + "站" for n in (choices if len(choices) == 3 else choices[:2]))
                    lead = f"{where}有好几个站，像" if len(choices) > 3 else ""
                    route[tag] = f"{lead}{names}。你{side}哪个站方便？"
        if self.src and self.src == self.dst:
            route["same"] = "出发站和到达站相同，请更正。"
        if self.day_choices:
            route["choice"] = "还是".join(map(day_label, self.day_choices)) + "？"
        elif self.date_note:
            route["date"] = self.date_note
        elif not self.day:
            route["date"] = "乘车日期定在哪天？"
        if self.first > self.last or self.first >= self.by:
            route["conflict"] = "时间有冲突，请重新说出发和到达时间。"
        if self.budget_reference:
            ticket["recheck"] = f"新预算是{self.cap / 100:g}元，和上次相差很大。请再说一次金额。"
        groups = {}
        if route:
            groups["行程"] = route
        if ticket:
            groups["车票"] = ticket
        return groups

    def question(self):
        groups = self.questions()
        lines = [self.problem] if self.problem else []
        route = groups.get("行程", {}).copy()
        if "src" in route and "dst" in route:
            route["src"] = "从哪里出发，去哪里？"
            del route["dst"]
        if route:
            lines.append("".join(route.values()))
        ticket = groups.get("车票", {})
        if ticket:
            lines.append("".join(ticket.values()))
        return "\n".join(lines)

    def summary(self):
        if self.question():
            return self.question()
        y, m, d = map(int, self.day.split("-"))
        limits = (
            "全天出发"
            if (self.first, self.last) == (0, 1439)
            else f"{stamp(self.first)}至{stamp(self.last)}出发"
        )
        if self.by < 1440:
            limits += f"，当天{stamp(self.by)}前到"
        return (
            f"{y}年{m}月{d}日，{self.src}到{self.dst}，一人。{limits}。"
            f"直达{'高铁' if self.fast else ''}{self.seat}，"
            + (f"最多{self.cap / 100:g}元，" if self.cap else "")
            + f"优先{self.rank}。"
            + ("尽量靠窗。" if self.window else "")
            + ("可候补" if self.wait else "不候补")
            + "，不接受无座。"
        )


WEEK = re.compile(r"(?:(下下|下|这|本|今|上)(?:一?个)?)?(?:周|星期)(末|[一二三四五六日天七1-7])")
WEEKDAYS = "一二三四五六日"


def day_label(iso):
    d = date.fromisoformat(iso)
    return f"{d.month}月{d.day}日周{WEEKDAYS[d.weekday()]}"


def set_days(t, days, now):
    allowed = tuple(sorted({d.isoformat() for d in days if d >= now}))
    t.day = allowed[0] if len(allowed) == 1 else ""
    t.day_choices = allowed if len(allowed) > 1 else ()
    t.date_note = "" if allowed else "这个日期已过，请换一个乘车日期。"


def relative_day(t, s, now):
    """同一句里的日期优先。上一轮留下两个候选时，先按序号消歧。"""
    pair = t.day_choices
    match = re.search(
        r"第[一二12](?:天|个)|[前后](?:者|一个|一天)|[早晚]一点的|那一?天|这一?天|同一天|隔天|次日|次天|往[前后]推一天|提前一天|推迟一天|延后一天",
        s,
    )
    if not match or WEEK.search(s):
        return s
    word = match[0]
    keep = word in ("那天", "那一天", "这天", "这一天", "同一天")
    if pair:
        first = word.startswith(("第一", "第1", "前", "早"))
        last = word.startswith(("第二", "第2", "后", "晚"))
        if first or last:
            selected = pair[0 if first else -1]
            set_days(t, [date.fromisoformat(selected)], now)
    elif not t.day:
        t.date_note = "还没有可参照的日期。你指哪一天？可以说这周六或具体月日。"
    elif not keep and word not in ("前者", "后者", "前一个", "后一个", "第一个", "第二个", "第一天"):
        delta = -1 if word in ("前一天", "往前推一天", "提前一天") else 1
        set_days(t, [date.fromisoformat(t.day) + timedelta(days=delta)], now)
    return s[: match.start()] + s[match.end() :]


def calendar_words(t, s, now):
    """把星期先归到北京时间的日历周，保留尚未选定的日期。"""
    monday = now - timedelta(days=now.weekday())
    scope = t.day_choices
    days = []
    matches = list(WEEK.finditer(s))
    for m in matches:
        prefix, word = m.groups()
        offset = {"上": -1, "下": 1, "下下": 2}.get(prefix, 0)
        start = monday + timedelta(weeks=offset)
        if word == "末":
            if any(n[2] in ("六", "日", "天", "6", "7", "七") for n in matches):
                scope = tuple((start + timedelta(days=i)).isoformat() for i in (5, 6))
                continue
            days.extend(start + timedelta(days=i) for i in (5, 6))
        else:
            i = (
                "一二三四五六日".index(word)
                if word in WEEKDAYS
                else (int(word) - 1 if word.isdecimal() else 6)
            )
            candidate = start + timedelta(days=i)
            if not prefix:
                choices = [date.fromisoformat(x) for x in scope if date.fromisoformat(x).weekday() == i]
                if choices:
                    candidate = choices[0]
                elif candidate < now:
                    candidate += timedelta(days=7)
            days.append(candidate)
    if days:
        set_days(t, days, now)
        # 保留语气词以外的内容，日期不能成为出发站或预算。
        s = re.sub(r"(?:呀|啊|吧|呢|啦)(?=[，,。！!？?]|$)", "", WEEK.sub("", s))
    return s


def station(s):
    s = re.sub(
        r"^(?:我想|我|想要|帮我|请|帮忙|想|要|买|一张|查|从|回|去|出发|改成|改为|是|的|票|火车票|高铁票|查询|一下|明天|后天|今天|上午|下午|早上|坐|出发站|到达站|目的地|改到)+",
        "",
        s,
    )
    return (
        re.split(
            r"出发|的|一张|直达|高铁|动车|二等|一等|商务|预算|早上|上午|下午|晚上|今天|明天|后天|最好|只要|最多|不超|不要|[0-9]",
            s,
        )[0]
        .rstrip("呀啊吧呢啦走")
        .removesuffix("站")
    )


def short_station(t, s):
    """目的地或出发站已知时，能接住只说另一个站名的回答。"""
    if bool(t.src) == bool(t.dst):
        return
    reply = re.sub(r"^(?:我在|就从|就去|那就|是从|是在|从|到|去|在)", "", s)
    reply = re.sub(r"[啦吧呀啊呢嘛哦。！？!,，.？?]+$", "", reply)
    reply = re.sub(r"(?:出发|上车|下车|走|站)$", "", reply)
    if not re.fullmatch(r"[\u4e00-\u9fff]{2,8}", reply):
        return
    if re.search(
        "点|座|席|元|块|车|票|钱|价|等|候补|高铁|上午|下午|早上|晚上|中午|明天|后天|今天|周|星期|月|号|到达|预算|便宜|时间|靠|直达|快点|那边|这里|那儿|那里|家里|老家|公司|附近|这边|出发地|目的地|前者|后者|第|一天|个|不限|随便|都行|都可|可以|好的|没想好|确认|再说|不知道|不确定|不对|改成|查询|一下|需要|不要|没事|稍后|改为|不想|就是|那个|这个|怎么|好的|优先|当天|早到|出发时间|最晚|之前|以后|一个人",
        reply,
    ):
        return
    if (
        re.fullmatch(NUM, reply)
        or reply in (t.src, t.dst)
        or reply in VAGUE_PLACE
        or re.search(
            "去|从|想|我|出发|还没|你|安排|这个|那个|都好|帮忙|选|就行|无所谓|过年|大概|明早|晚点|好吧|明晚|早些|星期|随意|便宜|下班|高铁|今天|下午|早晨|晚上|当天|午后|傍晚|早餐|就好|再看|稍等|算了|明白|后面|先看|过几天|天后|延后|提前|改|每人|随时|能不能|走吧|早一点|晚一点",
            reply,
        )
    ):
        return
    if t.src:
        t.dst = reply
    else:
        t.src = reply


VAGUE_PLACE = {
    "这里",
    "那边",
    "这边",
    "那里",
    "这儿",
    "那儿",
    "老家",
    "家里",
    "家乡",
    "公司",
    "附近",
    "当地",
    "当前位置",
    "我家",
    "本地",
    "家",
}


def places(t, s, directory=None):
    name = r"[\u4e00-\u9fff]{2,12}"
    for key, pattern in [
        ("src", r"(?:出发站|出发地|起点|从)(?:改成|改为|换成|是)?"),
        ("dst", r"(?:到达站|目的地|终点)(?:改成|改为|换成|是)?"),
    ]:
        hit = re.search(pattern + f"({name})", s)
        if hit:
            part = station(re.split("到|去|回", hit[1])[0])
            if len(part) >= 2 and part not in VAGUE_PLACE:
                setattr(t, key, part)
    dest = re.search(
        r"(?:^|[，,。]|出发)(?:我|想|要|准备|计划|打算|得|就|再|先|坐车|坐高铁)*(?:去|回|前往|到)(?!达|站|底|时)([\u4e00-\u9fff]{2,12})",
        s,
    )
    if dest:
        name_only = station(dest[1].removeprefix("一趟")).rstrip("呀啊吧呢啦")
        if (
            len(name_only) >= 2
            and name_only not in VAGUE_PLACE
            and not re.search("那边|这里|那里|回家|老家|家里|分钟|几点|以后|以前|[点时]|日期|一趟", name_only)
        ):
            t.dst = name_only
    for a, b in re.findall(f"({name}?)(?:出发)?(?:到|去|回|至|→|—|-)({name})", s):
        if re.fullmatch(r"(?:我|想|要|准备|计划|打算|得|就|再|先|坐车|坐高铁)+", a):
            continue
        a = station(re.split("号|点|查|从|[票]|分", a)[-1])
        b = station(b)
        if a in ("改", "上午", "下午", "早上", "晚上", "时间", "预算") or re.search(
            "^[零一二两三四五六七八九十]+[点月时]", b
        ):
            continue
        if (
            len(a) >= 2
            and len(b) >= 2
            and not re.search("点|月|以内|以前|分钟|尽量|最好|越早|越好|最晚|时间|之前|预算", a + b)
        ):
            if a not in VAGUE_PLACE:
                t.src = a
            if b not in VAGUE_PLACE:
                t.dst = b
    for clause in re.split("[，。！？,;；]", s):
        v = station(re.sub("^(?:不对|我是说|我说的是|改成|改为)", "", clause))
        if not re.fullmatch(name, v) or re.search(
            "候补|无座|时间|改成|票|价格|车次|以内|元|靠窗|不要|个月|确认|早到|五号|几号|便宜|查询|直达|日期|出发站|到达站|特别|之前|车厢|无坐",
            clause,
        ):
            continue
        if t.src and v.startswith(t.src) and len(v) <= len(t.src) + 2:
            t.src = v
        elif t.dst and v.startswith(t.dst) and len(v) <= len(t.dst) + 2:
            t.dst = v
        elif (
            bool(directory.choices(v))
            if directory
            else any(v == c or v in (c + "南", c + "北", c + "东", c + "西") for c in STOPS)
            or v == "上海虹桥"
        ):
            if not t.src:
                t.src = v
            elif not t.dst:
                t.dst = v


def parse(previous, text, now=None, directory=None):
    now = now or today()
    t = replace(previous)
    s = clean(text).replace("號", "号")
    # 语音转写可能省略停顿。“周六吧北京西出发”中的语气词仍然分隔日期和车站。
    date_word = rf"(?:{WEEK.pattern}|今天|明天|大?后天|{NUM}[日号])"
    s = re.sub(date_word + r"[呀啊吧呢啦]+(?=[一-鿿])", lambda m: m[0] + "，", s)
    clauses = s
    if not s:
        return t
    if re.search(
        "只要无座|只能无座|不要高铁|不坐高铁|必须.*靠窗|[两二三四五六七八九2-9](?:位|人|张)|卧铺|必须.*换乘|需要中转|往返|儿童票|学生票|(?:百|千|元|块|座)还是",
        s,
    ):
        t.problem = "当前只查本人单程直达坐席，靠窗只能作为偏好。请重新明确条件，或清空后重说。"
        return t
    if (
        t.problem
        and not re.search("重新填写|取消限制|更正|改成|改为|只查一人", s)
        and not (t.problem.startswith("请补充月份") and "月" in s)
    ):
        return t
    t.problem = ""
    try:
        s = re.sub(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", r"\1年\2月\3日", s)
        dates = list(re.finditer(rf"(?:({NUM})年)?(?:({NUM})月)?({NUM})[日号]", s))
        if dates and t.day_choices and len(dates) == 1 and not dates[0][2]:
            chosen = [
                date.fromisoformat(x)
                for x in t.day_choices
                if date.fromisoformat(x).day == number(dates[0][3])
            ]
            if len(chosen) == 1:
                set_days(t, chosen, now)
            s = s[: dates[0].start()] + s[dates[0].end() :]
            dates = []
        if dates:
            t.day_choices = ()
            t.date_note = ""
            m = dates[-1]
            old = date.fromisoformat(t.day) if t.day else now
            if not m[2] and not t.day:
                t.problem = "请补充月份和日期。"
                return t
            year = number(m[1]) if m[1] else now.year if m[2] else old.year
            month = number(m[2]) if m[2] else old.month
            d = number(m[3])
            if m[2] and not m[1] and (month, d) < (now.month, now.day):
                year += 1
            try:
                day = date(year, month, d)
                t.day = day.isoformat() if day >= now else ""
            except (ValueError, OverflowError):
                t.day = ""
        for delta, label in enumerate(["今天", "明天", "后天", "大后天"]):
            if label in s:
                set_days(t, [now + timedelta(days=delta)], now)
        s = relative_day(t, s, now)
        s = calendar_words(t, s, now)
        places(t, re.sub("今天|明天|大后天|后天", "", s), directory)
        if t.src == previous.src and t.dst == previous.dst and bool(t.src) != bool(t.dst):
            for part in re.split("[，。！？,;；]", clauses):
                short_station(t, part)
        times = list(re.finditer(CLOCK, s))
        if not times:
            for k, start, end in [
                ("不限时间", 0, 1439),
                ("全天", 0, 1439),
                ("早上", 360, 719),
                ("上午", 360, 719),
                ("下午", 720, 1079),
                ("晚上", 1080, 1439),
            ]:
                if k in s:
                    t.first, t.last = start, end
        departure = []
        for m in times:
            tail = s[m.end() : m.end() + 7]
            if (
                re.match(r"(?:之?前|以前|之前)?(?:到达|抵达|到站|到[，。！,]|到$)|前到", tail)
                or "最晚到" in s[max(0, m.start() - 5) : m.start()]
            ):
                t.by = clock(m)
            else:
                departure.append(m)
        if departure:
            t.first = clock(departure[0])
            if len(departure) > 1:
                t.last = clock(departure[1], t.first >= 720)
            elif s[departure[0].end() :].startswith(("之前", "前")):
                t.first, t.last = 0, t.first - 1
            elif s[departure[0].end() :].startswith(("之后", "以后", "后")):
                t.last = 1439
            else:
                t.last = t.first
        amounts = re.findall(
            rf"(?:预算|总价|上限|最多|不超|不高于|不超过|不多于|票价|限价|控制在)(?:改成|改为|改到|调整到|是|最多|不超过|限|在|为|到|一下|约)*({NUM})(?![点月日号时年零〇○一二两三四五六七八九十百千\d])",
            s,
        )
        prices = re.findall(rf"({NUM})(?:元|块|以内|以下)", s)
        if re.search(r"\d+[.点]\d+元|不到|低于\d+元", s):
            t.problem = "请用整数元明确最高可接受的票价。"
        elif (
            prices
            or amounts
            or ((not t.cap or t.budget_reference) and re.fullmatch(NUM, s.rstrip("。，.,！!吧呀啊呢啦")))
        ):
            amount = number((prices or amounts or [s.rstrip("。，.,！!吧呀啊呢啦")])[-1]) * 100
            if not 0 < amount <= 10000000:
                raise ValueError
            # 保留上次确认的金额，换席别或改日期不能替代预算复核。
            ref = previous.budget_reference or previous.cap
            changed = amount != previous.cap
            t.budget_reference = ref if changed and (amount * 10 <= ref or amount >= ref * 10) else 0
            t.cap = amount
        if re.search("不限席别|席别不限|座位不限|所有席别", s):
            t.seat = ""
        if re.search("不限预算|预算不限|不限制预算", s):
            t.cap = t.budget_reference = 0
        for choice in re.finditer(
            r"(不要|不坐|排除|不接受)?(商务|一等|二等|特等|硬(?=座|坐)|软(?=座|坐))(?:座|坐|席)?", s
        ):
            if choice[1]:
                if choice[2] + "座" == t.seat:
                    t.seat = ""
            else:
                t.seat = choice[2] + "座"
        if re.search("候补|候補|后补|侯补", s):
            t.wait = not bool(
                re.search("不(?:要|可|能|接受|用|愿意|需要|想|考虑|允许)?[候后侯]补|取消候补|拒绝候补", s)
            )
        if "靠窗" in s:
            t.window = not bool(re.search("不要靠窗|不用靠窗|不靠窗", s))
        if "高铁" in s:
            t.fast = not bool(re.search("不限高铁|不只高铁", s))
        if re.search("越便宜|省钱|便宜|低价|最便宜", s):
            t.rank = "低价"
        if re.search("早到|最早到|早些到", s):
            t.rank = "早到"
    except (ValueError, OverflowError):
        t.problem = "日期、时间或预算无效，请说“改成”并重新说明。"
    return t


def rank(t, rows):
    """只在同一张票的所有硬条件都可证实时才推荐。"""
    yes, others = [], []
    incomplete = bool(t.question())
    for r in rows:
        reason = ""
        if incomplete:
            reason = "行程未确认"
        elif (r["src"], r["dst"], r["day"]) != (t.src, t.dst, t.day):
            reason = "车站或日期不符"
        elif (t.seat and r["seat"] != t.seat) or (t.fast and not r["code"].startswith("G")):
            reason = "席别或车型不符"
        elif not t.first <= r["dep"] <= t.last:
            reason = "发车时段不符"
        elif not r["dep"] < r["arr"] < t.by:
            reason = "到达时间不符"
        elif t.cap and r["price"] is not None and r["price"] > t.cap:
            reason = f"超预算 {(r['price'] - t.cap) / 100:g} 元"
        elif r["state"] == "候补":
            reason = "候补需核实预付款" if t.wait else "不接受候补"
        elif r["state"] != "有票":
            reason = "暂无可确认的余票"
        elif not r["price"]:
            reason = "票价待核实"
        (others if reason else yes).append(dict(r, reason=reason))
    yes.sort(key=lambda r: (r["price"], r["arr"]) if t.rank == "低价" else (r["arr"], r["price"]))
    return yes, others
