/* One menu bar task at a time. Progress belongs to the server, pointer grants to one POST. */
window.mountTaskPanel = function mountTaskPanel({ $, api, t, onActivity = () => {}, onConflict = () => {} }) {
  let mode = "background";
  let task = null;
  let action = "";
  let version = 0;
  let commandId = 0;
  let timer;
  let error = "";
  let pollError = "";
  let mouseGranted = false;
  let windowWarning = "";
  let listening = false;

  const target = $("selTargetWindow");
  const pointer = $("taskPointer");
  const budget = $("taskBudget");
  const active = () => Boolean(task && !task.terminal);
  const canPause = () => active() && !task.voice;
  const canCancel = () => active() || task?.status === "paused";
  const canResume = () => task?.terminal && !task.voice && task.status === "paused" && task.can_resume &&
    !task.pending && task.turns < task.max_turns;
  const labels = {
    queued: "task_queued", listening: "task_listening", transcribing: "task_listening",
    observing: "task_observing", planning: "task_planning", checking: "task_checking",
    acting: "task_executing", executing: "task_executing", waiting: "task_waiting",
    verifying: "task_verifying", paused: "task_paused", cancelled: "task_cancelled",
    blocked: "task_blocked", filtered: "task_filtered", budget_exhausted: "task_exhausted",
    failed: "task_failed", completed: "task_completed",
  };

  // Suppress only stock stage messages. A planner's clarification must remain intact.
  const stageNotes = new Set([
    "Paused by user", "Stopped by user", "Verified the result in the selected window",
    "Listening for one command", "Reading the selected window", "Choosing the next step",
    "Checking the action for risk", "Checking the result against the goal",
    "Waiting for the window to change", "Viewport changed", "Screen changed; checking the remaining goal",
    "Planning cancelled", "Planning budget exhausted; goal not verified", "Background speech ignored.",
  ]);
  const screenCheck = /^Goal verification p=\d+(?:\.\d+)? after \w+(?: \| Preview (\d{4}-(?:0[1-9]|1[0-2])))?$/;
  const hints = new Map([
    ["task_changed", [
      "Window content or geometry changed during the decision; reobserve before acting",
      "Target window changed while capturing.", "Target window changed during identification.",
      "Control changed, disappeared or is not unique", "window_changed", "target_changed",
    ]],
    ["task_no_change", [
      "No visible change after input; paused without repeating it",
      "This control was already used; check the result before repeating input",
      "Already inspected this viewport; no further progress", "scroll_no_progress",
    ]],
    ["task_scroll_end", ["scroll_boundary"]],
    ["task_screen_permission", [
      "Screen Recording permission unavailable; grant access and restart APUS Reflex Dive",
      "Screen Recording permission unavailable",
    ]],
    ["task_permissions", [
      "Access denied; check window policy and macOS permissions", "Window access denied.", "permission_denied",
    ]],
    ["task_show_window", [
      "Close the overlapping window or select a visible target", "target_occluded",
      "foreground_required", "scroll_target_obscured",
    ]],
    ["task_window_closed", ["Selected window is no longer available", "Window identity changed", "window_not_visible"]],
    ["task_pointer_needed", [
      "No accessible control; use read-only Point or explicitly authorize foreground input",
      "scroll_requires_mouse_permission",
    ]],
    ["task_unverified", [
      "Completion proposed but the result could not be verified",
      "Input dispatched, but the expected result was not verified", "scroll_unconfirmed",
    ]],
    ["task_retry_voice", [
      "Please repeat the complete instruction with one clear target.", "Please repeat the complete instruction.",
      "Speech confidence was invalid. Please repeat the command.", "Please specify an action or ask to point to a target.",
    ]],
  ].flatMap(([key, messages]) => messages.map(message => [message, key])));

  function taskNotes(note, evidence) {
    if (!note || note === evidence || stageNotes.has(note) || screenCheck.test(note)) return "";
    if (/^Executing one (click|scroll|type)$/.test(note)) return "";
    if (/^\w+Error: (?:could not verify the next step\. Check window, permissions and service\.|check window, permissions and service)$/.test(note)) {
      return t("task_check_service");
    }
    const reason = /^Action stopped \(([a-z_]+)\); check the selected window$/.exec(note)?.[1] || note;
    return hints.has(reason) ? t(hints.get(reason)) : note;
  }

  function taskEvidence(evidence, verified) {
    if (!evidence) return "";
    if (evidence === "Observed a new viewport") return t("task_scrolled");
    const check = screenCheck.exec(evidence);
    if (!check) return t("task_evidence", evidence);
    // A score, even a high one, never decides whether the requested action succeeded.
    if (!verified) return "";
    const preview = check[1] ? t("task_preview") + " " + check[1] : "";
    return [t("task_screen_checked"), preview].filter(Boolean).join(" · ");
  }

  function render() {
    const busy = Boolean(action) || active();
    onActivity(busy);
    $("taskBudgetRow").hidden = busy || mode === "point";
    $("taskPointerRow").hidden = busy || mode !== "drive";
    $("taskPointerHint").hidden = busy || mode !== "drive" || pointer.value === "off";
    $("btnVoiceToggle").hidden = mode === "point";
    $("btnVoiceToggle").dataset.listening = String(task?.status === "listening");
    const voiceLabel = t(listening ? "task_listener_active" : "task_speak");
    $("btnVoiceToggle").title = voiceLabel;
    $("btnVoiceToggle").setAttribute("aria-label", voiceLabel);
    $("btnRunCapsule").textContent = t(mode === "point" ? "mode_point" : "task_run");
    for (const el of [budget, target, $("btnRunCapsule"), $("btnVoiceToggle"), $("quickInput")]) {
      el.disabled = busy;
    }
    $("btnVoiceToggle").disabled = busy || listening;
    $("btnRunCapsule").disabled = busy || (listening && mode !== "point");
    $("taskListenerHint").hidden = !listening || mode === "point";
    pointer.disabled = busy || listening || !target.value;
    $("modeSwitch").disabled = busy;
    $("modeSwitch").setAttribute("aria-label", t("task_mode"));
    const message = error || pollError || (windowWarning && t(windowWarning));
    $("taskError").textContent = message;
    $("taskError").hidden = !message;
    $("taskPanel").hidden = !task && !action;
    $("taskPause").hidden = !canPause();
    $("taskCancel").hidden = !canCancel();
    $("taskCancel").textContent = t(task?.voice ? "task_stop" : "task_cancel");
    $("taskResume").hidden = !canResume();
    for (const el of [$("taskPause"), $("taskCancel"), $("taskResume")]) {
      el.disabled = el.hidden || Boolean(action) || (el === $("taskResume") && listening);
    }
    const pendingLabel = { start: "task_starting", pause: "task_pausing",
      resume: "task_resuming", cancel: "task_cancelling" };
    const label = labels[task?.status] || (task?.terminal ? "task_failed" : "task_running");
    const verified = task?.status === "completed" && task.completed === true && task.terminal && !task.pending;
    const status = label === "task_completed" && !verified ? "task_unverified" : label;
    const text = t(pendingLabel[action] || status);
    if ($("taskStatus").textContent !== text) $("taskStatus").textContent = text;
    $("taskPanel").dataset.state = action || active() ? "running" : verified ? "done" : "stopped";
    $("taskDetails").hidden = !task;
    if (!task) return;
    const seconds = Math.floor(task.elapsed_ms / 1000);
    const canLeave = task.mode === "background" && seconds >= 15;
    const usingMouse = task.mode === "drive" && mouseGranted;
    $("taskNotice").hidden = !active() || (!usingMouse && !canLeave);
    $("taskNotice").textContent = t(usingMouse ? "task_mouse_active" : "task_wait_background");
    $("taskProgress").textContent = t("task_progress", task.turns, task.max_turns, seconds);
    const win = Array.from(target.options).find(o => o.value === String(task.window_id));
    const taskMode = task.mode === "drive" ? t("mode_drive") : t("mode_background");
    const name = win?.textContent || (task.window_id ? "#" + task.window_id : "");
    const previous = task.terminal && (mode !== task.mode || target.value !== String(task.window_id) ||
      budget.value !== String(task.max_turns));
    $("taskTarget").textContent = [previous ? t("task_recent") : taskMode, name].filter(Boolean).join(" · ");
    $("taskTarget").title = [taskMode, name].filter(Boolean).join(" · ");
    const notes = taskNotes(task.notes, task.evidence);
    $("taskNotes").textContent = notes;
    $("taskEvidence").textContent = taskEvidence(task.evidence, verified);
    const pending = t(task.terminal ? "task_unverified" : "task_verifying");
    $("taskPending").hidden = !task.pending || pending === text || pending === notes || notes === t("task_no_change");
    $("taskPending").textContent = pending;
  }

  function targetChanged(warning = "") {
    pointer.value = "off";
    error = "";
    windowWarning = warning;
    render();
  }

  function setListening(enabled) {
    if (listening === enabled) return;
    listening = enabled;
    pointer.value = "off";
    render();
  }

  function setMode(next) {
    if (next !== mode) {
      mode = next;
      targetChanged();
    } else {
      render();
    }
    target.options[0].textContent = t("window_label");
    if (!target.value) target.title = target.options[0].textContent;
  }

  function validTarget() {
    const id = Number(target.value);
    return Number.isSafeInteger(id) && id > 0 &&
      Array.from(target.options).some(o => o.value === target.value);
  }

  function requireTarget() {
    if (validTarget()) return target.value;
    targetChanged(windowWarning || "task_choose_window");
    target.focus();
    return "";
  }

  function consumeGrant(drive) {
    const choice = pointer.value;
    pointer.value = "off";
    return {
      allow_mouse: drive && (choice === "fallback" || choice === "foreground"),
      foreground: drive && choice === "foreground",
    };
  }

  function schedule() {
    window.clearTimeout(timer);
    if (active() && !action) timer = window.setTimeout(poll, 850);
  }

  function forgetTask() {
    task = null;
    pointer.value = "off";
    mouseGranted = false;
    version++;
  }

  function accept(next) {
    if (!next?.task_id || typeof next.terminal !== "boolean" ||
        !Number.isInteger(next.revision) || !Number.isInteger(next.turns)) {
      throw new Error(next?.error || t("task_invalid"));
    }
    if (next.task_id === task?.task_id) {
      if (next.revision < task.revision) return;
      if (next.revision === task.revision && (
        (task.terminal && !next.terminal) || next.turns < task.turns || next.elapsed_ms < task.elapsed_ms
      )) return;
    }
    // A second controller may have resumed and paused the same task since our last poll.
    if (next.task_id !== task?.task_id || next.revision !== task.revision || next.terminal !== task.terminal) {
      pointer.value = "off";
      if (!action) mouseGranted = false;
      version++;
    }
    if (typeof next.allow_mouse === "boolean") mouseGranted = next.allow_mouse;
    task = next;
    pollError = "";
  }

  function restore(snapshot, requestedVersion) {
    if (requestedVersion !== version) return;
    if (action) {
      // The backend may already be acting while the POST response is delayed.
      const started = action === "start" && snapshot?.task_id && !snapshot.terminal &&
        snapshot.window_id === Number(target.value) && snapshot.mode === mode;
      const advanced = task && snapshot?.task_id === task.task_id && snapshot.revision > task.revision;
      if (!started && !advanced) return;
      commandId++;
      action = "";
      version++;
    }
    if (!snapshot) {
      if (snapshot === null && task?.terminal) {
        forgetTask();
        error = pollError = "";
        render();
      }
      return;
    }
    const changed = snapshot.task_id !== task?.task_id ||
      (!snapshot.terminal && snapshot.revision > task.revision);
    accept(snapshot);
    render();
    schedule();
    return changed && (active() || canResume());
  }

  async function poll() {
    if (!active() || action) return;
    const requestedVersion = version;
    try {
      const snapshot = await api("/api/tasks/" + encodeURIComponent(task.task_id));
      if (requestedVersion !== version) return;
      accept(snapshot);
    } catch (err) {
      if (requestedVersion !== version) return;
      if (err.status === 404) forgetTask();
      pollError = t("task_refresh_error", err.message);
    }
    render();
    schedule();
  }

  function stoppedAll() {
    // Invalidate pending replies. Only a subsequent server snapshot can confirm the terminal state.
    commandId++;
    version++;
    action = "";
    pointer.value = "off";
    render();
    schedule();
  }

  async function post(command, path, body) {
    const id = ++commandId;
    version++;
    action = command;
    if (command === "start" || command === "resume") mouseGranted = body.allow_mouse;
    error = pollError = windowWarning = "";
    let conflict = false;
    window.clearTimeout(timer);
    render();
    try {
      const snapshot = await api(path, { method: "POST", body });
      if (id === commandId) accept(snapshot);
    } catch (err) {
      if (id !== commandId) return;
      if (err.status === 404) forgetTask();
      const timeout = err.name === "TimeoutError" || err.name === "AbortError";
      conflict = err.status === 409 || timeout;
      error = timeout ? t("task_control_timeout") : conflict ? t("task_conflict") : err.message;
    } finally {
      if (id === commandId) {
        version++;
        action = "";
        render();
        schedule();
        if (conflict) onConflict();
      }
    }
  }

  async function start({ goal, voice = false }) {
    if (action || active() || mode === "point" || listening || !requireTarget()) return;
    task = null;
    return post("start", "/api/tasks", {
      ...(voice ? { voice: true } : { goal }),
      window_id: Number(target.value), mode, max_turns: budget.value === "16" ? 16 : 4,
      force_planner: mode === "drive", ...consumeGrant(mode === "drive"),
    });
  }

  async function control(command) {
    const allowed = { pause: canPause, cancel: canCancel, resume: canResume };
    if (action || !allowed[command]() || (command === "resume" && listening)) return;
    const body = { revision: task.revision };
    if (command === "resume") {
      if (mode !== task.mode || !validTarget() || Number(target.value) !== task.window_id) {
        targetChanged("task_resume_window");
        target.focus();
        return;
      }
      Object.assign(body, consumeGrant(mode === "drive"));
    }
    return post(command, "/api/tasks/" + encodeURIComponent(task.task_id) + "/" + command, body);
  }

  $("taskPause").addEventListener("click", () => control("pause"));
  $("taskResume").addEventListener("click", () => control("resume"));
  $("taskCancel").addEventListener("click", () => control("cancel"));
  budget.addEventListener("change", render);
  pointer.addEventListener("change", render);
  pointer.value = "off";
  return { start, restore, stoppedAll, setMode, targetChanged, requireTarget, setListening, get version() { return version; },
    get bound() { return Boolean(action || active() || (task?.status === "paused" && task.can_resume)); } };
};
