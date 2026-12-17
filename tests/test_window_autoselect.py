"""Use the actual menu controller with a simulated native opening, never the user's windows."""

import shutil
import subprocess

import pytest
from test_task_ui_assets import MENU_SETUP, STATIC


@pytest.mark.skipif(not shutil.which("node"), reason="Node is required for JS menu checks")
def test_native_target_hint_is_a_single_use_selection_and_never_an_input_grant():
    subprocess.run(["node"], input=MENU_SETUP + AUTO_JS, cwd=STATIC, text=True, check=True, timeout=10)


AUTO_JS = r"""
let owners={"94":22,"95":22};
st.current_task=null;
let posts=0;
global.fetch = async(url,opts)=>{
 if(opts.method==="POST") posts++;
 const data=url.startsWith("/api/status")?st:url==="/api/windows"?{windows,auto_owners:owners}:{recipes:[]};
 return {ok:true,json:async()=>data};
};
global.navigator ||= {language:"zh"};
require("./task-panel.js");
require("./app.js");
const wait=()=>new Promise(resolve=>setImmediate(resolve));
const sel=$("selTargetWindow");
async function run(){
 await wait();
 assert.equal(sel.value,""); // no guess from the list
 assert.equal(typeof window.reflexDiveDidOpen,"function");
 await window.reflexDiveDidOpen(95,22);
 assert.equal(sel.value,"95"); // same application, second window
 assert.match(sel.title,/自动.*file B/);
 $("taskPointer").value="foreground";
 await window.reflexDiveDidOpen(94,22);
 assert.equal(sel.value,"94"); assert.equal($("taskPointer").value,"off");
 sel.value="95"; sel.change({target:sel});
 await window.reflexDiveDidOpen(94,22);
 assert.equal(sel.value,"95"); // manual pin
 sel.value=""; sel.change({target:sel}); await wait();
 assert.equal(sel.value,"94"); // explicitly return to automatic
 windows=windows.filter(w=>w.window_id!==94); await window.refresh();
 assert.equal(sel.value,"");
 windows.push({window_id:94,title:"other",app_name:"Mail"}); owners["94"]=23;
 await window.refresh(); assert.equal(sel.value,"");
 await window.reflexDiveDidOpen(94,22); assert.equal(sel.value,""); // stale process
 await window.reflexDiveDidOpen(94,23); assert.equal(sel.value,"94");
 owners["94"]=undefined; await window.refresh(); assert.equal(sel.value,""); // now private
 await window.reflexDiveDidOpen(0,0); assert.equal(sel.value,"");
 await window.reflexDiveDidOpen(95,22); assert.equal(sel.value,"95");
 st.current_task={...step}; await window.refresh();
 owners["94"]=23;
 await window.reflexDiveDidOpen(94,23); assert.equal(sel.value,"95");
 assert.equal(posts,0);
}
run().catch(e=>{console.error(e);process.exitCode=1;});
"""
