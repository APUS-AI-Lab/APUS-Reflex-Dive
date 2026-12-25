"use strict";
const $ = id => document.getElementById(id);
const video = $("videoEl");
const slider = $("timeSlider");
let filename = "";
let currentReport = null;
let lockFrame = null;
let frozenFrame = null;
let playIdx = 0;
let playing = false;
let animation = 0;
let lastTick = 0;
let clock = 0;
let previews = [];
let sourceUrl = "";
let uploadedId = null;
let manualPoints = [];
let calibMode = false;
let generation = 0;
let liveSpin = null;
let liveTimer = null;
let monitoring = false;
let sharedVideo = null;
let sendingFrame = 0;
let connecting = false;
let nextWindow = null;
let switchingWindow = false;
let stopping = null;
const desktop = window.webkit?.messageHandlers?.roulette;
const canShare = !desktop && typeof navigator.mediaDevices?.getDisplayMedia === "function";
let nativeSession = null;
let lastLiveFrame = -1;
let lastLiveUpdate = 0;

const SINGLE_ZERO = [0,32,15,19,4,21,2,25,17,34,6,27,13,36,11,30,8,23,10,5,24,16,33,1,20,14,31,9,22,18,29,7,28,12,35,3,26];
const DOUBLE_ZERO = [0,28,9,26,30,11,7,20,32,17,5,22,34,15,3,24,36,13,1,"00",27,10,25,29,12,8,19,31,18,6,21,33,16,4,23,35,14,2];
const pocketNumber = value => value === "00" ? "00" : Number(value);
const REDS = new Set([1,3,5,7,9,12,14,16,18,19,21,23,25,27,30,32,34,36]);
const token = new URLSearchParams(location.search).get("token") || "";

const sliderIds = ["c0","c1","omega_drop","lock_lead_s","bounce_mean_pockets","bounce_std_pockets"];
const slowWheel = {c0:"0.03", c1:"0.008", omega_drop:"2.75", lock_lead_s:"12.0"};
const physicsPreset = $("physicsPreset");
for (const id of sliderIds) {
  const el = $("p_" + id);
  el.addEventListener("input", () => {
    $("v_" + id).textContent = el.value;
    if (id in slowWheel) physicsPreset.value = "custom";
  });
}
physicsPreset.onchange = () => {
  if (physicsPreset.value === "custom") return;
  for (const [id,slowValue] of Object.entries(slowWheel)) {
    const el = $("p_" + id);
    el.value = physicsPreset.value === "slow" ? slowValue : el.defaultValue;
    $("v_" + id).textContent = el.value;
  }
};

// 两项窗口授权互相独立，不沿用文件分析的选择，也不跨窗口生效。
function resetWindowOptions() {
  $("useLiveReflex").checked = false;
  $("liveRank").checked = false;
  $("useLiveAudio").checked = false;
  $("liveAssistStatus").textContent = "";
}
function showWindowOptions(live) {
  const active = [];
  if (live?.use_reflex) {
    active.push("窗口远程辅助已开启");
    if (live.gate_status) active.push(live.gate_status);
  }
  if (live?.capture_audio) active.push("本机声音分析已开启");
  const label = active.join(" · ");
  if ($("liveAssistStatus").textContent !== label) $("liveAssistStatus").textContent = label;
}
$("liveAssistChoice").hidden = $("liveAudioChoice").hidden = !desktop;
$("liveRankChoice").hidden = !desktop;
$("fileRank").checked = false;
$("useReflex").checked = false;
for (const [gate, rank] of [["useReflex","fileRank"],["useLiveReflex","liveRank"]]) {
  $(rank).onchange = () => { if ($(rank).checked) $(gate).checked = true; };
  $(gate).onchange = () => { if (!$(gate).checked) $(rank).checked = false; };
}
resetWindowOptions();

function authHeaders(extra = {}) {
  return token ? { ...extra, "X-ReflexDive-Token": token } : extra;
}

function playChime(kind) {
  if (!document.getElementById("soundToggle")?.checked) return;
  try {
    const AC = window.AudioContext || window.webkitAudioContext;
    if (!AC) return;
    const ac = new AC();
    const osc = ac.createOscillator();
    const gain = ac.createGain();
    osc.type = kind === "lock" ? "triangle" : "sine";
    osc.frequency.setValueAtTime(kind === "lock" ? 880 : 587, ac.currentTime);
    if (kind === "lock") osc.frequency.setValueAtTime(1175, ac.currentTime + 0.09);
    gain.gain.setValueAtTime(0.08, ac.currentTime);
    gain.gain.exponentialRampToValueAtTime(0.001, ac.currentTime + 0.24);
    osc.connect(gain); gain.connect(ac.destination);
    osc.onended = () => ac.close(); osc.start(); osc.stop(ac.currentTime + 0.25);
  } catch (_e) {}
}

function renderLockHistory(entries) {
  const card = document.getElementById("historyCard");
  const list = document.getElementById("histList");
  if (!entries || !entries.length) {
    card.style.display = "none";
    list.replaceChildren();
    return;
  }
  card.style.display = "block";
  list.innerHTML = entries.map(e => {
    const top3 = (e.top5 || []).slice(0, 3).map(o => o.label).join(" · ");
    const decided = e.decision?.decided_at;
    const timing = decided == null ? `@ ${e.t_lock}s （预计距落轨 ${e.lead_seconds} 秒）` :
      `取帧 ${e.t_lock} 秒，给号 ${decided} 秒，预计提前 ${e.decision.lead_at_decision} 秒`;
    return `<div class="hist-row">
      <div><b>第 ${e.spin} 局</b> <span class="muted">${timing}</span></div>
      <div><span class="badge-col red" style="background:rgba(249,115,22,0.25);color:#fdba74">🔒 ${e.primary}</span> <span class="muted">${top3}</span></div>
    </div>`;
  }).join("");
}

function drawOverlay(snap) {
  const ov = document.getElementById("overlayCanvas");
  const ctx = ov.getContext("2d");
  ctx.clearRect(0, 0, ov.width, ov.height);
  const geom = currentReport?.geometry;
  if (!geom) return;
  const sx = ov.width / Math.max(1, geom.width);
  const sy = ov.height / Math.max(1, geom.height);

  function elPt(el, th, rScale = 1.0) {
    const u = Math.cos(th) * el.rx * rScale, v = Math.sin(th) * el.ry * rScale;
    const c = Math.cos(el.rot_rad), s = Math.sin(el.rot_rad);
    return [(el.cx + u * c - v * s) * sx, (el.cy + u * s + v * c) * sy];
  }

  // 1. Dashed outer & inner fitting ellipses + micro labels
  for (const [el, color, tag, tagAng] of [
    [geom.outer_track, "#38bdf8", "外轨拟合", -Math.PI / 2],
    [geom.inner_rotor, "#22c55e", "内盘拟合", Math.PI / 2],
  ]) {
    ctx.save();
    ctx.beginPath();
    ctx.setLineDash([7, 5]);
    for (let k = 0; k <= 64; k++) {
      const [x, y] = elPt(el, (Math.PI * 2 * k) / 64, 1.0);
      if (k === 0) ctx.moveTo(x, y); else ctx.lineTo(x, y);
    }
    ctx.strokeStyle = color;
    ctx.lineWidth = 2;
    ctx.stroke();
    ctx.setLineDash([]);
    const [lx, ly] = elPt(el, tagAng, 1.02);
    ctx.font = "bold 10px -apple-system, sans-serif";
    const tw = ctx.measureText(tag).width + 10;
    ctx.fillStyle = "rgba(7, 17, 26, 0.82)";
    ctx.fillRect(lx - tw / 2, ly - 8, tw, 16);
    ctx.fillStyle = color;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillText(tag, lx, ly);
    ctx.restore();
  }

  // 2. Dashed projected future trajectory arc & drop crosshair on real video perspective
  const pathAngs = snap?.predicted_path_angles || [];
  if (pathAngs.length >= 2) {
    ctx.save();
    ctx.beginPath();
    ctx.setLineDash([6, 4]);
    for (let i = 0; i < pathAngs.length; i++) {
      const [px, py] = elPt(geom.outer_track, pathAngs[i], 0.96 - (i / pathAngs.length) * 0.08);
      if (i === 0) ctx.moveTo(px, py); else ctx.lineTo(px, py);
    }
    ctx.strokeStyle = snap?.locked ? "#f97316" : "#facc15";
    ctx.lineWidth = 3;
    ctx.stroke();
    ctx.restore();
  }
  if (snap?.predicted_drop_angle_rad !== null && snap?.predicted_drop_angle_rad !== undefined) {
    const [dx, dy] = elPt(geom.outer_track, snap.predicted_drop_angle_rad, 0.90);
    ctx.save();
    const col = snap?.locked ? "#ef4444" : "#facc15";
    ctx.strokeStyle = col;
    ctx.lineWidth = 2.6;
    ctx.beginPath();
    ctx.moveTo(dx - 6, dy - 6); ctx.lineTo(dx + 6, dy + 6);
    ctx.moveTo(dx - 6, dy + 6); ctx.lineTo(dx + 6, dy - 6);
    ctx.stroke();
    ctx.beginPath();
    ctx.arc(dx, dy, 9, 0, Math.PI * 2);
    ctx.stroke();
    ctx.fillStyle = "rgba(7, 17, 26, 0.85)";
    ctx.fillRect(dx + 10, dy - 8, 52, 16);
    ctx.fillStyle = col;
    ctx.font = "bold 10px -apple-system, sans-serif";
    ctx.textAlign = "left";
    ctx.textBaseline = "middle";
    ctx.fillText("预计落槽", dx + 14, dy);
    ctx.restore();
  }

  if (snap?.ball_xy) {
    const bx = snap.ball_xy[0] * sx, by = snap.ball_xy[1] * sy;
    ctx.beginPath();
    ctx.arc(bx, by, 8, 0, Math.PI * 2);
    ctx.strokeStyle = "#f97316";
    ctx.lineWidth = 3;
    ctx.stroke();
  }
  if (snap?.rotor_zero_xy) {
    const zx = snap.rotor_zero_xy[0] * sx, zy = snap.rotor_zero_xy[1] * sy;
    ctx.beginPath();
    ctx.arc(zx, zy, 7, 0, Math.PI * 2);
    ctx.strokeStyle = "#4ade80";
    ctx.lineWidth = 2.6;
    ctx.stroke();
  }
  for (const pt of manualPoints) {
    ctx.beginPath();
    ctx.arc(pt[0] * sx, pt[1] * sy, 5, 0, Math.PI * 2);
    ctx.fillStyle = "#facc15";
    ctx.fill();
  }
}

// 观测按视频时间到达，画布按屏幕刷新。插值只影响显示，不回写测速和锁定结果。
let wheelMotion = null;
const turn = 2 * Math.PI;
const angleDelta = a => Math.atan2(Math.sin(a), Math.cos(a));
const wheelNumbers = snap => snap.params?.wheel_pockets === 38 ? DOUBLE_ZERO : SINGLE_ZERO;

function stopWheelMotion(finish = false) {
  if (!wheelMotion) return;
  const {raf,landing} = wheelMotion;
  wheelMotion = null;
  cancelAnimationFrame(raf);
  if (finish && landing) renderPrediction(landing.snap, null, landing.history);
}

// 回放和视频共用时钟。暂停或缓冲时，预测轨迹也停在原处。
const wheelTime = now => currentReport ? (video.hidden ? clock : video.currentTime) : now / 1000;
const maxEstimate = 1.5;
const observedBall = snap => snap.ball_angle_rad != null &&
  !(snap.tracker_backend === "motion" && snap.ball_xy === null);

function describeGap(age) {
  const stopped = age >= maxEstimate;
  $("phasePill").textContent = stopped ? "等待球迹" : "推算中";
  $("lockTitle").textContent = stopped ? "等待重新识别" : "推算小球位置";
  $("lockSub").textContent = stopped ? "已暂停推算，保留最后位置" : "暂时失去球迹，显示推算位置";
  $("mBall").textContent = "—";
}

function animateWheel(now) {
  const state = wheelMotion;
  if (!state) return;
  const tail = state.landing?.tail;
  const time = tail ? tail.clock + (now-tail.at)*tail.rate/1000 : wheelTime(now);
  const dt = state.last == null ? 0 : Math.max(0,time-state.last);
  state.last = time;
  const {landing,sample} = state;
  if (landing) {
    landing.start ??= time;
    const u = Math.min(1,Math.max(0,time-landing.start)/landing.duration);
    if (u === 1) { stopWheelMotion(true); return; }
    // 以跟踪时的速度开始，减速到目标格中心。临近落格时才离开外轨。
    const smooth = u*u*(3-2*u);
    const travel = landing.travel*smooth + landing.initial*u*(1-u)**2;
    const v = Math.max(0,1-(1-u)*landing.duration/landing.fall);
    drawWheel({...landing.snap, rotor_angle_rad:state.rotor + landing.rotation*u + landing.correction*smooth,
      ball_angle_rad:state.ball + travel, predicted_path_angles:[]}, null, v*v*(3-2*v));
  } else {
    state.age += dt;
    const missing = state.missing || state.age > .25;
    if (missing) {
      describeGap(state.age);
      if (state.age >= maxEstimate) { state.raf = null; return; }
    }
    const follow = (current,measured,speed) => {
      const expected = measured + speed*state.age;
      const step = speed*dt;
      const error = angleDelta(expected-current-step);
      const limit = dt*(Math.abs(speed)*.7 + 1);
      return current + step + Math.max(-limit, Math.min(limit,error*dt*12));
    };
    if (missing) {
      state.ball += state.speed*dt*Math.min(1,(maxEstimate-state.age)/(maxEstimate-.25));
    } else {
      state.ball = follow(state.ball,sample.ball_angle_rad,state.speed);
    }
    state.rotor = sample.rotor_angle_rad == null ? state.rotor + state.spin*dt :
      follow(state.rotor,sample.rotor_angle_rad,state.spin);
    const offset = angleDelta(state.ball-sample.ball_angle_rad);
    drawWheel({...sample,ball_angle_rad:state.ball,rotor_angle_rad:state.rotor,
      predicted_path_angles:missing ? [] : sample.predicted_path_angles?.map(a => a+offset)},null);
  }
  state.raf = requestAnimationFrame(animateWheel);
}

function scheduleWheel(state) {
  if (state.raf != null) return;
  state.last = null;
  state.raf = requestAnimationFrame(animateWheel);
}

function followWheel(snap) {
  // 锁帧中的推算角只用于演示预测，不能用来延长实测轨迹。
  const missing = snap.locked ? snap.ball_angle_rad == null : !observedBall(snap);
  if (!wheelMotion && missing) return false;
  const old = wheelMotion?.sample;
  if (wheelMotion && snap.t === wheelMotion.time) return true;
  if (!wheelMotion) {
    wheelMotion = {ball:snap.ball_angle_rad, rotor:snap.rotor_angle_rad ?? -Math.PI/2, speed:0, spin:0};
  }
  const state = wheelMotion;
  state.time = snap.t;
  state.missing = missing;
  const span = old ? snap.t-old.t : 0;
  if (missing) {
    state.age = Math.max(state.age,span);
    if (state.age < maxEstimate) scheduleWheel(state);
    return true;
  }
  const velocity = span>0 && span<.5 ? angleDelta(snap.ball_angle_rad-old.ball_angle_rad)/span : 0;
  const path = snap.predicted_path_angles;
  const direction = Math.sign(Math.abs(velocity)>.2 && span<.15 ? velocity : 0) ||
    (path?.length>1 && Math.sign(angleDelta(path[1]-path[0]))) || Math.sign(state.speed || velocity);
  state.speed = direction * Math.min(18, (snap.ball_rev_s || 0)*turn || Math.abs(velocity));
  state.spin = snap.params?.fitted_omega_r ?? 0;
  state.sample = snap;
  state.age = 0;
  scheduleWheel(state);
  return true;
}

function lockLead(snap,history) {
  return snap.estimated_drop_in_s ?? history?.find(e => e.spin === liveSpin)?.lead_seconds ??
    currentReport?.locked_prediction?.lead_seconds;
}

function landBall(snap, primary, history) {
  const wheel = wheelNumbers(snap);
  const index = wheel.indexOf(primary);
  const lead = lockLead(snap,history);
  if (index<0 || snap.rotor_angle_rad == null || lead === 0) return false;
  // 首次收到本局状态时可能已锁定，必须用本局画面起步。
  if (!wheelMotion && !followWheel(snap)) return false;
  const state = wheelMotion;
  const sign = Math.sign(state.speed) || -Math.sign(snap.params?.fitted_omega_r) || 1;
  const rotation = (snap.params?.fitted_omega_r || 0)*(lead || 0);
  const target = snap.rotor_angle_rad + rotation + turn*index/wheel.length;
  const remainder = (sign*(target-state.ball)%turn + turn)%turn;
  const duration = lead ?? (.42+remainder/7);
  const speed = Math.abs(state.speed) || (snap.ball_rev_s || 0)*turn;
  // 补足整圈，避免长提前量只走不足一圈，或逆向抄近路。
  const revolutions = Math.max(0,Math.round((.75*speed*duration-remainder)/turn));
  const travel = sign*(remainder + revolutions*turn);
  state.landing = {snap,history,travel,rotation,duration,
    initial:sign*Math.min(speed*duration,3*Math.abs(travel)),
    correction:angleDelta(snap.rotor_angle_rad-state.rotor),
    start:currentReport ? snap.t : state.raf == null ? null : state.last,fall:Math.min(.9,duration*.7)};
  $("phasePill").textContent = "落格中";
  $("lockTitle").textContent = "预测落点";
  $("lockSub").textContent = "正在显示预测轨迹";
  scheduleWheel(state);
  return true;
}

// 锁定前按观测角画球，锁定后把预测球放在主选号码的格口内。
function drawWheel(snap, primary, drop = 0) {
  const ctx = $("wheelCanvas").getContext("2d");
  const tau = 2 * Math.PI;
  const wheel = wheelNumbers(snap);
  const step = tau / wheel.length;
  const rotation = snap.rotor_angle_rad ?? -Math.PI / 2;
  const point = (angle, r) => [Math.cos(angle) * r, Math.sin(angle) * r * 0.45];
  const line = (x, y, u, v, color, width = 1) => {
    ctx.beginPath();
    ctx.moveTo(x, y);
    ctx.lineTo(u, v);
    ctx.strokeStyle = color;
    ctx.lineWidth = width;
    ctx.stroke();
  };
  const rim = (r, y, stroke, fill = null, width = 1, start = 0, end = tau) => {
    ctx.beginPath();
    ctx.ellipse(0, y, r, r * 0.45, 0, start, end);
    if (fill) { ctx.fillStyle = fill; ctx.fill(); }
    ctx.strokeStyle = stroke;
    ctx.lineWidth = width;
    ctx.stroke();
  };
  const wedge = (angle, r0, r1, fill, stroke, width = 1) => {
    const a = angle - step / 2, b = angle + step / 2;
    ctx.beginPath();
    ctx.ellipse(0, 0, r1, r1 * 0.45, 0, a, b);
    ctx.ellipse(0, 0, r0, r0 * 0.45, 0, b, a, true);
    ctx.closePath();
    ctx.fillStyle = fill; ctx.fill();
    ctx.lineWidth = width; ctx.strokeStyle = stroke; ctx.stroke();
  };
  ctx.save();
  ctx.setTransform(2, 0, 0, 2, 750, 620);
  ctx.clearRect(-375, -310, 750, 563);
  // 外轨、笼架和刻度。
  rim(340, 39, "#68cff542", "#071f3599", 1.5);
  for (let i = 0; i <= 40; i++) {
    const [x, y] = point(Math.PI * i / 40, 340);
    line(x, y - 14, x, y + 39, "#75ccef27");
  }
  rim(340, 15, "#85dafa4a", null, 1, 0, Math.PI);
  rim(340, -14, "#89dcfc80", "#11355759", 1.45);
  rim(323, -14, "#6dbed493");
  rim(309, 0, "#8fe5f78c", "#0a203690", 1.6);
  rim(299, 0, "#79d9eb40");
  for (let i = 0; i < 144; i++) {
    const a = tau * i / 144;
    line(...point(a, 290), ...point(a, i % 6 ? 293 : 298), "#a5e2f16e", 1);
  }
  // 双层格口与清晰的号码环。
  const highlight = primary == null ? "#72f7ff" : "#ffda79";
  const pockets = wheel.map((num,i) => ({num, angle:rotation + i*step}));
  const selected = pockets.find(pocket => pocket.num === primary);
  for (const {num,angle} of pockets) {
    const red = REDS.has(num);
    const green = num === 0 || num === "00";
    wedge(angle, 171, 231, green ? "#126959" : red ? "#742139" : "#142332", "#8bc9d859");
    wedge(angle, 231, 283, green ? "#00a878" : red ? "#d4314a" : "#0d1927", "#d9f2fa50");
  }
  if (selected) {
    ctx.save();
    ctx.shadowBlur = 22; ctx.shadowColor = highlight;
    wedge(selected.angle, 171, 283, "#ffbf4440", highlight, 3.5);
    ctx.restore();
    wedge(selected.angle, 231, 283, highlight, highlight);
  }
  ctx.textAlign = "center"; ctx.textBaseline = "middle";
  for (const {num,angle:a} of pockets) {
    const [x, y] = point(a, 257);
    ctx.save(); ctx.translate(x, y);
    const angle = Math.atan2(-0.45 * Math.cos(a), Math.sin(a));
    ctx.rotate(Math.cos(angle) < 0 ? angle + Math.PI : angle);
    ctx.fillStyle = num === primary ? "#15202e" : "#fff";
    ctx.font = "bold 16px Arial, sans-serif";
    ctx.fillText(String(num), 0, 0);
    ctx.restore();
  }
  rim(171, 0, "#71c9e690", "#113452", 2);
  for (let r = 151; r > 30; r -= 22) rim(r, (r - 155) * .14, "#7cbdd841", "#12406348");
  rim(38, -20, "#91d8f176", "#153f59");
  for (let i = 0; i < 4; i++) {
    const [x, y] = point(rotation + i * Math.PI / 2, 47);
    line(0, -26, x, y - 26, "#83dffeac", 2.5);
  }
  line(0, -24, 0, -61, "#a5efffb3", 3);
  rim(8, -61, "#93efff", "#6eb4d6");
  const path = selected ? [] : snap.predicted_path_angles || [];
  if (path.length > 1) {
    ctx.save(); ctx.beginPath(); ctx.setLineDash([7, 6]);
    for (let i = 1; i < path.length; i++) {
      const delta = Math.atan2(Math.sin(path[i] - path[i-1]), Math.cos(path[i] - path[i-1]));
      const steps = Math.max(1, Math.ceil(Math.abs(delta) / 0.06));
      for (let j = 0; j <= steps; j++) {
        const t = j / steps;
        const [x, y] = point(path[i-1] + delta*t, 320 - 31 * (i-1+t) / (path.length-1));
        ctx.lineTo(x, y-10);
      }
    }
    ctx.lineWidth = 2.4; ctx.strokeStyle = highlight; ctx.stroke(); ctx.restore();
  }
  if (selected || snap.ball_angle_rad != null) {
    if (selected) drop = 1;
    const [x,py] = point(selected?.angle ?? snap.ball_angle_rad, 324 - 123*drop);
    const y = py - 11*(1-drop);
    const radius = 9.5 - 2.5*drop;
    const glow = ctx.createRadialGradient(x - 2, y - 2, 1, x, y, radius);
    glow.addColorStop(0, "#fff"); glow.addColorStop(.55, "#e7fbff"); glow.addColorStop(1, "#83c3df");
    ctx.shadowBlur = selected ? 10 : 22; ctx.shadowColor = "#a7f5ff"; ctx.fillStyle = glow;
    ctx.beginPath(); ctx.arc(x, y, radius, 0, tau); ctx.fill();
  }
  ctx.restore();
}

function renderPrediction(frame, firstLock, history = null, continuous = false) {
  const snap = firstLock && frame.t >= firstLock.t ? firstLock : frame;
  // 跳过后续全部绘制，拖回锁定前或开始另一局时才解除。
  if (frozenFrame && snap.locked) return;
  const top = snap.locked ? snap.top5?.[0] : null;
  const primary = top ? pocketNumber(top.outcome_id) : null;
  if (continuous && wheelMotion?.landing) return;
  if (continuous && snap.locked && landBall(snap,primary,history)) return;
  if (!continuous || snap.locked) stopWheelMotion();
  frozenFrame = snap.locked ? snap : null;
  const color = {red: "红色", black: "黑色", green: "绿色"}[top?.color] || "";
  const tracking = observedBall(snap);
  $("prediction").classList.toggle("locked", Boolean(snap.locked));
  const timeOrigin = monitoring ? "监控开始后 " : "片段第 ";
  $("phasePill").textContent = snap.locked ? timeOrigin + snap.t.toFixed(2) + " 秒锁定" :
    snap.scene_cut ? "切换机位" : tracking ? "计算中" : "观测中";
  $("primaryNum").className = top?.color || "";
  $("primaryNum").textContent = primary ?? "–";
  $("lockTitle").textContent = snap.locked ? "预测落点  ·  " + color :
    snap.waiting ? "等待画面" : tracking ? "测量球速" : snap.rotor_angle_rad != null ? "寻找小球" : "定位轮盘";
  const nearUniform = top?.probability > 0 && top.probability <= .03;
  $("lockSub").textContent = nearUniform ? "各格概率接近，号码仅供演示" :
    snap.locked ? "相邻扇区  " + snap.sector_top3.join(" · ") :
    snap.lock_block_reason || (tracking ? "正在跟踪小球和零号格" : "等待清晰的球迹");
  $("meter").firstElementChild.style.width = (snap.progress_pct || 0) + "%";
  $("mBall").textContent = snap.ball_rev_s ? snap.ball_rev_s.toFixed(2) : "—";
  $("mRotor").textContent = snap.rotor_rev_s ? snap.rotor_rev_s.toFixed(2) : "—";
  if (snap.locked) {
    const rotation = (snap.params?.fitted_omega_r || 0)*(lockLead(snap,history) || 0);
    drawWheel({...snap,rotor_angle_rad:(snap.rotor_angle_rad ?? -Math.PI/2)+rotation},primary);
  } else if (continuous && followWheel(snap)) {
    if (wheelMotion.missing || wheelMotion.age>.25) describeGap(wheelMotion.age);
  } else {
    drawWheel(tracking ? snap : {...snap,ball_angle_rad:null},null);
  }
  $("top5List").replaceChildren();
  if (top) {
    for (const item of snap.top5) {
      const row = document.createElement("span");
      row.textContent = item.label + "  " + (100 * item.probability).toFixed(1) + "%";
      $("top5List").append(row);
    }
  } else {
    $("top5List").textContent = snap.lock_block_reason || "尚无稳定候选";
  }
  for (const n of [3, 5]) {
    const key = "sector_top" + n;
    $("mSec" + n).textContent = top ? "相邻 " + n + " 格  " + snap[key].join(" · ") +
      "（" + (100 * snap[key + "_prob"]).toFixed(1) + "%）" : "";
  }
  $("backendPill").textContent = ({motion:"实拍追踪", coreml_ane:"CoreML", vision_zero_shot:"Apple Vision"}[snap.tracker_backend] || "像素追踪");
  if (history) renderLockHistory(history);
  else {
    const lock = currentReport?.locked_prediction;
    renderLockHistory(snap.locked && lock ? [{spin:1, t_lock:lock.t_lock, lead_seconds:lock.lead_seconds,
      primary:lock.primary_outcome.label, top5:lock.top5}] : []);
  }
  if (snap.locked && (playing || history)) playChime("lock");
}

function displayClock(t) {
  return [Math.floor(t / 60), Math.floor(t % 60)].map(v => String(v).padStart(2,"0")).join(":");
}

function showTelemetry(snap) {
  if (!snap.params) return;
  $("mRmse").textContent = "拟合误差 " + snap.fit_rmse_rad.toFixed(3) + " rad";
  $("mAudio").textContent = "音频能量 " + Math.round(snap.audio_rms * 100) + "%，冲击 " + snap.audio_impulse.toFixed(1) + "×";
  $("fitParamsNote").textContent = "滚动阻力 " + snap.params.fitted_c0.toFixed(3) +
    "，轮盘角速度 " + snap.params.fitted_omega_r.toFixed(2);
}

function paintPreview(preview) {
  if (!preview) return;
  const canvas = $("frameCanvas");
  const image = new Image();
  image.onload = () => {
    if (canvas.pending !== image) return;
    canvas.getContext("2d").drawImage(image, 0, 0, canvas.width, canvas.height);
  };
  canvas.pending = image;
  image.src = preview;
}

function renderSnapshot(index) {
  if (!currentReport) return;
  const timeline = currentReport.timeline;
  playIdx = Math.max(0, Math.min(timeline.length - 1, index));
  const snap = timeline[playIdx];
  slider.value = playIdx;
  $("timeLabel").textContent = displayClock(snap.t);
  if (previews.length) {
    // 稀疏预览只显示已经到达的帧。
    const image = previews.findLast(p => p.t <= snap.t) || previews[0];
    if ($("frameCanvas").pending?.src !== image.data_url) paintPreview(image.data_url);
  }
  if ($("overlayToggle").checked || calibMode) drawOverlay(snap);
  showTelemetry(snap);
  renderPrediction(snap, lockFrame, null, playing);
  let label = "";
  if (playIdx === timeline.length - 1) {
    if (currentReport.actual_outcome != null) label = "实际落点  " + currentReport.actual_outcome;
    else if (!frozenFrame && !wheelMotion?.landing) label = "轨迹不足，本局未锁定";
  }
  $("sourceStatus").textContent = label;
}

function showTime(t) {
  const frames = currentReport.timeline;
  let lo = 0, hi = frames.length;
  while (lo + 1 < hi) {
    const mid = (lo + hi) >> 1;
    if (frames[mid].t <= t + .0005) lo = mid; else hi = mid;
  }
  if (lo !== playIdx) renderSnapshot(lo);
}

function setPlaying(value) {
  playing = value;
  $("playBtn").setAttribute("aria-label", value ? "暂停" : "播放");
  $("playIcon").setAttribute("d", value ? "M5 4h5v16H5zM14 4h5v16h-5z" : "M7 4l13 8-13 8Z");
}

function pause() {
  if (wheelMotion) {
    cancelAnimationFrame(wheelMotion.raf);
    wheelMotion.raf = null;
  }
  cancelAnimationFrame(animation);
  setPlaying(false);
  video.pause();
}

function tick(now) {
  if (!playing || !currentReport) return;
  if (!video.hidden) clock = video.currentTime;
  else clock += (now - lastTick) * Number($("speed").value) / 1000;
  lastTick = now;
  showTime(clock);
  if (video.hidden ? clock >= currentReport.duration_s : video.ended) {
    renderSnapshot(currentReport.timeline.length - 1);
    const landing = wheelMotion?.landing;
    if (landing && clock < landing.start+landing.duration) {
      // 片段可能在预测落格前截断。只补完预测动画，重播或换源仍立即取消。
      landing.tail = {clock,at:now,rate:Number($("speed").value)};
      $("lockSub").textContent = "片段已结束，继续显示预测轨迹";
      setPlaying(false);
      video.pause();
    } else {
      stopWheelMotion(true);
      pause();
    }
  } else animation = requestAnimationFrame(tick);
}

function seek(index) {
  if (!currentReport) return;
  stopWheelMotion();
  renderSnapshot(index);
  clock = currentReport.timeline[playIdx].t;
  if (!video.hidden) video.currentTime = clock;
  lastTick = performance.now();
}

function play() {
  if (!currentReport || playing) return;
  if (playIdx === currentReport.timeline.length - 1) seek(0);
  lastTick = performance.now();
  setPlaying(true);
  if (wheelMotion) scheduleWheel(wheelMotion);
  if (!video.hidden) {
    const report = currentReport;
    video.play().catch(err => {
      if (currentReport !== report || !playing || err.name === "AbortError") return;
      pause();
      $("statusLine").textContent = "请点击播放。若无法播放，请检查浏览器是否支持此视频格式。";
    });
  }
  animation = requestAnimationFrame(tick);
}

slider.oninput = () => { pause(); seek(Number(slider.value)); };
$("playBtn").onclick = () => playing ? pause() : play();
$("restartBtn").onclick = () => { pause(); seek(0); play(); };
$("speed").onchange = () => { video.playbackRate = Number($("speed").value); };
document.addEventListener("keydown", e => {
  if (e.code === "Space" && e.target === document.body) { e.preventDefault(); $("playBtn").click(); }
});
$("fullBtn").onclick = async () => {
  if (document.fullscreenElement) await document.exitFullscreen();
  else await $("studio").requestFullscreen();
};
if (!document.fullscreenEnabled) $("fullBtn").hidden = true;
$("settingsBtn").onclick = () => {
  const panel = $("settings");
  panel.hidden = !panel.hidden;
  $("settingsBtn").setAttribute("aria-expanded", String(!panel.hidden));
  if (!panel.hidden) panel.scrollIntoView({block:"nearest",behavior:"smooth"});
};
function setControls(available) {
  for (const el of [slider, $("playBtn"), $("restartBtn"), $("speed")]) el.disabled = !available;
}

function clearPlayback() {
  stopWheelMotion();
  pause();
  setControls(false);
  currentReport = lockFrame = frozenFrame = null;
  previews = [];
  calibMode = false;
  $("overlayCanvas").classList.remove("calibrating");
  $("calibBtn").textContent = "手动 4 点标定";
  playIdx = clock = 0;
  slider.value = 0;
  $("timeLabel").textContent = $("duration").textContent = "00:00";
  $("empty").hidden = true;
  for (const id of ["geomBadge","fitParamsNote","mRmse","mAudio","mReflex"]) $(id).textContent = "";
  $("sourceStatus").textContent = "";
  $("frameCanvas").pending = null;
  for (const id of ["frameCanvas","overlayCanvas"]) {
    const c = $(id);
    c.getContext("2d").clearRect(0,0,c.width,c.height);
  }
  video.removeAttribute("src");
  video.load();
  if (sourceUrl) URL.revokeObjectURL(sourceUrl);
  sourceUrl = "";
  renderPrediction({t:0}, null);
}

function mediaLayout(width, height, useVideo, crop = false) {
  video.hidden = !useVideo;
  $("frameCanvas").hidden = useVideo;
  const ratio = width / height;
  $("media").style.width = Math.min(100, ratio * 75) + "%";
  $("media").style.height = Math.min(100, 400 / (3 * ratio)) + "%";
  $("overlayCanvas").style.width = crop ? "52%" : "100%";
  for (const canvas of [$("overlayCanvas"), $("frameCanvas")]) {
    canvas.width = width;
    canvas.height = height;
  }
}

function options() {
  return {
    crop:$("cropSelect").value, tracker_mode:$("trackerSelect").value, notify_on_lock:false,
    use_reflex:$("useReflex").checked,
    rank_with_reflex:Boolean($("useReflex").checked && $("fileRank").checked),
    params:Object.fromEntries(sliderIds.map(id => [id,Number($("p_"+id).value)])),
  };
}

async function request(path, body) {
  const res = await fetch("/api/sim/" + path, {
    method:"POST", headers:authHeaders({"Content-Type":"application/json"}), body:JSON.stringify(body),
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || "请求失败");
  return data;
}

function showReport(data, media, cropped) {
  const report = data.report;
  if (!report?.timeline?.length) throw new Error("没有可用的视频帧");
  currentReport = report;
  previews = data.previews || [];
  lockFrame = report.timeline.find(frame => frame.locked) || null;
  $("empty").hidden = true;
  mediaLayout(media ? video.videoWidth : report.width, media ? video.videoHeight : report.height,
    Boolean(media), cropped);
  video.playbackRate = Number($("speed").value);
  $("sourceTitle").textContent = media ? "实拍全景" : "模拟轮盘";
  $("sourceTag").textContent = report.fps.toFixed(1) + " 帧/秒";
  $("statusLine").textContent = media ?
    (data.trimmed ? "已在切镜前截断全景。" : "可在分析设置中选择其他时段。") +
    "预测仅供演示，请对照左侧画面核验。" :
    "当前为模拟轮盘。点击“打开视频”切换到实拍。";
  $("geomBadge").textContent = "估计仰角 " + report.geometry.estimated_camera_elevation_deg + "°";
  $("mReflex").textContent = report.reflex_calls?.length ? report.reflex_calls.length + " 次模型调用" : "本地物理模拟";
  const decision = report.reflex_calls?.find(x => x.decision)?.decision;
  if (decision) $("mReflex").textContent = decision.applied ? "模型参与排序" :
    report.locked_prediction ? "保留物理排序" : "未通过画面确认";
  $("duration").textContent = displayClock(report.duration_s);
  slider.max = report.timeline.length - 1;
  setControls(true);
  renderSnapshot(0);
  play();
}

function busy(value) {
  for (const id of ["runBtn","shareBtn","fileInput","presetSelect","chooseBtn","openBtn","calibBtn",
    "startSec","clipSec","cropSelect","trackerSelect","seedInput","useReflex","useLiveReflex","useLiveAudio","fileRank","liveRank"]) $(id).disabled = value;
}

function promptVideo(title, hint, loading = false) {
  $("empty").hidden = false;
  $("emptyTitle").textContent = title;
  $("emptyHint").textContent = hint;
  $("chooseBtn").hidden = loading;
  $("desktopGuide").hidden = Boolean(desktop) || loading;
  $("sourceTitle").textContent = "实拍全景";
  $("sourceTag").textContent = loading ? "分析中" : "等待输入";
}

function promptSource() {
  const browserHint = canShare ?
    "点击“共享窗口或标签页”可监控画面。拖入整个窗口请用桌面版。" :
    "此浏览器只能拖入视频文件。拖入整个窗口请用桌面版。";
  promptVideo(desktop ? "拖入视频或窗口" : "拖入本地视频",
    desktop ? "按住播放窗口的标题栏，拖到这里，出现青色边框后松手。" : browserHint);
}

async function runSimulation(file = null) {
  const real = $("presetSelect").value === "file";
  if (real && !file && !uploadedId) { $("fileInput").click(); return; }
  if (real && (!$("startSec").reportValidity() || !$("clipSec").reportValidity())) return;
  const job = ++generation;
  clearPlayback();
  busy(true);
  promptVideo(real ? filename : "正在生成模拟轮盘", "正在定位轮盘并追踪小球…", true);
  $("statusLine").textContent = real ? "正在分析实拍视频，请稍候。" : "正在分析模拟轮盘。";
  try {
    if (file) {
      const res = await fetch("/api/sim/upload?filename=" + encodeURIComponent(file.name), {
        method:"POST", headers:authHeaders({"Content-Type":"application/octet-stream"}), body:file,
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "视频读取失败");
      if (generation !== job) return;
      uploadedId = data.upload_id;
    }
    const settings = options();
    if (!real && settings.tracker_mode === "motion") settings.tracker_mode = "auto";
    const data = await request("run", {
      ...settings, preset:real ? null : $("presetSelect").value,
      seed:Number($("seedInput").value || 42), upload_id:real ? uploadedId : null,
      full_view:real, start_s:Number($("startSec").value), duration_s:Number($("clipSec").value),
      manual_outer_points:manualPoints.length >= 4 ? manualPoints : null,
    });
    if (generation !== job) return;
    if (real) {
      if (!data.media_id) throw new Error("没有收到全景片段，请重启本地演示。");
      const res = await fetch("/api/sim/video?id=" + encodeURIComponent(data.media_id), {headers:authHeaders()});
      if (!res.ok) throw new Error("无法载入全景片段");
      const blob = await res.blob();
      if (generation !== job) return;
      sourceUrl = URL.createObjectURL(blob);
      await new Promise((resolve,reject) => {
        video.onloadedmetadata = video.onemptied = resolve;
        video.onerror = () => reject(new Error("浏览器无法播放这段视频。"));
        video.src = sourceUrl;
      });
      video.onloadedmetadata = video.onemptied = video.onerror = null;
    }
    if (generation === job) showReport(data, sourceUrl, real && settings.crop === "left_half");
  } catch (e) {
    if (generation === job) {
      promptVideo("未能完成分析", e.message);
      $("statusLine").textContent = "请检查输入视频或调整分析时段。";
    }
  } finally {
    if (generation === job) busy(false);
  }
}

async function openVideo(file) {
  if (!file || $("fileInput").disabled) return;
  if (file.size > 4 * 1024 ** 3 || !file.size) {
    $("statusLine").textContent = "视频为空或超过 4 GiB，请先截取一局。";
    return;
  }
  if (monitoring && !await stopLive()) return;
  if (switchingWindow) return;
  uploadedId = null;
  filename = file.name;
  manualPoints = [];
  $("presetSelect").value = "file";
  $("overlayToggle").checked = false;
  $("studio").scrollIntoView({block:"start"});
  runSimulation(file);
}

$("runBtn").onclick = () => {
  $("studio").scrollIntoView({block:"start"});
  runSimulation();
};
$("openBtn").onclick = $("chooseBtn").onclick = () => $("fileInput").click();
$("fileInput").onchange = e => {
  const file = e.target.files[0];
  e.target.value = "";
  openVideo(file);
};
const dropArea = document.querySelector(".source");
document.addEventListener("dragover", e => {
  e.preventDefault();
  const ok = dropArea.contains(e.target) && !$("fileInput").disabled;
  $("player").classList.toggle("drag", ok);
  if (ok) e.dataTransfer.dropEffect = "copy";
});
document.addEventListener("dragleave", e => { if (!e.relatedTarget) $("player").classList.remove("drag"); });
document.addEventListener("drop", e => {
  e.preventDefault();
  $("player").classList.remove("drag");
  if (dropArea.contains(e.target) && e.dataTransfer.files.length) openVideo(e.dataTransfer.files[0]);
});

$("presetSelect").onchange = () => { manualPoints = []; $("runBtn").click(); };
for (const id of ["cropSelect","startSec","clipSec"]) $(id).onchange = () => { manualPoints = []; };

$("overlayToggle").onchange = () => {
  if (!currentReport) return;
  if ($("overlayToggle").checked) drawOverlay(currentReport.timeline[playIdx]);
  else $("overlayCanvas").getContext("2d").clearRect(0, 0, $("overlayCanvas").width, $("overlayCanvas").height);
};
$("calibBtn").onclick = () => {
  if (!currentReport?.geometry) {
    $("statusLine").textContent = "手动标定适用于已分析的上传视频和模拟轮盘。";
    return;
  }
  pause();
  calibMode = !calibMode;
  manualPoints = [];
  $("overlayToggle").checked = true;
  $("overlayCanvas").classList.toggle("calibrating", calibMode);
  $("calibBtn").textContent = calibMode ? "依次点击外轨的上、右、下、左四点" : "手动 4 点标定";
  $("statusLine").textContent = calibMode ? "请依次点击外轨的上、右、下、左四点。" : "已取消标定。";
  $("overlayToggle").onchange();
};
$("overlayCanvas").onclick = e => {
  if (!calibMode || !currentReport?.geometry) return;
  const rect = e.target.getBoundingClientRect();
  const geom = currentReport.geometry;
  manualPoints.push([(e.clientX-rect.left)*geom.width/rect.width,(e.clientY-rect.top)*geom.height/rect.height]);
  $("calibBtn").textContent = "手动标定（" + manualPoints.length + "/4）";
  if (manualPoints.length >= 4) {
    calibMode = false;
    $("statusLine").textContent = "已选好四点，点击“重新分析”应用标定。";
    $("overlayCanvas").classList.remove("calibrating");
  }
  drawOverlay(currentReport.timeline[playIdx]);
};
document.getElementById("benchBtn").addEventListener("click", async () => {
  const btn = document.getElementById("benchBtn");
  btn.disabled = true;
  document.getElementById("statusLine").textContent = "正在运行 4 角度固定基线因果评测...";
  try {
    const res = await fetch(`/api/sim/benchmark${token ? "?token=" + encodeURIComponent(token) : ""}`, {
      method: "POST",
      headers: authHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify({ spins_per_angle: 6 }),
    });
    const b = await res.json();
    if (!res.ok) throw new Error(b.error || "评测失败");
    document.getElementById("benchCard").style.display = "block";
    const rows = Object.entries(b.per_angle).map(([ang, s]) => `
      <tr>
        <td><b>${ang}</b></td>
        <td>${(s.online_lock_rate * 100).toFixed(0)}%</td>
        <td>${s.mean_lead_s.toFixed(1)}s</td>
        <td>${(s.fixed_top5_acc * 100).toFixed(1)}%</td>
        <td style="color:#4ade80;font-weight:700">${(s.online_top5_acc * 100).toFixed(1)}%</td>
        <td>${(s.online_sector3_acc * 100).toFixed(1)}%</td>
      </tr>
    `).join("");
    document.getElementById("benchOut").innerHTML = `
      <div class="muted">
        随机基线: Top-3 <b>8.1%</b> / Top-5 <b>13.5%</b> ·
        固定参数基线 Top-5: <b>${(b.fixed_param_baseline.top5_acc * 100).toFixed(1)}%</b> ·
        在线调参总计 Top-5: <b style="color:#4ade80">${(b.online_fitted_simulator.top5_acc * 100).toFixed(1)}%</b>
        （平均提前锁定 <b>${b.online_fitted_simulator.mean_lead_s.toFixed(2)}s</b>）
      </div>
      <table class="bench">
        <thead><tr><th>相机角度</th><th>锁定率</th><th>提前量</th><th>固定参数 Top-5</th><th>在线调参 Top-5</th><th>相邻 3 格</th></tr></thead>
        <tbody>${rows}</tbody>
      </table>`;
    document.getElementById("statusLine").textContent = "4 角度基线评测完成";
  } catch (e) {
    $("statusLine").textContent = "评测失败，" + e.message;
  } finally {
    btn.disabled = false;
  }
});

// 传递左屏在页面中的范围。桌面程序负责核对鼠标、真实窗口和松手位置。
function reportDropArea() {
  if (!desktop) return;
  const box = document.querySelector(".stage-wrap").getBoundingClientRect();
  desktop.postMessage({op:"area",x:box.x,y:box.y,w:box.width,h:box.height,
    viewport:innerWidth,enabled:box.width > 0 && box.height > 0});
}
promptSource();
$("desktopGuide").onclick = () => $("desktopSteps").showModal();
if (desktop) {
  new ResizeObserver(reportDropArea).observe(dropArea);
  window.addEventListener("scroll",reportDropArea,true);
  window.addEventListener("resize",reportDropArea);
  reportDropArea();
}
// 标题栏拖放独立于文件选择器。串行切换，连接期间只保留最后一次松手的窗口。
window.acceptWindow = async (window_id, pid) => {
  if (!desktop) return;
  nextWindow = {window_id,pid};
  if (switchingWindow) return;
  switchingWindow = true;
  try {
    while (nextWindow) {
      const win = nextWindow;
      nextWindow = null;
      await startLive(win);
    }
  } finally {
    switchingWindow = false;
  }
};
window.nativeFrame = async (session,t,jpeg) => {
  if (!nativeSession || session !== nativeSession || !monitoring) return;
  const job = generation;
  try {
    await request("live/frame", {session,t,jpeg});
  } catch {
    if (job !== generation) return;
    await pollLive(job);
    if (job === generation && await stopLive() && !switchingWindow) $("statusLine").textContent = "窗口画面已中断，请重新拖入。";
  }
};
window.nativeError = async (session, reason) => {
  if (!nativeSession || session !== nativeSession || !monitoring) return;
  if (!await stopLive() || switchingWindow) return;
  promptVideo("无法监控这个窗口", reason);
  $("statusLine").textContent = reason;
};

// 共享由用户在浏览器中选择。只将当前窗口或标签页的画面送到本机追踪器。
function releaseShare() {
  if (nativeSession) {
    desktop.postMessage({op:"stop",session:nativeSession});
    nativeSession = null;
  }
  cancelAnimationFrame(sendingFrame);
  if (!sharedVideo) return;
  for (const track of sharedVideo.srcObject.getTracks()) track.stop();
  sharedVideo.srcObject = null;
  sharedVideo = null;
}

function sendFrames(job, session) {
  const source = sharedVideo;
  const canvas = document.createElement("canvas");
  const ctx = canvas.getContext("2d");
  let last = -1;
  const send = async () => {
    if (job !== generation || !source.srcObject) return;
    const t = source.currentTime;
    if (t - last >= 1/30 && source.readyState >= 2) {
      last = t;
      const scale = Math.min(1, 640 / Math.max(source.videoWidth, source.videoHeight));
      const width = Math.max(2, Math.round(source.videoWidth * scale));
      const height = Math.max(2, Math.round(source.videoHeight * scale));
      if (canvas.width !== width || canvas.height !== height) {
        canvas.width = width;
        canvas.height = height;
      }
      ctx.drawImage(source, 0, 0, width, height);
      const jpeg = canvas.toDataURL("image/jpeg", .93).split(",")[1];
      try {
        await request("live/frame", {session, t, jpeg});
      } catch {
        if (job !== generation) return;
        // 切镜也会关闭接收端，先读取最后一张全景和锁定结果。
        await pollLive(job);
        if (job === generation && await stopLive()) $("statusLine").textContent = "共享已中断，请重新选择窗口。";
        return;
      }
    }
    if (job === generation) sendingFrame = requestAnimationFrame(send);
  };
  sendingFrame = requestAnimationFrame(send);
}

$("shareBtn").hidden = !canShare;
$("shareBtn").onclick = async () => {
  const version = generation;
  let stream;
  try {
    stream = await navigator.mediaDevices.getDisplayMedia({
      video:{displaySurface:"window",frameRate:{max:30}}, audio:false,
      monitorTypeSurfaces:"exclude", selfBrowserSurface:"exclude", surfaceSwitching:"exclude",
    });
    const track = stream.getVideoTracks()[0];
    const surface = track.getSettings().displaySurface;
    if (!["window","browser"].includes(surface)) {
      $("statusLine").textContent = "仅支持共享单个窗口或标签页，请重新选择。";
      return;
    }
    if (version !== generation || connecting) return;
    const player = document.createElement("video");
    player.muted = true;
    player.playsInline = true;
    player.srcObject = stream;
    await player.play();
    if (version !== generation || track.readyState !== "live") return;
    if (monitoring && !await stopLive()) return;
    sharedVideo = player;
    stream = null;
    track.onended = () => { if (sharedVideo === player) stopLive(); };
    await startLive(null);
  } catch (e) {
    $("statusLine").textContent = e.name === "NotAllowedError" ? "未开始共享。请重新选择要共享的窗口。" : "无法共享画面，请检查浏览器的录屏权限。";
  } finally {
    stream?.getTracks().forEach(track => track.stop());
  }
};

function endLive() {
  resetWindowOptions();
  stopWheelMotion(true);
  releaseShare();
  connecting = false;
  clearTimeout(liveTimer);
  generation++;
  monitoring = false;
  busy(false);
  $("liveStopBtn").hidden = true;
  $("sourceTag").textContent = "已停止";
  document.querySelector(".scrubber").hidden = false;
}

function liveMessage(reason) {
  if (/timed out|timeout/i.test(reason)) return "系统采集超时，请重新选择播放窗口。";
  if (/permission|recording/i.test(reason)) return "请在 macOS 的“隐私与安全性”中允许启动演示的应用录制屏幕，然后重新启动演示。";
  if (/window closed|not observable|changed owner|identity mismatch/i.test(reason)) return "窗口已关闭或不可见，请重新选择。";
  return reason;
}

async function pollLive(job) {
  try {
    const res = await fetch("/api/sim/live/status", {headers:authHeaders()});
    const data = await res.json();
    if (job !== generation) return;
    if (!res.ok) throw new Error(data.error || "读取失败");
    const live = data.live;
    // 采集错误与定时轮询可能并发。迟到的旧局不能覆盖新局。
    if (live && liveSpin != null && live.spin_count < liveSpin) return;
    if (live) {
      const history = live.history || [];
      showWindowOptions(live);
      if (liveSpin !== live.spin_count) {
        stopWheelMotion();
        liveSpin = live.spin_count;
        frozenFrame = null;
        renderPrediction({t:0}, null, history.filter(e => e.spin !== liveSpin));
      }
      if (lastLiveFrame !== live.frames_processed) {
        lastLiveFrame = live.frames_processed;
        lastLiveUpdate = performance.now();
      }
      const idle = performance.now() - lastLiveUpdate > 2500;
      const state = live.waiting_for_view ? "等待全景" : live.waiting_for_motion ? "画面静止" :
        idle ? "等待新画面" :
        live.preview ? "实时监控中" : "连接中";
      if ($("sourceTag").textContent !== state) {
        $("sourceTag").textContent = state;
        const label = desktop ? live.window?.app_name || "所选窗口" : "共享画面";
        $("statusLine").textContent = live.waiting_for_view ?
          "仍在监控原窗口。左侧保留上一帧全景，识别到轮盘全景后会自动恢复。" :
          live.waiting_for_motion ? "画面已静止。请在原窗口播放视频，画面恢复后会继续监控。" :
          idle ? "窗口暂时没有新画面。请在原窗口播放或刷新，恢复后会自动跟播。" :
          "正在监控 " + label + (desktop ? "。拖入新窗口或视频即可切换。" : "。点击“共享窗口或标签页”可更换来源。");
      }
      if (live.preview_size) {
        const [width, height] = live.preview_size;
        if ($("frameCanvas").width !== width || $("frameCanvas").height !== height) {
          mediaLayout(width, height, false);
        }
        $("geomBadge").textContent = live.geometry?.method || "";
      }
      if (live.preview && $("frameCanvas").pending?.src !== live.preview) paintPreview(live.preview);
      const waiting = live.waiting_for_view ? "等待轮盘全景恢复" :
        live.waiting_for_motion ? "画面静止，请播放视频" : idle ? "等待窗口恢复播放" : "";
      const frame = live.lock_frame || live.snapshot;
      if (frame && (!waiting || live.lock_frame)) {
        showTelemetry(live.snapshot || frame);
        if (!frozenFrame) renderPrediction(frame, null, history, true);
      } else if (!frozenFrame && !wheelMotion?.landing && (waiting || !wheelMotion)) {
        const reason = waiting || (live.geometry?.method === "centered_fallback" ?
          "请让转动的数字环完整入镜" : "等待清晰的球迹");
        if ($("lockSub").textContent !== reason) {
          renderPrediction({t:0, waiting, lock_block_reason:reason}, null, history.filter(e => e.spin !== liveSpin));
        }
      }
    }
    if (!data.running) {
      endLive();
      $("statusLine").textContent = live?.view_ended ? "检测到切镜，已停在全景画面。" : liveMessage(live?.error || "实时监控已停止");
      if (!live?.preview) promptVideo("监控已停止", $("statusLine").textContent);
      return;
    }
  } catch (e) {
    if (job !== generation) return;
    $("statusLine").textContent = "实时画面更新失败，正在重试。";
  }
  if (job === generation) liveTimer = setTimeout(() => pollLive(job), 50);
}

async function startLive(win) {
  if (connecting || (!win && $("fileInput").disabled)) return;
  if ((monitoring || stopping) && !await stopLive()) return;
  if (win && nextWindow) return;
  connecting = true;
  const job = ++generation;
  clearPlayback();
  busy(true);
  liveSpin = null;
  lastLiveFrame = -1;
  $("sourceTitle").textContent = "窗口全景";
  $("sourceTag").textContent = "连接中";
  $("statusLine").textContent = "正在连接所选窗口…";
  try {
    const source = win ? {source:"drag",window:String(win.window_id),pid:win.pid} : {source:"share"};
    const started = await request("live/start", {
      ...options(), ...source, full_view:true,
      use_reflex:Boolean(desktop && win && $("useLiveReflex").checked),
      rank_with_reflex:Boolean(desktop && win && $("useLiveReflex").checked && $("liveRank").checked),
      capture_audio:Boolean(desktop && win && $("useLiveAudio").checked)
    });
    connecting = false;
    monitoring = true;
    // 后端已创建会话，下一次循环先关闭它，不再让旧窗口开始采集。
    if (win && nextWindow) return;
    showWindowOptions(started.live);
    $("liveStopBtn").hidden = false;
    $("liveStopBtn").disabled = false;
    $("fileInput").disabled = $("openBtn").disabled = false;
    $("shareBtn").disabled = false;
    document.querySelector(".scrubber").hidden = true;
    mediaLayout(480,360,false);
    if (win) {
      // 无会话编号时由本机服务采集，桌面程序只轮询预览与结果。
      nativeSession = started.session || null;
      if (nativeSession) {
        desktop.postMessage({op:"capture",window:win.window_id,pid:win.pid,session:nativeSession});
      }
    } else {
      if (sharedVideo?.srcObject?.getVideoTracks()[0].readyState !== "live") { await stopLive(); return; }
      sendFrames(job, started.session);
    }
    pollLive(job);
  } catch (e) {
    endLive();
    promptVideo("无法开始监控", liveMessage(e.message));
    $("statusLine").textContent = liveMessage(e.message);
  }
}

function stopLive() {
  if (stopping) return stopping;
  if (!monitoring) return Promise.resolve(false);
  stopping = finishStop().finally(() => { stopping = null; });
  return stopping;
}

async function finishStop() {
  $("liveStopBtn").disabled = true;
  const waiting = $("sourceTag").textContent === "连接中";
  releaseShare();
  try {
    await request("live/stop", {});
    endLive();
    if (waiting) promptSource();
    $("statusLine").textContent = desktop ? "监控已停止。可重新拖入播放窗口或视频文件。" :
      "监控已停止。可重新共享窗口或拖入视频文件。";
    return true;
  } catch (e) {
    $("liveStopBtn").disabled = false;
    $("statusLine").textContent = "停止失败，" + e.message;
    return false;
  }
}

$("liveStopBtn").onclick = stopLive;
window.addEventListener("pagehide", () => {
  releaseShare();
  if (monitoring || connecting) fetch("/api/sim/live/stop", {method:"POST",headers:authHeaders({"Content-Type":"application/json"}),body:"{}",keepalive:true});
});
setControls(false);
renderPrediction({t:0}, null);
$("phasePill").textContent = "等待画面";
$("lockTitle").textContent = "等待发球";
$("lockSub").textContent = "识别轨迹后预测落点";
