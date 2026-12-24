/* APUS-Reflex-Dive — Calm Apple Checklist-First Controller with Full 4-Language i18n (ZH/EN/JA/KO) */
(() => {
  const params = new URLSearchParams(window.location.search);
  const TOKEN = params.get("token") || "";

  let state = null;
  let execMode = "background"; // "point" | "background" | "drive"
  let selectedWindow = "";
  let communityRecipes = [];
  let recommendedMlx = "mlx-community/Qwen2.5-VL-7B-Instruct-4bit";
  let currentLang = "zh";
  let tourIndex = -1;
  let tourOpened = false;

  const $ = (id) => document.getElementById(id);

  /* Complete 4-Language Dictionary: Simplified Chinese, English, Japanese, Korean */
  const I18N = {
    zh: {
      htmlLang: "zh-CN",
      skip_to_input: "跳到指令栏",
      status_ready: "等待指令",
      status_offline: "未连接模型",
      status_disconnected: "服务离线",
      status_running: (n) => `${n} 项生效中`,
      input_placeholder: "告诉 APUS Reflex Dive 做什么...",
      mode_point: "指路",
      mode_background: "后台",
      mode_drive: "接管",
      cap_point: "只画光圈指路，绝不点击任何按钮。",
      cap_background: "后台操作不移动指针。提交、付款和删除请手动完成。",
      cap_drive: "接管会分步执行。提交、付款和删除请手动完成。",
      task_stop: "停止",
      task_conflict: "任务状态已变化。请核对最新进度后再操作。",
      task_listener_active: "持续监听已开启，请先在场景列表中停止监听。",
      task_window_closed: "目标窗口已不可见，请重新选择。",
      task_windows_error: "无法读取窗口列表，恢复连接后请重新选择。",
      window_label: "选择目标窗口",
      window_auto: "自动",
      window_follow: "自动选择当前窗口",
      task_mode: "执行模式",
      task_mouse_active: "已授权前台指针，请将目标窗口保持在前台。",
      task_wait_background: "可收起面板，任务会在后台继续。",
      task_blocked: "已拦截",
      task_budget: "最多执行轮数",
      task_cancel: "取消",
      task_cancelled: "已取消",
      task_cancelling: "正在取消…",
      task_choose_window: "请先选择一个可见的目标窗口。",
      task_completed: "已完成",
      task_recent: "最近任务",
      task_screen_checked: "画面已复核",
      task_preview: "预览",
      task_scrolled: "已滚动到新位置",
      task_changed: "窗口内容或位置变了。等画面稳定后再试。",
      task_no_change: "操作后画面没有变化。请先核对结果，避免重复操作。",
      task_scroll_end: "已到滚动边界。请换个方向或核对目标位置。",
      task_screen_permission: "当前进程未获得 macOS 录屏权限。若系统设置中已打开（如重装或临时签名重编后），请先在「录屏与系统录音」选中 APUS Reflex Dive 点「-」移除再重新开启，然后完全退出并重开应用。",
      task_permissions: "请检查窗口访问策略及 macOS 的录屏和辅助功能权限。",
      task_show_window: "请将目标窗口移到前台，确保没有遮挡。",
      task_pointer_needed: "后台无法操作这个控件。请手动操作，或在「接管」中授权前台指针。",
      task_retry_voice: "请重新说出完整指令，说明操作和目标。",
      task_check_service: "请检查目标窗口、系统权限和模型连接后再试。",
      task_checking: "正在检查操作风险",
      task_waiting: "等待窗口变化",
      task_executing: "正在操作",
      task_exhausted: "已达轮数上限",
      task_failed: "任务失败",
      task_fallback: "按需使用前台指针",
      task_filtered: "未执行指令",
      task_foreground: "始终使用前台指针",
      task_hint: "请将目标窗口置于前台。恢复时需重新授权。",
      task_invalid: "未收到有效任务状态，请检查服务连接。",
      task_listening: "正在识别语音",
      task_long: "最多 16 轮",
      task_observing: "正在观察",
      task_off: "禁用",
      task_pause: "暂停",
      task_paused: "已暂停",
      task_pausing: "正在暂停…",
      task_planning: "正在规划",
      task_pointer: "本次运行的前台指针权限",
      task_queued: "等待执行",
      task_resume: "继续",
      task_resume_window: "请选中原任务的窗口和执行模式后继续。",
      task_resuming: "正在恢复…",
      task_run: "执行",
      task_running: "运行中",
      task_short: "最多 4 轮",
      task_speak: "说一次指令",
      task_starting: "正在启动任务…",
      task_unverified: "结果未确认，请先核对窗口。",
      task_verifying: "正在验证结果",
      task_progress: (turns, max, seconds) => `${turns}/${max} 轮 · ${seconds} 秒`,
      task_evidence: (detail) => `验证依据 · ${detail}`,
      task_refresh_error: (detail) => `无法刷新任务状态 · ${detail}`,
      eyebrow_now: "此刻 · 勾选即生效",
      btn_custom: "+ 自定义",
      now_idle: "勾选需要后台守护的场景",
      now_running: (n) => `正在后台守护 · ${n} 项`,
      btn_stop_all: "全部停止",
      custom_watch_ph: "盯什么变化？（如：价格低于 999 / 构建完成）",
      btn_start_custom: "打钩开盯",
      tag_active: "生效中",
      tag_custom: "自定义",
      tag_clipped: "已收纳",
      sc_restock: "盯补货 / 抢票，有货瞬间提醒",
      tag_watch_restock: "盯补货",
      sc_build: "盯构建 / 下载 / 排队完成播报",
      tag_watch_build: "盯完成",
      sc_sweep: "自动跳过广告与弹窗（严防扣费）",
      tag_sweep: "清弹窗",
      sc_catch: "会议 / 网课换 PPT 自动截图记笔记",
      tag_catch: "记笔记",
      sc_voice: "离线语音持续监听",
      tag_voice: "语音",
      sc_guard: "投屏防社死 & 忘挂附件安全预警",
      tag_pro_guard: "防社死",
      sc_clip: "看一眼收纳日程、账单与快递单号",
      tag_pro_clip: "收纳",
      btn_back: "返回",
      settings_title: "设置",
      hero_tagline: "Reflex-First · 零抢焦点 macOS 视觉第六感",
      cfg_custom: "自定义 API · 自动协议",
      cfg_backend_auto: "自动 · 远程优先",
      cfg_mlx_mode: "MLX 模式",
      cfg_mlx_auto: "自动 · 优先 HTTP",
      cfg_mlx_http: "HTTP 服务",
      cfg_inprocess: "进程内运行",
      cfg_api_key: "API 密钥",
      cfg_planner_api: "自定义 API · OpenAI 兼容",
      cfg_model_ph: "服务上的模型名称",
      cfg_clear: "清除",
      cfg_undo: "撤销",
      cfg_removed: "保存后移除旧密钥",
      cfg_remote_hint: "填入决策服务的 URL 和模型名称。",
      cfg_auto_hint: "自动选择决策服务，以下配置用于远程调用。",
      cfg_local_hint: "MLX 直接在本机运行，无需 API 地址。",
      cfg_planner_hint: "规划器单独配置，密钥与决策服务分开保存。",
      cfg_auto_plan: "如需填写 URL，请选择「自定义 API」。",
      cfg_local_plan: "使用本机模型规划。",
      cfg_cli_hint: "使用本机 CLI，无需填写 API 地址。",
      cfg_unsaved: "尚未保存",
      cfg_saving: "正在保存…",
      cfg_invalid_url: "请输入有效的 HTTP(S) 地址，不含账号、参数或片段。",
      cfg_missing_model: "请填写模型名称。",
      cfg_replace_key: "服务地址已变，请输入该地址的密钥，或选择清除。",
      cfg_cli_auth: "本机 CLI · 仅检查可执行文件，登录状态未验证。",
      cfg_cli_unavailable: "未检测到可执行文件，请安装或切换 CLI。",
      cfg_cli_preferred: "自动首选",
      cfg_cli_active: "已激活",
      cfg_cli_available: "可用",
      cfg_cli_missing: "未检测到",
      cfg_cli_unknown: "检测中",
      cfg_cli_pending: "待保存",
      cfg_cli_no_match: "本机尚未检测到可执行的 CLI。",
      cfg_cli_inactive: "已配置，未启用",
      pick_title: "决策模型",
      pick_sub: "任何本机或云端模型都可用，密钥仅保存在你的 Mac 本地。",
      prov_mlx: "本地 MLX",
      prov_ollama: "本地 Ollama",
      hint_mlx: "通过 HTTP 连接 MLX 服务，可切换至进程内运行。",
      hint_apus: "直连 APUS-Reflex 毫秒级多模态决策端点。",
      hint_typesafe: "接入 TypeSafe AI Jev 即时视觉决策接口。",
      hint_google: "接入 Google Gemini Decisions API。",
      hint_openai: "接入 OpenAI Decisions 接口。",
      hint_openrouter: "通过 OpenRouter 路由至视觉决策模型。",
      hint_ollama: "连接 Ollama 服务，可修改地址。",
      ph_key_saved: "已保存，留空保留",
      ph_key_apus: "API Key（本地隧道可留空）",
      ph_key_generic: "输入 API Key",
      btn_test_connect: "测试连接",
      cfg_testing: "正在测试…",
      msg_test_ok: (ms, model) => model ? `连接成功 · ${ms}ms (${model})` : `连接成功 · ${ms}ms`,
      msg_test_fail: "连接失败 · 请检查地址、密钥或服务",
      btn_save_connect: "保存并连接",
      btn_saved: "已保存",
      msg_connected: "已保存 · 决策服务在线",
      msg_saved: "已保存配置",
      disc_perms: "权限检查与离线语音",
      perm_ready: "已全部就绪",
      perm_checking: "检查中",
      perm_pending: (n) => `${n}/2 待开启`,
      perm_screen: "屏幕录制",
      perm_screen_hint: "开启后请完全退出并重开应用生效；若开关已开仍提示未授权（如覆盖安装或本地临时签名重编），请在系统设置点「-」移除旧项后重新添加，或执行 tccutil reset ScreenCapture ai.apus.reflexdive。",
      perm_ax: "辅助功能 (AX)",
      perm_ax_hint: "若系统设置中已开启「辅助功能」开关仍显示「去开启」（常见于覆盖安装或本地临时签名重编），请点「-」移除旧项后重新添加，或右键菜单栏图标选择「设置辅助功能授权…」（亦可运行 tccutil reset Accessibility ai.apus.reflexdive）。",
      perm_whisper: "离线语音 Whisper",
      perm_ok: "已开启",
      perm_open: "去开启",
      perm_opt: "按需安装",
      btn_install_voice: "一键安装",
      voice_installing: "安装中...",
      btn_retry: "重试",
      voice_need_install: "离线语音尚未安装，已为你打开「一键安装」入口",
      disc_guide: "使用指南与蒙版引导",
      disc_guide_meta: "3 步上手",
      guide_s1: "选择本机 MLX 或云端决策模型并点击「保存并连接」。",
      guide_s2: "在「权限检查」中开启屏幕录制与辅助功能；离线语音可按需一键安装。",
      guide_s3: "回到首页勾选需要的场景即可后台守护，付款或删档操作必触发红灯刹车。",
      guide_tip_chrome: "小贴士：盯后台 Chrome/Edge 网页变化时，请保持窗口留出一角不被全屏完全遮挡，避免浏览器自身休眠停帧。",
      btn_replay_tour: "重播蒙版引导",
      tour_skip: "跳过引导",
      tour_no_auto_show: "不再自动弹出引导",
      tour_preference_error: "无法保存引导偏好，请重试。",
      tour_prev: "上一步",
      tour_next: "下一步",
      tour_done: "开始使用",
      tour_1_title: "认识 APUS Reflex Dive",
      tour_1_desc: "右上角圆点实时显示大脑状态；可随时切换中/英/日/韩 4 国语言，点 ? 随时重看本引导。",
      tour_2_title: "一句话或语音直驱",
      tour_2_desc: "先选窗口，再输入目标或按麦克风说一次指令。持续监听可在下方场景列表开启。",
      tour_3_title: "三档安全执行模式",
      tour_3_desc: "指路只标出位置。后台不移动光标。接管可多轮执行，前台指针仅在当次授权后可用。",
      tour_4_title: "像清单一样勾选即生效",
      tour_4_desc: "点击圆圈打钩即可开启盯补货、清弹窗、PPT 自动记笔记等常驻场景，再点一下随时停止。",
      tour_4_tip: "小贴士：盯后台 Chrome 时请让窗口露出一角，避免浏览器遮挡休眠停帧。",
      tour_5_title: "自由切换本机或云端大脑",
      tour_5_desc: "支持 Apple Silicon 本机 MLX 离线推理、APUS Reflex、TypeSafe、Google/OpenAI 与 Ollama，密钥只存本机。",
      tour_6_title: "权限一键注册 & 按需安装语音",
      tour_6_desc: "点「去开启」自动向 macOS 注册隐私项；离线语音默认不占安装体积，需要时点「一键安装」即可。",
      tour_6_tip: "首次启动轻量极速，离线语音与模型均可随时在界面内手动安装。",
      disc_quota: "云端额度与订阅",
      quota_text: (rem, days) => `本月剩余 ${rem} 次 · ${days} 天后重置`,
      btn_activate: "激活",
      ref_label: "邀友各送 +2,000：",
      btn_copy: "复制",
      btn_copied: "已复制",
      btn_claim: "领取",
      btn_switch_mlx: "切本机 MLX",
      btn_switched_mlx: "已切 MLX",
      btn_upgrade: "升级 Pro",
      btn_portal: "账单发票",
      btn_update: "检查更新",
      disc_adv: "高级选项与社区 YAML",
      disc_adv_meta: "语言 · 安全 · 导入",
      lbl_language: "界面语言 (Language)",
      lbl_custom_url: "API URL",
      lbl_custom_model: "模型名称",
      lbl_safety: "安全刹车阈值",
      lbl_planner: "规划器",
      pl_auto: "自动选择",
      pl_none: "禁用规划器",
      lbl_yaml: "导入社区 YAML 场景包",
      btn_import_yaml: "+ 选择 .yaml",
      btn_bridge: "启动 :8787 网关",
      btn_bridge_stop: "停止 :8787",
      btn_install_cli: "安装 rdive",
      btn_installed: "已安装",
      btn_open_cfg: "打开配置",
      btn_open_notes: "打开笔记",
      msg_pointing: "正在画光圈指路...",
      msg_running: "正在执行...",
      msg_pointed: (l) => `已定位：${l}`,
      msg_not_found: "未找到匹配按钮",
      msg_braked: "已触发红灯安全刹车",
      msg_done: (q) => `已完成：${q}`,
      task_control_timeout: "未收到确认，请先核对任务状态，避免重复操作。",
      cfg_env_key_change: "环境变量中的密钥未指定服务地址。请同时设置这两个值，或移除该环境变量中的密钥。",
      msg_stopped_all: "已停止任务和后台守护",
      msg_clipping: "正在识别屏幕并收纳...",
      msg_clipped: (app, cat) => `已收纳至 ${app}（${cat}）`,
      msg_pro_only: "该场景为 Pro 专享，点右上角 ⚙ 即可激活",
      msg_yaml_imported: (t) => `已添加到首页清单：${t}`,
    },
    en: {
      htmlLang: "en",
      skip_to_input: "Skip to command bar",
      status_ready: "Ready",
      status_offline: "Offline",
      status_disconnected: "Offline",
      status_running: (n) => `${n} active`,
      input_placeholder: "Ask APUS Reflex Dive...",
      mode_point: "Point",
      mode_background: "Background",
      mode_drive: "Drive",
      cap_point: "Draws a visual halo only. Never clicks.",
      cap_background: "Background keeps the pointer still. Submit, pay or delete manually.",
      cap_drive: "Drive plans each step. Submit, pay or delete manually.",
      task_stop: "Stop",
      task_conflict: "Task state changed. Check the latest progress before continuing.",
      task_listener_active: "Stop continuous listening in the scene list first.",
      task_window_closed: "The target is no longer visible. Choose a window again.",
      task_windows_error: "Window list unavailable. Choose a window after reconnecting.",
      window_label: "Target window",
      window_auto: "Auto",
      window_follow: "Use the active window",
      task_mode: "Execution mode",
      task_mouse_active: "Pointer access granted. Keep the target window in front.",
      task_wait_background: "You can close this panel. The task will continue in the background.",
      task_blocked: "Blocked",
      task_budget: "Turn limit",
      task_cancel: "Cancel",
      task_cancelled: "Cancelled",
      task_cancelling: "Cancelling…",
      task_choose_window: "Choose a visible window first.",
      task_completed: "Completed",
      task_recent: "Last task",
      task_screen_checked: "Screen checked",
      task_preview: "Preview",
      task_scrolled: "Scroll position changed",
      task_changed: "The window changed. Try again once the screen settles.",
      task_no_change: "The screen did not change. Check the result before trying again.",
      task_scroll_end: "No further scrolling in this direction. Check the target or reverse direction.",
      task_screen_permission: "Screen Recording permission is inactive for this running build. If already enabled in System Settings (e.g. after reinstalling or rebuilding an ad-hoc app), remove APUS Reflex Dive with '-' and re-add it, then fully quit and reopen the app.",
      task_permissions: "Check window access rules and macOS Screen Recording and Accessibility permissions.",
      task_show_window: "Bring the target window to the front and keep it visible.",
      task_pointer_needed: "This control needs a pointer. Use it manually or grant pointer access in Drive.",
      task_retry_voice: "Repeat the full command with one action and a clear target.",
      task_check_service: "Check the window, permissions and model connection, then retry.",
      task_checking: "Checking risk",
      task_waiting: "Waiting for the window",
      task_executing: "Acting",
      task_exhausted: "Turn limit reached",
      task_failed: "Task failed",
      task_fallback: "Use when needed",
      task_filtered: "Command skipped",
      task_foreground: "Always foreground",
      task_hint: "Keep the window in front. Grant access again when resuming.",
      task_invalid: "No valid task status. Check the connection.",
      task_listening: "Listening",
      task_long: "16 turns max",
      task_observing: "Observing",
      task_off: "Off",
      task_pause: "Pause",
      task_paused: "Paused",
      task_pausing: "Pausing…",
      task_planning: "Planning",
      task_pointer: "Pointer for this run",
      task_queued: "Queued",
      task_resume: "Resume",
      task_resume_window: "Select the original window and mode to resume.",
      task_resuming: "Resuming…",
      task_run: "Run",
      task_running: "Running",
      task_short: "4 turns max",
      task_speak: "Speak one command",
      task_starting: "Starting task…",
      task_unverified: "Result unverified. Check the window.",
      task_verifying: "Checking result",
      task_progress: (turns, max, seconds) => `${turns}/${max} turns · ${seconds}s`,
      task_evidence: (detail) => `Evidence · ${detail}`,
      task_refresh_error: (detail) => `Task update failed · ${detail}`,
      eyebrow_now: "Now · Check to Activate",
      btn_custom: "+ Custom",
      now_idle: "Check scenes to guard in background",
      now_running: (n) => `Guarding in background · ${n}`,
      btn_stop_all: "Stop All",
      custom_watch_ph: "What change to watch? (e.g. In Stock / Passed)",
      btn_start_custom: "Watch",
      tag_active: "Active",
      tag_custom: "Custom",
      tag_clipped: "Clipped",
      sc_restock: "Watch restocks & tickets",
      tag_watch_restock: "Restock",
      sc_build: "Watch builds & downloads finish",
      tag_watch_build: "Build",
      sc_sweep: "Auto-skip ads & pop-ups",
      tag_sweep: "Sweep",
      sc_catch: "Auto-capture meeting slides",
      tag_catch: "Slides",
      sc_voice: "Continuous offline voice control",
      tag_voice: "Voice",
      sc_guard: "Screen-share & attachment guard",
      tag_pro_guard: "Guard",
      sc_clip: "Visual quick-clip bills & dates",
      tag_pro_clip: "Clip",
      btn_back: "Back",
      settings_title: "Settings",
      hero_tagline: "Reflex-First · Zero-Focus-Steal Sixth Sense",
      cfg_custom: "Custom API · Auto protocol",
      cfg_backend_auto: "Auto · Remote first",
      cfg_mlx_mode: "MLX mode",
      cfg_mlx_auto: "Auto · HTTP first",
      cfg_mlx_http: "HTTP server",
      cfg_inprocess: "In process",
      cfg_api_key: "API key",
      cfg_planner_api: "Custom · OpenAI compatible",
      cfg_model_ph: "Model ID",
      cfg_clear: "Clear",
      cfg_undo: "Undo",
      cfg_removed: "Removed on save",
      cfg_remote_hint: "Enter the decision service URL and model ID.",
      cfg_auto_hint: "Automatic selection uses these settings for remote calls.",
      cfg_local_hint: "MLX runs on this Mac without a server URL.",
      cfg_planner_hint: "The planner has its own API key.",
      cfg_auto_plan: "Select Custom to enter an API URL.",
      cfg_local_plan: "Plan with a local model.",
      cfg_cli_hint: "Local CLI · No API URL needed.",
      cfg_unsaved: "Unsaved changes",
      cfg_saving: "Saving…",
      cfg_invalid_url: "Use an HTTP(S) URL without credentials, query or fragment.",
      cfg_missing_model: "Enter a model ID.",
      cfg_replace_key: "The service address changed. Enter its API key or choose Clear.",
      cfg_cli_auth: "Local CLIs · Executables detected. Sign-in unverified.",
      cfg_cli_unavailable: "Executable not found. Install it or switch CLIs.",
      cfg_cli_preferred: "Auto pick",
      cfg_cli_active: "Selected",
      cfg_cli_available: "Available",
      cfg_cli_missing: "Not found",
      cfg_cli_unknown: "Checking",
      cfg_cli_pending: "Unsaved",
      cfg_cli_no_match: "No local CLI executable detected.",
      cfg_cli_inactive: "Set, inactive",
      pick_title: "Decision",
      pick_sub: "Any local or cloud model works. Keys stay strictly on this Mac.",
      prov_mlx: "Local MLX",
      prov_ollama: "Local Ollama",
      hint_mlx: "Use MLX over HTTP or run it in process.",
      hint_apus: "Direct sub-second APUS-Reflex multimodal endpoint.",
      hint_typesafe: "TypeSafe AI Jev instant decision endpoint.",
      hint_google: "Google Gemini Decisions API endpoint.",
      hint_openai: "OpenAI Decisions API endpoint.",
      hint_openrouter: "Route decision calls via OpenRouter.",
      hint_ollama: "Connect to an Ollama server.",
      ph_key_saved: "Saved · Leave blank to keep",
      ph_key_apus: "API Key (optional for local tunnel)",
      ph_key_generic: "Enter API Key",
      btn_test_connect: "Test",
      cfg_testing: "Testing…",
      msg_test_ok: (ms, model) => model ? `Connected · ${ms}ms (${model})` : `Connected · ${ms}ms`,
      msg_test_fail: "Connection failed · Check URL, key, or service",
      btn_save_connect: "Save & Connect",
      btn_saved: "Saved",
      msg_connected: "Saved · Decision service online",
      msg_saved: "Configuration saved",
      disc_perms: "Permissions & Voice",
      perm_ready: "All ready",
      perm_checking: "Checking",
      perm_pending: (n) => `${n}/2 needed`,
      perm_screen: "Screen Recording",
      perm_screen_hint: "Fully quit and reopen the app after granting access. If the switch is already on after reinstalling or rebuilding an ad-hoc build, remove the old entry with '-' and re-add it (or run tccutil reset ScreenCapture ai.apus.reflexdive).",
      perm_ax: "Accessibility (AX)",
      perm_ax_hint: "If Accessibility is already toggled on but still shows Grant (common after reinstalling or rebuilding an ad-hoc build), remove the stale entry with '-' and re-add this build, or right-click the menu bar icon -> Set Up Accessibility… (or run tccutil reset Accessibility ai.apus.reflexdive).",
      perm_whisper: "Offline Whisper Voice",
      perm_ok: "Granted",
      perm_open: "Grant",
      perm_opt: "On-demand",
      btn_install_voice: "Install Voice",
      voice_installing: "Installing...",
      btn_retry: "Retry",
      voice_need_install: "Offline voice is not installed yet — tap Install Voice in Settings.",
      disc_guide: "Quick Guide & Tour",
      disc_guide_meta: "3 steps",
      guide_s1: "Pick Local MLX or a cloud decision endpoint and click Save & Connect.",
      guide_s2: "Grant Screen Recording & Accessibility; install Offline Voice on demand anytime.",
      guide_s3: "Return Home and check any scene to activate — payment & delete actions always trigger Red-Light Brake.",
      guide_tip_chrome: "Tip: When watching background Chrome/Edge tabs, keep a small edge unoccluded so macOS doesn't freeze browser repaints.",
      btn_replay_tour: "Replay Tour",
      tour_skip: "Skip",
      tour_no_auto_show: "Don’t show the tour automatically",
      tour_preference_error: "Couldn’t save this preference. Try again.",
      tour_prev: "Back",
      tour_next: "Next",
      tour_done: "Get Started",
      tour_1_title: "Welcome to APUS Reflex Dive",
      tour_1_desc: "Monitor live brain health, switch between 4 languages anytime, or tap ? to replay this spotlight guide.",
      tour_2_title: "Type or Speak Any Command",
      tour_2_desc: "Choose a window, then type or tap the mic for one command. Continuous listening is in the scene list.",
      tour_3_title: "Three Safe Execution Modes",
      tour_3_desc: "Point highlights a target. Background leaves the pointer still. Drive can use the pointer only with permission for this run.",
      tour_4_title: "Check Any Scene to Activate",
      tour_4_desc: "Tap any circle like Apple Reminders to guard restocks, dismiss pop-ups, or capture meeting slides — tap again to stop.",
      tour_4_tip: "Tip: Keep background Chrome windows partially visible so browser occlusion doesn't pause frames.",
      tour_5_title: "Pick Local MLX or Cloud Brain",
      tour_5_desc: "Run free on-device Apple Silicon MLX or connect APUS Reflex, TypeSafe, Google, OpenAI, or Ollama.",
      tour_6_title: "Permissions & On-Demand Voice",
      tour_6_desc: "Click Grant to register macOS privacy permissions automatically, and install Offline Whisper Voice only when you want it.",
      tour_6_tip: "Keeps initial app install super fast and lightweight.",
      disc_quota: "Cloud Quota & Plan",
      quota_text: (rem, days) => `${rem} left this month · resets in ${days}d`,
      btn_activate: "Activate",
      ref_label: "Invite friend (+2,000 each): ",
      btn_copy: "Copy",
      btn_copied: "Copied",
      btn_claim: "Claim",
      btn_switch_mlx: "Use Local MLX",
      btn_switched_mlx: "MLX Active",
      btn_upgrade: "Upgrade Pro",
      btn_portal: "Billing Portal",
      btn_update: "Check Updates",
      disc_adv: "Advanced & YAML",
      disc_adv_meta: "Lang · Safety · YAML",
      lbl_language: "Language",
      lbl_custom_url: "API URL",
      lbl_custom_model: "Model ID",
      lbl_safety: "Safety Brake Sensitivity",
      lbl_planner: "Planner",
      pl_auto: "Automatic",
      pl_none: "Disable planner",
      lbl_yaml: "Import Community YAML Recipe",
      btn_import_yaml: "+ Pick .yaml",
      btn_bridge: "Start :8787 Bridge",
      btn_bridge_stop: "Stop :8787",
      btn_install_cli: "Install rdive",
      btn_installed: "Installed",
      btn_open_cfg: "Open Config",
      btn_open_notes: "Open Notes",
      msg_pointing: "Highlighting target...",
      msg_running: "Running...",
      msg_pointed: (l) => `Located: ${l}`,
      msg_not_found: "No matching control found",
      msg_braked: "Red-Light Safety Brake engaged",
      msg_done: (q) => `Completed: ${q}`,
      task_control_timeout: "No confirmation yet. Check the task before trying again.",
      cfg_env_key_change: "The environment API key has no matching service URL. Set both values in the environment or unset that API key.",
      msg_stopped_all: "Tasks and background guards stopped",
      msg_clipping: "Scanning screen & clipping...",
      msg_clipped: (app, cat) => `Clipped to ${app} (${cat})`,
      msg_pro_only: "Pro feature — open ⚙ Settings to activate",
      msg_yaml_imported: (t) => `Added to checklist: ${t}`,
    },
    ja: {
      htmlLang: "ja",
      skip_to_input: "コマンド欄へ移動",
      status_ready: "待機中",
      status_offline: "未接続",
      status_disconnected: "オフライン",
      status_running: (n) => `${n} 件稼働中`,
      input_placeholder: "APUS Reflex Dive に指示を入力...",
      mode_point: "指し示す",
      mode_background: "裏で実行",
      mode_drive: "自動操作",
      cap_point: "光輪で場所を示すだけ。クリックしません。",
      cap_background: "裏で操作し、ポインタは動かしません。送信・決済・削除は手動です。",
      cap_drive: "手順を計画して操作します。送信・決済・削除は手動です。",
      task_stop: "停止",
      task_conflict: "タスクの状態が変わりました。最新の進捗を確認してください。",
      task_listener_active: "一覧から常時リスニングを停止してください。",
      task_window_closed: "対象が見えなくなりました。ウインドウを選び直してください。",
      task_windows_error: "ウインドウ一覧を取得できません。接続後に選び直してください。",
      window_label: "対象ウィンドウ",
      window_auto: "自動",
      window_follow: "現在のウインドウを自動選択",
      task_mode: "実行モード",
      task_mouse_active: "ポインタの使用を許可済みです。対象を最前面にしてください。",
      task_wait_background: "パネルを閉じても裏で実行を続けます。",
      task_blocked: "ブロック",
      task_budget: "実行回数の上限",
      task_cancel: "キャンセル",
      task_cancelled: "キャンセル済み",
      task_cancelling: "キャンセル中…",
      task_choose_window: "表示中のウインドウを選択してください。",
      task_completed: "完了",
      task_recent: "直前のタスク",
      task_screen_checked: "画面を確認済み",
      task_preview: "プレビュー",
      task_scrolled: "スクロール位置が変わりました",
      task_changed: "ウインドウが変化しました。画面が安定してから再試行してください。",
      task_no_change: "画面に変化がありません。再操作の前に結果を確認してください。",
      task_scroll_end: "これ以上スクロールできません。方向を変えるか、対象の位置を確認してください。",
      task_screen_permission: "このアプリ実行プロセスで macOS の画面収録権限が有効になっていません。システム設定で既にオンの場合（再インストールやローカル再ビルド後など）は「-」で削除して再度追加し、アプリを完全に終了して再起動してください。",
      task_permissions: "ウインドウのアクセス設定と macOS の画面収録・アクセシビリティ権限を確認してください。",
      task_show_window: "対象のウインドウを最前面に移動してください。",
      task_pointer_needed: "裏では操作できません。手動で操作するか、自動操作でポインタを許可してください。",
      task_retry_voice: "操作と対象を明確にして、もう一度話してください。",
      task_check_service: "ウインドウ、権限、モデルへの接続を確認して再試行してください。",
      task_checking: "操作のリスクを確認中",
      task_waiting: "ウインドウの変化を待機中",
      task_executing: "操作中",
      task_exhausted: "上限に到達",
      task_failed: "実行失敗",
      task_fallback: "必要な場合のみ",
      task_filtered: "指示を実行せず停止",
      task_foreground: "常に前面で使用",
      task_hint: "対象を最前面にしてください。再開時には再度許可が必要です。",
      task_invalid: "状態を取得できません。接続を確認してください。",
      task_listening: "音声認識中",
      task_long: "最大16回",
      task_observing: "確認中",
      task_off: "使用しない",
      task_pause: "一時停止",
      task_paused: "一時停止中",
      task_pausing: "停止処理中…",
      task_planning: "計画中",
      task_pointer: "今回のポインタ操作",
      task_queued: "実行待ち",
      task_resume: "再開",
      task_resume_window: "元のウインドウとモードを選択して再開してください。",
      task_resuming: "再開中…",
      task_run: "実行",
      task_running: "実行中",
      task_short: "最大4回",
      task_speak: "音声で一度だけ指示",
      task_starting: "開始中…",
      task_unverified: "結果は未確認です。ウインドウを確認してください。",
      task_verifying: "結果を検証中",
      task_progress: (turns, max, seconds) => `${turns}/${max}回 · ${seconds}秒`,
      task_evidence: (detail) => `確認内容 · ${detail}`,
      task_refresh_error: (detail) => `更新できません · ${detail}`,
      eyebrow_now: "現在 · チェックで即時オン",
      btn_custom: "+ カスタム",
      now_idle: "常駐させるシーンをチェック",
      now_running: (n) => `バックグラウンド監視中 · ${n} 件`,
      btn_stop_all: "すべて停止",
      custom_watch_ph: "監視する変化（例：在庫あり / ビルド完了）",
      btn_start_custom: "監視開始",
      tag_active: "稼働中",
      tag_custom: "カスタム",
      tag_clipped: "保存済",
      sc_restock: "在庫復活・チケット販売を即通知",
      tag_watch_restock: "在庫",
      sc_build: "ビルド・DL完了を音声で通知",
      tag_watch_build: "完了",
      sc_sweep: "広告スキップ＆迷惑ポップ消去",
      tag_sweep: "広告",
      sc_catch: "会議・講義スライドを自動記録",
      tag_catch: "ノート",
      sc_voice: "オフライン音声の常時リスニング",
      tag_voice: "音声",
      sc_guard: "画面共有の誤表示・添付忘れ警告",
      tag_pro_guard: "誤爆防止",
      sc_clip: "予定・請求・追跡番号を即抽出",
      tag_pro_clip: "抽出",
      btn_back: "戻る",
      settings_title: "設定",
      hero_tagline: "Reflex-First · カーソルを奪わない macOS 第六感",
      cfg_custom: "カスタム API · 自動判定",
      cfg_backend_auto: "自動 · リモート優先",
      cfg_mlx_mode: "MLX モード",
      cfg_mlx_auto: "自動 · HTTP 優先",
      cfg_mlx_http: "HTTP サーバー",
      cfg_inprocess: "プロセス内",
      cfg_api_key: "API キー",
      cfg_planner_api: "カスタム API · OpenAI 互換",
      cfg_model_ph: "モデル名",
      cfg_clear: "削除",
      cfg_undo: "戻す",
      cfg_removed: "保存時に削除",
      cfg_remote_hint: "判定サービスの URL とモデル名を入力してください。",
      cfg_auto_hint: "自動選択のリモート接続に使います。",
      cfg_local_hint: "MLX はこの Mac 上で動作します。URL は不要です。",
      cfg_planner_hint: "計画用の API キーは別に保存します。",
      cfg_auto_plan: "URL を入力するにはカスタム API を選択します。",
      cfg_local_plan: "ローカルモデルで計画します。",
      cfg_cli_hint: "ローカル CLI に URL は不要です。",
      cfg_unsaved: "未保存",
      cfg_saving: "保存中…",
      cfg_invalid_url: "認証情報、クエリ、フラグメントのない HTTP(S) URL を入力してください。",
      cfg_missing_model: "モデル名を入力してください。",
      cfg_replace_key: "接続先が変わりました。キーを再入力するか削除してください。",
      cfg_cli_auth: "ローカル CLI · 実行ファイルのみ確認。ログインは未確認です。",
      cfg_cli_unavailable: "実行ファイルが見つかりません。インストールするか別の CLI を選択してください。",
      cfg_cli_preferred: "自動優先",
      cfg_cli_active: "選択済み",
      cfg_cli_available: "利用可能",
      cfg_cli_missing: "未検出",
      cfg_cli_unknown: "確認中",
      cfg_cli_pending: "保存待ち",
      cfg_cli_no_match: "ローカル CLI が見つかりません。",
      cfg_cli_inactive: "設定済み・無効",
      pick_title: "判定モデル",
      pick_sub: "ローカル MLX もクラウドも利用可能。API キーはこの Mac 内のみ保存。",
      prov_mlx: "ローカル MLX",
      prov_ollama: "ローカル Ollama",
      hint_mlx: "HTTP 経由またはプロセス内で MLX を使えます。",
      hint_apus: "APUS-Reflex 超高速マルチモーダル決定 API。",
      hint_typesafe: "TypeSafe AI Jev 決定エンドポイント。",
      hint_google: "Google Gemini Decisions API。",
      hint_openai: "OpenAI Decisions API。",
      hint_openrouter: "OpenRouter 経由で視覚モデルに接続。",
      hint_ollama: "Ollama サーバーに接続します。",
      ph_key_saved: "保存済み · 空欄で保持",
      ph_key_apus: "API キー（ローカル接続時は空欄可）",
      ph_key_generic: "API キーを入力",
      btn_test_connect: "テスト",
      cfg_testing: "接続テスト中…",
      msg_test_ok: (ms, model) => model ? `接続成功 · ${ms}ms (${model})` : `接続成功 · ${ms}ms`,
      msg_test_fail: "接続失敗 · URL・キー・サービスを確認してください",
      btn_save_connect: "保存して接続",
      btn_saved: "保存済",
      msg_connected: "保存済み · 判定サービス接続中",
      msg_saved: "設定を保存しました",
      disc_perms: "権限とオフライン音声",
      perm_ready: "準備完了",
      perm_checking: "確認中",
      perm_pending: (n) => `${n}/2 要許可`,
      perm_screen: "画面収録",
      perm_screen_hint: "許可後はアプリを完全に終了して再起動してください。オンのまま要求が出る場合（再インストールやアドホック再ビルド後）は「-」で一度削除して再追加するか、tccutil reset ScreenCapture ai.apus.reflexdive を実行してください。",
      perm_ax: "アクセシビリティ",
      perm_ax_hint: "アクセシビリティがオンのまま「設定を開く」と表示される場合（再インストールやアドホック再ビルド後）は、「-」で古い項目を削除して再追加するか、メニューバー右クリックの「Set Up Accessibility…」（または tccutil reset Accessibility ai.apus.reflexdive）を実行してください。",
      perm_whisper: "オフライン音声 Whisper",
      perm_ok: "許可済",
      perm_open: "設定を開く",
      perm_opt: "手動導入",
      btn_install_voice: "音声を導入",
      voice_installing: "導入中...",
      btn_retry: "再試行",
      voice_need_install: "オフライン音声は未導入です。設定からワンクリック導入できます。",
      disc_guide: "使い方ガイド＆ツアー",
      disc_guide_meta: "3 ステップ",
      guide_s1: "ローカル MLX またはクラウドモデルを選び「保存して接続」を押します。",
      guide_s2: "画面収録とアクセシビリティを許可し、必要に応じてオフライン音声を導入します。",
      guide_s3: "ホームで常駐シーンにチェックを入れるだけ。決済・削除は赤信号ブレーキが自動遮断します。",
      guide_tip_chrome: "ヒント：裏画面の Chrome を監視する際は、スリープ防止のため窓の端を少し見える状態にしてください。",
      btn_replay_tour: "ガイドを再再生",
      tour_skip: "スキップ",
      tour_no_auto_show: "ガイドを自動表示しない",
      tour_preference_error: "設定を保存できませんでした。もう一度お試しください。",
      tour_prev: "戻る",
      tour_next: "次へ",
      tour_done: "はじめる",
      tour_1_title: "APUS Reflex Dive へようこそ",
      tour_1_desc: "右上でモデル状態の確認、4言語切替、? ボタンでいつでもこのガイドを再表示できます。",
      tour_2_title: "テキスト・音声コマンドバー",
      tour_2_desc: "ウインドウを選び、文字かマイクで一度だけ指示します。常時リスニングは下の一覧で設定できます。",
      tour_3_title: "3つの安全実行モード",
      tour_3_desc: "「指し示す」は位置を表示し、「裏で実行」はポインタを動かしません。「自動操作」では実行ごとにポインタの使用を許可できます。",
      tour_4_title: "チェックを入れるだけで即時常駐",
      tour_4_desc: "在庫監視・広告消去・スライド自動ノートをチェック一つで開始、再タップで停止できます。",
      tour_4_tip: "ヒント：Chrome 監視時は窓が100%隠れないようにすると安定します。",
      tour_5_title: "ローカル MLX もクラウドも自由選択",
      tour_5_desc: "Apple Silicon のオフライン MLX や APUS Reflex / OpenAI / Google / Ollama にすぐ切替可能。",
      tour_6_title: "権限登録＆オフライン音声の手動導入",
      tour_6_desc: "初回起動を軽量化するため、オフライン音声は必要な時だけここからワンクリックで導入できます。",
      tour_6_tip: "まずは画面収録とアクセシビリティの許可だけで始められます。",
      disc_quota: "クラウド枠とプラン",
      quota_text: (rem, days) => `今月残り ${rem} 回 · ${days} 日後リセット`,
      btn_activate: "有効化",
      ref_label: "招待で双方 +2,000 回：",
      btn_copy: "コピー",
      btn_copied: "コピー済",
      btn_claim: "受取",
      btn_switch_mlx: "ローカル MLX",
      btn_switched_mlx: "MLX 切替済",
      btn_upgrade: "Pro にアップグレード",
      btn_portal: "請求ポータル",
      btn_update: "更新確認",
      disc_adv: "詳細設定・YAML",
      disc_adv_meta: "言語 · 安全 · YAML",
      lbl_language: "表示言語 (Language)",
      lbl_custom_url: "API URL",
      lbl_custom_model: "モデル名",
      lbl_safety: "安全ブレーキ感度",
      lbl_planner: "プランナー",
      pl_auto: "自動選択",
      pl_none: "無効",
      lbl_yaml: "コミュニティ YAML をインポート",
      btn_import_yaml: "+ .yaml を選択",
      btn_bridge: ":8787 ゲートウェイ開始",
      btn_bridge_stop: ":8787 停止",
      btn_install_cli: "rdive 導入",
      btn_installed: "導入済",
      btn_open_cfg: "設定ファイル",
      btn_open_notes: "ノートを開く",
      msg_pointing: "対象をハイライト中...",
      msg_running: "実行中...",
      msg_pointed: (l) => `発見：${l}`,
      msg_not_found: "該当ボタンが見つかりません",
      msg_braked: "赤信号安全ブレーキが作動しました",
      msg_done: (q) => `完了：${q}`,
      task_control_timeout: "応答がありません。再操作の前にタスクの状態を確認してください。",
      cfg_env_key_change: "環境変数の API キーに対応する URL がありません。環境変数で両方を設定するか、その API キーを解除してください。",
      msg_stopped_all: "タスクと監視を停止しました",
      msg_clipping: "画面を解析して保存中...",
      msg_clipped: (app, cat) => `${app} に保存（${cat}）`,
      msg_pro_only: "Pro 限定機能です。右上の ⚙ から有効化できます",
      msg_yaml_imported: (t) => `リストに追加しました：${t}`,
    },
    ko: {
      htmlLang: "ko",
      skip_to_input: "명령 입력창으로 이동",
      status_ready: "대기 중",
      status_offline: "모델 미연결",
      status_disconnected: "오프라인",
      status_running: (n) => `${n}개 실행 중`,
      input_placeholder: "APUS Reflex Dive에게 무엇을 시킬까요...",
      mode_point: "안내",
      mode_background: "백그라운드",
      mode_drive: "자동 실행",
      cap_point: "화면 위에 링으로 안내만 합니다. 클릭하지 않습니다.",
      cap_background: "커서를 옮기지 않고 실행합니다. 제출·결제·삭제는 직접 해주세요.",
      cap_drive: "단계별로 계획해 실행합니다. 제출·결제·삭제는 직접 해주세요.",
      task_stop: "중지",
      task_conflict: "작업 상태가 변경되었습니다. 최신 진행 상황을 확인하세요.",
      task_listener_active: "목록에서 지속 듣기를 먼저 중지하세요.",
      task_window_closed: "대상 창이 보이지 않습니다. 다시 선택하세요.",
      task_windows_error: "창 목록을 읽을 수 없습니다. 다시 연결한 후 창을 선택하세요.",
      window_label: "대상 창",
      window_auto: "자동",
      window_follow: "현재 창 자동 선택",
      task_mode: "실행 모드",
      task_mouse_active: "커서 사용을 허용했습니다. 대상 창을 맨 앞에 두세요.",
      task_wait_background: "패널을 닫아도 작업이 백그라운드에서 계속됩니다.",
      task_blocked: "차단됨",
      task_budget: "최대 실행 횟수",
      task_cancel: "취소",
      task_cancelled: "취소됨",
      task_cancelling: "취소 중…",
      task_choose_window: "보이는 창을 먼저 선택하세요.",
      task_completed: "완료",
      task_recent: "최근 작업",
      task_screen_checked: "화면 확인됨",
      task_preview: "미리보기",
      task_scrolled: "스크롤 위치가 변경되었습니다",
      task_changed: "창이 변경되었습니다. 화면이 안정되면 다시 시도하세요.",
      task_no_change: "화면에 변화가 없습니다. 다시 실행하기 전에 결과를 확인하세요.",
      task_scroll_end: "더 이상 스크롤할 수 없습니다. 방향을 바꾸거나 대상 위치를 확인하세요.",
      task_screen_permission: "현재 실행 중인 앱 빌드에서 macOS 화면 기록 권한이 활성화되지 않았습니다. 시스템 설정에 이미 켜져 있다면(재설치 또는 로컬 재빌드 후) '-'로 제거한 뒤 다시 추가하고 앱을 완전히 종료했다가 다시 여세요.",
      task_permissions: "창 접근 설정과 macOS 화면 기록 및 손쉬운 사용 권한을 확인하세요.",
      task_show_window: "대상 창을 맨 앞으로 가져와 가리지 않도록 하세요.",
      task_pointer_needed: "백그라운드에서 조작할 수 없습니다. 직접 조작하거나 자동 실행에서 커서 사용을 허용하세요.",
      task_retry_voice: "작업과 대상을 명확히 하여 명령을 다시 말하세요.",
      task_check_service: "대상 창, 권한, 모델 연결을 확인한 후 다시 시도하세요.",
      task_checking: "작업 위험 확인 중",
      task_waiting: "창 변경 대기 중",
      task_executing: "조작 중",
      task_exhausted: "실행 한도 도달",
      task_failed: "작업 실패",
      task_fallback: "필요할 때 사용",
      task_filtered: "명령을 건너뜀",
      task_foreground: "항상 전면 사용",
      task_hint: "대상 창을 맨 앞에 두세요. 재개하려면 다시 허용하세요.",
      task_invalid: "상태를 가져오지 못했습니다. 연결을 확인하세요.",
      task_listening: "음성 인식 중",
      task_long: "최대 16회",
      task_observing: "관찰 중",
      task_off: "사용 안 함",
      task_pause: "일시 정지",
      task_paused: "일시 정지됨",
      task_pausing: "일시 정지 중…",
      task_planning: "계획 중",
      task_pointer: "이번 실행의 커서 권한",
      task_queued: "대기 중",
      task_resume: "재개",
      task_resume_window: "원래 창과 실행 모드를 선택한 후 재개하세요.",
      task_resuming: "재개 중…",
      task_run: "실행",
      task_running: "실행 중",
      task_short: "최대 4회",
      task_speak: "음성 명령 한 번",
      task_starting: "작업 시작 중…",
      task_unverified: "결과가 확인되지 않았습니다. 창을 확인하세요.",
      task_verifying: "결과 확인 중",
      task_progress: (turns, max, seconds) => `${turns}/${max}회 · ${seconds}초`,
      task_evidence: (detail) => `확인 근거 · ${detail}`,
      task_refresh_error: (detail) => `상태 갱신 실패 · ${detail}`,
      eyebrow_now: "지금 · 체크하면 즉시 실행",
      btn_custom: "+ 추가",
      now_idle: "백그라운드에서 지킬 장면을 체크하세요",
      now_running: (n) => `백그라운드 감시 중 · ${n}개`,
      btn_stop_all: "모두 중지",
      custom_watch_ph: "감시할 변화 (예: 재입고 / 빌드 완료)",
      btn_start_custom: "감시 시작",
      tag_active: "실행 중",
      tag_custom: "사용자",
      tag_clipped: "저장됨",
      sc_restock: "재입고·티켓 오픈 즉시 알림",
      tag_watch_restock: "재입고",
      sc_build: "빌드·다운로드·대기열 완료 음성 알림",
      tag_watch_build: "완료감시",
      sc_sweep: "광고 건너뛰기 및 팝업 자동 닫기",
      tag_sweep: "광고제거",
      sc_catch: "강의·회의 슬라이드 전환 자동 노트 저장",
      tag_catch: "슬라이드",
      sc_voice: "오프라인 음성 지속 듣기",
      tag_voice: "음성",
      sc_guard: "화면 공유 보호·첨부 누락 경고",
      tag_pro_guard: "보호",
      sc_clip: "일정·영수증·송장 원클릭 저장",
      tag_pro_clip: "저장",
      btn_back: "뒤로",
      settings_title: "설정",
      hero_tagline: "Reflex-First · 커서를 뺏지 않는 macOS 제6감",
      cfg_custom: "사용자 API · 자동 감지",
      cfg_backend_auto: "자동 · 원격 우선",
      cfg_mlx_mode: "MLX 모드",
      cfg_mlx_auto: "자동 · HTTP 우선",
      cfg_mlx_http: "HTTP 서버",
      cfg_inprocess: "프로세스 내 실행",
      cfg_api_key: "API 키",
      cfg_planner_api: "사용자 API · OpenAI 호환",
      cfg_model_ph: "모델 이름",
      cfg_clear: "삭제",
      cfg_undo: "취소",
      cfg_removed: "저장 시 삭제",
      cfg_remote_hint: "판단 서비스 URL과 모델 이름을 입력하세요.",
      cfg_auto_hint: "자동 선택 중 원격 호출에 적용됩니다.",
      cfg_local_hint: "MLX가 이 Mac에서 직접 실행되어 URL이 필요 없습니다.",
      cfg_planner_hint: "플래너 API 키는 따로 저장됩니다.",
      cfg_auto_plan: "URL을 입력하려면 사용자 API를 선택하세요.",
      cfg_local_plan: "로컬 모델로 계획합니다.",
      cfg_cli_hint: "로컬 CLI는 API URL이 필요 없습니다.",
      cfg_unsaved: "저장되지 않음",
      cfg_saving: "저장 중…",
      cfg_invalid_url: "인증 정보, 쿼리, 프래그먼트 없는 HTTP(S) URL을 입력하세요.",
      cfg_missing_model: "모델 이름을 입력하세요.",
      cfg_replace_key: "서비스 주소가 변경되었습니다. 해당 주소의 API 키를 입력하거나 삭제하세요.",
      cfg_cli_auth: "로컬 CLI · 실행 파일만 확인하며 로그인은 확인하지 않았습니다.",
      cfg_cli_unavailable: "실행 파일이 없습니다. 설치하거나 다른 CLI를 선택하세요.",
      cfg_cli_preferred: "자동 우선",
      cfg_cli_active: "활성",
      cfg_cli_available: "사용 가능",
      cfg_cli_missing: "감지 안 됨",
      cfg_cli_unknown: "확인 중",
      cfg_cli_pending: "저장 대기",
      cfg_cli_no_match: "로컬 CLI 실행 파일이 감지되지 않았습니다.",
      cfg_cli_inactive: "설정됨 · 비활성",
      pick_title: "판단 모델",
      pick_sub: "로컬 MLX와 클라우드 모두 지원합니다. 키는 이 Mac에만 보관됩니다.",
      prov_mlx: "로컬 MLX",
      prov_ollama: "로컬 Ollama",
      hint_mlx: "MLX를 HTTP 또는 프로세스 내에서 실행합니다.",
      hint_apus: "APUS-Reflex 초고속 멀티모달 결정 엔드포인트.",
      hint_typesafe: "TypeSafe AI Jev 결정 엔드포인트.",
      hint_google: "Google Gemini Decisions API.",
      hint_openai: "OpenAI Decisions API.",
      hint_openrouter: "OpenRouter를 통한 시각 모델 연결.",
      hint_ollama: "Ollama 서버에 연결합니다.",
      ph_key_saved: "저장됨 · 비워 두면 유지",
      ph_key_apus: "API 키 (로컬 터널은 비워두기)",
      ph_key_generic: "API 키 입력",
      btn_test_connect: "연결 테스트",
      cfg_testing: "테스트 중…",
      msg_test_ok: (ms, model) => model ? `연결 성공 · ${ms}ms (${model})` : `연결 성공 · ${ms}ms`,
      msg_test_fail: "연결 실패 · URL, 키 또는 서비스를 확인하세요",
      btn_save_connect: "저장 및 연결",
      btn_saved: "저장됨",
      msg_connected: "저장됨 · 판단 서비스 연결됨",
      msg_saved: "설정이 저장되었습니다",
      disc_perms: "권한 확인 및 오프라인 음성",
      perm_ready: "모두 준비됨",
      perm_checking: "확인 중",
      perm_pending: (n) => `${n}/2 필요`,
      perm_screen: "화면 기록",
      perm_screen_hint: "허용 후 앱을 완전히 종료하고 다시 여세요. 스위치가 켜져 있는데도 계속 요청되면(재설치 또는 ad-hoc 재빌드 후) '-'로 기존 항목을 제거하고 다시 추가하거나 tccutil reset ScreenCapture ai.apus.reflexdive 를 실행하세요.",
      perm_ax: "손쉬운 사용 (AX)",
      perm_ax_hint: "손쉬운 사용 스위치가 켜져 있는데도 계속 '설정 열기'가 표시되면(재설치 또는 ad-hoc 재빌드 후) '-'로 기존 항목을 제거하고 다시 추가하거나 메뉴 막대 우클릭 'Set Up Accessibility…'(또는 tccutil reset Accessibility ai.apus.reflexdive)를 실행하세요.",
      perm_whisper: "오프라인 Whisper 음성",
      perm_ok: "허용됨",
      perm_open: "설정 열기",
      perm_opt: "선택 설치",
      btn_install_voice: "음성 설치",
      voice_installing: "설치 중...",
      btn_retry: "다시 시도",
      voice_need_install: "오프라인 음성이 아직 설치되지 않았습니다. 설정에서 원클릭 설치하세요.",
      disc_guide: "사용 가이드 및 투어",
      disc_guide_meta: "3단계",
      guide_s1: "로컬 MLX 또는 클라우드 모델을 선택하고 '저장 및 연결'을 누르세요.",
      guide_s2: "화면 기록 및 손쉬운 사용 권한을 허용하고, 필요 시 오프라인 음성을 원클릭 설치하세요.",
      guide_s3: "홈에서 원하는 장면을 체크하면 즉시 실행되며 결제·삭제 시 빨간불 브레이크가 자동 차단합니다.",
      guide_tip_chrome: "팁: 백그라운드 Chrome 감시 시 브라우저 절전을 막기 위해 창 모서리가 조금 보이게 두세요.",
      btn_replay_tour: "가이드 다시 보기",
      tour_skip: "건너뛰기",
      tour_no_auto_show: "가이드 자동 표시 안 함",
      tour_preference_error: "설정을 저장하지 못했습니다. 다시 시도해 주세요.",
      tour_prev: "이전",
      tour_next: "다음",
      tour_done: "시작하기",
      tour_1_title: "APUS Reflex Dive 시작하기",
      tour_1_desc: "상단에서 연결 상태를 확인하고 4개 언어 전환 및 ? 버튼으로 언제든 가이드를 다시 볼 수 있습니다.",
      tour_2_title: "텍스트·음성 명령 캡슐",
      tour_2_desc: "창을 고른 후 지시를 입력하거나 마이크를 눌러 한 번 말하세요. 지속 듣기는 아래 목록에서 켤 수 있습니다.",
      tour_3_title: "3가지 안전 실행 모드",
      tour_3_desc: "안내는 위치만 표시하고 백그라운드는 커서를 옮기지 않습니다. 자동 실행의 커서 권한은 한 번만 적용됩니다.",
      tour_4_title: "체크 한 번으로 즉시 상주 감시",
      tour_4_desc: "재입고 알림·광고 닫기·슬라이드 자동 노트를 체크박스처럼 켜고 끌 수 있습니다.",
      tour_4_tip: "팁: 백그라운드 Chrome 감시 시 창이 100% 가려지지 않게 두세요.",
      tour_5_title: "로컬 MLX 및 클라우드 모델 선택",
      tour_5_desc: "Apple Silicon 로컬 MLX, APUS Reflex, TypeSafe, Google, OpenAI, Ollama를 자유롭게 전환합니다.",
      tour_6_title: "권한 등록 및 오프라인 음성 설치",
      tour_6_desc: "빠른 초기 설치를 위해 오프라인 음성은 필요할 때만 여기서 원클릭 설치할 수 있습니다.",
      tour_6_tip: "화면 기록과 손쉬운 사용 권한만 허용하면 바로 사용할 수 있습니다.",
      disc_quota: "클라우드 한도 및 구독",
      quota_text: (rem, days) => `이번 달 잔여 ${rem}회 · ${days}일 후 초기화`,
      btn_activate: "활성화",
      ref_label: "친구 초대 (각 +2,000회): ",
      btn_copy: "복사",
      btn_copied: "복사됨",
      btn_claim: "받기",
      btn_switch_mlx: "로컬 MLX 전환",
      btn_switched_mlx: "MLX 전환됨",
      btn_upgrade: "Pro 업그레이드",
      btn_portal: "결제 관리",
      btn_update: "업데이트 확인",
      disc_adv: "고급 옵션 및 YAML",
      disc_adv_meta: "언어 · 안전 · YAML",
      lbl_language: "언어 (Language)",
      lbl_custom_url: "API URL",
      lbl_custom_model: "모델 이름",
      lbl_safety: "안전 브레이크 민감도",
      lbl_planner: "플래너",
      pl_auto: "자동 선택",
      pl_none: "사용 안 함",
      lbl_yaml: "커뮤니티 YAML 장면 가져오기",
      btn_import_yaml: "+ .yaml 선택",
      btn_bridge: ":8787 브리지 시작",
      btn_bridge_stop: ":8787 중지",
      btn_install_cli: "rdive 설치",
      btn_installed: "설치됨",
      btn_open_cfg: "설정 열기",
      btn_open_notes: "노트 열기",
      msg_pointing: "대상 위치 안내 중...",
      msg_running: "실행 중...",
      msg_pointed: (l) => `위치 확인: ${l}`,
      msg_not_found: "일치하는 버튼을 찾지 못했습니다",
      msg_braked: "빨간불 안전 브레이크로 차단됨",
      msg_done: (q) => `완료: ${q}`,
      task_control_timeout: "응답이 없습니다. 다시 실행하기 전에 작업 상태를 확인하세요.",
      cfg_env_key_change: "환경 변수의 API 키에 연결된 서비스 주소가 없습니다. 주소와 키를 함께 설정하거나 해당 키의 환경 변수를 해제하세요.",
      msg_stopped_all: "작업과 백그라운드 감시를 중지했습니다",
      msg_clipping: "화면 분석 및 저장 중...",
      msg_clipped: (app, cat) => `${app}에 저장됨 (${cat})`,
      msg_pro_only: "Pro 전용 기능입니다. 오른쪽 상단 ⚙에서 활성화하세요",
      msg_yaml_imported: (t) => `목록에 추가됨: ${t}`,
    },
  };

  function t(key, ...args) {
    const dict = I18N[currentLang] || I18N.zh;
    const val = dict[key] ?? I18N.en[key] ?? key;
    return typeof val === "function" ? val(...args) : val;
  }

  function applyLanguage(lang) {
    currentLang = I18N[lang] ? lang : "zh";
    document.documentElement.lang = t("htmlLang");
    try {
      window.localStorage.setItem("rdive_lang", currentLang);
    } catch (_e) {}

    if ($("selLang")) $("selLang").value = currentLang;
    if ($("selLangSettings")) $("selLangSettings").value = currentLang;

    document.querySelectorAll("[data-i18n]").forEach((el) => {
      el.textContent = t(el.dataset.i18n);
    });
    $("quickInput").placeholder = t("input_placeholder");
    $("inpCustomWatch").placeholder = t("custom_watch_ph");
    setExecMode(execMode);
    if (state) {
      renderStatus(state);
    } else {
      $("healthText").textContent = t("status_ready");
      $("permSummaryMeta").textContent = t("perm_checking");
      renderChecklist({});
      if (!shownProvider) loadSettings({});
    }
    renderSettingLabels();
    if (tourIndex >= 0) renderTourStep(tourIndex);
  }

  const PROVIDER_DEFAULTS = {
    remote: { backend: "remote", protocol: "auto", hintKey: "cfg_remote_hint" },
    auto: { backend: "auto", hintKey: "cfg_auto_hint" },
    mlx: { backend: "mlx", hintKey: "hint_mlx" },
    apus: { backend: "remote", protocol: "apus", url: "http://127.0.0.1:8100", model: "APUS-Reflex2.1", hintKey: "hint_apus" },
    typesafe: { backend: "remote", protocol: "typesafe", url: "https://api.typesafe.ai/v1", model: "jev-latest", hintKey: "hint_typesafe" },
    google: { backend: "remote", protocol: "google", url: "https://generativelanguage.googleapis.com/v1beta", model: "gemini-2.0-flash", hintKey: "hint_google" },
    openai: { backend: "remote", protocol: "openai", url: "https://api.openai.com/v1", model: "gpt-4o", hintKey: "hint_openai" },
    openrouter: { backend: "remote", protocol: "openrouter", url: "https://openrouter.ai/api/v1", model: "typesafe/jev-1.14", hintKey: "hint_openrouter" },
    ollama: { backend: "ollama", hintKey: "hint_ollama" },
  };

  const SCENE_ACTIVE_KEY = {
    watch_restock: "watch:restock",
    watch_build: "watch:build",
    sweep: "sweep",
    catch: "catch",
    voice: "voice",
  };

  const MODE_IDX = { point: 0, background: 1, drive: 2 };

  async function api(path, options = {}) {
    const headers = { Accept: "application/json", ...(options.headers || {}) };
    if (TOKEN) headers["X-ReflexDive-Token"] = TOKEN;
    if (path.startsWith("/api/tasks") || options.body?.action === "stop_all") {
      options.signal = globalThis.AbortSignal?.timeout?.(10000);
    }
    if (options.body && typeof options.body !== "string") {
      headers["Content-Type"] = "application/json";
      options.body = JSON.stringify(options.body);
    }
    const resp = await fetch(path, { ...options, headers });
    const data = await resp.json().catch(() => ({}));
    if (!resp.ok) {
      const error = new Error(data.error || `HTTP ${resp.status}`);
      error.status = resp.status;
      throw error;
    }
    return data;
  }

  let taskBusy = false;
  const taskPanel = window.mountTaskPanel({
    $, api, t,
    onConflict: () => loadAll(false),
    onActivity(busy) {
      if (taskBusy === busy) return;
      taskBusy = busy;
      $("stopAllBtn").hidden = !busy && Object.keys(state?.active || {}).length === 0;
      document.querySelectorAll(".scene-row[data-scene]").forEach(row => {
        if (row.dataset.scene === "voice") row.disabled = busy && !state?.active?.voice;
      });
      if (state) renderHealth();
    },
  });

  function showLatest(text, level = "green", timeText = "") {
    const strip = $("latestStrip");
    if (!text) {
      strip.hidden = true;
      return;
    }
    strip.hidden = false;
    $("latestDot").dataset.level = level;
    $("quickFeedback").textContent = text;
    $("latestTime").textContent = timeText;
  }

  function flashButton(btn, label, duration = 1500) {
    if (!btn) return;
    const prev = btn.textContent;
    btn.textContent = label;
    btn.disabled = true;
    window.setTimeout(() => {
      btn.textContent = prev;
      btn.disabled = false;
    }, duration);
  }

  /* View Switching */
  function showView(view) {
    const isSettings = view === "settings";
    if (isSettings && $("taskPointer").value !== "off") taskPanel.targetChanged();
    $("appShell").dataset.view = isSettings ? "settings" : "home";
    $("viewHome").hidden = isSettings;
    $("viewSettings").hidden = !isSettings;
  }

  function openVoiceSetupIfNeeded() {
    const perms = state?.permissions;
    if (perms?.local_whisper !== false || perms.voice_install?.status === "installed") return false;
    showLatest(t("voice_need_install"), "amber");
    showView("settings");
    $("permDisclosure").open = true;
    $("permList").querySelector("[data-voice-setup]")?.scrollIntoView({ block: "center" });
    return true;
  }

  document.addEventListener("visibilitychange", () => {
    if (!document.hidden) loadAll(false);
    else if ($("taskPointer").value !== "off") taskPanel.targetChanged();
  });

  $("btnOpenSettings").addEventListener("click", () => showView("settings"));
  $("btnBackHome").addEventListener("click", () => showView("home"));

  $("selLang").addEventListener("change", (e) => applyLanguage(e.target.value));
  $("selLangSettings").addEventListener("change", (e) => applyLanguage(e.target.value));

  /* 3-Way Apple Segmented Control */
  function setExecMode(mode) {
    if (!(mode in MODE_IDX)) return;
    execMode = mode;
    taskPanel.setMode(mode);
    $("appShell").dataset.mode = mode;
    $("modeThumb").style.transform = `translateX(${MODE_IDX[mode] * 100}%)`;
    $("modeCaption").textContent = t(`cap_${mode}`);
    document.querySelectorAll("[data-exec-mode]").forEach((b) => {
      b.setAttribute("aria-checked", String(b.dataset.execMode === mode));
      b.tabIndex = b.dataset.execMode === mode ? 0 : -1;
    });
  }

  const modes = Array.from(document.querySelectorAll("[data-exec-mode]"));
  modes.forEach((button, i) => {
    button.addEventListener("click", () => setExecMode(button.dataset.execMode));
    button.addEventListener("keydown", (event) => {
      const delta = { ArrowLeft: -1, ArrowUp: -1, ArrowRight: 1, ArrowDown: 1 }[event.key];
      if (!delta) return;
      event.preventDefault();
      const next = modes[(i + delta + modes.length) % modes.length];
      setExecMode(next.dataset.execMode);
      next.focus();
    });
  });

  /* Keyboard Shortcuts */
  window.addEventListener("keydown", (e) => {
    if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") {
      e.preventDefault();
      showView("home");
      $("quickInput").focus();
    } else if ((e.metaKey || e.ctrlKey) && e.key === ",") {
      e.preventDefault();
      showView($("appShell").dataset.view === "settings" ? "home" : "settings");
    } else if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "r") {
      e.preventDefault();
      loadAll(true);
    } else if (e.key === "Escape") {
      if (tourIndex >= 0) closeTour();
      else if ($("appShell").dataset.view === "settings") showView("home");
      else $("quickAddRow").hidden = true;
    }
  });

  // The live form owns unsaved values. Never store keys in provider drafts or localStorage.
  const decisionKey = {
    input: "inpPrimaryValue", url: "inpRemoteUrl", clear: "clearDecisionKey",
    saved: "has_api_key", endpoint: "reflex_url",
  };
  const plannerKey = {
    input: "inpPlannerKey", url: "inpPlannerUrl", clear: "clearPlannerKey",
    saved: "has_planner_api_key", endpoint: "planner_url",
  };
  const providerDrafts = new Map();
  let settingsBase = {};
  let shownProvider = "";
  let draftRevision = 0;
  let dirty = false;
  let saving = false;

  function originOf(raw) {
    const value = (raw || "").trim();
    if (!/^https?:\/\/[^/]/i.test(value) || /[\s\\@?#]/.test(value)) return "";
    try {
      const url = new URL(value);
      return url.hostname && url.port !== "0" ? url.origin : "";
    } catch (_err) {
      return "";
    }
  }

  function feedback(text, failed = false) {
    $("configFeedback").textContent = text;
    $("configFeedback").dataset.state = failed ? "error" : "";
  }

  function markEdited() {
    dirty = true;
    draftRevision++;
    feedback(t("cfg_unsaved"));
  }

  function resetKey(slot) {
    $(slot.input).value = "";
    slot.enteredAt = "";
    slot.remove = false;
  }

  const cliNames = { codex: "Codex", claude: "Claude Code", gemini: "Gemini" };

  function cliInfo(id) {
    return state?.providers?.find(p => p.kind === "cli" && p.id === id);
  }

  function cliAvailable(id) {
    const info = cliInfo(id);
    return info?.available === true && info.executable !== false;
  }

  function renderCliChoices() {
    const saved = state?.config?.planner_provider || "auto";
    const resolved = state?.config?.planner_resolved;
    const draft = $("selPlanner").value;
    const summary = $("cliSummary");
    let anyAvailable = false;
    let missing = "";
    for (const [id, name] of Object.entries(cliNames)) {
      const suffix = name.split(" ")[0];
      const button = $("cli" + suffix);
      const info = cliInfo(id);
      const available = cliAvailable(id);
      const selected = saved === id;
      const preferred = saved === "auto" && (resolved ? resolved === id : info?.preferred);
      const active = selected && (resolved ? resolved === id : info?.selected);
      const pending = draft === id && !selected;
      const status = !info ? "unknown" : !available ? "missing" : pending ? "pending" :
        active ? "active" : preferred ? "preferred" : selected ? "inactive" : "available";
      const label = {
        active: "cfg_cli_active", available: "cfg_cli_available", preferred: "cfg_cli_preferred",
        missing: "cfg_cli_missing", unknown: "cfg_cli_unknown", pending: "cfg_cli_pending",
        inactive: "cfg_cli_inactive",
      }[status];
      button.dataset.state = status;
      button.disabled = $("optCli" + suffix).disabled = !available;
      button.setAttribute("aria-pressed", String(available && (pending || (draft === saved && (active || preferred)))));
      $("cli" + suffix + "State").textContent = t(label);
      anyAvailable ||= available;
      if (info && !available && (selected || pending)) missing = name;
    }
    summary.dataset.state = missing ? "missing" : "";
    summary.textContent = missing ? missing + " · " + t("cfg_cli_unavailable") :
      t(anyAvailable ? "cfg_cli_auth" : state?.providers ? "cfg_cli_no_match" : "cfg_cli_unknown");
  }

  function renderSettingLabels() {
    const provider = $("selProviderPreset").value;
    const remote = provider !== "mlx" && provider !== "ollama";
    const inProcess = provider === "mlx" && $("selMlxMode").value === "inprocess";
    $("mlxModeRow").hidden = provider !== "mlx";
    $("decisionUrlRow").hidden = inProcess;
    $("decisionKeyRow").hidden = !remote;
    $("inpRemoteUrl").disabled = inProcess;
    $("inpRemoteModel").placeholder = t("cfg_model_ph");
    $("inpPlannerModel").placeholder = t("cfg_model_ph");
    $("pickHint").textContent = t(inProcess ? "cfg_local_hint" : PROVIDER_DEFAULTS[provider]?.hintKey || "cfg_remote_hint");
    const planner = $("selPlanner").value;
    $("plannerFields").hidden = planner !== "openai";
    renderCliChoices();
    const hints = { openai: "cfg_planner_hint", auto: "cfg_auto_plan", mlx: "cfg_local_plan", ollama: "cfg_local_plan" };
    $("plannerHint").textContent = planner === "none" ? "" : t(hints[planner] || "cfg_cli_hint");
    for (const slot of [decisionKey, plannerKey]) {
      const hasKey = Boolean(settingsBase[slot.saved]);
      const same = originOf(settingsBase[slot.endpoint]) === originOf($(slot.url).value);
      const clear = $(slot.clear);
      clear.hidden = !hasKey;
      clear.setAttribute("aria-pressed", String(Boolean(slot.remove)));
      clear.textContent = t(slot.remove ? "cfg_undo" : "cfg_clear");
      $(slot.input).placeholder = t(slot.remove ? "cfg_removed" : hasKey && same ? "ph_key_saved" :
        slot === decisionKey && provider === "apus" ? "ph_key_apus" : "ph_key_generic");
    }
    if (dirty && $("configFeedback").dataset.state !== "error") feedback(t("cfg_unsaved"));
  }

  function showProvider(provider) {
    const cfg = settingsBase;
    const preset = PROVIDER_DEFAULTS[provider];
    const useStored = provider === "auto" || provider === "remote" || provider === cfg.remote_protocol;
    let url = useStored ? cfg.reflex_url : preset.url;
    let model = useStored ? cfg.reflex_model : preset.model;
    if (provider === "mlx") {
      url = cfg.mlx_url || "http://127.0.0.1:8080/v1";
      model = cfg.mlx_model || recommendedMlx;
    } else if (provider === "ollama") {
      url = cfg.ollama_url || "http://127.0.0.1:11434";
      model = cfg.ollama_model || "qwen2.5vl:7b";
    }
    const draft = providerDrafts.get(provider);
    $("selProviderPreset").value = shownProvider = provider;
    $("inpRemoteUrl").value = draft?.url ?? (url || PROVIDER_DEFAULTS.apus.url);
    $("inpRemoteModel").value = draft?.model ?? (model || PROVIDER_DEFAULTS.apus.model);
    resetKey(decisionKey);
  }

  function loadSettings(cfg) {
    if (dirty || saving) return;
    if (shownProvider && JSON.stringify(settingsBase) === JSON.stringify(cfg)) return;
    settingsBase = cfg;
    providerDrafts.clear();
    const remote = PROVIDER_DEFAULTS[cfg.remote_protocol]?.backend === "remote" ? cfg.remote_protocol : "remote";
    showProvider(["mlx", "ollama", "auto"].includes(cfg.backend) ? cfg.backend : remote);
    $("selMlxMode").value = cfg.mlx_mode || "auto";
    $("selPlanner").value = cfg.planner_provider || "auto";
    $("inpPlannerUrl").value = cfg.planner_url || "";
    $("inpPlannerModel").value = cfg.planner_model || "";
    resetKey(plannerKey);
    $("rngRisk").value = String(cfg.risk_threshold ?? 0.45);
    $("lblRiskSummary").textContent = Number($("rngRisk").value).toFixed(2);
    renderSettingLabels();
  }

  $("selProviderPreset").addEventListener("change", (e) => {
    providerDrafts.set(shownProvider, { url: $("inpRemoteUrl").value, model: $("inpRemoteModel").value });
    showProvider(e.target.value);
    markEdited();
    renderSettingLabels();
  });
  $("selMlxMode").addEventListener("change", () => {
    markEdited();
    renderSettingLabels();
  });
  function selectPlanner() {
    resetKey(plannerKey);
    markEdited();
    renderSettingLabels();
  }
  $("selPlanner").addEventListener("change", selectPlanner);
  for (const [id, name] of Object.entries(cliNames)) {
    $("cli" + name.split(" ")[0]).addEventListener("click", () => {
      if (!cliAvailable(id) || $("selPlanner").value === id) return;
      $("selPlanner").value = id;
      selectPlanner();
    });
  }
  for (const id of ["inpRemoteModel", "inpPlannerModel"]) {
    $(id).addEventListener("input", () => {
      $(id).setAttribute("aria-invalid", "false");
      markEdited();
    });
  }
  for (const slot of [decisionKey, plannerKey]) {
    $(slot.url).addEventListener("input", () => {
      $(slot.url).setAttribute("aria-invalid", "false");
      const origin = originOf($(slot.url).value);
      if (origin && slot.enteredAt && origin !== slot.enteredAt) resetKey(slot);
      markEdited();
      renderSettingLabels();
    });
    $(slot.input).addEventListener("input", () => {
      $(slot.input).setAttribute("aria-invalid", "false");
      slot.remove = false;
      slot.enteredAt = originOf($(slot.url).value);
      markEdited();
      renderSettingLabels();
    });
    $(slot.clear).addEventListener("click", () => {
      const remove = !slot.remove;
      resetKey(slot);
      slot.remove = remove;
      $(slot.input).setAttribute("aria-invalid", "false");
      markEdited();
      renderSettingLabels();
    });
  }

  function renderChecklist(active) {
    const activeMap = active || {};
    taskPanel.setListening(Boolean(activeMap.voice));
    const activeCount = Object.keys(activeMap).length;
    $("stopAllBtn").hidden = !taskBusy && activeCount === 0;
    $("nowTitle").textContent = activeCount > 0 ? t("now_running", activeCount) : t("now_idle");

    document.querySelectorAll(".scene-row[data-scene]").forEach((row) => {
      const id = row.dataset.scene;
      const tag = row.querySelector(".scene-tag");
      const procKey = SCENE_ACTIVE_KEY[id];
      const isOn = Boolean(procKey && activeMap[procKey]);
      row.setAttribute("aria-checked", String(isOn));
      if (id === "voice") row.disabled = taskBusy && !isOn;
      if (tag) tag.textContent = isOn ? t(id === "voice" ? "task_stop" : "tag_active") : t(`tag_${id}`);
    });

    const customUl = $("homeYamlList");
    customUl.innerHTML = "";
    const yamlLogo = `<span class="scene-logo teal" aria-hidden="true"><svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polygon points="12 2 2 7 12 12 22 7 12 2"/><polyline points="2 17 12 22 22 17"/><polyline points="2 12 12 17 22 12"/></svg></span>`;
    const checkSvg = `<span class="check-circle" aria-hidden="true"><svg width="11" height="11" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="3.2" stroke-linecap="round" stroke-linejoin="round"><polyline points="20 6 9 17 4 12"/></svg></span>`;

    (communityRecipes || [])
      .filter((r) => !r.builtin)
      .forEach((rec) => {
        const isOn = Boolean(activeMap[`recipe:${rec.id}`]);
        const li = document.createElement("li");
        li.innerHTML = `<button class="scene-row" role="checkbox" aria-checked="${isOn}" type="button">${checkSvg}${yamlLogo}<span class="scene-text"></span><span class="scene-tag"></span></button>`;
        li.querySelector(".scene-text").textContent = rec.title;
        li.querySelector(".scene-tag").textContent = isOn ? t("tag_active") : t("tag_custom");
        li.querySelector("button").addEventListener("click", async () => {
          if (!isOn && !rec.window && !taskPanel.requireTarget()) return;
          const body = isOn
            ? { action: "stop_recipe", name: `recipe:${rec.id}` }
            : { action: "run_recipe", recipe_id: rec.id, window: selectedWindow };
          try {
            await api("/api/action", { method: "POST", body });
            loadAll(false);
          } catch (err) {
            showLatest(err.message, "amber");
          }
        });
        customUl.appendChild(li);
      });

    Object.entries(activeMap).forEach(([k, info]) => {
      if (!k.startsWith("watch:") || k === "watch:restock" || k === "watch:build") return;
      const li = document.createElement("li");
      li.innerHTML = `<button class="scene-row" role="checkbox" aria-checked="true" type="button">${checkSvg}${yamlLogo}<span class="scene-text"></span><span class="scene-tag"></span></button>`;
      li.querySelector(".scene-text").textContent = info.summary || k;
      li.querySelector(".scene-tag").textContent = t("tag_active");
      li.querySelector("button").addEventListener("click", async () => {
        await api("/api/action", { method: "POST", body: { action: "stop_recipe", name: k } });
        loadAll(false);
      });
      customUl.appendChild(li);
    });
  }

  function renderPermissions(perms) {
    const vi = perms.voice_install || { status: "idle", detail: "" };
    const rows = [
      { name: t("perm_screen"), ok: perms.screen_recording, pane: "Privacy_ScreenCapture" },
      { name: t("perm_ax"), ok: perms.accessibility, pane: "Privacy_Accessibility" },
      { name: t("perm_whisper"), ok: Boolean(perms.local_whisper || vi.status === "installed"), pane: null, isVoice: true },
    ];
    const okCore = (perms.screen_recording ? 1 : 0) + (perms.accessibility ? 1 : 0);
    $("permSummaryMeta").textContent = perms.checking ? t("perm_checking") : okCore === 2 ? t("perm_ready") : t("perm_pending", 2 - okCore);
    if ($("permScreenHint")) {
      const needScreen = !perms.checking && perms.screen_recording === false;
      $("permScreenHint").hidden = !needScreen;
      $("permScreenHint").textContent = needScreen ? t("perm_screen_hint") : "";
    }
    if ($("permAxHint")) {
      const needAx = !perms.checking && perms.accessibility === false;
      $("permAxHint").hidden = !needAx;
      $("permAxHint").textContent = needAx ? t("perm_ax_hint") : "";
    }
    if ($("voiceInstallFeedback")) {
      $("voiceInstallFeedback").textContent = vi.status === "error" || vi.status === "installing" ? vi.detail || "" : "";
    }
    const list = $("permList");
    list.innerHTML = "";
    rows.forEach((r) => {
      const li = document.createElement("li");
      li.className = "perm-row";
      if (r.isVoice) li.dataset.voiceSetup = "";
      li.innerHTML = `<span></span><span class="pr"></span>`;
      li.querySelector("span:first-child").textContent = r.name;
      const right = li.querySelector(".pr");
      if (perms.checking && r.pane) {
        right.textContent = t("perm_checking");
      } else if (r.ok) {
        right.innerHTML = `<span class="badge-ok">${t("perm_ok")}</span>`;
      } else if (r.pane) {
        const b = document.createElement("button");
        b.type = "button";
        b.className = "chip-btn";
        b.textContent = t("perm_open");
        b.addEventListener("click", () =>
          api("/api/action", { method: "POST", body: { action: "open_privacy", pane: r.pane } })
        );
        right.appendChild(b);
      } else if (r.isVoice) {
        if (vi.status === "installing") {
          right.innerHTML = `<span class="badge-amber">${t("voice_installing")}</span>`;
        } else {
          const b = document.createElement("button");
          b.type = "button";
          b.className = "chip-btn coral-tint";
          b.textContent = vi.status === "error" ? t("btn_retry") : t("btn_install_voice");
          b.addEventListener("click", async () => {
            b.disabled = true;
            b.textContent = t("voice_installing");
            await api("/api/action", { method: "POST", body: { action: "install_voice" } });
            loadAll(false);
          });
          right.appendChild(b);
        }
      } else {
        right.innerHTML = `<span class="muted">${t("perm_opt")}</span>`;
      }
      list.appendChild(li);
    });
  }

  // A native focus hint is valid for one popover opening. Polling never
  // upgrades an arbitrary first item into a new target after a window disappears.
  let openingTarget = null;
  let automatic = null;
  let manual = false;
  let pendingSelection = false;

  window.reflexDiveDidOpen = (id, pid) => {
    openingTarget = Number.isSafeInteger(id) && id > 0 && Number.isSafeInteger(pid) && pid > 0
      ? { id: String(id), pid } : null;
    if (!manual && !taskPanel.bound) {
      selectedWindow = $("selTargetWindow").value = "";
      automatic = null;
      pendingSelection = Boolean(openingTarget);
      taskPanel.targetChanged();
    }
    return loadAll(false);
  };

  function renderWindows(windows, owners = {}) {
    const sel = $("selTargetWindow");
    const previous = sel.selectedOptions[0];
    const available = Array.isArray(windows);
    const choices = (available ? windows : []).filter(w => Number.isSafeInteger(w.window_id) && w.window_id > 0);
    const valid = hint => hint && owners[hint.id] === hint.pid &&
      choices.some(w => String(w.window_id) === hint.id);
    if (!valid(openingTarget)) openingTarget = null;
    if (pendingSelection && !manual && !taskPanel.bound) {
      automatic = openingTarget;
      selectedWindow = automatic?.id || "";
    }
    pendingSelection = false;
    const lost = automatic && !valid(automatic);
    if (lost) automatic = null;
    sel.options[0].textContent = t(openingTarget ? "window_follow" : "window_label");
    const names = choices.map(w =>
      [automatic?.id === String(w.window_id) ? t("window_auto") : "", w.app_name, w.title, "#" + w.window_id]
        .filter(Boolean).join(" · "));

    const unchanged = sel.options.length === choices.length + 1 && choices.every((w, i) =>
      sel.options[i + 1].value === String(w.window_id) && sel.options[i + 1].textContent === names[i]
    );
    if (!unchanged) {
      sel.options.length = 1;
      choices.forEach((w, i) => sel.appendChild(new Option(names[i], String(w.window_id))));
    }
    sel.value = selectedWindow;
    if (!available || lost || sel.selectedIndex < 0) {
      manual = false;
      automatic = null;
      selectedWindow = sel.value = "";
      taskPanel.targetChanged(available ? "task_window_closed" : "task_windows_error");
    } else if (selectedWindow && previous?.value === selectedWindow &&
               previous.textContent !== sel.selectedOptions[0].textContent) {
      taskPanel.targetChanged();
    }
    sel.title = sel.selectedOptions[0]?.textContent || "";
  }

  $("selTargetWindow").addEventListener("change", (e) => {
    selectedWindow = e.target.value;
    manual = Boolean(selectedWindow);
    automatic = null;
    pendingSelection = !manual && Boolean(openingTarget);
    e.target.title = e.target.selectedOptions[0]?.textContent || "";
    taskPanel.targetChanged();
    if (openingTarget) loadAll(false);
  });

  function renderHealth() {
    const activeCount = Object.keys(state.active || {}).length + Number(taskBusy);
    const dot = $("healthDot");
    const txt = $("healthText");
    if (activeCount > 0) {
      dot.dataset.state = "running";
      txt.textContent = t("status_running", activeCount);
    } else if (state.health.ok) {
      dot.dataset.state = "ok";
      txt.textContent = t("status_ready");
    } else {
      dot.dataset.state = "offline";
      txt.textContent = t("status_offline");
    }
  }

  function renderStatus(data) {
    state = data;
    const cfg = data.config;
    const active = data.active || {};
    $("versionLabel").textContent = `v${data.version}`;
    recommendedMlx = data.hardware.recommended_model || recommendedMlx;
    renderHealth();
    $("btnBridgeToggle").setAttribute("aria-pressed", String(Boolean(active.bridge)));
    $("btnBridgeToggle").textContent = active.bridge ? t("btn_bridge_stop") : t("btn_bridge");

    loadSettings(cfg);
    renderCliChoices();
    renderPermissions(data.permissions);
    renderChecklist(active);
  }

  let loadVersion = 0;
  async function loadAll(refresh = false) {
    const request = ++loadVersion;
    const requestedTask = taskPanel.version;
    try {
      const [st, winData, recData] = await Promise.all([
        api(`/api/status?refresh=${refresh ? "1" : "0"}`),
        api("/api/windows").catch(() => null),
        api("/api/recipes").catch(() => ({ recipes: [] })),
      ]);
      if (request !== loadVersion) return;
      communityRecipes = recData.recipes || [];
      renderStatus(st);
      renderWindows(winData?.windows, winData?.auto_owners);
      if (taskPanel.restore(st.current_task, requestedTask)) {
        const current = st.current_task;
        if (current.mode === "drive" || current.mode === "background") setExecMode(current.mode);
        automatic = null;
        manual = false;
        selectedWindow = String(current.window_id || "");
        renderWindows(winData?.windows, winData?.auto_owners);
        if (selectedWindow) taskPanel.targetChanged();
      }
    } catch (_e) {
      if (request !== loadVersion) return;
      renderWindows(null);
      $("healthDot").dataset.state = "offline";
      $("healthText").textContent = t("status_disconnected");
    }
  }

  /* Tap-to-Check Scene Handlers */
  document.querySelectorAll(".scene-row[data-scene]").forEach((row) => {
    row.addEventListener("click", async () => {
      const id = row.dataset.scene;
      try {
        // Stopping by name must work after a window closes, without toggling a new process on.
        const name = SCENE_ACTIVE_KEY[id];
        if (state?.active?.[name]) {
          await api("/api/action", { method: "POST", body: { action: "stop_recipe", name } });
          return loadAll(false);
        }
        if (id === "voice" && (taskBusy || openVoiceSetupIfNeeded())) return;
        const target = taskPanel.requireTarget();
        if (!target) return;
        if (id === "watch_restock") {
          await api("/api/action", {
            method: "POST",
            body: {
              action: "watch_toggle",
              key: "watch:restock",
              label: t("tag_watch_restock"),
              window: target,
              until: "页面出现有货、现货、加入购物车、立即购买或 In Stock",
              then: "点击加入购物车",
              speak: true,
            },
          });
        } else if (id === "watch_build") {
          await api("/api/action", {
            method: "POST",
            body: {
              action: "watch_toggle",
              key: "watch:build",
              label: t("tag_watch_build"),
              window: target,
              until: "出现 Build Passed、All tests passed、下载完成、100% 或 Ready",
              speak: true,
            },
          });
        } else if (id === "sweep") {
          await api("/api/action", { method: "POST", body: { action: "sweep_toggle", window: target } });
        } else if (id === "catch") {
          await api("/api/action", { method: "POST", body: { action: "catch_toggle", window: target } });
        } else if (id === "voice") {
          await api("/api/action", { method: "POST", body: { action: "voice_toggle", window: target } });
        }
        loadAll(false);
      } catch (err) {
        showLatest(String(err.message || ""), "amber");
      }
    });
  });

  $("btnToggleQuickAdd").addEventListener("click", () => {
    const row = $("quickAddRow");
    row.hidden = !row.hidden;
    if (!row.hidden) $("inpCustomWatch").focus();
  });

  $("btnAddCustomWatch").addEventListener("click", async () => {
    const cond = $("inpCustomWatch").value.trim();
    if (!cond) {
      $("inpCustomWatch").focus();
      return;
    }
    const target = taskPanel.requireTarget();
    if (!target) return;
    const key = `watch:custom_${Date.now().toString(36).slice(-4)}`;
    try {
      await api("/api/action", {
        method: "POST",
        body: { action: "watch_toggle", key, label: cond.slice(0, 22), window: target, until: cond, speak: true },
      });
    } catch (err) {
      showLatest(err.message, "amber");
      return;
    }
    $("inpCustomWatch").value = "";
    $("quickAddRow").hidden = true;
    loadAll(false);
  });

  async function runCapsule() {
    const q = $("quickInput").value.trim();
    if (!q) {
      $("quickInput").focus();
      return;
    }
    if (execMode !== "point") {
      showLatest("");
      return taskPanel.start({ goal: q });
    }
    const target = taskPanel.requireTarget();
    if (!target) return;
    showLatest(t("msg_pointing"), "amber");
    try {
      const body = { action: "point", query: q, window: target };
      const res = await api("/api/action", { method: "POST", body });
      const sec = res.ms != null ? `${(res.ms / 1000).toFixed(1)}s` : "";
      showLatest(res.found ? t("msg_pointed", res.label) : t("msg_not_found"), res.found ? "green" : "amber", sec);
      loadAll(false);
    } catch (err) {
      showLatest(err.message, "red");
    }
  }

  $("btnRunCapsule").addEventListener("click", runCapsule);
  $("quickInput").addEventListener("keydown", (e) => {
    if (e.key === "Enter" && !e.isComposing && !e.repeat) {
      e.preventDefault();
      runCapsule();
    }
  });

  $("statusPillBtn").addEventListener("click", () => {
    if (state && !state.health.ok) showView("settings");
    else loadAll(true);
  });

  $("btnVoiceToggle").addEventListener("click", async () => {
    if (openVoiceSetupIfNeeded()) return;
    showLatest("");
    await taskPanel.start({ voice: true });
  });

  $("stopAllBtn").addEventListener("click", async () => {
    try {
      await api("/api/action", { method: "POST", body: { action: "stop_all" } });
      taskPanel.stoppedAll();
      showLatest(t("msg_stopped_all"), "green");
    } catch (err) {
      showLatest(err.name === "TimeoutError" ? t("task_control_timeout") : err.message, "red");
    }
    await loadAll(false);
  });

  $("rngRisk").addEventListener("input", (e) => {
    markEdited();
    $("lblRiskSummary").textContent = Number(e.target.value).toFixed(2);
  });

  function invalid(id, message) {
    $(id).setAttribute("aria-invalid", "true");
    $(id).focus();
    feedback(t(message), true);
    return false;
  }

  function readService(slot, modelId, needsUrl, needsKey) {
    const url = $(slot.url).value.trim();
    const model = $(modelId).value.trim();
    if (needsUrl && !originOf(url)) return invalid(slot.url, "cfg_invalid_url");
    if (!model) return invalid(modelId, "cfg_missing_model");
    const key = $(slot.input).value.trim();
    const changed = originOf(settingsBase[slot.endpoint]) !== originOf(url);
    if (needsKey && ((key && slot.enteredAt && slot.enteredAt !== originOf(url)) ||
        (!key && !slot.remove && settingsBase[slot.saved] && changed))) {
      return invalid(slot.input, "cfg_replace_key");
    }
    return { url, model, key: slot.remove ? "" : key || "__KEEP__" };
  }

  function buildDecisionDraft() {
    const provider = $("selProviderPreset").value;
    const meta = PROVIDER_DEFAULTS[provider];
    const mlxMode = $("selMlxMode").value;
    const remote = meta.backend === "remote" || meta.backend === "auto";
    const decision = readService(decisionKey, "inpRemoteModel", provider !== "mlx" || mlxMode !== "inprocess", remote);
    if (!decision) return null;
    const patch = { backend: meta.backend };
    if (provider === "mlx") {
      patch.mlx_mode = mlxMode;
      patch.mlx_model = decision.model;
      if (mlxMode !== "inprocess") patch.mlx_url = decision.url;
    } else if (provider === "ollama") {
      patch.ollama_url = decision.url;
      patch.ollama_model = decision.model;
    } else {
      patch.remote_protocol = meta.protocol || settingsBase.remote_protocol || "auto";
      patch.reflex_url = decision.url;
      patch.reflex_model = decision.model;
      patch.api_key = decision.key;
    }
    return patch;
  }

  let testing = false;
  if ($("btnTestConfig")) {
    $("btnTestConfig").addEventListener("click", async () => {
      if (saving || testing) return;
      const draft = buildDecisionDraft();
      if (!draft) return;
      testing = true;
      $("btnTestConfig").disabled = true;
      $("btnSaveConfig").disabled = true;
      feedback(t("cfg_testing"));
      try {
        const res = await api("/api/test", { method: "POST", body: draft });
        if (res.ok) {
          const modelName = Array.isArray(res.models) && res.models.length ? String(res.models[0]) : "";
          feedback(t("msg_test_ok", Math.round(Number(res.ms || 0)), modelName));
        } else {
          feedback(t("msg_test_fail"), true);
        }
      } catch (err) {
        const message = /^Pair the environment API key/.test(err.message) ? "cfg_env_key_change" :
          /^Changing .* origin/.test(err.message) ? "cfg_replace_key" : null;
        feedback(message ? t(message) : err.message, true);
      } finally {
        testing = false;
        $("btnTestConfig").disabled = false;
        $("btnSaveConfig").disabled = saving;
      }
    });
  }

  $("btnSaveConfig").addEventListener("click", async () => {
    if (saving || testing) return;
    const decisionPatch = buildDecisionDraft();
    if (!decisionPatch) return;
    const patch = {
      ...decisionPatch, planner_provider: $("selPlanner").value, risk_threshold: Number($("rngRisk").value),
    };
    if (cliNames[patch.planner_provider] && patch.planner_provider !== state?.config?.planner_provider &&
        !cliAvailable(patch.planner_provider)) return invalid("selPlanner", "cfg_cli_unavailable");
    if (patch.planner_provider === "openai") {
      const planner = readService(plannerKey, "inpPlannerModel", true, true);
      if (!planner) return;
      patch.planner_url = planner.url;
      patch.planner_model = planner.model;
      patch.planner_api_key = planner.key;
    }

    const revision = draftRevision;
    saving = $("btnSaveConfig").disabled = true;
    if ($("btnTestConfig")) $("btnTestConfig").disabled = true;
    feedback(t("cfg_saving"));
    try {
      const res = await api("/api/config", { method: "POST", body: patch });
      loadVersion++; // Ignore any status request sent before this write.
      const newerDraft = revision !== draftRevision;
      dirty = newerDraft;
      saving = false;
      if (!newerDraft) {
        shownProvider = "";
        resetKey(decisionKey);
        resetKey(plannerKey);
      } else if (res.status?.config) {
        settingsBase = res.status.config;
      }
      if (res.status) renderStatus(res.status);
      feedback(t(newerDraft ? "cfg_unsaved" : res.status?.health?.ok ? "msg_connected" : "msg_saved"));
    } catch (err) {
      const message = /^Pair the environment API key/.test(err.message) ? "cfg_env_key_change" :
        /^Changing .* origin/.test(err.message) ? "cfg_replace_key" : null;
      feedback(message ? t(message) : err.message, true);
    } finally {
      saving = $("btnSaveConfig").disabled = false;
      if ($("btnTestConfig")) $("btnTestConfig").disabled = testing;
    }
  });

  $("yamlFileInput").addEventListener("change", async (e) => {
    const file = e.target.files && e.target.files[0];
    if (!file) return;
    try {
      const text = await file.text();
      const res = await api("/api/action", { method: "POST", body: { action: "import_recipe", yaml_text: text } });
      communityRecipes = res.recipes || communityRecipes;
      renderChecklist(state ? state.active : {});
      $("yamlFeedback").textContent = t("msg_yaml_imported", res.recipe.title);
    } catch (err) {
      $("yamlFeedback").textContent = err.message;
    }
  });

  $("btnBridgeToggle").addEventListener("click", async () => {
    await api("/api/action", { method: "POST", body: { action: "bridge_toggle", port: 8787 } });
    loadAll(false);
  });
  $("btnInstallCli").addEventListener("click", async () => {
    await api("/api/action", { method: "POST", body: { action: "install_cli" } });
    flashButton($("btnInstallCli"), t("btn_installed"));
  });
  $("btnOpenConfig").addEventListener("click", () => api("/api/action", { method: "POST", body: { action: "open_config" } }));
  $("btnOpenCaptures").addEventListener("click", () => api("/api/action", { method: "POST", body: { action: "open_captures" } }));

  /* ==================== APPLE-STYLE SPOTLIGHT COACHMARK TOUR ==================== */
  const TOUR_STEPS = [
    { view: "home", targetId: "topbarAnchor", titleKey: "tour_1_title", descKey: "tour_1_desc" },
    { view: "home", targetId: "capsuleAnchor", titleKey: "tour_2_title", descKey: "tour_2_desc" },
    { view: "home", targetId: "modeAnchor", titleKey: "tour_3_title", descKey: "tour_3_desc" },
    { view: "home", targetId: "checklistAnchor", titleKey: "tour_4_title", descKey: "tour_4_desc", tipKey: "tour_4_tip" },
    { view: "settings", targetId: "pickSectionAnchor", titleKey: "tour_5_title", descKey: "tour_5_desc" },
    { view: "settings", targetId: "permDisclosure", titleKey: "tour_6_title", descKey: "tour_6_desc", tipKey: "tour_6_tip", openPerm: true },
  ];

  function renderTourStep(idx) {
    if (idx < 0 || idx >= TOUR_STEPS.length) return;
    tourIndex = idx;
    const step = TOUR_STEPS[idx];
    showView(step.view);
    if (step.openPerm && $("permDisclosure")) {
      $("permDisclosure").open = true;
    }
    const overlay = $("tourOverlay");
    overlay.hidden = false;

    $("tourStepBadge").textContent = `${idx + 1} / ${TOUR_STEPS.length}`;
    $("tourTitle").textContent = t(step.titleKey);
    $("tourDesc").textContent = t(step.descKey);
    const tipEl = $("tourTip");
    if (step.tipKey) {
      tipEl.textContent = t(step.tipKey);
      tipEl.hidden = false;
    } else {
      tipEl.hidden = true;
    }

    $("btnTourPrev").hidden = idx === 0;
    $("btnTourNext").textContent = idx === TOUR_STEPS.length - 1 ? t("tour_done") : t("tour_next");

    const dots = $("tourDots");
    dots.innerHTML = "";
    TOUR_STEPS.forEach((_, i) => {
      const d = document.createElement("span");
      d.className = `tour-dot${i === idx ? " active" : ""}`;
      dots.appendChild(d);
    });

    window.requestAnimationFrame(() => {
      const target = $(step.targetId);
      const shellRect = $("appShell").getBoundingClientRect();
      if (!target) return;
      if (step.view === "settings" && target.scrollIntoView) {
        target.scrollIntoView({ block: "nearest" });
      }
      const r = target.getBoundingClientRect();
      const pad = 4;
      const top = Math.max(shellRect.top + 4, r.top - pad);
      const left = Math.max(shellRect.left + 6, r.left - pad);
      const width = Math.min(shellRect.width - 12, r.width + pad * 2);
      const maxH = Math.max(48, window.innerHeight - top - 8);
      const height = Math.min(maxH, r.height + pad * 2);

      const spot = $("tourSpotlight");
      spot.style.top = `${top}px`;
      spot.style.left = `${left}px`;
      spot.style.width = `${width}px`;
      spot.style.height = `${height}px`;

      const card = $("tourCard");
      const cardW = Math.min(344, shellRect.width - 24);
      card.style.width = `${cardW}px`;
      card.style.left = `${shellRect.left + (shellRect.width - cardW) / 2}px`;

      const cardH = card.offsetHeight || 168;
      const spaceBelow = window.innerHeight - (top + height);
      const spaceAbove = top - shellRect.top;
      let cardTop = top + height + 12;
      if (spaceBelow < cardH + 14 && spaceAbove >= spaceBelow) {
        cardTop = Math.max(shellRect.top + 8, top - cardH - 10);
      } else if (cardTop + cardH > window.innerHeight - 10) {
        cardTop = Math.max(shellRect.top + 8, window.innerHeight - cardH - 10);
      }
      card.style.top = `${cardTop}px`;
    });
  }

  function startTour(stepIdx = 0) {
    tourOpened = true;
    renderTourStep(Math.max(0, Math.min(TOUR_STEPS.length - 1, stepIdx)));
  }

  function closeTour() {
    tourIndex = -1;
    $("tourOverlay").hidden = true;
    showView("home");
  }

  const tourNoAutoShow = $("tourNoAutoShow");
  const tourPreferenceError = $("tourPreferenceError");

  async function loadTourPreference(defaultValue) {
    tourNoAutoShow.checked = !defaultValue;
    try {
      const preference = await api("/api/tour-preference");
      tourNoAutoShow.checked = !(preference.show_on_launch ?? defaultValue);
    } catch (_e) {
      // Retain the local default if the preference endpoint is unavailable.
    } finally {
      tourNoAutoShow.disabled = false;
    }
  }

  tourNoAutoShow.addEventListener("change", async () => {
    const showOnLaunch = !tourNoAutoShow.checked;
    tourNoAutoShow.disabled = true;
    tourPreferenceError.hidden = true;
    try {
      await api("/api/tour-preference", {
        method: "POST",
        body: { show_on_launch: showOnLaunch },
        keepalive: true,
      });
    } catch (_e) {
      tourNoAutoShow.checked = showOnLaunch;
      tourPreferenceError.hidden = false;
    } finally {
      tourNoAutoShow.disabled = false;
      if (tourIndex >= 0) renderTourStep(tourIndex);
    }
  });

  if ($("btnOpenTour")) $("btnOpenTour").addEventListener("click", () => startTour(0));
  if ($("btnReplayTour")) $("btnReplayTour").addEventListener("click", () => startTour(0));
  if ($("btnTourSkip")) $("btnTourSkip").addEventListener("click", closeTour);
  if ($("btnTourPrev")) $("btnTourPrev").addEventListener("click", () => renderTourStep(tourIndex - 1));
  if ($("btnTourNext")) {
    $("btnTourNext").addEventListener("click", () => {
      if (tourIndex >= TOUR_STEPS.length - 1) closeTour();
      else renderTourStep(tourIndex + 1);
    });
  }
  window.addEventListener("resize", () => {
    if (tourIndex >= 0) renderTourStep(tourIndex);
  });

  // Boot & Auto-Detect Language (URL ?lang= > localStorage > browser navigator.language)
  if (params.get("mode") === "popover") $("appShell").classList.add("popover-mode");
  if (params.get("view") === "settings") showView("settings");

  const urlLang = (params.get("lang") || "").toLowerCase().slice(0, 2);
  let savedLang = "";
  let tourDone = "";
  try {
    savedLang = window.localStorage.getItem("rdive_lang") || "";
    tourDone = window.localStorage.getItem("rdive_tour_done") || "";
  } catch (_e) {}
  const navLang = (navigator.language || "zh").toLowerCase().slice(0, 2);
  const initialLang = I18N[urlLang] ? urlLang : I18N[savedLang] ? savedLang : I18N[navLang] ? navLang : "en";

  applyLanguage(initialLang);
  setExecMode("background");
  loadAll(true);

  const tourParam = params.get("tour");
  const tourPreferenceReady = loadTourPreference(!tourDone);
  if (tourParam && tourParam !== "0") {
    const stepNum = Math.max(1, parseInt(tourParam, 10) || 1);
    window.setTimeout(() => startTour(stepNum - 1), 220);
  } else if (tourParam !== "0" && params.get("view") !== "settings") {
    window.setTimeout(async () => {
      await tourPreferenceReady;
      if (!tourOpened && $("appShell").dataset.view !== "settings" && !tourNoAutoShow.checked) startTour(0);
    }, 320);
  }

  window.setInterval(() => loadAll(false), 4500);
})();
