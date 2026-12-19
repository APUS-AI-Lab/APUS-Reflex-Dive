// 用固定的监控响应验证等待和恢复提示。实际窗口采集需另用桌面入口验证。
const assert = require("node:assert/strict");
const path = require("node:path");
const {chromium} = require("playwright");

// 直接核对画布上的白球、金色格口、白球所在的数字和上方主选号码。
async function checkPockets(page) {
  const result = await page.evaluate(() => {
    const ctx = document.getElementById("wheelCanvas").getContext("2d");
    // 每个位置取自实际绘制指令，测试不调用轮盘的定位函数。
    const original = {};
    let arcs, labels, sectors, outline;
    for (const method of ["arc","ellipse","stroke","fillText"]) {
      original[method] = ctx[method];
      ctx[method] = function(...args) {
        const [x,y,r] = args;
        if (method === "arc") arcs.push([x,y]);
        if (method === "ellipse" && args[6]-args[5] > 0 && args[6]-args[5] < .2) {
          outline = (args[5]+args[6])/2;
        }
        if (method === "stroke" && this.strokeStyle === "#ffda79" && this.lineWidth >= 3) {
          sectors.push(outline);
        }
        if (method === "fillText") {
          const p = this.getTransform().transformPoint({x:args[1],y:args[2]});
          labels.push([String(args[0]), (p.x-750)/2, (p.y-620)/2]);
        }
        return original[method].apply(this,args);
      };
    }
    const draw = snap => {
      arcs = []; labels = []; sectors = []; outline = null;
      renderPrediction(snap, null, []);
    };
    const sameAngle = (a,b) => Math.abs(Math.atan2(Math.sin(a-b),Math.cos(a-b))) < .0001;
    let checked = 0;
    try {
      for (const size of [37,38]) {
        for (let i=0; i<size; i++) {
          const id = i === 37 ? "00" : String(i);
          const obs = {t:1, ball_angle_rad:1.25, rotor_angle_rad:i*.37-3, params:{wheel_pockets:size}};
          draw(obs);
          if (arcs.length !== 1 || Math.hypot(...arcs[0]) < 120 || sectors.length) {
            throw Error("锁定前应只显示外轨白球");
          }
          draw({...obs,t:2,locked:true,ball_angle_rad:i===37 ? null : 1.25,
            top5:[{outcome_id:id,label:id,probability:.2}],sector_top3:[id],sector_top5:[id]});
          const primary = document.getElementById("primaryNum").textContent;
          if (primary!==id || labels.length!==size || sectors.length!==1 || arcs.length!==1) {
            throw Error(size+" 格的 "+id+" 未同步显示唯一的白球、主选格和号码");
          }
          const [,lx,ly] = labels.find(([n]) => n===primary);
          const [x,y] = arcs[0];
          const angle = Math.atan2(ly/.45,lx);
          const radius = Math.hypot(x,y/.45);
          if (!sameAngle(angle,sectors[0]) || !sameAngle(angle,Math.atan2(y/.45,x)) ||
              radius<185 || radius>218) throw Error(size+" 格的 "+id+" 白球没有落在主选格内");
          const pixel = ctx.getImageData(Math.round(750+x*2),Math.round(620+y*2),1,1).data;
          if (Math.min(...pixel)<220) throw Error("主选格内没有可见的白球");
          checked++;
        }
      }
      return checked;
    } finally {
      Object.assign(ctx,original);
    }
  });
  assert.equal(result,75);
  console.log("单零盘 37 格、双零盘 38 格的白球、高亮格和预测数字一致。");
}

// 逐个模拟显示帧检查低频观测、跨零角、漏检、落格和切换来源。
async function checkSpinContinuity(page) {
  const results = await page.evaluate(() => {
    const ctx = document.getElementById("wheelCanvas").getContext("2d");
    const raf = window.requestAnimationFrame, cancel = window.cancelAnimationFrame;
    const drawArc = ctx.arc;
    const frames = new Map();
    let sequence=0, now=performance.now(), positions=[];
    window.requestAnimationFrame = fn => {frames.set(++sequence,fn);return sequence;};
    window.cancelAnimationFrame = id => frames.delete(id);
    ctx.arc = function(x,y,...args) {positions.push([x,y]);return drawArc.call(this,x,y,...args);};
    const tick = () => {
      const todo = [...frames.values()];
      frames.clear();
      now += 1000/60;
      for (const fn of todo) fn(now);
    };
    const counts = [];
    try {
      for (const sign of [1,-1]) {
        renderPrediction({t:0},null);
        let previous, drawn=0, inside=0, done=false;
        const params = {wheel_pockets:38,fitted_omega_r:-sign};
        const obs = i => ({t:i/60,ball_angle_rad:(6.1+sign*i/12)%(2*Math.PI),
          rotor_angle_rad:2-sign*i/60,ball_rev_s:5/(2*Math.PI),params});
        for (let i=0;i<190;i++) {
          positions=[];
          if (i<48 && i%4===0) {
            const snap=obs(i);
            if (i>=16 && i<=36) snap.ball_angle_rad=null;
            renderPrediction(snap,null,[],true);
          }
          if (i>=48 && i%4===0) {
            renderPrediction({...obs(48),locked:true,top5:[{outcome_id:"00",label:"00",probability:.2}],
              sector_top3:[1,"00",27],sector_top5:[13,1,"00",27,10]},null,[],true);
          }
          tick();
          if (done) {
            if (positions.length) throw Error("已落格仍在重画");
            continue;
          }
          if (!positions.length) throw Error("第 "+i+" 个显示帧没有白球");
          const [x,y]=positions.at(-1);
          if (previous) {
            const step=Math.hypot(previous[0]-x,previous[1]-y);
            if (step>63) throw Error("白球出现跳跃 "+step);
            if (i>6 && i<48 && step<.1) throw Error("跟踪中白球停帧 "+i);
          }
          previous=[x,y];drawn++;
          const r=Math.hypot(x,y/.45);
          if (r>214 && r<286) inside++;
          if (document.getElementById("primaryNum").textContent==="00") {
            if (Math.abs(r-201)>1) throw Error("号码出现时尚未落格");
            done=true;
          }
        }
        if (!done || inside<4) throw Error("没有连续经过外轨与格口之间的区域");
        counts.push(drawn);
        renderPrediction(obs(0),null,[],true);
        tick();
        renderPrediction({t:0},null);
        positions=[];tick();
        if (positions.length || frames.size) throw Error("已换源仍在绘制旧轨迹");
      }
    } finally {
      window.requestAnimationFrame=raf;window.cancelAnimationFrame=cancel;ctx.arc=drawArc;
    }
    return counts;
  });
  console.log("顺、逆时针轨迹从跟踪至落格的连续显示帧数", ...results);
}

(async () => {
  const browser = await chromium.launch({channel: "chrome"});
  try {
    const context = await browser.newContext();
    const page = await context.newPage();
    const errors = [];
    page.on("pageerror", e => errors.push(e.message));
    const live = {window: {app_name: "Player"}, spin_count: 1, frames_processed: 1,
      preview: "data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///ywAAAAAAQABAAACAUwAOw==",
      preview_size: [320,180], snapshot: null, waiting_for_view: false};
    const calls = [];
    await page.addInitScript(() => {
      window.nativeMessages = [];
      window.webkit = {messageHandlers: {roulette: {postMessage(m) {window.nativeMessages.push(m);}}}};
    });
    const delays = new Map();
    function delayNext(action) {
      let release;
      delays.set(action, new Promise(resolve => {release = resolve;}));
      return release;
    }
    await page.context().route("http://127.0.0.1/**", async route => {
      const url = new URL(route.request().url());
      if (url.pathname.startsWith("/api/")) {
        const action = url.pathname.split("/").pop();
        calls.push(action);
        const delay = delays.get(action);
        delays.delete(action);
        if (delay) await delay;
        const id = action === "start" ? route.request().postDataJSON().window : "";
        return route.fulfill({json: {running: true, live, session: "test-" + id, upload_id: "old-file"}});
      }
      const file = url.pathname === "/sim" ? "sim.html" : path.basename(url.pathname);
      assert.ok(["sim.html", "sim.js", "sim.css"].includes(file));
      return route.fulfill({path: path.join(__dirname, "../reflexdive/ui/static", file)});
    });
    // 浏览器只收视频文件。没有共享接口时，不让用户寻找不存在的共享按钮。
    for (const available of [false, true]) {
      const web = await page.context().newPage();
      web.on("pageerror", e => errors.push(e.message));
      await web.addInitScript(enabled => {
        Object.defineProperty(navigator, "mediaDevices", {
          value: enabled ? {getDisplayMedia: async () => {throw new DOMException("", "NotAllowedError");}} : {}
        });
      }, available);
      await web.goto("http://127.0.0.1/sim");
      const hint = await web.locator("#emptyHint").textContent();
      assert.equal(await web.locator("#shareBtn").isVisible(), available);
      assert.equal(hint.includes("共享窗口或标签页"), available, hint);
      assert.match(hint, /桌面版/);
      assert.match(await web.locator("#emptyTitle").textContent(), /视频/);
      assert.ok(await web.locator("#desktopGuide").isVisible());
      await web.locator("#desktopGuide").click();
      assert.ok(await web.locator("#desktopCommand").isVisible());
      assert.equal(await web.locator("#desktopCommand").textContent(), ".venv/bin/python -B -m scripts.roulette_demo");
      await web.evaluate(() => window.acceptWindow(77, 15));
      assert.equal(calls.length, 0);
      await web.close();
    }
    await page.goto("http://127.0.0.1/sim");
    assert.match(await page.locator("#emptyHint").textContent(), /标题栏.*青色/);
    assert.ok(await page.locator("#desktopGuide").isHidden());
    assert.ok(await page.locator("#shareBtn").isHidden());
    await page.evaluate(() => window.acceptWindow(77, 15));
    const wait = text => page.waitForFunction(
      t => document.getElementById("sourceTag").textContent === t, text, {timeout: 4700}).catch(async () => {
        throw new Error(`期望“${text}”，实际“${await page.locator("#sourceTag").textContent()}” ${errors.join(" ")}`);
      });
    await wait("实时监控中");
    live.waiting_for_motion = true;
    live.frames_processed++;
    await wait("画面静止");
    assert.match(await page.locator("#lockSub").textContent(), /播放/);
    live.waiting_for_motion = false;
    live.frames_processed++;
    live.snapshot = {t: 4, ball_angle_rad: 1, lock_block_reason: "暂时看不到零号格"};
    await wait("实时监控中");
    assert.equal(await page.locator("#lockSub").textContent(), "暂时看不到零号格");
    await wait("等待新画面");
    assert.ok(await page.locator("#liveStopBtn").isVisible());
    live.frames_processed++;
    live.waiting_for_view = true;
    await wait("等待全景");
    live.waiting_for_view = false;
    live.frames_processed++;
    live.snapshot = live.lock_frame = {t: 16, locked: true, params: {wheel_pockets: 38, fitted_c0: .4, fitted_omega_r: 1}, fit_rmse_rad: .1, audio_rms: 0, audio_impulse: 0, top5: [{label: "00", outcome_id: "00",
      color: "green", probability: 0.15}], sector_top3: [1,"00",27], sector_top5: [13,1,"00",27,10],
      sector_top3_prob: 0.31, sector_top5_prob: 0.5};
    await wait("实时监控中");
    const badge = page.locator("#phasePill");
    assert.match(await badge.textContent(), /监控.*16\.00/);
    assert.equal(await page.locator("#primaryNum").textContent(), "00");
    const locked = await page.locator("#prediction").screenshot();
    live.waiting_for_view = true;
    await wait("等待全景");
    live.waiting_for_view = false;
    live.frames_processed++;
    await wait("实时监控中");
    assert.ok(locked.equals(await page.locator("#prediction").screenshot()));
    assert.equal(calls.filter(x => x === "start").length, 1);
    assert.ok(!calls.includes("stop"));
    await page.locator("#liveStopBtn").click();
    await wait("已停止");
    assert.equal(calls.filter(x => x === "stop").length, 1);
    live.snapshot = live.lock_frame = null;
    const drag = id => page.evaluate(id => {window.acceptWindow(id, 15);}, id);
    const captured = () => page.evaluate(() => window.nativeMessages
      .filter(m => m.op === "capture").map(m => m.window));
    const areaEnabled = () => page.evaluate(() => window.nativeMessages.filter(m => m.op === "area").at(-1).enabled);
    const pending = action => page.waitForRequest(r => new URL(r.url()).pathname.endsWith("/" + action), {timeout: 3000});

    // 窗口还在连接时连续拖入，只允许最后一次选择开始采集。
    const releaseStart = delayNext("start");
    const first = pending("start");
    await drag(81);
    await first;
    const enabledWhileConnecting = await areaEnabled();
    await drag(82);
    await drag(83);
    releaseStart();
    await wait("实时监控中");
    assert.deepEqual(await captured(), [77, 83]);
    assert.ok(enabledWhileConnecting);
    assert.notEqual(await page.locator("#primaryNum").textContent(), "00");

    // 旧窗口退出后还在等待停止响应，新窗口应能接手。
    const releaseStop = delayNext("stop");
    const stopping = pending("stop");
    await page.evaluate(() => {window.nativeError("test-83", "旧窗口已关闭");});
    await stopping;
    await drag(84);
    releaseStop();
    await page.waitForFunction(() => window.nativeMessages.some(m => m.op === "capture" && m.window === 84),
      null, {timeout: 3000});
    await wait("实时监控中");
    await page.evaluate(() => window.nativeError("test-83", "过期的采集错误"));
    assert.deepEqual(await captured(), [77, 83, 84]);
    assert.ok(await page.locator("#empty").isHidden());
    await page.locator("#liveStopBtn").click();
    await wait("已停止");

    // 后到的文件响应不能再次发起分析或覆盖正在监控的画面。
    const releaseUpload = delayNext("upload");
    const uploading = pending("upload");
    await page.locator("#fileInput").setInputFiles({
      name:"old.mp4", mimeType:"video/mp4", buffer:Buffer.from("delayed upload")
    });
    await uploading;
    const enabledWhileUploading = await areaEnabled();
    await drag(85);
    const uploaded = page.waitForResponse(r => new URL(r.url()).pathname.endsWith("/upload"), {timeout: 3000});
    releaseUpload();
    await uploaded;
    await wait("实时监控中");
    assert.ok(enabledWhileUploading);
    assert.deepEqual(await captured(), [77, 83, 84, 85]);
    assert.ok(!calls.includes("run"));
    await page.locator("#liveStopBtn").click();
    await wait("已停止");
    await checkPockets(page);
    await checkSpinContinuity(page);
    assert.deepEqual(errors, []);
    console.log("监控自动恢复、锁定后右屏像素一致、手动停止、快速换窗、旧窗退出和上传中换窗通过。");
  } finally {
    await browser.close();
  }
})().catch(e => {console.error(e.message); process.exitCode = 1;});
