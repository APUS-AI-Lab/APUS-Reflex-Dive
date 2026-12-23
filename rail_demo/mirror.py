"""只向本机助手窗口转发已打开的 12306 公开页面像素。"""

import asyncio
import base64
from urllib.parse import urlsplit

from playwright.async_api import Error as BrowserError

HOME = "https://www.12306.cn/index/"
SEARCH = "https://kyfw.12306.cn/otn/leftTicket/init"
SENSITIVE = (
    'input[type="password"]:visible, #loginSubAsyn:visible, #qr_submit1:visible, '
    "#J-login:visible, #loginForm:visible, #J-qrImg:visible, #passenger-list:visible"
)


def public(url):
    p = urlsplit(url)
    return p._replace(query="", fragment="").geturl() in {HOME, HOME + "index.html", SEARCH}


class Mirror:
    def __init__(self, page, ui):
        self.page, self.ui = page, ui
        self.enabled = True
        self.transcribing = False
        self.size = None
        self.revision = 0
        self.page.on("framenavigated", self.navigated)

    def navigated(self, frame):
        if frame == self.page.main_frame:
            self.revision += 1

    async def show(self, src="", label=""):
        if not self.ui.is_closed():
            await self.ui.evaluate("([src,label])=>window.frame(src,label)", [src, label])

    async def allowed(self):
        return (
            self.enabled
            and not self.page.is_closed()
            and public(self.page.url)
            and not await self.page.locator(SENSITIVE).count()
        )

    async def tick(self):
        if not await self.allowed():
            msg = "已暂停镜像，请在官网原页操作。"
            if self.page.is_closed():
                msg = "官网标签页已关闭，请重启演示。"
            await self.show("", msg)
            return
        revision = self.revision
        # 官网用桌面布局。按显示区域等比选择浏览器视口，避免窄屏截去查询按钮。
        box = await self.ui.evaluate(
            "()=>{const e=document.getElementById('viewport');return e?[e.clientWidth,e.clientHeight]:null}"
        )
        if box and min(box) > 0:
            width = max(1230, box[0])
            size = {"width": width, "height": max(370, min(2600, round(width * box[1] / box[0])))}
            if size != self.size:
                await self.page.set_viewport_size(size)
                self.size = size
        image = await self.page.screenshot(
            type="jpeg",
            quality=90,
            timeout=2600,
            mask=[
                self.page.locator(
                    '#login_user:visible:not(:has-text("登录")), #J-userName:visible, #J-login-name:visible, .login-name:visible'
                )
            ],
            mask_color="#dce3ed",
        )
        if revision != self.revision or not await self.allowed():
            await self.show("", "官网页面正在切换。")
            return
        await self.show(
            "data:image/jpeg;base64," + base64.b64encode(image).decode("ascii"),
            urlsplit(self.page.url).netloc,
        )

    async def run(self):
        while not self.ui.is_closed():
            try:
                await self.tick()
            except BrowserError:
                if self.ui.is_closed():
                    return
                try:
                    await self.show("", "等待官网画面恢复。")
                except BrowserError:
                    return
            await asyncio.sleep(1.2 if self.transcribing else 0.32 if self.enabled else 0.65)
