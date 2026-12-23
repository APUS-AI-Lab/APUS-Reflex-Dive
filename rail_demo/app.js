"use strict";
const $ = (id) => document.getElementById(id);
const put = (id, s) => ($(id).textContent = s);
const example = "明天从南京南到上海虹桥。";
let view,
  mic,
  audio,
  processor,
  source,
  generation = 0,
  queue = Promise.resolve(),
  readback = true;
let speaking = false,
  recognitionBusy = 0,
  playingUntil = 0,
  seq = 0;
const bars = Array.from({ length: 48 }, (_, i) => {
  const line = document.createElement("i");
  line.style.height = 6 + Math.pow(Math.sin(i * 0.56), 2) * (12 + Math.sin(i * 0.36) ** 2 * 22) + "px";
  $("wave").append(line);
  return line;
});
const players = new Set();
let output = null;
function quiet() {
  seq++;
  if (speaking || players.size || speechSynthesis.speaking) playingUntil = performance.now() + 220;
  speechSynthesis.cancel();
  for (const src of players) {
    src.onended = null;
    src.stop();
    src.disconnect();
  }
  players.clear();
  speaking = false;
}
function systemVoice(s, n) {
  const u = new SpeechSynthesisUtterance(s);
  u.lang = "zh-CN";
  const voices = speechSynthesis
    .getVoices()
    .filter((v) => v.localService && v.lang.toLowerCase().replace("_", "-") === "zh-cn");
  const chinese = voices.find((v) => /Tingting|婷婷/.test(v.name)) || voices[0];
  if (!chinese) {
    put("privacy", "未找到本机中文朗读声音，请查看文字回读。");
    return;
  }
  u.voice = chinese;
  u.rate = 0.94;
  u.onstart = () => {
    if (n === seq) speaking = true;
  };
  u.onend = u.onerror = () => {
    if (n === seq) {
      speaking = false;
      playingUntil = performance.now() + 260;
    }
  };
  speechSynthesis.speak(u);
}
async function say(s, afterCapture = false) {
  quiet();
  if ((!mic && !afterCapture) || !readback || recognitionBusy || !s) return;
  const n = seq,
    revision = view.revision,
    message = view.message;
  if (!view.natural) {
    systemVoice(s, n);
    return;
  }
  const current = () =>
    n === seq && view.revision === revision && readback && !recognitionBusy && (mic || afterCapture);
  try {
    if (!output || output.state === "closed") output = new AudioContext();
    let next = 0,
      part = 0;
    do {
      const request = window.rail("narrate", part ? { revision, part } : revision);
      const [data] = await Promise.all([request, output.resume()]);
      if (!current()) return;
      if (!data?.pcm) throw Error("本地语音暂不可用");
      const raw = Uint8Array.from(atob(data.pcm), (c) => c.charCodeAt(0));
      const pcm = new Int16Array(raw.buffer);
      const buf = output.createBuffer(1, pcm.length, data.rate);
      const samples = buf.getChannelData(0);
      for (let i = 0; i < pcm.length; i++) samples[i] = pcm[i] / 32768;
      const src = output.createBufferSource();
      src.buffer = buf;
      src.connect(output.destination);
      const notify = (state) =>
        window.dispatchEvent(
          new CustomEvent("rail-reading", { detail: { state, revision, message, voice: data.voice } }),
        );
      src.onended = () => {
        players.delete(src);
        src.disconnect();
        if (n !== seq || data.more) return;
        speaking = false;
        playingUntil = performance.now() + 240;
        notify("end");
      };
      const at = Math.max(output.currentTime, next);
      src.start(at);
      players.add(src);
      next = at + buf.duration + 0.125;
      if (!part) {
        speaking = true;
        notify("start");
      }
      if (!data.more) break;
      part++;
    } while (current());
  } catch {
    if (!current()) return;
    put("privacy", "本句使用系统中文朗读");
    quiet();
    systemVoice(s, seq);
  }
}
speechSynthesis.getVoices();
let lastFrame = 0,
  wheel = 0,
  pending = false;
window.frame = (src, label) => {
  lastFrame = performance.now();
  $("screen").hidden = !src;
  $("blank").hidden = !!src;
  if (src) {
    $("screen").src = src;
    put("host", "实时镜像 · " + label);
  } else {
    $("screen").removeAttribute("src");
    put("blank", label);
    put("host", "镜像暂停");
  }
};
setInterval(() => {
  if (!$("screen").hidden && performance.now() - lastFrame > 4500)
    window.frame("", "未收到新画面，请检查官网原页。");
}, 1000);
function askGroups(v) {
  const box = $("answer"),
    t = v.trip;
  box.replaceChildren();
  const line = (parent, tag, text, cls = "") => {
    const e = document.createElement(tag);
    e.textContent = text;
    e.className = cls;
    parent.appendChild(e);
    return e;
  };
  if (t.problem) line(box, "p", t.problem, "attention");
  for (const [title, items] of Object.entries(v.groups)) {
    const group = line(box, "fieldset", "");
    line(group, "legend", title);
    for (const [kind, prompt] of Object.entries(items)) {
      const row = line(group, "div", "", "askRow");
      const choices =
        kind === "choice" ? v.dates : kind.endsWith("_options") ? t[kind].map((n) => n + "站") : [];
      if (!choices.length) {
        line(row, "span", prompt);
        continue;
      }
      line(
        row,
        "span",
        kind === "choice" ? "日期" : kind === "src_options" ? "出发站" : "到达站",
        "askLabel",
      );
      for (const [idx, label] of choices.entries()) {
        const btn = line(row, "button", label, "choice");
        btn.type = "button";
        btn.onclick = () =>
          manual("pick", {
            revision: v.revision,
            reply: kind === "choice" ? t.day_choices[idx] : (kind === "src_options" ? "从" : "去") + label,
          });
      }
    }
  }
  if (!t.window && !t.wait && !t.first && t.last === 1439 && t.by === 1440)
    line(box, "div", "出发时段、靠窗或候补等偏好可以一起说。", "optional");
}
function speakReply(v, old) {
  if (["working", "login", "paused"].includes(v.phase)) {
    const active = !!mic;
    endMic();
    if (active && v.speak && v.message && v.phase === "paused" && !v.message.includes("已停止"))
      say(v.message, true);
    return;
  }
  if (!v.message || !v.speak || (!v.said && v.message === old?.message)) return;
  const text = v.message.replace(
    /([A-Z])(\d+)/g,
    (_, c, n) => c + n.replace(/\d/g, (d) => "零一二三四五六七八九"[d]),
  );
  say(text);
}
function showBoard(v) {
  const box = $("answer"),
    board = v.board;
  for (const [title, list] of [
    ["席别与票价" + (v.trip.cap ? " · 未筛预算" : ""), board.categories],
    ["可选车次" + (v.trip.cap && board.count ? " · 预算内共 " + board.count + " 趟" : ""), board.trains],
    ["", board.more],
  ]) {
    if (!list.length) continue;
    const group = document.createElement("fieldset");
    if (title) {
      const head = document.createElement("legend");
      head.textContent = title;
      group.append(head);
    }
    const row = document.createElement("div");
    row.className = "askRow";
    for (const item of list) {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "choice";
      b.textContent = item.label;
      if (title)
        b.setAttribute("aria-pressed", String(item.reply === board.selected || item.reply === v.trip.seat));
      b.onclick = () => manual("pick", { revision: v.revision, reply: item.reply });
      row.append(b);
    }
    group.append(row);
    box.append(group);
  }
}

window.render = (v) => {
  const old = view;
  view = v;
  const p = v.phase,
    t = v.trip,
    busy = p === "working" || p === "quoting";
  if (v.said) {
    put("heard", v.said);
    $("heard").hidden = false;
  }
  if (!t.src && !t.dst && !v.said) $("heard").hidden = true;
  const asking = p === "draft" && v.question && v.message === v.question;
  document.body.classList.toggle("asking", !!asking || !!v.board || p === "quoting");
  if (asking) askGroups(v);
  else if (v.message) put("answer", v.message);
  if (v.board) showBoard(v);
  const time = (m) => [Math.floor(m / 60), m % 60].map((x) => String(x).padStart(2, "0")).join(":");
  const known = [
    t.src ? "从" + t.src + "出发" : "",
    t.dst ? "到" + t.dst : "",
    t.day,
    t.first !== 0 || t.last !== 1439 ? time(t.first) + "–" + time(t.last) + " 出发" : "",
    t.by < 1440 ? time(t.by) + " 前到达" : "",
    t.seat,
    t.cap ? "预算 " + t.cap / 100 + " 元" : "",
    t.window ? "尽量靠窗" : "",
    t.wait ? "可候补" : "",
  ]
    .filter(Boolean)
    .join(" · ");
  $("summary").hidden = !known || (v.message === v.summary && !asking);
  put("summary", known);
  put(
    "status",
    {
      draft: v.question ? "等待补充" : "等待查询",
      quoting: "正在查价",
      working: "正在操作官网",
      login: "等待扫码",
      watch: v.board?.selected ? "已选车次" : v.board?.trains.length ? "选择车次" : "当天余票",
      paused: "已暂停",
    }[p],
  );
  $("go").dataset.next = p === "login" ? "continue" : v.loggedIn && p === "watch" ? "focus" : "go";
  put(
    "go",
    p === "login"
      ? "已登录，继续"
      : busy
        ? "正在查询…"
        : p === "watch"
          ? v.loggedIn
            ? "查看官网原页"
            : "扫码登录"
          : "扫码登录后查询",
  );
  $("go").disabled = !!v.question || busy;
  $("public").hidden = p === "watch" || busy || v.loggedIn;
  $("public").disabled = !!v.question || busy;
  $("resume").hidden = p !== "paused";
  speakReply(v, old);
};
function act(action, data = "") {
  return window.rail(action, data).catch(() => put("answer", "连接中断，请重新启动购票助手。"));
}
function manual(action, data = "") {
  generation++;
  quiet();
  if (processor) processor.clear();
  return act(action, data);
}
$("form").onsubmit = (e) => {
  e.preventDefault();
  let s = $("text").value.trim();
  if (s) {
    $("text").value = "";
    manual("text", s);
  }
};
$("text").onkeydown = (e) => {
  if (!e.isComposing && e.key === "Enter" && !e.shiftKey) {
    e.preventDefault();
    $("form").requestSubmit();
  }
};
$("text").oninput = () => {
  generation++;
  quiet();
  if (processor) processor.clear();
};
$("example").onclick = () => manual("text", example);
$("go").onclick = () => manual($("go").dataset.next);
for (const id of ["home", "public", "resume", "focus"]) $(id).onclick = () => manual(id);
$("clear").onclick = () => {
  $("text").value = "";
  manual("clear");
};
$("stop").onclick = () => {
  endMic();
  manual("stop");
};
$("speak").onclick = () => {
  readback = !readback;
  quiet();
  $("speak").setAttribute("aria-pressed", String(readback));
  put("speak", readback ? "语音回读已开" : "语音回读已关");
};
$("large").onclick = () => {
  document.body.classList.add("large");
  $("viewport").title = "点击或按 Esc 返回左右分屏";
};
$("viewport").onclick = () => {
  document.body.classList.remove("large");
  $("viewport").title = "";
};
window.addEventListener("keydown", (e) => {
  if (e.key === "Escape") $("viewport").click();
});
$("viewport").addEventListener(
  "wheel",
  (e) => {
    e.preventDefault();
    if ($("screen").hidden) return;
    wheel += e.deltaY * ($("screen").naturalWidth / $("screen").clientWidth) * (e.deltaMode === 1 ? 16 : 1);
    if (pending) return;
    pending = true;
    requestAnimationFrame(() => {
      pending = false;
      const d = wheel;
      wheel = 0;
      act("scroll", d);
    });
  },
  { passive: false },
);
function endMic() {
  generation++;
  quiet();
  if (mic) mic.getTracks().forEach((t) => t.stop());
  if (processor) {
    processor.clear();
    processor.port.close();
    processor.disconnect();
  }
  if (source) source.disconnect();
  if (audio) audio.close().catch(() => {});
  audio = processor = source = mic = null;
  $("mic").setAttribute("aria-pressed", "false");
  $("mic").setAttribute("aria-label", "开始语音");
  put("record", "点一下，开始说话");
  for (const b of bars) b.style.transform = "";
}
async function transcribe(chunks) {
  const pcm = new Int16Array(chunks.length * chunks[0].length);
  let offset = 0;
  for (const f of chunks) for (const x of f) pcm[offset++] = Math.round(Math.max(-1, Math.min(1, x)) * 32767);
  const bytes = new Uint8Array(pcm.buffer);
  let raw = "";
  for (let i = 0; i < bytes.length; i += 8192) raw += String.fromCharCode(...bytes.subarray(i, i + 8192));
  return window.rail("audio", btoa(raw));
}
function decode(chunks, early) {
  const gen = generation;
  recognitionBusy++;
  put("record", "正在识别…");
  queue = queue
    .then(async () => {
      let result = "",
        error = false;
      try {
        if (gen === generation) result = await (early || transcribe(chunks));
        else await act("listening", false);
      } catch {
        error = true;
      } finally {
        recognitionBusy--;
      }
      if (gen !== generation || !mic) return;
      if (result === null || error) {
        endMic();
        put("answer", "本地语音模型未就绪，请查看启动窗口提示。行程已保留，可以继续打字。");
        return;
      }
      if (!recognitionBusy) put("record", "正在听 · 再点一下结束");
      if (!result) {
        put("answer", "刚才没听清，请再说一次。");
        return;
      }
      if (/^(停止|停|暂停|取消|停止监听|别查了|取消查询)[。！!，, ]*$/.test(result.trim())) endMic();
      await act("text", result);
    })
    .catch(() => {
      endMic();
      put("answer", "识别中断。请再次打开语音。");
    });
}
let opening = false;
$("mic").onclick = async () => {
  if (opening) return;
  if (mic) {
    endMic();
    return;
  }
  if (view?.phase === "login") {
    put("answer", "请先完成扫码核验，再开启语音。");
    return;
  }
  opening = true;
  const request = ++generation;
  let stage = "capture";
  $("mic").dataset.failure = "";
  put("record", "等待麦克风授权…");
  put("privacy", "请查看地址栏左侧的麦克风权限提示");
  try {
    const stream = await navigator.mediaDevices.getUserMedia({
      audio: { channelCount: 1, echoCancellation: true, noiseSuppression: true },
    });
    if (request !== generation) {
      stream.getTracks().forEach((t) => t.stop());
      return;
    }
    stage = "audio";
    mic = stream;
    audio = new AudioContext({ sampleRate: 16000 });
    await audio.resume();
    source = audio.createMediaStreamSource(mic);
    // 音频线程负责连续采样，官网帧解码与界面重绘留在主线程。
    const code = `class Input extends AudioWorkletProcessor {
      constructor(){super();this.chunk=new Float32Array(1024);this.pos=0}
      process(inputs){
        const channel=inputs[0]?.[0];
        if(channel)for(const x of channel){
          this.chunk[this.pos++]=x;
          if(this.pos===1024){
            this.port.postMessage(this.chunk,[this.chunk.buffer]);
            this.chunk=new Float32Array(1024);this.pos=0
          }
        }
        return true
      }
    }
    registerProcessor("voice-input",Input)`;
    const moduleURL = URL.createObjectURL(new Blob([code], { type: "text/javascript" }));
    try {
      await audio.audioWorklet.addModule(moduleURL);
    } finally {
      URL.revokeObjectURL(moduleURL);
    }
    if (mic !== stream) return;
    processor = new AudioWorkletNode(audio, "voice-input");
    let pre = [],
      buffer = [],
      silent = 0,
      preview = null;
    processor.clear = (decoding = false) => {
      if (buffer.length && !decoding) act("listening", false);
      pre = [];
      buffer = [];
      silent = 0;
      preview = null;
    };
    processor.port.onmessage = (e) => {
      if (mic !== stream) return;
      const f = e.data;
      const rms = Math.sqrt(f.reduce((sum, x) => sum + x * x, 0) / f.length);
      for (const b of bars) b.style.transform = "scaleY(" + (0.45 + Math.min(1.45, rms * 30)) + ")";
      if (speaking || performance.now() < playingUntil) {
        if (speaking && rms > 0.09) {
          quiet();
          pre = [f];
        }
        return;
      }
      pre.push(f);
      if (pre.length > 5) pre.shift();
      if (!buffer.length) {
        if (rms < 0.015) return;
        seq++;
        buffer = pre;
        pre = [];
        act("listening", true);
        put("record", "正在听…");
      } else buffer.push(f);
      silent = rms < 0.012 ? silent + 1 : 0;
      // 每帧 64 毫秒。较长的句子在停顿 3 帧时先识别，等满 6 帧才答复。
      if (!silent && preview) {
        preview = null;
        act("listening", true);
      }
      if (silent === 3 && buffer.length >= 19 && !recognitionBusy) {
        preview = transcribe(buffer).catch(() => null);
      }
      if (silent >= 6 || buffer.length >= 340) {
        const parts = buffer,
          early = preview;
        processor.clear(parts.length >= 8);
        if (parts.length >= 8) decode(parts, early);
      }
    };
    source.connect(processor);
    processor.connect(audio.destination);
    $("mic").setAttribute("aria-pressed", "true");
    $("mic").setAttribute("aria-label", "结束语音");
    put("record", "正在听 · 再点一下结束");
    put("privacy", view?.natural ? "本机自然语音 · 可分几句说" : "系统语音 · 可分几句说");
    mic.getTracks()[0].onended = () => endMic();
  } catch (error) {
    if (request !== generation && !mic) return;
    endMic();
    let hint;
    const code = error?.name || "Error";
    $("mic").dataset.failure = stage + "-" + code;
    if (stage === "audio") {
      hint = "麦克风已连接，但音频处理启动失败。请重新打开演示或改用文字。";
    } else if (code === "NotAllowedError" || code === "SecurityError") {
      let state = "";
      try {
        state = (await navigator.permissions.query({ name: "microphone" })).state;
      } catch {}
      hint =
        state === "granted"
          ? "请在 macOS 系统设置的“隐私与安全性 → 麦克风”中检查 Chrome，再回到地址栏确认权限。"
          : "请点地址栏左侧的网站设置，允许使用麦克风。若没有提示，再检查 macOS 的麦克风权限。";
    } else if (code === "NotFoundError") {
      hint = "没有找到麦克风。请在系统设置中选择可用的声音输入设备。";
    } else if (code === "NotReadableError" || code === "AbortError") {
      hint = "麦克风暂时无法读取。请检查是否被其他程序占用，再重新尝试。";
    } else {
      hint = "无法启动麦克风，请检查 Chrome 的声音输入设备。";
    }
    put("privacy", "行程已保留，可重试或打字补充");
    put("answer", hint);
  } finally {
    opening = false;
    if (!mic) put("record", "点一下，开始说话");
  }
};
window.addEventListener("pagehide", () => {
  endMic();
  if (output) output.close().catch(() => {});
});
