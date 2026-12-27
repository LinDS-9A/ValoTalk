// 桥接：JS 调 Python。window.pywebview 是页面加载后由 PyWebView 注入的，
// 必须每次调用时再取 api，不能在加载时缓存（那时还没注入）。
function api() {
  return window.pywebview && window.pywebview.api;
}

async function call(name, ...args) {
  const a = api();
  if (!a || typeof a[name] !== "function") return null;
  try { return await a[name](...args); } catch (e) { console.error(name, e); return null; }
}

const $ = (id) => document.getElementById(id);
let voiceOn = true;

// 后端主动推送：选区框选结束后刷新区域标签
window.onRegionPicked = function (r) {
  if (r && $("region-label")) $("region-label").textContent = r.text;
};

// 后端主动推送：按键检测结果
window.onProbe = function (r) {
  if (!r) return;
  const vkEl = $("probe-vk"), hintEl = $("probe-hint"), mouseEl = $("probe-mouse");
  if (r.kind === "timeout") {
    if (vkEl) vkEl.textContent = "超时，已停止";
    return;
  }
  if (r.kind === "done") return;
  const hex = "0x" + r.vk.toString(16).toUpperCase().padStart(2, "0");
  if (vkEl) vkEl.textContent = `VK ${hex}  (${r.name})`;
  if (hintEl) hintEl.textContent = r.hint || "";
  if (r.kind === "mouse" && mouseEl) mouseEl.textContent = "鼠标钩子：捕获到 " + r.name + " ✓";
};

// ---- 状态 / 日志 ----
function renderState(s) {
  if (!s) return;
  const st = $("state");
  if (st) {
    st.textContent = s.status || "● 未启动";
    st.style.color = s.status_color || "#1D1D1F";
  }
  if ($("meter")) $("meter").textContent = s.meter || "";

  const log = $("log");
  if (log) {
    const txt = (s.log_tail || []).join("\n");
    if (log.textContent !== txt) {
      log.textContent = txt;
      log.scrollTop = log.scrollHeight;
    }
  }

  const running = !!s.running;
  $("btn-start").hidden = running;
  $("btn-stop").hidden = !running;
}

// ---- 配置项 ----
// 下拉：kind → 控件 id
const DEVICE_SEL = { game: "sel-game", mic: "sel-mic", tts: "sel-tts" };
const FLAG_IDS = ["team", "me", "chat", "orig", "through", "cpu", "clip"];
function fillSelect(sel, options, value) {
  if (!sel) return;
  sel.textContent = "";
  for (const opt of options || []) {
    const o = document.createElement("option");
    o.value = opt; o.textContent = opt;
    sel.appendChild(o);
  }
  if (value) sel.value = value;
}

function setToggle(btn, on) {
  btn.classList.toggle("on", !!on);
  btn.setAttribute("aria-checked", on ? "true" : "false");
}

function esc(s) {
  return String(s == null ? "" : s).replace(/[&<>"']/g, (c) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  }[c]));
}
function hostOf(u) { return (u || "").replace(/^https?:\/\//, "").split("/")[0]; }

// ---- 分页 ----
function showPage(key) {
  document.querySelectorAll(".page").forEach((p) => { p.hidden = (p.id !== "page-" + key); });
  document.querySelectorAll(".dock-item").forEach((x) => x.classList.toggle("active", x.dataset.page === key));
}

// ---- 模型配置库 ----
function renderProfiles(p) {
  if (!p) return;
  const list = $("prof-list");
  list.textContent = "";
  if (!p.profiles.length) {
    list.innerHTML = '<div class="p-host">还没有配置，在下面填一条</div>';
  }
  const asrName = p.asr.profile, llmName = p.llm.profile;
  for (const it of p.profiles) {
    let mark = "";
    if (it.name === asrName && it.name === llmName) mark = "识别+LLM";
    else if (it.name === asrName) mark = "识别";
    else if (it.name === llmName) mark = "LLM";
    const row = document.createElement("div");
    row.className = "prof-row";
    row.innerHTML =
      '<span class="p-name">' + esc(it.name) + '</span>' +
      '<span class="p-host">' + esc(hostOf(it.base_url)) + '</span>' +
      '<span class="p-key">' + (it.has_key ? "有 key" : "无 key") + '</span>' +
      (mark ? '<span class="p-mark">' + esc(mark) + '</span>' : "");
    const del = document.createElement("button");
    del.className = "btn p-del";
    del.textContent = "删";
    del.onclick = async () => { await call("del_profile", it.name); refreshProfiles(); };
    row.appendChild(del);
    list.appendChild(row);
  }

  fillSelect($("pick-asr"), p.names, p.asr.profile);
  fillSelect($("pick-llm"), p.names, p.llm.profile);
  $("pick-asr-model").value = p.asr.model || "";
  $("pick-llm-model").value = p.llm.model || "";
  setToggle($("pick-asr-on"), p.asr.enabled);
  setToggle($("pick-llm-on"), p.llm.enabled);
}

function currentPick(kind) {
  return {
    profile: $("pick-" + kind).value,
    model: $("pick-" + kind + "-model").value,
    enabled: $("pick-" + kind + "-on").classList.contains("on"),
  };
}

async function commitPick(kind) {
  const c = currentPick(kind);
  await call("set_pick", kind, c.profile, c.model, c.enabled);
  refreshProfiles();
}

async function refreshProfiles() {
  renderProfiles(await call("get_profiles"));
}

// ---- 热键配置 ----
async function refreshHotkeys() {
  const h = await call("get_hotkeys");
  const box = $("hk-list");
  if (!h || !box) return;
  box.textContent = "";
  for (const it of h.items) {
    const row = document.createElement("div");
 row.className = "row hk-row" + (it.voice ? " voice-only" : "");
    const label = document.createElement("span");
    label.className = "hk-label";
    label.textContent = it.label;
    const sel = document.createElement("select");
    sel.className = "sel";
    sel.id = "hk-" + it.key;
    for (const c of h.choices) {
      const o = document.createElement("option");
      o.value = c; o.textContent = c;
      sel.appendChild(o);
    }
    sel.value = it.value;
    sel.onchange = async () => {
      const r = await call("set_hotkey", it.key, sel.value);
      refreshHotkeys();
    };
    row.appendChild(label);
    row.appendChild(sel);
    box.appendChild(row);
  }
  document.querySelectorAll("#hk-list .voice-only").forEach((el) =>
    el.classList.toggle("hidden", !voiceOn));
}

function openProbe() {
  $("dlg-probe").hidden = false;
  $("probe-vk").textContent = "等待按键…";
  $("probe-hint").textContent = "";
  $("probe-mouse").textContent = "";
  call("start_key_probe");
}

function closeProbe() {
  call("stop_key_probe");
  $("dlg-probe").hidden = true;
}

// ---- 字幕字号 / 位置 ----
async function refreshSubtitle() {
  const s = await call("get_subtitle");
  if (!s) return;
  $("sub-font").textContent = s.font_size;
  $("sub-pos").textContent = s.x < 0 ? "自动" : `${s.x},${s.y}`;
}

// ---- 关于页 ----
const RENDER_LABEL = { lite: "简约（省资源）", glass: "毛玻璃（好看）" };
const CHANNEL_LABEL = { stable: "正式版", beta: "Beta版", lite: "轻量版" };
const CLOSE_LABEL = { quit: "退出程序", hide: "隐藏到托盘" };

function applyRenderMode(mode) {
  const lite = mode === "lite";
  document.body.classList.toggle("mode-lite", lite);
  document.body.classList.toggle("mode-glass", !lite);
}

// 常驻公告条：短文居中整行显示，长文由 CSS 限制高度后纵向滚动
function applyAnnounce(text) {
  const ann = $("about-announce");
  if (!ann) return;
  if (text) { ann.hidden = false; ann.textContent = text; }
  else { ann.hidden = true; }
}
async function refreshAnnounce() {
  const a = await call("get_announce");
  if (a && typeof a.announce === "string") applyAnnounce(a.announce);
}

async function refreshAbout() {
  const a = await call("get_about");
  if (!a) return;
  $("about-ver").textContent = `v${a.version} · 无畏契约实时语音/聊天翻译`;
  $("ver").textContent = `v${a.version}`;
  $("about-badge").hidden = !a.prerelease;
  $("sel-render").value = RENDER_LABEL[a.render_mode] || RENDER_LABEL.lite;
  applyRenderMode(a.render_mode);
  $("sel-channel").value = CHANNEL_LABEL[a.channel] || CHANNEL_LABEL.stable;
  $("sel-close-action").value = CLOSE_LABEL[a.close_action] || CLOSE_LABEL.quit;
  setToggle($("flag-voice"), a.voice_enabled);
  setToggle($("flag-fallback"), !!a.cloud_fallback);

  applyAnnounce(a.announce);

  const sp = $("sponsor-box");
  sp.hidden = !a.sponsor_exists;
  if (a.sponsor_exists) {
    $("sponsor-img").src = a.sponsor_url || "assets/sponsor.png";
  }

  const groupBtn = $("btn-about-group");
  if (groupBtn) {
    groupBtn.disabled = !a.qq_qr_exists;
    const big = $("group-big");
    if (big && a.qq_qr_url) big.src = a.qq_qr_url;
  }

  const list = $("thanks-list");
  list.textContent = "";
  const t = a.thanks;
  if (t && t.people && t.people.length) {
    const title = document.createElement("div");
    title.className = "t-title";
    title.textContent = t.title || "感谢名单";
    list.appendChild(title);
 for (const p of t.people) {
      const line = document.createElement("div");
      line.textContent = p.note ? `${p.name}（${p.note}）` : p.name;
      list.appendChild(line);
    }
  }

  document.querySelectorAll(".voice-only").forEach((el) =>
    el.classList.toggle("hidden", !a.voice_enabled));
}

// ---- 更新弹窗 ----
let updTimer = null;

function openUpdate() {
  $("dlg-update").hidden = false;
  renderUpdate({ state: "checking", current: "", info: null, pct: 0, label: "", error: "" });
  call("check_update");
  if (updTimer) clearInterval(updTimer);
  updTimer = setInterval(async () => {
    const s = await call("update_status");
    if (s) renderUpdate(s);
  }, 400);
}

function closeUpdate() {
  if (updTimer) { clearInterval(updTimer); updTimer = null; }
  $("dlg-update").hidden = true;
}

function renderUpdate(s) {
  const cur = s.current || "";
  const info = s.info || {};
  const title = $("upd-title"), ver = $("upd-ver"), icon = $("upd-icon"),
    warn = $("upd-warn"), notes = $("upd-notes"),
    progWrap = $("upd-prog-wrap"), prog = $("upd-prog"),
    progLabel = $("upd-prog-label"), hint = $("upd-hint"),
    later = $("upd-later"), now = $("upd-now");
  const st = s.state;
  title.textContent = ""; ver.textContent = "";
  hint.textContent = ""; hint.classList.remove("err");
  warn.hidden = true; progWrap.hidden = true;
  now.disabled = false; later.disabled = false;

  if (st === "checking") {
    icon.textContent = "⏳"; title.textContent = "检查更新";
    ver.textContent = cur ? "v" + cur : "";
    notes.textContent = "正在连接更新服务器…";
    later.hidden = true; now.hidden = true;
  } else if (st === "new") {
    icon.textContent = "🎉"; title.textContent = "发现新版本";
    ver.textContent = `v${cur} → v${info.version}`;
    warn.hidden = !info.prerelease;
    notes.textContent = info.notes || "这个版本修复了一些问题、优化了体验。";
    now.hidden = false; later.hidden = false;
    now.textContent = "立即更新"; later.textContent = "下次再说";
  } else if (st === "downloading") {
    icon.textContent = "🎉"; title.textContent = "下载更新";
    ver.textContent = info.version ? `v${cur} → v${info.version}` : "";
    progWrap.hidden = false;
    prog.style.width = (s.pct || 0) + "%";
    progLabel.textContent = s.label || "";
    hint.textContent = "正在下载…";
    now.textContent = "取消"; later.disabled = true;
  } else if (st === "applying") {
    icon.textContent = "🎉"; title.textContent = "应用更新";
    progWrap.hidden = false;
    prog.style.width = "100%"; progLabel.textContent = s.label || "";
    hint.textContent = "正在覆盖文件…";
    now.hidden = true; later.disabled = true;
  } else if (st === "done") {
    icon.textContent = "✓"; title.textContent = "更新完成";
    ver.textContent = info.version ? "v" + info.version : "";
    if (s.frozen) {
      notes.textContent = `新版本 v${info.version} 已暂存。点「立即重启」关闭并自动替换安装包。`;
      now.textContent = "立即重启";
    } else {
      notes.textContent = `已更新到 v${info.version}，备份保存在 cache/update/backup/。点「立即重启」关闭并重新打开。`;
      now.textContent = "立即重启";
    }
    now.hidden = false; later.hidden = true;
  } else if (st === "failed") {
    icon.textContent = "✕"; title.textContent = "更新失败";
    notes.textContent = s.error || "下载/覆盖失败，稍后再试。";
    hint.classList.add("err"); hint.textContent = s.error || "";
    now.textContent = "重试"; later.hidden = false; later.textContent = "下次再说";
  } else if (st === "latest") {
    icon.textContent = "✓"; title.textContent = "已是最新版本";
    ver.textContent = cur ? "v" + cur : "";
    notes.textContent = `当前版本 v${cur}，没有可用的更新。`;
    now.hidden = true; later.hidden = false; later.textContent = "确定";
  } else if (st === "fail") {
    icon.textContent = "✕"; title.textContent = "检查失败";
    notes.textContent = (s.error || "可能是网络问题，稍后再试。") + "\n\n也可以到 GitHub Releases 页面手动下载最新版。";
    now.hidden = true; later.hidden = false; later.textContent = "确定";
  }
}

async function updNow() {
  const s = await call("update_status");
  if (!s) return;
  const st = s.state;
  if (st === "downloading") { await call("update_cancel"); return; }
  if (st === "done") {
    await call("update_restart");
    return;
  }
  if (st === "new" || st === "failed") { await call("update_now"); }
}

async function updLater() {
  const s = await call("update_status");
  if (s && (s.state === "new" || s.state === "failed")) { await call("update_later"); }
  closeUpdate();
}

function applySettings(cfg) {
  if (!cfg) return;

  // 设备下拉
  for (const kind of Object.keys(DEVICE_SEL)) {
    const dev = cfg.devices && cfg.devices[kind];
    if (dev) fillSelect($(DEVICE_SEL[kind]), dev.options, dev.value);
  }
  fillSelect($("sel-server"), cfg.server && cfg.server.options, cfg.server && cfg.server.value);
  fillSelect($("sel-model"), cfg.model_options, cfg.model);
  fillSelect($("sel-voice"), cfg.voice && cfg.voice.options, cfg.voice && cfg.voice.value);
  fillSelect($("sel-style"), cfg.style && cfg.style.options, cfg.style && cfg.style.value);
  fillSelect($("sel-ocr"), cfg.ocr_speed && cfg.ocr_speed.options, cfg.ocr_speed && cfg.ocr_speed.value);

  // 语音关闭时隐藏 TTS 输出 / 音色 / 风格 / 试听
  voiceOn = cfg.voice_enabled !== false;
  $("row-tts").classList.toggle("hidden", !voiceOn);
  $("row-voice").classList.toggle("hidden", !voiceOn);
  $("row-style").classList.toggle("hidden", !voiceOn);
  $("btn-preview").classList.toggle("hidden", !voiceOn);

  // 开关
  const flags = cfg.flags || {};
  for (const name of FLAG_IDS) {
    const btn = $("flag-" + name);
    if (btn) setToggle(btn, flags[name]);
  }

  // 遥控
  const remote = cfg.remote || {};
  const remBtn = $("flag-remote");
  if (remBtn) setToggle(remBtn, remote.enabled);
  $("remote-box").hidden = !remote.enabled;
  if (remote.enabled && remote.url) {
    $("remote-addr").textContent = remote.url.replace("http://", "");
  }

  // 聊天区域框选：仅在聊天翻译开启时显示
  const region = cfg.region || {};
  const regionRow = $("region-row");
  if (regionRow) regionRow.hidden = !flags.chat;
  const regionLabel = $("region-label");
  if (regionLabel && region.text) regionLabel.textContent = region.text;
}

async function refreshSettings() {
  applySettings(await call("get_settings"));
}

// ---- 事件绑定（只绑一次）----
function bindClick(id, fn) {
  const e = $(id);
  if (!e) { console.warn("缺少控件#" + id); return; }
  e.onclick = fn;
}
function bindChange(id, fn) {
  const e = $(id);
  if (!e) { console.warn("缺少控件#" + id); return; }
  e.onchange = fn;
}

function bindEvents() {
  bindClick("btn-start", async () => { await call("start"); refresh(); });
  bindClick("btn-stop", async () => { await call("stop"); refresh(); });
  bindClick("btn-close", async () => { await call("close_app"); });
  bindClick("btn-update", () => openUpdate());
  bindClick("btn-refresh", async () => { await call("refresh_devices"); refreshSettings(); });
  bindClick("btn-detect", () => call("detect_devices"));
  bindClick("btn-preview", () => call("preview_voice"));

  for (const [kind, id] of Object.entries(DEVICE_SEL)) {
    bindChange(id, (e) => call("set_device", kind, e.target.value));
  }
  bindChange("sel-server", (e) => call("set_server", e.target.value));
  bindChange("sel-model", (e) => call("set_model", e.target.value));
  bindChange("sel-voice", (e) => call("set_voice_label", e.target.value));
  bindChange("sel-style", (e) => call("set_style", e.target.value));
  bindChange("sel-ocr", (e) => call("set_ocr_speed", e.target.value));

  for (const name of FLAG_IDS) {
    bindClick("flag-" + name, async (e) => {
      const btn = e.currentTarget;
      const next = !btn.classList.contains("on");
      setToggle(btn, next);
      await call("set_flag", name, next);
      if (name === "chat") {
        const row = $("region-row");
        if (row) row.hidden = !next;
      }
    });
  }

  // 遥控：开关走独立通道；二维码按需生成
  bindClick("flag-remote", async (e) => {
    const btn = e.currentTarget;
    const next = !btn.classList.contains("on");
    setToggle(btn, next);
    await call("set_remote", next);
    refreshSettings();
  });
  // 聊天区域框选：结果由后端画完后主动推送（onRegionPicked）
  bindClick("btn-pick-region", () => call("pick_region"));

  bindClick("btn-probe", openProbe);
  bindClick("probe-close", closeProbe);

  bindClick("btn-qr", async () => {
    const r = await call("get_remote_qr");
    const box = $("qr-box");
    if (!box) return;
    if (r && r.ok) {
      box.innerHTML = '<img src="' + r.data_url + '">';
    } else {
      box.textContent = (r && r.error) || "二维码生成失败";
    }
  });

  // 模型配置库
  bindClick("prof-add", async () => {
    const r = await call("add_profile",
      $("prof-name").value, $("prof-url").value, $("prof-key").value);
    if (r && r.ok) {
      $("prof-name").value = ""; $("prof-url").value = ""; $("prof-key").value = "";
    }
    refreshProfiles();
  });
  for (const kind of ["asr", "llm"]) {
    bindChange("pick-" + kind, () => commitPick(kind));
    bindChange("pick-" + kind + "-model", () => commitPick(kind));
    bindClick("pick-" + kind + "-on", async (e) => {
      const b = e.currentTarget;
      setToggle(b, !b.classList.contains("on"));
      commitPick(kind);
    });
  }

  // 字幕字号 / 位置
  bindClick("sub-minus", async () => { await call("adj_font", -1); refreshSubtitle(); });
  bindClick("sub-plus", async () => { await call("adj_font", 1); refreshSubtitle(); });
  for (const [id, dir] of [["sub-up", "up"], ["sub-down", "down"],
                            ["sub-left", "left"], ["sub-right", "right"]]) {
    bindClick(id, async () => { await call("nudge", dir); refreshSubtitle(); });
  }
  bindClick("sub-reset", async () => { await call("reset_subtitle_pos"); refreshSubtitle(); });

  // 关于页
  bindChange("sel-render", (e) => { applyRenderMode(e.target.value.includes("简约") ? "lite" : "glass"); call("set_render_mode", e.target.value); });
  bindChange("sel-channel", (e) => call("set_channel", e.target.value));
  bindChange("sel-close-action", (e) => call("set_close_action", e.target.value));
  bindClick("flag-voice", async (e) => {
    const b = e.currentTarget;
    setToggle(b, !b.classList.contains("on"));
    await call("set_voice", b.classList.contains("on"));
    refreshSettings();
    refreshAbout();
  });
  bindClick("flag-fallback", async (e) => {
    const b = e.currentTarget;
    setToggle(b, !b.classList.contains("on"));
    await call("set_fallback", b.classList.contains("on"));
  });
  bindClick("btn-about-update", () => openUpdate());
  bindClick("btn-about-github", () => call("open_github"));
  bindClick("btn-about-site", () => call("open_website"));
  bindClick("btn-about-group", () => {
    const big = $("group-big");
    if (big && big.src) $("dlg-group").hidden = false;
  });
  bindClick("dlg-group", () => { $("dlg-group").hidden = true; });
  bindClick("btn-about-guide", () => call("open_guide"));
  bindClick("sponsor-img", () => {
    const big = $("sponsor-big");
    if (!big) return;
    big.src = $("sponsor-img").src;
    $("dlg-sponsor").hidden = false;
  });
  bindClick("dlg-sponsor", () => { $("dlg-sponsor").hidden = true; });
  bindClick("upd-now", updNow);
  bindClick("upd-later", updLater);

  document.querySelectorAll(".dock-item").forEach((btn) => {
    btn.onclick = () => {
      showPage(btn.dataset.page);
      call("show_page", btn.dataset.page);
      if (btn.dataset.page === "cfg") { refreshProfiles(); refreshHotkeys(); refreshSubtitle(); }
      if (btn.dataset.page === "about") refreshAbout();
    };
  });
}

async function refresh() {
  renderState(await call("get_state"));
}

// 等桥接就绪后再拉配置；就绪前先刷新一次状态，之后定时轮询。
window.addEventListener("pywebviewready", () => { bindEvents(); refreshSettings(); refreshProfiles(); refreshHotkeys(); refreshSubtitle(); refreshAbout(); refreshAnnounce(); refresh(); });
setInterval(refresh, 500);
setInterval(refreshAnnounce, 5000);
bindEvents();
refreshSettings();
refreshProfiles();
refreshHotkeys();
refreshSubtitle();
refreshAbout();
refreshAnnounce();
refresh();
