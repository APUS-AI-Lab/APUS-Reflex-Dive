"""通过浏览器里的表单与可见余票表查票，不读取账号或调用购票接口。"""

import asyncio
import io
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

from PIL import Image
from playwright.async_api import TimeoutError as BrowserTimeout
from pypinyin import Style, lazy_pinyin

from reflexdive.recipes.watchdog import frame_diff_score
from reflexdive.recipes.yaml_loader import parse_recipe_yaml

from .mirror import SEARCH, SENSITIVE
from .trip import rank, today

HERE = Path(__file__).resolve().parent
RECIPE = parse_recipe_yaml((HERE / "rail-watch.yaml").read_text())
LOGIN = "https://kyfw.12306.cn/otn/resources/login.html"
SEATS = {"ZE": "二等座", "ZY": "一等座", "SWZ": "商务座", "TZ": "特等座", "YZ": "硬座", "RZ": "软座"}


class Handoff(Exception):
    """无法确认页面状态时停在浏览器，交给本人检查。"""


def minute(text):
    h, m = map(int, text.split(":"))
    return h * 60 + m


def parse_live(cells, t):
    rows = []
    for item in cells:
        src, dst, code, begin, end, days, stock, price, *rest = item
        seat, label = rest if rest else (t.seat, "")
        if not re.fullmatch(r"[A-Z]?\d+", code) or not all(
            re.fullmatch(r"\d\d:\d\d", x) for x in [begin, end]
        ):
            continue
        if days != "当日到达":
            continue
        # 只接受本行、同一车次、同一席别明示的单一价格。发生冲突不猜测。
        amounts = set()
        if label:
            match = re.fullmatch(
                re.escape(code)
                + r"次列车[，,]"
                + re.escape(seat)
                + r"票价(\d+(?:\.\d{1,2})?)元[，,]余票(.+)",
                re.sub(r"\s", "", label),
            )
            if match and match[2] == stock.strip():
                amounts.add(match[1])
        price_match = re.fullmatch(r"[¥￥]\s*(\d+(?:\.\d{1,2})?)(?:元)?", price.strip())
        if price_match:
            amounts.add(price_match[1])
        cents = set()
        for value in amounts:
            whole, _, fraction = value.partition(".")
            cents.add(int(whole) * 100 + int(fraction.ljust(2, "0")))
        amount = next(iter(cents)) if len(cents) == 1 and min(cents) > 0 else None
        stock = stock.strip()
        available = stock == "有" or (stock.isdecimal() and int(stock) > 0)
        rows.append(
            dict(
                src=src,
                dst=dst,
                day=t.day,
                code=code,
                dep=minute(begin),
                arr=minute(end),
                seat=seat,
                state="有票" if available else "候补" if "候补" in stock else "无票",
                price=amount,
            )
        )
    return rows


# 浏览器只读取可见车次的坐席格。同行展开价格是可选的第二份证据。
ROW_READER = r"""(trs,seats)=>JSON.stringify(trs.flatMap(r=>{
 const stations=r.querySelectorAll('.cdz strong'), times=r.querySelectorAll('.cds strong');
 const text=e=>e?.innerText.trim()||'';
 const base=[text(stations[0]),text(stations[1]),text(r.querySelector(".number")),
             text(times[0]),text(times[1]),text(r.querySelector(".ls span"))];
 const p=r.nextElementSibling;
 const expanded=p?.id==='price_'+r.id.slice(7)&&p.getClientRects().length&&
         p.cells.length===r.cells.length&&[...p.cells].every(td=>td.colSpan===1);
 const offers=[];
 for(const cell of r.cells){
   const name=seats[cell.id.split("_")[0]];
   if(!name||!cell.getClientRects().length||getComputedStyle(cell).visibility!=="visible")continue;
   const stock=text(cell);
   if(!stock||stock==="--")continue;
   const price=expanded?text(p.cells[cell.cellIndex]):"";
   offers.push([...base,stock,price,name,cell.getAttribute('aria-label')||'']);
 }
 return offers
}))"""


class Tickets:
    def __init__(self, page, trip):
        self.page, self.t = page, trip
        self.page.set_default_timeout(5000)
        self.prev = None
        self.oldrows = None
        self.snapshot = self.parsed = None
        self.checks = 0
        self.codes = {}
        self.query_started = False

    def safe(self):
        u = urlsplit(self.page.url)
        return u._replace(query="", fragment="").geturl() == SEARCH

    async def login(self):
        await self.page.goto(LOGIN, wait_until="domcontentloaded", timeout=30000)
        if self.page.url.startswith(LOGIN):
            qr = self.page.get_by_text("扫码登录", exact=True)
            if await qr.count() == 1:
                await qr.click()
        await self.page.bring_to_front()

    async def form(self):
        if self.t.day < today().isoformat():
            raise Handoff("乘车日期已过，请更新日期。")
        u = urlsplit(self.page.url)
        if u.scheme != "https" or u.netloc not in ("kyfw.12306.cn", "www.12306.cn"):
            raise Handoff("页面已离开官网，已停止。")
        await self.page.goto(SEARCH, wait_until="domcontentloaded", timeout=30000)
        await self.page.locator("#fromStationText").wait_for()
        await asyncio.sleep(0.7)
        if not self.safe():
            raise Handoff("请在官网完成登录或核验。")

    async def fill(self):
        if not self.safe():
            raise Handoff("无法确定当前查询页面。")
        for side, city in [("from", self.t.src), ("to", self.t.dst)]:
            if not re.fullmatch(r"[\u4e00-\u9fff]{2,14}", city):
                raise Handoff("请检查发到站名。")
            field = self.page.locator("#" + side + "StationText")
            for style in (Style.FIRST_LETTER, Style.NORMAL):
                await field.click()
                await field.fill("")
                await field.press_sequentially("".join(lazy_pinyin(city, style=style)), delay=75)
                option = self.page.locator("span.ralign:visible").filter(
                    has_text=re.compile("^" + city + "$")
                )
                try:
                    await option.click(timeout=1800)
                    break
                except BrowserTimeout:
                    await field.press("Escape")
            else:
                raise Handoff(f"未找到唯一的{city}站，请在官网核对站名。")
            self.codes[side] = await self.page.locator("#" + side + "Station").input_value()
        day = self.page.locator("input#train_date")
        await day.fill(self.t.day)
        await day.press("Tab")
        if not await self.matches():
            raise Handoff("网站未接受所选日期或车站，请检查预售期和站名。")

    async def matches(self):
        if self.page.is_closed() or not self.safe():
            return False
        if not self.codes.get("from") or not self.codes.get("to"):
            return False
        fields = await self.page.evaluate("""()=>["#fromStationText","#fromStation","#toStationText","#toStation","input#train_date"].map(selector=>{
            const items=document.querySelectorAll(selector);
            return items.length===1 ? items[0].value : null;
        })""")
        return self.safe() and fields == [
            self.t.src,
            self.codes["from"],
            self.t.dst,
            self.codes["to"],
            self.t.day,
        ]

    async def search(self):
        if self.query_started:
            raise Handoff("本次查询已经发出，不重复提交。")
        if not await self.matches():
            raise Handoff("查询条件变化，已暂停。")
        auto = self.page.locator("#autoSubmit")
        if await auto.count() != 1 or await auto.is_checked():
            raise Handoff("无法确认自动提交已关闭，请在官网手动核对。")
        if await self.page.locator("#queryLeftTable tr[id^=ticket_]:visible").count():
            raise Handoff("页面已有查询结果，请手动核对，避免重复查询。")
        self.query_started = True
        await self.page.locator("#query_ticket").click()
        try:
            await self.live_rows().first.wait_for(timeout=14000)
        except BrowserTimeout as exc:
            raise Handoff("官网未显示可读取的车次，可能未开售、没有车次或需要核验。请本人查看。") from exc

    def live_rows(self):
        return self.page.locator('#queryLeftTable > tr[id^="ticket_"]:visible')

    async def table(self):
        # 每次都从页面重读可见车次、时间、席别、票价与库存，只有原始内容完全相同时才复用解析结果。
        text = await self.live_rows().evaluate_all(ROW_READER, SEATS)
        key = self.t.day, text
        if key != self.snapshot:
            self.parsed = parse_live(json.loads(text), self.t)
            self.snapshot = key
        return self.parsed

    async def read(self):
        if not self.query_started or not await self.matches():
            raise Handoff("页面或查询条件已变化，先前推荐已撤销。")
        table = self.page.locator("#queryLeftTable")
        if not await table.is_visible():
            raise Handoff("当前没有可读的余票表。")
        # 只在本机内存中比较车次表，不采集登录、乘车人或付款页面。
        if await self.page.locator(SENSITIVE).count():
            raise Handoff("请在官网完成核验，已停止监视。")
        rows = await self.table()
        if not self.safe():
            raise Handoff("窗口已离开查询页。")
        # 全表用结构化行核对。只比较视口中的表格像素，避免长表截图拖慢下一轮对话。
        clip = (
            None
            if self.oldrows is None
            else await table.evaluate("""el=>{
            const r=el.getBoundingClientRect(), x=Math.max(0,r.left), y=Math.max(0,r.top);
            return {x,y,width:Math.min(innerWidth,r.right)-x,height:Math.min(innerHeight,r.bottom)-y}
        }""")
        )
        image = None
        diff = 0
        # 用户刚说完时必须重新核对所有报价。此时无需另截一张图判断是否需要更新。
        if clip and clip["width"] > 2 and clip["height"] > 2:
            data = await self.page.screenshot(clip=clip, timeout=4000)
            image = Image.open(io.BytesIO(data)).convert("RGB")
            previous = self.prev if self.prev and self.prev.size == image.size else None
            diff = frame_diff_score(previous, image, color=True)
        changed = self.oldrows != rows
        self.prev, self.oldrows = image, rows
        self.checks += 1
        if not changed and diff < 0.008:
            return None
        yes, no = rank(self.t, rows)
        best = yes[0]["code"] if yes else ""
        if not await self.matches():
            raise Handoff("条件已变化，已撤销推荐。")
        return dict(
            best=best,
            rows=yes + no,
            waiting=[r["code"] for r in no if r["reason"] == "候补需核实预付款"],
            changed=changed,
            check=self.checks,
        )
