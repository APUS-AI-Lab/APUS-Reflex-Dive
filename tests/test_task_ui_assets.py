"""Offline contract checks for the menu bar. Never launch a browser or a desktop task."""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

STATIC = Path(__file__).resolve().parents[1] / "reflexdive" / "ui" / "static"


def test_task_controls_and_localizations() -> None:
    html = (STATIC / "index.html").read_text()
    assert html.index('src="/task-panel.js"') < html.index('src="/app.js"')
    app = (STATIC / "app.js").read_text()
    panel = (STATIC / "task-panel.js").read_text()
    html_ids = re.findall(r'\bid="([^"]+)"', html)
    assert len(html_ids) == len(set(html_ids))
    assert set(re.findall(r'\$\("([^"]+)"\)', panel)) <= set(html_ids)
    assert 'id="taskStatus" role="status"' in html and 'id="taskError" role="alert"' in html
    assert 'id="taskBudget"' in html and 'id="taskPointer"' in html
    keys = set(re.findall(r'data-i18n="(task_\w+)"', html))
    keys.update(re.findall(r'"(task_\w+)"', panel + app))
    assert keys
    for key in keys:
        assert len(re.findall(rf"^      {key}:", app, re.M)) == 4, key
    assert 'action: "point"' in app and 'action: "voice_toggle"' in app
    assert 'action: "do"' not in app
    assert "taskPanel.restore(st.current_task" in app
    assert "e.isComposing" in app


@pytest.mark.skipif(shutil.which("node") is None, reason="Node is needed to run the JavaScript")
@pytest.mark.parametrize("scenario", ["controller", "menu"])
def test_task_requests_and_versioned_polling(scenario: str) -> None:
    # A deliberately tiny set of controls and a recording transport exercise the shipped
    # JavaScript. No real network, desktop permission or timer is available in this test.
    subprocess.run(
        ["node"],
        input=JS if scenario == "controller" else MENU_JS,
        text=True,
        check=True,
        cwd=STATIC,
        timeout=10,
    )


JS = r"""
const assert = require("node:assert/strict");
let tick;
global.window = {
  setTimeout: fn => {tick = fn; return 1;},
  clearTimeout: () => {tick = null;},
};
require("./task-panel.js");
const el = {};
const $ = id => el[id] ||= {
  value: "", dataset: {}, hidden: false, disabled: false,
  setAttribute(name, value) { this[name] = value; },
  addEventListener(name, fn) { this[name] = fn; },
  focus() { this.focused = true; },
};
const requests = [];
const t = (key, ...args) => [key, ...args].join(" ");
const initial = { task_id: "abc", revision: 1, status: "observing", completed: false,
  turns: 1, max_turns: 4, pending: false, window_id: 72, elapsed_ms: 1000,
  mode: "background", terminal: false, can_resume: false,
};
let response = initial;
const api = async (url, opts = {}) => {
  requests.push([url, opts.method || "GET", opts.body]);
  if (response instanceof Error) throw response;
  return response;
};
let conflicts = 0;
const panel = window.mountTaskPanel({$, api, t, onConflict: () => conflicts++});
const win = $("selTargetWindow");
const pointer = $("taskPointer");
const budget = $("taskBudget");
budget.value = "4";
win.options = [{value: "", textContent: ""}, {value: "72", textContent: "Notes #72"}];
async function run() {
  panel.setMode("background");
  await panel.start({goal: "open file"});
  assert.equal(requests.length, 0);
  assert.equal(win.focused, true);
  assert.equal($("taskError").hidden, false);
  win.value = "99"; // no longer present in the fetched windows
  await panel.start({goal: "open file"});
  assert.equal(requests.length, 0);
  win.value = "72";
  pointer.value = "foreground"; // ignored outside drive
  const startup = panel.version;
  const launch = panel.start({goal: "open file"});
  await panel.start({goal: "duplicate"});
  await launch;
  assert.deepEqual(requests, [["/api/tasks", "POST", {
    goal: "open file", window_id: 72, max_turns: 4, mode: "background",
    allow_mouse: false, foreground: false, force_planner: false,
  }]]);
  assert.equal(pointer.value, "off");
  assert.equal($("btnRunCapsule").disabled, true);
  assert.equal($("taskCancel").hidden, false);
  assert.match($("taskProgress").textContent, /1.*4/);
  response = {...initial, elapsed_ms: 15100};
  await tick();
  assert.equal($("taskNotice").textContent, "task_wait_background");
  panel.restore({...initial, task_id: "old", terminal: true}, startup);
  assert.equal($("btnRunCapsule").disabled, true);
  const paused = {...initial, revision: 2, terminal: true, status: "paused", can_resume: true};
  // A response for the previous revision must not restart polling after pause.
  let release;
  response = new Promise(resolve => {release = resolve;});
  const late = tick();
  assert.equal(requests.at(-1)[0], "/api/tasks/abc");
  response = paused;
  await $("taskPause").click();
  assert.deepEqual(requests.at(-1), ["/api/tasks/abc/pause", "POST", {revision: 1}]);
  release(initial);
  await late;
  assert.equal($("taskResume").hidden, false);
  assert.equal($("taskPause").hidden, true);
  assert.equal($("taskCancel").hidden, false);
  assert.equal(tick, null);
  panel.restore({...paused, pending: true, can_resume: false}, panel.version);
  assert.equal($("taskResume").hidden, true);
  await $("taskResume").click();
  assert.equal(requests.at(-1)[0], "/api/tasks/abc/pause");
  panel.restore(paused, panel.version);
  panel.setMode("point");
  await $("taskResume").click();
  assert.equal(requests.at(-1)[0], "/api/tasks/abc/pause");
  panel.setMode("background");
  win.value = "";
  await $("taskResume").click();
  assert.equal(requests.at(-1)[0], "/api/tasks/abc/pause");
  win.value = "72";
  panel.targetChanged();
  response = {...initial, revision: 3};
  await $("taskResume").click();
  assert.deepEqual(requests.at(-1), ["/api/tasks/abc/resume", "POST",
    {revision: 2, allow_mouse: false, foreground: false}]);
  response = {...initial, status: "cancelled", terminal: true, revision: 4};
  await $("taskCancel").click();
  assert.deepEqual(requests.at(-1), ["/api/tasks/abc/cancel", "POST", {revision: 3}]);
  assert.equal($("btnRunCapsule").disabled, false);
  assert.equal(tick, null);
  panel.setMode("drive");
  budget.value = "16";
  pointer.value = "fallback";
  panel.targetChanged();
  assert.equal(pointer.value, "off");
  pointer.value = "foreground";
  response = {...initial, task_id: "voice", voice: true, mode: "drive", max_turns: 16};
  await panel.start({voice: true, goal: "never send typed text here"});
  assert.deepEqual(requests.at(-1), ["/api/tasks", "POST", {
    voice: true, window_id: 72, max_turns: 16, mode: "drive",
    allow_mouse: true, foreground: true, force_planner: true,
  }]);
  assert.equal(pointer.value, "off");
  assert.equal($("taskPointerRow").hidden, true);
  assert.equal($("taskNotice").textContent, "task_mouse_active");
  assert.equal($("taskPause").hidden, true);
  assert.equal($("taskPause").disabled, true);
  assert.equal($("taskCancel").hidden, false);
  const voicePosts = requests.length;
  await $("taskPause").click();
  assert.equal(requests.length, voicePosts);
  response = new Error("temporary outage");
  await tick();
  assert.match($("taskError").textContent, /temporary outage/);
  assert.equal(typeof tick, "function");
  response = {...initial, task_id: "voice", mode: "drive", max_turns: 16,
    status: "completed", completed: true, terminal: true, evidence: "<script>not HTML</script>"};
  await tick();
  assert.match($("taskEvidence").textContent, /<script>not HTML/);
  assert.equal($("taskError").hidden, true);
  assert.equal($("taskNotice").hidden, true);
  assert.equal($("taskPointerRow").hidden, false);
  assert.equal(tick, null);
  // Restoring another window's drive never inherits a previous pointer choice.
  pointer.value = "foreground";
  assert.equal(panel.restore({...paused, task_id: "drive", mode: "drive"}, panel.version), true);
  assert.equal(pointer.value, "off");
  response = {...initial, task_id: "drive", revision: 3, mode: "drive"};
  await $("taskResume").click();
  assert.deepEqual(requests.at(-1)[2], {revision: 2, allow_mouse: false, foreground: false});
  response = {...paused, task_id: "drive", mode: "drive", revision: 4};
  await $("taskPause").click();
  pointer.value = "foreground";
  response = {...initial, task_id: "drive", revision: 5, mode: "drive"};
  await $("taskResume").click();
  assert.deepEqual(requests.at(-1)[2], {revision: 4, allow_mouse: true, foreground: true});
  assert.equal(pointer.value, "off");
  response = {...initial, task_id: "drive", status: "cancelled", terminal: true, revision: 6};
  await $("taskCancel").click();
  panel.restore({...paused, voice: true, task_id: "no-replay"}, panel.version);
  assert.equal($("taskResume").hidden, true);
  response = {...initial, task_id: "no-replay", revision: 3, status: "cancelled", terminal: true};
  await $("taskCancel").click();
  assert.deepEqual(requests.at(-1), ["/api/tasks/no-replay/cancel", "POST", {revision: 2}]);
  pointer.value = "fallback";
  response = new Error("denied");
  await panel.start({goal: "open file"});
  assert.equal(requests.at(-1)[2].allow_mouse, true);
  assert.equal(requests.at(-1)[2].foreground, false);
  assert.equal(pointer.value, "off");
  assert.match($("taskError").textContent, /denied/);
  assert.equal($("btnRunCapsule").disabled, false);
  // A second menu may have resumed and paused this task again. Revoke the old grant.
  const changed = {...paused, mode: "drive", task_id: "two-tabs"};
  panel.restore(changed, panel.version);
  pointer.value = "foreground";
  panel.restore({...changed, revision: 4}, panel.version);
  assert.equal(pointer.value, "off");
  panel.setListening(true);
  assert.equal($("taskListenerHint").hidden, false);
  assert.equal($("btnRunCapsule").disabled, true);
  assert.equal($("taskResume").disabled, true);
  assert.equal($("taskCancel").disabled, false);
  const activeListener = requests.length;
  await panel.start({goal: "must not run while listening"});
  await $("taskResume").click();
  assert.equal(requests.length, activeListener);
  panel.setListening(false);
  assert.equal($("taskListenerHint").hidden, true);
  response = Object.assign(new Error("stale task"), {status: 409});
  const beforeConflict = requests.length;
  await $("taskResume").click();
  assert.equal(conflicts, 1);
  assert.equal(requests.length, beforeConflict + 1);
  assert.deepEqual(requests.at(-1)[2], {revision: 4, allow_mouse: false, foreground: false});
  assert.equal($("taskError").textContent, "task_conflict");
  panel.restore(null, panel.version);
  assert.equal($("taskPanel").hidden, true);
  panel.restore(changed, panel.version);
  response = Object.assign(new Error("removed"), {status: 404});
  await $("taskCancel").click();
  assert.equal($("taskPanel").hidden, true);
  panel.setMode("point");
  const count = requests.length;
  await panel.start({voice: true});
  assert.equal(requests.length, count);
}
run().catch(e => {console.error(e); process.exitCode = 1;});
"""


# Load both shipped scripts against the IDs in the real HTML. A tiny event model
# tests the menu wiring while every transport response remains local to Node.
MENU_JS = r"""
const assert = require("node:assert/strict");
const html = require("node:fs").readFileSync("index.html","utf8");
const elements = {};
const make = (props={}) => ({value:"", options: [], dataset:{}, style:{}, classList:{add(){}},
 addEventListener(evt, fn){ this[evt] = fn; }, focus(){document.activeElement=this;},
 querySelector() { return make(); }, setAttribute(k,v) { this[k]=v; },
 appendChild(o){ this.options.push(o); }, get selectedIndex() { return this.options.findIndex(o => this.value === o.value); },
 get selectedOptions(){return this.options.filter(o=>o.value===this.value);},...props});
for(const m of html.matchAll(/\bid="([^"]+)"/g)) elements[m[1]]=make();
const $ = id => { assert.ok(elements[id],id); return elements[id]; };
const modes = ["point","background","drive"].map(execMode=>make({dataset:{execMode}}));
const voice = make({dataset:{scene:"voice"}});
const captureRows = ["watch_restock","watch_build","sweep","catch"].map(scene => make({dataset:{scene}}));
global.Option = function Option(textContent,value){return {textContent,value};};
global.document = {documentElement:{}, getElementById:$, createElement:()=>make(),
 addEventListener(name, fn){this[name]=fn;},
 querySelectorAll:s => s==="[data-exec-mode]" ? modes : s===".scene-row[data-scene]" ? [voice, ...captureRows] : []};
global.window={localStorage:{getItem(){},setItem(){}},location:{search:"?token=test&tour=0&lang=zh&mode=popover"},
 addEventListener(){}, setTimeout(){}, clearTimeout(){}, setInterval:fn=>{window.refresh=fn;}};
$("selTargetWindow").options=[new Option("","")];
$("taskBudget").value="4";
const step={task_id:"foo",mode:"drive",revision:1,window_id:95,status:"paused",can_resume:true,terminal:true,elapsed_ms:3210,max_turns:16,turns:2};
let windows=[{window_id:94,app_name:"Pages",title:"file A"},{window_id:95,app_name:"Pages",title:"file B"}];
let st={version:"1",config:{risk_threshold:0.5,backend:"mlx"},active:{},hardware:{},health:{ok:true},permissions:{},current_task:step};
const requests=[];
let holdStart = false;
let releasePost;
global.fetch = async(url,opts)=>{
 assert.equal(opts.headers["X-ReflexDive-Token"],"test");
 if(url.startsWith("/api/status")) return {ok:true,json:async()=>st};
 if(url==="/api/windows" && windows===null) throw Error("window enumeration failed");
 if(url==="/api/windows") return {ok:true,json:async()=>({windows})};
 if(url==="/api/recipes") return {ok:true,json:async()=>({recipes:[]})};
 const body=JSON.parse(opts.body); requests.push({url,body});
 if(url==="/api/config") return {ok:false,status:400,json:async()=>({error:"Changing reflex_url origin requires replacing or clearing its saved API key"})};
 if(url==="/api/action") return {ok:true,json:async()=>({found:true,label:"Preview"})};
 if(url==="/api/tasks" && holdStart) return new Promise(resolve => { releasePost = resolve; });
 if(url==="/api/tasks/in-flight/cancel"){
   st.current_task={...st.current_task,status:"cancelled",terminal:true,revision:2};
   return {ok:true,json:async()=>st.current_task};
 }
 if(url==="/api/tasks") return {ok:true,json:async()=>({...step,task_id:"next",mode:"background",terminal:true,completed:true,status:"completed"})};
 throw Error("Unrecognized "+url);
};
require("./task-panel.js");
require("./app.js");
const wait=()=>new Promise(resolve=>setImmediate(resolve));
async function run(){
 await wait();
 assert.notEqual($("healthDot").dataset.state,"offline");
 assert.equal($("taskResume").hidden,false);
 assert.match($("taskTarget").textContent,/file B/);
 assert.equal($("selTargetWindow").value,"95");
 assert.equal($("appShell").dataset.mode,"drive");
 assert.equal($("taskPointer").value,"off");
 st.current_task = {...step,revision:2,status:"acting",terminal:false,allow_mouse:true,can_resume:false};
 await window.refresh();
 assert.equal($("taskStatus").textContent,"正在操作");
 assert.equal($("taskNotice").hidden,false);
 st.current_task = {...step,revision:3,status:"paused",terminal:true,allow_mouse:false};
 await window.refresh();
 for (const lang of ["en","ja","ko","zh"]) {
   $("selLang").change({target:{value:lang}});
   assert.ok($("taskStatus").textContent && !$("taskStatus").textContent.startsWith("task_"));
 }
 let revision = 3;
 async function show(notes, details = {}) {
   st.current_task = {...step, revision: ++revision, notes, ...details};
   await window.refresh();
   return [$("taskStatus").textContent, $("taskNotes").textContent, $("taskEvidence").textContent];
 }
 const done = {status:"completed", completed:true, can_resume:false};
 const evidence = "Goal verification p=0.998 after click";
 for (const [lang, preview] of [["en","Preview"], ["ja","プレビュー"], ["ko","미리보기"], ["zh","预览"]]) {
   $("selLang").change({target:{value:lang}});
   assert.equal((await show("Paused by user"))[1], "");
   assert.equal((await show("Stopped by user",{status:"cancelled"}))[1], "");
   assert.equal((await show("Executing one click",{status:"acting",terminal:false}))[1], "");
   const checking = await show(evidence, {status:"verifying",terminal:false,
     evidence:evidence+" | Preview 2026-12"});
   assert.deepEqual(checking.slice(1),["",""]);
   const checked = await show("Verified the result in the selected window",
     {...done,evidence:evidence+" | Preview 2026-12"});
   assert.equal(checked[1],"");
   assert.ok(checked[2].endsWith(" · "+preview+" 2026-12"));
   if (lang === "zh") assert.deepEqual(checked, ["已完成", "", "画面已复核 · 预览 2026-12"]);
   assert.doesNotMatch(checked.join(" "),/Goal verification|0\.998|task_/);
 }
 assert.deepEqual(await show("Verified the result in the selected window",{...done,evidence}),
   ["已完成","","画面已复核"]);
 assert.match($("taskTarget").textContent,/最近任务/);
 $("taskBudget").value="16"; $("taskBudget").change();
 assert.doesNotMatch($("taskTarget").textContent,/最近任务/);
 const question = "Open the 2025 or 2026 report?";
 assert.equal((await show(question))[1],question);
 const low = await show("Input dispatched, but the expected result was not verified",
   {pending:true,evidence:"Goal verification p=0.013 after click | Preview 2026-12"});
 assert.equal(low[0],"已暂停");
 assert.doesNotMatch(low.join(" "),/完成|已复核|0\.013|Goal verification|预览/);
 assert.equal($("taskPanel").dataset.state,"stopped");
 for (const [reason, expected] of [
   ["Window content or geometry changed during the decision; reobserve before acting",/稳定/],
   ["No visible change after input; paused without repeating it",/重复/],
   ["Action stopped (scroll_boundary); check the selected window",/方向/],
   ["Access denied; check window policy and macOS permissions",/权限/],
 ]) assert.match((await show(reason))[1],expected);
 modes[0].click();
 $("quickInput").value="Preview";
 await $("btnRunCapsule").click();
 await wait();
 assert.deepEqual(requests.at(-1),{url:"/api/action",body:{action:"point",query:"Preview",window:"95"}});
 modes[1].click();
 await $("btnVoiceToggle").click();
 assert.equal(requests.at(-1).body.voice,true);
 assert.equal(requests.at(-1).body.goal,undefined);
 await voice.click();
 await wait();
 assert.equal(requests.at(-1).body.action,"voice_toggle");
 modes[2].click();
 $("taskPointer").value="foreground";
 document.hidden=true;
 document.visibilitychange();
 assert.equal($("taskPointer").value,"off");
 document.hidden=false;
 $("taskPointer").value="foreground";
 st.current_task=null; windows=[windows[0]];
 await window.refresh();
 assert.equal($("selTargetWindow").value,"");
 assert.equal($("taskPointer").value,"off");
 const count = requests.length;
 async function noDisplayFallback() {
   for (const row of captureRows) await row.click();
   $("inpCustomWatch").value = "Ready";
   await $("btnAddCustomWatch").click();
   assert.deepEqual(requests.slice(count), []);
 }
 await noDisplayFallback();
 await $("btnRunCapsule").click();
 assert.equal(requests.length,count);
 modes[0].click();
 await $("btnRunCapsule").click();
 await voice.click();
 assert.equal(requests.length,count);
 assert.equal($("taskError").hidden,false);
 assert.equal($("selTargetWindow").options[0].textContent,"选择目标窗口");
 $("selTargetWindow").value="94";
 $("selTargetWindow").change({target:$("selTargetWindow")});
 windows=null;
 await window.refresh();
 assert.equal($("selTargetWindow").value,"");
 await noDisplayFallback();
 await $("btnRunCapsule").click();
 await voice.click();
 assert.equal(requests.length,count);
 // Stopping a running listener must not need a window, mic permission, or another toggle.
 st.active.voice={}; st.permissions.voice_runtime=false;
 await window.refresh();
 await voice.click();
 assert.deepEqual(requests.at(-1),{url:"/api/action",body:{action:"stop_recipe",name:"voice"}});
 st.active={}; windows=[{window_id:94,app_name:"Pages",title:"file A"}];
 await window.refresh();
 $("selTargetWindow").value="94";
 $("selTargetWindow").change({target:$("selTargetWindow")});
 modes[2].click();
 holdStart=true;
 const launch=$("btnRunCapsule").click();
 assert.equal($("stopAllBtn").hidden,false);
 const running={...step,task_id:"in-flight",window_id:94,status:"acting",terminal:false,can_resume:false};
 st.current_task=running;
 await window.refresh();
 assert.equal($("taskCancel").hidden,false);
 assert.equal($("taskCancel").disabled,false);
 await $("taskCancel").click();
 assert.deepEqual(requests.at(-1),{url:"/api/tasks/in-flight/cancel",body:{revision:1}});
 releasePost({ok:true,json:async()=>running});
 await launch;
 assert.equal($("taskStatus").textContent,"已取消");
 assert.equal($("btnRunCapsule").disabled,false);
 assert.equal($("stopAllBtn").hidden,true);
 // A global stop remains available even before we learn the accepted task ID.
 st.current_task=null;
 const other=$("btnRunCapsule").click();
 assert.equal($("stopAllBtn").hidden,false);
 await $("stopAllBtn").click();
 assert.deepEqual(requests.at(-1),{url:"/api/action",body:{action:"stop_all"}});
 releasePost({ok:true,json:async()=>running});
 await other;
 assert.equal($("taskPanel").hidden,true);
 assert.equal($("btnRunCapsule").disabled,false);
 $("selProviderPreset").value="openai";
 $("inpRemoteUrl").value="https://other.invalid";
 $("inpRemoteModel").value="fixture";
 $("inpPrimaryValue").value="";
 await $("btnSaveConfig").click();
 assert.match($("configFeedback").textContent,/密钥/);
}
run().catch(e=>{console.error(e);process.exitCode=1;});
"""
