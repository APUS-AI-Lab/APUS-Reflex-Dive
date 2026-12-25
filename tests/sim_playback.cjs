// 用本机 /sim 页和至少一段可追踪的实拍视频核对锁定行为。测试不会要求命中指定号码。
const assert = require("node:assert/strict");
const {chromium} = require("playwright");

async function check(page, file) {
  const right = page.locator("#prediction");
  const left = page.locator(".stage-wrap");
  const slider = page.locator("#timeSlider");
  const number = () => page.locator("#primaryNum").textContent();
  const run = page.waitForResponse(r => new URL(r.url()).pathname === "/api/sim/run", {timeout:90000});
  await page.locator("#fileInput").setInputFiles(file);
  assert.equal(await number(),"–");
  const {report, error} = await (await run).json();
  assert.ok(report?.locked_prediction, error || "实拍视频未锁定");
  const lock = report.locked_prediction;
  const first = report.timeline.findIndex(f => f.locked);
  assert.equal(first,lock.frame_index);
  assert.ok(first > 1 && first < report.frame_count-1);
  await page.waitForFunction(() => document.querySelector("video").currentTime > 0);
  const seek = async i => {
    await slider.evaluate((el, index) => {
      el.value = index;
      el.dispatchEvent(new Event("input"));
    },i);
    await page.waitForFunction(() => !document.querySelector("video").seeking);
  };
  await seek(0);
  const idle = await right.screenshot();
  await seek(first-1);
  assert.equal(await number(),"–");
  assert.ok(!idle.equals(await right.screenshot()), "锁定前未显示轨迹变化");
  await seek(first);
  assert.equal(await number(),String(lock.primary_outcome.outcome_id));
  assert.equal(await page.locator("#prediction.locked").count(),1);
  const locked = await right.screenshot();
  const original = await left.screenshot();
  const count = await page.evaluate(start => {
    window.changes = 0;
    window.watcher = new MutationObserver(records => {window.changes += records.length;});
    window.watcher.observe(document.querySelector("#prediction"),
      {attributes:true,childList:true,subtree:true,characterData:true});
    const slider = document.querySelector("#timeSlider");
    const ctx = document.querySelector("#wheelCanvas").getContext("2d");
    let draws = 0;
    const clear = ctx.clearRect.bind(ctx);
    ctx.clearRect = (...args) => {draws++; clear(...args);};
    for (let i=start+1; i<=Number(slider.max); i++) {
      slider.value = i;
      slider.dispatchEvent(new Event("input"));
    }
    ctx.clearRect = clear;
    return draws;
  },first);
  assert.equal(count,0);
  await seek(first);
  await page.locator("#speed").selectOption("2");
  await page.locator("#playBtn").click();
  await page.waitForFunction(() => document.querySelector("video").ended);
  assert.equal(await page.evaluate(() => {window.watcher.disconnect(); return window.changes;}),0);
  assert.ok(locked.equals(await right.screenshot()), "锁定后右屏像素有变化");
  assert.ok(!original.equals(await left.screenshot()), "左侧没有继续播放");
  await page.locator("#restartBtn").click();
  assert.equal(await number(),"–");
  await seek(report.frame_count-1);
  assert.ok(locked.equals(await right.screenshot()), "跨过锁定点时没有还原首次结果");
  await seek(first-1);
  assert.equal(await page.locator("#prediction.locked").count(),0);
  console.log("预测",lock.primary_outcome.outcome_id,"锁定时间",lock.t_lock,"秒，之后",
    report.frame_count-first-1,"帧没有重绘。右屏像素一致，左侧继续播放，重播和拖动通过。");
}

(async()=>{
  const [url,...files] = process.argv.slice(2);
  assert.ok(url && files.length, "请指定本机演示地址和至少一个视频文件");
  const browser = await chromium.launch({channel:"chrome"});
  try {
    const page = await browser.newPage({viewport:{width:1366,height:800}});
    const errors = [];
    page.on("pageerror",e => errors.push(e.message));
    await page.goto(url);
    assert.equal(await page.locator("#prediction.locked").count(),0);
    assert.equal(await page.locator("#empty").isVisible(),true);
    for (const file of files) await check(page,file);
    assert.deepEqual(errors,[]);
  } finally { await browser.close(); }
})().catch(error => {console.error(error.message); process.exitCode=1;});
