"""在独立的 Chrome 标签页里验证镜像来源、同步、暂停和敏感页遮挡。"""

import asyncio

from playwright.async_api import async_playwright

from rail_demo.mirror import Mirror, public


def test_public_pages():
    assert public("https://www.12306.cn/index/")
    assert public("https://kyfw.12306.cn/otn/leftTicket/init?linktypeid=dc")
    for url in [
        "https://kyfw.12306.cn/otn/resources/login.html",
        "https://kyfw.12306.cn/otn/confirmPassenger/initDc",
        "https://www.12306.cn.evil.org/index/",
        "file:///tmp/a",
        "http://www.12306.cn/index/",
    ]:
        assert not public(url)


def test_chrome_mirror():
    async def run():
        async with async_playwright() as pw:
            b = await pw.chromium.launch(channel="chrome", headless=True)
            c = await b.new_context()
            p = await c.new_page()
            u = await c.new_page()
            await c.route(
                "**/*",
                lambda route: route.fulfill(
                    content_type="text/html; charset=utf-8",
                    body="<body style='background:red;height:2400px'><h1>测试页</h1></body>",
                ),
            )
            await u.set_content(
                '<img id="screen"><script>window.frame=(src,msg)=>{screenMsg=msg;document.querySelector("img").src=src}</script>'
            )
            await p.goto("https://www.12306.cn/index/")
            m = Mirror(p, u)
            await m.tick()
            before = await u.locator("img").get_attribute("src")
            assert before.startswith("data:image/jpeg;base64,")
            await p.evaluate("document.body.style.background='blue'")
            await m.tick()
            assert before != await u.locator("img").get_attribute("src")
            await p.evaluate("document.body.innerHTML='<input type=password>'")
            await m.tick()
            assert not await u.locator("img").get_attribute("src")
            await p.goto("https://kyfw.12306.cn/otn/resources/login.html")
            await m.tick()
            assert not await u.locator("img").get_attribute("src")
            await b.close()

    asyncio.run(run())
