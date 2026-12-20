"use strict";
// 用可控的显示时钟和画布记录逐帧检查网页，无需浏览器或外部视频。
const {test} = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const source = fs.readFileSync(path.join(__dirname, "../reflexdive/ui/static/sim.js"), "utf8");
const html = fs.readFileSync(path.join(__dirname, "../reflexdive/ui/static/sim.html"), "utf8");
const inputs = new Map([...html.matchAll(/<input\b[^>]*>/g)].map(([tag]) => {
  const attrs = Object.fromEntries([...tag.matchAll(/(\w+)="([^"]*)"/g)].map(([,k,v])=>[k,v]));
  return [attrs.id,{...attrs,defaultValue:attrs.value,checked:/\bchecked\b/.test(tag)}];
}));
const tau = 2*Math.PI;
const delta = a => Math.atan2(Math.sin(a),Math.cos(a));
const single = "0 32 15 19 4 21 2 25 17 34 6 27 13 36 11 30 8 23 10 5 24 16 33 1 20 14 31 9 22 18 29 7 28 12 35 3 26".split(" ");
const double = "0 28 9 26 30 11 7 20 32 17 5 22 34 15 3 24 36 13 1 00 27 10 25 29 12 8 19 31 18 6 21 33 16 4 23 35 14 2".split(" ");

function page(onMessage) {
  const pending = new Map(), dom = new Map(), frames = [];
  let seq = 0, now = 0, center;
  const noop = () => {};
  const ctx = new Proxy({
    clearRect() {frames.push({});},
    ellipse(x,y,a,b,rot,start,end) {center = (start+end)/2;},
    stroke() {if (this.strokeStyle==="#ffda79" && this.lineWidth===3.5) frames.at(-1).gold=center;},
    fillText(n) {if (this.fillStyle==="#15202e") frames.at(-1).number=n;},
    arc(x,y,r) {frames.at(-1).ball = [x,y,r];},
    createRadialGradient() {return {addColorStop:noop};}
  }, {get:(target,k) => target[k] ?? noop});
  function el(id) {
    if (!dom.has(id)) dom.set(id,{
      style:{}, classList:{toggle:noop,remove:noop}, firstElementChild:{style:{}}, value:"1",
      getBoundingClientRect:()=>({x:0,y:0,width:640,height:360}),
      ...inputs.get(id), listeners:{},
      addEventListener(name,fn){this.listeners[name]=fn;},
      setAttribute:noop, removeAttribute:noop, load:noop, pause:noop,
      append:noop, replaceChildren:noop, getContext:() => ctx, play:async()=>{}, currentTime:0
    });
    return dom.get(id);
  }
  const context = vm.createContext({
    document:{getElementById:el,createElement:el,querySelector:el,addEventListener:noop},
    navigator:{},window:{addEventListener:noop,webkit:onMessage ? {
      messageHandlers:{roulette:{postMessage:onMessage}}}:null},
    ResizeObserver:class {observe(){}},innerWidth:1200,location:{search:""},URLSearchParams,
    performance:{now:()=>now}, setTimeout:noop, clearTimeout:noop,
    requestAnimationFrame:fn => {pending.set(++seq,fn);return seq;},
    cancelAnimationFrame:id => pending.delete(id),
    fetch:async()=>({ok:true,json:async()=>({running:true,live:context.live})})
  });
  const run = code => vm.runInContext(code,context);
  run(source);
  return {
    run,el,frames,context,
    number:()=>String(el("primaryNum").textContent),
    render:(snap,continuous=true)=>context.renderPrediction(snap,null,[],continuous),
    async poll(live,job=0) {context.live=live;await context.pollLive(job);},
    tick(ms=1000/60) {
      now+=ms;
      for (const [id,fn] of [...pending]) if (pending.delete(id)) fn(now);
      return frames.at(-1);
    }
  };
}
function sample(t,dir=1,size=38) {
  const a=(6.1+dir*t*5)%tau;
  return {t,ball_angle_rad:a,ball_xy:[11,32],ball_rev_s:5/tau,rotor_angle_rad:2-dir*t,
    params:{wheel_pockets:size,fitted_omega_r:-dir,fitted_c0:0},fit_rmse_rad:0,
    predicted_path_angles:[a,a+dir*.1],audio_rms:0,audio_impulse:0,tracker_backend:"motion"};
}
function lock(t,lead=3,n="00",dir=1,size=38) {
  return {...sample(t,dir,size),locked:true,estimated_drop_in_s:lead,
    top5:[{outcome_id:n,label:n,probability:.2}],sector_top3:[n],sector_top5:[n]};
}
function checkFinal(p,n,angle) {
  const {number,gold,ball:[x,y,r]}=p.frames.at(-1);
  assert.equal(p.number(),n);
  assert.equal(number,n);
  assert.ok(Math.abs(delta(gold-angle))<1e-6);
  assert.ok(Math.hypot(x-201*Math.cos(angle),y-201*.45*Math.sin(angle))<1e-5);
  assert.equal(r,7);
}
test("单零盘和双零盘共 75 格的球、金色格、号码同步对齐",()=>{
  const p=page();
  for (const wheel of [single,double]) for (const [index,n] of wheel.entries()) {
    p.render({t:0},false);
    p.render(lock(0,0,n,1,wheel.length),false);
    checkFinal(p,n,2+tau*index/wheel.length);
  }
});
for (const dir of [1,-1]) test("角速度方向 "+dir+"，跨零、短时缺测、三秒预测和锁定逐帧衔接",()=>{
  const p=page();
  let previous;
  const locked=lock(.8,3,"00",dir);
  for(let i=0;i<48+180;i++) {
    if (i%4===0) {
      const s=sample(i/60,dir);
      if (i===16 || i===20) s.ball_xy=s.ball_angle_rad=null;
      p.render(i<48?s:locked);
    }
    const count=p.frames.length;
    const frame=p.tick();
    assert.equal(p.frames.length,count+1,"显示帧未更新 "+i);
    assert.equal(frame.gold,undefined);
    assert.equal(p.number(),"–","号码过早出现 "+i);
    const [x,y,r]=frame.ball;
    const drop=(9.5-r)/2.5;
    const angle=Math.atan2((y+11*(1-drop))/.45,x);
    if (previous!=null) {
      const d=dir*delta(angle-previous);
      assert.ok(d>=-1e-6 && d<.19,"转向或角度跳变 "+i+" "+d);
      if (i>6 && i<48) assert.ok(d>.0002);
    }
    previous=angle;
  }
  p.tick();
  checkFinal(p,"00",2-dir*3.8+Math.PI);
  const count=p.frames.length;
  p.render(locked);
  p.tick();
  assert.equal(p.frames.length,count);
});
test("短时没有新帧仍能推算，长时间缺测时停住并明确提示",()=>{
  const p=page();
  p.render(sample(0));p.tick();
  const initial=p.frames.length;
  for (let i=0;i<35;i++) p.tick();
  assert.equal(p.frames.length-initial,35);
  assert.match(p.el("lockSub").textContent,/推算/);
  for(let i=0;i<120;i++) p.tick();
  assert.match(p.el("lockSub").textContent,/暂停|停止/);
  assert.ok(p.frames.at(-1).ball);
  const count=p.frames.length;
  p.tick();
  assert.equal(p.frames.length,count);
  p.render(sample(2.7));p.tick();
  assert.equal(p.frames.length,count+1);
});
test("运动追踪无坐标的后端估计帧不能冒充实测",()=>{
  const p=page();
  p.render(sample(0));p.tick();
  for(let i=1;i<=120;i++) {
    p.render({...sample(i/60),ball_xy:null});p.tick();
    if(i===6) assert.match(p.el("lockSub").textContent,/推算/);
  }
  assert.match(p.el("lockSub").textContent,/暂停|停止/);
});
test("本地回放暂停和缓冲不跳到结果，续播按视频时间落格，回拖清除旧结果",()=>{
  const p=page();
  const first=lock(.1,3);
  p.context.report={timeline:[sample(0),first,sample(4)],duration_s:4};
  p.run("currentReport=report;lockFrame=report.timeline[1];renderSnapshot(0);play()");
  const video=p.el("videoEl");
  video.currentTime=.1;p.tick();p.tick();
  video.currentTime=.5;p.tick();p.run("pause()");
  assert.equal(p.number(),"–");
  const count=p.frames.length;
  p.tick(5000);
  assert.equal(p.frames.length,count);
  p.run("play()");
  for(let i=0;i<210;i++)p.tick();
  assert.equal(p.number(),"–");
  video.currentTime=3.11;p.tick();
  checkFinal(p,"00",2-3.1+Math.PI);
  p.run("pause();seek(0)");
  assert.equal(p.number(),"–");
  assert.equal(p.el("historyCard").style.display,"none");
});
test("连续换局直接锁定时保留前局历史，等待新画面不擦除历史，换源拒绝旧回调",async()=>{
  const p=page();
  p.run("monitoring=true");
  const history=[{spin:1,primary:"00",t_lock:1,lead_seconds:3}];
  const first=lock(1);
  await p.poll({spin_count:1,frames_processed:1,snapshot:sample(0),history:[]});p.tick();
  await p.poll({spin_count:1,frames_processed:2,snapshot:first,lock_frame:first,history});p.tick();
  const second=lock(5,2,"32",1,37);
  const two=[{spin:2,primary:"32",t_lock:5,lead_seconds:2},...history];
  await p.poll({spin_count:2,frames_processed:3,snapshot:null,lock_frame:second,history:two});p.tick();
  assert.equal(p.number(),"–");
  assert.equal(p.el("historyCard").style.display,"block");
  assert.match(p.el("histList").innerHTML,/第 1 局/);
  assert.doesNotMatch(p.el("histList").innerHTML,/第 2 局/);
  for(let i=0;i<121;i++)p.tick();
  checkFinal(p,"32",2-7+tau/37);
  await p.poll({spin_count:3,frames_processed:4,snapshot:null,waiting_for_view:true,history:two});
  assert.equal(p.number(),"–");
  assert.equal(p.el("historyCard").style.display,"block");
  assert.match(p.el("histList").innerHTML,/第 2 局/);
  await p.poll({spin_count:3,frames_processed:5,snapshot:sample(6),history:two});p.tick();
  p.run("generation++;clearPlayback()");
  const count=p.frames.length;
  await p.poll({spin_count:2,frames_processed:3,snapshot:second,lock_frame:second,history:two},0);p.tick();
  assert.equal(p.frames.length,count);
  assert.equal(p.number(),"–");
  assert.equal(p.el("historyCard").style.display,"none");
});
test("交替拖入两个窗口四次，旧窗口延迟到达的锁定和采集错误不能覆盖新窗口",async()=>{
  const messages=[];
  const p=page(msg=>messages.push(msg));
  let requestNo=0,releaseOld;
  p.context.fetch=async(url,options)=>{
    if(url.endsWith("start")) {
      const id=JSON.parse(options.body).window;
      const session=id+"-"+(++requestNo);
      return {ok:true,json:async()=>({session})};
    }
    if(url.endsWith("stop")) return {ok:true,json:async()=>({})};
    assert.ok(url.endsWith("status"));
    const id=requestNo;
    const live={window:{app_name:"Player"},spin_count:1,frames_processed:id,
      snapshot:sample(id),history:[]};
    if (id===1) {
      live.snapshot=live.lock_frame=lock(1,0);
      await new Promise(resolve=>{releaseOld=resolve;});
    }
    return {ok:true,json:async()=>({live,running:true})};
  };
  for(const id of [71,72,71,72]) {
    await p.context.window.acceptWindow(id,15);
    await new Promise(resolve=>setImmediate(resolve));
    p.tick();
    assert.equal(p.number(),"–");
    if(requestNo>1) assert.ok(p.frames.at(-1).ball);
  }
  releaseOld();
  await new Promise(resolve=>setImmediate(resolve));
  await p.context.window.nativeError("71-1","旧窗口已关闭");
  p.tick();
  assert.deepEqual(messages.filter(m=>m.op==="capture").map(m=>m.window),[71,72,71,72]);
  assert.equal(p.number(),"–");
  assert.equal(p.run("nativeSession"),"72-4");
  assert.equal(p.run("monitoring"),true);
});
test("同一窗口旧局响应迟到或当局锁定后短暂缺少锁帧时，不能倒退或解除当前锁定",async()=>{
  const p=page();
  p.run("monitoring=true");
  const second=lock(5,0,"32",1,37);
  await p.poll({spin_count:2,frames_processed:10,snapshot:second,lock_frame:second});
  checkFinal(p,"32",2-5+tau/37);
  await p.poll({spin_count:1,frames_processed:9,snapshot:lock(2,0)});
  checkFinal(p,"32",2-5+tau/37);
  await p.poll({spin_count:2,frames_processed:11,snapshot:sample(6)});
  checkFinal(p,"32",2-5+tau/37);
});
test("首个锁帧只有推算角时仍按历史提前量显示完整预测轨迹",async()=>{
  const p=page();
  const first={...lock(1),ball_xy:null,estimated_drop_in_s:null};
  const history=[{spin:1,primary:"00",t_lock:1,lead_seconds:1}];
  await p.poll({spin_count:1,frames_processed:1,lock_frame:first,history});
  p.tick();
  assert.ok(p.frames.at(-1).ball);
  assert.equal(p.number(),"–");
  assert.equal(p.el("historyCard").style.display,"none");
  for(let i=0;i<61;i++)p.tick();
  checkFinal(p,"00",Math.PI);
});
test("双倍速重播与跨锁定点拖动均使用首个锁帧，锁定后不重复绘制",()=>{
  const p=page();
  p.context.report={timeline:[sample(0),sample(.2),lock(.4,1),lock(1.5,1,"7"),sample(3)],duration_s:3};
  p.el("speed").value="2";
  p.run("video.hidden=true;currentReport=report;lockFrame=report.timeline[2];renderSnapshot(0);play()");
  for(let i=0;i<40;i++)p.tick();
  assert.equal(p.number(),"–");
  for(let i=0;i<5;i++)p.tick();
  checkFinal(p,"00",2-1.4+Math.PI);
  const count=p.frames.length;
  p.run("pause();seek(2);seek(3);seek(4)");
  assert.equal(p.frames.length,count);
  p.el("restartBtn").onclick();
  p.tick();
  assert.equal(p.number(),"–");
  assert.equal(p.frames.at(-1).gold,undefined);
  p.run("pause();seek(4)");
  checkFinal(p,"00",2-1.4+Math.PI);
});
test("视频在落格前结束时继续显示余下的预测轨迹，不能在最后一帧瞬移",()=>{
  const p=page();
  p.context.report={timeline:[sample(0),lock(.1,1),sample(.5)],duration_s:.5};
  p.run("currentReport=report;lockFrame=report.timeline[1];renderSnapshot(0);play()");
  const video=p.el("videoEl");
  video.currentTime=.1;p.tick();p.tick();
  video.currentTime=.5;video.ended=true;p.tick();
  assert.equal(p.number(),"–");
  assert.match(p.el("lockSub").textContent,/结束.*预测/);
  assert.doesNotMatch(p.el("sourceStatus").textContent,/未锁定/);
  for(let i=0;i<34;i++){
    const count=p.frames.length;
    p.tick();
    assert.equal(p.frames.length,count+1);
    assert.ok(p.frames.at(-1).ball);
    assert.equal(p.number(),"–");
  }
  p.tick();p.tick();p.tick();p.tick();
  checkFinal(p,"00",2-1.1+Math.PI);
});

function mockMonitor(p, start) {
  const starts=[],requests=[];
  let status={};
  p.context.fetch=async(url,options={})=>{
    const body=options.body && JSON.parse(options.body);
    requests.push(url);
    if(url==="/api/sim/live/start"){
      starts.push(body);
      const result=await start(body);
      status={spin_count:1,frames_processed:1,history:[],window:{app_name:"测试播放器"},...result.live};
      return {ok:!result.error,json:async()=>result};
    }
    if(url==="/api/sim/live/status") return {ok:true,json:async()=>({running:true,live:status})};
    if(url==="/api/sim/live/stop") return {ok:true,json:async()=>({})};
    throw new Error("出现预期之外的请求 "+url);
  };
  return {starts,requests};
}
const settle = ()=>new Promise(resolve=>setImmediate(resolve));
const getParams = p=>JSON.parse(p.run("JSON.stringify(options().params)"));
test("慢减速参数可在滑块范围内精确取值，送入视频和窗口，保留弹跳设置并可恢复默认",async()=>{
  const p=page(()=>{});
  const preset=p.el("physicsPreset");
  const defaults={c0:.42,c1:.015,omega_drop:2.4,lock_lead_s:4,bounce_mean_pockets:0,bounce_std_pockets:1.25};
  assert.deepEqual(getParams(p),defaults);
  assert.match(html,/id="physicsPreset"/);
  assert.match(html,/慢减速轮盘/);
  assert.match(html,/同一.*机位/);
  p.el("p_bounce_mean_pockets").value="1.2";
  p.el("p_bounce_std_pockets").value="1.5";
  const customBounce={bounce_mean_pockets:1.2,bounce_std_pockets:1.5};
  const slow={c0:.03,c1:.008,omega_drop:2.75,lock_lead_s:12,...customBounce};
  preset.value="slow";preset.onchange();
  assert.deepEqual(getParams(p),slow);
  for (const [key,value] of Object.entries(slow)) {
    const {min,max,step}=inputs.get("p_"+key);
    assert.ok(value>=Number(min) && value<=Number(max),"超出滑块可选范围 "+key);
    const steps=(value-Number(min))/Number(step);
    assert.ok(Math.abs(steps-Math.round(steps))<1e-7,"滑块步长无法选中 "+key);
    if(!key.startsWith("bounce")) assert.equal(Number(p.el("v_"+key).textContent),value);
  }
  const {starts}=mockMonitor(p,()=>({session:"local"}));
  await p.context.window.acceptWindow(11,8);
  assert.deepEqual(starts[0].params,slow);
  assert.equal(starts[0].use_reflex,false);
  await p.run("stopLive()");
  p.el("p_c0").value="0.21";p.el("p_c0").listeners.input();
  assert.equal(preset.value,"custom");
  assert.equal(getParams(p).c0,.21);
  preset.value="default";preset.onchange();
  assert.deepEqual(getParams(p),{...defaults,...customBounce});
});
test("桌面辅助独立选择，默认本地。服务端取帧时跳过桌面采集，换窗恢复本地",async()=>{
  const messages=[];
  const p=page(msg=>messages.push(msg));
  const choices=p.el("useLiveReflex");
  assert.equal(inputs.get("useReflex").checked,false);
  assert.equal(inputs.get("useLiveReflex")?.checked,false);
  assert.match(html,/关键帧.*已配置的.*服务/);
  assert.match(html,/整个窗口/);
  assert.match(html,/浏览器共享.*本机/);
  const {starts,requests}=mockMonitor(p,b=>b.use_reflex ?
    {session:null,live:{use_reflex:true,gate_status:"画面已确认"}} :
    {session:"local-"+b.window,live:{use_reflex:false}});
  p.el("useReflex").checked=true;
  await p.context.window.acceptWindow(21,8);await settle();
  assert.equal(starts[0].use_reflex,false);
  assert.equal(p.run("options().use_reflex"),true);
  await p.run("stopLive()");
  p.el("useReflex").checked=false;
  choices.checked=true;
  assert.equal(p.run("options().use_reflex"),false);
  await p.context.window.acceptWindow(22,8);await settle();
  assert.equal(starts[1].use_reflex,true);
  assert.equal(starts[1].capture_audio,false);
  assert.equal(p.run("nativeSession"),null);
  assert.equal(p.run("monitoring"),true);
  assert.match(p.el("liveAssistStatus").textContent,/画面已确认/);
  assert.deepEqual(messages.filter(m=>m.op==="capture").map(m=>m.window),[21]);
  const count=requests.length;
  await p.context.window.nativeFrame(null,4,"ignored");
  await p.context.window.nativeError(null,"过期的错误");
  assert.equal(requests.length,count);
  await p.context.window.acceptWindow(23,8);await settle();
  assert.equal(starts[2].use_reflex,false);
  assert.equal(choices.checked,false);
  assert.deepEqual(messages.filter(m=>m.op==="capture").map(m=>m.window),[21,23]);
  assert.deepEqual(messages.filter(m=>m.op==="stop").map(m=>m.session),["local-21"]);
  assert.doesNotMatch(p.el("liveAssistStatus").textContent,/画面已确认/);
});
test("浏览器共享即使误勾辅助也只能本机处理",async()=>{
  const p=page();
  const {starts}=mockMonitor(p,()=>({session:"shared"}));
  p.el("useReflex").checked=true;
  p.el("useLiveReflex").checked=true;
  p.el("useLiveAudio").checked=true;
  p.run('sharedVideo={srcObject:{getVideoTracks:()=>[{readyState:"live"}],getTracks:()=>[]}}');
  await p.run("startLive(null)");await settle();
  assert.equal(starts[0].source,"share");
  assert.equal(starts[0].use_reflex,false);
  assert.equal(starts[0].capture_audio,false);
  assert.equal(p.el("liveAssistChoice").hidden,true);
  assert.equal(p.el("liveAudioChoice").hidden,true);
  await p.run("stopLive()");
});
test("服务端拒绝远程判断后不发起采集，也不自动重试或沿用本次选择",async()=>{
  const messages=[];
  const p=page(msg=>messages.push(msg));
  const {starts,requests}=mockMonitor(p,()=>({error:"该窗口仅允许本地分析，请关闭远程辅助判断。"}));
  p.el("useLiveReflex").checked=true;
  await p.context.window.acceptWindow(31,8);await settle();
  assert.equal(starts[0].use_reflex,true);
  assert.deepEqual(requests,["/api/sim/live/start"]);
  assert.equal(messages.filter(m=>m.op==="capture").length,0);
  assert.match(p.el("statusLine").textContent,/仅允许本地分析/);
  assert.equal(p.el("useLiveReflex").checked,false);
  assert.equal(p.run("monitoring"),false);
});
test("服务端直接采集时不能因空会话编号启动第二路采集",async()=>{
  const messages=[];
  const p=page(msg=>messages.push(msg));
  const {requests}=mockMonitor(p,()=>({session:null,live:{use_reflex:true}}));
  p.el("useLiveReflex").checked=true;
  await p.context.window.acceptWindow(21,8);await settle();
  assert.deepEqual(requests,["/api/sim/live/start","/api/sim/live/status"]);
  assert.equal(messages.filter(m=>m.op==="capture").length,0);
  await p.run("stopLive()");
  assert.equal(requests.at(-1),"/api/sim/live/stop");
});
test("落格时首选概率大于零且不超过 3% 才提示概率接近，保持球、格与号码对齐",()=>{
  const p=page();
  const warning="各格概率接近，号码仅供演示";
  for(const probability of [.03,.026,.0301,.18,0,undefined]) {
    p.render({t:0},false);
    assert.ok(!p.el("lockSub").textContent.includes(warning));
    const snap=lock(1,.5);
    snap.top5[0].probability=probability;
    p.render(snap);
    p.tick();
    assert.ok(!p.el("lockSub").textContent.includes(warning));
    for(let i=0;i<32;i++) p.tick();
    checkFinal(p,"00",2-1.5+Math.PI);
    assert.equal(p.el("lockSub").textContent.includes(warning),probability>0 && probability<=.03);
    if (probability>.03) assert.match(p.el("lockSub").textContent,/相邻扇区/);
  }
});
test("窗口声音需要单独勾选，只在下一个桌面窗口采集，和远程判断互不联动",async()=>{
  for (const assist of [false,true]) {
    const messages=[];
    const p=page(msg=>messages.push(msg));
    const {starts}=mockMonitor(p,body=>({session:body.capture_audio?null:"local",live:{use_reflex:body.use_reflex}}));
    p.el("useLiveAudio").checked=true;
    p.el("useLiveReflex").checked=assist;
    await p.context.window.acceptWindow(51,7);await settle();
    assert.equal(starts[0].capture_audio,true);
    assert.equal(starts[0].use_reflex,assist);
    assert.equal(messages.filter(m=>m.op==="capture").length,0);
    await p.context.window.acceptWindow(52,7);await settle();
    assert.equal(starts[1].capture_audio,false);
    assert.equal(starts[1].use_reflex,false);
    assert.equal(p.el("useLiveAudio").checked,false);
    assert.deepEqual(messages.filter(m=>m.op==="capture").map(m=>m.window),[52]);
  }
  assert.equal(inputs.get("useLiveAudio")?.checked,false);
  assert.match(html,/同一应用.*其他声音/);
});
test("服务端报告启用本机声音分析时显示提示，停止后清除",async()=>{
  const p=page(()=>{});
  mockMonitor(p,()=>({session:null,live:{capture_audio:true,use_reflex:false}}));
  p.el("useLiveAudio").checked=true;
  await p.context.window.acceptWindow(41,8);await settle();
  assert.match(p.el("liveAssistStatus").textContent,/本机声音分析/);
  assert.doesNotMatch(p.el("liveAssistStatus").textContent,/远程辅助已开启/);
  await p.run("stopLive()");
  assert.equal(p.el("liveAssistStatus").textContent,"");
});
test("桌面窗口正在连接时接连换窗，仅首次请求携带明确选择的辅助与声音",async()=>{
  const messages=[];
  const p=page(m=>messages.push(m));
  let done;
  const {starts}=mockMonitor(p,body=>body.window==="71" ? new Promise(resolve=>{done=resolve;}) : {session:"local"});
  p.el("useLiveReflex").checked=true;
  p.el("useLiveAudio").checked=true;
  const first=p.context.window.acceptWindow(71,15);
  await p.context.window.acceptWindow(72,15);
  await p.context.window.acceptWindow(73,15);
  done({session:null,live:{use_reflex:true,capture_audio:true}});
  await first;await settle();
  assert.deepEqual(starts.map(s=>[s.window,s.use_reflex,s.capture_audio]),[["71",true,true],["73",false,false]]);
  assert.deepEqual(messages.filter(m=>m.op==="capture").map(m=>m.window),[73]);
  assert.equal(p.el("liveAssistStatus").textContent,"");
});
test("本地文件分析实际提交校准值，不继承桌面窗口的声音和远程选择",async()=>{
  const p=page(()=>{});
  p.el("physicsPreset").value="slow";
  p.el("physicsPreset").onchange();
  p.el("useLiveAudio").checked=true;
  p.el("useLiveReflex").checked=true;
  p.el("presetSelect").value="file";
  p.el("startSec").reportValidity=p.el("clipSec").reportValidity=()=>true;
  const video=p.el("videoEl");
  video.videoWidth=640;video.videoHeight=360;
  p.context.URL={createObjectURL:()=>"blob:local"};
  Object.defineProperty(video,"src",{set(){video.onloadedmetadata();}});
  let request;
  p.context.fetch=async(url,opts)=>{
    if(url.startsWith("/api/sim/upload?")) return {ok:true,json:async()=>({upload_id:"test-upload"})};
    if(url==="/api/sim/run"){
      request=JSON.parse(opts.body);
      return {ok:true,json:async()=>({media_id:"test-video",report:{
        timeline:[sample(0),sample(1)],duration_s:1,geometry:{estimated_camera_elevation_deg:50},fps:30
      }})};
    }
    if(url==="/api/sim/video?id=test-video") return {ok:true,blob:async()=>({})};
    throw new Error("出现预期之外的请求 "+url);
  };
  await p.context.runSimulation({name:"local.mp4"});
  assert.equal(p.run("playing"),true);
  assert.deepEqual(request.params,{c0:.03,c1:.008,omega_drop:2.75,lock_lead_s:12,
    bounce_mean_pockets:0,bounce_std_pockets:1.25});
  assert.equal(request.upload_id,"test-upload");
  assert.equal(request.use_reflex,false);
  assert.equal(request.capture_audio,undefined);
});
test("模型排序按窗口单独授权，文件和共享画面不继承",async()=>{
  const p=page(()=>{});
  const {starts}=mockMonitor(p,b=>b.use_reflex?{session:null,live:{use_reflex:true}}:{session:"local-"+b.window,live:{}});
  assert.equal(inputs.get("fileRank")?.checked,false);
  assert.equal(inputs.get("liveRank")?.checked,false);
  p.el("useReflex").checked=true;
  p.el("fileRank").checked=true;
  assert.equal(p.run("options().rank_with_reflex"),true);
  p.el("useLiveReflex").checked=true;
  p.el("liveRank").checked=true;
  await p.context.window.acceptWindow(22,8);await settle();
  assert.equal(starts[0].rank_with_reflex,true);
  await p.context.window.acceptWindow(23,8);await settle();
  assert.equal(starts[1].rank_with_reflex,false);
  assert.equal(p.el("liveRank").checked,false);
  assert.equal(p.run("options().rank_with_reflex"),true);
});
