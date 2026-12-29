(() => {
  "use strict";

  const $ = id => document.getElementById(id);
  let identity = {};
  const isOwner = () => !identity.role || identity.role === "owner";
  const roleNames = { owner: "Chủ", reviewer: "Người duyệt", viewer: "Người xem" };
  let invitation = location.hash.startsWith("#invite=") ? location.hash.slice(8) : "";
  if (invitation) history.replaceState(null, "", location.pathname);
  const batchDashboard = $("batch-dashboard");
  const costsDashboard = $("costs-dashboard");
  const secretsDashboard = $("secrets-dashboard");
  const detail = $("run-detail");
  const roundTemplate = $("run-round").cloneNode(true);
  const phone = matchMedia("(max-width: 767px)");
  const narrowNav = matchMedia("(max-width: 1199px)");
  const themeStorageKey = "listener-admin.theme";
  const sidebarStorageKey = "listener-admin.sidebar";
  const resourceMeta = {
    all: {
      title: "Key & cấu hình",
      subtitle: "Quản lý tập trung dự án, AI & Provider, key và lịch sử thay đổi."
    },
    projects: {
      title: "Dự án",
      subtitle: "Quản lý liên kết repo GitHub, nhóm Telegram nguồn, nhóm Ops và chế độ vận hành."
    },
    models: {
      title: "AI & Provider",
      subtitle: "Chọn model cho từng việc, quản lý tài khoản Codex và kết nối các hãng AI khác."
    },
    keys: {
      title: "Key & Secrets",
      subtitle: "Xem hạn dùng, thay mới hoặc khôi phục các key tích hợp và phiên Telegram."
    },
    history: {
      title: "Lịch sử",
      subtitle: "Ghi thay đổi key, tài khoản Codex, giá và model GĐ1. Không gồm model GĐ2, GĐ3 hay công tắc dự án."
    }
  };
  let currentTheme = "light";
  let sidebarCollapsed = false;
  let resourceTab = "all";
  const monitorKey = "listener-admin.monitor";
  let activeProjectId = "all";
  let switcherProjectData = null;
  let switcherProjectRequest = null;
  let projectCatalog = [];
  let boardSource = null;
  const timeFormat = new Intl.DateTimeFormat("vi-VN", {
    hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23"
  });
  const clockFormat = new Intl.DateTimeFormat("vi-VN", { hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
  const dayFormat = new Intl.DateTimeFormat("vi-VN", { day: "2-digit", month: "2-digit", year: "numeric" });
  const numberFormat = new Intl.NumberFormat("vi-VN");
  const decimalFormat = new Intl.NumberFormat("vi-VN", {
    minimumFractionDigits: 1, maximumFractionDigits: 1
  });
  const runLabels = new Map([
    ["READY", ["Tạo ticket", "ok"]], ["APPEND", ["Bổ sung ticket", "ok"]], ["NEED_INFO", ["Cần bổ sung", "need"]],
    ["HOLD", ["Tạm giữ", "hold"]], ["CHAT", ["Bỏ qua", "idle"]], ["ESCALATED", ["Cần kiểm tra", "danger"]],
    ["SUPERSEDED", ["Đã thay thế", "idle"]], ["CODE_REPRO", ["Tái hiện trên mã nguồn", "idle"]],
    ["MEDIA_ONLY", ["Chờ mô tả", "hold"]], ["RELATED", ["Có liên quan", "hold"]],
    ["APPEND_CLOSED", ["Ticket đã đóng", "hold"]], ["MULTI", ["Nhiều nhóm tin", "idle"]]
  ]);
  const actions = new Map([
    ["READY", "Sẵn sàng tạo ticket"],
    ["APPEND", "Bổ sung vào ticket hiện có"],
    ["NEED_INFO", "Hỏi thêm thông tin"],
    ["MEDIA_ONLY", "Chờ mô tả cho ảnh"],
    ["CHAT", "Bỏ qua tin nhắn"],
    ["HOLD", "Tạm giữ lượt xử lý"],
    ["ESCALATED", "Báo cho nhóm vận hành"],
    ["SUPERSEDED", "Đã thay thế"],
    ["CODE_REPRO", "Kiểm tra cách tái hiện lỗi trên mã nguồn (chỉ đọc)"],
    ["MULTI", "Xử lý theo quyết định của từng nhóm tin"],
    ["RELATED", "Liên quan đến ticket khác"], ["APPEND_CLOSED", "Bổ sung vào ticket đã đóng"],
    ["NEED", "Cần thêm thông tin"], ["ESC", "Cần người xử lý"], ["ESCALATE", "Cần người xử lý"],
    ["STATUS", "Trả lời về tiến độ"], ["ANALYZE", "Phân tích yêu cầu"],
    ["LIFECYCLE_QUESTION", "Hỏi thêm về ticket đã đóng"]
  ]);
  const batchStates = new Map([
    ["collecting", "Đang gom"], ["queued", "Chờ xử lý"], ["processing", "Đang xử lý"],
    ["finished", "Đã xử lý"], ["interrupted", "Bị gián đoạn"]
  ]);
  const messageDecisions = new Map([
    ["queued", "Chờ xử lý"], ["classifying", "Đang phân loại"], ["in_case", "Đã đưa vào hồ sơ"],
    ["pending", "Chờ kết quả ghi ticket"], ["pending_review", "Chờ xem xét"], ["needs_human", "Cần người xử lý"],
    ["issue", "Đã tạo ticket"], ["followup", "Đã ghi bổ sung"], ["chat", "Bỏ qua tin nhắn"],
    ["noise", "Bỏ qua tin nhiễu"], ["duplicate", "Tin trùng"], ["error", "Lỗi xử lý"],
    ["created", "Đã tạo ticket"], ["dry_run_issue", "Thử tạo ticket"], ["dry_run_followup", "Thử ghi bổ sung"],
    ["context_pending", "Chờ thêm ngữ cảnh"], ["rate_limited", "Tạm giới hạn xử lý"]
  ]);
  const batchPollDelay = 2000;
  const savedTraceRefreshDelay = 30000;
  const batches = new Map();
  const batchRoundCache = new Map();
  const renderedBatchRounds = new WeakMap();
  let view = null;
  let batchId = null;
  let batchData = null;
  let batchDetailUpdated = 0;
  let messageId = null;
  let batchListOnPhone = true; // the list first, as on any phone
  let batchTimer;
  let batchPoll = null;
  let batchRefreshPending = false;
  let batchManualPending = false;
  let batchConnected = false;
  let batchUnavailable = false;
  let batchLastUpdate = null;
  let batchSources = null;
  let active = false;
  let session = 0;
  let nextBefore = null;
  let paused = false;
  let pausedAt = null;
  let stream = null;
  let streamTimer;
  let secretsRequest = null;
  let secretsTimer;
  let secretsSnapshot = null;
  let secretsData = null;
  let secretEditor = null;
  let openingSecretEditor = false;
  let secretPendingId = null;
  let secretSubmission = null;
  let secretLastDoneId = null;
  let secretAccepted = false;
  let secretRetryId = null;
  let secretWatch = null;
  let secretPollTimer;
  let secretPollDelay = 1000;
  let secretHistoryRequest = null;
  let costsDays = 7;
  let costsStage = "all";
  let costsSort = "cost";
  let costsRequest = null;
  let costsData = null;
  const sessionStates = new Map([
    ["queued", ["Chờ phân tích", "hold"]], ["running", ["Đang phân tích", "run"]],
    ["publishing", ["Đang ghi kết quả lên GitHub", "run"]], ["published", ["Đã đăng kết quả lên GitHub", "ok"]],
    ["done", ["Đã xong phiên phân tích", "ok"]], ["failed", ["GĐ2 gặp lỗi", "danger"]]
  ]);

  function sessionInfo(progress, stage = "gd2") {
    const { status, last_action: action, error } = progress;
    if (status === "queued" && action === "quota") return { label: "Chờ hạn mức", tone: "hold" };
    if (status === "failed" && (error === "cancelled" || action === "cancelled")) return { label: "Đã hủy", tone: "idle" };
    if (status === "running" && (progress.stage === "reproduce" || /^browser_/.test(action))) {
      return { label: "Đang tái hiện lỗi", tone: "run" };
    }
    const [label, tone] = sessionStates.get(status) || ["Chưa xác minh", "idle"];
    const fixing = { queued: "Đã duyệt, chờ sửa mã", running: "Đang sửa mã", done: "Đã xong phiên sửa mã", failed: "GĐ3 gặp lỗi" };
    return { label: stage === "gd3" && Object.hasOwn(fixing, status) ? fixing[status] : label, tone };
  }
  const secretIdKey = "listener-admin.secret-job";
  const codexTargetKey = "listener-admin.codex-choice-job";
  const secretIdPattern = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;

  function element(tag, className, value) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (value != null) node.textContent = value;
    return node;
  }

  // One control style for every select and model combobox (Design System "Select và Combobox").
  const controlRuler = document.createElement("canvas").getContext("2d");
  const controlSizes = new ResizeObserver(entries => entries.forEach(entry => syncControl(entry.target)));
  const wrappedControls = new WeakSet();

  function wrapControl(control) {
    if (wrappedControls.has(control)) return;
    wrappedControls.add(control);
    if (!control.closest(".control")) {
      const wrap = element("span", "control");
      control.before(wrap);
      wrap.append(control);
    }
    // A value written by script fires no event, so follow the assignment itself.
    const native = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(control), "value");
    Object.defineProperty(control, "value", {
      configurable: true,
      get() { return native.get.call(this); },
      set(value) {
        native.set.call(this, value);
        queueMicrotask(() => syncControl(this));
      }
    });
    if (control.tagName === "SELECT") new MutationObserver(() => syncControl(control)).observe(control, { childList: true });
    control.addEventListener(control.tagName === "SELECT" ? "change" : "input", () => syncControl(control));
    controlSizes.observe(control);
    syncControl(control);
  }

  // Show the whole value on its own line when the closed control has to clip it.
  function syncControl(control) {
    const wrap = control.closest(".control");
    if (!wrap) return;
    let full = wrap.nextElementSibling;
    if (!full?.classList.contains("control-full")) {
      full = element("span", "control-full");
      full.setAttribute("aria-hidden", "true");
      full.hidden = true;
      wrap.after(full);
    }
    const value = control.tagName === "SELECT" ? control.selectedOptions[0]?.text || "" : control.value;
    let clipped = false;
    if (value && control.clientWidth) {
      const style = getComputedStyle(control);
      controlRuler.font = style.fontWeight + " " + style.fontSize + " " + style.fontFamily;
      const room = control.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
      clipped = controlRuler.measureText(value).width > room - 1;
    }
    full.hidden = !clipped;
    setText(full, clipped ? value : "");
  }

  document.addEventListener("reset", event => setTimeout(() => {
    event.target.querySelectorAll(".control > select, .control > input").forEach(syncControl);
  }), true);

  function setStatus(node, message) {
    setText(node, message);
    node.hidden = !message;
  }

  function statusBadge(text, tone = "idle") {
    const tag = element("span", "badge delivery-tag", text);
    tag.dataset.tone = tone;
    return tag;
  }

  function actionButton(label, className, run, key) {
    const button = element("button", "action-btn" + (className ? " " + className : ""), label);
    button.type = "button";
    if (key) button.dataset.key = key;
    button.addEventListener("click", run);
    return button;
  }

  const deliveryButton = actionButton;
  const projectButton = (label, run) => actionButton(label, "", run);
  const deliveryTag = statusBadge;

  function emptyState(title, text, ...actions) {
    const box = element("div", "delivery-empty");
    box.append(element("h2", "", title), element("p", "agent-note", text));
    if (actions.length) {
      const row = element("div", "delivery-actions");
      row.append(...actions);
      box.append(row);
    }
    return box;
  }

  const deliveryEmpty = emptyState;

  function showNotice(node, { tone, text, action }) {
    tone = { busy: "run", success: "ok", error: "danger", warning: "need", warn: "need", neutral: "idle" }[tone] || tone || "idle";
    node.dataset.tone = tone;
    node.setAttribute("role", tone === "danger" ? "alert" : "status");
    setStatus(node, text);
    if (action && text) node.append(action);
    return node;
  }

  function setText(node, value) {
    if (node.textContent !== value) node.textContent = value;
  }

  function dateValue(value) {
    if (typeof value === "string" && value.trim()) return Date.parse(/^\d{4}-\d{2}-\d{2}$/.test(value) ? value + "T00:00" : value);
    return Number.isFinite(value) ? new Date(value * 1000).getTime() : NaN;
  }

  function dateTime(value, { timeOnly = false, dateOnly = false, seconds = false } = {}) {
    const ms = dateValue(value);
    if (!Number.isFinite(ms)) return "—";
    if (dateOnly) return dayFormat.format(ms);
    const hour = (seconds ? timeFormat : clockFormat).format(ms);
    return timeOnly ? hour : dayFormat.format(ms) + " " + hour;
  }

  const time = value => dateTime(value, { timeOnly: true, seconds: true });
  const clock = value => dateTime(value, { timeOnly: true });
  function shortClockDate(value) {
    const ms = dateValue(value);
    if (!Number.isFinite(ms)) return "";
    const parts = Object.fromEntries(dayFormat.formatToParts(ms).map(p => [p.type, p.value]));
    return clockFormat.format(ms) + "\u00a0" + parts.day + "/" + parts.month;
  }
  const stamp = dateTime;
  const secretDate = dateTime;
  const codexStamp = dateTime;

  function ago(value) {
    const minutes = Math.floor((Date.now() - dateValue(value)) / 60000);
    if (!Number.isFinite(minutes)) return "—";
    return minutes < 1 ? "vừa xong" : minutes < 60 ? minutes + " phút" : minutes < 1440 ? Math.floor(minutes / 60) + " giờ" : Math.floor(minutes / 1440) + " ngày";
  }

  function number(value) {
    return Number.isFinite(value) ? numberFormat.format(value) : "—";
  }

  function duration(ms) {
    return Number.isFinite(ms) ? decimalFormat.format(ms / 1000) + " s" : "";
  }

  function formatUsd(amount, mode = null) {
    if (!Number.isFinite(amount)) return "—";
    if (mode === "local") return "$0 (local)";
    if (amount === 0) return "$0";
    if (amount < 0) return "−" + formatUsd(-amount);
    if (amount < 0.0001) return "<$0.0001";
    return "$" + amount.toFixed(amount < 1 ? 4 : 2);
  }

  function formatCostShort(est) {
    if (!Number.isFinite(est?.cost_usd)) return "—";
    if (est.billing_mode === "zero" || est.billing_mode === "local") return formatUsd(0, est.billing_mode);
    const base = "~" + formatUsd(est.cost_usd);
    return est.billing_mode === "oauth_equivalent" ? base + " (quy đổi API)" : base;
  }

  function formatCompactTokens(value) {
    if (!Number.isFinite(value)) return "—";
    if (value >= 1_000_000) return (value / 1_000_000).toFixed(2) + "M";
    if (value >= 10_000) return (value / 1_000).toFixed(1) + "K";
    return number(value);
  }

  function join(...parts) {
    return parts.filter(value => value !== "" && value != null).join(" · ");
  }

  function badge(run) {
    return run.in_progress ? statusBadge("Đang chạy", "run")
      : statusBadge(...(runLabels.get(run.final_state) ?? [run.final_state || "—", "idle"]));
  }

  function chatLabel(run) {
    return run.chat_label || (run.chat_id == null ? "Nhóm —" : "Nhóm " + run.chat_id);
  }

  const batchCode = batch => /^[a-f0-9]{32}$/i.test(batch.batch_id) ? batch.batch_id.slice(0, 8) : batch.batch_id;
  const batchState = batch => batchStates.get(batch.status) || batch.status || "Chưa có kết quả";
  const batchIsOpen = batch => ["collecting", "queued", "processing"].includes(batch.status);

  function formatTime(node, seconds) {
    setText(node, time(seconds));
    const ms = dateValue(seconds);
    if (Number.isFinite(ms)) node.dateTime = new Date(ms).toISOString();
    else node.removeAttribute("datetime");
  }

  function reconcileRows(container, entries, keyOf, update, tag = "li") {
    const focused = document.activeElement;
    const existing = new Map([...container.children].map(node => [node.dataset.key, node]));
    let position = container.firstElementChild;
    for (const entry of entries) {
      const key = keyOf(entry);
      const node = existing.get(key) || element(tag);
      node.dataset.key = key;
      existing.delete(key);
      update(node, entry, key);
      if (node !== position) container.insertBefore(node, position);
      position = node.nextElementSibling;
    }
    for (const node of existing.values()) node.remove();
    if (container.contains(focused) && document.activeElement !== focused) focused.focus({ preventScroll: true });
  }

  function readStorage(key) {
    try {
      return localStorage.getItem(key);
    } catch {
      return null;
    }
  }

  function writeStorage(key, value) {
    try {
      localStorage.setItem(key, value);
    } catch {
      // Storage may be unavailable in restricted browser contexts.
    }
  }

  function applyTheme(theme) {
    const isDark = theme === "dark";
    currentTheme = isDark ? "dark" : "light";
    document.documentElement.dataset.theme = currentTheme;
    document.querySelector('meta[name="color-scheme"]')?.setAttribute("content", currentTheme);
    const label = isDark ? "Giao diện: Tối" : "Giao diện: Sáng";
    const toggle = $("theme-toggle");
    if (toggle) {
      toggle.title = isDark ? "Chuyển sang giao diện sáng" : "Chuyển sang giao diện tối";
      toggle.setAttribute("aria-label", toggle.title);
    }
    const loginToggle = $("login-theme-toggle");
    if (loginToggle) {
      loginToggle.setAttribute("aria-pressed", String(isDark));
      setText(loginToggle, label);
    }
    // The icon is the theme in use. An SVG has no .hidden property, only the attribute.
    $("theme-sun")?.toggleAttribute("hidden", isDark);
    $("theme-moon")?.toggleAttribute("hidden", !isDark);
    writeStorage(themeStorageKey, currentTheme);
  }

  function initTheme() {
    const saved = readStorage(themeStorageKey);
    applyTheme(saved === "dark" ? "dark" : "light");
  }

  function syncSidebarToggleAria() {
    const toggle = $("sidebar-toggle");
    if (!toggle) return;
    const expanded = narrowNav.matches
      ? document.body.classList.contains("sidebar-open")
      : !document.body.classList.contains("sidebar-collapsed");
    toggle.setAttribute("aria-expanded", String(expanded));
  }

  function closeSidebarDrawer() {
    document.body.classList.remove("sidebar-open");
    const backdrop = $("sidebar-backdrop");
    if (backdrop) backdrop.hidden = true;
    syncSidebarToggleAria();
  }

  function syncSidebarState() {
    if (narrowNav.matches) {
      document.body.classList.remove("sidebar-collapsed");
      closeSidebarDrawer();
    } else {
      closeSidebarDrawer();
      document.body.classList.toggle("sidebar-collapsed", sidebarCollapsed);
      syncSidebarToggleAria();
    }
  }

  function initSidebar() {
    sidebarCollapsed = readStorage(sidebarStorageKey) === "collapsed";
    syncSidebarState();
  }

  function normalizeSearch(value) {
    return String(value || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().trim();
  }

  const seenProjects = new Map(); // Rows from older servers without /api/projects.
  const projectId = row => String(row.project_id ?? row.project ?? "legacy");
  const projectById = id => projectCatalog.find(item => item.id === String(id)) || null;
  const activeProject = () => projectById(activeProjectId) || projectById("all");
  const projectName = row => projectById(projectId(row))?.project_name || row.project_name || "Dự án chính";
  function ticketHref(projectId, number) { return "#agent-reports/" + encodeURIComponent(projectId) + "/" + number; }
  const matchesProject = row => activeProjectId === "all" || projectId(row) === activeProjectId;

  function supportsStage(id, stage) {
    const project = projectById(id);
    return !project || project.stages.includes(stage);
  }

  function rememberProject(row) {
    if (switcherProjectData?.complete || seenProjects.has(projectId(row))) return;
    seenProjects.set(projectId(row), row.project_name);
    rebuildProjectCatalog();
  }

  function projectQuery(query) {
    if (activeProjectId !== "all") query.set("project", activeProjectId);
    return query;
  }

  function missingNote(data) {
    // A project's earlier GĐ1 history can still live in the main database.
    const sources = data?.missing_sources?.filter(row => !row.project_id || matchesProject(row)
      || row.history_for?.includes(activeProjectId));
    const names = sources ? sources.map(row => join(row.project_name, row.stage ? "GĐ" + row.stage.at(-1) : "")) : data?.missing;
    return names?.length ? "Chưa đọc được dữ liệu của " + names.join(", ") + "." : "";
  }

  function sourceMissing(data, row) {
    return data?.missing_sources?.some(item => item.project_id === (row.source_project_id ?? projectId(row)))
      ?? data?.missing?.includes(row.project_name);
  }

  // Each project counts its runs from 1. The address keeps the whole number, the page shows the short one.
  const runNumber = id => "#" + id % 1_000_000_000;

  function rebuildProjectCatalog() {
    const entries = [...(switcherProjectData?.projects || [])];
    if (isOwner() && !switcherProjectData?.complete) {
      const previous = new Map([["legacy", boardSource?.main || "Dự án chính"],
        ...(feed(defaultOwnerId()) ? [[defaultOwnerId(), feed(defaultOwnerId()).reports?.project_name || "Microbig"]] : []), ...seenProjects]);
      for (const [id, name] of previous) {
        if (entries.some(item => item.project_id === id)) continue;
        const owner = id === defaultOwnerId();
        entries.push({ guessed: true, project_id: id, project_name: name || boardSource?.main || "Dự án chính", repo: "",
          stages: id === "legacy" ? ["gd1", "gd2"] : owner || !boardSource ? ["gd1", "gd2", "gd3"] : ["gd1"],
          owner_decisions: owner });
      }
    }
    const all = { project_id: "all", project_name: "Tất cả dự án", stages: [...new Set(entries.flatMap(item => item.stages))] };
    if (!switcherProjectData && !boardSource) all.stages = ["gd1", "gd2", "gd3"];
    projectCatalog = [all, ...entries].map(item => ({
      ...item, id: item.project_id, name: item.project_name,
      sub: item === all ? "Tất cả nhóm đang theo dõi" : item.repo || item.stages.map(stage => "GĐ" + stage.at(-1)).join(" · "),
      searchText: normalizeSearch(join(item.project_name, item.repo))
    }));
    if (!projectById(activeProjectId) && switcherProjectData?.complete) selectProject("all");
    updateProjectSwitcherUI();
    if (isProjectSwitcherOpen()) renderProjectSwitcherOptions();
  }

  // Settings may change the list. Always re-read the same public catalogue.
  function setSwitcherProjectData() {
    void loadProjectsForSwitcher();
  }

  function updateProjectSwitcherUI() {
    const proj = activeProject() || { id: "all", name: "Tất cả dự án", sub: "Tất cả nhóm đang theo dõi" };
    const label = $("project-switcher-label");
    if (active && view && label?.textContent !== proj.name) syncTopbar();
    if (label) setText(label, proj.name);
    const sub = $("project-switcher-sub");
    if (sub) setText(sub, proj.sub);
    const pill = $("project-scope-pill");
    if (pill) pill.hidden = !active || proj.id === "all";
    const pillName = $("project-scope-name");
    if (pillName) setText(pillName, proj.id === "all" ? "" : proj.name);
    const picker = $("board-project");
    const choices = projectCatalog.map(item => [item.id, item.name]);
    const key = JSON.stringify(choices);
    if (picker.dataset.choices !== key) {
      picker.replaceChildren(...choices.map(([id, name]) => new Option(name, id)));
      picker.dataset.choices = key;
    }
    picker.value = proj.id;
  }

  function isProjectSwitcherOpen() {
    const pop = $("project-switcher-pop");
    return Boolean(pop && !pop.hidden);
  }

  function renderProjectSwitcherOptions() {
    const container = $("project-switcher-list");
    if (!container) return;
    const query = normalizeSearch($("project-switcher-search")?.value);
    const items = query
      ? projectCatalog.filter(item => item.searchText.includes(query))
      : projectCatalog;
    const nodes = items.map(item => {
      const btn = element("button", "switcher-opt");
      btn.type = "button";
      btn.setAttribute("role", "option");
      btn.setAttribute("aria-selected", String(item.id === activeProjectId));
      btn.dataset.projectId = item.id;
      btn.title = join(item.name, item.sub);
      btn.append(element("span", "switcher-opt-name", item.name));
      const detailText = item.id === "all" ? "" : item.sub;
      if (detailText) btn.append(element("small", "switcher-opt-sub", detailText));
      btn.addEventListener("click", () => {
        selectProject(item.id);
        closeProjectSwitcher(true);
        if (narrowNav.matches) {
          closeSidebarDrawer();
          $("sidebar-toggle").focus({ preventScroll: true });
        }
      });
      return btn;
    });
    if (!nodes.length) {
      nodes.push(element("p", "switcher-empty batch-note", "Không tìm thấy dự án phù hợp."));
    }
    if (!switcherProjectData?.complete) {
      if (switcherProjectRequest) nodes.push(element("p", "switcher-empty batch-note", "Đang tải danh sách dự án…"));
      else {
        const retry = element("button", "text-button", "Chưa đọc đủ dự án. Tải lại");
        retry.type = "button";
        retry.addEventListener("click", loadProjectsForSwitcher);
        nodes.push(retry);
      }
    }
    container.replaceChildren(...nodes);
  }

  function openProjectSwitcher() {
    const pop = $("project-switcher-pop");
    const btn = $("project-switcher-btn");
    if (!pop || !btn) return;
    const search = $("project-switcher-search");
    if (search) search.value = "";
    pop.hidden = false;
    btn.setAttribute("aria-expanded", "true");
    renderProjectSwitcherOptions();
    search?.focus({ preventScroll: true });
    if (!switcherProjectData?.complete) void loadProjectsForSwitcher();
  }

  function closeProjectSwitcher(restoreFocus = false) {
    const pop = $("project-switcher-pop");
    const btn = $("project-switcher-btn");
    if (!pop || pop.hidden) return;
    pop.hidden = true;
    btn?.setAttribute("aria-expanded", "false");
    if (restoreFocus) btn?.focus({ preventScroll: true });
  }

  function loadProjectsForSwitcher() {
    if (!active) return null;
    if (switcherProjectRequest) return switcherProjectRequest.promise;
    const pending = switcherProjectRequest = { controller: new AbortController() };
    if (isProjectSwitcherOpen()) renderProjectSwitcherOptions();
    pending.promise = readProjectCatalogue(pending);
    return pending.promise;
  }

  async function readProjectCatalogue(pending) {
    const currentSession = session;
    const { controller } = pending;
    try {
      const response = await request("/api/projects", {
        signal: AbortSignal.any([controller.signal, AbortSignal.timeout(15000)])
      });
      if (!response || currentSession !== session || switcherProjectRequest !== pending) return null;
      if (!response.ok) return null;
      const data = await response.json();
      if (currentSession !== session || switcherProjectRequest !== pending) return null;
      if (!Array.isArray(data.projects)) return null;
      switcherProjectData = data;
      rebuildProjectCatalog();
      if (view === "messages") renderBatches();
      if (view === "costs") syncCostFilters();
      return data;
    } catch {
      return null;
    } finally {
      if (switcherProjectRequest === pending) {
        switcherProjectRequest = null;
        if (isProjectSwitcherOpen()) renderProjectSwitcherOptions();
      }
    }
  }

  function saveMonitorFilters() {
    try {
      sessionStorage.setItem(monitorKey, JSON.stringify({ project: activeProjectId, days: costsDays, stage: costsStage, sort: costsSort }));
    } catch { /* Filtering still works when storage is disabled. */ }
  }

  function savedMonitorFilters() {
    try {
      const saved = JSON.parse(sessionStorage.getItem(monitorKey));
      if (!saved || typeof saved.project !== "string") return null;
      return { project: saved.project, days: [0, 1, 7, 30].includes(saved.days) ? saved.days : 7,
        stage: costStages.includes(saved.stage) ? saved.stage : "all", sort: saved.sort === "latest" ? "latest" : "cost" };
    } catch {
      return null;
    }
  }

  function selectProject(id, { reload = true } = {}) {
    const previous = activeProjectId;
    activeProjectId = projectById(id)?.id || "all";
    if (activeProjectId !== previous) {
      boardImpactOnly = false;
      paused = false;
      pausedAt = null;
      renderLive();
      scheduleProgressPoll();
      syncCostFilters();
      saveMonitorFilters();
      if (view !== "messages") resetMessages();
      if (view !== "agents") {
        if (view === "overview" ? reload : activeProjectId === "all" || activeProject()?.owner_decisions) void watchTickets();
      }
      paintTicketCount();
    }
    updateProjectSwitcherUI();
    if (isProjectSwitcherOpen()) renderProjectSwitcherOptions();
    if (!reload || activeProjectId === previous && view === "messages") return;
    if (view === "messages") {
      $("message-chat").value = "";
      setMessageAddress("");
    }
    else if (view === "costs") refreshCosts();
    else if (view === "agents") changeBoardProject();
  }

  let monitorRequest = 0;
  async function monitorProject(id) {
    const attempt = ++monitorRequest, current = session;
    const listed = () => switcherProjectData?.projects.some(row => row.project_id === id);
    if (!listed()) await loadProjectsForSwitcher();
    if (attempt !== monitorRequest || current !== session || view !== "secrets") return;
    if (!listed()) {
      showNotice($("project-status"), { tone: "danger", text: "Chưa đọc được dự án này trong danh sách theo dõi.",
        action: actionButton("Thử lại", "", () => monitorProject(id)) });
      return;
    }
    selectProject(id, { reload: false });
    if (location.hash !== "#messages") location.hash = "#messages";
    else syncView();
  }

  function clearSelectedBatch() {
    batchId = runSelection = null;
    messageId = null;
    $("message-tech").open = false;
    $("message-story").replaceChildren();
    delete $("message-story").dataset.signature;
    detail.hidden = true;
    batchData = null;
    batchDetailUpdated = 0;
    batchRoundCache.clear();
    $("batch-rounds").replaceChildren();
    $("batch-content").hidden = true;
    setStatus($("batch-detail-status"), "");
  }

  const messageControls = new Map([
    ["q", $("batch-search")], ["result", $("message-result")], ["chat", $("message-chat")],
    ["days", $("message-days")], ["model", $("message-model")]
  ]);
  const messageKey = row => row.batch_id != null
    ? "b/" + (row.source_slot ?? 0) + "/" + encodeURIComponent(row.batch_id) : "r/" + row.run_id;
  let messageQuery = null, searchTimer, appendMessages = false, phoneScroll = 0;
  let messageRevision = "", runSelection = null, loadNew = false;
  const chatNames = new Map();

  function messageHref(key = "") {
    const query = new URLSearchParams({ project: activeProjectId });
    for (const [name, control] of messageControls) {
      if (control.value.trim()) query.set(name, control.value.trim());
    }
    return "#messages" + (key ? "/" + key : "") + "?" + query;
  }

  function setMessageAddress(key, replace = false) {
    const href = messageHref(key);
    if (location.hash !== href) history[replace ? "replaceState" : "pushState"](null, "", href);
    openMessages();
  }

  function fillChatOptions(id) {
    const choices = [["", "Mọi nhóm"], ...chatNames];
    if (id && !chatNames.has(id)) choices.push([id, "Nhóm " + id]);
    reconcileRows($("message-chat"), choices, ([key]) => key, (option, [, label], key) => {
      option.value = key;
      setText(option, label);
    }, "option");
    $("message-chat").value = id;
  }

  function openMessages() {
    clearTimeout(searchTimer);
    const [path, search] = location.hash.split("?", 2);
    const query = new URLSearchParams(search);
    // Historical detail links have no project. A saved menu filter must not hide their source.
    const wanted = query.get("project") || (/^#(?:run-|batches\/|rounds?\/)/.test(path) ? "all" : null);
    if (wanted && wanted !== activeProjectId && projectById(wanted)) selectProject(wanted, { reload: false });
    const run = /^#(?:run-|rounds?\/|messages\/[rt]\/)([1-9]\d*)$/.exec(path);
    const batch = /^#messages\/b\/(\d+|any)\/(.+)$/.exec(path) || /^#batches()\/(.+)$/.exec(path);
    const prefix = path.startsWith("#messages/t/") ? "t/" : "r/";
    let key = run && Number.isSafeInteger(+run[1]) ? prefix + run[1] : "";
    if (batch) {
      try { key = "b/" + (batch[1] || "any") + "/" + encodeURIComponent(decodeURIComponent(batch[2])); }
      catch { key = ""; }
    }
    if (new URLSearchParams(messageQuery || "").get("project") !== activeProjectId) chatNames.clear();
    fillChatOptions(/^-?\d+$/.test(query.get("chat")) ? query.get("chat") : "");
    for (const [name, control] of messageControls) {
      if (name !== "chat" && control.value.trim() !== (query.get(name) || "")) control.value = (query.get(name) || "").slice(0, 128);
    }
    const canonical = messageHref(key);
    if (location.hash !== canonical) history.replaceState(null, "", canonical);
    const next = canonical.split("?")[1];
    const changed = next !== messageQuery;
    if (changed) {
      messageQuery = next;
      resetMessages();
    }
    const returning = !key && !batchListOnPhone;
    batchListOnPhone = !key;
    document.body.classList.toggle("show-batch-list", batchListOnPhone);
    if (key) selectBatch(key, true);
    else if (returning && phone.matches) {
      window.scrollTo(0, phoneScroll);
      ($("batches-list").querySelector('[aria-current="true"]') || $("batches-title")).focus({ preventScroll: true });
    }
    refreshBatches({ cancel: true, manual: paused });
  }

  function resetMessages() {
    stopBatchUpdates();
    batches.clear();
    clearSelectedBatch();
    nextBefore = null;
    appendMessages = loadNew = false;
    messageRevision = "";
    batchSources = batchLastUpdate = null;
    batchConnected = batchUnavailable = false;
    $("message-new").hidden = $("messages-problem").hidden = $("load-more").hidden = true;
    setStatus($("batches-status"), "Đang tải tin nhắn…");
    $("batches-title").closest("aside").scrollTop = 0;
    renderBatches();
  }

  for (const control of messageControls.values()) {
    if (control.tagName === "SELECT") {
      control.addEventListener("change", () => setMessageAddress(""));
    } else {
      control.addEventListener("input", () => {
        clearTimeout(searchTimer);
        searchTimer = setTimeout(() => setMessageAddress(""), 300);
      });
    }
  }

  function batchOutcome(batch) {
    const issue = gd2IssueNumber(batch);
    const tickets = (batch.tickets || []).map(ticket => "#" + ticket).join(", ") || (issue ? "#" + issue : "");
    const state = batch.outcome || batch.final_state || batch.status;
    if (state === "issue" && batch.results?.followup) return [("Có ticket " + tickets).trim(), "ok"];
    if (state === "issue") return [("Đã tạo ticket " + tickets).trim(), "ok"];
    if (state === "followup") return [tickets ? "Gộp vào " + tickets : "Đã ghi bổ sung", "ok"];
    if (state === "reply") return ["Trả lời", "ok"];
    if (state === "skip") return ["Bỏ qua", "idle"];
    if (state === "error") return ["Lỗi", "danger"];
    if (state === "processing" || batch.in_progress) return ["Đang xử lý", "run"];
    if (runLabels.has(state)) return [actions.get(state) || runLabels.get(state)[0], runLabels.get(state)[1]];
    return [messageDecisions.get(state) || batchStates.get(state) || actions.get(state) || state || "Chưa có kết quả",
      ["pending_review", "needs_human"].includes(state) ? "need" : "idle"];
  }

  function dayName(seconds) {
    if (!Number.isFinite(seconds)) return "Chưa rõ ngày";
    const day = new Date(seconds * 1000), today = new Date();
    if (Number.isNaN(day.getTime())) return "Chưa rõ ngày";
    const ago = Math.round((new Date(today).setHours(0, 0, 0, 0) - day.setHours(0, 0, 0, 0)) / 86400000);
    return ago === 0 ? "Hôm nay" : ago === 1 ? "Hôm qua" : day.toLocaleDateString("vi-VN", { day: "2-digit", month: "2-digit", year: "numeric" });
  }

  function renderBatches() {
    const listed = [...batches.values()];
    const selected = batchData?.thread?.batch_id != null ? messageKey(batchData.thread) : batchId;
    const entries = [];
    let group = null;
    for (const batch of listed) {
      const name = dayName(batch.started_at);
      if (name !== group) entries.push({ group: name });
      group = name;
      entries.push(batch);
    }
    const messageCount = $("message-count");
    if (messageCount) {
      messageCount.hidden = !listed.length;
      messageCount.title = number(listed.length) + " mục đã tải, khớp bộ lọc";
      setText(messageCount, listed.length ? number(listed.length) + (nextBefore ? "+" : "") : "");
    }
    reconcileRows($("batches-list"), entries, batch => batch.group ? "group:" + batch.group : messageKey(batch), (row, batch, id) => {
      if (batch.group) {
        row.className = "batch-day";
        if (!row.firstChild) row.append(element("h3"));
        setText(row.firstChild, batch.group);
        return;
      }
      if (!row.firstChild) {
        const button = element("button", "batch-item");
        button.type = "button";
        const head = element("span", "batch-item-head");
        head.append(element("strong"), " ", element("time", "batch-note"));
        const foot = element("span", "batch-item-foot");
        foot.append(element("span", "delivery-tag"), element("span", "batch-note"), element("span", "proj-tag"));
        button.append(head, element("span", "batch-preview"), foot);
        button.addEventListener("click", () => {
          phoneScroll = window.scrollY;
          setMessageAddress(id);
        });
        row.append(button);
      }
      const button = row.firstChild;
      const [head, preview, foot] = button.children;
      const [tag, count, projTag] = foot.children;
      const [outcome, tone] = batchOutcome(batch);
      const projName = projectName(batch);
      button.setAttribute("aria-current", String(id === selected));
      button.title = batch.batch_id != null ? "Đợt #" + batch.batch_id : "Lượt " + runNumber(batch.run_id);
      setText(head.firstChild, chatLabel(batch));
      projTag.hidden = !projName;
      setText(projTag, projName || "");
      setText(head.lastChild, clock(batch.started_at));
      if (Number.isFinite(batch.started_at)) head.lastChild.dateTime = new Date(batch.started_at * 1000).toISOString();
      setText(preview, join(batch.sender, batch.preview || (batch.image_count ? number(batch.image_count) + " ảnh" : "Không có văn bản")));
      setText(tag, outcome);
      tag.dataset.tone = tone;
      setText(count, join(number(batch.message_count) + " tin", sourceMissing(batchSources, batch) ? "Dữ liệu cũ" : ""));
    });
  }

  function messageState(message, batch) {
    if (batch.status === "collecting" && (!message.decision || message.decision === "queued")) return batchState(batch);
    if (batch.status === "interrupted" && (!message.decision || ["queued", "classifying"].includes(message.decision))) {
      return batchState(batch);
    }
    if (message.decision) return messageDecisions.get(message.decision) ?? message.decision;
    if (batchIsOpen(batch)) return batchState(batch);
    return "Chưa có quyết định";
  }

  const intentWords = new Map([
    ["bug", "Báo lỗi"], ["task", "Yêu cầu công việc"], ["feedback", "Góp ý"], ["other", "Trao đổi"],
    ["analyze", "Yêu cầu phân tích"], ["status", "Hỏi tiến độ"], ["chat", "Trò chuyện"]
  ]);

  function renderStory(records) {
    const { batch, messages } = batchData;
    const understood = new Set(), decisions = new Set(), results = new Map();
    const add = (set, text) => { if (text && typeof text === "string") set.add(text); };
    for (const { run, steps } of records) {
      let groups = Array.isArray(run.proposal) ? run.proposal : run.proposal?.groups;
      if (!Array.isArray(groups)) {
        const output = steps?.findLast(step => step.kind === "model" && step.content_text && step.finish_reason !== "tool_calls");
        try { groups = JSON.parse(output?.content_text).groups; } catch { groups = []; }
      }
      for (const g of Array.isArray(groups) ? groups : []) {
        if (!g) continue;
        const subject = g.issue?.title || g.title;
        const intent = intentWords.get(g.intent) || g.intent;
        add(understood, join(intent, typeof subject === "string" ? subject : ""));
        if (!subject) add(understood, g.reasoning_summary);
      }
      if (!understood.size) for (const intent of run.journey?.proposal || []) add(understood, intentWords.get(intent) || intent);
      if (!understood.size) for (const topic of run.journey?.topics || []) add(understood, intentWords.get(topic.intent) || topic.intent);
      const outcomes = Array.isArray(run.outcomes) ? run.outcomes : [];
      const choice = run.in_progress ? "Đang xử lý" : actions.get(run.final_state) || run.final_state;
      const reason = run.code_precheck?.handled_by_code && run.code_precheck.reason
        || outcomes.find(group => group?.reasoning_summary)?.reasoning_summary || run.rule_display?.split(" · ")[1];
      if (choice && (run.final_state !== "MULTI" || !outcomes.length)) add(decisions, join(choice, reason));
      for (const group of outcomes) {
        if (!group) continue;
        const state = group.state || group.final_state;
        add(understood, intentWords.get(group.intent) || group.intent);
        if (outcomes.length > 1 || !choice) add(decisions, join(
          Array.isArray(group.message_ids) && group.message_ids.length ? "Tin #" + group.message_ids.join(", #") : "",
          actions.get(state) || state, group.reasoning_summary || group.rule_text));
      }
    }
    for (const message of messages) {
      if (message.issue_url) {
        const text = message.decision === "followup" ? "Gộp vào" :
          ["issue", "created"].includes(message.decision) ? "Đã tạo ticket" : "Ticket liên quan";
        results.set(text + message.issue_url, [text, ticketLink(batch, message.issue_url)]);
      } else if (message.decision && !message.reply_id) {
        results.set(message.decision, [messageState(message, batch)]);
      }
      if (message.reply_id) results.set("reply-" + message.reply_id,
        [join("Đã gửi trả lời #" + message.reply_id, message.reply_text)]);
    }
    for (const { run } of records) {
      const issue = gd2IssueNumber(run);
      if (!issue) continue;
      if (messages.some(m => m.issue_url?.endsWith("/issues/" + issue))) continue;
      results.set("#" + issue, ["Ticket liên quan", ticketLink(run, run.ticket_url, run.ticket_ref)]);
    }
    const nodes = [];
    function section(title, entries) {
      if (!entries.length) return;
      nodes.push(element("h3", "batch-section-title", title));
      for (const [text, link] of entries) {
        const line = element("p", "message-line", text);
        if (link) {
          line.classList.add("ticket-line");
          line.append(" ", link);
        }
        nodes.push(line);
      }
    }
    section("Bot hiểu gì", [...understood].map(value => [value]));
    section("Quyết định và lý do", [...decisions].map(value => [value]));
    section("Kết quả", results.size ? [...results.values()] : [[batchOutcome(batches.get(batchId) || batch)[0]]]);
    const story = $("message-story");
    const signature = JSON.stringify(nodes.map(n => [n.textContent, n.querySelector("a")?.href]));
    if (signature !== story.dataset.signature) {
      story.dataset.signature = signature;
      story.replaceChildren(...nodes);
    }
  }

  function renderBatchDetail() {
    const { batch, messages, thread, cost_summary } = batchData;
    const mixed = new Set(messages.map(message => message.decision)).size > 1;
    setText($("batch-crumb"), projectName(batch));
    setText($("batch-title"), chatLabel(batch));
    setText($("batch-badge"), thread ? "Lượt " + runNumber(thread.run.run_id) : batchState(batch));
    $("batch-badge").dataset.state = batch.status || "";
    setText($("batch-meta"), join(dateTime(batch.started_at), number(batch.message_count) + " tin",
      thread && batch.image_count ? number(batch.image_count) + " ảnh" : ""));
    setText($("batch-messages-title"), "Nội dung");
    reconcileRows($("batch-messages"), messages, message => thread ? message.chat_id + ":" + message.message_id : String(message.message_id),
      (row, message, id) => {
        if (!row.firstChild) {
          const line = element(thread ? "div" : "button", "batch-message-grid batch-message");
          const body = element("span", "batch-message-body");
          body.append(element("strong"), element("span", "message-text"));
          line.append(element("time"), body);
          if (!thread) {
            line.type = "button";
            line.setAttribute("aria-controls", "batch-trace");
            line.append(element("span", "batch-message-state", "Xem chi tiết ↓"));
            line.addEventListener("click", () => setBatchScope(id, true));
          }
          row.append(line);
        }
        const [when, body] = row.firstChild.children;
        formatTime(when, message.received_at);
        setText(body.firstChild, join(message.sender_name || "Không rõ người gửi", "#" + message.message_id,
          mixed ? messageState(message, batch) : ""));
        setText(body.lastChild, message.text || (message.has_image ? "Ảnh đính kèm" : "Không có văn bản"));
        row.querySelector(".delivery-actions")?.remove();
        appendSourceImages(row, message, projectId(batch), gd2IssueNumber({ ticket_url: message.issue_url }), message.issue_url);
      });
    $("batch-messages").hidden = !messages.length;
    $("batch-messages-title").hidden = !messages.length;
    $("batch-scope").closest(".batch-scope").hidden = Boolean(thread);
    $("batch-rounds").hidden = Boolean(thread);
    $("batch-receipts").hidden = Boolean(thread);
    detail.hidden = !thread;
    $("batch-content").hidden = false;
    renderBatchKpis(cost_summary);
    const raw = mixed ? messages.map(m => m.decision ? "#" + m.message_id + " " + m.decision : "") : [messages[0]?.decision];
    setText($("message-raw"), join(batch.status, ...raw));
    if (thread) {
      setText($("batch-trace-title"), "Lượt " + runNumber(batch.run_id));
      for (const key of ["batch-trace-status", "batch-trace-shared", "batch-receipts"]) setStatus($(key), "");
      renderStory(thread.rounds || [thread]);
      renderDetail(thread);
      return;
    }
    const choices = [
      ["", "Toàn bộ đợt #" + batchCode(batch)],
      ...messages.map(message => [String(message.message_id), join("Tin #" + message.message_id, message.sender_name)])
    ];
    reconcileRows($("batch-scope"), choices, ([id]) => id, (option, [, label], id) => {
      option.value = id;
      setText(option, label);
    }, "option");
    renderBatchTrace();
  }

  function priceParts(amount, unknown = 0, mode, partial = false) {
    if (!Number.isFinite(amount)) return [unknown ? "Chưa có giá" : "—"];
    const price = formatUsd(amount, mode);
    return [unknown || partial ? "Tạm tính " + price : price, unknown ? number(unknown) + " lượt chưa có giá" : ""];
  }

  function priceLabel(...args) {
    return join(...priceParts(...args));
  }

  function turnPrice(estimate) {
    if (!estimate) return "";
    if (estimate.unknown_model_turns || estimate.cost_usd == null || estimate.billing_mode === "unknown") {
      return priceLabel(estimate.cost_usd, estimate.unknown_model_turns || 1);
    }
    return formatCostShort(estimate);
  }

  function renderBatchKpis(costSum) {
    const host = $("batch-kpis");
    if (!host) return;
    if (!costSum || !costSum.runs_count && !costSum.gd2_tickets?.length && !costSum.gd3_tickets?.length && !missingNote(costSum)) {
      host.hidden = true;
      host.replaceChildren();
      return;
    }
    const cards = [{
      label: "Chi phí batch · GĐ1",
      value: costSum.runs_count ? priceLabel(costSum.gd1_cost_usd, costSum.unknown_model_turns) : "—",
      sub: join(number(costSum.gd1_runs) + " lượt gọi model", costSum.billing_label),
    }, {
      label: "Token của batch · GĐ1",
      value: formatCompactTokens(costSum.gd1_tokens_in + costSum.gd1_tokens_out),
      sub: join("Vào " + formatCompactTokens(costSum.gd1_tokens_in), "Ra " + formatCompactTokens(costSum.gd1_tokens_out),
        "Cache " + decimalFormat.format(costSum.cache_hit_rate) + "%"),
    }];
    for (const stage of ["gd2", "gd3"]) {
      const labels = costSum[stage + "_tickets"];
      if (!labels?.length || !supportsStage(projectId(batchData.batch), stage)) continue;
      const turns = costSum[stage + "_turns"];
      cards.push({
        label: "Chi phí ticket liên quan · GĐ" + stage.at(-1),
        value: priceLabel(costSum[stage + "_cost_usd"], costSum[stage + "_unknown_model_turns"]),
        sub: join(labels.join(", "), turns ? number(turns) + " lượt" : "", "Toàn bộ lịch sử"),
      });
    }
    host.replaceChildren(...cards.map(k => {
      const card = element("article", "cost-kpi");
      card.append(
        element("span", "cost-kpi-label", k.label),
        element("strong", "cost-kpi-value", k.value),
        element("small", "batch-note", k.sub)
      );
      return card;
    }));
    if (missingNote(costSum)) host.append(element("p", "batch-note", "Chi phí ticket tạm tính. " + missingNote(costSum)));
    host.hidden = false;
  }

  function batchScope() {
    const { messages } = batchData;
    const selected = messages.find(message => String(message.message_id) === messageId);
    const scoped = selected ? [selected] : messages;
    const ids = [...new Set(scoped.flatMap(message => message.run_ids))].sort((a, b) => a - b);
    return { selected, scoped, ids };
  }

  function traceStatus(batch, scoped, ids) {
    if (!ids.length) {
      if (batch.status === "collecting") return "Đang gom · Chưa bắt đầu lượt xử lý.";
      if (batch.status === "queued") return "Chờ xử lý · Chưa có nhật ký lượt.";
      if (batch.status === "processing") return "Đang xử lý · Chưa có nhật ký cho phạm vi này.";
      return "Không có nhật ký lượt cho phạm vi này.";
    }
    const records = ids.map(id => batchRoundCache.get(id));
    const missing = records.filter(record => record?.result === null).length;
    const failed = records.some(record => record?.failed);
    const loading = records.some(record => !record || record.result === undefined);
    const unresolved = scoped.filter(message => !message.run_ids.length).length;
    const incomplete = records.some(record => record?.result && (!record.result.run.final_state || record.result.run.in_progress));
    return join(
      batch.status === "interrupted" ? "Batch đã bị gián đoạn. Nhật ký của các tin có thể gồm lượt xử lý lại sau đó." : "",
      loading && !failed ? "Đang tải nhật ký lượt…" : "",
      missing ? number(missing) + " lượt chưa có nhật ký lưu lại." : "",
      unresolved ? number(unresolved) + " tin chưa có nhật ký lượt." : "",
      incomplete ? "Một số lượt chưa ghi đủ kết quả." : ""
    );
  }

  function renderBatchTrace() {
    const { batch, messages } = batchData;
    const { selected, scoped, ids } = batchScope();
    messageId = selected ? String(selected.message_id) : null;
    if ($("batch-scope").value !== (messageId ?? "")) $("batch-scope").value = messageId ?? "";
    for (const row of $("batch-messages").children) {
      row.firstChild.setAttribute("aria-pressed", String(row.dataset.key === messageId));
    }
    const title = selected ? "tin #" + selected.message_id : "đợt #" + batchCode(batch);
    setText($("batch-trace-title"), "Chi tiết xử lý " + title);
    setStatus($("batch-trace-status"), traceStatus(batch, scoped, ids));
    const shared = selected ? messages.filter(message => message !== selected && message.run_ids.some(id => ids.includes(id))) : [];
    setStatus($("batch-trace-shared"), shared.length
      ? "Xử lý chung với " + shared.map(message => "tin #" + message.message_id).join(", ") + "."
      : "");
    reconcileRows($("batch-receipts"), batch.status === "collecting" ? scoped : [],
      message => String(message.message_id), (row, message) => setText(row, join(time(message.received_at),
        "Đã nhận tin #" + message.message_id, message.sender_name)));
    const recorded = ids.flatMap(id => {
      const round = batchRoundCache.get(id);
      return round?.result ? [{ id, round }] : [];
    });
    renderStory(recorded.map(entry => entry.round.result));
    renderBatchRounds(recorded);
  }

  function renderBatchRounds(recorded) {
    const finalId = recorded.at(-1)?.id;
    const hasMultiple = recorded.length > 1;
    // Show the final decisive round first, followed by collapsible intermediate steps if any.
    const ordered = hasMultiple ? [recorded.at(-1), ...recorded.slice(0, -1)] : recorded;

    reconcileRows($("batch-rounds"), ordered, ({ id }) => String(id), (wrapper, { id, round }) => {
      const isFinal = id === finalId;
      const rendered = renderedBatchRounds.get(wrapper);
      if (rendered?.scope === messageId && rendered.revision === round.revision && rendered.isFinal === isFinal && rendered.count === ordered.length) return;
      renderedBatchRounds.set(wrapper, { scope: messageId, revision: round.revision, isFinal, count: ordered.length });
      const focused = document.activeElement;
      const expanded = new Set([...wrapper.querySelectorAll("details[open]")].map(keyForDisclosure));
      const focusedLink = wrapper.querySelector(".batch-run-title a") === focused;
      const focusedKey = focused.tagName === "SUMMARY" && wrapper.contains(focused)
        ? keyForDisclosure(focused.parentElement) : null;
      const { run } = round.result;
      const roleLabel = !hasMultiple
        ? "Lượt " + runNumber(id)
        : isFinal
          ? "Kết quả cuối · Lượt " + runNumber(id)
          : "Bước trung gian · Lượt " + runNumber(id);
      const metaText = join(dateTime(run.created_at), run.activity_label, number(run.message_count) + " tin",
        run.model || run.provider, number(run.model_calls) + " lần gọi", duration(run.latency_ms),
        turnPrice(run.cost_estimate));
      const entry = renderRound(round.result, 0, { batch: true, scope: messageId, chatId: batchData.batch.chat_id, showGd2: isFinal });

      if (hasMultiple && !isFinal) {
        const box = element("details", "batch-intermediate");
        box.dataset.key = "batch-step-" + id;
        const summary = element("summary", "batch-intermediate-summary");
        summary.append(
          badge(run),
          element("strong", "", roleLabel),
          element("span", "batch-note", metaText)
        );
        const linkWrap = element("p", "batch-note");
        const link = element("a", "", "Mở riêng lượt " + runNumber(id) + " →");
        link.href = messageHref("t/" + id);
        linkWrap.append("Bước kiểm tra sơ bộ trước khi gộp hồ sơ · ", link);
        box.append(summary, linkWrap, entry);
        wrapper.replaceChildren(box);
      } else {
        const heading = element("h4", "batch-run-title");
        const link = element("a", "", roleLabel);
        link.href = messageHref("t/" + id);
        heading.append(link, badge(run));
        const meta = element("p", "batch-note", metaText);
        wrapper.replaceChildren(heading, meta, entry);
        if (focusedLink) link.focus({ preventScroll: true });
      }
      for (const disclosure of wrapper.querySelectorAll("details")) {
        const key = keyForDisclosure(disclosure);
        if (expanded.has(key)) disclosure.open = true;
        if (key === focusedKey) disclosure.firstChild.focus({ preventScroll: true });
      }
    }, "article");
  }

  function setBatchScope(id, focus = false) {
    messageId = id;
    renderBatchTrace();
    if (focus) {
      $("message-tech").open = true;
      $("batch-trace-title").focus({ preventScroll: true });
      $("batch-trace").scrollIntoView({ block: "start" });
    }
    if (batchScope().ids.some(runId => !batchRoundCache.has(runId))) refreshBatches({ manual: true });
  }

  function selectBatch(id, explicit = false) {
    if (explicit) { // the first batch is chosen without a press; a phone still starts with the list
      batchListOnPhone = false;
      document.body.classList.remove("show-batch-list");
    }
    if (id !== batchId) {
      clearSelectedBatch();
      batchId = id;
      $("batch-empty").hidden = true;
      setStatus($("batch-detail-status"), "Đang tải tin nhắn…");
      $("batch-detail").scrollTop = 0;
      renderBatches();
    }
    if (explicit) {
      if (phone.matches) window.scrollTo(0, 0);
      if (batchData) $("batch-title").focus({ preventScroll: true });
      else $("batch-detail-status").focus({ preventScroll: true });
    }
  }

  async function fetchBatchJson(url, signal) {
    const response = await request(url, { signal: AbortSignal.any([signal, AbortSignal.timeout(10000)]) });
    if (!response || signal.aborted) return null;
    if (response.status === 404) return null;
    if (!response.ok) throw new Error();
    return response.json();
  }

  async function updateBatchList(signal) {
    const query = new URLSearchParams(messageQuery);
    if (query.get("project") === "all") query.delete("project");
    const append = !loadNew && appendMessages && nextBefore;
    if (append) query.set("before", nextBefore);
    if (!chatNames.size) query.set("groups", "1");
    const payload = await fetchBatchJson("/api/messages?" + query, signal);
    if (signal.aborted) return;
    if (!Array.isArray(payload?.items)) throw new Error();
    appendMessages = false;
    $("load-more").disabled = false;
    const revision = JSON.stringify([payload.items, payload.next_before, payload.missing_sources, payload.missing]);
    if (!append && !loadNew && messageRevision === revision) return;
    if (!append) messageRevision = revision;
    batchSources = { missing: payload.missing, missing_sources: payload.missing_sources };
    const previousSize = batches.size;
    const fresh = new Map();
    for (const item of payload.items) {
      if (!matchesProject(item)) continue;
      fresh.set(messageKey(item), item);
      rememberProject(item);
    }
    const oldCount = chatNames.size;
    for (const row of [...(payload.groups || []), ...fresh.values()]) {
      if (row.chat_id != null) chatNames.set(String(row.chat_id), chatLabel(row));
    }
    if (oldCount !== chatNames.size) fillChatOptions($("message-chat").value);
    if (loadNew && !missingNote(payload)) {
      // Commit the snapshot only after the request succeeds. Keep previously paged rows on overlap.
      const overlap = [...fresh.keys()].some(id => batches.has(id));
      if (overlap && payload.next_before) {
        for (const [id, item] of batches) if (!fresh.has(id)) fresh.set(id, item);
      } else nextBefore = payload.next_before;
      batches.clear();
      for (const [id, item] of fresh) batches.set(id, item);
      loadNew = false;
      $("message-new").hidden = true;
      $("batches-title").closest("aside").scrollTop = 0;
    } else if (!previousSize || append) {
      for (const [id, item] of fresh) batches.set(id, item);
      nextBefore = payload.next_before;
    } else {
      // Keep the order and the cursor of the pages already being read. Admit new rows on demand.
      let unseen = false;
      for (const [id, item] of fresh) {
        if (!batches.has(id)) unseen = true;
        else batches.set(id, item);
      }
      $("message-new").hidden = !unseen;
      if (!payload.next_before && !missingNote(payload) && !unseen) {
        for (const id of batches.keys()) if (!fresh.has(id) && id !== batchId) batches.delete(id);
        nextBefore = null;
      }
    }
    $("load-more").hidden = !nextBefore;
    if (!batchId && batches.size && !phone.matches) selectBatch(batches.keys().next().value);
    else renderBatches();
    setStatus($("batches-status"), batches.size || missingNote(payload) ? "" : "Không có tin nhắn phù hợp.");
    $("batch-empty").hidden = Boolean(batchId || missingNote(payload));
  }

  async function updateBatchDetail(signal) {
    const id = batchId;
    if (id === null) return;
    const summary = batches.get(id);
    if (summary && sourceMissing(batchSources, summary)) return;
    const [kind, slot, code] = id.split("/");
    const run = kind !== "b";
    const recentlyRead = Date.now() - batchDetailUpdated < savedTraceRefreshDelay;
    if (recentlyRead && batchData && !batchIsOpen(batchData.batch) && !batchData.thread?.run.in_progress
        && batchData.revision === JSON.stringify(summary)) return;
    const query = projectQuery(new URLSearchParams());
    if (!run && slot !== "any") query.set("slot", slot);
    const path = (run ? "/api/runs/" + slot : "/api/batches/" + code) + (query.size ? "?" + query : "");
    const payload = await fetchBatchJson(path, signal);
    if (signal.aborted || id !== batchId) return;
    if (!payload || !matchesProject(run ? payload.run : payload.batch)) {
      if (batchData) throw new Error();
      setStatus($("batch-detail-status"), payload ? "Tin nhắn thuộc dự án khác." : "Không tìm thấy tin nhắn này.");
      return;
    }
    if (kind === "r" && payload.batch_id != null) {
      runSelection = Number(slot);
      batchId = messageKey(payload);
      history.replaceState(null, "", messageHref(batchId));
      renderBatches();
      return updateBatchDetail(signal);
    }
    if (!run && slot === "any") {
      batchId = messageKey(payload.batch);
      history.replaceState(null, "", messageHref(batchId));
      renderBatches();
    }
    const wasLoading = document.activeElement === $("batch-detail-status");
    batchDetailUpdated = Date.now();
    setStatus($("batch-detail-status"), "");
    const signature = JSON.stringify(payload);
    if (signature === batchData?.signature && batchData.revision === JSON.stringify(summary)) return;
    if (run) {
      const inputs = new Map();
      for (const round of payload.rounds || [payload]) {
        for (const input of round.inputs) inputs.set(input.chat_id + ":" + input.message_id, input);
      }
      const messages = [...inputs.values()];
      batchData = { thread: payload, messages, batch: { ...summary, ...payload.run, started_at: payload.run.created_at } };
      if (payload.batch_id != null) renderBatches();
    } else {
      batchData = payload;
      if (runSelection) {
        const match = payload.messages.find(message => message.run_ids.includes(runSelection));
        if (match) messageId = String(match.message_id);
        runSelection = null;
      }
    }
    batchData.signature = signature;
    batchData.revision = JSON.stringify(summary);
    renderBatchDetail();
    if (wasLoading) $("batch-title").focus({ preventScroll: true });
  }

  async function updateBatchRounds(signal) {
    const { batch } = batchData;
    const { ids } = batchScope();
    const open = batchIsOpen(batch);
    const scheduled = ids.filter(id => {
      const cached = batchRoundCache.get(id);
      if (!cached || cached.failed) return true;
      const elapsed = Date.now() - cached.attemptedAt;
      const incomplete = !cached.result || cached.result.run.in_progress;
      if (open && incomplete) return true;
      if (cached.open && !open && incomplete) return true;
      return elapsed >= savedTraceRefreshDelay;
    });
    // Cap the number of exact requests in a cycle and load unseen rounds before retrying partial ones.
    scheduled.sort((a, b) => (batchRoundCache.get(a)?.attemptedAt ?? 0) - (batchRoundCache.get(b)?.attemptedAt ?? 0));
    for (const id of scheduled.slice(0, 8)) {
      if (signal.aborted || !batchScope().ids.includes(id)) return;
      try {
        const query = projectQuery(new URLSearchParams());
        const result = await fetchBatchJson("/api/rounds/" + id + (query.size ? "?" + query : ""), signal);
        if (signal.aborted) return;
        if (result && (result.run.run_id !== id || projectId(result.run) !== projectId(batch))) throw new Error();
        const previous = batchRoundCache.get(id);
        if (!result && previous?.result) throw new Error();
        const signature = JSON.stringify(result);
        const revision = signature === previous?.signature ? previous.revision : (previous?.revision ?? 0) + 1;
        batchRoundCache.set(id, { result, signature, revision, open, attemptedAt: Date.now() });
      } catch {
        if (signal.aborted) return;
        batchRoundCache.set(id, { ...batchRoundCache.get(id), failed: true, attemptedAt: Date.now() });
      }
      renderBatchTrace();
    }
  }

  function stopBatchUpdates() {
    clearTimeout(batchTimer);
    batchRefreshPending = false;
    batchManualPending = false;
    batchPoll?.abort();
  }

  function canPollBatches() {
    return active && view === "messages" && !paused && !document.hidden;
  }

  function messageProblem(name, reason) {
    readProblem($("messages-problem"), [[name, batchLastUpdate, reason]], () => {
      batchDetailUpdated = 0;
      refreshBatches({ cancel: true, manual: true });
    });
  }

  async function refreshBatches({ cancel = false, manual = false } = {}) {
    clearTimeout(batchTimer);
    if (!active || view !== "messages" || document.hidden || (paused && !manual)) return;
    if (batchPoll) {
      batchRefreshPending = true;
      batchManualPending ||= manual;
      if (cancel) batchPoll.abort();
      return;
    }
    const controller = new AbortController();
    const { signal } = controller;
    batchPoll = controller;
    try {
      await updateBatchList(signal);
      if (signal.aborted) return;
      await updateBatchDetail(signal);
      if (signal.aborted) return;
      if (batchData && !batchData.thread && !(phone.matches && batchListOnPhone)) await updateBatchRounds(signal);
      if (signal.aborted) return;
      const missing = missingNote(batchSources) || missingNote(batchData?.cost_summary);
      const failed = batchData && !batchData.thread && batchScope().ids.some(id => batchRoundCache.get(id)?.failed);
      batchUnavailable = Boolean(missing || failed);
      batchConnected = !batchUnavailable;
      if (batchUnavailable) messageProblem(missing ? "đủ tin nhắn" : "một số lượt", missing);
      else {
        batchLastUpdate = Date.now() / 1000;
        $("messages-problem").hidden = true;
      }
      renderLive();
    } catch (error) {
      if (signal.aborted) return;
      batchConnected = false;
      batchUnavailable = true;
      $("load-more").disabled = false;
      if (!batches.size) setStatus($("batches-status"), "");
      if (!batchData) setStatus($("batch-detail-status"), "");
      messageProblem("tin nhắn", error.reason);
      renderLive();
    } finally {
      batchPoll = null;
      const pending = batchRefreshPending;
      const manualPending = batchManualPending;
      batchRefreshPending = false;
      batchManualPending = false;
      if (pending && (manualPending || canPollBatches())) {
        batchTimer = setTimeout(() => refreshBatches({ manual: manualPending }), 0);
      } else if (canPollBatches()) {
        batchTimer = setTimeout(refreshBatches, batchPollDelay);
      }
    }
  }

  function codeBlock(value, label, { json = false, collapsed = false, prose = false } = {}) {
    const text = json ? JSON.stringify(value, null, 2) : String(value);
    const block = element(prose ? "div" : "pre", prose ? "message-text" : "", text);
    if (!collapsed && text.length <= 1200) return block;
    const details = element("details");
    details.append(element("summary", "", label), block);
    return details;
  }

  function ticketLink(row, url, label) {
    const links = element("span", "ticket-links");
    const ref = String(url || label || "").trim();
    const match = /^(?:https:\/\/github\.com\/([\w.-]+\/[\w.-]+)\/issues\/|([\w.-]+\/[\w.-]+)?#)([1-9]\d{0,9})(?:[/?#].*)?$/i.exec(ref);
    const project = projectById(projectId(row));
    const repo = match?.[1] || match?.[2] || project?.repo;
    if (row.ticket_unresolved || (match && project?.repo && repo.toLowerCase() !== project.repo.toLowerCase())) {
      links.textContent = "Chưa xác định ticket";
    } else if (!match) {
      links.textContent = label || "—";
    } else {
      const issue = match[3];
      const admin = element("a", "", "#" + issue);
      admin.href = ticketHref(projectId(row), issue);
      admin.setAttribute("aria-label", "Mở ticket #" + issue + " của " + projectName(row) + " trong Admin");
      links.append(admin);
      if (match[1]) {
        const github = element("a", "", "GitHub");
        github.href = ref;
        github.target = "_blank";
        github.rel = "noopener noreferrer";
        github.setAttribute("aria-label", "Mở ticket #" + issue + " của " + projectName(row) + " trên GitHub");
        links.append(" ", github);
      }
    }
    return links;
  }

  function renderInputs(panel, inputs, run, { batch, scope, chatId }) {
    const messages = inputs.map(input => {
      const item = element("div", "msg");
      const reference = input.message_id == null ? "" : "Tin #" + input.message_id;
      const selected = scope != null && String(input.message_id) === scope
        && String(input.chat_id ?? chatId) === String(chatId);
      if (selected) item.classList.add("selected-input");
      const sender = batch
        ? join(time(input.received_at), input.sender_name || "Không rõ người gửi", reference, selected ? "Tin đang xem" : "")
        : join(time(input.received_at), input.sender_name || reference || "Không rõ người gửi");
      const body = element("div");
      if (input.text) body.append(codeBlock(input.text, "Nội dung " + reference, { prose: true }));
      else body.append(element("span", "sub", "Không có văn bản"));
      if (input.issue_url) body.append(ticketLink(run, input.issue_url));
      item.append(element("span", "who", sender), body);
      return item;
    });
    if (!messages.length && run.message_refs?.length) {
      messages.push(codeBlock(run.message_refs, "Mã tham chiếu tin nhắn", { json: true }));
    }
    if (!messages.length) messages.push(element("div", "sub", "Không có dữ liệu tin nhắn."));
    panel.replaceChildren(...messages);
  }

  function stepOrder(a, b) {
    const byTime = (a.started_at ?? Infinity) - (b.started_at ?? Infinity);
    return byTime || (a.kind === b.kind ? a.seq - b.seq : a.kind === "model" ? -1 : 1);
  }

  function extractDecideReasoning(contentText) {
    if (typeof contentText !== "string" || !contentText.trim().startsWith("{")) return null;
    try {
      const parsed = JSON.parse(contentText);
      const groups = Array.isArray(parsed?.groups) ? parsed.groups : [];
      const summaries = groups
        .map(g => (typeof g?.reasoning_summary === "string" ? g.reasoning_summary.trim() : ""))
        .filter(Boolean);
      if (summaries.length) return summaries.join("\n");
      if (typeof parsed?.reasoning_summary === "string" && parsed.reasoning_summary.trim()) {
        return parsed.reasoning_summary.trim();
      }
    } catch {}
    return null;
  }

  function renderSteps(panel, steps, effort) {
    const timeline = element("ol", "steps");
    for (const step of steps) {
      const isModel = step.kind === "model";
      // The host's own pre-read of the code (seq 0) is not a model call: no tokens, no time limit.
      const isListener = isModel && step.link === "listener";
      const item = element("li", isModel ? "step think" : "step tool");
      const metadata = isListener
        ? join(duration(step.latency_ms),
          step.finish_reason, step.error_class, step.schema_error_kind)
        : isModel
        ? join(step.provider, step.model || "Chưa ghi tên model", effort && "Mức suy luận " + effort, duration(step.latency_ms),
          step.reasoning_tokens == null ? "" : "suy luận " + number(step.reasoning_tokens) + " token",
          step.prompt_tokens == null ? "" : number(step.prompt_tokens) + " → " + number(step.completion_tokens) + " token",
          step.cached_tokens ? "cache " + number(step.cached_tokens) : "",
          turnPrice(step.cost_estimate),
          step.timeout_s == null ? "" : "giới hạn " + number(step.timeout_s) + " s",
          step.finish_reason, step.error_class, step.schema_error_kind)
        : join(duration(step.latency_ms), step.result_bytes == null ? "" : number(step.result_bytes) + " B", step.error);
      item.append(
        element("span", "kind", isListener ? "Listener" : isModel ? "Thinking" : "Công cụ"),
        element("span", "lbl", isListener ? "Bước 1" : isModel ? "Lần gọi " + step.seq : step.tool || "—"),
        element("span", "sub", " " + metadata)
      );
      if (isModel) {
        if (step.reasoning_text) {
          item.append(codeBlock(step.reasoning_text, "Nội dung suy luận", { prose: true }));
        } else {
          const summary = extractDecideReasoning(step.content_text);
          if (summary) {
            const note = element("div", "gd1-reasoning-note");
            note.append(element("strong", "", "Tóm tắt suy luận: "), document.createTextNode(summary));
            item.append(note);
          }
        }
        if (step.content_text) item.append(codeBlock(step.content_text, "Đầu ra thô", { collapsed: true }));
        if (Array.isArray(step.tool_calls)) {
          if (step.tool_calls.length) {
            const names = step.tool_calls.map(c => c?.name || c?.function?.name).filter(Boolean);
            const label = "Yêu cầu gọi công cụ (" + number(step.tool_calls.length) + ")" + (names.length ? ": " + names.join(", ") : "");
            item.append(codeBlock(step.tool_calls, label, { json: true, collapsed: true }));
          } else {
            item.append(element("div", "sub gd1-no-tools", "Không gọi công cụ ở bước phân loại này (trả kết quả trực tiếp)."));
          }
        } else if (step.tool_calls != null) {
          item.append(codeBlock(step.tool_calls, "Yêu cầu gọi công cụ", { json: typeof step.tool_calls !== "string", collapsed: true }));
        }
      } else {
        if (step.args != null) item.append(codeBlock(step.args, "Tham số", { json: true }));
        if (step.result != null) {
          item.append(codeBlock(step.result, "Kết quả", {
            json: typeof step.result !== "string", collapsed: true
          }));
        }
      }
      for (const disclosure of item.querySelectorAll("details")) {
        disclosure.dataset.key = step.kind + "-" + step.seq + "-" + disclosure.firstChild.textContent;
      }
      timeline.append(item);
    }
    panel.replaceChildren(timeline.childElementCount ? timeline : element("div", "sub", "Chưa có bước được ghi lại."));
  }

  const proposalStateLabels = new Map([
    ["READY", "Tạo ticket mới"],
    ["APPEND", "Bổ sung vào ticket"],
    ["APPEND_CLOSED", "Mở lại / bổ sung ticket đóng"],
    ["RELATED", "Liên quan ticket khác"],
    ["NEED_INFO", "Cần hỏi thêm thông tin"],
    ["CHAT", "Tin trao đổi (không tạo ticket)"],
    ["HOLD", "Tạm giữ chờ kiểm tra"],
    ["ESCALATE", "Chuyển xử lý thủ công"],
  ]);

  const proposalFieldLabels = new Map([
    ["object", "Đối tượng / vị trí"],
    ["observed", "Hiện tượng thực tế"],
    ["expected", "Kỳ vọng"],
    ["steps", "Các bước tái hiện"],
    ["impact", "Ảnh hưởng"],
    ["work", "Phạm vi công việc"],
    ["problem", "Vấn đề / trở ngại"],
    ["proposal", "Đề xuất"],
    ["capability", "Tính năng yêu cầu"],
    ["environment", "Môi trường"],
    ["intent", "Phân loại"],
    ["media_ids", "Ảnh đính kèm"],
  ]);

  function proposalStateBadge(state) {
    const code = String(state || "HOLD").toUpperCase();
    return statusBadge(...(runLabels.get(code) ?? [code, "danger"]));
  }

  function renderDecideProposal(parsed) {
    const groups = Array.isArray(parsed?.groups) ? parsed.groups : [];
    const wrap = element("div", "proposal-groups");
    groups.forEach((g, idx) => {
      const card = element("div", "proposal-card");
      const head = element("div", "proposal-card-head");
      head.append(proposalStateBadge(g.state));
      const stateHint = proposalStateLabels.get(String(g.state || "").toUpperCase());
      if (stateHint) head.append(element("strong", "proposal-state-label", stateHint));

      const pills = [];
      if (g.rule) pills.push("Luật " + g.rule);
      if (g.template) pills.push("Mẫu " + g.template);
      if (typeof g.confidence === "number" && Number.isFinite(g.confidence)) {
        pills.push("Tin cậy " + Math.round(g.confidence * 100) + "%");
      }
      if (Array.isArray(g.message_ids) && g.message_ids.length) {
        pills.push("Tin " + g.message_ids.map(id => "#" + id).join(", "));
      }
      for (const txt of pills) {
        head.append(element("span", "proposal-pill", txt));
      }
      if (groups.length > 1) {
        head.append(element("span", "sub", "Nhóm " + (idx + 1) + "/" + groups.length));
      }
      card.append(head);

      if (g.reasoning_summary) {
        const reason = element("p", "proposal-reason", g.reasoning_summary);
        card.append(reason);
      }

      const details = element("dl", "kv proposal-kv");
      let hasKv = false;
      const addKv = (label, value) => {
        if (value == null || value === "") return;
        hasKv = true;
        details.append(element("dt", "", label), element("dd", "", value));
      };

      if (g.issue && typeof g.issue === "object") {
        if (g.issue.title) addKv("Tiêu đề đề xuất", g.issue.title);
        if (g.issue.fields && typeof g.issue.fields === "object") {
          for (const [k, v] of Object.entries(g.issue.fields)) {
            if (v == null) continue;
            const fieldLabel = proposalFieldLabels.get(k) || k;
            if (typeof v === "object" && !Array.isArray(v)) {
              const valText = v.value != null ? String(v.value) : "";
              const srcText = Array.isArray(v.source_ids) && v.source_ids.length
                ? " (tin " + v.source_ids.map(id => "#" + id).join(", ") + ")"
                : "";
              if (valText) addKv(fieldLabel, valText + srcText);
            } else {
              addKv(fieldLabel, Array.isArray(v) ? v.join(", ") : String(v));
            }
          }
        }
      }

      if (g.target && typeof g.target === "object") {
        const targetText = join(
          g.target.number ? "Ticket #" + g.target.number : (g.target.candidate_id ? "Ứng viên " + g.target.candidate_id : ""),
          g.relation ? "(" + g.relation + ")" : "",
          g.target.basis ? "nguồn: " + g.target.basis : ""
        );
        if (targetText) addKv("Ticket đích", targetText);
      }

      if (Array.isArray(g.refs) && g.refs.length) {
        const refText = g.refs
          .map(r => (typeof r === "object" && r?.number ? "#" + r.number : String(r)))
          .filter(Boolean)
          .join(", ");
        if (refText) addKv("Ticket liên quan", refText);
      }

      if (g.question && typeof g.question === "object") {
        const qParts = [];
        if (g.question.text) qParts.push(g.question.text);
        if (g.question.block_id) qParts.push("mã câu hỏi: " + g.question.block_id);
        if (Array.isArray(g.question.missing_fields) && g.question.missing_fields.length) {
          qParts.push("thiếu: " + g.question.missing_fields.map(f => proposalFieldLabels.get(f) || f).join(", "));
        }
        if (qParts.length) addKv("Cần hỏi thêm", qParts.join(" · "));
      }

      if (hasKv) card.append(details);
      wrap.append(card);
    });
    return wrap;
  }

  function renderGroupedFactsProposal(list) {
    const wrap = element("div", "proposal-groups");
    const intentLabels = new Map([
      ["bug", "Báo lỗi"], ["task", "Công việc"], ["feedback", "Góp ý"],
      ["status", "Hỏi tiến độ"], ["analyze", "Phân tích"], ["other", "Khác"],
    ]);
    for (const g of list) {
      if (!g || typeof g !== "object") continue;
      const card = element("div", "proposal-card");
      const head = element("div", "proposal-card-head");
      const intentText = intentLabels.get(g.intent) || g.intent || "Chưa rõ";
      head.append(element("strong", "proposal-state-label", intentText));
      if (Array.isArray(g.message_ids) && g.message_ids.length) {
        head.append(element("span", "proposal-pill", "Tin " + g.message_ids.map(id => "#" + id).join(", ")));
      }
      if (g.lifecycle_kind) head.append(element("span", "proposal-pill", g.lifecycle_kind));
      if (g.has_task) head.append(element("span", "proposal-pill", "Có đầu việc"));
      card.append(head);

      const details = element("dl", "kv proposal-kv");
      let hasKv = false;
      if (g.fields && typeof g.fields === "object") {
        const names = Object.entries(g.fields).map(([k, ids]) => {
          const label = proposalFieldLabels.get(k) || k;
          return Array.isArray(ids) && ids.length ? label + " (#" + ids.join(", #") + ")" : label;
        });
        if (names.length) {
          hasKv = true;
          details.append(element("dt", "", "Dữ kiện trích xuất"), element("dd", "", names.join(" · ")));
        }
      }
      if (Array.isArray(g.media_ids) && g.media_ids.length) {
        hasKv = true;
        details.append(element("dt", "", "Ảnh tham chiếu"), element("dd", "", g.media_ids.map(id => "#" + id).join(", ")));
      }
      if (hasKv) card.append(details);
      wrap.append(card);
    }
    return wrap;
  }

  function renderProposal(panel, steps, run) {
    const modelSteps = steps.filter(step => step.kind === "model" && step.link !== "listener");
    const lastModel = modelSteps.at(-1);
    const context = join(
      lastModel ? "Lần gọi cuối " + lastModel.seq : run.model_calls ? number(run.model_calls) + " lần gọi" : "",
      run.fallback_reason ? "fallback: " + run.fallback_reason : run.proposal != null ? "Không fallback" : "",
      run.finish_reason ? "finish_reason: " + run.finish_reason : ""
    );
    panel.replaceChildren();
    if (context) panel.append(element("div", "sub", context));
    if (run.proposal != null) {
      if (Array.isArray(run.proposal) && run.proposal.length && run.proposal.every(x => x && typeof x === "object" && "message_ids" in x)) {
        panel.append(renderGroupedFactsProposal(run.proposal));
        panel.append(codeBlock(run.proposal, "Xem JSON đề xuất gốc", { json: true, collapsed: true }));
      } else {
        panel.append(codeBlock(run.proposal, "Đề xuất", { json: true }));
      }
      return;
    }
    const finalOutput = (run.phase === "assistant_decide" || run.phase === "code_repro") && modelSteps.findLast(step =>
      step.finish_reason !== "tool_calls" && step.content_text?.trim());
    if (finalOutput) {
      let parsed = null;
      try {
        parsed = JSON.parse(finalOutput.content_text);
      } catch {}
      if (parsed && typeof parsed === "object" && Array.isArray(parsed.groups)) {
        panel.append(renderDecideProposal(parsed));
        panel.append(codeBlock(parsed, "Xem JSON gốc (" + (parsed.contract || "decide") + ")", { json: true, collapsed: true }));
        return;
      }
      if (parsed && typeof parsed === "object" && parsed.contract === "code_repro/v1") {
        const card = element("div", "proposal-card");
        const kv = element("dl", "kv proposal-kv");
        for (const [k, v] of [
          ["Kết luận", join(parsed.conclusion, parsed.confidence && "tin cậy " + parsed.confidence)],
          ["Nền tảng", join(parsed.platform, parsed.platform_reason)],
          ["Nguyên nhân", parsed.cause],
          ["Tác động", parsed.impact],
        ]) {
          if (v) kv.append(element("dt", "", k), element("dd", "", v));
        }
        card.append(kv);
        panel.append(card, codeBlock(parsed, "Xem JSON gốc (code_repro/v1)", { json: true, collapsed: true }));
        return;
      }
      panel.append(element("div", "sub", "Đầu ra thô của lần gọi " + finalOutput.seq),
        codeBlock(parsed ?? finalOutput.content_text, "Xem đầu ra thô", { json: parsed != null }));
      return;
    }
    panel.append(element("div", "sub", "Chưa có đầu ra được ghi lại."));
  }

  function legacyRuleLabel(code, text) {
    return code ? join(code, "Quy tắc xử lý", text || "Không có nguyên văn trong nhật ký") : null;
  }

  function renderPrecheck(panel, run) {
    if (!run.precheck_summary) {
      panel.replaceChildren(element("div", "sub", "Chưa ghi dữ liệu lọc trước."));
      return;
    }
    panel.replaceChildren(element("div", "", run.precheck_summary));
    if (run.precheck_rule) {
      panel.append(codeBlock(run.precheck_rule, "Nguyên văn luật", { prose: true }));
    }
    if (run.precheck_checks?.length) {
      const disclosure = element("details");
      const list = element("ul");
      for (const check of run.precheck_checks) {
        list.append(element("li", "", join(check.rule_display,
          check.match ? "Khớp" : "Không khớp", check.why)));
      }
      disclosure.append(element("summary", "", "Các bước kiểm tra"), list);
      panel.append(disclosure);
    }
  }

  function renderDecision(panel, run) {
    const action = run.in_progress ? "Đang xử lý" : actions.get(run.final_state);
    const outcomes = Array.isArray(run.outcomes) ? run.outcomes.filter(group => group && typeof group === "object") : [];
    const matching = outcomes.find(group => group.rule === run.decision_rule);
    const fields = [
      ["Trạng thái", badge(run)], ["Luật", run.rule_display || legacyRuleLabel(run.decision_rule, matching?.rule_text)],
      ["Template", run.template], ["Hành động", action],
      ["Ticket", ticketLink(run, run.ticket_url, run.ticket_ref)], ["Lượt thử", run.attempt_no]
    ];
    if (run.final_state) fields.push(["Mã trạng thái", run.final_state]);
    if (run.error_class) fields.push(["Lỗi", run.error_class]);
    if (run.retry_at != null) fields.push(["Thử lại lúc", time(run.retry_at)]);
    if (run.circuit_state) fields.push(["Circuit", run.circuit_state]);
    const definitions = element("dl", "kv");
    for (const [label, value] of fields) {
      const description = element("dd");
      if (value instanceof Node) description.append(value);
      else description.textContent = value ?? "—";
      definitions.append(element("dt", "", label), description);
    }
    panel.replaceChildren(definitions);
    if (run.phase === "code_repro") {
      const heading = panel.closest("article")?.querySelector("h3");
      if (heading?.lastChild?.nodeType === Node.TEXT_NODE) heading.lastChild.textContent = "Kết luận Code Repro";
    }
    if (outcomes.length) {
      const groups = outcomes.map(({ rule, rule_text, ...group }, index) => rule ? {
        ...group, rule: run.outcome_rule_displays?.[index] || legacyRuleLabel(rule, rule_text)
      } : group);
      panel.append(codeBlock(groups, "Quyết định từng nhóm tin", { json: true, collapsed: true }));
    }
  }

  function renderJourney(run) {
    const card = element("article", "journey-card");
    const data = run.journey || {};
    const labels = new Map(Object.entries({
      bug: "Báo lỗi", task: "Công việc", feedback: "Góp ý", status: "Hỏi tiến độ",
      other: "Khác", analyze: "Phân tích", observed: "Xác minh hiện tượng lỗi",
      work: "Làm rõ phạm vi công việc", problem: "Trở ngại của người dùng",
      proposal: "Đề xuất thay đổi", capability: "Tính năng mới", append: "Thông tin bổ sung",
      context: "Ngữ cảnh", docs_lookup: "Tài liệu", source_lookup: "Mã nguồn", ui_read: "Giao diện",
      context_only: "Chỉ phân tích", unverified: "Chưa xác minh", awaiting_ui: "Chờ kiểm giao diện",
      documented: "Đã tìm thấy tài liệu", located: "Đã xác định vị trí mã",
      hold: "Tạm dừng", ui_review: "Chờ kiểm giao diện", analysis: "Phân tích",
      not_applicable: "Không áp dụng", rehearsal_preview: "Kịch bản thử, chưa có quan sát",
      blocked: "Bị chặn", skipped: "Bỏ qua", queued: "Trong hàng đợi", running: "Đang chạy",
      planned: "Đã lên kế hoạch", reserved: "Đã giữ chỗ", done: "Hoàn tất",
      ambiguous: "Chờ đối soát", failed: "Thất bại", verified: "Đã xác minh", pending: "Đang chờ",
      OBSERVED: "Đã quan sát thấy", NOT_OBSERVED: "Chưa quan sát thấy", UNKNOWN: "Chưa đủ căn cứ",
      BLOCKED: "Bị chặn", expired: "Đã hết hạn", capturing: "Đang chụp", staged: "Đang chờ lưu",
      stored: "Đã lưu", rehearse: "Chạy thử", live: "Vận hành", owner: "Chủ cửa hàng",
      staff: "Nhân viên", business: "Doanh nghiệp", admin: "Quản trị viên", customer: "Khách hàng",
      manager: "Quản lý", issue: "Tạo ticket", evidence: "Bằng chứng", n9: "N9", refresh: "Cập nhật",
      runtime: "Chạy thử", telegram: "Telegram", quota: "Hết hạn mức", policy: "Theo chính sách",
      permission_denied: "Thiếu quyền", source_required: "Cần mã nguồn", ui_grant_missing: "Chưa cấp quyền kiểm tra",
      qa_scope_unverified: "Chưa rõ phạm vi QA", observation_required: "Cần quan sát thực tế",
      limited_search: "Chưa thấy trong phạm vi đã tra", source_unavailable: "Không đọc được nguồn",
      not_searched: "Chưa tra cứu", no_citation: "Chưa có trích dẫn", unapproved_document: "Tài liệu chưa duyệt"
    }));
    const label = code => labels.get(code) || code || "Chưa ghi nhận";
    const phrase = (...items) => items.filter(Boolean).join(" · ");
    const groups = [];
    const allVersions = [];
    for (const topic of data.topics || []) {
      const byGoal = new Map();
      for (const version of topic.versions) {
        allVersions.push(version);
        version.objectives.forEach((objective, i) => {
          const key = objective.goal === "append" ? version.revision + "-" + i : String(i);
          if (!byGoal.has(key)) {
            const group = { topic, title: label(objective.goal), rows: [] };
            byGoal.set(key, group);
            groups.push(group);
          }
          byGoal.get(key).rows.push({ version, objective });
        });
      }
    }
    const heading = element("div", "journey-heading");
    heading.append(element("h4", "", "Hành trình xử lý"),
      element("small", "", (data.topics?.length || 0) + " chủ đề · " + groups.length + " mục tiêu"));
    const values = element("div", "journey-values");
    const timeline = element("ol", "journey-timeline");
    const pre = data.precheck == null ? "Chưa có dữ liệu" : data.precheck ? "Code xử lý" : "Chuyển trợ lý";
    const proposed = (data.proposal || []).map(label).join(", ")
      || (data.precheck && run.model_calls === 0 ? "Không gọi trợ lý" : "Chưa có dữ liệu");
    const decision = phrase(actions.get(data.decision) || data.decision, data.topics?.length === 1 && label(data.topics[0].intent));
    for (const [title, value] of [["Code lọc trước", pre], ["Trợ lý đề xuất", proposed],
                                 ["Code quyết định", decision || "Chưa ghi nhận"]]) {
      if (["Chưa có dữ liệu", "Chưa ghi nhận"].includes(value)) continue;
      const tile = element("div");
      tile.append(element("small", "", title), element("b", "", value));
      values.append(tile);
    }
    const waits = new Map([
      ["trial_not_allowed", "Dừng kiểm tra vì thiếu quyền hoặc vai đã thay đổi."],
      ["trial_unverified", "Chưa xác minh được lượt thử. Cần kiểm tra lại nguồn và bằng chứng."],
      ["trial_scope", "Cần xác nhận thông tin bổ sung thuộc cùng kịch bản."],
      ["trial_target_unverified", "Chưa xác minh được phiên bản ticket. Chưa gửi bình luận."],
      ["trial_unchanged", "Kết quả không đổi. Không gửi thêm bình luận."],
      ["trial_inconclusive", "Thiếu đối chứng. Chưa thể kết luận về lỗi."],
      ["trial_reconcile", "Chờ đối soát bình luận. Chưa nhận đủ biên nhận và sẽ không tự gửi lại."]
    ]);
    let wait = waits.get(data.trial_wait);
    const current = allVersions.filter(v => v.state === data.decision);
    const receipt = current.length === 1 && current[0].history.length === 1 && current[0].history[0];
    if (!wait && receipt?.rehearsal) {
      if (receipt.phase === "ambiguous") wait = receipt.files.some(f => f.state === "ambiguous")
        ? "Chờ đối soát tệp. Chưa có URL hợp lệ và sẽ không tự tải lại."
        : "Chờ đối soát lần gửi. Chưa có biên nhận và sẽ không tự gửi lại.";
      else if (receipt.media === "unverified") wait = "Đã tìm thấy bài đăng. QA chưa xác minh được tệp.";
      else if (receipt.phase === "planned") wait = "Chưa đủ điều kiện gửi. Cần kiểm tra phiên và đích.";
    }
    const ready = allVersions.filter(v => v.route).length;
    const fallback = !supportsStage(projectId(run), "gd2") ? "Không áp dụng"
      : wait || (ready ? ready + " phiên bản có kết quả" : "Chưa có kết quả đã xác minh");
    const gd2Summary = progressSummary(run.gd2_progress, fallback);
    for (const line of [
      data.precheck != null && phrase(dateTime(run.created_at), "GĐ1", pre),
      proposed !== "Chưa có dữ liệu" && phrase("Trợ lý", proposed),
      decision && phrase("Code", decision, allVersions.length && allVersions.length + " phiên bản"),
      phrase("GĐ2", gd2Summary)
    ]) if (line) timeline.append(element("li", "", line));
    timeline.lastElementChild.dataset.gd2Fallback = fallback;
    if (run.gd2_progress) timeline.lastElementChild.dataset.tone = sessionInfo(run.gd2_progress).tone;
    if (wait) timeline.lastElementChild.setAttribute("role", "status");
    if (!values.childElementCount && !data.topics?.length && !wait && !data.partial) return timeline;
    if (groups.length || data.topics?.length) card.append(heading);
    if (values.childElementCount) card.append(values);
    card.append(timeline);

    function disclosure(kind, key, title) {
      const node = element("details", "journey-" + kind);
      node.dataset.key = "journey-" + key;
      node.append(element("summary", "", title));
      return node;
    }
    function block(node, title, text, tone = "") {
      node.append(element("b", "", title), element("p", tone, text));
    }
    function history(node, events) {
      if (!events.length) block(node, "Ticket và bằng chứng", "Chưa có biên nhận đã xác minh.");
      for (const e of events) {
        const status = e.rehearsal ? "Mô phỏng" : e.verified ? "Đã xác minh" : "Chưa xác minh";
        const media = e.media === "none" ? "" : "Tệp " + label(e.media).toLowerCase();
        block(node, "Ticket và bằng chứng", phrase(label(e.kind), label(e.phase), status,
          e.issue && "ticket #" + e.issue, e.comment && "comment #" + e.comment, media,
          e.board && "Board · " + label(e.board)), e.phase === "ambiguous" ? "journey-wait" : "");
        for (const file of e.files) {
          const state = file.state === "verified" ? "Đã nhận URL" : label(file.state);
          node.append(element("p", file.state === "verified" && e.media === "verified" ? "journey-ok" : "journey-wait",
            phrase(label(file.origin), state, file.reason && label(file.reason),
              e.media === "unverified" && "QA chưa xác minh được tệp")));
        }
      }
    }
    const filters = element("div", "journey-filters");
    const count = element("small", "journey-count");
    count.setAttribute("role", "status");
    if (groups.length) card.append(filters, count);
    else if (!wait && !run.gd2_progress) card.append(element("p", "", "Chưa xác minh được mục tiêu từ nguồn của lượt này."));
    const entries = [];
    groups.forEach(({ topic, title, rows }, i) => {
      const subject = "Chủ đề " + topic.index;
      const group = disclosure("objective", i, String(i + 1).padStart(2, "0") + " · " + title);
      const badge = element("small");
      group.firstChild.append(badge);
      for (const { version: v, objective: o } of rows) {
        const issues = v.history.filter(e => e.verified && !e.rehearsal && e.issue).map(e => "#" + e.issue);
        const state = label(o.status || v.route);
        const detail = disclosure("version", i + "-" + v.revision,
          phrase("v" + v.revision, v.state, subject, label(topic.intent), state));
        block(detail, "Nguồn", phrase(label(o.method), o.sources && o.sources + " trích dẫn",
          o.carried && "Kế thừa từ phiên bản trước", o.missing && "Còn thiếu thông tin",
          ...(o.gaps || []).map(label)));
        if (o.versions?.length) block(detail, "Phiên bản mã nguồn", o.versions.join(" · "));
        block(detail, "Kiểm giao diện", phrase(label(o.runtime), o.rehearsal && "Môi trường thử",
          o.role && label(o.role), o.steps && o.steps + " bước"));
        const repro = v.repro;
        block(detail, "Code Repro", repro ? phrase(label(repro.status),
          repro.status === "done" && (repro.ok ? "Có kết quả" : "Chưa xác nhận thành công"),
          repro.board && "Board · " + label(repro.board)) : "Chưa có dữ liệu");
        if (repro) {
          if (repro.wait != null) detail.append(element("p", "", "Đã chờ " + repro.wait + " giây"));
          for (const tool of repro.tools) detail.append(element("p", "", tool.name + " × " + tool.count));
          const runtime = repro.runtime;
          if (runtime) block(detail, "Lượt tái hiện", phrase(label(runtime.environment), label(runtime.stage),
            runtime.role && label(runtime.role), runtime.verdict && label(runtime.verdict), ...repro.versions));
        }
        history(detail, v.history);
        group.append(detail);
        const statuses = [v.state, state, ...v.history.map(e => label(e.phase))];
        if (repro) statuses.push(label(repro.status));
        if (repro?.board) statuses.push(label(repro.board));
        if (issues.length) statuses.push("Đã xác minh");
        entries.push({ detail, group, badge, state, issues, fields: [
          statuses, [subject], [label(topic.intent)], issues.length ? issues : ["Chưa xác minh"]
        ] });
      }
      card.append(group);
    });
    const previous = [...document.querySelectorAll(".journey-card")].find(
      node => node.journeyRun === run.run_id && !node.closest("[hidden]"));
    card.journeyRun = run.run_id;
    const old = [...(previous?.querySelectorAll("select") || [])];
    const focus = old.indexOf(document.activeElement);
    const controls = ["Trạng thái", "Chủ đề", "Loại", "Ticket"].map((title, index) => {
      const field = element("label", "", title);
      const select = element("select");
      const options = new Set(entries.flatMap(entry => entry.fields[index]));
      select.setAttribute("aria-label", title);
      for (const value of ["", ...options]) {
        const option = element("option", "", value || "Tất cả");
        option.value = value;
        select.append(option);
      }
      if (options.has(old[index]?.value)) select.value = old[index].value;
      select.addEventListener("change", applyFilters);
      field.append(select);
      filters.append(field);
      wrapControl(select);
      return select;
    });
    function applyFilters() {
      const visible = new Map();
      for (const entry of entries) {
        entry.detail.hidden = controls.some((control, i) =>
          control.value && !entry.fields[i].includes(control.value));
        if (!entry.detail.hidden) {
          const existing = visible.get(entry.group);
          visible.set(entry.group, { ...entry, issues: [...(existing?.issues || []), ...entry.issues] });
        }
      }
      for (const { group } of entries) group.hidden = !visible.has(group);
      for (const { badge, issues, state } of visible.values()) {
        badge.className = issues.length ? "journey-ok" : "";
        badge.textContent = issues.length ? "Đã xác minh ticket " + [...new Set(issues)].join(", ") : state;
      }
      count.textContent = visible.size ? visible.size + "/" + groups.length + " mục tiêu" : "Không có mục tiêu phù hợp.";
    }
    applyFilters();
    queueMicrotask(() => {
      if (!card.isConnected) return;
      if (focus >= 0 && groups.length) controls[focus].focus({ preventScroll: true });
      if (!previous && entries.length) {
        entries[0].group.open = true;
        entries[0].detail.open = true;
      }
    });
    card.append(element("aside", "", phrase("Chỉ đọc",
      data.partial && "Một phần dữ liệu chưa được xác minh",
      "Trường hợp chờ đối soát không tự gửi lại.")));
    return card;
  }

  function progressSummary(gd2, fallback) {
    return gd2 ? join(sessionInfo(gd2).label, gd2.verdict,
      gd2.turn ? "vòng " + number(gd2.turn) : "", gd2.status === "running" ? gd2.last_detail : "",
      gd2.evidence_count ? number(gd2.evidence_count) + " ảnh" : "") : fallback;
  }

  function gd2IssueNumber(run) {
    if (run.ticket_unresolved) return null;
    if (run.gd2_progress?.issue_number) return run.gd2_progress.issue_number;
    const ref = run.ticket_ref || run.ticket_url || "";
    const match = /(?:issues\/|#)(\d+)$/.exec(String(ref).trim());
    return match ? Number(match[1]) : null;
  }

  function appendInlineMarkdown(parent, text) {
    const pattern = /(`[^`\n]+`|\*\*[^*\n]+\*\*|https?:\/\/[^\s`)]+)/g;
    let last = 0;
    let match;
    while ((match = pattern.exec(text)) !== null) {
      if (match.index > last) parent.append(document.createTextNode(text.slice(last, match.index)));
      const token = match[0];
      if (token.startsWith("`") && token.endsWith("`")) {
        const inner = token.slice(1, -1);
        if (/^https?:\/\/\S+$/.test(inner)) {
          const a = element("a", "", inner);
          a.href = inner;
          a.target = "_blank";
          a.rel = "noopener noreferrer";
          parent.append(a);
        } else {
          parent.append(element("code", "gd2-inline-code", inner));
        }
      } else if (token.startsWith("**") && token.endsWith("**")) {
        parent.append(element("strong", "", token.slice(2, -2)));
      } else {
        const a = element("a", "", token);
        a.href = token;
        a.target = "_blank";
        a.rel = "noopener noreferrer";
        parent.append(a);
      }
      last = pattern.lastIndex;
    }
    if (last < text.length) parent.append(document.createTextNode(text.slice(last)));
  }

  function githubIssue(id, number, url) {
    const match = /^https:\/\/github\.com\/([\w.-]+\/[\w.-]+)\/issues\/([1-9]\d*)$/.exec(url || "");
    const repo = projectById(id)?.repo;
    return match && Number(match[2]) === number && (!repo || match[1].toLowerCase() === repo.toLowerCase());
  }

  function renderGd2Progress(container, run, showGd2 = true) {
    const card = container.closest(".gd2-progress-card");
    const issue = gd2IssueNumber(run), id = projectId(run);
    const url = run.ticket_url || run.gd2_progress?.ticket_url;
    const repo = projectById(id)?.repo;
    // A transferred chat can still have old issues in a different repository.
    const mismatch = [run.ticket_url, run.ticket_ref, run.gd2_progress?.ticket_url].some(value => {
      const ref = /^(?:https:\/\/github\.com\/)?([\w.-]+\/[\w.-]+)(?:\/issues\/|#)(\d+)$/.exec(value || "");
      return ref && (Number(ref[2]) !== issue || repo && ref[1].toLowerCase() !== repo.toLowerCase());
    });
    const visible = showGd2 && issue && !mismatch && (!projectById(id) || supportsStage(id, "gd2"));
    if (card) card.hidden = !visible;
    if (!visible) return;
    const panel = showProgress(progressPanel(), issue, true, id);
    const links = element("div", "gd2-feedback-head");
    const ticket = element("a", "gd2-ticket-btn", "Ticket #" + issue);
    ticket.href = ticketHref(id, issue);
    links.append(ticket);
    if (githubIssue(id, issue, url)) {
      const github = element("a", "gd2-ticket-btn", "GitHub");
      github.href = url;
      github.target = "_blank";
      github.rel = "noopener noreferrer";
      links.append(github);
    }
    container.replaceChildren(links, panel);
    if (run.gd2_progress) paintProgress(panel, { project_id: id, number: issue, gd2: run.gd2_progress });
    queueMicrotask(() => {
      if (!run.gd2_progress || canDecide(id)) void pollProgress(panel);
      else scheduleProgressPoll();
    });
  }

  function renderRound({ run, inputs, steps, round_index }, index, { batch = false, scope = null, chatId = null, showGd2 = true } = {}) {
    const round = roundTemplate.cloneNode(true);
    const panel = key => round.querySelector("#run-" + key);
    const roundNumber = round_index ?? (index + 1);
    if (run.journey?.topics?.length || run.journey?.proposal?.length || run.journey?.trial_wait || gd2IssueNumber(run)) {
      round.querySelector(".round-title").after(renderJourney(run));
    }
    round.querySelector(".round-title").textContent = join(
      "Vòng " + roundNumber, batch ? "" : runNumber(run.run_id), run.phase, run.final_state, run.fallback_reason,
      run.tool_calls != null ? number(run.tool_calls) + " công cụ" : "",
      batch && run.image_count ? number(run.image_count) + " ảnh" : "",
      batch && run.tokens_in != null ? number(run.tokens_in) + " → " + number(run.tokens_out) + " token" : "",
      batch && run.reasoning_tokens ? "Suy luận " + number(run.reasoning_tokens) : "",
      batch && run.cache_hit_tokens ? "Đọc đệm " + number(run.cache_hit_tokens) : "",
      batch ? "" : join(run.activity_label, dateTime(run.created_at), turnPrice(run.cost_estimate))
    );
    renderPrecheck(panel("precheck"), run);
    renderInputs(panel("inputs"), inputs, run, { batch, scope, chatId });
    const orderedSteps = [...steps].sort(stepOrder);
    renderSteps(panel("steps"), orderedSteps, run.effort);
    renderProposal(panel("proposal"), orderedSteps, run);
    renderDecision(panel("decision"), run);
    renderGd2Progress(panel("gd2"), run, showGd2);
    const empty = [];
    for (const [key, present, name] of [
      ["precheck", run.precheck_summary || run.precheck_checks?.length, "lọc trước"],
      ["inputs", inputs.length || run.message_refs?.length, "đầu vào"],
      ["steps", steps.length, "các bước xử lý"],
      ["proposal", run.proposal != null || run.fallback_reason || run.finish_reason || steps.some(step => step.content_text), "đề xuất"],
      ["decision", run.final_state || run.decision_rule || run.ticket_ref || run.error_class || run.outcomes?.length, "quyết định"]
    ]) {
      if (!present) {
        panel(key).closest("article").remove();
        empty.push(name);
      }
    }
    if (empty.length) round.append(element("p", "batch-note", "Chưa có dữ liệu về " + empty.join(", ") + "."));
    round.dataset.runId = run.run_id;
    if (batch || index) {
      round.removeAttribute("id");
      for (const node of round.querySelectorAll("[id]")) node.removeAttribute("id");
    }
    return round;
  }

  function renderDetail({ run, inputs, steps, rounds, truncated }) {
    const expanded = new Set([...detail.querySelectorAll("details[open]")].map(keyForDisclosure));
    const focused = document.activeElement;
    const focusedKey = focused?.tagName === "SUMMARY" && detail.contains(focused)
      ? keyForDisclosure(focused.parentElement) : null;
    const when = element("li");
    when.append(element("b", "", dateTime(run.created_at)), " · " + join(chatLabel(run), projectName(run)));
    const calls = element("li");
    calls.append(number(run.model_calls) + " lần gọi");
    if (duration(run.latency_ms)) calls.append(" · ", element("b", "", duration(run.latency_ms)));
    $("run-meta").replaceChildren(
      when, element("li", "", number(run.message_count) + " tin, " + number(run.image_count) + " ảnh"),
      ...(run.model || run.provider ? [element("li", "", run.model || run.provider)] : []), calls
    );
    if (run.tokens_in != null || run.tokens_out != null) {
      $("run-meta").append(element("li", "", join(
        number(run.tokens_in) + " → " + number(run.tokens_out) + " token",
        run.reasoning_tokens == null ? "" : "suy luận " + number(run.reasoning_tokens),
        run.cache_hit_tokens ? "cache " + number(run.cache_hit_tokens) : ""
      )));
    }
    const detailRounds = rounds || [{ run, inputs, steps }];
    const estimates = detailRounds.map(item => item.run.cost_estimate).filter(Boolean);
    if (estimates.length) {
      const latestEst = run.cost_estimate || {};
      const costItem = element("li");
      const label = detailRounds.length > 1 ? "Tổng chi phí " + detailRounds.length + " vòng: " : "Chi phí ước tính: ";
      const known = estimates.filter(est => est.cost_usd != null && est.billing_mode !== "zero");
      const unknown = estimates.filter(est => est.cost_usd == null).length;
      const total = known.length || !unknown ? known.reduce((sum, est) => sum + est.cost_usd, 0) : null;
      const shownCost = detailRounds.length > 1 ? priceLabel(total, unknown) : turnPrice(latestEst);
      costItem.append(label, element("b", "", shownCost));
      if (detailRounds.length === 1 && latestEst.peak === false) costItem.append(" · Off-Peak 0.5×");
      $("run-meta").append(costItem);
    }
    detail.replaceChildren($("run-meta"), ...(rounds || [{ run, inputs, steps }]).map((entry, index) => renderRound(entry, index)));
    if (truncated) {
      const notice = document.createElement("p");
      notice.textContent = "Đang hiện 50 vòng gần nhất";
      detail.insertBefore(notice, detail.children[1]);
    }
    detail.hidden = false;
    for (const disclosure of detail.querySelectorAll("details")) {
      const key = keyForDisclosure(disclosure);
      disclosure.open = expanded.has(key);
      if (key === focusedKey) disclosure.firstChild.focus({ preventScroll: true });
    }
  }

  function keyForDisclosure(disclosure) {
    const runId = disclosure.closest(".round")?.dataset.runId;
    const key = disclosure.dataset.key || disclosure.firstChild.textContent;
    return runId ? runId + "-" + key : key;
  }

  async function request(path, options) {
    const current = session;
    const secretPost = (path.startsWith("/api/prices") || path.startsWith("/api/secrets/") || path.startsWith("/api/agent-reports/")
      || path.startsWith("/api/delivery/") || path === "/api/people" || path === "/api/password") && options?.method === "POST";
    const pending = fetch(path, options);
    options = null;
    const response = await pending;
    // These session probes only use the status. Release their response bodies promptly.
    if (path === "/api/secrets" && !response.ok) await response.body?.cancel();
    if (current !== session) return null;
    if (response.status === 401 && path !== "/api/login") {
      if (secretPost) {
        const rejected = await response.clone().json().catch(() => null);
        if (current !== session) return null;
        if (rejected?.error === "reauth_failed") return response;
      }
      showLogin(active ? "Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại." : "");
      return null;
    }
    return response;
  }

  // Load routes on demand. Refreshing the secrets panel never resets an edited project.
  const projectForm = $("project-form");
  const projectTools = projectForm.parentElement;
  let openProjectPanel = null, editingData = null, projectDirty = false, projectAnchor = null;
  projectForm.addEventListener("input", () => { projectDirty = true; });
  projectForm.addEventListener("change", () => { projectDirty = true; });
  let projectData = null;
  let settingsCatalogue = [];

  function settingsProject(id) {
    const entry = projectById(id);
    return entry && !entry.guessed ? entry : settingsCatalogue.find(row => row.project_id === id);
  }

  function mainSettingsName() {
    return settingsProject("legacy")?.project_name || (projectData ?? switcherProjectData)?.legacy_repo?.split("/").pop() || "Dự án chính";
  }

  // The shared catalogue may still be loading. Older servers only have the settings list.
  async function readSettingsCatalogue(signal) {
    if (settingsProject("legacy")) return [];
    try {
      const response = await request("/api/projects", { signal });
      if (response?.ok) {
        const { projects } = await response.json();
        if (Array.isArray(projects)) return projects;
      }
    } catch { /* the list below also works on its own */ }
    return [];
  }
  let editingProject = null;
  let projectRequest = null;
  let projectGroups = [];
  const projectErrors = {
    forbidden: "Bạn không có quyền xem hoặc thay đổi dự án này.",
    main_bad_mode: "Sai quyền tệp main-project.json. Cần root:tglistener và 0640. Bot không thể khởi động.",
    main_bad_owner: "Sai chủ tệp main-project.json. Cần root:tglistener. Bot không thể khởi động.",
    main_bad_format: "Tệp main-project.json bị hỏng. Bot không thể khởi động. Khôi phục bản đã kiểm tra trên máy chủ.",
    main_unreadable: "Không đọc được main-project.json. Kiểm tra quyền trên máy chủ.",
    main_pending: "Đang kiểm tra cấu hình mới. Bot chưa bắt đầu xử lý nhóm mới.",
    main_mismatch: "Bot và Admin đang dùng cấu hình khác nhau. Kiểm tra trạng thái khởi động trên máy chủ.",
    unchanged: "Tên kho và quyền xem chưa thay đổi.",
    visibility_changed: "Quyền xem kho đã thay đổi. Hãy vào Đổi kho GitHub và xác nhận trước khi sửa nhóm.",
    previous_changed: "Bản xem trước đã hết hạn hoặc công việc đã thay đổi. Hãy kiểm tra lại.",
    bot_state_changed: "Bot đã khởi động lại. Làm mới trước khi thay đổi.",
    write_not_ready: "Dịch vụ lưu cấu hình chưa sẵn sàng.",
    rate_limited: "Đã đạt giới hạn thay đổi trong giờ này. Hãy thử lại sau.",
    invalid_repo: "Nhập owner/repo hoặc đường dẫn repo trên github.com.",
    invalid_name: "Nhập tên dự án từ 1 đến 80 ký tự.",
    invalid_groups: "Chọn ít nhất một nhóm hợp lệ. Nếu đã quét từ lâu, hãy quét lại.",
    group_taken: "Nhóm đã được dùng, có việc cần giữ hoặc là nhóm cuối của dự án chính. Hãy quét lại và chọn nhóm khác.",
    confirm_transfer: "Hãy quét lại và xác nhận đúng các nhóm cần chuyển từ dự án chính.",
    repo_taken: "Repo đã có trong danh sách. Mở Chi tiết của dự án đó để thêm nhóm.",
    missing_token: "Chưa có token hợp lệ. Hãy nhập token riêng cho dự án.",
    repo_access: "Không đọc được repo hoặc Issues. Kiểm tra tên repo và quyền của token.",
    issues_disabled: "Repo đã lưu trữ, bị vô hiệu hóa hoặc chưa bật Issues.",
    repo_mismatch: "Repo không khớp với dự án đã lưu. Kiểm tra lại trên GitHub.",
    freeze_first: "Xác nhận các nhóm đang chạy trước khi thêm dự án.",
    shadow_first: "Hãy lưu thử nghiệm các nhóm đã chọn trước khi bật ghi thật.",
    live_disabled: "Cần xác nhận ghi thật và Listener phải chạy ở chế độ live.",
    reauth_failed: "Mật khẩu Admin chưa đúng. Nhập lại mật khẩu.",
    locked: "Đã có nhiều lần nhập sai mật khẩu. Hãy thử lại sau.",
    invalid_state: "Cấu hình dự án không hợp lệ. Kiểm tra Listener trên máy chủ.",
    stale: "Cấu hình đã thay đổi. Tải lại danh sách dự án trước khi tiếp tục.",
    busy: "Listener đang xử lý. Hãy thử lại sau khi hoàn tất.",
    limit: "Số nhóm hoặc dự án vượt giới hạn.",
    unavailable: "Chưa kết nối được với Listener. Kiểm tra trạng thái và phiên bản dịch vụ."
  };

  function projectStatus(message, tone = "") {
    const status = $("project-status");
    showNotice(status, { tone, text: message });
    if (tone === "error") status.focus();
  }

  function canLeaveProject() {
    return !projectDirty || window.confirm("Bạn có thay đổi chưa lưu. Bỏ các thay đổi này?");
  }

  function closeProject(reset = false) {
    if (openProjectPanel) {
      openProjectPanel.hidden = true;
      openProjectPanel.parentElement.querySelector(".project-toggle").setAttribute("aria-expanded", "false");
      openProjectPanel = null;
    }
    projectDirty = false;
    editingData = null;
    projectForm.reset();
    projectForm.hidden = true;
    $("project-token").value = $("project-password").value = "";
    $("project-drafts").hidden = true;
    $("project-drafts").replaceChildren();
    projectTools.append($("project-drafts"), projectForm);
    $("project-groups").replaceChildren();
    $("project-ops").replaceChildren();
    $("project-ops").setCustomValidity("");
    $("project-ops").removeAttribute("aria-invalid");
    setStatus($("project-ops-error"), "");
    projectGroups = [];
    editingProject = null;
    if (reset) {
      projectRequest?.abort();
      projectRequest = projectData = stageState = null;
      settingsCatalogue = [];
      stageRequest++;
      if (stagesDialog.open) stagesDialog.close();
      if (mainDialog.open) mainDialog.close();
      $("project-panel").inert = false;
      $("project-rows").replaceChildren();
      $("project-body").hidden = true;
      setText($("project-refresh"), "Xem dự án");
      projectStatus("");
    }
  }

  async function projectCall(op, args = {}) {
    if (projectRequest || !secretsData?.csrf_token) {
      projectStatus("Đang tải cấu hình. Hãy thử lại sau.", "error");
      return null;
    }
    const controller = new AbortController();
    projectRequest = controller;
    $("project-panel").inert = true;
    projectStatus(op === "scan" ? "Đang quét nhóm Telegram…" : "Đang xử lý…");
    try {
      const response = await request("/api/secrets/projects/" + op, {
        method: "POST", headers: { "Content-Type": "application/json", "X-CSRF-Token": secretsData.csrf_token },
        body: JSON.stringify(args), signal: AbortSignal.any([controller.signal, AbortSignal.timeout(48000)])
      });
      if (!response || projectRequest !== controller) return null;
      const data = await response.json();
      if (projectRequest !== controller) return null;
      if (op === "main-save" && (data.error === "submission_unknown" || (response.ok && data.job?.id !== args.id))) {
        return { uncertain: true };
      }
      if (!response.ok) throw new Error(data.error || (response.status === 403 ? "forbidden" : ""));
      if (["list", "save", "freeze"].includes(op)) {
        const entries = await readSettingsCatalogue(AbortSignal.any([controller.signal, AbortSignal.timeout(4000)]));
        if (projectRequest !== controller) return null;
        settingsCatalogue = entries;
      }
      projectStatus("");
      return data;
    } catch (error) {
      if (projectRequest === controller) {
        if (op === "list") {
          markRead("projects", false, projectErrors[error.message] || (error.message === "csrf" ? "Phiên xác nhận không hợp lệ." : ""));
          projectStatus("");
          $("project-panel").inert = false;
          return null;
        }
        if (op === "main-save" && ["AbortError", "TimeoutError", "TypeError", "SyntaxError"].includes(error.name)) {
          return { uncertain: true };
        }
        $("project-panel").inert = false;
        projectStatus(projectErrors[error.message] || "Chưa xác nhận được kết quả. Tải lại danh sách dự án.", "error");
      }
      return null;
    } finally {
      if (projectRequest === controller) {
        projectRequest = null;
        $("project-panel").inert = false;
      }
    }
  }

  // Which stage starts new work for a project. The models are the same for all of them, see AI & Provider.
  const stagesPath = "/api/agent-reports/stages", stagesDialog = $("stages-confirm"), stagesPassword = $("stages-password");
  const stageNames = { gd2: "GĐ2 · Phân tích", gd3: "GĐ3 · Sửa lỗi" };
  let stageState = null, stageAsked = null, stageRequest = 0;

  function paintStages(line, project, name, intake) {
    const state = stageState?.projects?.[project];
    const available = settingsProject(project)?.stages;
    const first = element("div", "stage");
    first.append(element("span", null, "GĐ1 · Đọc tin"), element("small", null, intake));
    line.replaceChildren(first, ...Object.entries(stageNames).map(([stage, label]) => {
      const missing = Array.isArray(available) ? !available.includes(stage)
        : stageState?.configured && typeof state?.[stage] !== "boolean";
      if (missing) return element("div", "stage stage-missing", label.split(" ")[0] + " · Chưa có cho dự án này");
      if (stageState?.configured === false || typeof state?.[stage] !== "boolean") {
        const item = element("div", "stage");
        const status = resourceReads.get("stages")?.ok === false ? "—" : !stageState ? "Đang đọc…"
          : stageState.configured === false ? "Dịch vụ chưa cấu hình"
          : available ? "Chưa có công tắc" : "Chưa có cho dự án này";
        item.append(element("span", null, label), element("small", null, status));
        return item;
      }
      const item = element("label", "stage stage-switch"), input = element("input"), text = element("span", null, label);
      input.type = "checkbox";
      input.setAttribute("role", "switch");
      input.setAttribute("aria-label", label + " cho " + name);
      input.checked = state[stage];
      input.disabled = resourceReads.get("stages")?.ok === false;
      input.id = "stage-" + project + "-" + stage;
      text.append(element("small", null, state[stage] ? "Đang bật" : "Đang tắt"));
      // The switch only moves once the server has taken the change.
      input.addEventListener("click", event => { event.preventDefault(); askStage(project, stage, name, !state[stage]); });
      item.append(input, text);
      return item;
    }));
  }

  function paintAllStages() {
    for (const line of $("project-rows").querySelectorAll(".project-stages")) paintStages(line, line.dataset.project, line.dataset.name, line.dataset.intake);
    paintProjectDelivery();
  }

  function paintProjectDelivery() {
    for (const line of $("project-rows").querySelectorAll(".project-stages")) {
      const { project, name } = line.dataset, entry = settingsProject(project);
      const on = stageState?.projects?.[project]?.gd3;
      const panel = line.parentElement.querySelector(".project-details");
      const badge = line.parentElement.querySelector(".project-alerts");
      const section = panel.querySelector(".project-delivery") || element("section", "project-delivery");
      const focused = section.contains(document.activeElement) && document.activeElement;
      const warning = label => {
        badge.hidden = !label;
        badge.firstElementChild.textContent = label;
        badge.setAttribute("aria-label", join(label, "Cảnh báo Admin của " + name));
      };
      if (!(entry?.stages ? entry.stages.includes("gd3") : typeof on === "boolean")) {
        badge.hidden = true;
        section.remove();
        continue;
      }
      if (!section.isConnected) panel.querySelector(".project-facts").after(section);
      section.setAttribute("aria-label", "Giao hàng · " + name);
      section.tabIndex = -1;
      const ship = shipFor(project), overview = ship?.overview, policy = overview?.policy;
      const failed = !policy || typeof policy.enabled !== "boolean" || sourceErrors.has(feedError("delivery", project));
      section.classList.toggle("read-stale", Boolean(failed || ship.stale));
      if (failed || ship.stale) {
        if (!section.childElementCount && ship === null && !sourceErrors.has(feedError("delivery", project))) {
          section.append(element("p", "batch-note", "GĐ3 chưa cấu hình."));
        }
        continue;
      }
      const tickets = overview.tickets, release = Boolean(entry?.release_repos);
      const rows = release ? [
        ["Gộp PR", "Bạn duyệt từng kho, thử trước, thật sau"],
        ["Trả lời", overview.gates?.telegram_send ? "Sau khi kiểm tra đạt bản thật" : "Chưa mở quyền gửi Telegram"]
      ] : [
        ["Merge", policy.auto_merge ? "Agent được ủy quyền" : "Thủ công (mặc định)"],
        ["Phản hồi", policy.auto_send ? "Tự gửi khi đủ điều kiện" : "Chờ Chủ hoặc Người duyệt gửi"]
      ];
      rows.push(["Xếp hàng tự làm", tickets.filter(t => t.state === "merge_queued" || t.state === "reply_queued").length + " ticket"]);
      if (policy.stopped || policy.enabled !== on) rows.unshift(["Nhận việc",
        policy.stopped ? "Dừng khẩn cấp" : policy.enabled ? "Đang bật" : "Đang tắt"]);
      const mode = element("div"), notices = element("div");
      mode.append(element("h4", "", "Chế độ cho ticket mới"), pairs(rows));
      // Staged delivery publishes its warnings on the individual tickets.
      const alerts = release && !("alerts" in overview) ? tickets.flatMap(ticket => {
        const info = stateInfo(ticket);
        return info.tone === "danger" ? [{ ticket: ticket.number, kind: info.label }] : [];
      }) : overview.alerts;
      const heading = element("h4", "project-alert-heading", "Cảnh báo Admin");
      heading.tabIndex = -1;
      notices.append(heading);
      const valid = Array.isArray(alerts) && alerts.every(alert => typeof alert?.kind === "string"
        && (alert.ticket == null || Number.isSafeInteger(alert.ticket) && alert.ticket > 0));
      section.toggleAttribute("data-alerts-missing", !valid);
      if (!valid) {
        section.classList.add("read-stale");
        continue;
      }
      warning(alerts.length ? alerts.length + " cảnh báo" : "");
      if (!alerts.length) {
        notices.append(element("p", "batch-note", "Không có cảnh báo."));
      } else {
        for (const alert of alerts) {
          const text = join(deliveryAlerts.get(alert.kind) || alert.kind, alert.first_at ? stamp(alert.first_at) : "");
          if (!alert.ticket) notices.append(element("p", "", text));
          else {
            const ticket = tickets.find(t => t.number === alert.ticket);
            const link = element("a", "", join("#" + alert.ticket, ticketTitle(ticket)));
            link.href = ticketHref(project, alert.ticket);
            notices.append(link, element("p", "", text));
          }
        }
      }
      if (policy.ops_alert === true) notices.append(element("p", "batch-note", "Cảnh báo cũng được gửi tới nhóm Ops."));
      section.readAt = sourceTimes.get(sourceTimeKey(feedError("delivery", project)));
      section.replaceChildren(mode, notices);
      if (focused) {
        const link = [...notices.querySelectorAll("a")].find(node => node.href === focused.href);
        (link || heading).focus({ preventScroll: true });
      }
    }
  }

  async function loadStages() {
    const seq = ++stageRequest;
    setStatus($("stages-status"), "");
    let next = { failed: true };
    try {
      const response = await request(stagesPath, { signal: AbortSignal.timeout(8000) });
      if (!response || seq !== stageRequest) return;
      if (response.ok) next = await response.json();
      else next.reason = readFailure(response).reason;
    } catch { /* Keep the last switches and report the read once. */ }
    if (seq !== stageRequest) return;
    if (!next.failed) stageState = next;
    markRead("stages", !next.failed, next.reason);
    paintAllStages();
  }

  function askStage(project, stage, name, on) {
    if (stagesDialog.open) return;
    stageAsked = { project, stage, on, name };
    setText($("stages-confirm-title"), (on ? "Bật " : "Tắt ") + stageNames[stage] + " cho " + name);
    setText($("stages-confirm-note"), on ? stage === "gd2"
      ? "Cho phép phân tích các ticket đang chờ khi Agent sẵn sàng."
      : "Cho phép bắt đầu sửa các ticket đã duyệt khi Agent sẵn sàng."
      : stage === "gd2" ? "Không phân tích thêm ticket nào của dự án này. Ticket đang phân tích vẫn làm xong, ticket mới chờ đến khi bạn bật lại."
        : "Không bắt đầu sửa thêm ticket nào của dự án này. Ticket đang sửa hoặc đang chờ triển khai vẫn làm xong, ticket đã duyệt chờ đến khi bạn bật lại.");
    setText($("stages-confirm-ok"), on ? "Bật" : "Tắt");
    setStatus($("stages-confirm-error"), "");
    stagesPassword.value = "";
    $("stages-confirm-ok").disabled = false;
    stagesDialog.showModal();
    stagesPassword.focus();
  }

  $("stages-confirm-cancel").addEventListener("click", () => stagesDialog.close());
  stagesDialog.addEventListener("close", () => { stagesPassword.value = ""; stageAsked = null; });
  $("stages-confirm-form").addEventListener("submit", async event => {
    event.preventDefault();
    const asked = stageAsked, ok = $("stages-confirm-ok");
    if (!asked || ok.disabled) return;
    const { project, stage, on, name } = asked;
    const body = JSON.stringify({ project, stage, on, confirm_password: stagesPassword.value });
    ok.disabled = true;
    stagesPassword.value = "";
    let message = "Chưa rõ kết quả. Đóng hộp rồi tải lại danh sách dự án.";
    try {
      const response = await request(stagesPath, { method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": stageState?.csrf_token ?? "" }, body });
      if (!response || stageAsked !== asked) return;
      const reply = await response.json();
      if (stageAsked !== asked) return;
      if (response.ok) {
        stageRequest++;
        stageState = { ...stageState, projects: reply.projects };
        markRead("stages");
        stagesDialog.close();
        paintAllStages();
        projectStatus((on ? "Đã bật " : "Đã tắt ") + stageNames[stage] + " cho " + name + ".", "ok");
        $("stage-" + project + "-" + stage)?.focus({ preventScroll: true });
        return;
      }
      message = { reauth_failed: "Sai mật khẩu Admin.", locked: "Xác thực tạm khóa. Thử lại sau " + (reply.retry_after || 60) + " giây.",
        busy: "Admin đang bận. Vui lòng thử lại." }[reply.error] ?? "Chưa đổi được. Hãy tải lại trang rồi thử lại.";
    } catch { /* the message above */ }
    if (stageAsked !== asked) return;
    ok.disabled = false;
    setStatus($("stages-confirm-error"), message);
    stagesPassword.focus();
  });

  function runBadge(item) {
    return statusBadge(...(item.mode === "paused" ? ["Tạm dừng", "hold"] : item.running === true ? ["Đang chạy", "ok"]
      : item.running === false ? ["Cần kiểm tra", "need"] : ["Chưa rõ trạng thái chạy", "idle"]));
  }

  // The main project runs inside the bot itself, the others have a process of their own.
  function mainRunBadge() {
    const tag = runBadge({ running: { running: true, stopped: false }[secretsData?.bot?.state] });
    tag.id = "project-main-state";
    return tag;
  }

  function dismissProject() {
    const trigger = openProjectPanel?.parentElement.querySelector(".project-toggle") || $("project-add");
    closeProject();
    projectStatus("");
    if (location.hash.startsWith("#secrets/projects/")) history.replaceState(history.state, "", "#secrets/projects");
    trigger.focus();
  }

  function followProjectLink() {
    if (!projectAnchor || !projectData) return;
    const [, id, warnings] = projectAnchor;
    projectAnchor = null;
    showProject(id, Boolean(warnings));
  }

  function showProject(id, warnings = false) {
    const panel = $("project-details-" + id);
    if (!panel) return;
    if (openProjectPanel !== panel) {
      if (!canLeaveProject()) return;
      closeProject();
      openProjectPanel = panel;
      panel.hidden = false;
      panel.parentElement.querySelector(".project-toggle").setAttribute("aria-expanded", "true");
      const item = projectData.projects.find(item => String(item.id) === id);
      if (item) editProject(item);
    }
    if (location.hash.startsWith("#secrets/projects/")) {
      history.replaceState(history.state, "", "#secrets/projects/" + id + (warnings ? "/warnings" : ""));
    }
    const target = warnings && (panel.querySelector(".project-alert-heading") || panel.querySelector(".project-delivery"));
    const heading = target || panel.querySelector("h4");
    heading.focus({ preventScroll: true });
    heading.scrollIntoView({ block: warnings ? "center" : "nearest" });
  }

  // Main project. The running bot owns the scan and the one-use preview.
  const mainDialog = $("main-confirm");
  let mainPlan, mainSaving;
  function mainControls(panel, data) {
    const main = data.main, buttons = element("div", "profiles-actions"), fields = element("div", "secret-editor");
    fields.hidden = true;
    const note = element("p", "batch-note", "Chỉ đổi tên hoặc chuyển chủ trong cùng một kho GitHub. Kho khác ID có thể trùng số ticket cũ nên chưa thể chuyển.");
    panel.append(note);
    if (data.wildcard) return;
    if (!main) return panel.append(element("p", "batch-note", "Cần cập nhật Listener để thay đổi dự án chính."));
    if (main.updated_at) panel.append(element("p", "batch-note", "Chủ đã cập nhật lúc " + dateTime(main.updated_at)));
    if (main.public) panel.append(element("p", "batch-note", "Kho đang công khai. GĐ2 tạm dừng. Ticket không kèm ảnh gốc hoặc trích dẫn đầy đủ."));
    const selected = () => [...fields.querySelectorAll(".main-groups input:checked")].map(input => Number(input.value));
    async function preview(kind, values = {}) {
      const plan = await projectCall("main-preview", { kind, ...values, revision: data.revision, main_revision: main.revision });
      if (!plan || !panel.isConnected || panel.hidden) return;
      if (plan.different) return projectStatus(plan.checked.repo + " · ID " + plan.checked.id +
        (plan.checked.public ? " · Công khai" : " · Riêng tư") + ". Kho hiện tại có ID " + plan.current_id +
        ". Không thể chuyển sang kho khác ID vì có thể trùng số ticket. Kho mới không được nhận ảnh gốc hoặc trích dẫn đầy đủ.", "error");
      if (plan.blockers.length) {
        const work = element("div", "main-work"), list = element("ul");
        for (const { chat, kind, ref } of plan.blockers) {
          list.append(element("li", "", (data.legacy_titles?.[chat] || "Nhóm") + " (" + chat + ") · " + kind + " · " + ref));
        }
        work.tabIndex = -1;
        work.setAttribute("role", "alert");
        work.append(element("strong", "delivery-error", "Hãy hoàn tất hoặc đóng các việc sau trước khi bỏ nhóm."), list);
        fields.querySelector(".main-work")?.remove();
        fields.hidden = false;
        fields.append(work);
        work.focus();
        return;
      }
      mainPlan = { ...plan, bot_ref: secretsData.bot.instance };
      const { before, after } = plan;
      const changes = $("main-changes");
      const group = (scope, id) => scope.titles[id] + " (" + id + ")";
      const labels = scope => scope.groups.map(id => group(scope, id)).join(", ");
      changes.replaceChildren();
      const add = text => changes.append(element("p", "", text));
      setText($("main-confirm-title"), { groups: "Đổi nhóm Telegram", repo: "Đổi kho GitHub", rollback: "Quay về lựa chọn trước" }[kind]);
      add((before.repo === after.repo ? after.repo : before.repo + " → " + after.repo)
        + " · ID " + after.id + (after.public ? " · Công khai" : " · Riêng tư"));
      if (before.public !== after.public) add(before.public ? "Công khai → Riêng tư" : "Riêng tư → Công khai");
      add("Đã đọc kho và Issues bằng token đã lưu. Chưa thử ghi. Liên kết ticket cũ được giữ.");
      add(labels(before) === labels(after) ? "Giữ nhóm " + labels(after) : labels(before) + " → " + labels(after));
      for (const id of after.groups.filter(id => !before.groups.includes(id))) {
        add("Thêm " + group(after, id) + " từ lúc lưu. " + (after.decide.includes(id)
          ? "Trợ lý được quyết định." : "Trợ lý không được quyết định. Bot áp dụng quy tắc hiện có."));
      }
      for (const id of before.groups.filter(id => !after.groups.includes(id))) {
        add("Dừng nhận tin từ " + group(before, id) + ". Giữ lịch sử và ticket.");
      }
      if (before.repo !== after.repo && !after.public) add("GĐ2 cần quyền và cấu hình máy chủ khớp với tên kho mới.");
      $("main-public").hidden = !after.public;
      $("main-accept").required = after.public;
      $("main-accept").checked = false;
      $("main-password").value = "";
      $("main-submit").disabled = false;
      setStatus($("main-error"), "");
      mainDialog.showModal();
      mainDialog.scrollTop = 0;
      $("main-confirm-title").focus({ preventScroll: true });
    }
    fields.classList.add("main-editor");
    fields.addEventListener("input", () => {
      projectDirty = true;
      fields.querySelector(".main-work")?.remove();
    });
    const cancel = () => { projectDirty = false; fields.hidden = true; fields.replaceChildren(); buttons.firstChild.focus(); };
    buttons.append(projectButton("Đổi nhóm Telegram", async () => {
      if (!canLeaveProject()) return;
      const result = await projectCall("scan");
      if (!result || !panel.isConnected || panel.hidden) return;
      projectDirty = false;
      const current = new Set(data.legacy_groups);
      const used = new Set(data.projects.flatMap(p => [...p.groups, p.ops_chat_id]));
      const choices = new Map(data.legacy_groups.map(id => [id, data.legacy_titles?.[id] || "Nhóm hiện tại"]));
      for (const { id, title } of result.groups) if (id !== data.legacy_ops_chat_id) choices.set(id, title);
      const list = element("div", "main-groups"), actions = element("div", "profiles-actions");
      list.setAttribute("role", "group");
      list.setAttribute("aria-label", "Nhóm nguồn");
      for (const [id, title] of choices) {
        const row = element("label"), input = element("input");
        input.type = "checkbox";
        input.value = id;
        input.checked = current.has(id);
        input.disabled = used.has(id);
        row.append(input, element("strong", "", title), element("span", "batch-note", id + (input.disabled ? " · Đã có dự án" : "")));
        list.append(row);
      }
      const allow = element("label", "main-choice"), grant = element("input");
      grant.type = "checkbox";
      allow.append(grant, document.createTextNode("Cho phép trợ lý quyết định trong các nhóm vừa thêm"));
      allow.hidden = true;
      list.addEventListener("change", () => {
        grant.checked = false;
        allow.hidden = !main.can_decide || !selected().some(id => !current.has(id));
      });
      actions.append(projectButton("Xem thay đổi", () => preview("groups", { groups: selected(),
        decide: grant.checked ? selected().filter(id => !current.has(id)) : [] })), projectButton("Hủy", cancel));
      fields.replaceChildren(element("strong", "", "Nhóm Telegram"), list, allow, actions);
      fields.hidden = false;
      list.querySelector("input")?.focus();
    }), projectButton("Đổi kho GitHub", () => {
      if (!canLeaveProject()) return;
      projectDirty = false;
      const label = element("label", "delivery-field", "Kho GitHub"), input = element("input");
      input.className = "field";
      input.placeholder = "owner/repo";
      input.value = data.legacy_repo;
      input.maxLength = 180;
      input.spellcheck = false;
      label.append(input);
      const actions = element("div", "profiles-actions");
      actions.append(projectButton("Kiểm tra", () => preview("repo", { repo: input.value })), projectButton("Hủy", cancel));
      fields.replaceChildren(label, element("p", "batch-note", "Dùng token GitHub đã lưu. Chỉ đọc kho và Issues."), actions);
      fields.hidden = false;
      input.select();
    }));
    if (main.rollback) buttons.append(projectButton("Quay về lựa chọn trước", () => {
      if (canLeaveProject()) return preview("rollback");
    }));
    panel.append(buttons, fields);
  }

  $("main-cancel").addEventListener("click", () => mainDialog.close());
  mainDialog.addEventListener("close", () => {
    if (!mainDialog.open) { mainPlan = null; $("main-password").value = ""; }
  });
  $("main-confirm-form").addEventListener("submit", async event => {
    event.preventDefault();
    const plan = mainPlan;
    if (!plan || $("main-submit").disabled) return;
    if (secretPendingId || secretSubmission || secretRetryId) return setStatus($("main-error"), "Đang lưu thay đổi khác. Vui lòng chờ.");
    $("main-submit").disabled = true;
    const id = secretId();
    const request = projectCall("main-save", { id, ref: plan.ref, kind: plan.kind, bot_ref: plan.bot_ref,
      public: $("main-accept").checked, confirm_password: $("main-password").value });
    $("main-password").value = "";
    const reply = await request;
    if (!reply) {
      $("main-submit").disabled = false;
      setStatus($("main-error"), $("project-status").textContent);
      return;
    }
    projectDirty = false;
    mainDialog.close();
    mainSaving = id;
    rememberSecretId(id);
    if (reply.uncertain) projectStatus("Đang nối lại để xác nhận kết quả. Không gửi lại lúc này.");
    resumeSecretTracking(reply.job);
    $("project-status").focus();
  });

  async function mainProgress(job) {
    if (job.phase !== "done") {
      const phase = { queued: "Đang chờ lưu", saving: "Đang lưu", stopping: "Đang dừng bot",
        starting: "Đang khởi động bot", health: "Đang kiểm tra bot đọc các nhóm Telegram",
        restoring: "Đang khôi phục lựa chọn trước" }[job.phase];
      projectStatus((phase || (job.phase.startsWith("rollback") ? "Đang khởi động lại cấu hình cũ" : "Đang kiểm tra cấu hình")) + "…");
      return;
    }
    finishSecretTracking();
    mainSaving = null;
    secretLastDoneId = job.id;
    const code = job.result.code;
    await refreshSecrets();
    if (view !== "secrets") return;
    await loadProjectsForSwitcher();
    let loaded = await loadProjects(false);
    for (let attempt = 0; !loaded && attempt < 3 && view === "secrets"; attempt++) {
      await new Promise(resolve => setTimeout(resolve, 1000));
      if (view !== "secrets" || projectDirty) return;
      loaded = await loadProjects(false);
    }
    if (!loaded && code === "ok_restarted") {
      return projectStatus("Bot đã đọc được nhóm nhưng Admin chưa tải lại được dự án. Hãy làm mới trước khi sửa tiếp.", "warning");
    }
    const message = { ok_restarted: "Đã lưu. Bot đã khởi động lại và đọc được các nhóm.",
      restart_failed_rolled_back: "Bot không khởi động được hoặc không đọc được nhóm. Đã khôi phục lựa chọn trước và khởi động lại bot.",
      config_invalid_rolled_back: "Cấu hình không hợp lệ. Đã khôi phục lựa chọn trước.",
      rollback_restart_failed: "Đã khôi phục cấu hình nhưng bot chưa chạy. Kiểm tra máy chủ.",
      write_failed_rolled_back: "Không lưu được. Đã giữ cấu hình cũ." }[code];
    projectStatus(message || "Chưa xác nhận được thay đổi. Kiểm tra lịch sử và trạng thái bot trên máy chủ.", code === "ok_restarted" ? "ok" : "error");
    $("project-status").focus();
  }

  function renderProjects(data, refresh = false) {
    const previous = refresh && openProjectPanel?.id;
    const keep = refresh && projectDirty;
    const keepMain = keep && previous === "project-details-legacy" && openProjectPanel.querySelector(".main-editor");
    if (keepMain) {
      projectStatus("Danh sách đã tải lại. Hãy hủy bản đang sửa để xem dữ liệu mới.", "warning");
      return;
    }
    if (keep) projectTools.append($("project-drafts"), projectForm);
    else closeProject();
    openProjectPanel = null;
    projectData = data;
    markRead("projects");
    setSwitcherProjectData(data);
    $("project-body").hidden = false;
    setText($("project-refresh"), "Làm mới danh sách");
    const rows = $("project-rows");
    const previousDelivery = new Map([...rows.querySelectorAll(".project-stages")].map(line =>
      [line.dataset.project, line.parentElement.querySelector(".project-delivery")]));
    rows.replaceChildren();
    const titles = data.legacy_titles || Object.fromEntries([...batches.values()].filter(row => row.chat_label)
      .map(row => [row.chat_id, row.chat_label]));
    const main = { id: "legacy", name: mainSettingsName(), repo: data.legacy_repo, groups: data.legacy_groups, titles,
      mode: data.live_allowed === true ? "live" : data.live_allowed === false ? "shadow" : null, wildcard: data.wildcard };
    for (const item of [main, ...data.projects]) {
      const project = String(item.id), entry = settingsProject(project);
      const name = entry?.project_name || item.name;
      const scope = item.wildcard ? "Tất cả nhóm" : item.groups.map(id => item.titles?.[id]
        ? item.titles[id] + " (" + id + ")" : "Nhóm " + id).join(", ");
      const repo = (item === main && data.main ? item.repo : entry?.repo) || item.repo || "Chưa cấu hình kho mã";
      const opsId = item.ops_chat_id || data.legacy_ops_chat_id;
      const ops = opsId ? (item.ops_title || titles[opsId] || "Nhóm Ops") + " (" + opsId + ")"
        : opsId === null ? "Chưa đặt nhóm Ops" : "Nhóm Ops hiện tại của Listener";
      const decisions = entry?.owner_decisions === false ? "Không có bước duyệt ticket" : "";
      const intake = { live: "Ghi ticket thật", shadow: "Thử nghiệm", paused: "Tạm dừng" }[item.mode] || "Chưa rõ chế độ";
      const line = element("div"), info = element("div");
      line.setAttribute("role", "group");
      line.setAttribute("aria-label", name);
      info.append(element("strong", null, name), element("div", "batch-note", join(repo, decisions)));
      const panel = element("section", "project-details"), header = element("div", "secret-panel-heading");
      panel.id = "project-details-" + project;
      panel.hidden = true;
      const title = element("h4", "", "Chi tiết " + name);
      title.id = panel.id + "-title";
      title.tabIndex = -1;
      panel.setAttribute("aria-labelledby", title.id);
      const close = () => { if (canLeaveProject()) dismissProject(); };
      header.append(title, projectButton("Đóng", close));
      const facts = pairs([["Kho mã", repo], ["Nhóm Telegram", scope || "Chưa có nhóm"],
        ["Nhóm Ops nhận phản hồi", ops], ["Chế độ GĐ1", intake]]);
      facts.classList.add("project-facts");
      panel.append(header, facts);
      if (item === main) {
        mainControls(panel, data);
        if (item.wildcard) panel.append(projectButton("Xác nhận phạm vi nhóm", confirmGroupScope));
      } else if (item.mode === "shadow") {
        panel.append(projectButton("Xem bản nháp", () => showDrafts(item)));
      }
      const badges = element("div", "project-badges");
      const badge = element("button", "project-alerts");
      badge.type = "button";
      badge.append(statusBadge("", "need"));
      badge.addEventListener("click", () => showProject(project, true));
      badge.setAttribute("aria-controls", panel.id);
      badges.append(item === main ? mainRunBadge() : runBadge(item), badge);
      const controls = element("div", "profiles-actions project-controls");
      const toggle = projectButton("Chi tiết", () => panel.hidden ? showProject(project) : close());
      toggle.classList.add("project-toggle");
      toggle.setAttribute("aria-expanded", "false");
      toggle.setAttribute("aria-controls", panel.id);
      controls.append(projectButton("Theo dõi", () => monitorProject(project)), toggle);
      line.append(info, badges, controls);
      const part = element("div", "project-stages");
      part.setAttribute("role", "group");
      part.setAttribute("aria-label", "Giai đoạn của " + name);
      Object.assign(part.dataset, { project, name, intake });
      paintStages(part, project, name, intake);
      if (previousDelivery.get(project)) panel.querySelector(".project-facts").after(previousDelivery.get(project));
      line.append(part, panel);
      rows.append(line);
      if (panel.id === previous) {
        openProjectPanel = panel;
        toggle.setAttribute("aria-expanded", "true");
        panel.hidden = false;
        if (keep) panel.append($("project-drafts"), projectForm);
        else if (item !== main) editProject(item);
      }
    }
    if (keep && previous && !openProjectPanel) projectStatus("Dự án không còn trong danh sách. Hãy kiểm tra lại trước khi lưu.", "error");
    paintProjectDelivery();
    followProjectLink();
    void loadStages();
    if (!ticketWatcher && rows.querySelector(".project-delivery")) void watchTickets();
  }

  async function showDrafts(item) {
    const data = await projectCall("drafts", { id: item.id });
    if (!data || !openProjectPanel || editingProject?.id !== item.id) return;
    const panel = $("project-drafts");
    projectForm.before(panel);
    panel.replaceChildren();
    panel.append(element("h4", null, "Bản nháp · " + item.repo));
    if (!data.drafts.length) panel.append(element("p", "batch-note", "Chưa có tin mới đủ điều kiện tạo ticket."));
    for (const draft of data.drafts) {
      const summary = element("div");
      summary.append(element("strong", null, draft.title),
        element("p", null, draft.summary), element("p", "batch-note",
          item.titles[draft.chat_id] + " · Tin " + draft.message_id + " · " + dateTime(draft.processed_at)));
      panel.append(summary);
    }
    panel.append(projectButton("Đóng bản nháp", () => {
      panel.hidden = true;
      openProjectPanel.querySelector("h4").focus();
    }));
    panel.hidden = false;
    panel.focus();
  }

  function selectedGroups() {
    return Array.from($("project-groups").querySelectorAll("input:checked"), node => Number(node.value));
  }

  function transfers() {
    if (editingProject || editingData.wildcard) return [];
    const ids = new Set([...selectedGroups(), Number($("project-ops").value)]);
    return projectGroups.filter(group => group.transferable && ids.has(group.id));
  }

  function showGroups() {
    const list = $("project-groups");
    const chosen = new Set(selectedGroups());
    list.replaceChildren();
    const freeze = editingData.wildcard;
    const used = new Set(editingData.projects.flatMap(item => [...item.groups, item.ops_chat_id]));
    const assigned = new Set(editingProject?.groups);
    const ops = $("project-ops");
    const selectedOps = Number(ops.value) || (!ops.options.length && editingProject?.ops_chat_id);
    ops.replaceChildren(new Option("Dùng nhóm Ops hiện tại của Listener", ""));
    if (editingProject?.ops_chat_id) {
      const { ops_chat_id: id, ops_title: title } = editingProject;
      ops.add(new Option(title + " (" + id + ")", String(id)));
    }
    const normalize = s => s.normalize("NFKC").toLowerCase().replace(/[^\p{L}\p{N}]+/gu, " ").trim();
    const slug = normalize($("project-repo").value.trim().replace(/\/$/, "").split("/").pop().replace(/\.git$/, ""));
    const matches = title => !freeze && slug && (" " + normalize(title) + " ").includes(" " + slug + " ");
    const groups = new Map(projectGroups.map(item => [item.id, item]));
    for (const id of assigned) groups.set(id, { id, title: editingProject.titles[id] });
    const sorted = [...groups.values()].sort((a, b) => Number(!!matches(b.title)) - Number(!!matches(a.title)));
    const canTransfer = group => !freeze && !editingProject && group.transferable;
    const unavailable = group => used.has(group.id) || (group.locked && !canTransfer(group));
    for (const group of sorted) {
      if (freeze || unavailable(group)) continue;
      ops.add(new Option(group.title + " (" + group.id + ")" + (canTransfer(group) ? " · Chuyển từ dự án chính" : ""),
        String(group.id)));
    }
    if (selectedOps) ops.value = String(selectedOps);
    const missingOps = ops.selectedIndex < 0;
    if (missingOps) {
      const option = new Option("Nhóm " + selectedOps + " không còn khả dụng", String(selectedOps));
      option.disabled = true;
      ops.add(option);
      option.selected = true;
    }
    ops.setCustomValidity(missingOps ? "Hãy chọn lại nhóm Ops trước khi lưu." : "");
    if (missingOps) ops.setAttribute("aria-invalid", "true");
    else ops.removeAttribute("aria-invalid");
    setStatus($("project-ops-error"), missingOps ? "Nhóm Ops đã chọn không còn khả dụng. Hãy chọn lại nhóm." : "");
    ops.disabled = editingProject?.mode === "live";
    setText($("project-ops-guide"), ops.disabled
      ? "Để đổi nhóm Ops, chuyển dự án sang Thử nghiệm trước."
      : "Quét nhóm để chọn Ops riêng. Nhóm Ops không dùng làm nguồn tạo ticket.");
    for (const group of sorted) {
      const label = element("label");
      const check = element("input");
      check.type = "checkbox";
      check.value = group.id;
      const isOps = group.id === Number(ops.value);
      check.disabled = isOps || unavailable(group);
      check.checked = freeze ? true : assigned.has(group.id) || (!check.disabled && chosen.has(group.id));
      label.append(check, element("strong", null, group.title), element("span", "batch-note", String(group.id)));
      const hint = assigned.has(group.id) ? "Đã liên kết" : isOps ? "Nhóm Ops"
        : used.has(group.id) ? "Đã có dự án" : canTransfer(group) ? "Chuyển từ dự án chính"
          : group.locked ? "Luồng cũ" : matches(group.title) ? "Tên khớp với repo" : "";
      if (hint) {
        const badge = statusBadge(hint, check.disabled ? "idle" : "run");
        label.append(badge);
      }
      list.append(label);
    }
  }

  function updateProjectMode() {
    const freeze = editingData.wildcard;
    const sources = new Set(selectedGroups());
    const ops = $("project-ops");
    for (const option of ops.options) {
      option.disabled = sources.has(Number(option.value)) || (option.selected && !ops.validity.valid);
    }
    const added = [...sources].some(id => !editingProject?.groups.includes(id));
    const live = $("project-live");
    const needsTrial = !!editingProject && (editingProject.mode === "paused" || added);
    live.disabled = freeze || !editingData.live_allowed || needsTrial;
    if (live.disabled && live.checked) projectForm.elements["project-mode"].value = "shadow";
    const mode = projectForm.elements["project-mode"].value;
    const pauseOnly = !!editingProject && mode === "paused";
    ops.disabled = pauseOnly || editingProject?.mode === "live";
    for (const id of ["project-repo-fields", "project-scan", "project-groups"]) $(id).inert = pauseOnly;
    $("project-repo-fields").hidden = freeze || pauseOnly;
    $("project-scan").hidden = pauseOnly;
    $("project-groups").hidden = pauseOnly;
    $("project-ops-field").hidden = pauseOnly;
    $("project-guide").parentElement.parentElement.hidden = pauseOnly;
    const repo = $("project-repo").value.trim().replace(/^https:\/\/github\.com\//, "")
      .replace(/\/$/, "").replace(/\.git$/, "") || "repo đã nhập";
    const moved = transfers().map(g => g.title + " (" + g.id + ")" +
      (g.id === Number($("project-ops").value) ? " làm nhóm Ops" : ""));
    $("project-transfer-warning").hidden = !moved.length;
    $("project-confirm-transfer").required = !!moved.length;
    $("project-confirm-transfer").checked = false;
    setText($("project-transfer-label"), "Tôi xác nhận chuyển " + moved.join(", ") + " từ " +
      mainSettingsName() + " sang " + repo + ". Lịch sử xử lý của nhóm sẽ hiển thị trong dự án nhận nhóm.");
    $("project-warning").hidden = !live.checked;
    $("project-confirm-live").required = live.checked;
    $("project-confirm-live").checked = false;
    setText($("project-confirm-label"), "Xác nhận ghi ticket thật vào " + repo + " cho tin mới. Phản hồi qua " +
      (ops.value ? ops.selectedOptions[0].text : "nhóm Ops hiện tại của Listener") + ".");
    setText($("project-effect"), mode === "paused" ? "Dừng xử lý các nhóm này. Liên kết với repo vẫn được giữ."
      : live.checked ? "Chỉ xử lý tin mới. Bản nháp cũ không được gửi lên GitHub."
        : "Chỉ xem bản nháp trong Admin. Không ghi GitHub hoặc phản hồi Telegram." +
          (needsTrial ? " Lưu thử nghiệm trước khi bật ghi thật." : ""));
    setText($("project-save"), freeze ? "Giữ các nhóm đã chọn"
      : live.checked ? "Bật ghi ticket thật" : mode === "paused" ? "Tạm dừng" : "Lưu thử nghiệm");
  }

  function editProject(item = null) {
    // Never submit an old draft against a revision received by a later list refresh.
    editingData = projectData;
    if (openProjectPanel) openProjectPanel.append(projectForm);
    editingProject = item;
    const freeze = editingData.wildcard;
    projectForm.hidden = false;
    projectStatus("");
    setText($("project-heading"), freeze ? "Xác nhận phạm vi nhóm của " + mainSettingsName() : item ? "Chỉnh sửa dự án" : "Thêm dự án");
    for (const id of ["project-repo-fields", "project-ai", "project-settings"]) $(id).hidden = freeze;
    setText($("project-guide"), freeze
      ? "Listener đang nghe tất cả nhóm. Quét và giữ các nhóm đang chạy trước khi mời Listener vào nhóm mới. Sau khi lưu, các nhóm chưa gán sẽ được bỏ qua. Nhóm đã có lịch sử luôn được giữ."
      : "Tên nhóm chỉ dùng để gợi ý. Chọn nhóm theo ID. Nếu chuyển nhóm từ dự án chính, bạn cần xác nhận trước khi lưu.");
    $("project-repo").readOnly = !!item;
    $("project-repo").value = item?.repo || "";
    $("project-name").value = item?.name || "";
    $("project-saved").hidden = !item?.custom;
    $("project-credential").value = item?.custom ? "saved" : "default";
    $("project-token").hidden = true;
    setStatus($("project-access"), "");
    projectForm.elements["project-mode"].value = item?.mode || "shadow";
    showGroups();
    updateProjectMode();
    if (!openProjectPanel) $("project-heading").focus();
  }

  function confirmGroupScope() {
    if (projectForm.hidden) editProject();
    $("project-heading").focus();
  }

  function projectArgs() {
    const credential = $("project-credential").value;
    return { id: editingProject?.id, revision: editingData.revision, repo: $("project-repo").value,
      credential, token: credential === "custom" ? $("project-token").value : undefined };
  }

  async function loadProjects(add) {
    if (add && !canLeaveProject()) return;
    const data = await projectCall("list");
    if (data) {
      renderProjects(data, !add);
      if (add && data.wildcard) {
        showProject("legacy");
        confirmGroupScope();
      } else if (add) editProject();
    }
    return data;
  }

  $("project-refresh").addEventListener("click", () => loadProjects(false));
  $("project-add").addEventListener("click", () => loadProjects(true));
  $("project-cancel").addEventListener("click", dismissProject);
  $("project-repo-fields").addEventListener("input", event => {
    setStatus($("project-access"), "");
    if (event.target === $("project-repo")) showGroups();
    updateProjectMode();
  });
  $("project-credential").addEventListener("change", () => {
    $("project-token").value = "";
    $("project-token").hidden = $("project-credential").value !== "custom";
  });
  $("project-check").addEventListener("click", async () => {
    const result = await projectCall("check", projectArgs());
    setStatus($("project-access"), result ? "Đọc được repo và Issues. Quyền ghi chưa được thử." : "");
  });
  $("project-scan").addEventListener("click", async () => {
    const result = await projectCall("scan");
    if (!result) return;
    const previous = selectedGroups();
    projectGroups = result.groups;
    showGroups();
    updateProjectMode();
    const remaining = new Set(selectedGroups());
    if (previous.some(id => !remaining.has(id)) || !$("project-ops").validity.valid) {
      projectStatus("Một số nhóm đã chọn không còn khả dụng. Kiểm tra lại nhóm nguồn và nhóm Ops.", "error");
      return;
    }
    if (!projectGroups.length) projectStatus("Không có nhóm. Kiểm tra tài khoản Telegram của Listener.");
  });
  $("project-groups").addEventListener("change", updateProjectMode);
  $("project-ops").addEventListener("change", () => {
    showGroups();
    updateProjectMode();
  });
  for (const radio of projectForm.elements["project-mode"]) radio.addEventListener("change", updateProjectMode);
  projectForm.addEventListener("submit", async event => {
    event.preventDefault();
    const freeze = editingData.wildcard;
    const groups = selectedGroups();
    if (!groups.length) return projectStatus(projectErrors.invalid_groups, "error");
    const pauseOnly = editingProject && projectForm.elements["project-mode"].value === "paused";
    const args = freeze ? { revision: editingData.revision } : pauseOnly ? {
      revision: editingData.revision, id: editingProject.id, repo: editingProject.repo,
      credential: editingProject.custom ? "saved" : "default", mode: "paused"
    } : {
      ...projectArgs(), name: $("project-name").value, mode: projectForm.elements["project-mode"].value,
      ops_chat_id: Number($("project-ops").value) || null,
      confirmed_transfer_ids: $("project-confirm-transfer").checked ? transfers().map(g => g.id) : [],
      confirm_live: $("project-confirm-live").checked
    };
    if (!pauseOnly) args.groups = groups;
    args.confirm_password = $("project-password").value;
    $("project-password").value = "";
    const result = await projectCall(freeze ? "freeze" : "save", args);
    if (result) {
      renderProjects(result);
      projectStatus(freeze ? "Đã lưu phạm vi nhóm. Có thể thêm dự án mới." : "Đã lưu cấu hình dự án.", "ok");
      $("project-status").focus();
    }
  });

  function secretBadge(item) {
    const state = item.expiry_state === "expired" || item.expiry_state === "expiring" ? item.expiry_state : item.state;
    const tone = state === "ok" ? "ok" : ["expiring", "missing"].includes(state) ? "need"
      : ["expired", "bad_mode", "bad_owner", "bad_format"].includes(state) ? "danger" : "idle";
    const text = state === "expired" ? "Cần thay" : state === "missing" ? "Chưa cấu hình"
      : state === "expiring" && item.status === "OK" ? "Sắp hết hạn" : item.status === "OK" ? "Đã cấu hình" : item.status || "Chưa xác nhận";
    const badge = statusBadge(text, tone);
    badge.classList.add("secret-state");
    badge.dataset.state = item.state;
    return badge;
  }

  function secretCommand(command) {
    const row = element("div", "secret-command");
    const code = element("code", null, command);
    const button = element("button", "action-btn", "Sao chép");
    button.type = "button";
    button.setAttribute("aria-label", "Sao chép lệnh " + command);
    button.addEventListener("click", () => copySecretText(row, code, button));
    row.append(code, button);
    return row;
  }

  async function copySecretText(row, code, button) {
    const command = code.textContent;
    let copied = false;
    try {
      if (navigator.clipboard) {
        await navigator.clipboard.writeText(command);
        copied = true;
      }
    } catch {
      // Plain HTTP on the private network may not expose the Clipboard API.
    }
    if (!copied) {
      const buffer = element("textarea", "secret-copy-buffer");
      buffer.value = command;
      buffer.readOnly = true;
      buffer.tabIndex = -1;
      row.append(buffer);
      try {
        buffer.select();
        copied = document.execCommand("copy");
      } catch {
        // Leave the exact command selected for manual copy.
      } finally {
        buffer.remove();
        button.focus({ preventScroll: true });
      }
    }
    if (!copied) {
      const selection = window.getSelection();
      const range = document.createRange();
      range.selectNodeContents(code);
      selection.removeAllRanges();
      selection.addRange(range);
    }
    button.textContent = copied ? "Đã chép" : "Chép thủ công";
    const label = { "profiles-copy": "mã", "vendors-copy": "đường dẫn" }[button.id] || "lệnh";
    setText($("copy-status"), copied ? "Đã sao chép " + label + "." : "Đã chọn " + label + " để sao chép thủ công.");
  }

  const auditWriteBlockMessages = {
    audit_migration_required: "Chưa khởi tạo audit. Owner cần chạy sudo tg-triage secrets migrate-audit trên server.",
    audit_legacy_changed: "Audit cũ đã thay đổi. Owner cần đối soát phần ghi thêm hoặc xác minh bản lưu để ngừng dùng log cũ theo runbook.",
    audit_legacy_unsafe: "Đường dẫn audit cũ không an toàn hoặc không đọc được. Owner cần kiểm tra quyền và đường dẫn theo runbook.",
    audit_legacy_reappeared: "Audit cũ đã ngừng dùng nhưng lại xuất hiện. Giữ nguyên file và báo Owner đối soát theo runbook."
  };
  const migrateAuditCommand = "sudo tg-triage secrets migrate-audit";

  const resourceReads = new Map();
  const resourceLabels = { prices: "Giá model", keys: "Key và tài khoản", models: "Model GĐ2, GĐ3", vendors: "Hãng AI",
    projects: "Dự án", stages: "Giai đoạn", history: "Lịch sử" };

  function markRead(source, ok = true, reason = "") {
    resourceReads.set(source, { ok, reason, at: ok ? Date.now() : resourceReads.get(source)?.at });
    paintReadTimes();
  }

  function paintReadTimes() {
    const target = $("secrets-updated");
    const sources = { models: ["keys", "models", "vendors", "prices"], projects: ["keys", "projects", "stages"], history: ["history"], keys: ["keys"] };
    const names = sources[resourceTab] ?? Object.keys(resourceLabels).filter(name => resourceReads.has(name));
    const failed = names.filter(name => resourceReads.get(name)?.ok === false);
    const labelFor = source => source === "keys" && resourceTab === "models" ? "GĐ1 và tài khoản" : resourceLabels[source];
    const problems = failed.map(name => {
      const read = resourceReads.get(name);
      return [labelFor(name), read.at / 1000, read.reason];
    });
    if (resourceTab === "projects") {
      for (const [id, row] of feeds) {
        const key = feedError("delivery", id);
        const section = $("project-rows").querySelector('.project-stages[data-project="' + id + '"]')?.parentElement.querySelector(".project-delivery");
        if (section && (sourceErrors.has(key) || row.delivery?.stale || row.delivery && !row.delivery.overview || section.hasAttribute("data-alerts-missing"))) {
          const label = section.hasAttribute("data-alerts-missing") ? "Cảnh báo GĐ3" : "GĐ3";
          const reason = sourceErrors.has(key) ? sourceErrors.get(key) : row.delivery?.stale ? "Trạng thái GĐ3 đã cũ." : "";
          problems.push([label + " · " + reportName(id), section.readAt, reason]);
        }
      }
    }
    target.setAttribute("role", problems.length ? "alert" : "status");
    target.toggleAttribute("data-failed", Boolean(problems.length));
    for (const [source, selector] of Object.entries({
      keys: "#secrets-list, #secrets-other-list, #secrets-overview, #secret-card-codex-accounts",
      vendors: "#vendors-list > [data-vendor]", projects: "#project-rows", stages: ".project-stages",
      prices: "#prices, #price-plans", history: "#secret-history-table"
    })) {
      for (const node of secretsDashboard.querySelectorAll(selector)) node.classList.toggle("read-stale", failed.includes(source));
    }
    for (const unit of modelUnits.values()) unit.block.classList.toggle("read-stale", failed.includes(unit.name === microbigName ? "models" : readsSecrets(unit) && "keys"));
    readProblem(target, problems, () => {
      if (resourceTab === "projects" && problems.length > failed.length) void watchTickets();
      if (failed.length === 1 && failed[0] === "stages") void loadStages();
      else if (failed.length) $("secrets-refresh-btn").click();
    });
    target.append(...names.map(source => {
      const read = resourceReads.get(source);
      const label = labelFor(source);
      const item = element("span", null, label + " ");
      item.dataset.source = source;
      item.hidden = Boolean(problems.length);
      if (!read) item.append("đang đọc…");
      else if (!read.ok) item.dataset.tone = "danger";
      if (read?.at) {
        if (read.ok) item.append("đã đọc lúc ");
        const stamp = element("time", null, time(read.at / 1000));
        stamp.dateTime = new Date(read.at).toISOString();
        item.append(stamp);
      }
      return item;
    }));
    target.hidden = !names.length && !problems.length;
  }

  function paintSidebarBot(bot, botText) {
    const sidebarBotState = $("sidebar-bot-state");
    if (sidebarBotState) {
      sidebarBotState.dataset.state = bot.state;
      setText(sidebarBotState, { running: "Bot đang chạy", stopped: "Bot đã dừng",
        transitioning: "Bot đang chuyển" }[bot.state] || "Bot chưa rõ");
      const pill = sidebarBotState.closest(".sidebar-bot-pill");
      if (pill) {
        pill.dataset.state = bot.state;
        pill.title = botText + (bot.state === "running" && bot.pid ? ". Số này đổi mỗi khi bot khởi động lại." : "");
      }
    }
    const sidebarBotDot = $("sidebar-bot-dot");
    if (sidebarBotDot) sidebarBotDot.dataset.state = bot.state;
  }

  function renderSecrets(payload) {
    const expired = payload.secrets.filter(item => item.expiry_state === "expired").length;
    const expiring = payload.secrets.filter(item => item.expiry_state === "expiring").length;
    const banner = $("expiry-banner");
    banner.hidden = view === "overview" || !expired && !expiring;
    banner.dataset.state = expired ? "expired" : "expiring";
    setText($("expiry-message"), [expired && expired + " key đã hết hạn",
      expiring && expiring + " key sắp hết hạn"].filter(Boolean).join(" · "));

    const bot = payload.bot;
    const botLabel = {
      running: "Đang chạy", stopped: "Đã dừng",
      transitioning: "Đang chuyển trạng thái", unknown: "Chưa xác nhận"
    };
    const indicator = $("secret-bot-state");
    const botText = "Bot: " + join(botLabel[bot.state], bot.state === "running" ? "mã tiến trình (PID) " + bot.pid : null);
    indicator.dataset.state = bot.state;
    indicator.dataset.tone = { running: "ok", stopped: "need", transitioning: "run" }[bot.state] || "idle";
    setText(indicator, botText);
    paintSidebarBot(bot, botText);
    $("project-main-state")?.replaceWith(mainRunBadge());
    let status = "";
    if (!payload.helper.available) status = "Dịch vụ ghi key chưa chạy trên server. Có thể dùng lệnh CLI.";
    else if (!payload.helper.write_ready) status = auditWriteBlockMessages[payload.helper.write_block_reason]
      || "Chưa thể ghi key. Kiểm tra trạng thái trên server.";
    showNotice($("secrets-status"), { tone: "need", text: status });
    if (secretEditor?.botRef && !secretPendingId && bot.state !== "running" && !$("secret-form").hidden) {
      hideSecretRestart(bot.state);
    }
    renderSecretsOverview(payload);
    renderSecretCards(payload);
  }

  function secretCli(name, action = "set") {
    return "sudo tg-triage secrets " + action + " " + name;
  }

  const codexName = "codex-auth";
  const codexModelName = "codex-model";
  const stagedCodeReproName = "code-repro-models";
  const limitName = "assistant-limits";
  const workflowNames = { "assistant-models": "Assistant", [limitName]: "Dự phòng khi App Server hết hạn mức", [stagedCodeReproName]: "Code Repro" };
  const connectionNames = { app_server: "Codex App Server", deepseek: "DeepSeek", router: "Router", vendor: "Hãng đã kết nối" };
  const primarySecretNames = ["gh-token", codexName, "admin-password", "telegram-session"];
  let codexModelChange = null;
  // The admin API refuses a request body over 64 KiB for codex-auth. The field stops lower, and the
  // serialized body is measured in UTF-8 bytes before sending, because JSON escaping and non-ASCII
  // text make the body larger than the pasted characters.
  const codexBodyLimit = 64 * 1024;
  const codexValueLimit = 60000;

  function detailRows(list, rows) {
    list.replaceChildren(...rows.flatMap(([label, value]) => [
      element("dt", null, label), element("dd", null, value || "—")
    ]));
  }

  function codexPlan(codex) {
    return codex?.plan && codex.plan.charAt(0).toUpperCase() + codex.plan.slice(1);
  }

  function paintCodexAccount(payload) {
    const account = $("secret-codex-account");
    const info = payload.codex;
    if (account) {
      const hasAccount = Boolean(info?.configured);
      account.hidden = !hasAccount;
      if (hasAccount) detailRows(account, [
        ["Tài khoản", info.account], ["Gói", codexPlan(info)],
        ["Xác minh", codexStamp(info.verified_at)],
        ["Bản trước", info.previous_available ? "Có" : "Chưa có"]
      ]);
      setStatus($("secret-codex-unavailable"), !info ? "Chưa đọc được trạng thái tài khoản Codex."
        : hasAccount ? "" : "Chưa cấu hình tài khoản Codex. Bot chưa dùng được App Server.");
    }
    if (secretEditor?.name !== codexName) return;
    // Both the helper's account block and the previous entry (with its ref) must agree there is one.
    $("secret-rollback").disabled = !payload.helper.write_ready || !payload.codex?.previous_available
      || !payload.previous?.[codexName]?.ref;
  }

  function paintSecretHint() {
    const hint = $("secret-value-hint");
    if (secretEditor?.name === codexName) {
      hint.replaceChildren("Dán nội dung auth.json lấy bằng ", element("code", null, "codex login"), " trên máy của bạn.");
    } else {
      setText(hint, "Dán key, không có khoảng trắng.");
    }
  }

  const modelDefaultEffort = "mặc định của model";
  function codexPairLabel(id, effort) {
    return id ? join(id, effort || modelDefaultEffort) : "";
  }

  function codexChoice(model, effort, backup, backupEffort) {
    const primary = effort ? model + " " + effort : model;
    if (!backup) return primary;
    const fallback = backupEffort ? backup + " " + backupEffort : backup;
    return primary + " | " + fallback;
  }

  const customModelPrefix = "custom/";
  const codexModelIdPattern = /^[A-Za-z0-9._:-]{1,128}$/;

  function codexTargetLabel(target, defaultEffort) {
    const choice = target || "";
    const plain = choice.startsWith(customModelPrefix) ? choice.slice(customModelPrefix.length) : choice;
    const [selection, backup] = plain.split(" | ");
    const [model, effort] = selection.split(" ");
    const label = codexPairLabel(model && modelName(model), effort || (defaultEffort ? "theo cấu hình" : null));
    if (!backup || backup === "~") return label;
    const [backupModel, backupEffort] = backup.split(" ");
    return label + " · dự phòng " + codexPairLabel(modelName(backupModel), backupEffort);
  }

  /** One of the two models belongs to a connected provider, not to Codex. Without `slot` either may. */
  function outsideCodex(target, slot) {
    const [primary, fallback] = (target ?? "").split(" | ").map(choice => choice.includes(":"));
    return Boolean(slot ? { primary, fallback }[slot] : primary || fallback);
  }

  function codexEffortSource(model) {
    if (!Array.isArray(model.efforts)) return null;
    if (model.selected_state === "ok" && model.selected_effort
        && model.selected_effort === model.effective_effort) return "admin";
    return model.default_effort ? "config" : "model_default";
  }

  function renderSecretsOverview(payload) {
    const overview = $("secrets-overview");
    const items = Object.fromEntries(payload.secrets.map(item => [item.name, item]));
    const model = payload.codex_model;
    const outside = ["not_allowed", "effort_not_allowed", "bad_format", "unreadable"].includes(model?.selected_state);
    const modelState = !model ? { status: "Chưa đọc được", state: "unknown" }
      : model.transport === "router" || !Array.isArray(model.efforts) ? { status: "Chỉ đọc", state: "readonly" }
      : outside ? { status: "Cần chọn lại", state: "expiring" } : { status: "OK", state: "ok" };
    const rows = [
      ["gh-token", "GitHub", items["gh-token"], "gh-token"],
      [codexName, "Tài khoản Codex", items[codexName], join(payload.codex?.account, codexPlan(payload.codex))],
      [codexModelName, "Code Repro", modelState, model && (codexEffortSource(model)
        ? codexPairLabel(model.effective, model.effective_effort) : model.effective)],
      ["admin-password", "Mật khẩu Admin", items["admin-password"], "Bấm Chủ ở đầu trang để đổi"],
      ["telegram-session", "Phiên Telegram", payload.telegram_session, "Đăng nhập bằng CLI"]
    ];
    for (const [id, label, item, value] of rows) {
      let tile = overview.querySelector('[href="#secret-card-' + id + '"]');
      if (!tile) {
        tile = element("a", "secret-tile");
        tile.href = "#secret-card-" + id;
        tile.append(element("strong", null, label), element("span", "batch-note"));
        overview.append(tile);
      }
      tile.hidden = !item;
      const [, description, badge] = tile.children;
      setText(description, value || "—");
      const next = secretBadge(item ?? {});
      if (badge) badge.replaceWith(next);
      else tile.append(next);
    }
  }

  const profileLabels = { add: "Thêm tài khoản", login: "Đăng nhập lại", check: "Kiểm tra", use: "Chuyển sang", remove: "Gỡ" };
  const profileSuccess = {
    account_added: "Đã thêm tài khoản. Chọn “Chuyển sang” khi muốn sử dụng.",
    account_verified: "Đã xác minh tài khoản.", account_signed_in: "Đã đăng nhập lại.",
    account_switched: "Đã chuyển tài khoản cho các kết nối mới.", account_removed: "Đã gỡ tài khoản khỏi máy chủ."
  };
  const profileChecks = {
    auth: "OpenAI không chấp nhận phiên đăng nhập. Hãy đăng nhập lại.",
    identity: "Tài khoản đã lưu hoặc không khớp với tên đã chọn. Hãy kiểm tra tài khoản trên OpenAI.",
    network: "Chưa kết nối được với OpenAI. Thử kiểm tra lại sau.",
    timeout: "Đã hết thời gian chờ. Hãy thử lại.", cancelled: "Đã hủy đăng nhập.",
    unsupported: "App Server chưa hỗ trợ thao tác này.", cli_missing: "Máy chủ chưa cài Codex CLI."
  };
  let profileForm = null;
  let profileJob = null;
  let profileSnapshot = null;
  let profilePlace = null; // the account whose row holds the form, the device code and the answer

  /** The step a row needs is a button, everything else is behind "⋯". `run` gets the control that focus returns to. */
  function rowActions(name, items, onBoard = false) {
    const host = element("div", "profiles-actions"), root = element("div", "row-more");
    const more = element("button", "icon-btn", "⋯"), menu = element(onBoard ? "dialog" : "div", "switcher-popover row-menu");
    const show = open => {
      menu.hidden = !open;
      more.setAttribute("aria-expanded", String(open));
      if (!onBoard) return;
      if (open) {
        menu.showModal();
        const box = more.getBoundingClientRect();
        menu.style.setProperty("--menu-x", Math.max(8, Math.min(innerWidth - menu.offsetWidth - 8, box.right - menu.offsetWidth)) + "px");
        menu.style.setProperty("--menu-y", Math.max(8, Math.min(innerHeight - menu.offsetHeight - 8, box.bottom + 6)) + "px");
      } else if (menu.open) {
        menu.close();
        more.focus({ preventScroll: true });
      }
    };
    let lastGroup;
    for (const { operation, text, main, tone, disabled, run, group } of items) {
      if (group && group !== lastGroup) menu.append(element("h4", "board-menu-group", group));
      lastGroup = group;
      const button = element("button", main ? "action-btn" : "switcher-opt", text);
      button.type = "button";
      button.dataset.operation = operation;
      button.disabled = disabled;
      if (tone) button.dataset.tone = tone;
      button.setAttribute("aria-label", text + " " + name);
      button.addEventListener("click", () => {
        show(false);
        run(main ? button : more);
      });
      (main ? host : menu).append(button);
    }
    if (!menu.childElementCount) return host;
    more.type = "button";
    more.disabled = !onBoard && items.every(item => item.disabled);
    more.setAttribute("aria-label", "Thao tác khác với " + name);
    root.tabIndex = -1; // Safari does not focus a pressed button; the focus must not leave the menu for that
    show(false);
    more.addEventListener("click", () => {
      show(menu.hidden);
      if (!menu.hidden) menu.querySelector("button:enabled")?.focus({ preventScroll: true });
    });
    if (onBoard) {
      // The top layer escapes both scrolling axes. Native dialog also confines keyboard focus.
      menu.classList.add("board-menu");
      menu.setAttribute("aria-label", "Thao tác với ticket " + name);
      more.setAttribute("aria-haspopup", "dialog");
      const close = element("button", "action-btn", "Đóng");
      close.type = "button";
      close.addEventListener("click", () => show(false));
      menu.append(close);
      menu.addEventListener("cancel", event => { event.preventDefault(); show(false); });
      menu.addEventListener("click", event => {
        if (event.target === menu && !inside(menu.getBoundingClientRect(), event.clientX, event.clientY)) show(false);
      });
    } else root.addEventListener("focusout", event => { if (!root.contains(event.relatedTarget)) show(false); });
    root.addEventListener("keydown", event => {
      if (event.key !== "Escape" || menu.hidden) return;
      event.stopPropagation();
      show(false);
      more.focus();
    });
    root.append(more, menu);
    host.append(root);
    return host;
  }

  /** Show the reset time on the page as well as the amount used, including on touch screens. */
  function quotaLines(quota, problem) {
    if (!quota) return [];
    const { windows, money, state } = quota;
    if (money) {
      const amount = money.amount == null || !String(money.amount).trim() ? NaN : Number(money.amount);
      const value = money.currency === "USD" ? formatUsd(amount) : Number.isFinite(amount) ? money.amount + " " + money.currency : "—";
      const line = element("small", null, (money.kind === "spent" ? "Đã tiêu tháng này " : "Số dư ") + value);
      if (money.kind === "balance" && amount <= 0) line.dataset.tone = "danger";
      return [line];
    }
    if (!windows.length) {
      return [element("small", null, state === "login" ? problem : state === "unknown" ? "Hãng này chưa có cách đọc mức đã dùng" : "Chưa đọc được mức đã dùng")];
    }
    const groups = new Set(windows.map(({ group }) => group)).size > 1;
    return windows.flatMap(({ group, label: title, minutes, used, resets, left }, index) => {
      const label = minutes === 10080 ? "Tuần" : minutes === 43200 ? "Tháng" : !minutes ? title || "Hạn mức"
        : minutes % 1440 ? Math.round(minutes / 60) + " giờ" : minutes / 1440 + " ngày";
      const line = element("div", "quota-line"), nodes = [line];
      if (groups && group && group !== windows[index - 1]?.group) nodes.unshift(element("small", "quota-group", group));
      line.append(element("span", null, label));
      if (used != null) {
        const bar = element("progress");
        bar.max = 100;
        bar.value = used;
        bar.setAttribute("aria-label", "Đã dùng, " + (groups && group ? group + ", " : "") + label);
        line.dataset.tone = used >= 95 ? "danger" : used >= 80 ? "warn" : "";
        line.append(bar);
      }
      line.append(element("span", null, used != null ? "đã dùng " + used + "%" : left == null ? "—" : "còn " + left));
      if (resets) nodes.push(element("small", null, "Đặt lại lúc " + dateTime(resets)));
      return nodes;
    });
  }

  function paintVendorQuota() {
    for (const row of $("vendors-list").querySelectorAll("li[data-vendor]")) {
      row.querySelector(".quota").replaceChildren(...quotaLines(secretsData?.vendor_quota?.[row.dataset.vendor], "Hãng không nhận đăng nhập này. Hãy kết nối lại."));
    }
  }

  // Two services read the limits by themselves every five minutes. The button only makes them start now.
  let quotaWaiting = false;

  function paintQuotaRead() {
    const times = secretsData?.quota_read;
    $("quota-ask").hidden = !times || !Object.keys(times).length;
    setText($("quota-read"), times ? join("Đã đọc hạn mức", "Codex " + dateTime(times.codex), "Các hãng khác " + dateTime(times.vendors)) : "");
  }

  $("quota-refresh").addEventListener("click", async () => {
    if (quotaWaiting) return;
    const current = session, button = $("quota-refresh"), status = $("quota-status");
    const sources = Object.keys(secretsData?.quota_read ?? {});
    const failed = "Chưa gửi được yêu cầu. Vui lòng thử lại.";
    let message = failed;
    quotaWaiting = true;
    button.setAttribute("aria-disabled", "true"); // a disabled button would lose the focus
    showNotice(status, { tone: "run", text: "Đang đọc hạn mức…" });
    try {
      const response = await request("/api/quota", { method: "POST", headers: { "X-CSRF-Token": secretsData.csrf_token }, signal: AbortSignal.timeout(8000) });
      if (response?.ok) {
        const { asked } = await response.json();
        message = "Chưa đọc xong. Số mới sẽ tự hiện sau.";
        // An account takes a few seconds, and they are read one after another.
        for (const end = Date.now() + 120000; Date.now() < end && current === session;) {
          await new Promise(resolve => setTimeout(resolve, 2000));
          const read = (await refreshSecrets())?.quota_read;
          if (read && sources.length && sources.every(source => read[source] >= asked)) { message = ""; break; }
        }
      }
    } catch {
      message = failed;
    } finally {
      quotaWaiting = false;
      button.removeAttribute("aria-disabled");
      if (current === session) showNotice(status, { tone: message === failed ? "danger" : "need", text: message });
    }
  });

  function placeProfileTools() {
    const row = profilePlace && $("profiles-rows").querySelector(`[data-alias="${profilePlace}"]`);
    if (row) row.append($("profiles-tools"));
    else $("profiles-rows").before($("profiles-tools"));
  }

  function expandProfiles(open) {
    $("profiles-body").hidden = !open;
    $("profiles-toggle").setAttribute("aria-expanded", String(open));
  }

  /** Codex and the other providers are read apart. The list is there as soon as one of them is. */
  function showProviders() {
    $("vendors-other").hidden = !vendorsOpen;
    $("secret-card-vendors").hidden = $("models-more").hidden = !vendorsOpen && $("secret-card-codex-accounts").hidden;
  }

  function profileMessage(text, tone = "") {
    showNotice($("profiles-message"), { tone, text });
  }

  function clearDevice() {
    $("profiles-device").hidden = true;
    $("profiles-open").removeAttribute("href");
    setText($("profiles-code"), "");
    setText($("profiles-time"), "");
    setText($("profiles-copy"), "Sao chép mã");
  }

  function closeProfile(restore = false) {
    const trigger = profileForm?.trigger;
    profileForm = null;
    $("profiles-form").reset();
    $("profiles-form").hidden = true;
    $("profiles-add").setAttribute("aria-expanded", "false");
    if (restore && trigger?.isConnected) trigger.focus();
  }

  function openProfile(operation, alias, trigger) {
    if (secretPendingId || secretEditor || !secretsData?.codex_accounts) return;
    closeProfile();
    const add = operation === "add";
    profileForm = { operation, alias, trigger, ref: secretsData.codex_accounts.ref };
    profileMessage("");
    profilePlace = alias;
    placeProfileTools();
    expandProfiles(true);
    $("profiles-form").hidden = false;
    $("profiles-add").setAttribute("aria-expanded", String(add));
    $("profiles-name").hidden = !add;
    $("profiles-alias").disabled = !add;
    setText($("profiles-action"), profileLabels[operation] + (alias ? " · " + alias : ""));
    setText($("profiles-hint"), {
      add: "Dùng 1–32 ký tự, bắt đầu bằng chữ thường. Có thể thêm số, dấu gạch dưới và gạch ngang.",
      use: "Chỉ chuyển sau khi xác minh thành công. Nếu bot đang bận, tài khoản hiện tại vẫn được giữ.",
      check: "Xác minh với OpenAI và cập nhật trạng thái. Tài khoản đang dùng sẽ được giữ nguyên.",
      login: "Đăng nhập bằng mã thiết bị với đúng tài khoản đã lưu.",
      remove: "Xóa phiên đăng nhập này khỏi máy chủ. Muốn thêm lại, bạn cần đăng nhập lại trên OpenAI."
    }[operation]);
    setText($("profiles-submit"), add || operation === "login" ? "Lấy mã thiết bị" : profileLabels[operation]);
    (add ? $("profiles-alias") : $("profiles-password")).focus();
  }

  function renderProfiles(payload, busy) {
    const data = payload.codex_accounts;
    const host = $("secret-card-codex-accounts");
    host.hidden = data === undefined;
    showProviders();
    if (host.hidden) return;
    const disabled = !data || !payload.helper.write_ready || busy || Boolean(secretEditor);
    $("profiles-add").disabled = disabled;
    $("profiles-submit").disabled = disabled;
    if (!data) {
      closeProfile();
      $("profiles-rows").before($("profiles-tools"));
      $("profiles-rows").replaceChildren();
      setText($("profiles-current"), "Chưa đọc được tài khoản");
      $("profiles-current").dataset.tone = "need";
      $("profiles-quota").replaceChildren();
      setText($("profiles-count"), "");
      profileSnapshot = null;
      return;
    }
    if (profileForm && profileForm.ref !== data.ref) {
      closeProfile();
      profileMessage("Danh sách đã thay đổi. Hãy chọn lại tài khoản.");
    }
    const signature = JSON.stringify([data, disabled]);
    if (signature === profileSnapshot) return;
    // The numbers change every few minutes. An open menu stays, the next reading draws them.
    if ($("profiles-rows").querySelector('[aria-expanded="true"]')) return;
    profileSnapshot = signature;
    $("profiles-quota").replaceChildren(...quotaLines(data.accounts.find(item => item.alias === data.active)?.quota, "Bấm Kiểm tra để đọc mức đã dùng"));
    setText($("profiles-current"), data.active ? "Đang dùng: " + data.active : "Chưa chọn tài khoản");
    $("profiles-current").dataset.tone = data.active ? "ok" : "need";
    setText($("profiles-count"), data.accounts.length + " tài khoản");
    const rows = data.accounts.map(item => {
      const current = item.alias === data.active;
      const expired = item.check === "auth";
      const row = element("li", "provider-row");
      row.dataset.alias = item.alias;
      row.dataset.active = String(current);
      const who = element("div", "provider-who");
      const about = element("small", null, [item.account && item.alias, codexPlan(item)].filter(Boolean).join(" · "));
      if (item.verified_at) {
        const stamp = element("time", null, "Xác minh " + codexStamp(item.verified_at));
        stamp.dateTime = item.verified_at;
        about.append(about.textContent && " · ", stamp);
      }
      who.append(element("strong", null, item.account || item.alias), about);
      const label = expired ? "Cần đăng nhập lại" : item.check === "network" ? "Lỗi kết nối"
        : item.check === "timeout" ? "Quá thời gian" : item.check && item.check !== "verified" ? "Cần kiểm tra"
        : current ? "Đang dùng" : item.check === "verified" ? "Đã xác minh" : "Chưa kiểm tra";
      const badge = statusBadge(label, expired || (item.check && item.check !== "verified") ? "need" : current || item.check === "verified" ? "ok" : "idle");
      const status = element("div");
      status.append(badge);
      const quota = element("div", "quota");
      if (!expired) quota.append(...quotaLines(item.quota, "Bấm Kiểm tra để đọc mức đã dùng"));
      status.append(quota);
      const main = expired ? "login" : current ? "" : "use";
      const operations = ["use", "check", "login", "remove"].filter(operation =>
        !(operation === "use" && (current || expired) || operation === "remove" && current));
      row.append(who, status, rowActions(item.account || item.alias, operations.map(operation => ({
        operation, text: profileLabels[operation], main: operation === main, tone: expired && operation === "login" ? "warn" : "",
        disabled, run: trigger => openProfile(operation, item.alias, trigger)
      }))));
      return row;
    });
    const tools = $("profiles-tools"), focused = tools.contains(document.activeElement) && document.activeElement;
    const pressed = !focused && document.activeElement.closest("#profiles-rows button");
    const button = pressed && `[data-alias="${pressed.closest("li").dataset.alias}"] ` + (pressed.dataset.operation ? `[data-operation="${pressed.dataset.operation}"]` : ".icon-btn");
    $("profiles-rows").before(tools); // it stays while the rows are new
    $("profiles-rows").replaceChildren(...rows);
    placeProfileTools();
    (focused || button && $("profiles-rows").querySelector(button))?.focus?.({ preventScroll: true });
  }

  async function showDevice(id) {
    try {
      const response = await request("/api/secrets/codex-auth/device/" + id, { signal: AbortSignal.timeout(4000) });
      if (!response?.ok) return;
      const data = await response.json();
      if (secretPendingId !== id || view !== "secrets" || profileJob?.cancelling) return;
      if (!data.code) {
        clearDevice();
        return;
      }
      $("profiles-open").href = data.url;
      setText($("profiles-code"), data.code);
      setText($("profiles-time"), "Thời gian chờ còn tối đa " + Math.ceil(data.seconds / 60) + " phút");
      $("profiles-device").hidden = false;
      $("profiles-cancel").disabled = false;
      profileMessage("");
    } catch { /* The next job poll retries. */ }
  }

  function profileProgress(job, note) {
    if (job && job.id !== profileJob?.id) {
      closeProfile();
      profileJob = { id: job.id, operation: job.operation };
      expandProfiles(true);
    }
    const device = ["login", "add"].includes(profileJob.operation);
    if (secretsData) renderProfiles(secretsData, true);
    if (!profileJob.cancelling && device && job && !job.actor.startsWith("cli.")) void showDevice(job.id);
    if ($("profiles-device").hidden || note) {
      profileMessage(note || (profileJob.cancelling ? "Đang hủy…" : device ? "Đang xử lý đăng nhập…" :
        profileJob.operation === "remove" ? "Đang gỡ tài khoản…" : "Đang xác minh tài khoản…"));
    }
  }

  function finishProfile(code, job) {
    profileJob = null;
    clearDevice();
    const success = profileSuccess[code];
    const message = success || profileChecks[job?.check] || ({
      code_repro_busy: "Bot đang có phiên Codex. Tài khoản chưa thay đổi. Hãy thử lại khi phiên kết thúc.",
      accounts_changed: "Danh sách đã thay đổi. Hãy chọn lại tài khoản.",
      account_conflict: "Kiểm tra tên và giới hạn 12 tài khoản. Hai tên default và previous dành cho tài khoản cũ.",
      rate_limited: "Đã đạt giới hạn thao tác trong giờ. Hãy thử lại sau.",
      recovery_required: "Cần đối soát trên máy chủ trước khi tiếp tục.",
      locked: "Đã nhập sai mật khẩu nhiều lần. Vui lòng thử lại sau.",
      write_not_ready: "Máy chủ chưa sẵn sàng.", job_not_found: "Chưa nhận được thao tác. Hãy kiểm tra lịch sử."
    })[code] || secretErrors[code] || "Chưa xác nhận được kết quả. Hãy xem lịch sử.";
    profileMessage(message, success ? "ok" : job?.check === "cancelled" ? "" : "danger");
    profileSnapshot = null;
    if (secretsData) renderProfiles(secretsData, Boolean(job));
    // A summary requested before completion may still contain the old active account.
    if (secretsRequest) void secretsRequest.then(() => refreshSecrets());
    else void refreshSecrets();
    refreshSecretHistory();
  }

  function submitProfile(event) {
    event.preventDefault();
    if (!profileForm || secretPendingId || $("profiles-submit").disabled) return;
    const { operation, alias, ref } = profileForm;
    const body = JSON.stringify({ operation, alias: alias || $("profiles-alias").value, ref,
      confirm_password: $("profiles-password").value });
    closeProfile();
    const id = secretId();
    profileJob = { id, operation };
    void sendSecretChange(codexName, "profile", id, body);
  }

  async function cancelProfile() {
    const job = profileJob;
    if (!job || job.cancelling || secretPendingId !== job.id) return;
    job.cancelling = true;
    $("profiles-cancel").disabled = true;
    try {
      const response = await request("/api/secrets/codex-auth/cancel", {
        method: "POST", headers: { "Content-Type": "application/json", "X-CSRF-Token": secretsData.csrf_token,
          "Idempotency-Key": job.id }, body: "{}", signal: AbortSignal.timeout(5000)
      });
      if (!response?.ok) throw new Error();
      if (profileJob === job) clearDevice();
    } catch {
      if (profileJob === job) {
        job.cancelling = false;
        $("profiles-cancel").disabled = false;
        profileMessage("Chưa xác nhận được yêu cầu hủy. Đang kiểm tra lại.");
      }
    }
  }

  function renderSecretCards(payload) {
    const busy = Boolean((payload.active_job && payload.active_job.id !== secretLastDoneId) || secretPendingId);
    renderProfiles(payload, busy);
    focusOverviewTarget();
    paintVendorQuota();
    paintQuotaRead();
    for (const unit of modelUnits.values()) if (readsSecrets(unit)) unit.update(payload);
    paintModels();
    // Do not replace the panel (or the focused password field) during a metadata refresh.
    if (secretEditor) {
      for (const button of secretsDashboard.querySelectorAll("[data-secret-action]")) {
        button.disabled = true;
      }
      paintCodexAccount(payload);
      return;
    }
    const signature = JSON.stringify([payload.secrets, payload.helper, payload.previous, payload.codex,
      payload.telegram_session, busy, payload.codex_accounts?.managed, Boolean(payload.codex_accounts?.accounts?.length), payload.codex_accounts === null]);
    if (signature === secretsSnapshot) return;
    secretsSnapshot = signature;
    const focusedElement = document.activeElement;
    const focused = focusedElement?.dataset;
    const telegramName = "telegram-session";
    const cards = new Map([...payload.secrets, {
      ...payload.telegram_session, name: telegramName, description: "Phiên Telegram"
    }].map(item => {
      const card = element("li", "card secret-resource");
      card.id = "secret-card-" + item.name;
      card.tabIndex = -1;
      const heading = element("h4");
      heading.append(element("span", null, item.name === "gh-token" ? "GitHub" : item.description), secretBadge(item));
      const content = element("div", "c");
      const metadata = element("dl", "secret-details");
      const footer = element("div", "secret-resource-footer");
      card.append(heading, content, footer);
      if (item.name === telegramName) {
        detailRows(metadata, [["Đăng nhập lại", "Bằng CLI khi cần nhập OTP hoặc 2FA."]]);
        content.append(metadata);
        if (item.command) footer.append(secretCommand(item.command));
        return [item.name, card];
      }
      detailRows(metadata, [
        ["Bắt buộc", item.required ? "Có" : "Không"],
        ["Thay lần cuối", secretDate(item.updated_at)],
        ["Người thay", item.updated_by],
        ["Hết hạn", dateTime(item.expires_at, { dateOnly: true })],
      ]);
      content.append(element("code", null, item.name), metadata);
      const codexItem = item.name === codexName;
      if (codexItem) {
        const account = element("dl", "secret-details");
        account.id = "secret-codex-account";
        const unavailable = element("p", "batch-note");
        unavailable.id = "secret-codex-unavailable";
        content.append(account, unavailable);
        if (payload.codex_accounts?.accounts?.length && !payload.codex_accounts.managed) {
          const link = element("a", "model-link", "Quản lý tài khoản Codex tại AI & Provider");
          link.href = "#secrets/accounts";
          content.append(link);
        }
      }
      const needsKey = item.state === "missing" || item.expiry_state === "expired" || (codexItem && !payload.codex?.configured);
      const previous = payload.previous[item.name];
      if (codexItem && payload.helper.write_ready) {
        // One panel covers both the swap and the rollback of the account.
        const actions = element("div", "secret-actions");
        const button = element("button", needsKey ? "action-btn secret-primary" : "action-btn",
          payload.codex?.configured ? "Đổi tài khoản" : "Cấu hình tài khoản");
        button.type = "button";
        button.dataset.secretAction = "set";
        button.dataset.secretName = item.name;
        button.disabled = busy;
        button.addEventListener("click", () => openSecretEditor(item.name, "set"));
        actions.append(button);
        footer.append(actions);
      } else if (item.name !== "admin-password" && payload.helper.write_ready && previous) {
        const actions = element("div", "secret-actions");
        for (const [action, text] of [["set", "Thay key"], ["rollback", "Quay về key trước"]]) {
          const button = element("button", action === "set" && needsKey ? "action-btn secret-primary" : "action-btn", text);
          button.type = "button";
          button.dataset.secretAction = action;
          button.dataset.secretName = item.name;
          button.disabled = busy || (action === "rollback" && !previous.available);
          button.addEventListener("click", () => openSecretEditor(item.name, action));
          actions.append(button);
        }
        footer.append(actions);
      } else {
        const ownerPassword = item.name === "admin-password";
        const recovery = payload.helper.available && !payload.helper.write_ready && !ownerPassword;
        const noCli = codexItem; // The account swap has no CLI fallback.
        const message = ownerPassword ? "Bấm Chủ ở đầu trang để đổi mật khẩu. Cũng có thể đổi trên máy chủ." : recovery ? "Kiểm tra trước khi ghi tiếp."
          : noCli ? "Đổi tài khoản cần dịch vụ ghi key chạy trên server." : "Lưu bằng CLI không khởi động bot.";
        const command = payload.helper.write_block_reason === "audit_migration_required" ? migrateAuditCommand
          : Object.hasOwn(auditWriteBlockMessages, payload.helper.write_block_reason) ? "sudo tg-triage secrets status"
          : ownerPassword ? item.command : recovery ? "sudo tg-triage secrets status" : noCli ? null : secretCli(item.name);
        footer.append(element("p", "batch-note", message), ...(command ? [secretCommand(command)] : []));
      }
      return [item.name, card];
    }));
    if (payload.codex_accounts?.managed || payload.codex_accounts === null) cards.delete(codexName);
    $("secrets-list").replaceChildren(...primarySecretNames.map(name => cards.get(name)).filter(Boolean));
    const other = [...cards].filter(([name]) => !primarySecretNames.includes(name)).map(([, card]) => card);
    $("secrets-other-list").replaceChildren(...other);
    $("secrets-other").hidden = !other.length;
    paintCodexAccount(payload);
    if (focused?.secretName) secretActionFocus(focused.secretName, focused.secretAction);
  }

  function refreshSecrets() {
    if (!active || document.hidden || !isOwner() || view === "overview") return Promise.resolve(null);
    if (secretsRequest) return secretsRequest;
    clearTimeout(secretsTimer);
    const refresh = (async () => {
      try {
        const response = await request("/api/secrets", { signal: AbortSignal.timeout(8000) });
        if (!response) return null;
        if (!response.ok) throw readFailure(response);
        const payload = await response.json();
        if (secretsRequest !== refresh) return null;
        secretsData = payload;
        renderSecrets(payload);
        markRead("keys");
        if (view === "secrets") resumeSecretTracking(payload.active_job);
        return payload;
      } catch (error) {
        if (secretsRequest === refresh) {
          markRead("keys", false, error.reason);
          for (const unit of modelUnits.values()) {
            if (readsSecrets(unit) && unit.saved) unit.update(null);
          }
          paintModels();
          if (!secretsData) setStatus($("secrets-status"), "");
        }
        return null;
      } finally {
        if (secretsRequest === refresh) {
          secretsRequest = null;
          secretsTimer = setTimeout(refreshSecrets, 60000);
        }
      }
    })();
    secretsRequest = refresh;
    return refresh;
  }

  function secretActionFocus(name, action) {
    const card = $("secret-card-" + name);
    const button = [...(card?.querySelectorAll("[data-secret-action]") || [])]
      .find(item => item.dataset.secretAction === action && !item.disabled);
    (button || $("secrets-title")).focus({ preventScroll: true });
  }

  function secretId() {
    // randomUUID is restricted to secure contexts. Admin can be served over HTTP on Tailscale.
    const bytes = crypto.getRandomValues(new Uint8Array(16));
    bytes[6] = (bytes[6] & 15) | 64;
    bytes[8] = (bytes[8] & 63) | 128;
    const hex = Array.from(bytes, byte => byte.toString(16).padStart(2, "0")).join("");
    return [hex.slice(0, 8), hex.slice(8, 12), hex.slice(12, 16), hex.slice(16, 20), hex.slice(20)].join("-");
  }

  async function workflowTargetDigest(target) {
    try {
      const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(target));
      return Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2, "0")).join("");
    } catch {
      // HTTP sessions keep same-tab matching in memory and can still resume by job ID.
      return null;
    }
  }

  function rememberSecretId(id) {
    try {
      if (id) sessionStorage.setItem(secretIdKey, id);
      else sessionStorage.removeItem(secretIdKey);
      const choice = codexModelChange;
      if (id && choice?.id === id && Object.hasOwn(workflowNames, choice.name)) {
        const { name, action, digest, ref } = choice;
        sessionStorage.setItem(codexTargetKey, JSON.stringify({ id, name, action, digest, ref }));
      } else if (id && choice?.id === id && choice.target) {
        const { action, target, defaultEffort } = choice;
        sessionStorage.setItem(codexTargetKey, JSON.stringify({ id, action, target, defaultEffort }));
      } else {
        sessionStorage.removeItem(codexTargetKey);
      }
    } catch {
      // History remains available when tab storage is disabled.
    }
  }

  function rememberedSecretId() {
    try {
      const id = sessionStorage.getItem(secretIdKey);
      return secretIdPattern.test(id || "") ? id : null;
    } catch {
      return null;
    }
  }

  function rememberedCodexChoice(id) {
    try {
      const choice = JSON.parse(sessionStorage.getItem(codexTargetKey));
      if (choice?.id === id && Object.hasOwn(workflowNames, choice.name)
          && ["set", "rollback", "check"].includes(choice.action)
          && /^[a-f0-9]{64}$/.test(choice.ref || "")) {
        const { name, action, digest, ref } = choice;
        return { id, name, action, ref,
          digest: typeof digest === "string" && /^[a-f0-9]{64}$/.test(digest) ? digest : null };
      }
      if (choice?.id === id && ["set", "rollback", "check"].includes(choice.action)
          && typeof choice.target === "string"
          && /^(custom\/)?[a-zA-Z0-9._:-]{1,128}( (low|medium|high))?( \| (~|[a-zA-Z0-9._:-]{1,128}( (low|medium|high))?))?$/.test(choice.target)
          && [null, "low", "medium", "high"].includes(choice.defaultEffort)) return choice;
    } catch {
      // Job status is still available without the local display metadata.
    }
    return null;
  }

  function clearSecretInputs() {
    $("secret-value").value = "";
    $("secret-confirm").value = "";
    paintSecretHint();
  }

  function clearSecretErrors() {
    setStatus($("secret-key-error"), "");
    setStatus($("secret-confirm-error"), "");
    $("secret-value").removeAttribute("aria-invalid");
    $("secret-confirm").removeAttribute("aria-invalid");
  }

  function showSecretEditor(name, action, focus = false) {
    const panel = $("secret-panel");
    if (codexModelChange && !secretPendingId) {
      codexModelChange = null;
      secretRetryId = null;
    }
    secretEditor = { name, action, botRef: null, modelRef: null, prevRef: null };
    ($("secret-card-" + name) || $("secret-resume").parentNode).append(panel);
    if ($("secrets-other").contains(panel)) $("secrets-other").open = true;
    panel.hidden = false;
    const codex = name === codexName;
    setText($("secret-panel-title"), codex ? "Đổi tài khoản Codex (App Server)"
      : (action === "set" ? "Thay " : "Quay về bản trước của ") + name);
    setText($("secret-submit"), codex ? "Lưu tài khoản" : action === "set" ? "Lưu key" : "Xác nhận quay về");
    setText(document.querySelector('label[for="secret-value"]'), codex ? "Nội dung auth.json" : "Key mới");
    // codex-auth always shows the paste field; rollback is its own button, never a different layout.
    const set = action === "set" || codex;
    $("secret-expiry-field").hidden = codex;
    $("secret-verify-option").hidden = codex;
    $("secret-rollback").hidden = !codex;
    $("secret-value").maxLength = codex ? codexValueLimit : 4096;
    $("secret-set-fields").hidden = !set;
    $("secret-value").required = set;
    $("secret-expiry").value = "";
    $("secret-verify").checked = true;
    $("secret-form").hidden = false;
    $("secret-fields").disabled = false;
    $("secret-close").disabled = false;
    setText($("secret-close"), "Huỷ");
    $("secret-progress").hidden = true;
    $("secret-recovery-command").replaceChildren();
    setStatus($("secret-result"), "");
    setStatus($("secret-resume"), "");
    clearSecretInputs();
    clearSecretErrors();
    updateSecretEditorMetadata(secretsData);
    if (focus) $(set ? "secret-value" : "secret-panel-title").focus();
    if (secretsData) renderSecretCards(secretsData);
  }

  function updateSecretEditorMetadata(payload) {
    if (!secretEditor || !payload) return;
    const { name, action } = secretEditor;
    const codex = name === codexName;
    const model = name === "model-key.json" && action === "set" ? payload.model : null;
    const previous = codex ? payload.previous?.[name] : action === "rollback" ? payload.previous[name] : null;
    const running = !codex && payload.bot.state === "running" && Boolean(payload.bot.instance);
    secretEditor.modelRef = model?.ref ?? null;
    secretEditor.prevRef = previous?.ref ?? null;
    secretEditor.botRef = running ? payload.bot.instance : null;
    if (running) {
      $("secret-restart-option").hidden = false;
      $("secret-restart").checked = true;
      setStatus($("secret-bot-warning"), "");
    } else if (codex) {
      $("secret-restart-option").hidden = true;
      $("secret-restart").checked = false;
      setStatus($("secret-bot-warning"), "Không restart bot — kết nối App Server kế tiếp dùng tài khoản mới.");
    } else {
      hideSecretRestart(payload.bot.state);
    }
    setStatus($("secret-model"), model ? "Nhà cung cấp: " + join(model.provider, model.base_url) : "");
    // The account panel keeps editor.action at "rollback" after a rollback attempt: only claim a
    // previous account while the helper still reports one (not after `no_previous`).
    const previousKnown = !codex || Boolean(previous?.ref && payload.codex?.previous_available);
    setStatus($("secret-previous"), action === "rollback" && previousKnown
      ? "Bản trước được thay lúc " + (secretDate(previous?.updated_at) || "không rõ ngày") + "."
      : "");
    $("secret-submit").disabled = !payload.helper.write_ready || (action === "rollback" && !codex && !previous?.ref)
      || (name === "model-key.json" && action === "set" && !model?.ref);
    if (codex) paintCodexAccount(payload);
  }

  function hideSecretRestart(state) {
    secretEditor.botRef = null;
    $("secret-restart-option").hidden = true;
    $("secret-restart").checked = false;
    setStatus($("secret-bot-warning"), state === "stopped"
      ? "Bot đang dừng. Web chỉ lưu key. Bật lại bằng CLI sau khi có GO."
      : "Chưa xác nhận bot đang chạy. Web chỉ lưu key.");
  }

  async function openSecretEditor(name, action) {
    if (openingSecretEditor || secretEditor || secretPendingId || (codexModelChange && !secretRetryId)) return;
    openingSecretEditor = true;
    try {
      const payload = await refreshSecrets();
      if (view !== "secrets" || !payload?.helper.write_ready || secretPendingId || secretEditor) return;
      if (name !== codexName && (!payload.previous[name] || (action === "rollback" && !payload.previous[name].available))) return;
      showSecretEditor(name, action, true);
    } finally {
      openingSecretEditor = false;
    }
  }

  function closeSecretEditor({ force = false, restore = true } = {}) {
    if (!secretEditor || (secretPendingId && !force)) return;
    const { name, action } = secretEditor;
    secretEditor = null;
    clearSecretInputs();
    clearSecretErrors();
    const panel = $("secret-panel");
    panel.hidden = true;
    $("secrets-list").closest(".secrets-section").after(panel);
    secretsSnapshot = null;
    if (secretsData && restore) {
      renderSecretCards(secretsData);
      secretActionFocus(name, name === codexName ? "set" : action);
    }
  }

  const rotationSteps = [
    ["queued", "Chờ xử lý"], ["validating", "Kiểm tra thông tin"], ["verifying", "Kiểm tra key"],
    ["saving", "Lưu key"], ["stopping", "Dừng bot (có thể tới 3 phút)"], ["starting", "Khởi động bot"],
    ["health", "Kiểm sức khoẻ"], ["restoring", "Khôi phục bản trước"],
    ["rollback_stopping", "Dừng bot để phục hồi"], ["rollback_starting", "Khởi động với key cũ"],
    ["rollback_health", "Kiểm sức khoẻ sau khi phục hồi"]
  ];

  function secretFeedback(state, tone, message, command = null) {
    const result = $("secret-result");
    result.dataset.state = state;
    showNotice(result, { tone, text: message });
    $("secret-recovery-command").replaceChildren(...(command ? [secretCommand(command)] : []));
  }

  function secretProgress(job, note = "") {
    if (job?.operation || (!job && profileJob)) {
      profileProgress(job, note);
      return;
    }
    const workflow = job?.name ?? codexModelChange?.name;
    if (Object.hasOwn(workflowNames, workflow)) {
      codexModelChange ??= { id: job.id, name: workflow, action: job.action };
      const unit = modelUnits.get(workflow);
      const message = note || (codexModelChange.action === "rollback" ? "Đang quay về lựa chọn trước…"
        : "Đang chạy thử " + (codexModelChange.tried || workflowNames[workflow]) + "…");
      if (unit) unit.showProgress(message, Boolean(job));
      else setStatus($("secret-resume"), message);
      return;
    }
    if (job?.name === codexModelName || (!job && codexModelChange)) {
      codexModelChange ??= { id: job.id, action: job.action };
      const { action, target, defaultEffort, tried } = codexModelChange;
      const operation = action === "rollback" ? "Đang quay về" : "Đang chạy thử";
      const message = note || operation + (tried ? " " + tried : target ? " " + codexTargetLabel(target, defaultEffort) : " lựa chọn Code Repro") + "…";
      modelUnits.get(codexModelName).showProgress(message, Boolean(job));
      return;
    }
    if (job && (!secretEditor || secretEditor.name !== job.name || secretEditor.action !== job.action)) {
      closeSecretEditor({ force: true, restore: false });
      showSecretEditor(job.name, job.action);
    }
    if (!secretEditor) {
      setStatus($("secret-resume"), note || "Đang tìm thao tác đã gửi…");
      return;
    }
    $("secret-fields").disabled = true;
    $("secret-close").disabled = true;
    const progress = $("secret-progress");
    const current = rotationSteps.findIndex(([phase]) => phase === job?.phase);
    const visible = new Set([job?.phase]);
    if (job?.stored && current > 3) ["saving", "stopping", "starting", "health"].forEach(step => visible.add(step));
    if (current >= 7) rotationSteps.slice(7, current + 1).forEach(([phase]) => visible.add(phase));
    const steps = rotationSteps.flatMap(([phase, title], index) => {
      if (!visible.has(phase)) return [];
      const prefix = index < current ? "Xong · " : index === current ? "Đang xử lý · " : "";
      const li = element("li", null, phase === "saving" && job?.stored ? "Xong · Đã lưu key" : prefix + title);
      if (index === current) li.setAttribute("aria-current", "step");
      if (index < current) li.dataset.step = "done";
      return [li];
    });
    const signature = steps.map(step => step.textContent).join("|");
    if (progress.dataset.steps !== signature) {
      progress.dataset.steps = signature;
      progress.replaceChildren(...steps);
    }
    progress.hidden = !steps.length;
    secretFeedback("processing", "neutral", note || (rotationSteps[current]?.[1] ?? "Đang gửi thao tác…"));
  }

  const secretErrors = {
    reauth_failed: "Sai mật khẩu Admin.",
    bad_request: "Thông tin gửi lên không hợp lệ. Hãy đọc lại trạng thái và thử lại.",
    bad_format: "Key hoặc ngày hết hạn sai định dạng.",
    verify_failed: "Kiểm tra với dịch vụ thất bại. Xem lại key hoặc thử lại.",
    config_invalid_rolled_back: "Cấu hình không hợp lệ với key này. Đã khôi phục bản trước, chưa dừng bot.",
    write_failed_rolled_back: "Không lưu được key. Đã giữ hoặc khôi phục bản trước.",
    request_timeout: "Gửi thông tin quá chậm. Hãy thử lại.",
    payload_too_large: "Key hoặc nội dung gửi quá dài.",
    unsupported_media_type: "Kiểu dữ liệu gửi không được hỗ trợ.",
    bad_method: "Thao tác không được hỗ trợ.",
    csrf: "Biểu mẫu đã hết hiệu lực. Hãy thử lại sau khi đọc lại trạng thái.",
    forbidden: "Không được phép gửi từ trang này.",
    unknown_secret: "Key này không thể thay trên Web.",
    no_previous: "Chưa có bản trước để quay về.",
    previous_changed: "Bản trước đã thay đổi. Hãy xác nhận lại.",
    model_changed: "Nhà cung cấp model đã thay đổi. Hãy xác nhận lại.",
    idempotency_conflict: "Mã thao tác đã được dùng. Kiểm tra lịch sử trước khi gửi lại.",
    busy: "Đang có thao tác thay key hoặc deploy khác.",
    bot_state_changed: "Trạng thái bot đã thay đổi. Hãy xác nhận lại trước khi lưu."
  };

  const codexVerifyErrors = {
    auth: "OpenAI không chấp nhận tài khoản này. Đã giữ tài khoản cũ. Chạy codex login lại rồi dán auth.json mới.",
    network: "Không kiểm tra được tài khoản với OpenAI. Đã giữ tài khoản cũ. Thử lại sau. Nếu vẫn lỗi, chạy codex login rồi dán auth.json mới.",
    timeout: "Kiểm tra tài khoản quá thời gian. Đã giữ tài khoản cũ. Thử lại sau.",
    unsupported: "Tài khoản này chưa dùng được với App Server (cần đăng nhập ChatGPT bằng codex login). Đã giữ tài khoản cũ.",
    cli_missing: "Máy chủ chưa có công cụ Codex để kiểm tra. Báo người quản trị server. Đã giữ tài khoản cũ."
  };
  const codexModelCheckErrors = {
    model_refused: "Tài khoản không dùng được model hoặc mức suy luận này. Đã giữ lựa chọn cũ.",
    auth: "OpenAI không xác thực được tài khoản. Đã giữ lựa chọn cũ.",
    network: "Không kết nối được với OpenAI. Đã giữ lựa chọn cũ.",
    timeout: "Chạy thử quá thời gian (mức suy luận cao có thể chậm). Đã giữ lựa chọn cũ.",
    rate_limited: "OpenAI đang giới hạn yêu cầu. Đã giữ lựa chọn cũ.",
    invalid_reply: "Kết quả chạy thử không hợp lệ. Đã giữ lựa chọn cũ."
  };
  const codexModelErrors = {
    code_repro_busy: "Bot đang xử lý ca Code Repro — thử lại sau ít phút. Chưa đổi lựa chọn.",
    previous_invalid: "Lựa chọn trước không còn dùng được. Đã giữ lựa chọn cũ.",
    model_changed: "Cấu hình model hoặc mức suy luận đã thay đổi. Hãy chọn lại.",
    previous_changed: "Lựa chọn trước đã thay đổi. Hãy xác nhận lại.",
    recovery_required: "Chưa xác nhận được kết quả đổi lựa chọn. Kiểm tra trạng thái trên server.",
    rollback_failed: "Chưa xác nhận được kết quả quay về. Kiểm tra trạng thái trên server.",
    bad_format: "Model hoặc mức suy luận sai định dạng. Hãy chọn lại.",
    locked: "Xác thực tạm khóa.",
    rate_limited: "Quá 10 lần ghi mỗi giờ.",
    helper_unavailable: "Dịch vụ ghi key chưa sẵn sàng. Thử lại sau.",
    helper_incompatible: "Chưa đọc được cấu hình mức suy luận. Kiểm tra phiên bản dịch vụ ghi key.",
    write_not_ready: "Chưa thể đổi lựa chọn. Kiểm tra dịch vụ ghi key trên server."
  };
  const codexErrors = {
    bad_format: "Nội dung auth.json không đúng định dạng. Hãy dán lại bản lấy bằng codex login.",
    write_failed_rolled_back: "Không lưu được tài khoản. Đã giữ tài khoản đang dùng.",
    code_repro_busy: "Bot đang có phiên Codex App Server chạy — thử lại sau ít phút. Chưa thay đổi gì.",
    // There is no `tg-triage secrets set|rollback codex-auth`, so none of these offers a command.
    helper_unavailable: "Helper chưa sẵn sàng — thử lại sau, không có lệnh CLI cho tài khoản Codex.",
    helper_incompatible: "Helper chưa sẵn sàng — thử lại sau, không có lệnh CLI cho tài khoản Codex.",
    history_unavailable: "Helper chưa sẵn sàng — thử lại sau, không có lệnh CLI cho tài khoản Codex.",
    interrupted_no_change: "Thao tác bị ngắt, chưa đổi gì. Thử lại sau, không có lệnh CLI cho tài khoản Codex.",
    previous_invalid: "Bản trước không còn dùng được. Đã giữ tài khoản hiện tại. Chạy codex login rồi dán auth.json mới."
  };

  function codexResult(code, job, action) {
    if (code === "saved_next_start") {
      return ["success", "success", (action === "rollback" ? "Đã quay về tài khoản Codex trước đó."
        : "Đã đổi tài khoản Codex (App Server).") + " Lưu xong, áp dụng ở kết nối kế tiếp."];
    }
    if (code === "verify_failed" && Object.hasOwn(codexVerifyErrors, job?.check)) {
      return ["input", "danger", codexVerifyErrors[job.check]];
    }
    if (code === "previous_invalid" && ["network", "timeout", "cli_missing"].includes(job?.check)) {
      const next = job.check === "cli_missing" ? " Báo người quản trị máy chủ." : " Thử lại sau.";
      return ["input", "danger", "Chưa kiểm tra được bản trước. Đã giữ tài khoản hiện tại." + next];
    }
    if (code === "recovery_required") {
      return ["rollback-failed", "danger", "Tài khoản Codex có thể đã đổi. Người vận hành cần đối soát trên máy chủ trước khi đổi tiếp."];
    }
    if (["helper_unavailable", "helper_incompatible", "history_unavailable", "interrupted_no_change"].includes(code)) {
      return ["helper", "warning", codexErrors[code]];
    }
    return Object.hasOwn(codexErrors, code) ? ["input", "danger", codexErrors[code]] : null;
  }

  function secretResult(code, job = null, retry = null) {
    const { name, action } = secretEditor;
    const codexMessage = name === codexName ? codexResult(code, job, action) : null;
    if (codexMessage) return codexMessage;
    const operation = action === "rollback" ? "Đã quay về bản trước của " : "Đã thay ";
    const checked = {
      format_only: " Chỉ kiểm định dạng.",
      write_unconfirmed: " Chưa xác nhận được quyền ghi."
    };
    if (code === "ok_restarted" || code === "saved_next_start") {
      const text = code === "ok_restarted" ? " Bot chạy lại, PID " + job.result.unit_pid + "."
        : " Key có hiệu lực ở lần khởi động tới.";
      return ["success", "success", operation + name + "." + text + (checked[job.check] || "")];
    }
    if (code === "restart_failed_rolled_back") {
      return ["rolled-back", "warning", "Bot không khoẻ với key mới. Đã quay về key cũ và chạy lại."];
    }
    if (code === "rollback_failed" || code === "recovery_required") {
      return ["rollback-failed", "danger", "Không xác nhận được key cũ đã khôi phục. Kiểm tra trên server.",
        "sudo tg-triage secrets status"];
    }
    if (code === "restart_interrupted") {
      return ["restart-interrupted", "danger",
        "Đã khôi phục key cũ trên đĩa. Bot đang chạy có thể vẫn dùng key MỚI. Chạy lệnh bên dưới và kiểm tra bot thủ công trên server. Chỉ khởi động nếu bot đang dừng và đã có GO.",
        "sudo tg-triage secrets status"];
    }
    if (code === "rollback_restart_failed") {
      return ["restart-interrupted", "danger",
        "Key cũ đã khôi phục, chưa xác nhận bot chạy lại khoẻ. Kiểm tra trạng thái trước. Chỉ chạy lệnh nếu bot đang dừng và đã có GO.",
        "sudo systemctl start tg-triage"];
    }
    if (["busy", "bot_state_changed", "rate_limited", "locked"].includes(code)) {
      const timeToRetry = Number.isFinite(retry) ? " Thử lại sau " + time(Date.now() / 1000 + retry) + "." : "";
      const text = code === "rate_limited" ? "Quá 10 lần ghi mỗi giờ."
        : code === "locked" ? "Xác thực tạm khóa." : secretErrors[code];
      return ["busy", "warning", text + timeToRetry];
    }
    if (Object.hasOwn(auditWriteBlockMessages, code)) {
      return ["helper", "warning", auditWriteBlockMessages[code],
        code === "audit_migration_required" ? migrateAuditCommand : null];
    }
    if (["helper_unavailable", "helper_incompatible", "write_not_ready", "history_unavailable",
      "interrupted_no_change"].includes(code)) {
      const text = code === "interrupted_no_change" ? "Thao tác bị ngắt trước khi ghi key."
        : code === "write_not_ready" ? "Dịch vụ ghi key chưa sẵn sàng. Kiểm tra trên server."
        : "Dịch vụ ghi key chưa chạy trên server.";
      return ["helper", "warning", text, code === "write_not_ready" ? "sudo tg-triage secrets status" : secretCli(name, action)];
    }
    return ["input", "danger", Object.hasOwn(secretErrors, code) ? secretErrors[code] : secretErrors.bad_request];
  }

  function paintSecretTerminal(code, job = null, retry = null) {
    const message = secretResult(code, job, retry);
    const retryable = message[0] === "input" || code === "bot_state_changed";
    $("secret-progress").hidden = true;
    $("secret-close").disabled = false;
    setText($("secret-close"), "Đóng");
    $("secret-fields").disabled = !retryable;
    $("secret-form").hidden = !retryable;
    if (code === "reauth_failed" || code === "bad_format" || code === "verify_failed") {
      const confirm = code === "reauth_failed";
      const field = $(confirm ? "secret-confirm" : "secret-value");
      field.setAttribute("aria-invalid", "true");
      setStatus($(confirm ? "secret-confirm-error" : "secret-key-error"), message[2]);
      $("secret-result").hidden = true;
      if (view === "secrets" && !document.hidden) field.focus();
    } else {
      secretFeedback(...message);
      if (view === "secrets" && !document.hidden && !retryable) $("secret-close").focus();
    }
  }

  function stopSecretPolling() {
    clearTimeout(secretPollTimer);
    secretWatch?.controller.abort();
  }

  function finishSecretTracking() {
    secretPendingId = null;
    secretAccepted = false;
    secretRetryId = null;
    secretPollDelay = 1000;
    rememberSecretId(null);
    stopSecretPolling();
  }

  function showModelResult(tone, message, action, code) {
    const unit = modelUnits.get(codexModelChange?.name ?? codexModelName);
    if (unit) unit.showResult(tone, message, action, code);
    else setStatus($("secret-resume"), message);
  }

  const workflowCheckErrors = {
    auth: "Kết nối từ chối xác thực.",
    network: "Không nhận được phản hồi từ kết nối.",
    timeout: "Kết nối quá thời gian chạy thử.",
    rate_limited: "Kết nối đang giới hạn lượt gọi.",
    model_refused: "ID hoặc alias không được hỗ trợ trên kết nối này.",
    model_mismatch: "Kết nối báo ID model khác giá trị đã chọn.",
    identity_unverified: "Phản hồi chưa xác nhận được ID model đã chọn.",
    invalid_reply: "Phản hồi chạy thử không hợp lệ.",
    connection_unavailable: "Kết nối hoặc thông tin xác thực chưa khả dụng. Cấu hình đã lưu được giữ nguyên.",
    adapter_unavailable: "Kết nối này chưa hỗ trợ yêu cầu của luồng. Cấu hình đã lưu được giữ nguyên.",
    effort_unsupported: "Kết nối không hỗ trợ mức suy luận đã chọn cho luồng này.",
    tool_round_failed: "Model chưa hoàn tất lượt gọi công cụ thử.",
    picture_not_seen: "Model trả lời được nhưng không nhìn thấy ảnh mẫu. Hãy chọn model đọc được ảnh.",
    contract_mismatch: "Kết quả chạy thử sai định dạng của luồng."
  };

  async function finishWorkflowChange(code, job = null, retry = null) {
    const change = codexModelChange ?? { id: job.id, name: job.name, action: job.action };
    codexModelChange = change;
    const saved = code === "model_staged";
    const verified = code === "model_verified" && job?.action === "check";
    if (saved || ["model_changed", "previous_changed", "previous_invalid", "no_previous", "csrf",
      "write_not_ready", "recovery_required", "rollback_failed"].includes(code)) {
      if (secretsRequest) await secretsRequest;
      if (change !== codexModelChange) return;
      await refreshSecrets();
    }
    if (change !== codexModelChange) return;
    const check = job?.check;
    const failedProbe = job?.failed_probe;
    const slot = modelUnits.get(change.name)?.slots[failedProbe?.slot]?.label
      ?? (failedProbe?.slot === "primary" ? "Model chính" : "Model dự phòng");
    const connection = connectionNames[failedProbe?.connection];
    const probeMessage = workflowCheckErrors[check];
    const failure = code === "verify_failed" && probeMessage
      ? (connection ? slot + " · " + connection + ". " : "") + probeMessage
      : code === "model_changed" ? "Cấu hình hoặc thông tin xác thực đã thay đổi. Hãy chọn lại và chạy thử."
        : codexModelErrors[code] || secretErrors[code] || "Chưa lưu được. Đã giữ lựa chọn cũ.";
    const retryText = code === "locked" && Number.isFinite(retry)
      ? " Thử lại sau " + time(Date.now() / 1000 + retry) + "." : "";
    const unsaved = modelUnits.get(change.name)?.changes().length > 0;
    const live = change.name !== "assistant-models" || secretsData?.workflow_models?.[change.name]?.app_server_live;
    const message = saved ? (change.action === "rollback" ? "Đã quay về lựa chọn trước."
      : change.name === stagedCodeReproName ? "Đã chạy thử và lưu cấu hình dự kiến."
      : live ? "Đã lưu. Áp dụng từ lượt kế tiếp." : "Đã lưu. Assistant vẫn dùng model như trước.")
      : verified ? (change.tried ? change.tried + " dùng được." : "Chạy thử thành công.") + (unsaved ? " Chưa lưu." : "") : failure + retryText;
    showModelResult(saved || verified ? "success" : "danger", message, change.action, code);
    codexModelChange = null;
    if (secretsData) renderSecretCards(secretsData);
  }

  async function finishCodexModelChange(code, job = null, retry = null) {
    const change = codexModelChange ?? { id: job?.id, action: job?.action };
    codexModelChange = change;
    const success = code === "saved_next_start";
    const verified = code === "model_verified" && job?.action === "check";
    const shouldRefresh = success || ["model_changed", "previous_invalid", "no_previous",
      "previous_changed", "csrf", "write_not_ready", "helper_unavailable", "helper_incompatible",
      "recovery_required", "rollback_failed", "idempotency_conflict"].includes(code);
    if (shouldRefresh) {
      // A status request started before the terminal result can still contain the old pair.
      if (secretsRequest) await secretsRequest;
      if (change !== codexModelChange) return;
      await refreshSecrets();
    }
    if (change !== codexModelChange) return;
    codexModelChange = null;
    const unsaved = modelUnits.get(codexModelName).changes().length > 0;
    if (verified) {
      const target = change.tried || codexTargetLabel(change.target, change.defaultEffort);
      showModelResult("success", (target || "Model") + (outsideCodex(change.target) ? " dùng được." : " dùng được với tài khoản Codex hiện tại.") + (unsaved ? " Chưa lưu." : ""), "check", code);
    } else if (success) {
      // E3 does not return a target in job status. A different tab's selection may already be active.
      const target = codexTargetLabel(change.target, change.defaultEffort);
      const operation = change.action === "rollback" ? "Đã quay về" : "Đã lưu";
      const message = operation + (target ? " " + target : " lựa chọn") + ". Áp dụng từ ca kế tiếp.";
      showModelResult("success", message, change.action, code);
    } else {
      const check = job?.check;
      const errors = outsideCodex(change.target, job?.failed_slot ?? "primary") ? workflowCheckErrors : codexModelCheckErrors;
      const message = code === "verify_failed" && Object.hasOwn(errors, check)
        ? errors[check] + (errors === workflowCheckErrors ? " Đã giữ lựa chọn cũ." : "")
        : Object.hasOwn(codexModelErrors, code) ? codexModelErrors[code]
        : code !== "verify_failed" && Object.hasOwn(secretErrors, code) ? secretErrors[code]
        : "Chưa đổi được lựa chọn. Đã giữ lựa chọn cũ.";
      const retryText = code === "locked" && Number.isFinite(retry)
        ? " Thử lại sau " + time(Date.now() / 1000 + retry) + "." : "";
      const slot = job?.failed_slot === "fallback" ? "Model dự phòng. " : "";
      showModelResult("danger", slot + message + retryText, change.action, code);
    }
  }

  function updateSecretJob(job) {
    if (job.name === "main-project.json") return void mainProgress(job);
    if (job.operation && job.name === codexName) {
      if (job.phase !== "done") return profileProgress(job);
      finishSecretTracking();
      secretLastDoneId = job.id;
      finishProfile(job.result.code, job);
      return;
    }
    if (codexModelChange?.id === job.id && (job.name !== (codexModelChange.name ?? codexModelName)
        || job.action !== codexModelChange.action)) {
      finishSecretTracking();
      secretLastDoneId = job.id;
      if (codexModelChange.name) void finishWorkflowChange("idempotency_conflict");
      else void finishCodexModelChange("idempotency_conflict");
      return;
    }
    if (job.phase !== "done") {
      secretProgress(job);
      return;
    }
    if (Object.hasOwn(workflowNames, job.name)) {
      finishSecretTracking();
      secretLastDoneId = job.id;
      void finishWorkflowChange(job.result.code, job);
      refreshSecretHistory();
      return;
    }
    if (job.name === codexModelName) {
      finishSecretTracking();
      secretLastDoneId = job.id;
      void finishCodexModelChange(job.result.code, job);
      refreshSecretHistory();
      return;
    }
    if (!secretEditor || secretEditor.name !== job.name || secretEditor.action !== job.action) {
      closeSecretEditor({ force: true, restore: false });
      showSecretEditor(job.name, job.action);
    }
    finishSecretTracking();
    secretLastDoneId = job.id;
    paintSecretTerminal(job.result.code, job);
    refreshSecrets().then(payload => {
      if (payload && job.result.code === "bot_state_changed") updateSecretEditorMetadata(payload);
    });
    refreshSecretHistory();
  }

  function resumeSecretTracking(activeJob) {
    if (secretRetryId || secretSubmission || view !== "secrets" || document.hidden) return;
    if (!secretPendingId) {
      secretPendingId = rememberedSecretId() || (activeJob?.id !== secretLastDoneId ? activeJob?.id : null) || null;
      if (!secretPendingId) return;
      secretAccepted = activeJob?.id === secretPendingId;
      codexModelChange = rememberedCodexChoice(secretPendingId);
      rememberSecretId(secretPendingId);
      if (secretAccepted) updateSecretJob(activeJob);
    }
    if (!secretWatch) scheduleSecretPoll(0);
  }

  function scheduleSecretPoll(delay) {
    clearTimeout(secretPollTimer);
    if (active && view === "secrets" && !document.hidden && secretPendingId) {
      secretPollTimer = setTimeout(pollSecretJob, delay);
    }
  }

  async function pollSecretJob() {
    if (secretWatch || !secretPendingId || view !== "secrets" || document.hidden) return;
    const id = secretPendingId;
    const controller = new AbortController();
    const watch = { controller };
    secretWatch = watch;
    try {
      const response = await request("/api/secrets/jobs/" + id, {
        signal: AbortSignal.any([controller.signal, AbortSignal.timeout(8000)])
      });
      if (!response || controller.signal.aborted || secretPendingId !== id) return;
      const payload = await response.json();
      if (controller.signal.aborted || secretPendingId !== id) return;
      if (response.ok && payload.job.id === id) {
        secretPollDelay = 1000;
        secretAccepted = true;
        updateSecretJob(payload.job);
      } else if (mainSaving === id && ["job_not_found", "job_expired"].includes(payload.error)) {
        mainSaving = null;
        finishSecretTracking();
        projectStatus("Chưa xác nhận được thay đổi. Tải lại dự án và xem Lịch sử trước khi thử lại.", "error");
      } else if (profileJob && ["job_not_found", "job_expired"].includes(payload.error)) {
        finishSecretTracking();
        finishProfile(payload.error);
      } else if (payload.error === "job_not_found" && !secretAccepted) {
        if (codexModelChange?.name === stagedCodeReproName) {
          finishSecretTracking();
          codexModelChange = null;
          setStatus($("secret-resume"), "Chưa tìm thấy thao tác cấu hình dự kiến. Xem các thao tác đã lưu trong Lịch sử.");
          if (secretsData) renderSecretCards(secretsData);
          return;
        }
        secretPendingId = null;
        secretRetryId = id;
        const note = "Chưa tìm thấy thao tác. Nhập lại thông tin để gửi với cùng mã thao tác.";
        if (codexModelChange) {
          showModelResult("warning", note, codexModelChange.action, "unknown");
        } else if (secretEditor) {
          $("secret-close").disabled = false;
          $("secret-fields").disabled = false;
          $("secret-progress").hidden = true;
          secretFeedback("helper", "warning", note);
        } else {
          setStatus($("secret-resume"), note);
          if (secretsData) renderSecretCards(secretsData);
        }
      } else if (payload.error === "job_expired") {
        finishSecretTracking();
        closeSecretEditor({ force: true, restore: false });
        const note = "Đã hết thời hạn xem tiến độ. Tra kết quả trong Lịch sử.";
        if (codexModelChange) {
          showModelResult("warning", note, codexModelChange.action, "unknown");
          codexModelChange = null;
        } else {
          setStatus($("secret-resume"), note);
        }
        if (secretsData) renderSecretCards(secretsData);
        refreshSecretHistory();
      } else {
        throw new Error();
      }
    } catch {
      if (!controller.signal.aborted && secretPendingId === id) {
        secretPollDelay = Math.min(5000, secretPollDelay * 2);
        secretProgress(null, "Đang nối lại để xác nhận kết quả. Không gửi lại lúc này.");
      }
    } finally {
      if (secretWatch === watch) secretWatch = null;
      scheduleSecretPoll(controller.signal.aborted ? 0 : secretPollDelay);
    }
  }

  async function submitSecret(event, forcedAction = null) {
    event.preventDefault();
    const rollback = forcedAction === "rollback";
    if (!secretEditor || secretPendingId || $(rollback ? "secret-rollback" : "secret-submit").disabled) return;
    // The rollback button skips the paste field, so only the password has to be valid.
    if (!(rollback ? $("secret-confirm").reportValidity() : $("secret-form").checkValidity())) return;
    clearSecretErrors();
    const editor = secretEditor;
    const action = forcedAction || (editor.name === codexName ? "set" : editor.action);
    editor.action = action; // Job tracking matches the editor by (name, action).
    const { name, botRef, modelRef, prevRef } = editor;
    const restart = Boolean(botRef && $("secret-restart").checked && !$("secret-restart-option").hidden);
    const id = secretRetryId || secretId();
    let body = JSON.stringify({
      confirm_password: $("secret-confirm").value, restart, bot_ref: restart ? botRef : null,
      ...(action === "set" ? { value: $("secret-value").value, expires_at: $("secret-expiry").value || null,
        verify: $("secret-verify").checked, model_ref: modelRef } : { prev_ref: prevRef })
    });
    if (name === codexName && new TextEncoder().encode(body).length > codexBodyLimit) {
      // Keep what was typed so it can be fixed; nothing is sent.
      body = null;
      $("secret-value").setAttribute("aria-invalid", "true");
      setStatus($("secret-key-error"), "Nội dung quá lớn. auth.json lấy bằng codex login chỉ vài KB, hãy dán lại đúng nội dung đó.");
      $("secret-value").focus();
      return;
    }
    clearSecretInputs();
    void sendSecretChange(name, action, id, body);
    body = null;
  }

  async function sendSecretChange(name, action, id, body) {
    const editor = secretEditor;
    const csrf = secretsData.csrf_token;
    secretSubmission = id;
    secretPendingId = id;
    secretRetryId = null;
    rememberSecretId(id);
    secretProgress(null);
    const path = "/api/secrets/" + name + (action === "set" ? "" : "/" + action);
    try {
      const responsePromise = request(path, {
        method: "POST", headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf, "Idempotency-Key": id },
        body, signal: AbortSignal.timeout(12000)
      });
      body = null;
      const response = await responsePromise;
      if (!response || secretPendingId !== id) return;
      const payload = await response.json();
      if (secretPendingId !== id) return;
      if (response.ok && payload.job.id === id) {
        secretAccepted = true;
        if (view === "secrets") updateSecretJob(payload.job);
        scheduleSecretPoll(1000);
      } else if (response.ok || payload.error === "submission_unknown"
          || (payload.error === "idempotency_conflict" && name !== codexModelName && !Object.hasOwn(workflowNames, name))) {
        throw new Error();
      } else {
        finishSecretTracking();
        if (action === "profile") {
          finishProfile(payload.error);
          return;
        }
        if (name === codexModelName) {
          void finishCodexModelChange(payload.error, null, payload.retry_after);
          return;
        }
        if (Object.hasOwn(workflowNames, name)) {
          void finishWorkflowChange(payload.error, null, payload.retry_after);
          return;
        }
        if (view !== "secrets" || secretEditor !== editor) return;
        paintSecretTerminal(payload.error, null, payload.retry_after);
        if (["bot_state_changed", "previous_changed", "no_previous", "model_changed", "csrf"].includes(payload.error)) {
          $("secret-submit").disabled = true;
          refreshSecrets().then(latest => {
            if (latest && view === "secrets" && secretEditor === editor && !secretPendingId) {
              updateSecretEditorMetadata(latest);
            }
          });
        }
      }
    } catch {
      if (secretPendingId === id) {
        if (view === "secrets") secretProgress(null, "Chưa biết server đã nhận thao tác. Đang kiểm tra…");
        scheduleSecretPoll(0);
      }
    } finally {
      body = null;
      if (secretSubmission === id) secretSubmission = null;
    }
  }

  const secretHistoryLabels = {
    ...profileSuccess,
    saved: "Đã lưu",
    model_staged: "Đã lưu cấu hình dự kiến",
    ok_restarted: "Đã lưu, bot chạy lại", saved_next_start: "Đã lưu, hiệu lực lần tới",
    restart_failed_rolled_back: "Đã quay về key cũ", rollback_failed: "Khôi phục thất bại",
    recovery_required: "Cần kiểm tra trên máy chủ", restart_interrupted: "Khởi động lại bị ngắt",
    rollback_restart_failed: "Bot chưa hoạt động bình thường", interrupted_no_change: "Bị ngắt trước khi ghi",
    bot_state_changed: "Bot đổi trạng thái", bad_format: "Sai định dạng", verify_failed: "Xác minh thất bại",
    config_invalid_rolled_back: "Cấu hình lỗi, đã khôi phục", write_failed_rolled_back: "Ghi lỗi, đã khôi phục",
    previous_invalid: "Bản trước không dùng được, giữ hiện tại",
    code_repro_busy: "Bot đang có phiên Codex App Server chạy — thử lại sau ít phút. Chưa thay đổi gì."
  };

  async function refreshSecretHistory() {
    if (view !== "secrets" || document.hidden || secretHistoryRequest) return;
    const run = {};
    secretHistoryRequest = run;
    try {
      const response = await request("/api/secrets/history", { signal: AbortSignal.timeout(8000) });
      if (!response || secretHistoryRequest !== run || view !== "secrets") return;
      if (!response.ok) throw readFailure(response);
      const { entries } = await response.json();
      if (secretHistoryRequest !== run || view !== "secrets") return;
      const labels = ["Thời điểm", "Thao tác", "Mục", "Người thay", "Kết quả"];
      const rows = entries.map(entry => {
        const row = element("tr");
        const pricing = entry.name === "model-prices";
        const model = entry.name === codexModelName || Object.hasOwn(workflowNames, entry.name);
        const account = entry.name === codexName || Object.hasOwn(profileSuccess, entry.result);
        const action = { set: model ? "Lưu model" : account ? "Đổi tài khoản Codex" : "Thay key",
          rollback: "Khôi phục", migrate: "Chuyển key", check: "Chạy thử" };
        const outcome = entry.name === codexName && entry.result === "saved_next_start" ? "Đã lưu, áp dụng ở kết nối kế tiếp"
          : entry.name === limitName && entry.result === "model_staged" ? "Đã lưu lựa chọn dự phòng"
          : entry.name === "assistant-models" && entry.result === "model_staged" ? "Đã lưu lựa chọn model"
          : Object.hasOwn(secretHistoryLabels, entry.result) ? secretHistoryLabels[entry.result] : "Cần đối soát";
        const name = pricing ? "Giá model và gói tháng" : model ? join(modelUnits.get(entry.name)?.title || "Tìm bước tái hiện lỗi", entry.model, entry.effort)
          : account ? "Tài khoản Codex" : secretsData?.secrets.find(item => item.name === entry.name)?.description || entry.name;
        const cells = [secretDate(entry.ts), entry.action_label || action[entry.action] || (account ? "Quản lý tài khoản" : "—"),
          name, pricing ? "Chủ" : entry.actor, outcome];
        row.append(...cells.map((value, index) => {
          const cell = element("td", null, value || "—");
          cell.dataset.label = labels[index];
          return cell;
        }));
        return row;
      });
      markRead("history");
      $("secret-history-rows").replaceChildren(...rows);
      $("secret-history-table").hidden = !rows.length;
      setStatus($("secret-history-status"), rows.length ? "" : "Chưa ghi nhận thay đổi nào trong phạm vi này.");
    } catch (error) {
      if (secretHistoryRequest === run && view === "secrets") {
        markRead("history", false, error.reason);
        setStatus($("secret-history-status"), "");
      }
    } finally {
      if (secretHistoryRequest === run) secretHistoryRequest = null;
    }
  }

  function renderLive() {
    const status = $("live-status");
    status.dataset.status = paused ? "paused" : batchConnected ? "live" : "offline";
    setText($("connection-label"), paused ? "Tạm dừng lúc " + time(pausedAt)
      : batchConnected ? "Trực tiếp" : batchUnavailable ? "Mất kết nối" : "Đang kết nối");
    $("last-update").hidden = batchLastUpdate === null;
    formatTime($("update-time"), batchLastUpdate);
    const button = $("pause-button");
    button.setAttribute("aria-pressed", String(paused));
    button.setAttribute("aria-label", paused ? "Tiếp tục cập nhật trực tiếp" : "Tạm dừng cập nhật trực tiếp");
    button.title = paused ? "Tiếp tục" : "Tạm dừng";
    $("pause-icon").toggleAttribute("hidden", paused);
    $("resume-icon").toggleAttribute("hidden", !paused);
  }

  function connect() {
    if (typeof EventSource === "undefined") return;
    const source = new EventSource("/api/stream");
    stream = source;
    // An event may belong to a collection window. Resolve it on the server before showing a new row.
    const invalidate = () => {
      if (source !== stream || !canPollBatches()) return;
      batchDetailUpdated = 0;
      clearTimeout(streamTimer);
      streamTimer = setTimeout(refreshBatches, 200);
    };
    for (const type of ["sources", "run.created", "run.updated"]) source.addEventListener(type, invalidate);
    source.onerror = () => {
      if (source !== stream || source.readyState !== EventSource.CLOSED) return;
      clearTimeout(streamTimer);
      streamTimer = setTimeout(() => {
        if (source === stream && active) connect();
      }, 3000);
    };
  }

  function stopRunUpdates() {
    stream?.close();
    stream = null;
    clearTimeout(streamTimer);
    clearTimeout(searchTimer);
    $("messages-problem").hidden = true;
  }

  // Owner settings use the same request, controls, password and error handling as the model board.
  const priceDialog = $("price-dialog"), priceFields = $("price-fields");
  const priceNames = ["Đầu vào", "Đọc đệm", "Đầu ra"];
  const priceOrigin = { builtin: "Có sẵn", manual: "Nhập tay", proposal: "Duyệt đề xuất", agent: "Agent tự cập nhật" };
  const priceCheckErrors = {
    quota: "Agent đang hết hạn mức. Bạn có thể đổi sang Agent khác hoặc nhập tay.",
    login: "Agent chưa đăng nhập hoặc khóa API không hợp lệ. Kiểm tra lại ở Hãng AI & tài khoản.",
    timeout: "Agent quá thời gian tra cứu. Hãy thử lại hoặc chọn model nhanh hơn.",
    invalid_output: "Agent trả lời chưa đúng định dạng giá. Hãy thử lại hoặc nhập tay.",
    secret_redacted: "Kết quả bị chặn để bảo vệ bí mật. Hãy thử lại.",
    failed: "Agent chưa tra được giá. Bạn vẫn có thể nhập tay.",
  };
  const priceTime = new Intl.DateTimeFormat("vi-VN", {
    timeZone: "Asia/Ho_Chi_Minh", day: "2-digit", month: "2-digit", year: "numeric",
    hour: "2-digit", minute: "2-digit", hourCycle: "h23"
  });
  const priceStamp = ts => ts ? priceTime.format(ts * 1000) : "Từ đầu";
  const priceTriple = values => values?.map(n => n ?? "—").join(" / ") || "Chưa có giá";
  const priceNote = text => element("p", "batch-note", text);
  const priceActions = (...items) => {
    const row = element("div", "price-actions");
    row.append(...items);
    return row;
  };
  let prices = null, priceRequest = 0, priceEdit = null, priceTimer, priceWait = null, syncedPriceCheckId = "", lastAutoBanner = null;
  function priceAction(text, model, run, primary = false) {
    const button = actionButton(text, primary ? "secret-primary" : "", run);
    button.setAttribute("aria-label", text + " · " + model);
    return button;
  }

  function priceLink(url, text) {
    const a = element("a", "", text);
    try {
      if (url && new URL(url).protocol === "https:") {
        a.href = url;
        a.target = "_blank";
        a.rel = "noopener noreferrer";
      }
    } catch { /* Keep the price readable even if a saved URL cannot be opened. */ }
    return a;
  }

  function showMissing(host, missing, note = "", canEdit = true) {
    host.replaceChildren();
    if (note) host.append(priceNote(note));
    const rows = Object.entries(missing || {});
    if (rows.length) {
      host.append(element("h4", "", "Chưa có giá"));
      const group = element("div", "card price-group");
      for (const [model, count] of rows) {
        const item = element("div", "price-line");
        item.dataset.model = model;
        item.append(element("strong", "", model), priceNote(count ? number(count) + " lượt chưa tính vào tổng" : "Chưa có lượt cần tính"));
        if (canEdit && model !== "Chưa rõ") item.append(priceAction("Nhập giá", model, async () => {
          if (host.id === "costs-missing") {
            const data = await loadPrices();
            if (!data || view !== "costs") {
              if (view === "costs") setStatus($("costs-status"), "Chưa đọc được bảng giá. Hãy thử lại.");
              return;
            }
          }
          // The public tables may already hold this price. Open it filled in.
          const offer = prices?.proposals.find(row => row.model === model);
          editRate(model, offer, offer?.agree ? offer.choices[0] : null);
        }));
        group.append(item);
      }
      host.append(group);
    }
    host.hidden = !host.childElementCount;
  }

  function showProposals(host, rows, missing) {
    host.replaceChildren();
    host.hidden = !rows.length;
    if (!rows.length) return;
    host.append(element("h4", "", "Đã tra được giá, chờ duyệt (" + rows.length + ")"));
    const group = element("div", "card price-group");
    for (const row of rows) {
      const item = element("article", "price-offer"), model = row.model;
      item.dataset.model = model;
      const state = row.choices.length === 1 ? "Một nguồn" : row.agree ? "Trùng giá" : "Giá khác nhau";
      item.append(priceActions(element("strong", "", model), statusBadge(state, row.agree ? "ok" : "need")));
      if (missing[model]) item.append(priceNote(number(missing[model]) + " lượt chưa tính vào tổng"));
      const list = element("div", "price-choices");
      list.setAttribute("role", "group");
      list.setAttribute("aria-label", "So sánh giá · " + model);
      const sources = element("details", "price-sources");
      sources.append(element("summary", "", "Xem nguồn (" + row.choices.length + ")"));
      for (const choice of row.choices) {
        const entry = priceActions(priceLink(choice.url, choice.source), element("span", "", priceTriple(choice.prices)));
        if (choice.off_peak) entry.append(priceNote("Giá ngoài giờ cao điểm"));
        sources.append(entry);
      }
      const options = (row.agree ? row.choices.slice(0, 1) : row.choices).map(choice => {
        const line = element(row.agree ? "div" : "label", "price-choice");
        const radio = element("input");
        radio.type = "radio";
        radio.name = host.id + "-" + model;
        radio.checked = row.agree;
        radio.setAttribute("aria-label", choice.source + " · " + model);
        const title = priceActions(element("span", "", row.agree ? "Giá đề xuất" : choice.source));
        if (!row.agree) title.prepend(radio);
        line.append(title);
        choice.peak_prices.forEach((value, i) => {
          const pair = element("span");
          pair.append(element("small", "", priceNames[i]), element("span", "", (row.previous?.[i] ?? "—") + " → "),
            element("b", "", value ?? "—"));
          line.append(pair);
        });
        list.append(line);
        return radio;
      });
      list.append(sources);
      const hint = priceNote("");
      const picked = () => row.choices[options.findIndex(radio => radio.checked)];
      const approve = priceAction("Duyệt", model, () => editRate(model, row, picked(), true), true);
      const update = () => {
        const partial = picked()?.peak_prices.includes(null);
        approve.disabled = !prices.writable || !picked() || partial;
        setStatus(hint, partial ? "Chọn Sửa rồi duyệt để nhập giá đọc đệm còn thiếu." :
          row.agree ? "" : "Chọn một nguồn hoặc tự nhập giá.");
      };
      update();
      list.addEventListener("change", update);
      item.append(list, hint, priceActions(approve,
        priceAction("Sửa rồi duyệt", model, () => editRate(model, row, picked())),
        priceAction("Bỏ qua", model, () => openPrice("Bỏ qua đề xuất", () => ({
          action: "ignore", model, proposal: row.signature
        }), model + " chỉ hiện lại khi nguồn thay đổi giá.", true))));
      group.append(item);
    }
    host.append(group);
    if (!prices.writable) for (const button of host.querySelectorAll("button")) button.disabled = true;
  }

  // A model whose price was found has one place: the offer.
  const withoutOffer = (missing, offers) => Object.fromEntries(Object.entries(missing || {})
    .filter(([model]) => !offers.some(row => row.model === model)));

  // The costs page counts within its own filters. The offers are those of the price board.
  let costPrices = null, pricesAt = 0;
  function paintCostPrices() {
    if (!costPrices) return;
    const { missing, note, edit } = costPrices, offers = edit && prices?.proposals || [];
    showProposals($("costs-offers"), offers, missing || {});
    showMissing($("costs-missing"), withoutOffer(missing, offers), note, edit);
    $("costs-prices").hidden = $("costs-offers").hidden && $("costs-missing").hidden;
  }

  function showTable(rows) {
    const host = $("prices-table");
    const table = element("div", "card price-group price-grid");
    table.setAttribute("role", "table");
    table.setAttribute("aria-label", "Bảng giá model");
    const head = element("div", "price-row price-head");
    head.setAttribute("role", "row");
    for (const name of ["Model", ...priceNames, "Áp dụng từ", "Thao tác"]) {
      const cell = element("span", "", name);
      cell.setAttribute("role", "columnheader");
      head.append(cell);
    }
    table.append(head);
    rows.forEach((row, index) => {
      const model = row.model, line = element("div", "price-row");
      const title = element("div");
      const subtitle = priceNote(row.label);
      if (row.current?.origin === "agent") subtitle.append(element("span", "price-auto-tag", "Agent tự cập nhật"));
      title.append(element("strong", "", model), subtitle);
      line.append(title);
      priceNames.forEach((label, i) => {
        const cell = element("div", "price-num");
        cell.append(element("small", "", label), element("span", "", row.prices?.[i] ?? "—"));
        line.append(cell);
      });
      const since = element("div", "price-since");
      since.append(element("span", "", row.current ? priceStamp(row.current.start) : "Chưa có giá"),
        priceNote(priceOrigin[row.current?.origin] || "Xem lịch sử"));
      line.append(since);
      const history = element("div", "price-history");
      history.id = "prices-past-" + index;
      history.setAttribute("role", "row");
      const versions = element("div", "price-versions");
      versions.setAttribute("role", "cell");
      versions.setAttribute("aria-colspan", "6");
      versions.setAttribute("aria-label", "Lịch sử · " + model);
      history.append(versions);
      history.hidden = true;
      const toggle = priceAction("Lịch sử", model, () => {
        history.hidden = !history.hidden;
        toggle.setAttribute("aria-expanded", String(!history.hidden));
      });
      toggle.setAttribute("aria-controls", history.id);
      toggle.setAttribute("aria-expanded", "false");
      const actions = priceActions(toggle);
      if (row.platform !== "ollama") actions.append(priceAction("Giá mới", model, () => editRate(model)));
      line.append(actions);
      line.setAttribute("role", "row");
      for (const cell of line.children) cell.setAttribute("role", cell === title ? "rowheader" : "cell");
      for (const entry of row.history) {
        const entryRow = element("div", "price-line");
        const about = element("div");
        about.append(element("strong", "", priceStamp(entry.start)), priceNote(priceOrigin[entry.origin]));
        if (entry.at) about.append(priceNote(entry.actor + " · " + priceStamp(entry.at)));
        if (entry.fill) about.append(priceNote("Tính bù lượt cũ chưa có giá"));
        if (entry.start > prices.now && !entry.withdrawn) about.append(priceNote("Chưa đến ngày áp dụng"));
        if (entry.source) about.append(priceLink(entry.source, "Xem nguồn"));
        entryRow.append(about, element("span", "", priceTriple(entry.prices)));
        if (entry.withdrawn) entryRow.append(priceNote(entry.withdrawn.actor + " đã thu hồi · " + priceStamp(entry.withdrawn.at)));
        else if (entry.id) entryRow.append(priceAction("Thu hồi", model, () => openPrice("Thu hồi giá", () => ({
          action: "withdraw", model, id: entry.id
        }), model + " · " + priceStamp(entry.start) + " · " + priceTriple(entry.prices) + ". Giá vẫn còn trong lịch sử.", true)));
        versions.append(entryRow);
      }
      table.append(line, history);
    });
    host.replaceChildren(element("h4", "", "Bảng giá"), table,
      priceNote("DeepSeek Flash và V4 Pro giảm 50% ngoài giờ cao điểm. Giờ cao điểm từ thứ Hai đến thứ Sáu, 8–11 giờ và 13–17 giờ."),
      priceNote("Gemini cộng token suy luận vào đầu ra."));
  }

  function showPlans(data) {
    $("plans-month").value = data.month;
    const host = $("plans-summary");
    const group = element("div", "card price-group");
    const label = "Tháng " + Number(data.month.slice(5)) + "/" + data.month.slice(0, 4);
    host.replaceChildren();
    const future = data.month > data.current_month;
    if (data.month === data.current_month) host.append(statusBadge("Tháng chưa kết thúc", "idle"));
    if (future) host.append(statusBadge("Tháng chưa bắt đầu", "idle"));
    if (!data.totals.length) host.append(priceNote(label + " chưa có gói áp dụng."));
    for (const plan of data.plans) {
      const result = data.totals.find(item => item.id === plan.id);
      const item = element("div", "price-line");
      const info = element("div");
      info.append(element("strong", "", plan.name), priceNote(vendorLabel(plan.connection) + " · " + plan.from + " → " + (plan.to || "không giới hạn")),
        priceNote(formatUsd(plan.price) + " × " + plan.accounts + " tài khoản"));
      const summary = element("div");
      if (result) {
        const partial = result.missing || result.unknown || data.partial;
        let sentence = label + " · Gói " + formatUsd(result.total);
        if (future) sentence += ".";
        else if (result.equivalent == null || (data.partial && !result.turns)) sentence += ", chưa đủ dữ liệu để quy đổi.";
        else {
          sentence += (partial ? ", tạm tính " : ", dùng tương đương ") + formatUsd(result.equivalent) + " tiền API";
          sentence += result.difference === 0 ? ", ngang giá API" :
            result.difference > 0 ? ", lợi " + formatUsd(result.difference) : ", cao hơn API " + formatUsd(-result.difference);
          if (result.ratio != null) sentence += " (API bằng " + decimalFormat.format(result.ratio) + " lần giá gói)";
          sentence += ".";
        }
        summary.append(element("p", "", sentence));
        if (result.missing) summary.append(priceNote(result.missing + " lượt chưa có giá."));
        if (result.unknown) summary.append(priceNote(result.unknown + " lượt chưa rõ cách thanh toán."));
        if (data.partial) summary.append(priceNote("Thiếu nhật ký của một số lượt."));
      } else summary.append(priceNote("Ngoài kỳ áp dụng."));
      item.append(info, summary, priceActions(priceAction("Sửa", plan.name, () => editPlan(plan)),
        priceAction("Gỡ", plan.name, () => openPrice("Gỡ gói tháng", () => ({ action: "remove_plan", id: plan.id }),
          "Gỡ " + plan.name + " khỏi các tháng đã chọn. Giữ nguyên chi phí từng lượt.", true))));
      group.append(item);
    }
    if (data.plans.length) host.append(group);
  }

  /** One question at a time: the next one is asked 4 seconds after this answer, until the Agent is done. */
  function followPriceCheck(data, running) {
    clearTimeout(priceTimer);
    const stop = text => {
      priceWait?.button?.removeAttribute("aria-disabled");
      priceWait = null;
      if (text) setStatus($("prices-status"), text);
    };
    if (!active || view !== "secrets") return stop();
    const check = data?.agent_check;
    // A page opened during a run follows it too, and an unread answer does not end the wait.
    if (running && !priceWait) priceWait = { id: check.id, checked: data.checked, left: 75 };
    const wait = priceWait;
    if (!wait) return;
    if (data && (wait.id ? check?.id === wait.id && ["done", "failed"].includes(check.status)
      : data.checked && data.checked !== wait.checked)) {
      return stop(wait.button && check?.status !== "failed" ? "Agent đã kiểm tra giá xong." : "");
    }
    if (!--wait.left) return stop("Agent chưa trả kết quả. Bạn có thể tải lại sau hoặc nhập tay.");
    priceTimer = setTimeout(() => void loadPrices(prices?.month), 4000);
  }

  async function loadPrices(month = "", message = "") {
    const id = ++priceRequest;
    clearTimeout(priceTimer);
    let answer = null, running = false;
    try {
      const response = await request("/api/prices" + (month ? "?month=" + encodeURIComponent(month) : ""),
        { signal: AbortSignal.timeout(15000) });
      if (id !== priceRequest || !active) return;
      const forbidden = response?.status === 403;
      $("prices").hidden = $("price-plans").hidden = $("prices-jump").hidden = forbidden;
      if (forbidden) { prices = null; markRead("prices", false, "Bạn không có quyền xem giá."); return; }
      if (!response?.ok) throw new Error();
      const data = await response.json();
      if (id !== priceRequest || !active) return;
      prices = answer = data;
      pricesAt = Date.now();
      markRead("prices");
      const agentCheck = data.agent_check || null;
      const agentRunning = agentCheck?.status === "running" && 0 <= data.now - (agentCheck.started_at || 0) && data.now - (agentCheck.started_at || 0) < 300;
      running = agentRunning;
      $("prices-check").disabled = agentRunning;
      $("prices-new").disabled = $("plans-add").disabled = !data.writable;
      const agentLine = $("prices-agent-line");
      if (agentLine) {
        const chosen = data.price_agent?.selected;
        if (chosen?.primary) {
          agentLine.hidden = false;
          const meta = element("div", "price-agent-meta");
          meta.append("Agent kiểm tra giá: ", element("strong", "", describeModel(chosen.primary)),
            chosen.fallback ? " · Dự phòng: " + describeModel(chosen.fallback) : " · Không có dự phòng");
          const link = element("a", "", "Đổi Agent");
          link.href = "#secret-card-" + priceAgentName;
          link.addEventListener("click", event => {
            event.preventDefault();
            const card = $("secret-card-" + priceAgentName);
            if (card && !card.hidden) { card.scrollIntoView({ block: "center" }); card.focus({ preventScroll: true }); }
            else { $("models-title").scrollIntoView({ block: "start" }); $("models-title").focus({ preventScroll: true }); }
          });
          agentLine.replaceChildren(meta, link);
        } else {
          agentLine.hidden = true;
          agentLine.replaceChildren();
        }
      }
      const banner = $("prices-run-banner");
      if (banner) {
        if (agentRunning) {
          banner.hidden = false;
          banner.dataset.tone = "";
          const count = agentCheck.requested?.length || 0;
          banner.replaceChildren(element("span", "price-dot-pulse"),
            element("span", "", "Đang chạy Agent " + (agentCheck.agent?.label || "") + (count ? " kiểm tra " + count + " model…" : "…")));
        } else if (agentCheck?.status === "failed") {
          banner.hidden = false;
          banner.dataset.tone = "danger";
          banner.replaceChildren(element("span", "", priceCheckErrors[agentCheck.error] || priceCheckErrors.failed));
        } else if (lastAutoBanner && lastAutoBanner.id === agentCheck?.id) {
          banner.hidden = false;
          banner.dataset.tone = lastAutoBanner.tone || "ok";
          banner.replaceChildren(element("span", "", lastAutoBanner.text));
        } else {
          banner.hidden = true;
          banner.replaceChildren();
        }
      }
      if (agentCheck?.status === "done" && data.writable && agentCheck.id && syncedPriceCheckId !== agentCheck.id) {
        syncedPriceCheckId = agentCheck.id;
        void syncAgentPrices(agentCheck, data);
      }
      const old = data.checked && data.now - data.checked > 2 * 86400;
      const checkedPrefix = data.checked
        ? "Kiểm tra lần cuối " + priceStamp(data.checked) + (agentCheck?.agent?.label ? " · Agent: " + agentCheck.agent.label : "")
        : "Chưa có lượt kiểm tra giá bằng Agent. Bấm “Kiểm tra giá ngay” hoặc nhập tay.";
      setText($("prices-checked"), join(checkedPrefix,
        old ? "Dữ liệu đã hơn hai ngày." : "", data.failed.length ? "Chưa đọc được " + data.failed.join(", ") + "." : "", data.note));
      setStatus($("prices-status"), join(message, data.partial ? "Chưa đọc đủ nhật ký. Số lượt và tổng tiền là tạm tính." : ""));
      showMissing($("prices-missing"), withoutOffer(data.missing, data.proposals), "", data.writable);
      showProposals($("prices-proposals"), data.proposals, data.missing);
      if (view === "costs") paintCostPrices();
      showTable(data.table);
      showPlans(data);
      focusOverviewTarget();
      if (!data.writable) {
        for (const button of document.querySelectorAll("#prices-table button:not([aria-expanded]), #plans-summary button")) button.disabled = true;
      }
      return data;
    } catch {
      if (id === priceRequest) markRead("prices", false);
    } finally {
      if (id === priceRequest) followPriceCheck(answer, running);
    }
  }

  function priceField(label, id, type, value = "", required = true) {
    const field = element("label", "delivery-field", label);
    const input = element("input", "field");
    input.type = type;
    input.id = "price-" + id;
    input.required = required;
    input.value = value ?? "";
    if (type === "number") {
      input.min = "0";
      input.max = "100000";
      input.step = "any";
      input.inputMode = "decimal";
    }
    field.append(input);
    return { field, input };
  }

  function openPrice(title, build, description = "", immediate = false) {
    if (!prices?.writable) {
      setStatus($(view === "costs" ? "costs-status" : "prices-status"), "Chưa đọc được lịch sử. Chưa thể lưu giá.");
      return;
    }
    priceFields.replaceChildren();
    priceEdit = { build, description, immediate, revision: prices.revision, csrf: prices.csrf_token };
    setText($("price-title"), title);
    resetPriceReview();
    priceDialog.showModal();
    if (immediate) $("price-form").requestSubmit();
  }

  function resetPriceReview() {
    $("price-review").hidden = $("price-back").hidden = true;
    priceFields.hidden = false;
    $("price-confirm").checked = $("price-password").required = $("price-confirm").required = false;
    $("price-password").value = "";
    $("price-submit").disabled = false;
    setText($("price-submit"), "Xem trước");
    setStatus($("price-error"), "");
    priceEdit.preview = null;
  }

  function editRate(model = "", proposal = null, selected = null, immediate = false) {
    if (!prices?.writable) return;
    const existing = name => prices.table.find(row => row.model === name);
    const row = existing(model);
    const modelField = priceField("Tên model", "model", "text", model);
    modelField.input.maxLength = 128;
    modelField.input.readOnly = Boolean(model);
    const platform = priceField("Nền tảng", "platform", "text");
    platform.input.maxLength = 31;
    platform.input.placeholder = "openai, google, deepseek…";
    const inputs = priceNames.map((label, i) => priceField(label, "rate-" + i, "number"));
    const from = priceField("Áp dụng từ · Giờ Việt Nam", "from", "datetime-local", "", false);
    const source = priceField("Liên kết nguồn (không bắt buộc)", "source", "url", "", false);
    source.input.maxLength = 512;
    const fill = element("label", "price-check");
    const check = element("input");
    check.type = "checkbox";
    check.id = "price-fill";
    check.checked = true;
    fill.append(check, element("span", "", "Áp dụng cả cho các lượt trước đó chưa tính được"));
    const help = priceNote("");
    const suggest = element("div", "price-actions");
    const platformFor = name => existing(name)?.platform || (name.startsWith("gemini-") ? "google" :
      name.startsWith("gpt-") ? "openai" : name.startsWith("deepseek-") ? "deepseek" : "");
    let customPlatform = false;
    function choose(choice) {
      const name = modelField.input.value.trim();
      const known = existing(name);
      const values = choice?.peak_prices ?? choice?.prices ?? known?.prices;
      inputs.forEach(({ input }, i) => { input.value = values?.[i] ?? ""; });
      source.input.value = choice?.url || "";
      platform.input.value = choice?.platform || platformFor(name);
      platform.input.readOnly = Boolean(known?.current);
      customPlatform = false;
      showRules();
    }
    function showRules() {
      const known = existing(modelField.input.value.trim());
      const kind = platform.input.value;
      setStatus(help, kind === "google" ? "Cộng token suy luận vào đầu ra." :
        kind === "deepseek" && (known?.peak || !known) ? "Nhập giá cao điểm. Ngoài giờ cao điểm giảm 50%." : "");
      const first = !known?.history.some(entry => !entry.withdrawn);
      if (first && fill.hidden) check.checked = true;
      fill.hidden = !first;
    }
    function build() {
      return { action: "price", model: modelField.input.value.trim(), platform: platform.input.value.trim(),
        prices: inputs.map(({ input }) => input.valueAsNumber), start: from.input.value || null,
        source: source.input.value.trim(), fill: !fill.hidden && check.checked,
        proposal: proposal?.signature ?? null, confirmed: false };
    }
    openPrice(proposal ? "Duyệt giá" : row ? "Nhập giá mới" : "Thêm giá model", build);
    if (!priceEdit) return;
    const edit = priceEdit;
    const line = element("div", "price-rates");
    line.append(...inputs.map(entry => entry.field));
    priceFields.append(modelField.field, platform.field, suggest, priceNote("USD cho 1 triệu token"), line, help,
      from.field, priceNote("Để trống để áp dụng ngay khi lưu."), fill, source.field);
    if (proposal && !proposal.agree) {
      for (const choice of proposal.choices) suggest.append(actionButton("Dùng " + choice.source, "", () => choose(choice)));
    }
    if (!model) {
      const search = actionButton("Tìm trong bảng công khai", "", async () => {
        const name = modelField.input.value.trim();
        if (!name) return modelField.input.focus();
        suggest.replaceChildren(search);
        try {
          const response = await request("/api/prices?model=" + encodeURIComponent(name));
          const data = response?.ok ? await response.json() : {};
          if (priceEdit !== edit || name !== modelField.input.value.trim()) return;
          if (!data.match) suggest.append(priceNote("Không tìm thấy. Bạn vẫn có thể nhập tay."));
          else for (const choice of data.match.choices) {
            suggest.append(actionButton(choice.source + " · " + priceTriple(choice.prices), "", () => choose(choice)));
          }
        } catch { suggest.append(priceNote("Chưa đọc được bảng công khai.")); }
      });
      suggest.append(search);
      modelField.input.addEventListener("input", () => {
        suggest.replaceChildren(search);
        const name = modelField.input.value.trim();
        platform.input.readOnly = Boolean(existing(name)?.current);
        if (!customPlatform || platform.input.readOnly) platform.input.value = platformFor(name);
        showRules();
      });
    }
    platform.input.addEventListener("input", () => { customPlatform = true; showRules(); });
    choose(selected);
    if (immediate) $("price-form").requestSubmit();
    else (model ? inputs[0].input : modelField.input).focus();
  }

  function editPlan(plan = {}) {
    if (!prices?.writable) return;
    const name = priceField("Tên gói", "plan-name", "text", plan.name);
    name.input.maxLength = 64;
    const price = priceField("USD mỗi tháng cho một tài khoản", "monthly", "number", plan.price);
    const count = priceField("Số tài khoản", "accounts", "number", plan.accounts ?? 1);
    Object.assign(count.input, { min: "1", max: "10000", step: "1" });
    const start = priceField("Từ tháng", "start", "month", plan.from || prices.month);
    const end = priceField("Đến hết tháng (có thể để trống)", "end", "month", plan.to, false);
    const connection = element("label", "delivery-field", "Kết nối đăng nhập");
    const list = element("select", "field");
    list.id = "price-connection";
    const options = new Set(prices.connections);
    for (const vendor of vendorState?.vendors || []) {
      if (vendor.connected && vendor.ways?.includes("link")) options.add(vendor.name);
    }
    for (const key of options) list.append(new Option(vendorLabel(key), key));
    list.append(new Option("Kết nối khác", ""));
    list.value = plan.connection || "codex";
    connection.append(list);
    wrapControl(list);
    const custom = priceField("Tên kết nối", "other-connection", "text", "", false);
    custom.input.maxLength = 31;
    custom.field.hidden = true;
    list.addEventListener("change", () => {
      custom.field.hidden = Boolean(list.value);
      custom.input.required = !list.value;
    });
    openPrice(plan.id ? "Sửa gói tháng" : "Thêm gói tháng", () => ({
      action: "plan", id: plan.id || null, name: name.input.value.trim(), connection: list.value || custom.input.value.trim(),
      price: price.input.valueAsNumber, accounts: count.input.valueAsNumber, from: start.input.value, to: end.input.value || null
    }));
    if (!priceEdit) return;
    priceFields.append(name.field, connection, custom.field, price.field, count.field, start.field, end.field);
    name.input.focus();
  }

  async function pricePost(path, body, csrf) {
    const response = await request("/api/prices" + path, { method: "POST", signal: AbortSignal.timeout(20000),
      headers: { "Content-Type": "application/json", "X-CSRF-Token": csrf }, body: JSON.stringify(body) });
    const data = await response?.json();
    if (!response?.ok) {
      const errors = { settings_changed: "Dữ liệu đã thay đổi. Đóng hộp này và kiểm tra lại.",
        reauth_failed: "Sai mật khẩu. Hãy nhập lại.", locked: "Đã thử quá nhiều lần. Vui lòng chờ.",
        rate_limited: "Đã đạt giới hạn ghi. Thử lại sau " + data?.retry_after + " giây.",
        busy: "Đang lưu thay đổi khác. Hãy thử lại.", bad_request: "Kiểm tra lại các ô đã nhập." };
      if (data?.error === "settings_changed") void loadPrices(prices?.month);
      throw new Error(data?.message || errors[data?.error] || "Chưa xác nhận được kết quả. Hãy tải lại bảng giá.");
    }
    return data;
  }

  $("price-form").addEventListener("submit", async event => {
    event.preventDefault();
    const edit = priceEdit;
    if (!edit || $("price-submit").disabled) return;
    $("price-submit").disabled = $("price-back").disabled = true;
    setStatus($("price-error"), "");
    try {
      if (!edit.preview) {
        const change = edit.build();
        const result = await pricePost("/preview", { change, revision: edit.revision }, edit.csrf);
        if (edit !== priceEdit) return;
        edit.preview = result.preview;
        edit.change = change;
        priceFields.hidden = true;
        $("price-review").hidden = false;
        $("price-back").hidden = edit.immediate;
        setText($("price-summary"), edit.description || (change.action === "price"
          ? join(change.model, change.platform, priceTriple(change.prices), change.start?.replace("T", " ") || "Áp dụng ngay",
            change.fill ? "Tính bù lượt chưa có giá" : "")
          : join(change.name, change.connection, formatUsd(change.price * change.accounts) + "/tháng", change.from + " → " + (change.to || "không giới hạn"))));
        const impact = ["price", "withdraw"].includes(change.action)
          ? join(number(result.count) + " lượt thay đổi", "Tổng " + (result.delta > 0 ? "+" : "") + formatUsd(result.delta),
            result.partial ? "Tạm tính vì thiếu nhật ký." : "") : "";
        setStatus($("price-impact"), impact);
        $("price-confirm-line").hidden = !result.flags.length;
        $("price-confirm").required = !!result.flags.length;
        setText($("price-flags"), result.flags.join(" ") + " Tôi xác nhận mức giá này.");
        $("price-password").required = true;
        $("price-password").setAttribute("aria-describedby", "price-summary price-impact");
        setText($("price-submit"), ({ withdraw: "Thu hồi", ignore: "Bỏ qua", remove_plan: "Gỡ gói" })[change.action] || "Lưu");
        (result.flags.length ? $("price-confirm") : $("price-password")).focus();
      } else {
        if (edit.change.action === "price") edit.change.confirmed = $("price-confirm").checked;
        const pending = pricePost("", { revision: edit.revision, change: edit.change, preview: edit.preview,
          confirm_password: $("price-password").value }, edit.csrf);
        $("price-password").value = "";
        await pending;
        if (edit !== priceEdit) return;
        priceDialog.close();
        await loadPrices(prices?.month, "Đã lưu thay đổi.");
        if (view === "costs") refreshCosts();
        else { $("prices-status").focus(); void refreshSecretHistory(); }
      }
    } catch (error) {
      if (edit === priceEdit) setStatus($("price-error"), error.message || "Chưa lưu được. Hãy thử lại.");
    } finally {
      if (edit === priceEdit) $("price-submit").disabled = $("price-back").disabled = false;
    }
  });
  $("price-back").addEventListener("click", () => {
    resetPriceReview();
    priceFields.querySelector("input:not([readonly])")?.focus();
  });
  $("price-close").addEventListener("click", () => priceDialog.close());
  priceDialog.addEventListener("close", () => {
    // A queued close event can arrive after the next form has already opened.
    if (priceDialog.open) return;
    priceEdit = null;
    $("price-password").value = "";
    priceFields.replaceChildren();
  });
  $("prices-new").addEventListener("click", () => editRate());
  $("plans-add").addEventListener("click", () => editPlan());
  $("plans-month").addEventListener("change", event => loadPrices(event.target.value));
  $("prices-jump").addEventListener("click", () => {
    $("prices-title").focus();
    $("prices").scrollIntoView({ block: "start" });
  });
  async function syncAgentPrices(agentCheck, snapshot) {
    try {
      const outcome = await pricePost("/sync-check", {}, snapshot.csrf_token);
      if (!active) return;
      const applied = outcome?.applied || [];
      const proposals = snapshot.proposals?.length || 0;
      const parts = [];
      if (applied.length) parts.push("tự cập nhật " + applied.length + " model chưa có giá (" + applied.join(", ") + ")");
      if (proposals) parts.push(proposals + " đề xuất thay đổi giá chờ bạn duyệt");
      if (!applied.length && !proposals) {
        const nf = agentCheck.not_found?.length || 0;
        parts.push(nf ? "chưa tìm thấy giá công khai cho " + nf + " model (" + agentCheck.not_found.join(", ") + ")" : "mọi model đang dùng đã khớp giá hiện tại");
      }
      lastAutoBanner = { id: agentCheck.id, tone: "ok", text: "Hoàn tất: " + parts.join(" · ") + "." };
      if (applied.length) {
        await loadPrices(prices?.month);
        if (view === "costs") refreshCosts();
        else void refreshSecretHistory();
      } else {
        const banner = $("prices-run-banner");
        if (banner) {
          banner.hidden = false;
          banner.dataset.tone = "ok";
          banner.replaceChildren(element("span", "", lastAutoBanner.text));
        }
      }
    } catch { /* retryable on reload */ }
  }

  $("prices-check").addEventListener("click", async () => {
    const button = $("prices-check");
    if (!prices || button.hasAttribute("aria-disabled") || button.disabled) return;
    const checked = prices.checked;
    button.setAttribute("aria-disabled", "true");
    setStatus($("prices-status"), "Đang gửi yêu cầu tới Agent kiểm tra giá…");
    try {
      const started = await pricePost("/check", {}, prices.csrf_token);
      const jobId = started?.id || "";
      const agentLabel = started?.agent?.primary ? describeModel(started.agent.primary) : "";
      const count = started?.count ?? 0;
      const banner = $("prices-run-banner");
      if (banner) {
        banner.hidden = false;
        banner.dataset.tone = "";
        banner.replaceChildren(element("span", "price-dot-pulse"),
          element("span", "", "Đang chạy Agent " + (agentLabel ? agentLabel + " " : "") + (count ? "kiểm tra " + count + " model…" : "kiểm tra giá…")));
      }
      setStatus($("prices-status"), "");
      priceWait = { id: jobId, checked, left: 75, button };
      clearTimeout(priceTimer);
      priceTimer = setTimeout(() => void loadPrices(prices?.month), 3000);
    } catch (error) {
      button.removeAttribute("aria-disabled");
      setStatus($("prices-status"), error?.message || "Chưa kiểm tra được. Bạn vẫn có thể nhập tay.");
    }
  });

  function costPill(mode, label) {
    const span = element("span", "cost-pill", label || mode || "—");
    span.dataset.mode = mode || "unknown";
    return span;
  }

  const costStages = ["gd1", "gd2", "gd3"];

  function syncCostFilters() {
    for (const item of document.querySelectorAll("[data-cost-sort]")) {
      item.setAttribute("aria-pressed", String(item.dataset.costSort === costsSort));
    }
    if (costsStage !== "all" && !supportsStage(activeProjectId, costsStage)) costsStage = "all";
    for (const item of document.querySelectorAll("[data-cost-stage]")) {
      const stage = item.dataset.costStage;
      item.hidden = stage !== "all" && !supportsStage(activeProjectId, stage);
      item.setAttribute("aria-pressed", String(stage === costsStage));
    }
    for (const item of document.querySelectorAll("[data-cost-days]")) {
      item.setAttribute("aria-pressed", String(Number(item.dataset.costDays) === costsDays));
    }
    for (const item of document.querySelectorAll("[data-cost-column]")) {
      item.hidden = !supportsStage(activeProjectId, item.dataset.costColumn);
    }
    const absent = costStages.filter(stage => !supportsStage(activeProjectId, stage));
    setStatus($("costs-stages-note"), absent.length
      ? activeProject().name + " không có " + absent.map(stage => "GĐ" + stage.at(-1)).join(", ") + "." : "");
  }

  function appendTicketPrice(cell, amount, unknown, turns) {
    const [price, note] = priceParts(amount, unknown);
    const total = turns == null;
    cell.append(element(total ? "strong" : "span", "ticket-amount", total ? price : join(number(turns) + " lượt", price)));
    if (note) cell.append(" ", element("small", "ticket-cost-note", note));
  }

  function stageCostCell(row, stage, ticket = false) {
    const unknown = row[stage + "_unknown_model_turns"];
    const cell = element("td", !ticket && unknown ? "num-col unpriced" : "num-col");
    const turns = row[stage + "_turns"];
    cell.hidden = !supportsStage(activeProjectId, stage);
    if (!supportsStage(projectId(row), stage)) cell.textContent = "Không áp dụng";
    else if ((ticket && !turns) || (costsStage !== "all" && stage !== costsStage)) cell.textContent = "—";
    else if (ticket) appendTicketPrice(cell, row[stage + "_cost_usd"], unknown, turns);
    else cell.textContent = priceLabel(row[stage + "_cost_usd"], unknown, null, row.missing_stages?.includes(stage));
    return cell;
  }

  function costComparison({ reason, delta, percent }, days, unknown) {
    const period = days === 1 ? "24 giờ trước" : days + " ngày trước";
    let short, sentence;
    if (reason) {
      short = reason === "zero_previous" ? "Kỳ trước $0" : "Chưa so sánh được";
      const why = {
        missing_source: "chưa đọc được đủ dữ liệu",
        unpriced: unknown ? "kỳ này còn " + number(unknown) + " lượt chưa có giá" : "còn lượt chưa có giá",
        short_history: "chưa có đủ lịch sử",
        zero_previous: "chi phí kỳ trước là $0"
      };
      sentence = "Chưa thể so sánh với " + period + " vì " + (why[reason] || "chưa đủ dữ liệu") + ".";
    } else if (!delta) {
      short = "Không đổi";
      sentence = "Chi phí không đổi so với " + period + ".";
    } else {
      const amount = formatUsd(Math.abs(delta));
      const rate = (percent ? number(Math.abs(percent)) : "<0,1") + "%";
      short = (delta > 0 ? "↑ " : "↓ ") + rate + " (" + amount + ")";
      sentence = (delta > 0 ? "Tăng " : "Giảm ") + amount + " (" + rate + ") so với " + period + ".";
    }
    const change = element("span", "cost-change");
    const button = element("button", "cost-comparison", short);
    const note = element("span", "comparison-note", sentence);
    note.popover = "auto";
    button.type = "button";
    button.setAttribute("aria-label", sentence);
    button.popoverTargetElement = note;
    change.append(button, note);
    return change;
  }

  function trendDate(bar, unit) {
    const parts = ts => Object.fromEntries(priceTime.formatToParts(ts * 1000).map(p => [p.type, p.value]));
    const start = parts(bar.start), end = parts(bar.end);
    const clock = p => p.hour + ":" + p.minute;
    const date = p => p.day + "/" + p.month;
    const month = unit === "month", hour = unit === "hour";
    const stamp = p => (month ? date(p) + " " : "") + clock(p);
    const label = hour ? start.hour + "h" : month ? start.month + "/" + start.year : date(start);
    const detail = join((month ? start.month : date(start)) + "/" + start.year,
      bar.partial_start || hour ? "từ " + stamp(start) : "",
      bar.partial_end || hour ? "đến " + stamp(end) : "");
    return { label, detail };
  }

  function renderCostTrend(data, stages) {
    const { bars, unit } = data.trend || {};
    const host = $("trend-content");
    $("costs-trend").hidden = !bars?.length;
    if (!bars?.length) return;
    const name = stage => "GĐ" + stage.at(-1);
    const unitName = { day: "ngày", hour: "giờ", month: "tháng" }[unit];
    setText($("trend-unit"), "Theo " + unitName + " · Giờ Việt Nam");
    const legend = element("div", "trend-legend");
    for (const stage of stages) legend.append(element("span", stage, name(stage)));
    if (data.summary.unknown_model_turns) legend.append(element("span", "", "* Chưa đủ giá"));
    const plot = element("div", "trend-plot");
    const columns = element("div", "trend-columns");
    const peak = Math.max(...bars.map(bar => bar.total_cost_usd || 0));
    if (peak) plot.append(element("span", "trend-peak", formatUsd(peak)), element("span", "trend-half", formatUsd(peak / 2)));
    plot.append(columns);
    const accessible = element("div", "sr");
    const table = element("table");
    accessible.append(table);
    table.append(element("caption", "", "Xu hướng chi phí theo " + unitName + " (giờ Việt Nam)"));
    const headings = table.createTHead().insertRow();
    for (const title of ["Thời gian", "Tổng", ...stages.map(name), "Lượt", "Ticket tốn nhất"]) {
      headings.append(element("th", "", title));
    }
    const rows = table.createTBody();
    const detail = element("div", "trend-detail");
    detail.setAttribute("aria-live", "polite");
    let selected = -1;
    const last = bars.length - 1;
    const back = actionButton("‹", "", () => show(selected - 1));
    const next = actionButton("›", "", () => show(selected + 1));
    back.setAttribute("aria-label", "Cột trước");
    next.setAttribute("aria-label", "Cột sau");
    const controls = element("div", "trend-controls");
    controls.append(back, detail, next);
    function show(i) {
      if (i === selected || i < 0 || i > last) return;
      const old = columns.children[selected];
      if (old) {
        old.tabIndex = -1;
        old.setAttribute("aria-pressed", "false");
      }
      selected = i;
      const button = columns.children[i];
      button.tabIndex = 0;
      button.setAttribute("aria-pressed", "true");
      back.disabled = i === 0;
      next.disabled = i === last;
      const cells = [...rows.rows[i].cells].map(cell => cell.textContent);
      const ticket = bars[i].top_ticket;
      const main = element("strong");
      main.append(element("span", "", cells[0]), " ", element("span", "", join(cells.at(-2) + " lượt", cells[1])));
      const parts = element("span", "", join(...stages.map((stage, j) => name(stage) + " " + cells[j + 2])));
      const top = element("span", "ticket-line", ticket ? "Tốn nhất " : cells.at(-1));
      if (ticket) top.append(ticketLink(ticket, null, ticket.ticket_label), " · " + join(projectName(ticket), formatUsd(ticket.cost_usd)));
      detail.replaceChildren(main, parts, top);
    }
    bars.forEach((bar, i) => {
      const date = trendDate(bar, unit);
      const ticket = bar.top_ticket;
      const unknown = bar.total_unknown_model_turns;
      const total = join(formatUsd(bar.total_cost_usd),
        unknown ? "chưa gồm " + number(unknown) + " lượt chưa có giá" : "");
      const row = rows.insertRow();
      row.append(element("th", "", date.detail), element("td", "", total));
      const button = element("button", "trend-bar");
      button.type = "button";
      button.tabIndex = -1;
      button.dataset.label = date.label;
      button.setAttribute("aria-pressed", "false");
      button.setAttribute("aria-label", join(date.detail, total, number(bar.turns) + " lượt"));
      const svg = $("trend-column").content.firstElementChild.cloneNode(true);
      let y = 100;
      for (const stage of stages) {
        const amount = bar[stage + "_cost_usd"];
        const unpriced = bar[stage + "_unknown_model_turns"];
        row.append(element("td", "", amount == null && unpriced ? "Chưa có giá" : formatUsd(amount) + (unpriced ? "*" : "")));
        if (!amount) continue;
        const rect = document.createElementNS(svg.namespaceURI, "rect");
        const height = 100 * amount / peak;
        y -= height;
        rect.setAttribute("class", stage);
        rect.setAttribute("width", "100");
        rect.setAttribute("y", y);
        rect.setAttribute("height", height);
        svg.append(rect);
      }
      row.append(element("td", "", number(bar.turns)), element("td", "", ticket
        ? join(ticket.ticket_label, projectName(ticket), formatUsd(ticket.cost_usd))
        : unknown ? "Chưa xác định ticket tốn nhất" : "Không có ticket"));
      button.append(svg);
      if (unknown) button.append(element("span", "trend-star", "*"));
      const middle = Math.floor(last / 2);
      const step = Math.max(1, Math.ceil(last / 8));
      if (!i || i === last || i === middle || (i % step === 0 && last - i >= step && Math.abs(i - middle) >= step)) {
        const position = !i || i === last ? last > 8 ? "edge" : "" : i === middle ? "" : "secondary";
        button.append(element("span", "trend-label " + position, date.label));
      }
      button.addEventListener("pointerenter", event => {
        if (event.pointerType === "mouse") show(i);
      });
      button.addEventListener("focus", () => show(i));
      button.addEventListener("click", () => show(i));
      button.addEventListener("keydown", event => {
        const target = { ArrowLeft: i - 1, ArrowRight: i + 1, Home: 0, End: last }[event.key];
        if (target == null) return;
        event.preventDefault();
        columns.children[target]?.focus();
      });
      columns.append(button);
    });
    const kept = host.querySelector('.trend-bar:not(:last-child)[aria-pressed="true"]')?.dataset.label;
    host.replaceChildren(legend, plot, controls, accessible);
    if (missingNote(data)) host.prepend(priceNote(missingNote(data)));
    const again = [...columns.children].findIndex(button => button.dataset.label === kept);
    show(again < 0 ? last : again);  // a refresh keeps the day somebody is reading
  }

  function renderCosts(data) {
    data.by_project?.forEach(rememberProject);
    const {
      summary,
      by_stage: stages = [],
      by_project: projects = [],
      by_activity: activities = [],
      by_ticket: tickets = [],
      ticket_totals: ticketTotals = null,
      by_model: models = [],
      recent_turns: turns = [],
    } = data;
    costPrices = { missing: data.missing_prices, note: data.price_note, edit: data.can_manage_prices !== false };
    paintCostPrices();
    if (costPrices.edit && Date.now() - pricesAt > 60000) void loadPrices();
    const partial = Boolean(missingNote(data) || summary.unknown_model_turns);
    const periodLabel = costsDays === 0 ? "toàn bộ lịch sử" : costsDays === 1 ? "24 giờ qua" : costsDays + " ngày qua";
    setStatus($("costs-status"), join(
      partial ? "Tạm tính" : "", periodLabel,
      activeProjectId === "all" ? "mọi dự án" : activeProject()?.name,
      number(summary.total_turns) + " lượt (" + number(summary.model_turns) + " gọi model, " + number(summary.zero_token_turns) + " lọc 0 token)",
      summary.unknown_model_turns ? number(summary.unknown_model_turns) + " lượt chưa có bảng giá" : "",
      summary.unclassified_turns ? number(summary.unclassified_turns) + " lượt chưa rõ cách thanh toán" : "",
      data.trend ? "" : missingNote(data)
    ));

    const kpis = [
      {
        label: partial ? "Chi phí tạm tính" : "Tổng chi phí ước tính",
        value: summary.unknown_model_turns && summary.total_cost_usd == null ? "Chưa có giá" : priceLabel(summary.total_cost_usd),
        sub: join(
          summary.api_cost_usd === 0 && summary.oauth_equivalent_usd > 0 ? "" : "API trực tiếp " + priceLabel(summary.api_cost_usd),
          summary.oauth_equivalent_usd > 0 ? "Quy đổi API " + formatUsd(summary.oauth_equivalent_usd) : ""
        ),
      },
      {
        label: "Tổng token xử lý",
        value: formatCompactTokens(summary.tokens_in + summary.tokens_out),
        sub: "In " + formatCompactTokens(summary.tokens_in)
          + " · Cache " + decimalFormat.format(summary.cache_hit_rate) + "%"
          + " · Out " + formatCompactTokens(summary.tokens_out),
      },
      {
        label: "Lượt lọc 0 token (Code)",
        value: number(summary.zero_token_turns) + " / " + number(summary.total_turns),
        sub: summary.total_turns
          ? decimalFormat.format((summary.zero_token_turns / summary.total_turns) * 100) + "% không tốn token model"
          : "Chưa có lượt nào",
      },
      {
        label: "Chi phí TB / lượt gọi model",
        value: priceLabel(summary.avg_cost_per_model_turn, summary.unknown_model_turns && summary.avg_cost_per_model_turn == null),
        sub: number(summary.model_turns - (summary.unknown_model_turns || 0)) + "/" + number(summary.model_turns) + " lượt có giá",
      },
    ];
    $("costs-kpis").replaceChildren(...kpis.map((k, i) => {
      const card = element("article", "cost-kpi");
      const note = element("small", "batch-note", k.sub);
      card.append(element("span", "cost-kpi-label", k.label), element("strong", "cost-kpi-value", k.value));
      if (!i && costsDays && data.comparison) {
        const caption = element("div", "cost-caption");
        caption.append(note, costComparison(data.comparison, costsDays, summary.unknown_model_turns));
        card.append(caption);
      } else card.append(note);
      return card;
    }));
    renderCostTrend(data, stages.map(row => row.stage));

    $("costs-project-card").hidden = projects.length < 2 && !missingNote(data);
    $("costs-project-rows").replaceChildren(...projects.map(row => {
      const tr = element("tr");
      const nameCell = element("td");
      const choose = element("button", "text-button", projectName(row));
      choose.type = "button";
      choose.title = "Chỉ xem chi phí của " + projectName(row);
      choose.addEventListener("click", () => {
        selectProject(projectId(row));
        $("costs-title").focus();
      });
      nameCell.append(choose);
      if (row.repo) nameCell.append(element("div", "batch-note", row.repo));
      if (row.missing_stages?.length) nameCell.append(element("div", "batch-note",
        "Thiếu " + row.missing_stages.map(stage => "GĐ" + stage.at(-1)).join(", ")));
      const totalCell = element("td", "num-col");
      totalCell.append(element("strong", "", priceLabel(row.cost_usd, row.unknown_model_turns, null, row.partial)));
      const share = summary.total_cost_usd > 0 ? row.cost_usd / summary.total_cost_usd * 100 : 0;
      tr.append(nameCell, element("td", "num-col", row.partial && !row.turns ? "—"
        : number(row.turns) + " (" + number(row.model_turns) + " AI)"),
        ...costStages.map(stage => stageCostCell(row, stage)),
        totalCell, element("td", "num-col", partial || !summary.total_cost_usd ? "—" : decimalFormat.format(share) + "%"));
      return tr;
    }));

    const stageBody = $("costs-stage-rows");
    const stageFoot = $("costs-stage-foot");
    stageBody.replaceChildren(...stages.filter(row => supportsStage(activeProjectId, row.stage)).map(row => {
      const tr = element("tr");
      const nameCell = element("td");
      nameCell.append(element("strong", "", row.stage_label));
      const turnsCell = element("td", "num-col", row.partial && !row.turns ? "—" :
        row.zero_token_turns
          ? number(row.turns) + " (" + number(row.model_turns) + " AI · " + number(row.zero_token_turns) + " code)"
          : number(row.turns));
      const inCell = element("td", "num-col cost-mono",
        formatCompactTokens(row.tokens_in) + (row.cache_hit_tokens ? " / " + formatCompactTokens(row.cache_hit_tokens) : ""));
      const outCell = element("td", "num-col cost-mono",
        formatCompactTokens(row.tokens_out) + (row.reasoning_tokens ? " (+" + formatCompactTokens(row.reasoning_tokens) + ")" : ""));
      const apiCell = element("td", "num-col", priceLabel(row.api_cost_usd));
      const oauthCell = element("td", "num-col", priceLabel(row.oauth_equivalent_usd));
      const totalCell = element("td", "num-col");
      totalCell.append(element("strong", "", priceLabel(row.cost_usd, row.unknown_model_turns, null, row.partial)));
      tr.append(nameCell, turnsCell, inCell, outCell, apiCell, oauthCell, totalCell);
      return tr;
    }));
    const footRow = element("tr", "costs-total-row");
    const footLabel = element("td");
    footLabel.append(element("strong", "", partial ? "Tạm tính" : "Tổng phạm vi đang lọc"));
    const footTurns = element("td", "num-col", number(summary.total_turns) + " (" + number(summary.model_turns) + " AI)");
    const footIn = element("td", "num-col cost-mono",
      formatCompactTokens(summary.tokens_in) + (summary.cache_hit_tokens ? " / " + formatCompactTokens(summary.cache_hit_tokens) : ""));
    const footOut = element("td", "num-col cost-mono",
      formatCompactTokens(summary.tokens_out) + (summary.reasoning_tokens ? " (+" + formatCompactTokens(summary.reasoning_tokens) + ")" : ""));
    const footApi = element("td", "num-col", priceLabel(summary.api_cost_usd));
    const footOauth = element("td", "num-col", priceLabel(summary.oauth_equivalent_usd));
    const footTotal = element("td", "num-col");
    footTotal.append(element("strong", "", priceLabel(summary.total_cost_usd, summary.unknown_model_turns)));
    footRow.append(footLabel, footTurns, footIn, footOut, footApi, footOauth, footTotal);
    stageFoot.replaceChildren(footRow);

    const actBody = $("costs-activity-rows");
    if (!activities.length) {
      const tr = element("tr");
      const td = element("td", "batch-note", "Chưa có dữ liệu lượt xử lý trong khoảng thời gian này.");
      td.colSpan = 6;
      tr.append(td);
      actBody.replaceChildren(tr);
    } else {
      actBody.replaceChildren(...activities.map(row => {
        const tr = element("tr");
        const nameCell = element("td");
        nameCell.dataset.label = "Hoạt động";
        nameCell.append(element("strong", "", row.activity_label));
        const turnsCell = element("td", "num-col",
          row.zero_token_turns
            ? number(row.turns) + " (" + number(row.model_turns) + " AI · " + number(row.zero_token_turns) + " code)"
            : number(row.turns));
        turnsCell.dataset.label = "Số lượt";
        const inCell = element("td", "num-col",
          formatCompactTokens(row.tokens_in) + (row.cache_hit_tokens ? " / " + formatCompactTokens(row.cache_hit_tokens) : ""));
        inCell.dataset.label = "Token In / Cache";
        const outCell = element("td", "num-col",
          formatCompactTokens(row.tokens_out) + (row.reasoning_tokens ? " (+" + formatCompactTokens(row.reasoning_tokens) + " reas)" : ""));
        outCell.dataset.label = "Token Out";
        const avgCell = element("td", "num-col", priceLabel(row.avg_cost_usd, row.unknown_model_turns && row.avg_cost_usd == null));
        avgCell.dataset.label = "TB / lượt gọi";
        const totalCell = element("td", "num-col");
        totalCell.dataset.label = "Ước tính ($)";
        totalCell.append(element("strong", "", priceLabel(row.cost_usd, row.unknown_model_turns)));
        tr.append(nameCell, turnsCell, inCell, outCell, avgCell, totalCell);
        return tr;
      }));
    }

    const ticketSummaryEl = $("costs-ticket-summary");
    if (ticketTotals && ticketTotals.ticket_count) {
      setText(ticketSummaryEl, join(
        number(ticketTotals.ticket_count) + " ticket",
        (ticketTotals.unknown_model_turns ? "" : partial ? "Tạm tính " : "Tổng ")
          + priceLabel(ticketTotals.total_cost_usd, ticketTotals.unknown_model_turns),
        ticketTotals.avg_cost_per_ticket == null ? "" : "TB " + formatUsd(ticketTotals.avg_cost_per_ticket) + "/ticket"
      ));
    } else {
      setText(ticketSummaryEl, "");
    }
    const ticketBody = $("costs-ticket-rows");
    setText($("ticket-order-note"), join(
      ticketTotals?.ticket_count > tickets.length ? "Hiện " + number(tickets.length) + " ticket đầu" : "",
      ticketTotals?.unknown_model_turns && costsSort === "cost" ? "Xếp theo phần đã có giá. Ticket chưa có giá xếp cuối." : ""
    ));
    if (!tickets.length) {
      const tr = element("tr");
      const td = element("td", "batch-note", "Chưa có lượt gắn mã ticket trong khoảng thời gian này.");
      td.colSpan = 6;
      tr.append(td);
      ticketBody.replaceChildren(tr);
    } else {
      ticketBody.replaceChildren(...tickets.map(row => {
        const tr = element("tr");
        const tCell = element("td");
        const links = ticketLink(row, row.ticket_url, row.ticket_label);
        if (projectName(row)) links.append(" ", element("span", "proj-tag", projectName(row)));
        tCell.append(links);
        const subBits = element("div", "batch-note ticket-date", dateTime(row.latest_ts));
        if (row.latest_run_id != null) {
          subBits.append(" · ");
          const runLink = element("a", "", "lượt " + runNumber(row.latest_run_id));
          runLink.href = "#messages/r/" + row.latest_run_id + "?project=" + projectId(row);
          subBits.append(runLink);
        }
        tCell.append(subBits);
        const stageCells = costStages.map(stage => stageCostCell(row, stage, true));
        const tokCell = element("td", "num-col cost-mono",
          formatCompactTokens(row.total_tokens_in) + " / " + formatCompactTokens(row.total_cache_hit_tokens) + " / " + formatCompactTokens(row.total_tokens_out));
        const sumCell = element("td", "num-col");
        appendTicketPrice(sumCell, row.total_cost_usd, row.unknown_model_turns);
        tr.append(tCell, ...stageCells, tokCell, sumCell);
        return tr;
      }));
    }

    const modelBody = $("costs-model-rows");
    if (!models.length) {
      const tr = element("tr");
      const td = element("td", "batch-note", "Chưa có lượt gọi model trong khoảng thời gian này.");
      td.colSpan = 6;
      tr.append(td);
      modelBody.replaceChildren(tr);
    } else {
      modelBody.replaceChildren(...models.map(row => {
        const tr = element("tr");
        const modelCell = element("td");
        modelCell.dataset.label = "Model / Nền tảng";
        modelCell.append(element("code", "", row.model), element("div", "batch-note", join(row.platform_label, row.provider)));
        const modeCell = element("td");
        modeCell.dataset.label = "Cách tính";
        modeCell.append(costPill(row.billing_mode, row.billing_label));
        const rateText = row.multiple_rates ? "Nhiều mức giá theo thời điểm" : row.rate_in == null
          ? "Chưa có bảng giá"
          : "$" + row.rate_in + " / $" + row.rate_cache + " / $" + row.rate_out
            + (row.off_peak_multiplier !== 1 ? " (giảm 50% ngoài giờ cao điểm)" : "");
        const rateCell = element("td", "cost-mono", rateText);
        rateCell.dataset.label = "Đơn giá ($/1M)";
        const turnsCell = element("td", "num-col", number(row.turns));
        turnsCell.dataset.label = "Số lượt";
        const tokCell = element("td", "num-col",
          formatCompactTokens(row.tokens_in) + " → " + formatCompactTokens(row.tokens_out)
          + (row.cache_hit_tokens ? " (" + decimalFormat.format(row.cache_hit_rate) + "%)" : ""));
        tokCell.dataset.label = "Token (Cache %)";
        const costCell = element("td", "num-col");
        costCell.dataset.label = "Ước tính ($)";
        costCell.append(element("strong", "", priceLabel(row.cost_usd, row.unknown_model_turns || row.cost_usd == null || row.billing_mode === "unknown", row.billing_mode)));
        tr.append(modelCell, modeCell, rateCell, turnsCell, tokCell, costCell);
        return tr;
      }));
    }

    const turnsBody = $("costs-turns-rows");
    if (!turns.length) {
      const tr = element("tr");
      const td = element("td", "batch-note", "Chưa có lượt xử lý nào.");
      td.colSpan = 6;
      tr.append(td);
      turnsBody.replaceChildren(tr);
    } else {
      turnsBody.replaceChildren(...turns.map(row => {
        const tr = element("tr");
        const tsCell = element("td", "cost-mono", dateTime(row.ts));
        tsCell.dataset.label = "Thời điểm";
        const actCell = element("td");
        actCell.dataset.label = "Hoạt động";
        const activity = element("span", "ticket-line");
        actCell.append(activity);
        if (row.run_id != null) {
          const link = element("a", "", runNumber(row.run_id) + " · " + row.activity_label);
          link.href = "#messages/r/" + row.run_id + "?project=" + projectId(row);
          activity.append(link);
        } else {
          activity.append(element("strong", "", row.activity_label));
        }
        if (projectName(row)) activity.append(" ", element("span", "proj-tag", projectName(row)));
        if (row.model_calls) actCell.append(element("div", "batch-note", join(number(row.model_calls) + " lần gọi", duration(row.latency_ms))));
        const modelCell = element("td");
        modelCell.dataset.label = "Model";
        modelCell.append(
          element("code", "", row.model || "Code (0 token)"),
          element("div", "batch-note", join(row.platform_label || row.provider, row.peak === true ? "Peak" : row.peak === false ? "Off-Peak 0.5×" : ""))
        );
        const resCell = element("td");
        const result = element("span", "ticket-line");
        resCell.append(result);
        if (row.stage === "gd1") result.append(badge(row));
        else {
          const state = String(row.final_state || "").toLowerCase();
          result.append(sessionInfo({ status: state }, row.stage).label);
        }
        resCell.title = join(row.final_state, row.decision_rule);
        if (row.ticket_label || row.ticket_ref) {
          result.append(" ", ticketLink(row, row.ticket_url, row.ticket_label || row.ticket_ref));
        }
        resCell.dataset.label = "Kết quả / Ticket";
        const tokCell = element("td", "num-col cost-mono",
          row.tokens_in || row.tokens_out
            ? formatCompactTokens(row.tokens_in) + " / " + formatCompactTokens(row.cache_hit_tokens) + " / " + formatCompactTokens(row.tokens_out)
            : "0");
        tokCell.dataset.label = "Token (In / Cache / Out)";
        const costCell = element("td", "num-col");
        costCell.dataset.label = "Ước tính ($)";
        costCell.append(
          element("strong", "", priceLabel(row.cost_usd, row.unknown_model_turns || row.cost_usd == null || row.billing_mode === "unknown", row.billing_mode)),
          " ",
          costPill(row.billing_mode, row.billing_label)
        );
        tr.append(tsCell, actCell, modelCell, resCell, tokCell, costCell);
        return tr;
      }));
    }
  }

  async function refreshCosts() {
    if (!active) return;
    syncCostFilters();
    costsRequest?.abort();
    const controller = new AbortController();
    costsRequest = controller;
    const scope = projectQuery(new URLSearchParams({ days: costsDays, stage: costsStage })).toString();
    if (costsData?.scope !== scope) {
      costsData = null;
      costPrices = null;
      $("costs-prices").hidden = true;
      for (const section of costsDashboard.querySelectorAll("section")) section.hidden = true;
      for (const table of costsDashboard.querySelectorAll("#costs-kpis, tbody, tfoot, #costs-ticket-summary")) table.replaceChildren();
    }
    costsDashboard.setAttribute("aria-busy", "true");
    setStatus($("costs-status"), "Đang tải thống kê chi phí…");
    try {
      const response = await request("/api/costs?" + scope + "&sort=" + costsSort, {
        signal: AbortSignal.any([controller.signal, AbortSignal.timeout(15000)]),
      });
      if (!response || controller.signal.aborted) return;
      if (!response.ok) throw readFailure(response);
      const data = await response.json();
      if (controller.signal.aborted) return;
      const partial = missingNote(data);
      const previous = partial && costsData?.sort === costsSort && costsData.complete;
      if (previous) {
        // The combined totals cannot be reconstructed from the surviving sources. Keep the last complete
        // values in those blocks, but let unaffected project rows continue to update.
        const rows = new Map((previous.by_project || []).map(row => [projectId(row), row]));
        renderCosts({ ...previous, comparison: data.comparison, missing_sources: data.missing_sources, missing: data.missing,
          by_project: (data.by_project || []).map(row => row.partial && rows.has(projectId(row)) ? rows.get(projectId(row)) : row) });
      } else renderCosts(data);
      // Share the desktop headings with mobile cards, including the totals and optional stage columns.
      for (const table of costsDashboard.querySelectorAll(".costs-table")) {
        const labels = [...table.tHead.rows[0].cells].map(cell => cell.textContent.trim());
        for (const cell of table.querySelectorAll("td:not([colspan])")) {
          cell.dataset.label ||= labels[cell.cellIndex];
          const value = element("div", "cost-value");
          value.append(...cell.childNodes);
          cell.append(value);
        }
      }
      $("costs-status").removeAttribute("data-tone");
      for (const node of costsDashboard.querySelectorAll(".read-stale")) node.classList.remove("read-stale");
      if (partial) {
        const status = $("costs-status");
        status.append(" ", costsData?.at ? "Lần đọc đủ gần nhất " + dateTime(costsData.at) : "Chưa có lần đọc đủ.",
          actionButton("Thử lại", "", refreshCosts));
        for (const row of $("costs-project-rows").rows) row.classList.toggle("read-stale", Boolean(data.by_project[row.sectionRowIndex].partial));
        if (previous) for (const block of costsDashboard.querySelectorAll("section:not(#costs-project-card), #costs-prices")) {
          block.classList.add("read-stale");
        }
      }
      for (const section of costsDashboard.querySelectorAll("section:not(#costs-project-card, #costs-trend)")) section.hidden = false;
      if (!partial) costsData = { scope, sort: costsSort, at: Date.now() / 1000, complete: data };
      else if (!previous) costsData = { scope, sort: costsSort };
    } catch (error) {
      if (!controller.signal.aborted) {
        if (costsData && costsData.sort !== costsSort) {
          costsSort = costsData.sort;
          syncCostFilters();
          saveMonitorFilters();
        }
        readProblem($("costs-status"), [["chi phí", costsData?.at, error.reason]], refreshCosts);
        costsDashboard.querySelector(".cost-change")?.replaceWith(costComparison({ reason: "missing_source" }, costsDays));
        for (const node of costsDashboard.querySelectorAll("section, #costs-prices")) node.classList.add("read-stale");
      }
    } finally {
      if (costsRequest === controller) {
        costsRequest = null;
        costsDashboard.removeAttribute("aria-busy");
      }
    }
  }

  const agentDashboard = $("agent-dashboard");
  const agentList = $("agent-list");
  const agentBody = $("agent-body");
  const decisionLabels = new Map([
    ["approve", "Duyệt và thực thi"], ["reject", "Từ chối"], ["refresh", "Phân tích lại"], ["answer", "Gửi cho GĐ2"],
    ["cancel", "Hủy ticket"]
  ]);
  // What the Owner is writing to GĐ2, by ticket: a refresh of the page never loses it.
  const agentNotes = new Map();
  const agentTyping = () => document.activeElement.id === "agent-answer";

  // One way to choose a model: search on top, one button per provider, its models, the effort at the bottom.
  const vendorIcons = { codex: "openai", anthropic: "claude", google: "gemini", alibaba: "qwen" };
  const pickerRows = 100;

  function vendorLabel(name) {
    const own = { codex: "Codex", deepseek: "DeepSeek", router: "Router" }[name];
    if (own) return own;
    return vendorState?.vendors.find(vendor => vendor.name === name)?.label
      ?? vendorState?.providers.find(([id]) => id === name)?.[1]
      ?? name.replace(/(^|-)(\w)/g, (_, dash, first) => (dash && " ") + first.toUpperCase());
  }

  function vendorIcon(name) {
    const base = name.split("-")[0];
    const drawn = $("vendor-icons").content.querySelector(`[data-vendor="${vendorIcons[base] ?? base}"]`);
    const icon = element("span", "model-icon", drawn ? null : vendorLabel(name).slice(0, 1).toUpperCase());
    if (drawn) icon.append(drawn.cloneNode(true));
    icon.setAttribute("aria-hidden", "true");
    return icon;
  }

  const modelMeta = id => modelState?.meta?.[id] ?? null;

  /** What a picker offers for one id of the server: "claude:claude-opus-5-6" belongs to Claude, a bare name to Codex. */
  function modelEntry(id, efforts) {
    const end = id.indexOf(":");
    const meta = modelMeta(id);
    return { key: id, vendor: end < 1 ? "codex" : id.slice(0, end), name: id.slice(end + 1), efforts,
      ...(meta?.subtitle ? { desc: meta.subtitle } : {}),
      ...(typeof meta?.vision === "boolean" ? { vision: meta.vision } : {}) };
  }

  /**
   * `empty` names the choice of no model. The value is {key, effort}; an entry without efforts has effort null, and
   * the effort "" is the default of the server, which the entry names in `base`. `custom` turns typed text into entries.
   */
  function createModelPicker(id, label, { empty = "", describedBy = "", entryOf = modelEntry, custom = null, onChange }) {
    const root = element("div", "model-picker");
    const caption = element("span", "model-caption", label);
    const trigger = element("button", "switcher-trigger model-trigger");
    const chevron = $("project-switcher-btn").querySelector(".switcher-chevron").cloneNode(true);
    const pop = element("div", "switcher-popover model-pop");
    const search = element("input", "switcher-search");
    const rail = element("div", "model-rail");
    const count = element("p", "model-count");
    const list = element("div", "switcher-list model-list");
    const foot = element("div", "model-foot");
    const effortRow = element("div", "model-effort");
    const effortLabel = element("label", null, "Mức suy luận");
    const effort = element("input");
    const level = element("output");
    const done = element("button", "action-btn", "Xong");
    let entries = [], shown = [], value = { key: "", effort: null }, vendor = "", at = 0;

    const attributes = (node, values) => Object.entries(values).forEach(([name, text]) => node.setAttribute(name, text));
    caption.id = id + "-label";
    trigger.id = id;
    trigger.type = done.type = "button";
    attributes(trigger, { "aria-haspopup": "dialog", "aria-expanded": "false", "aria-controls": id + "-pop",
      "aria-labelledby": caption.id + " " + id, ...(describedBy && { "aria-describedby": describedBy }) });
    pop.id = id + "-pop";
    pop.hidden = true;
    pop.tabIndex = -1;
    attributes(pop, { role: "dialog", "aria-labelledby": caption.id });
    list.id = id + "-list";
    attributes(list, { role: "listbox", "aria-label": "Danh sách model" });
    search.type = "search";
    search.placeholder = custom ? "Tìm hoặc nhập ID model…" : "Tìm model hoặc hãng…";
    search.autocomplete = "off";
    search.spellcheck = false;
    attributes(search, { role: "combobox", "aria-label": "Tìm model hoặc hãng", "aria-autocomplete": "list",
      "aria-expanded": "true", "aria-controls": list.id });
    attributes(rail, { role: "toolbar", "aria-orientation": "vertical", "aria-label": "Hãng" });
    count.setAttribute("role", "status");
    effort.type = "range";
    effort.id = id + "-effort";
    effort.min = 0;
    effort.step = 1;
    effortLabel.htmlFor = level.htmlFor = effort.id;
    effortRow.append(effortLabel, effort, level);
    foot.append(effortRow, done);
    const models = element("div", "model-models");
    models.append(count, list);
    pop.append(search, rail, models, foot);
    root.append(caption, trigger, pop);

    const find = key => entries.find(entry => entry.key === key);
    const lost = " (không khả dụng)";
    const levelText = (entry, level) => level || (level === "" && entry?.base) || "";

    function paintTrigger() {
      const entry = find(value.key);
      const text = element("span", "model-trigger-text");
      text.append(element("strong", null, entry ? entry.name + (entry.missing ? lost : "") : empty || "Chọn model"));
      const known = !entry || entry.missing || !entry.efforts.length || entry.efforts.includes(value.effort);
      const level = levelText(entry, value.effort);
      const note = entry && join(entry.note ?? vendorLabel(entry.vendor), level && level + (known ? "" : lost));
      if (note) text.append(element("small", null, note));
      if (entry?.desc) text.append(element("span", "model-trigger-desc", entry.desc));
      trigger.replaceChildren(...(entry ? [vendorIcon(entry.vendor)] : []), text, chevron);
    }

    function paintRail() {
      const vendors = [...new Set(entries.map(entry => entry.vendor))];
      if (!vendors.includes(vendor)) vendor = "";
      const signature = JSON.stringify(vendors.map(name => [name, vendorLabel(name)]));
      if (rail.dataset.vendors !== signature) {
        rail.dataset.vendors = signature;
        rail.replaceChildren(...["", ...vendors].map(name => {
          const button = element("button", "model-vendor", name ? null : "Tất cả");
          button.type = "button";
          button.value = name;
          if (name) {
            button.title = vendorLabel(name);
            button.setAttribute("aria-label", button.title);
            button.append(vendorIcon(name));
          }
          return button;
        }));
      }
      // A search looks through every provider.
      const current = search.value.trim() ? "" : vendor;
      for (const button of rail.children) {
        button.setAttribute("aria-pressed", String(button.value === current));
        button.tabIndex = button.value === current ? 0 : -1;
      }
    }

    function mark() {
      Array.from(list.querySelectorAll("[role=option]")).forEach((row, index) => {
        row.setAttribute("aria-selected", String(shown[index].key === value.key));
        row.toggleAttribute("data-active", index === at);
      });
      if (shown[at]) search.setAttribute("aria-activedescendant", list.id + "-" + at);
      else search.removeAttribute("aria-activedescendant");
    }

    function paintList() {
      const words = normalizeSearch(search.value).split(/\s+/).filter(Boolean);
      const found = entries.filter(entry => {
        const text = normalizeSearch([entry.name, vendorLabel(entry.vendor), entry.note, entry.desc, entry.key].join(" "));
        return words.length ? words.every(word => text.includes(word)) : !vendor || entry.vendor === vendor;
      });
      const chosen = found.findIndex(entry => entry.key === value.key);
      if (chosen >= pickerRows) found.unshift(...found.splice(chosen, 1));
      const typed = words.length && custom ? custom(search.value.trim()).filter(entry => !find(entry.key)).map(entry => ({ ...entry, typed: true })) : [];
      shown = [...(empty && !words.length ? [{ key: "", name: empty, efforts: [] }] : []), ...found.slice(0, pickerRows), ...typed];
      at = Math.max(0, shown.findIndex(entry => entry.key === value.key));
      setText(count, join(words.length ? "Kết quả tìm" : vendor ? vendorLabel(vendor) : "Tất cả hãng",
        found.length > pickerRows ? pickerRows + " trong " + found.length + " model, gõ để tìm thêm" : found.length + " model"));
      list.replaceChildren(...shown.map((entry, index) => {
        const row = element("div", "switcher-opt model-option");
        row.id = list.id + "-" + index;
        row.setAttribute("role", "option");
        if (entry.missing || entry.blocked) row.setAttribute("aria-disabled", "true");
        if (entry.vendor) row.append(vendorIcon(entry.vendor));
        const nameText = entry.typed ? "Dùng ID “" + entry.name + "”" : entry.name + (entry.missing ? lost : "");
        if (entry.desc) {
          const body = element("span", "model-option-body");
          body.append(element("span", "model-name", nameText), element("span", "model-desc", entry.desc));
          row.append(body);
        } else {
          row.append(element("span", "model-name", nameText));
        }
        if (entry.vendor && (entry.note || !vendor || words.length)) {
          row.append(element("small", "switcher-opt-sub", entry.note ?? vendorLabel(entry.vendor)));
        }
        return row;
      }));
      if (!shown.length) list.append(element("p", "switcher-empty", "Không tìm thấy model phù hợp."));
      mark();
    }

    function paintEffort() {
      const levels = find(value.key)?.efforts ?? [];
      effortRow.hidden = levels.length < 2;
      effort.max = Math.max(1, levels.length - 1);
      effort.value = Math.max(0, levels.indexOf(value.effort));
      level.textContent = levelText(find(value.key), value.effort);
      effort.setAttribute("aria-valuetext", level.textContent);
    }

    function reveal() {
      list.querySelector("[data-active]")?.scrollIntoView({ block: "nearest" });
    }

    function outside(event) {
      if (!root.contains(event.target)) close();
    }

    function open() {
      vendor = find(value.key)?.vendor ?? "";
      search.value = "";
      pop.hidden = false;
      trigger.setAttribute("aria-expanded", "true");
      document.addEventListener("pointerdown", outside, true);
      paintRail();
      paintList();
      paintEffort();
      reveal();
      pop.scrollIntoView({ block: "nearest" });
      // On a phone the keyboard would cover the list. It opens when the search is touched.
      (matchMedia("(pointer: coarse)").matches ? pop : search).focus({ preventScroll: true });
    }

    function close(back = false) {
      if (pop.hidden) return;
      pop.hidden = true;
      trigger.setAttribute("aria-expanded", "false");
      document.removeEventListener("pointerdown", outside, true);
      if (back) trigger.focus({ preventScroll: true });
    }

    function choose(entry) {
      if (!entry || entry.missing || entry.blocked) return;
      const old = value.effort, levels = entry.efforts;
      if (entry.typed) entries = [...entries, { ...entry, typed: false }];
      value = { key: entry.key, effort: !levels.length ? null : levels.includes(old) ? old
        : !old && !levels.includes("") && levels.includes("medium") ? "medium" : levels[0] };
      at = shown.indexOf(entry);
      mark();
      paintTrigger();
      paintEffort();
      onChange();
      if (levels.length < 2) close(true);
      else pop.scrollIntoView({ block: "nearest" });
    }

    trigger.addEventListener("click", () => pop.hidden ? open() : close(true));
    done.addEventListener("click", () => close(true));
    search.addEventListener("input", () => { paintRail(); paintList(); reveal(); });
    list.addEventListener("click", event => {
      const row = event.target.closest("[role=option]");
      if (row) choose(shown[Array.from(list.children).indexOf(row)]);
    });
    rail.addEventListener("click", event => {
      const button = event.target.closest("button");
      if (!button) return;
      vendor = button.value;
      search.value = "";
      paintRail();
      paintList();
      list.scrollTop = 0;
    });
    rail.addEventListener("keydown", event => {
      const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
      if (!step) return;
      event.preventDefault();
      const buttons = Array.from(rail.children);
      const next = buttons[(buttons.indexOf(document.activeElement) + step + buttons.length) % buttons.length];
      next.click();
      next.focus();
    });
    search.addEventListener("keydown", event => {
      const step = { ArrowDown: 1, ArrowUp: -1 }[event.key];
      if (step && shown.length) {
        event.preventDefault();
        at = (at + step + shown.length) % shown.length;
        mark();
        reveal();
      } else if (event.key === "Enter") choose(shown[at]);
    });
    const slide = () => {
      const chosen = find(value.key)?.efforts[effort.value];
      if (chosen == null || chosen === value.effort) return;
      value = { ...value, effort: chosen };
      paintTrigger();
      paintEffort();
      onChange();
    };
    effort.addEventListener("input", slide);
    // A click on the level the slider already stands on fires no input event.
    effort.addEventListener("click", slide);
    pop.addEventListener("keydown", event => {
      // The picker sits inside a form with a password: Enter must not send it.
      if (event.key === "Enter" && event.target.tagName === "INPUT") event.preventDefault();
      if (event.key !== "Escape") return;
      event.preventDefault();
      event.stopPropagation();
      close(true);
    });
    root.addEventListener("focusout", event => {
      if (event.relatedTarget && !root.contains(event.relatedTarget)) close();
    });

    paintTrigger();
    return {
      root, close,
      get value() { return value; },
      /** `complete` is false while the list of the server is still on its way: a saved model is then not called missing. */
      update(next, chosen, complete = true) {
        value = chosen;
        const own = chosen.key && !next.some(entry => entry.key === chosen.key)
          && custom?.(entryOf(chosen.key).name).find(entry => entry.key === chosen.key);
        if (own) next = [...next, own];
        const vendors = next.map(entry => entry.vendor);
        next = next.toSorted((a, b) => vendors.indexOf(a.vendor) - vendors.indexOf(b.vendor));
        entries = !chosen.key || next.some(entry => entry.key === chosen.key) ? next
          : [{ ...entryOf(chosen.key), efforts: chosen.effort ? [chosen.effort] : [], missing: complete }, ...next];
        paintTrigger();
        if (pop.hidden) return;
        paintRail();
        paintList();
        paintEffort();
      },
      describe({ key, effort } = value) {
        const entry = key && (find(key) ?? entryOf(key));
        return entry ? join(vendorLabel(entry.vendor), entry.name, levelText(entry, effort)) : empty;
      },
      valid() {
        const entry = find(value.key);
        return entry ? !entry.missing && !entry.blocked && (!entry.efforts.length || entry.efforts.includes(value.effort)) : Boolean(empty);
      },
      set disabled(off) {
        trigger.disabled = off;
        if (off) close();
      }
    };
  }

  // One board for every model of the bot and its Agents: the same picker, one unsaved list, one password.
  // Each unit below still has its own file and its own endpoint on the server.
  const microbigName = "microbig-models";
  const modelPath = "/api/agent-reports/models";
  const priceAgentName = "price-agent";
  const priceAgentPath = "/api/prices/agent";
  const stages = ["analysis", "execution"];
  const spares = ["analysis_fallback", "execution_fallback"];
  const modelsDialog = $("models-confirm");
  const modelsPassword = $("models-password");
  const modelUnits = new Map();
  // GĐ2, GĐ3 and the price Agent have endpoints of their own. Their units cannot read the /api/secrets payload.
  const readsSecrets = unit => unit.name !== microbigName && unit.name !== priceAgentName;
  let modelState = null, modelTimer = null, modelRequest = 0, modelPosting = 0;
  let priceAgentState = null, priceAgentTimer = null, priceAgentRequest = 0, priceAgentPosting = 0;
  let priceAgentTrialUntil = 0, priceAgentTrialTimer;
  const priceAgentTrialWait = () => Math.max(0, Math.ceil((priceAgentTrialUntil - Date.now()) / 1000));
  function setPriceAgentTrialWait(seconds) {
    clearTimeout(priceAgentTrialTimer);
    priceAgentTrialUntil = Number.isFinite(seconds) && seconds > 0 ? Date.now() + seconds * 1000 : 0;
    const tick = () => {
      priceAgentUnit.paint();
      if (priceAgentTrialWait()) priceAgentTrialTimer = setTimeout(tick, 1000);
    };
    tick();
  }
  let modelRun = null, modelsPending = null, modelsNotice = null;
  let trialUntil = 0, trialTimer;
  const trialWait = () => Math.max(0, Math.ceil((trialUntil - Date.now()) / 1000));

  function setTrialWait(seconds) {
    clearTimeout(trialTimer);
    trialUntil = Number.isFinite(seconds) && seconds > 0 ? Date.now() + seconds * 1000 : 0;
    const tick = () => {
      stagesUnit.paint();
      if (trialWait()) trialTimer = setTimeout(tick, 1000);
    };
    tick();
  }

  const modelEntries = () => Object.entries(modelState?.options ?? {}).map(([id, efforts]) => modelEntry(id, efforts));

  // "claude:claude-opus-5-6" is a model of another vendor. A name without a vendor is Codex's.
  function modelName(id) {
    const { vendor, name } = modelEntry(id);
    return vendor === "codex" ? name : vendorLabel(vendor) + " · " + name;
  }

  function describeModel(choice) {
    return modelName(choice.model) + " · " + choice.effort;
  }

  /** `read` turns the answer of the server into {saved, ready, …}; `write` turns the choices into what it accepts. */
  function createModelUnit(spec) {
    const { name, prefix = name, title } = spec;
    // A unit that joins another shows its choices and results in that row, but is still saved on its own.
    const host = spec.joins ? modelUnits.get(spec.joins) : null;
    const block = element(host ? "div" : "section", host ? "model-joined" : "model-unit");
    const about = element("div", "model-unit-about");
    const heading = element("h4", null, title);
    const note = element("p", "batch-note", spec.about);
    const warning = element("p", "model-warning");
    const slots = element("div", "model-unit-slots");
    const foot = element("div", "model-unit-foot");
    const result = element("p", "model-result");
    const check = element("button", "action-btn", "Chạy thử");
    const rollback = element("button", "action-btn", spec.back ?? "Quay về lần lưu trước");
    const pickers = {}, was = {};
    let settle = null;
    block.id = "secret-card-" + name;
    block.tabIndex = -1;
    block.hidden = warning.hidden = result.hidden = true;
    heading.id = prefix + "-title";
    note.id = prefix + "-note";
    warning.id = prefix + "-warning";
    result.id = prefix + "-result";
    check.id = prefix + "-check";
    rollback.id = prefix + "-rollback";
    if (!host) block.setAttribute("aria-labelledby", heading.id);
    result.setAttribute("role", "status");
    check.type = rollback.type = "button";
    check.setAttribute("aria-label", "Chạy thử " + title);
    rollback.setAttribute("aria-label", rollback.textContent + " của " + title);
    heading.append(" ", element("span", null, spec.scope));

    const unit = { ...spec, block, ready: false, running: false, saved: null, ref: null, previousRef: null, status: null };
    const group = unit.group = host?.group ?? [];
    group.push(unit);
    const keys = Object.keys(spec.slots);
    const pick = read => Object.fromEntries(keys.map(key => [key, read(key)]));
    const same = (a, b) => a?.key === b?.key && (a?.effort ?? null) === (b?.effort ?? null);

    for (const key of keys) {
      const slot = spec.slots[key];
      const field = element("div", "model-slot");
      pickers[key] = createModelPicker(slot.id, slot.label, { empty: slot.empty, custom: slot.custom,
        entryOf: id => unit.entryOf ? unit.entryOf(id) : modelEntry(id),
        describedBy: host?.noteId ?? note.id, onChange() { show("", ""); modelsNotice = null; paintModels(); } });
      was[key] = element("p", "model-was");
      was[key].hidden = true;
      field.append(pickers[key].root, was[key]);
      (host ? block : slots).append(field);
    }
    if (host) {
      host.about.append(warning);
      host.slotsRow.append(block);
      host.foot.prepend(result);
      host.foot.append(rollback);
    } else {
      about.append(heading, note);
      if (spec.link) {
        const link = element("a", "model-link", spec.link[0]);
        link.href = spec.link[1];
        about.append(link);
      }
      about.append(warning);
      foot.append(result, check, rollback);
      block.append(about, slots, foot);
      $("models-units").append(block);
      Object.assign(unit, { about, foot, slotsRow: slots, noteId: note.id });
    }

    function show(tone, text) {
      showNotice(result, { tone, text: text && group.length > 1 ? spec.short + ": " + text : text });
    }

    function fill(values) {
      for (const key of keys) pickers[key].update(unit.entries(key), values[key], unit.complete?.(values[key].key) ?? true);
    }

    unit.values = () => pick(key => pickers[key].value);
    unit.changes = () => !unit.saved ? [] : keys.filter(key => !same(pickers[key].value, unit.saved[key]))
      .map(key => ({ label: title + " · " + spec.slots[key].label, from: pickers[key].describe(unit.saved[key]), to: pickers[key].describe() }));
    unit.problem = () => !unit.ready ? "Hãy làm mới để kiểm tra cấu hình trước khi lưu."
      : !keys.every(key => pickers[key].valid()) ? "Hãy chọn lại model ở " + title + "." : unit.conflict?.() ?? "";
    unit.describe = key => pickers[key].describe();
    /** The slots a trial is about: those that differ from what is saved, or all of them when none does. */
    unit.tried = () => {
      const changed = keys.filter(key => !same(pickers[key].value, unit.saved[key]));
      return (changed.length ? changed : keys).filter(key => pickers[key].value.key);
    };
    /** Named only when a part of the choices is left out. */
    unit.triedLabel = () => unit.tried().length === keys.filter(key => pickers[key].value.key).length ? ""
      : unit.tried().map(key => spec.slots[key].label + " " + pickers[key].describe()).join(", ");
    unit.show = show;
    unit.close = () => keys.forEach(key => pickers[key].close());
    unit.reset = () => {
      show("", "");
      if (unit.saved) fill(unit.saved);
    };
    /** Another card read new models or names of providers. What is being chosen here stays. */
    unit.refill = () => {
      if (unit.saved) fill(unit.values());
    };

    unit.update = data => {
      const next = data && unit.read(data);
      const before = unit.saved, draft = unit.changes().length ? unit.values() : null;
      block.hidden = false;
      Object.assign(unit, { ready: false, warning: data ? "Chưa đọc được cấu hình." : "" }, next);
      if (next) {
        const kept = draft && keys.every(key => same(before[key], unit.saved[key]));
        const applied = draft && keys.every(key => same(draft[key], unit.saved[key]));
        fill(kept ? draft : unit.saved);
        if (draft && !kept && !applied && !unit.running) show("warning", "Cấu hình vừa đổi ở nơi khác. Hãy chọn lại nếu vẫn muốn đổi.");
      }
      unit.paint();
    };

    unit.paint = () => {
      const blocked = Boolean(modelsBlocked());
      const chosen = unit.values();
      if (!host) block.toggleAttribute("data-changed", group.some(one => one.changes().length));
      setStatus(warning, unit.warning ?? "");
      const waiting = modelRun && modelRun.units.indexOf(unit) >= modelRun.at;
      for (const key of keys) {
        const off = unit.off?.(key) ?? "";
        pickers[key].disabled = !unit.ready || unit.running || waiting || Boolean(off);
        setStatus(was[key], off || (unit.saved && unit.ready && !same(chosen[key], unit.saved[key])
          ? "Đang dùng: " + (pickers[key].describe(unit.saved[key]) || "chưa rõ") : ""));
      }
      check.disabled = !unit.ready || blocked || group.some(one => one.saved && (!one.ready || one.problem())) || group.every(one => one.idle?.());
      unit.painted?.(blocked);
      rollback.hidden = !unit.previousRef;
      rollback.disabled = !unit.ready || blocked;
    };

    unit.showProgress = (message, accepted) => {
      unit.running = true;
      show("busy", message);
      if (accepted) closeModelsDialog();
      paintModels();
    };

    /** Every way a request can end comes through here. */
    unit.showResult = (tone, message, action, code = "") => {
      unit.running = false;
      show(tone, message);
      settle?.({ ok: tone === "success", code, message });
      settle = null;
      paintModels();
    };
    unit.wait = send => new Promise(resolve => { settle = resolve; send(); });

    check.addEventListener("click", () => {
      const usable = group.filter(one => one.ready && !one.idle?.()), changed = usable.filter(one => one.changes().length);
      openModelsDialog("check", changed.length ? changed : usable);
    });
    rollback.addEventListener("click", () => openModelsDialog("rollback", [unit]));
    modelUnits.set(name, unit);
    return unit;
  }

  function modelsBlocked() {
    const job = secretsData?.active_job;
    if (modelRun) return "Đang xử lý…";
    if (secretEditor) return "Form thay key đang mở ở Key & Secrets. Đóng form đó để lưu model.";
    return secretPendingId || secretSubmission || openingSecretEditor || (job && job.id !== secretLastDoneId)
      ? "Đang có thao tác khác chạy. Đợi xong rồi lưu." : "";
  }

  function paintModels() {
    for (const unit of modelUnits.values()) unit.paint();
    const changed = [...modelUnits.values()].filter(unit => unit.changes().length);
    const count = changed.reduce((sum, unit) => sum + unit.changes().length, 0);
    const problem = changed.map(unit => unit.problem()).find(Boolean) || modelsBlocked();
    const bar = $("models-bar");
    const { action, at, units } = modelRun ?? {};
    bar.hidden = !modelRun && !count && !modelsNotice;
    bar.dataset.tone = modelRun ? "" : modelsNotice?.tone ?? (problem ? "need" : "");
    setText($("models-bar-text"), modelRun ? (action === "check" ? "Đang chạy thử " : action === "rollback" ? "Đang quay về · " : [microbigName, priceAgentName].includes(units[at].name) ? "Đang lưu " : "Đang chạy thử trước khi lưu ")
        + (units.length > 1 ? at + 1 + "/" + units.length + " · " : "") + units[at].title + "…"
      : modelsNotice?.text ?? join(count + " thay đổi chưa lưu trong " + changed.length + " nhóm", problem));
    $("models-discard").hidden = $("models-save").hidden = Boolean(modelRun) || !count;
    $("models-save").disabled = Boolean(problem);
  }

  // A refresh may change a revision or the effective choice while a previous group is saving.
  function modelSnapshot(unit) {
    const values = unit.values();
    return JSON.stringify([values, unit.saved, unit.write(values), unit.ref, unit.previousRef,
      unit.previousTarget, unit.status?.default_effort, unit.status?.updated_at,
      unit.name === microbigName && [modelState?.revision, modelState?.catalog, modelState?.shared],
      unit.name === priceAgentName && [priceAgentState?.revision, priceAgentState?.catalog]]);
  }

  function openModelsDialog(action, units) {
    if (!units.length || modelsBlocked() || modelsDialog.open) return;
    const saving = action === "set", own = units.some(unit => unit.name === microbigName || unit.name === priceAgentName);
    const trial = action === "check", passwordRequired = !trial || own;
    modelsPending = { action, units, passwordRequired, confirmed: new Map(units.map(unit => [unit, modelSnapshot(unit)])) };
    const title = units.length > 1 ? units.length + " nhóm model" : units[0].title;
    setText($("models-confirm-title"), saving ? "Lưu thay đổi model" : trial ? "Chạy thử " + title : "Quay về lần lưu trước");
    const changes = units.flatMap(unit => {
      if (saving) return [...unit.changes(), ...(unit.extra?.() ?? [])];
      if (!trial) return [{ label: unit.title, to: unit.previousLabel || "Cặp model của lần lưu trước" }];
      const tried = unit.tried();
      const keys = tried.length ? tried : Object.keys(unit.slots).filter(key => unit.values()[key].key);
      return keys.map(key => ({ label: unit.title + " · " + unit.slots[key].label, to: unit.describe(key) }));
    });
    $("models-confirm-list").replaceChildren(...changes.map(({ label, from, to }) => {
      const row = element("li");
      const line = element("p");
      row.append(element("strong", null, label), line);
      if (from) line.append(element("span", null, from), " → ");
      line.append(element("b", null, to));
      return row;
    }));
    const before = units.some(unit => unit.name !== microbigName && unit.name !== priceAgentName);
    const after = own && (stagesUnit.changes().length && stagesUnit.tried().length || priceAgentUnit.changes().length && priceAgentUnit.tried().length);
    setText($("models-confirm-note"), action === "rollback" ? "Quay về ngay, không chạy thử lại." + (units[0].restoreNote?.() ?? "")
      : trial ? "Chạy thử dùng dữ liệu mẫu và có thể tốn hạn mức. Cấu hình đang dùng giữ nguyên."
        + (passwordRequired ? "" : " Lần thử này không cần nhập lại mật khẩu.")
      : (before ? "GĐ1 chạy thử trước khi lưu. Nếu thử không đạt, nhóm đó giữ cấu hình cũ. " : "")
        + (after ? "GĐ2 và GĐ3 lưu trước, sau đó chạy thử model vừa chọn. Nếu thử không đạt, lựa chọn mới vẫn có hiệu lực. "
          : own ? "GĐ2 và GĐ3 không có model mới cần chạy thử. " : "")
        + (before || after ? "Chạy thử có thể tốn hạn mức." : ""));
    setText($("models-confirm-ok"), saving ? "Lưu thay đổi" : trial ? "Chạy thử" : "Quay về");
    $("models-password-label").hidden = modelsPassword.hidden = $("models-password-note").hidden = !passwordRequired;
    modelsPassword.value = "";
    modelsSending(false);
    modelsDialog.showModal();
    (passwordRequired ? modelsPassword : $("models-confirm-ok")).focus();
  }

  function modelsSending(sending, error = "") {
    $("models-confirm-ok").disabled = sending;
    modelsPassword.disabled = sending || !modelsPending?.passwordRequired;
    setText($("models-confirm-cancel"), sending ? "Đóng" : "Hủy");
    setStatus($("models-confirm-error"), error);
    modelsPassword.toggleAttribute("aria-invalid", Boolean(error));
  }

  function closeModelsDialog() {
    modelsPassword.value = "";
    modelsPending = null;
    if (!modelsDialog.open) return;
    modelsDialog.close();
    if (view === "secrets") $("models-bar").focus({ preventScroll: true });
  }

  /** Changes go one after another, as the server takes one at a time. One that fails keeps its choice on the board. */
  async function runModels(action, units, password, confirmed) {
    if (modelsBlocked()) return;
    const run = modelRun = { action, units, at: 0, password };
    const verb = { set: "lưu", check: "chạy thử", rollback: "quay về" }[action];
    const stop = ["reauth_failed", "locked", "rate_limited", "csrf", "unknown", "helper_unavailable", "write_not_ready", "left"];
    let done = 0, last = null, unconfirmed = 0;
    modelsNotice = null;
    for (; run.at < units.length; run.at++) {
      const unit = units[run.at];
      if (!unit.ready || (action !== "rollback" && unit.problem()) || confirmed.get(unit) !== modelSnapshot(unit)) {
        unit.show("warning", "Chưa gửi. Cấu hình hoặc lựa chọn đã thay đổi. Hãy kiểm tra rồi xác nhận lại.");
        last = { ok: false, code: "changed" };
        continue;
      }
      unit.running = true;
      paintModels();
      last = await unit.send(unit, action, run.password, unit.previousRef);
      if (modelRun !== run) return;
      unit.running = false;
      if (last.ok) done++;
      else if (stop.includes(last.code)) {
        if (last.code === "unknown") unconfirmed++;
        for (const skipped of units.slice(run.at + 1)) skipped.show("warning", "Chưa gửi vì nhóm trước chưa hoàn tất. Hãy kiểm tra rồi thử lại.");
        break;
      }
    }
    run.password = "";
    modelRun = null;
    if (modelsDialog.open && run.at === 0 && !last.ok && ["reauth_failed", "locked"].includes(last.code)) {
      modelsSending(false, last.message);
      modelsPassword.value = "";
      modelsPassword.focus();
    } else {
      closeModelsDialog();
      const left = units.length - done;
      const skipped = Math.max(0, units.length - run.at - 1);
      const failed = left - skipped - unconfirmed;
      const summary = [
        done && "Đã " + verb + " " + done + " nhóm.",
        failed && failed + " nhóm chưa " + verb + " được.",
        unconfirmed && unconfirmed + " nhóm chưa rõ kết quả.",
        skipped && skipped + " nhóm chưa gửi."
      ].filter(Boolean).join(" ");
      modelsNotice = { tone: left ? "danger" : last.warning ? "need" : "ok", text: left ? summary + " Xem lý do ở từng nhóm."
        : "Đã " + verb + " xong " + units.map(unit => unit.title).join(", ") + "." + (last.warning ? " " + last.warning : "") };
      if (action === "check" && !skipped) modelsNotice = null;
      const notice = modelsNotice;
      if (!left) setTimeout(() => { if (modelsNotice === notice) { modelsNotice = null; paintModels(); } }, 8000);
    }
    paintModels();
  }

  /** The three units of the bot go through the key service, which answers with a job. */
  async function sendSecretModel(unit, action, password, previousRef) {
    const { name } = unit;
    const restore = action === "rollback", repro = name === codexModelName;
    const ref = restore ? previousRef : unit.ref;
    const target = !restore ? unit.write(unit.values()) : repro ? unit.previousTarget : ref;
    const defaultEffort = unit.status.default_effort;
    const tried = restore ? "" : unit.triedLabel();
    let body = JSON.stringify({ ...(action === "check" ? {} : { confirm_password: password }),
      ...(restore ? { prev_ref: ref } : { value: target, ...(repro ? {} : { model_ref: ref }) }) });
    const attempt = secretSubmission = secretId();
    const digest = repro ? null : restore ? ref : await workflowTargetDigest(target);
    if (secretSubmission !== attempt) return { ok: false, code: "left" };
    secretSubmission = null;
    const retry = codexModelChange;
    const sameChange = retry?.id === secretRetryId && (retry.name ?? codexModelName) === name && retry.action === action
      && (repro ? retry.target === target && (restore ? retry.previousRef === ref : retry.defaultEffort === defaultEffort)
        : retry.ref === ref && (retry.target === target || (digest !== null && retry.digest === digest)));
    const id = sameChange ? retry.id : attempt;
    codexModelChange = repro ? { id, action, target, previousRef: unit.previousRef, defaultEffort, tried } : { id, name, action, target, digest, ref, tried };
    return unit.wait(() => { void sendSecretChange(name, action, id, body); body = null; });
  }

  // Microbig has a separate settings file. Never submit its choices to the shared secrets helper.
  async function postMicrobig(action, password, selected, only) {
    const seq = modelPosting = ++modelRequest;
    clearTimeout(modelTimer);
    try {
      const response = await request(modelPath, { method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": modelState.csrf_token },
        body: JSON.stringify({ action, selected, ...(only ? { only } : {}), revision: modelState.revision, catalog: modelState.catalog, confirm_password: password }) });
      if (!response || seq !== modelRequest) return { ok: false, code: "left" };
      const reply = await response.json();
      if (seq !== modelRequest) return { ok: false, code: "left" };
      if (response.ok && reply.accepted) return { ok: true };
      if (reply.error === "check_cooldown") return { ok: false, code: reply.error, retryAfter: reply.retry_after,
        message: "Hai lượt chạy thử phải cách nhau ít nhất 30 giây." };
      if (reply.error === "check_running") return { ok: false, code: reply.error,
        message: "Một lượt chạy thử khác chưa xong. Hãy đợi kết quả trước khi thử lại." };
      const retry = Number.isFinite(reply.retry_after) ? " Thử lại sau " + time(Date.now() / 1000 + reply.retry_after) + "." : "";
      return response.status === 409 ? { ok: false, code: "changed", message: "Cấu hình đã thay đổi. Hãy xem lại lựa chọn trước khi gửi." }
        : { ok: false, code: reply.error ?? "", message: reply.error === "locked" ? codexModelErrors.locked + retry
          : response.status === 401 ? secretErrors.reauth_failed
          : response.status === 429 ? "Quá nhiều yêu cầu. Thử lại sau ít phút." : "Máy chủ chưa nhận lựa chọn này. Hãy tải lại rồi thử lại." };
    } catch {
      return { ok: false, code: "unknown", message: "Chưa xác nhận được kết quả. Hãy xem lại lựa chọn đang dùng trước khi thử tiếp." };
    } finally {
      if (seq === modelPosting) modelPosting = 0;
    }
  }

  async function sendMicrobig(unit, action, password, previousRef) {
    const run = modelRun;
    if (action === "rollback" && previousRef !== modelState?.revision) {
      const message = "Cấu hình đã thay đổi. Hãy xem lại lần lưu trước rồi xác nhận lại.";
      unit.show("danger", message);
      return { ok: false, code: "changed", message };
    }
    const selected = action === "rollback" ? modelState.previous : unit.write(unit.values());
    const tried = unit.changes().length ? unit.tried() : null;
    unit.show("busy", action === "check" ? "Đang gửi yêu cầu chạy thử…" : "Đang lưu…");
    const outcome = await postMicrobig({ set: "save", rollback: "restore", check: "check" }[action], password, selected, action === "check" && tried?.length ? tried : null);
    if (outcome.code === "left") return outcome;
    if (!outcome.ok) {
      await loadMicrobigModels();
      if (run !== modelRun) return { ok: false, code: "left" };
      if (outcome.retryAfter) setTrialWait(outcome.retryAfter);
      unit.show("danger", outcome.message);
      return outcome;
    }
    closeModelsDialog();
    unit.savedCheckAt = null;
    unit.show("busy", action === "check" ? "Đã gửi yêu cầu chạy thử." : action === "rollback" ? "Đã khôi phục." : "Đã lưu.");
    await loadMicrobigModels();
    if (run !== modelRun) return { ok: false, code: "left" };
    if (action === "check") return outcome;
    if (action === "rollback" || !tried?.length) {
      unit.show("success", action === "rollback" ? "Đã khôi phục, không chạy thử lại." : "Đã lưu. Không có model mới cần chạy thử.");
      return outcome;
    }
    // Only try the selection that was just saved, with the new revision from a successful read.
    if (!unit.ready || !Object.entries(selected).every(([key, choice]) =>
      modelState?.selected[key]?.model === choice?.model && modelState?.selected[key]?.effort === choice?.effort)) {
      outcome.warning = "Chưa xác nhận lại được lựa chọn vừa lưu nên chưa chạy thử.";
      unit.show("warning", "Đã lưu. " + outcome.warning);
      return outcome;
    }
    unit.show("busy", "Đã lưu. Đang gửi yêu cầu chạy thử…");
    const trial = await postMicrobig("check", password, selected, tried);
    if (trial.code === "left") return trial;
    await loadMicrobigModels();
    if (run !== modelRun) return { ok: false, code: "left" };
    if (trial.retryAfter) setTrialWait(trial.retryAfter);
    if (!trial.ok || !unit.ready || !modelState?.check) {
      outcome.warning = trial.ok ? "Chưa đọc được kết quả chạy thử." : "Chưa chạy thử được. " + trial.message;
      unit.show("warning", "Đã lưu. " + outcome.warning);
    } else {
      unit.savedCheckAt = modelState.check.at;
      unit.show(...microbigCheck(modelState.check));
      if (modelState.check.state !== "ok") outcome.warning = "Xem kết quả chạy thử trong nhóm.";
    }
    return outcome;
  }

  function microbigCheck(check) {
    const states = { pending: "Đang chờ Agent rảnh để chạy thử", running: "Đang chạy thử", ok: "Chạy thử thành công",
      failed: "Chạy thử chưa thành công. Vui lòng thử lại sau", expired: "Kết quả chạy thử đã hết hạn" };
    const problems = { quota: "tài khoản đang hết hạn mức", login: "đăng nhập hoặc khóa không được nhận, hãy kết nối lại",
      timeout: "chưa làm xong trong thời gian chạy thử", result: "trả lời được nhưng chưa chạy được lệnh",
      picture: "chạy được lệnh nhưng chưa chụp được ảnh trang web" };
    const problem = problems[check.problem];
    const tone = { ok: "success", failed: "danger", expired: "warning" }[check.state] ?? "busy";
    const tried = check.only ? check.only.map(key => stagesUnit.slots[key].label + " " + describeModel(check.selected[key])).join(", ") : describeStages(check.selected);
    // Without quota the trial goes on with the others, so this problem alone means that they work.
    const rest = check.problem === "quota" && new Set((check.only ?? Object.keys(check.selected)).map(key => check.selected[key]).filter(Boolean).map(choice => choice.model)).size > 1
      ? ". Model còn lại chạy được" : "";
    const message = problem ? "Chạy thử chưa thành công: " + (check.model ? modelName(check.model) + " " : "") + problem + rest + "."
      : states[check.state] + (tried === describeStages(modelState.selected) ? "." : " · " + tried + ".");
    return [tone, (stagesUnit.savedCheckAt === check.at ? "Đã lưu. " : "") + message];
  }

  function describeStages(pair) {
    return stages.map((key, index) => ["Phân tích ", "Sửa lỗi "][index] + describeModel(pair[key])
      + (pair[spares[index]] ? ", dự phòng " + describeModel(pair[spares[index]]) : "")).join(" · ");
  }

  function describePriceAgent(pair) {
    return "Chính " + describeModel(pair.primary) + (pair.fallback ? ", dự phòng " + describeModel(pair.fallback) : "");
  }

  function priceAgentCheckText(check) {
    const states = { pending: "Đang chờ Agent rảnh để chạy thử", running: "Đang chạy thử", ok: "Chạy thử thành công",
      failed: "Chạy thử chưa thành công. Vui lòng thử lại sau", expired: "Kết quả chạy thử đã hết hạn" };
    const problems = { quota: "tài khoản đang hết hạn mức", login: "đăng nhập hoặc khóa không được nhận, hãy kết nối lại",
      timeout: "chưa làm xong trong thời gian chạy thử", result: "trả lời được nhưng chưa chạy được lệnh",
      picture: "chạy được lệnh nhưng chưa chụp được ảnh trang web" };
    const problem = problems[check.problem];
    const tone = { ok: "success", failed: "danger", expired: "warning" }[check.state] ?? "busy";
    const tried = check.only ? check.only.map(key => priceAgentUnit.slots[key].label + " " + describeModel(check.selected[key])).join(", ") : describePriceAgent(check.selected);
    const message = problem ? "Chạy thử chưa thành công: " + (check.model ? modelName(check.model) + " " : "") + problem + "."
      : states[check.state] + (tried === describePriceAgent(priceAgentState.selected) ? "." : " · " + tried + ".");
    return [tone, (priceAgentUnit.savedCheckAt === check.at ? "Đã lưu. " : "") + message];
  }

  async function postPriceAgent(action, password, selected, only) {
    const seq = priceAgentPosting = ++priceAgentRequest;
    clearTimeout(priceAgentTimer);
    try {
      const response = await request(priceAgentPath, { method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": priceAgentState.csrf_token },
        body: JSON.stringify({ action, selected, ...(only ? { only } : {}), revision: priceAgentState.revision, catalog: priceAgentState.catalog, confirm_password: password }) });
      if (!response || seq !== priceAgentRequest) return { ok: false, code: "left" };
      const reply = await response.json();
      if (seq !== priceAgentRequest) return { ok: false, code: "left" };
      if (response.ok && reply.accepted) return { ok: true };
      if (reply.error === "check_cooldown") return { ok: false, code: reply.error, retryAfter: reply.retry_after,
        message: "Hai lượt chạy thử phải cách nhau ít nhất 30 giây." };
      if (reply.error === "check_running") return { ok: false, code: reply.error,
        message: "Một lượt chạy thử khác chưa xong. Hãy đợi kết quả trước khi thử lại." };
      const retry = Number.isFinite(reply.retry_after) ? " Thử lại sau " + time(Date.now() / 1000 + reply.retry_after) + "." : "";
      return response.status === 409 ? { ok: false, code: "changed", message: "Cấu hình đã thay đổi. Hãy xem lại lựa chọn trước khi gửi." }
        : { ok: false, code: reply.error ?? "", message: reply.error === "locked" ? codexModelErrors.locked + retry
          : response.status === 401 ? secretErrors.reauth_failed
          : response.status === 429 ? "Quá nhiều yêu cầu. Thử lại sau ít phút." : "Máy chủ chưa nhận lựa chọn này. Hãy tải lại rồi thử lại." };
    } catch {
      return { ok: false, code: "unknown", message: "Chưa xác nhận được kết quả. Hãy xem lại lựa chọn đang dùng trước khi thử tiếp." };
    } finally {
      if (seq === priceAgentPosting) priceAgentPosting = 0;
    }
  }

  async function sendPriceAgent(unit, action, password, previousRef) {
    const run = modelRun;
    if (action === "rollback" && previousRef !== priceAgentState?.revision) {
      const message = "Cấu hình đã thay đổi. Hãy xem lại lần lưu trước rồi xác nhận lại.";
      unit.show("danger", message);
      return { ok: false, code: "changed", message };
    }
    const selected = action === "rollback" ? priceAgentState.previous : unit.write(unit.values());
    const tried = unit.changes().length ? unit.tried() : null;
    unit.show("busy", action === "check" ? "Đang gửi yêu cầu chạy thử…" : "Đang lưu…");
    const outcome = await postPriceAgent({ set: "save", rollback: "restore", check: "check" }[action], password, selected, action === "check" && tried?.length ? tried : null);
    if (outcome.code === "left") return outcome;
    if (!outcome.ok) {
      await loadPriceAgent();
      if (run !== modelRun) return { ok: false, code: "left" };
      if (outcome.retryAfter) setPriceAgentTrialWait(outcome.retryAfter);
      unit.show("danger", outcome.message);
      return outcome;
    }
    closeModelsDialog();
    unit.savedCheckAt = null;
    unit.show("busy", action === "check" ? "Đã gửi yêu cầu chạy thử." : action === "rollback" ? "Đã khôi phục." : "Đã lưu.");
    await loadPriceAgent();
    if (run !== modelRun) return { ok: false, code: "left" };
    if (prices) void loadPrices(prices.month);
    if (action === "check") return outcome;
    if (action === "rollback" || !tried?.length) {
      unit.show("success", action === "rollback" ? "Đã khôi phục, không chạy thử lại." : "Đã lưu.");
      return outcome;
    }
    unit.show("busy", "Đã lưu. Đang gửi yêu cầu chạy thử…");
    const trial = await postPriceAgent("check", password, selected, tried);
    if (trial.code === "left") return trial;
    await loadPriceAgent();
    if (run !== modelRun) return { ok: false, code: "left" };
    if (trial.retryAfter) setPriceAgentTrialWait(trial.retryAfter);
    if (!trial.ok || !unit.ready || !priceAgentState?.check) {
      outcome.warning = trial.ok ? "Chưa đọc được kết quả chạy thử." : "Chưa chạy thử được. " + trial.message;
      unit.show("warning", "Đã lưu. " + outcome.warning);
    } else {
      unit.savedCheckAt = priceAgentState.check.at;
      unit.show(...priceAgentCheckText(priceAgentState.check));
      if (priceAgentState.check.state !== "ok") outcome.warning = "Xem kết quả chạy thử trong nhóm.";
    }
    return outcome;
  }

  async function loadPriceAgent() {
    if (priceAgentPosting === priceAgentRequest && priceAgentPosting) return;
    const seq = ++priceAgentRequest;
    clearTimeout(priceAgentTimer);
    const fresh = () => seq === priceAgentRequest && active && view === "secrets";
    const unit = modelUnits.get(priceAgentName);
    let wait = 30000;
    try {
      const response = await request(priceAgentPath, { signal: AbortSignal.timeout(8000) });
      if (!response || !fresh()) return;
      if (response.status === 403 || response.status === 404) {
        priceAgentState = null;
        unit.ready = false;
        unit.block.hidden = true;
        paintModels();
        return;
      }
      const data = await response.json();
      if (!fresh() || !response.ok || !data?.configured) {
        priceAgentState = null;
        unit.ready = false;
        unit.block.hidden = !unit.changes().length;
        paintModels();
        return;
      }
      const changedCheck = priceAgentState?.check?.at !== data.check?.at || priceAgentState?.check?.state !== data.check?.state;
      priceAgentState = data;
      unit.update(data);
      setPriceAgentTrialWait(data.check?.retry_after);
      if (data.check && (changedCheck || unit.running)) unit.show(...priceAgentCheckText(data.check));
      else if (changedCheck && !unit.running) unit.show("", "");
      if (["pending", "running"].includes(data.check?.state)) wait = 3000;
    } catch {
      return;
    }
    if (fresh()) priceAgentTimer = setTimeout(loadPriceAgent, wait);
  }

  /** The models of the connected providers are also offered by the units of the bot. */
  function refillVendors() {
    for (const unit of modelUnits.values()) if (unit.name !== microbigName) unit.refill();
  }

  async function loadMicrobigModels() {
    if (modelPosting === modelRequest && modelPosting) return;
    const seq = ++modelRequest;
    clearTimeout(modelTimer);
    const fresh = () => seq === modelRequest && active && view === "secrets";
    const unit = modelUnits.get(microbigName);
    let wait = 30000;
    try {
      const response = await request(modelPath, { signal: AbortSignal.timeout(8000) });
      if (!response || !fresh()) return;
      const data = await response.json();
      if (!fresh()) return;
      if (!response.ok) throw readFailure(response);
      markRead("models");
      setStatus($("models-unavailable"), data.configured ? "" : "Chưa cấu hình dịch vụ model GĐ2 và GĐ3.");
      if (!data.configured) {
        modelState = null;
        unit.ready = false;
        unit.block.hidden = !unit.changes().length;
        unit.warning = "Chưa cấu hình nhóm này. Lựa chọn chưa lưu vẫn được giữ.";
        paintModels();
        refillVendors();
        return;
      }
      if (resourceTab !== "projects" && !settingsProject("legacy") && (data.previous || !data.shared)) {
        const catalogue = await readSettingsCatalogue(AbortSignal.timeout(4000));
        if (!fresh()) return;
        settingsCatalogue = catalogue;
      }
      const changedCheck = modelState?.check?.at !== data.check?.at || modelState?.check?.state !== data.check?.state;
      modelState = data;
      unit.update(data);
      focusOverviewTarget();
      setTrialWait(data.check?.retry_after);
      if (data.check && (changedCheck || unit.running)) unit.show(...microbigCheck(data.check));
      else if (changedCheck && !unit.running) unit.show("", "");
      refillVendors();
      wait = ["pending", "running"].includes(data.check?.state) ? 5000 : 60000;
    } catch (error) {
      if (!fresh()) return;
      markRead("models", false, error.reason);
      setStatus($("models-unavailable"), "");
      unit.update(null);
    }
    paintModels();
    modelTimer = setTimeout(loadMicrobigModels, wait);
  }

  /** The unsaved choices stay while the Owner looks at another page. The password never does. */
  function leaveModels() {
    modelRequest++;
    priceAgentRequest++;
    clearTimeout(trialTimer);
    clearTimeout(priceAgentTrialTimer);
    trialUntil = priceAgentTrialUntil = 0;
    clearTimeout(modelTimer);
    clearTimeout(priceAgentTimer);
    if (modelRun) modelRun.password = "";
    modelRun = modelsNotice = null;
    closeModelsDialog();
    for (const unit of modelUnits.values()) {
      unit.close();
      if (!secretPendingId) unit.running = false;
    }
  }

  function forgetModels() {
    leaveModels();
    modelState = priceAgentState = null;
    setStatus($("models-unavailable"), "");
    for (const unit of modelUnits.values()) {
      Object.assign(unit, { saved: null, ready: false, running: false, ref: null, previousRef: null, status: null });
      unit.show("", "");
      unit.block.hidden = true;
    }
    paintModels();
  }

  const isConnected = vendor => modelEntries().some(entry => entry.vendor === vendor);
  const vendorsRead = key => Boolean(modelState) || !key.includes(":");
  const connectionVendors = { app_server: "codex", deepseek: "deepseek", router: "router" };
  const defaultLevel = "Mặc định";

  /** A model of the Assistant: "app_server gpt-6.3-astra", or "vendor claude:claude-opus-5-6". */
  function assistantEntry(connection, model, efforts) {
    if (connection === "vendor") return { ...modelEntry(model, efforts ?? null), key: "vendor " + model };
    return { key: connection + " " + model, vendor: connectionVendors[connection], name: model, base: defaultLevel,
      efforts: efforts?.length ? ["", ...efforts] : [] };
  }

  const flashModel = "deepseek-flash";

  /** All Codex models share one quota, so one of them cannot help when another has none left. */
  function codexTwice() {
    const { primary } = modelUnits.get("assistant-models").values(), limits = modelUnits.get(limitName).values();
    return primary.key.startsWith("app_server ") && Object.values(limits).some(({ key }) => key && key !== flashModel && !key.includes(":"))
      ? "Model đọc tin đang là Codex, nên dự phòng cần model của hãng khác." : "";
  }

  // Every picker below offers the same pool: Codex and all connected providers, as the server lists them.
  // The bot's own DeepSeek key is offered as a connection of its own only until DeepSeek is connected too.
  createModelUnit({
    name: "assistant-models", title: "Đọc tin và viết ticket", scope: "GĐ1", short: "Model chính", back: "Quay về model chính cũ", send: sendSecretModel,
    about: "Nội dung tin và ảnh được gửi tới hãng bạn chọn. Model chính hết hạn mức thì chuyển sang dự phòng, tin có ảnh gửi tối đa 4 ảnh. Dự phòng không trả lời được thì chờ model chính.",
    slots: { primary: { id: "assistant-models-primary", label: "Model chính", custom: text => assistantCustom(text, ["app_server"]) } },
    complete: vendorsRead,
    conflict: codexTwice,
    entryOf(key) {
      const [connection, model] = key.split(" ");
      return assistantEntry(connection, model, this.catalog?.[connection]?.efforts);
    },
    entries(key) {
      const kept = this.saved[key].key;
      const bot = Object.entries(this.catalog ?? {}).flatMap(([connection, { models, efforts }]) =>
        models.map(model => assistantEntry(connection, model, efforts)))
        .filter(entry => entry.vendor === "codex" || entry.key === kept);
      const pool = modelEntries().map(entry => assistantEntry(entry.vendor === "codex" ? "app_server" : "vendor", entry.key, entry.efforts));
      return [...bot, ...pool.filter(entry => !bot.some(({ key: id }) => id === entry.key))];
    },
    read(payload) {
      const status = payload.workflow_models?.[this.name];
      if (!status) return null;
      const value = choice => !choice ? { key: "", effort: null } : { key: choice.connection + " " + choice.model,
        effort: status.connections?.[choice.connection]?.efforts.length ? choice.effort ?? "" : choice.effort };
      const live = status.effective_app_server;
      return { status, catalog: status.connections, ready: payload.helper.write_ready, ref: status.ref,
        previousRef: payload.previous?.[this.name]?.ref ?? null, saved: { primary: value(status.pair.primary) },
        warning: !payload.helper.write_ready ? codexModelErrors.write_not_ready
          : live && JSON.stringify(live) !== JSON.stringify(status.pair.primary)
            ? "Assistant vẫn đang dùng " + join(modelName(live.model), live.effort) + ". Hãy chọn lại model chính để đổi." : "" };
    },
    write({ primary }) {
      const [connection, model] = primary.key.split(" ");
      // The second model saved here belongs to GĐ2. It is kept as it was until GĐ2 has models of its own for every project.
      const old = modelState?.shared ? null : this.status.pair.fallback;
      return JSON.stringify({ primary: { connection, model, effort: primary.effort || null },
        fallback: old?.connection === connection && old.model === model ? null : old });
    }
  });

  function assistantCustom(text, connections) {
    if (!codexModelIdPattern.test(text) || text.includes(":") || [".", ".."].includes(text)) return [];
    return connections.map(name => assistantEntry(name, text, modelUnits.get("assistant-models").catalog?.[name]?.efforts));
  }

  const ownFlash = { primary: "DeepSeek Flash", fallback: "DeepSeek Flash Vision" };
  createModelUnit({
    name: limitName, title: "Dự phòng khi đọc tin", joins: "assistant-models", short: "Dự phòng", back: "Quay về dự phòng cũ", send: sendSecretModel,
    slots: {
      primary: { id: limitName + "-primary", label: "Dự phòng cho tin chỉ có chữ", empty: "Chờ model chính" },
      fallback: { id: limitName + "-fallback", label: "Dự phòng cho tin có ảnh", empty: "Chờ model chính" }
    },
    complete: () => Boolean(modelState),
    conflict: codexTwice,
    entryOf: key => modelEntry(key, null),
    entries(key) {
      const allowed = this.status.allowed[key];
      const flash = allowed.includes("deepseek") && (!isConnected("deepseek") || this.saved[key].key === flashModel);
      const pool = modelEntries().filter(entry => allowed.includes(entry.vendor === "codex" ? "app_server" : "vendor"))
        .map(entry => key === "fallback" && entry.vision === false
          ? { ...entry, blocked: true, desc: "Chỉ văn bản · Không dùng cho tin có ảnh" } : entry);
      return [...(flash ? [{ key: flashModel, vendor: "deepseek", name: ownFlash[key], note: "DeepSeek · khóa của bot",
        desc: "Đọc ảnh · Nhanh, tiết kiệm, tác vụ agent dài hạn", vision: true, efforts: [] }] : []),
        ...pool];
    },
    off(key) { return this.status && !this.status.allowed[key].length ? "Cấu hình máy chủ chưa cho phép gửi nội dung này ra ngoài." : ""; },
    idle() { return Object.values(this.values()).every(value => !value.key); },
    read(payload) {
      const status = payload.workflow_models?.[this.name];
      const value = choice => ({ key: choice?.model ?? "", effort: choice?.effort ?? null });
      return status && { status, ready: payload.helper.write_ready, ref: status.ref, previousRef: payload.previous?.[this.name]?.ref ?? null,
        saved: { primary: value(status.pair.primary), fallback: value(status.pair.fallback) },
        warning: payload.helper.write_ready ? "" : codexModelErrors.write_not_ready };
    },
    write: values => JSON.stringify(Object.fromEntries(Object.entries(values).map(([key, { key: model, effort }]) =>
      [key, model ? { connection: model.includes(":") ? "vendor" : model === flashModel ? "deepseek" : "app_server", model, effort } : null])))
  });

  createModelUnit({
    name: codexModelName, title: "Tìm bước tái hiện lỗi", scope: "GĐ1 · Code Repro", send: sendSecretModel,
    about: "Nội dung ticket, ảnh và đoạn mã liên quan được gửi tới hãng bạn chọn. Mỗi lượt của Codex dừng ở 55 giây. Dự phòng khác hãng chạy cả khi model chính hết hạn mức.",
    slots: {
      primary: { id: codexModelName + "-primary", label: "Model chính", custom: text => reproCustom(text) },
      fallback: { id: codexModelName + "-fallback", label: "Dự phòng", empty: "Không có dự phòng", custom: text => reproCustom(text) }
    },
    complete: vendorsRead,
    entryOf(key) {
      if (key.includes(":")) return modelEntry(key, null);
      const level = this.status?.default_effort;
      return { key, vendor: "codex", name: key, efforts: ["", ...(this.status?.efforts ?? [])], base: defaultLevel + (level ? " (" + level + ")" : "") };
    },
    entries() {
      const { allowed, custom_supported: open } = this.status;
      return [...allowed.map(id => this.entryOf(id)), ...modelEntries().filter(entry => entry.vendor !== "codex" || open && !allowed.includes(entry.key))
        .map(entry => entry.vendor === "codex" ? this.entryOf(entry.key) : entry)];
    },
    off(key) { return key === "fallback" && this.status && !Object.hasOwn(this.status, "fallback_model") ? "Dịch vụ ghi key bản này chưa hỗ trợ dự phòng." : ""; },
    conflict() {
      const { primary, fallback } = this.values();
      return fallback.key && fallback.key === primary.key ? "Tìm bước tái hiện lỗi: dự phòng phải khác model chính." : "";
    },
    read(payload) {
      const status = payload.codex_model;
      if (!status) return null;
      const lost = ["not_allowed", "effort_not_allowed", "bad_format", "unreadable"].includes(status.selected_state);
      const router = status.transport === "router", source = codexEffortSource(status);
      const previous = payload.previous?.[codexModelName];
      const outside = id => Boolean(id?.includes(":"));
      const allowed = status.previous && (status.previous_custom || outside(status.previous) || status.allowed.includes(status.previous))
        && ![[status.previous, status.previous_effort], [status.previous_fallback_model, status.previous_fallback_effort]]
          .some(([id, level]) => level && !outside(id) && !status.efforts?.includes(level));
      this.status = status;
      const target = codexChoice(status.previous, status.previous_effort, status.previous_fallback_model, status.previous_fallback_effort);
      return { status, ready: !router && source !== null && payload.helper.write_ready, ref: null,
        previousRef: previous?.available && allowed ? previous.ref : null, previousTarget: target,
        previousLabel: codexTargetLabel(target, status.default_effort),
        saved: { primary: lost || !status.effective ? { key: "", effort: null } : { key: status.effective, effort: source === "admin" ? status.selected_effort : "" },
          fallback: status.fallback_model ? { key: status.fallback_model, effort: status.fallback_effort ?? "" } : { key: "", effort: null } },
        warning: router ? "Bot đang dùng router. Lựa chọn này áp dụng khi bật App Server."
          : !payload.helper.available ? "Chưa đọc được lựa chọn. Dịch vụ ghi key chưa sẵn sàng."
          : source === null ? codexModelErrors.helper_incompatible
          : !payload.helper.write_ready ? codexModelErrors.write_not_ready
          : lost ? "Lựa chọn đã lưu không còn dùng được. Bot đang dùng mặc định " + codexPairLabel(status.default, status.default_effort) + ". Hãy chọn lại." : "" };
    },
    write({ primary, fallback }) {
      return (this.status.allowed.includes(primary.key) || primary.key.includes(":") ? "" : customModelPrefix) + codexChoice(primary.key, primary.effort,
        fallback.key || (Object.hasOwn(this.status, "fallback_model") ? "~" : ""), fallback.key ? fallback.effort : "");
    }
  });

  function reproCustom(text) {
    const unit = modelUnits.get(codexModelName);
    return unit.status?.custom_supported && codexModelIdPattern.test(text) && !text.includes(":") ? [unit.entryOf(text)] : [];
  }

  const stagesUnit = createModelUnit({
    name: microbigName, prefix: "mb", title: "Phân tích và sửa lỗi", scope: "GĐ2 · GĐ3", send: sendMicrobig,
    about: "Dùng chung cho mọi dự án. Nội dung ticket, ảnh và mã nguồn được gửi tới hãng bạn chọn. Model chính lỗi hoặc hết hạn mức thì chuyển sang dự phòng. Đề xuất đã tạo giữ model sửa lỗi cũ.",
    link: ["Bật hoặc tắt GĐ2, GĐ3 cho từng dự án", "#secrets/projects"],
    slots: {
      analysis: { id: "mb-analysis", label: "GĐ2 · Phân tích" },
      analysis_fallback: { id: "mb-analysis-fallback", label: "Dự phòng cho GĐ2", empty: "Không có, chờ hạn mức" },
      execution: { id: "mb-execution", label: "GĐ3 · Sửa lỗi" },
      execution_fallback: { id: "mb-execution-fallback", label: "Dự phòng cho GĐ3", empty: "Không có dự phòng" }
    },
    entries: modelEntries,
    conflict() {
      const values = this.values(), vendor = key => modelEntry(values[key].key).vendor;
      const same = stages.findIndex((key, index) => values[spares[index]].key && vendor(key) === vendor(spares[index]));
      return same < 0 ? "" : ["GĐ2", "GĐ3"][same] + ": dự phòng cần model của hãng khác, vì model cùng hãng chung hạn mức.";
    },
    idle: () => trialWait() > 0 || ["pending", "running"].includes(modelState?.check?.state),
    read(data) {
      if (!data) return null;
      const value = pair => Object.fromEntries([...stages, ...spares].map(key => [key, { key: pair[key]?.model ?? "", effort: pair[key]?.effort ?? null }]));
      const usable = data.previous && Object.values(data.previous).every(choice => !choice || data.options[choice.model]?.includes(choice.effort));
      return { ready: Boolean(data.catalog), saved: value(data.selected), previousRef: usable ? data.revision : null,
        previousLabel: usable && describeStages(data.previous),
        warning: !data.catalog ? "Chưa có danh sách model. Hệ thống sẽ tự đọc lại."
          : data.shared ? "" : "Chưa dùng chung. GĐ2 của " + mainSettingsName() + " vẫn theo model đọc tin. Lưu nhóm này để áp dụng cho mọi dự án." };
    },
    restoreNote() {
      const { shared, previous, selected } = modelState;
      const common = spares.every(key => Object.hasOwn(previous, key));
      const scope = shared === common ? "" : common ? " GĐ2 của " + mainSettingsName() + " sẽ dùng chung model với các dự án khác."
        : " GĐ2 của " + mainSettingsName() + " sẽ thôi dùng chung và quay về model đọc tin.";
      const lost = spares.filter(key => selected[key] && !previous[key])
        .map(key => "model dự phòng của " + (key === "analysis_fallback" ? "GĐ2" : "GĐ3") + " (" + describeModel(selected[key]) + ")");
      return scope + (lost.length ? " Sẽ bỏ " + lost.join(" và ") + "." : "");
    },
    extra: () => modelState?.shared ? [] : [{ label: "GĐ2 của " + mainSettingsName(), from: "Cấu hình cũ", to: "Dùng chung dòng này" }],
    painted(blocked) {
      if (!this.adopt) return;
      const wait = trialWait(), button = $("mb-check");
      const label = wait ? "Chạy thử sau " + wait + " giây" : "Chạy thử";
      setText(button, label);
      button.setAttribute("aria-label", label + " · " + this.title);
      this.adopt.hidden = !modelState || modelState.shared;
      this.adopt.disabled = !this.ready || blocked || Boolean(this.problem());
    },
    write: values => Object.fromEntries([...stages, ...spares].map(key => [key,
      values[key].key ? { model: values[key].key, effort: values[key].effort } : null]))
  });
  stagesUnit.adopt = element("button", "action-btn", "Dùng chung cho mọi dự án");
  stagesUnit.adopt.id = "mb-adopt";
  stagesUnit.adopt.type = "button";
  stagesUnit.adopt.hidden = true;
  stagesUnit.adopt.addEventListener("click", () => openModelsDialog("set", [stagesUnit]));
  stagesUnit.foot.append(stagesUnit.adopt);

  const priceAgentUnit = createModelUnit({
    name: priceAgentName, prefix: "pa", title: "Kiểm tra giá model", scope: "Chi phí · Agent", send: sendPriceAgent,
    about: "Chỉ chạy khi bạn bấm “Kiểm tra giá ngay” (không chạy tự động mỗi ngày). Agent tra giá công khai cho các model đang dùng và chưa có giá; tự cập nhật model chưa có giá, model đã có giá nếu lệch sẽ tạo đề xuất chờ bạn duyệt.",
    link: ["Mở bảng Giá model", "#prices"],
    slots: {
      primary: { id: "pa-primary", label: "Model chính" },
      fallback: { id: "pa-fallback", label: "Dự phòng", empty: "Không có dự phòng" }
    },
    entries: () => Object.entries((priceAgentState?.options ?? modelState?.options) ?? {}).map(([id, efforts]) => modelEntry(id, efforts)),
    conflict() {
      const { primary, fallback } = this.values();
      return fallback.key && modelEntry(primary.key).vendor === modelEntry(fallback.key).vendor
        ? "Kiểm tra giá model: dự phòng cần model của hãng khác, vì model cùng hãng chung hạn mức." : "";
    },
    idle: () => priceAgentTrialWait() > 0 || ["pending", "running"].includes(priceAgentState?.check?.state),
    read(data) {
      if (!data) return null;
      const value = pair => ({
        primary: { key: pair.primary?.model ?? "", effort: pair.primary?.effort ?? null },
        fallback: { key: pair.fallback?.model ?? "", effort: pair.fallback?.effort ?? null }
      });
      const usable = data.previous && Object.values(data.previous).every(choice => !choice || data.options[choice.model]?.includes(choice.effort));
      return { ready: Boolean(data.catalog), saved: value(data.selected), previousRef: usable ? data.revision : null,
        previousLabel: usable && describePriceAgent(data.previous),
        warning: !data.catalog ? "Chưa có danh sách model. Hệ thống sẽ tự đọc lại." : "" };
    },
    painted(blocked) {
      const wait = priceAgentTrialWait(), button = $("pa-check");
      const label = wait ? "Chạy thử sau " + wait + " giây" : "Chạy thử";
      setText(button, label);
      button.setAttribute("aria-label", label + " · " + this.title);
    },
    write: values => ({
      primary: { model: values.primary.key, effort: values.primary.effort },
      fallback: values.fallback.key ? { model: values.fallback.key, effort: values.fallback.effort } : null
    })
  });

  $("models-save").addEventListener("click", () => openModelsDialog("set", [...modelUnits.values()].filter(unit => unit.changes().length)));
  $("models-discard").addEventListener("click", () => {
    for (const unit of modelUnits.values()) if (unit.changes().length) unit.reset();
    modelsNotice = null;
    paintModels();
    $("models-title").focus({ preventScroll: true });
  });
  $("models-more").addEventListener("click", () => {
    const section = $("secret-card-vendors");
    section.scrollIntoView({ block: "start" });
    section.focus({ preventScroll: true });
  });
  $("models-confirm-form").addEventListener("submit", event => {
    event.preventDefault();
    if (!modelsPending || modelRun) return;
    const { action, units, confirmed } = modelsPending;
    const password = modelsPending.passwordRequired ? modelsPassword.value : "";
    modelsPassword.value = "";
    modelsSending(true);
    void runModels(action, units, password, confirmed);
  });
  $("models-confirm-cancel").addEventListener("click", closeModelsDialog);
  modelsDialog.addEventListener("close", () => { if (!modelsDialog.open) closeModelsDialog(); });

  for (const id of ["project-credential", "project-ops", "batch-scope", "vendors-provider", "message-days", "message-result", "message-chat"]) wrapControl($(id));

  // Other Agent CLIs for Microbig. The server signs in; this page opens the link, takes the code and shows where it stands.
  const vendorPath = "/api/agent-reports/vendors";
  const vendorTools = $("vendors-tools");
  const vendorEnded = job => !job || ["done", "failed", "cancelled"].includes(job.phase);
  let vendorState = null, vendorsOpen = false, vendorForm = null, vendorTimer = null, vendorRequest = 0, vendorPosting = 0, vendorRows = "", vendorShown = "", vendorChoices = "";

  /** The block opens in the row of its vendor. A provider without a row of its own uses the one with the list. */
  function placeVendorTools(name) {
    const row = $("vendors-list").querySelector(`li[data-vendor="${name}"]`) || $("vendors-other");
    if (vendorTools.parentElement !== row) row.append(vendorTools);
  }

  function vendorMessage(text, tone = "") {
    showNotice($("vendors-message"), { tone, text });
    vendorTools.hidden = !text && $("vendors-form").hidden && $("vendors-job").hidden;
  }

  function closeVendor(restore = false) {
    const trigger = vendorForm?.trigger;
    vendorForm = null;
    $("vendors-form").reset();
    $("vendors-form").hidden = true;
    vendorMessage("");
    if (restore) trigger.focus();
  }

  function clearVendorLink() {
    $("vendors-code").value = "";
    $("vendors-open").removeAttribute("href");
    setText($("vendors-url"), "");
    setText($("vendors-copy"), "Sao chép");
  }

  function stopVendors() {
    vendorRequest++;
    clearTimeout(vendorTimer);
    vendorState = null;
    vendorShown = "";
    clearVendorLink();
    $("vendors-job").hidden = true;
    closeVendor();
    vendorsOpen = false;
    showProviders();
  }

  function showVendorWay() {
    const { action, vendor } = vendorForm;
    const key = action === "connect" && ($("vendors-form").elements.way?.value || vendor.ways[0]) === "key";
    const prefixes = vendor.prefixes.filter(Boolean);
    $("vendors-key-field").hidden = $("vendors-key").disabled = !key;
    $("vendors-key").required = key;
    setStatus($("vendors-key-hint"), key ? [vendor.hint, prefixes.length && "Khóa bắt đầu bằng " + prefixes.join(" hoặc ") + "."].filter(Boolean).join(" ") : "");
  }

  function openVendor(action, vendor, trigger) {
    closeVendor();
    vendorForm = { action, vendor, trigger };
    const connect = action === "connect";
    setText($("vendors-hint"), connect
      ? "Khi Agent dùng model của " + vendor.label + ", nội dung ticket, ảnh và mã nguồn liên quan được gửi tới hãng này."
      : "Xóa chương trình và đăng nhập của " + vendor.label + " khỏi máy chủ.");
    setText($("vendors-submit"), connect ? "Kết nối" : "Gỡ");
    const names = { link: "Đăng nhập trên trang của " + vendor.label, key: "Dán khóa API", bot: "Dùng khóa " + vendor.label + " của bot" };
    const ways = $("vendors-ways");
    ways.hidden = !connect || vendor.ways.length < 2;
    ways.replaceChildren(ways.firstElementChild, ...(ways.hidden ? [] : vendor.ways).map((way, index) => {
      const label = element("label");
      const input = element("input");
      Object.assign(input, { type: "radio", name: "way", value: way, checked: !index });
      label.append(input, names[way]);
      return label;
    }));
    placeVendorTools(vendor.name);
    $("vendors-form").setAttribute("aria-label", (connect ? "Kết nối " : "Gỡ ") + vendor.label);
    $("vendors-form").hidden = vendorTools.hidden = false;
    showVendorWay();
    (connect && vendor.ways[0] === "key" ? $("vendors-key") : $("vendors-password")).focus();
  }

  function renderVendorJob(job) {
    const running = !vendorEnded(job);
    const phase = running ? job.phase : "";
    if (running) {
      setText($("vendors-progress"), {
        starting: job.percent == null ? "Đang chuẩn bị đăng nhập " + job.label + "…" : "Máy chủ đang tải chương trình của " + job.label + "… " + job.percent + "%",
        waiting: "Đang chờ bạn đăng nhập " + job.label + ". Còn " + Math.ceil(job.seconds / 60) + " phút.",
        choosing: job.label + " hỏi: " + job.question,
        checking: "Đang kiểm tra đăng nhập " + job.label + "…", removing: "Đang gỡ " + job.label + "…", stopping: "Đang dừng…"
      }[phase]);
    }
    const signature = JSON.stringify(job && [job.id, job.phase, job.turn, job.url]);
    if (signature === vendorShown) return;
    const here = document.activeElement === document.body || vendorTools.contains(document.activeElement);
    const first = !vendorShown;
    vendorShown = signature;
    clearVendorLink();
    $("vendors-job").hidden = !running;
    if (!running) {
      if (!job) vendorMessage("");
      if (!job || vendorForm) return;
      placeVendorTools(job.vendor);
      vendorMessage(job.phase === "cancelled" ? "Đã hủy. Chưa có gì thay đổi."
        : (job.phase === "done" && job.account ? "Tài khoản " + job.account + ". " : "") + job.message, { done: "ok", failed: "danger" }[job.phase]);
      if (job.phase === "done" && !first) { loadMicrobigModels(); void loadPriceAgent(); }
      return;
    }
    closeVendor();
    placeVendorTools(job.vendor);
    $("vendors-job").setAttribute("aria-label", "Kết nối " + job.label);
    // The helper only passes on links to the sign-in site of the vendor.
    const link = phase === "waiting" && new URL(job.url).protocol === "https:";
    $("vendors-link").hidden = !link;
    if (link) {
      $("vendors-open").href = job.url;
      setText($("vendors-url"), job.url);
    }
    $("vendors-device").hidden = !job.code;
    setText($("vendors-device-code"), job.code || "");
    $("vendors-answer").hidden = !link || Boolean(job.code);
    $("vendors-options").hidden = phase !== "choosing";
    $("vendors-options").replaceChildren(...(job.choices || []).map(choice => {
      const button = element("button", "action-btn", choice.label);
      button.type = "button";
      button.addEventListener("click", () => answerVendor(choice.value));
      return button;
    }));
    $("vendors-cancel").hidden = phase === "removing";
    $("vendors-cancel").disabled = phase === "stopping";
    vendorTools.hidden = false;
    if (here) (link ? $("vendors-open") : $("vendors-options").firstElementChild || $("vendors-cancel")).focus();
  }

  function drawVendorRows(vendors, working) {
    const rows = vendors.map(vendor => {
      const row = element("li", "provider-row");
      row.dataset.vendor = vendor.name;
      const busy = vendor.name === working;
      const badge = statusBadge(busy ? "Đang kết nối" : vendor.connected ? "Đã kết nối" : "Chưa kết nối",
        busy ? "run" : vendor.connected ? "ok" : "idle");
      const state = element("div");
      state.append(badge, element("div", "quota"));
      const who = element("div", "provider-who");
      who.append(vendorIcon(vendor.name), element("strong", null, vendor.label));
      if (vendor.connected) who.append(element("small", null, vendor.models + " model"));
      const choices = vendor.connected ? [["connect", "Kết nối lại"], ["remove", "Gỡ"]] : [["connect", "Kết nối"]];
      row.append(who, state, rowActions(vendor.label, busy ? [] : choices.map(([operation, text]) => ({
        operation, text, main: !vendor.connected, disabled: Boolean(working), run: trigger => openVendor(operation, vendor, trigger)
      }))));
      return row;
    });
    const list = $("vendors-list");
    list.after(vendorTools); // it stays while the rows are new
    list.querySelectorAll("li[data-vendor]").forEach(row => row.remove()); // the marks have the attribute too
    $("vendors-other").before(...rows);
    paintVendorQuota();
    if (vendorForm) closeVendor();
    placeVendorTools(vendorState.job?.vendor);
  }

  function renderVendors(data) {
    vendorState = data;
    const { vendors, providers, job } = data;
    const working = vendorEnded(job) ? "" : job.vendor;
    vendorsOpen = true;
    showProviders();
    const choices = JSON.stringify(providers);
    if (choices !== vendorChoices) {
      vendorChoices = choices;
      // The names of the providers arrive with this list, the models may already be on the page.
      for (const unit of modelUnits.values()) unit.refill();
      paintModels();
      const input = $("vendors-provider"), chosen = input.value;
      // providers.json starts with the ones most people have.
      const group = (label, rows) => {
        const node = element("optgroup");
        node.label = label;
        node.append(...rows.map(([id, name]) => new Option(name.toLowerCase().replace(/[^a-z0-9]/g, "").includes(id.replace(/[^a-z0-9]/g, "")) ? name : name + " (" + id + ")", id)));
        return node;
      };
      input.replaceChildren(new Option("Chọn nhà cung cấp", ""), group("Hay dùng", providers.slice(0, 20)), group("Tất cả", providers.slice(20)));
      if (providers.some(([id]) => id === chosen)) input.value = chosen;
    }
    $("vendors-provider").disabled = Boolean(working);
    $("vendors-add").disabled = Boolean(working) || !$("vendors-provider").value;
    const signature = JSON.stringify([vendors, working]);
    if (signature !== vendorRows) {
      vendorRows = signature;
      drawVendorRows(vendors, working);
    }
    renderVendorJob(job);
  }

  async function loadVendors() {
    if (vendorPosting === vendorRequest && vendorPosting) return;
    const seq = ++vendorRequest;
    clearTimeout(vendorTimer);
    const fresh = () => seq === vendorRequest && active && view === "secrets";
    let wait = 0;
    try {
      const response = await request(vendorPath, { signal: AbortSignal.timeout(8000) });
      if (!response || !fresh()) return;
      const data = await response.json();
      if (!fresh()) return;
      if (!response.ok) throw readFailure(response);

      markRead("vendors");
      if (!data.configured) { stopVendors(); return; }
      renderVendors(data);
      focusOverviewTarget();
      if (!vendorEnded(data.job)) wait = 1500;
    } catch (error) {
      if (!fresh()) return;
      vendorsOpen = true;
      showProviders();
      markRead("vendors", false, error.reason);

      wait = 5000;
    }
    if (wait) vendorTimer = setTimeout(loadVendors, wait);
  }

  async function sendVendor(body, control) {
    const seq = vendorPosting = ++vendorRequest;
    clearTimeout(vendorTimer);
    control.disabled = true;
    let failure = "Chưa gửi được yêu cầu. Vui lòng thử lại.";
    try {
      const response = await request(vendorPath, { method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": vendorState.csrf_token }, body: JSON.stringify(body) });
      body = null;
      if (!response || seq !== vendorRequest) return;
      const reply = await response.json();
      if (seq !== vendorRequest) return;
      if (response.ok) {
        failure = "";
        closeVendor(); // a refusal may be back before the first reading, and an open form would hide it
      } else failure = { reauth_failed: "Mật khẩu Admin chưa đúng.", locked: "Đã nhập sai mật khẩu nhiều lần. Vui lòng thử lại sau.",
        busy: "Đang kết nối một vendor khác. Hãy đợi xong rồi thử lại.", bad_format: "Nội dung vừa nhập không đúng dạng.",
        job_expired: "Bước này đã qua, đang tải lại.", job_not_found: "Phiên đăng nhập đã kết thúc, đang tải lại." }[reply.error] || failure;
    } catch {
      // The next reading shows whether the server received it.
    } finally {
      if (seq === vendorPosting) vendorPosting = 0;
      control.disabled = false;
    }
    if (seq !== vendorRequest) return;
    await loadVendors();
    if (failure) vendorMessage(failure, "danger");
  }

  function submitVendor(event) {
    event.preventDefault();
    if (!vendorForm) return;
    const { action, vendor } = vendorForm;
    const way = $("vendors-form").elements.way?.value || vendor.ways[0];
    const body = { action, vendor: vendor.name, confirm_password: $("vendors-password").value,
      ...(action === "connect" ? { way, key: way === "key" ? $("vendors-key").value : "" } : {}) };
    $("vendors-password").value = "";
    vendorMessage("");
    void sendVendor(body, $("vendors-submit"));
  }

  function answerVendor(text) {
    const { id, turn } = vendorState.job;
    $("vendors-code").value = "";
    void sendVendor({ action: "answer", job: id, turn, text }, $("vendors-continue"));
  }

  $("vendors-form").addEventListener("submit", submitVendor);
  $("vendors-form").addEventListener("change", event => { if (event.target.name === "way") showVendorWay(); });
  $("vendors-form").addEventListener("keydown", event => { if (event.key === "Escape") closeVendor(true); });
  $("vendors-close").addEventListener("click", () => closeVendor(true));
  $("vendors-provider").addEventListener("change", () => {
    if (vendorForm?.trigger === $("vendors-add")) closeVendor();
    $("vendors-add").disabled = !$("vendors-provider").value;
  });
  $("vendors-add").addEventListener("click", () => {
    const [name, label] = vendorState.providers.find(([id]) => id === $("vendors-provider").value);
    openVendor("connect", { name, label, ways: ["key"], prefixes: [] }, $("vendors-add"));
  });
  $("vendors-copy").addEventListener("click", () => void copySecretText($("vendors-link"), $("vendors-url"), $("vendors-copy")));
  $("vendors-answer").addEventListener("submit", event => {
    event.preventDefault();
    answerVendor($("vendors-code").value);
  });
  $("vendors-cancel").addEventListener("click", () => sendVendor({ action: "cancel", job: vendorState.job.id }, $("vendors-cancel")));

  // With GĐ3 on, one approval also covers the pull request and the reply (Business TG-17, TG-35).
  const agentCarries = item => Boolean(shipFor(item.project_id) && !shipFor(item.project_id).stale)
    && deliveryTickets(item.project_id).some(t => t.number === item.number && t.actions?.includes("execute"));

  // --- live progress of the Agent, the same view GĐ2 has ---------------------------
  const analysisPhases = ["Tạo ticket", "Phân tích", "Tái hiện lỗi", "Ghi ticket"];
  const ticketPhases = ["GĐ1 · Tiếp nhận", "GĐ2 · Phân tích", "Đề xuất", "Bản vá", "PR và gộp", "Triển khai", "Phản hồi"];
  const shortPhases = ["GĐ1", "GĐ2", "Duyệt", "Vá", "PR", "Đưa lên", "Gửi"];
  const stepStates = {
    done: ["✓", "Đã xong"], active: ["▶", "Agent đang làm"], wait: ["?", "Chờ bạn"],
    hold: ["Ⅱ", "Chờ hệ thống"], failed: ["!", "Có lỗi"], skipped: ["–", "Đã bỏ qua"], pending: ["", "Chưa tới"]
  };
  const runningStates = new Set(["running", "publishing"]);
  const agentReasons = new Map([
    ["merge_permission", "Chờ người có quyền merge"],
    ["blocked", "Agent dừng và cần bạn quyết định."], ["needs_scope", "Cách sửa cần rộng hơn phạm vi đã duyệt."],
    ["scope", "Agent sửa ngoài phạm vi đã duyệt nên hệ thống không nhận."], ["no_change", "Agent không để lại thay đổi nào."],
    ["evidence", "Thiếu ảnh trước hoặc sau, hoặc ảnh không hợp lệ."], ["checks", "Kiểm thử của dự án chưa đạt."],
    ["changed_by_checks", "Kiểm thử làm đổi mã nên kết quả không còn đáng tin."],
    ["secret", "Kết quả có chuỗi giống mật khẩu hoặc khóa nên không được nhận."],
    ["result", "Agent chưa ghi kết quả đúng dạng."], ["prepare", "Không chuẩn bị được mã nguồn hoặc môi trường."],
    ["cancelled", "Đã dừng theo yêu cầu."], ["timeout", "Quá thời gian cho phép."],
    ["interrupted", "Lượt chạy bị gián đoạn. Agent không tự chạy lại."], ["not_started", "Dịch vụ Agent chưa nhận việc sau 6 giờ."],
    ["file_type", "Agent tạo loại tệp không được phép."], ["file_content", "Agent để lại tệp không đọc được."],
    ["rate_limited", "Hết hạn mức của model đang dùng. Khi có hạn mức hoặc đã đổi tài khoản thì cho chạy lại."]
  ]);
  const reasonText = code => agentReasons.get(code) || code;

  // The run page stops at publication. An open ticket keeps the same seven milestones through every tab.
  function analysisStep(progress) {
    if (progress.publish?.skipped) return [3, "skipped"];
    if (["published", "done"].includes(progress.status)) {
      return progress.status === "done" && !progress.publish ? [3, "hold"] : [3, "done"];
    }
    const index = progress.status === "publishing" || progress.stage === "publish" ? 3
      : progress.stage === "reproduce" || progress.evidence_count > 0 || /^browser_|^write_result$|^wrapup$/.test(progress.last_action || "") ? 2 : 1;
    return [index, progress.status === "failed" ? "failed" : freshRun(progress) ? "active" : "hold"];
  }

  const freshRun = progress => runningStates.has(progress?.status) && progress.updated_at > 0
    && Date.now() / 1000 - progress.updated_at <= 1200;
  const ticketSteps = $("ticket-steps");
  const ticketPane = agentBody.closest(".agent-detail");

  function closedStepOverrides(ticket, report, data) {
    if (report?.state !== "closed" || !report.closure || ticket && ticket.state !== "tracking") return null;
    const prs = report.closure.prs || [];
    const hasPr = prs.length > 0;
    const ranGd2 = Boolean(data?.gd2 || report.plan);
    const prNote = hasPr ? join(...prs.map(pr => "PR #" + pr.number + " đã merge" + (pr.merged_at ? " " + shortClockDate(pr.merged_at) : ""))) : "";
    const out = [
      { state: "done" },
      { state: ranGd2 ? "done" : "skipped", word: ranGd2 ? "Đã xong" : "Đã bỏ qua" },
      { state: "skipped", word: "Xử lý ngoài Agent" },
      { state: "skipped", word: "Xử lý ngoài Agent" },
      hasPr ? { state: "done", word: "Đã merge", note: prNote, id: "ticket-closure" } : { state: "skipped", word: "Không theo dõi" },
      { state: "skipped", word: "Không theo dõi", sub: "Không theo dõi" },
      { state: "skipped", word: "Không theo dõi", sub: "Không theo dõi" }
    ];
    return { index: hasPr ? 4 : ranGd2 ? 1 : 0, how: "done", steps: out };
  }

  function adminSource(ticket, report) {
    return report?.manual_source === true || Boolean(manualLane(report)) || ticket?.source?.kind === "admin"
      || ticket?.reason === "admin_source";
  }

  function ticketStep(ticket, report, data, info) {
    if (manualLane(report) === "mine") return [0, "wait"];
    if (adminSource(ticket, report) && ticket?.state === "skipped") return [5, "done"];
    const closed = closedStepOverrides(ticket, report, data);
    if (closed) return [closed.index, closed.how, closed.steps];
    const where = ticket?.state || "", state = report?.state || data?.state || "";
    let index = 1;
    if (where === "reply_wait" && (ticket.reason === "agent_checking" || ticket.live?.status === "requested")) index = 5;
    else if (/^repl/.test(where) || ["self_replied", "skipped"].includes(where)) index = 6;
    else if (/^(deploy_|live_)/.test(where) || ["content_wait", "merged"].includes(where)) index = 5;
    else if (/^(pr_|ci_|approval_|merg)/.test(where) || where === "external_wait" || ticket?.pr?.length || ticket?.prs?.length) index = 4;
    else if (where === "rejected" || where === "patch_pending" || ["queued", "executing", "execution-failed", "review-ready", "stale"].includes(state)) index = 3;
    else if (["awaiting-approval", "rejected"].includes(state)) index = 2;
    else if (!report && ticket?.step >= 1 && ticket.step <= 7) index = ticket.step - 1;
    const session = index === 1 ? data?.gd2 : index >= 3 && index <= 5 ? data?.gd3 : null;
    if (cancelling(where) || cancelling(state)) return [index, [where, state].includes("cancelled") ? "skipped" : "hold"];
    if (session?.error === "cancelled" || session?.last_action === "cancelled") return [index, "skipped"];
    if (ticket?.paused) return [index, identity.role === "viewer" ? "hold" : "wait"];
    if (where === "skipped" || [where, state].includes("rejected") || index === 1 && session?.publish?.skipped) return [index, "skipped"];
    if (info.tone === "danger" || index === 1 && session?.status === "failed" && !report?.answerable) return [index, "failed"];
    if (info.who === "done" || state === "closed" || !report && !ticket && ["done", "published"].includes(session?.status)) return [index, "done"];
    if (info.who === "owner") return [index, identity.role === "viewer" ? "hold" : "wait"];
    if (info.tone === "run" && (index <= 3 || ["agent_fixing", "agent_checking"].includes(ticket?.reason) || where === "live_wait")
        && freshRun(session) && !agentProgress.unreadable && !shipFor(ticketProject)?.stale
        && !sourceErrors.has("shipDetail") && !sourceErrors.has("reportDetail") && !sourceErrors.has(feedError("reports", ticketProject))) {
      return [index, "active"];
    }
    return [index, "hold"];
  }

  function showTicketPart(id) {
    const target = $(id);
    if (!target) return;
    for (let node = target; node && node !== ticketPane; node = node.parentElement) {
      if (node.tagName === "DETAILS") node.open = true;
    }
    const focus = target.tagName === "DETAILS" ? target.querySelector("summary") : target;
    if (focus.tabIndex < 0) focus.tabIndex = -1;
    focus.focus({ preventScroll: true });
    target.scrollIntoView({ block: "start" });
    if (target.id === "ticket-decision") target.scrollTop = 0;
  }

  function brief(text, limit = 140) {
    const line = typeof text === "string" ? text.trim().replace(/\s+/g, " ") : "";
    return line.length > limit ? line.slice(0, limit).replace(/\s+\S*$/, "") + "…" : line;
  }

  const stepTime = value => value && Number.isFinite(dateValue(value)) ? dateTime(value) : "";

  function stepDuration(seconds) {
    if (seconds < 60) return duration(seconds * 1000);
    const minutes = Math.floor(seconds / 60);
    return [minutes >= 60 ? Math.floor(minutes / 60) + " giờ" : "", minutes % 60 ? minutes % 60 + " phút" : "",
      minutes < 60 && seconds % 60 ? Math.floor(seconds % 60) + " giây" : ""].filter(Boolean).join(" ");
  }

  function stepFact(progress, currentLabel) {
    if (!progress) return "";
    const { started_at: start, finished_at: finish } = progress;
    const end = finish || (freshRun(progress) ? progress.updated_at : null);
    const elapsed = start && end >= start ? stepDuration(end - start) : "";
    return join(stepTime(start), elapsed, progress.status !== "queued" ? progress.model : "",
      brief(progress.verdict || reasonText(progress.error) || currentLabel || progress.last_detail, 65));
  }

  function ticketPoints(ticket, report, data, index, info) {
    const original = report?.original || ticket?.original || data?.original || ticket?.source;
    const latest = report?.decision_history?.[0];
    const decision = latest ? decisionText(latest.actor_name, latest.action, latest.at)
      : report?.decided_at ? decisionText(report.decision_actor_name, report.decision_action
        || (report.state === "rejected" ? "reject" : report.state === "refreshing" ? "refresh" : "approve"), report.decided_at) : "";
    const record = actions => {
      const row = ticket?.history?.find(event => actions.includes(event.action));
      if (!row) return "";
      const actor = row.actor_name || (/^admin-ui\.|^(?:Admin|Owner|Bạn)$/i.test(row.actor) ? "Bạn" : row.actor);
      return join(stepTime(row.at), actor, brief(historyText(row)[0]));
    };
    const points = [
      ["ticket-source", join(stepTime(original?.received_at), brief(original?.text))],
      ["ticket-analysis", stepFact(data?.gd2, index === 1 ? info.label : "") || brief(report?.plan?.summary)],
      ["ticket-proposal", decision || brief(report?.plan?.proposed?.[0])],
      ["ticket-patch", record(["approve_patch", "reject_patch"]) || (data?.gd3?.intent !== "live" && stepFact(data?.gd3))],
      ["ticket-pr", record(["merge", "approve_external", "approve_head", "create_pr", "link_pr"])],
      ["ticket-deploy", record(["confirm_live"]) || (data?.gd3?.intent === "live" && stepFact(data.gd3))],
      ["ticket-reply", record(["approve_send", "skip", "self_replied"]) || (ticket?.receipt?.message_id
        ? join(stepTime(ticket.receipt.at), "Biên nhận tin #" + ticket.receipt.message_id) : "")]
    ];
    return points.map(([id, note], i) => {
      if (i === 2 && decision && !$(id)) id = "ticket-decisions";
      if (i === 1 && !$(id)) id = $("ticket-proposal") ? "ticket-proposal" : "ticket-session-gd2";
      if (i === 3 && !$(id)) id = "ticket-session-gd3";
      if (i > index && (i === 4 && !ticket?.pr?.length && !ticket?.prs?.length
          || i === 6 && !(ticket?.reply || ticket?.draft || ticket?.receipt))) return null;
      if (i === index) {
        if (info.who === "owner" || !$(id)) id = "ticket-decision";
        if (!note || !note.endsWith(info.label)) note = join(note, info.label);
      }
      return $(id) ? { id, note } : null;
    });
  }

  function renderStepper(labels, [current, how, overrides], points = [], previous) {
    // The report and progress arrive separately. A result can change a step's target
    // mid-animation, so retain the bar and only replace controls that appeared or disappeared.
    const overrideKey = overrides ? overrides.map(o => [o.state, o.sub, o.note].join(":")).join("|") : "";
    const same = previous?.index === current && previous.how === how && (previous.overrideKey || "") === overrideKey;
    const wrap = same ? previous.wrap : element("div", "gd2-visual");
    const stepper = same ? wrap.firstElementChild : element("ol", "gd2-stepper");
    const changed = previous && current > previous.index && previous.how !== "skipped";
    stepper.dataset.steps = String(labels.length);
    stepper.dataset.current = String(current + 1);
    stepper.setAttribute("aria-label", "Tiến trình");
    labels.forEach((label, index) => {
      const ov = overrides?.[index];
      const point = ov?.id && $(ov.id) ? { id: ov.id, note: ov.note || points[index]?.note } : points[index];
      const existing = stepper.children[index];
      if (existing) {
        const button = existing.querySelector("button");
        if (button && point) {
          button.setAttribute("aria-controls", point.id);
          setText(existing.querySelector(".gd2-step-note"), point.note || button.getAttribute("aria-label"));
          return;
        }
        if (!button && !point) return;
      }
      const state = ov?.state || (index < current ? "done" : index === current ? how : "pending");
      const item = element("li", "gd2-step");
      item.dataset.state = state;
      const node = element(point ? "button" : "span", "gd2-step-body");
      const [symbol, baseWord] = stepStates[state];
      const word = ov?.word || baseWord;
      if (index === current) node.setAttribute("aria-current", "step");
      if (index) {
        const line = element("span", "gd2-step-line");
        line.setAttribute("aria-hidden", "true");
        const prevState = overrides?.[index - 1]?.state;
        const filled = overrides ? state === "done" && prevState === "done" : index <= current;
        if (filled) line.classList.add("filled");
        if (changed && index === current && filled) line.classList.add("filling");
        item.append(line);
      }
      const dot = element("span", "gd2-step-dot", symbol || String(index + 1));
      dot.setAttribute("aria-hidden", "true");
      if (state === "wait" && (previous?.index !== current || previous.how !== how)) dot.classList.add("attention");
      if (state === "done" && (changed && index === previous.index
          || previous?.index === index && previous.how !== "done" && index === current)) dot.classList.add("completed");
      const name = element("span", "gd2-step-label", label);
      name.setAttribute("aria-hidden", "true");
      node.append(dot, name);
      if (points.length) {
        const small = element("span", "gd2-step-short", label === "Admin" ? label : shortPhases[index]);
        small.setAttribute("aria-hidden", "true");
        node.append(small);
      }
      if (ov?.sub) {
        const sub = element("span", "gd2-step-sub", ov.sub);
        sub.setAttribute("aria-hidden", "true");
        node.append(sub);
      }
      const description = label + " · " + word;
      item.append(node);
      if (point) {
        node.type = "button";
        node.dataset.key = "step-" + index;
        node.setAttribute("aria-label", description);
        node.setAttribute("aria-controls", point.id);
        const note = element("span", "gd2-step-note", point.note || description);
        note.id = "step-note-" + index;
        note.setAttribute("role", "tooltip");
        node.setAttribute("aria-describedby", note.id);
        item.append(note);
        const show = () => {
          stepper.querySelector(".show-note")?.classList.remove("show-note");
          item.classList.add("show-note");
          // Leave the question and its controls visible unless scrolling clipped the header.
          const top = Math.max(0, ticketPane.getBoundingClientRect().top, agentDashboard.getBoundingClientRect().top);
          note.classList.toggle("above", item.getBoundingClientRect().top - top >= note.offsetHeight + 4);
        };
        const hide = () => item.classList.remove("show-note");
        node.addEventListener("pointerenter", show);
        node.addEventListener("pointerleave", () => { if (document.activeElement !== node) hide(); });
        node.addEventListener("focus", show);
        node.addEventListener("blur", hide);
        node.addEventListener("click", () => { hide(); showTicketPart(node.getAttribute("aria-controls")); });
      } else node.append(element("span", "sr-only", description));
      if (existing) existing.replaceWith(item);
      else stepper.append(item);
    });
    if (same) return wrap;
    stepper.addEventListener("keydown", event => {
      const offset = { ArrowLeft: -1, ArrowUp: -1, ArrowRight: 1, ArrowDown: 1 }[event.key];
      if (!offset) return;
      const buttons = [...stepper.querySelectorAll("button")];
      event.preventDefault();
      buttons[(buttons.indexOf(event.target) + offset + buttons.length) % buttons.length].focus();
    });
    wrap.append(stepper);
    return wrap;
  }

  document.addEventListener("keydown", event => {
    if (event.key === "Escape") ticketSteps.querySelector(".show-note")?.classList.remove("show-note");
  });

  function paintTicketSteps(ticket, report, data, info) {
    const stepSpec = ticketStep(ticket, report, data, info);
    const [index, how, overrides] = stepSpec;
    const points = ticketPoints(ticket, report, data, index, info);
    const key = selectedKey(), old = ticketSteps.current;
    const labels = adminSource(ticket, report) ? ["Admin", ...ticketPhases.slice(1, -1)] : ticketPhases;
    const previous = old?.key === key && old.steps === labels.length ? old : null;
    const focused = ticketSteps.contains(document.activeElement) && document.activeElement.dataset.key;
    const overrideKey = overrides ? overrides.map(o => [o.state, o.sub, o.note].join(":")).join("|") : "";
    const wrap = renderStepper(labels, stepSpec, points, previous);
    if (wrap === previous?.wrap) return;
    ticketSteps.replaceChildren(wrap);
    ticketSteps.current = { key, index, how, overrideKey, wrap, steps: labels.length };
    if (focused) ticketSteps.querySelector('[data-key="' + CSS.escape(focused) + '"]')?.focus({ preventScroll: true });
  }

  function shortPathName(value) {
    const clean = String(value || "").replace(/^file:\/\//i, "").replace(/["']+$/g, "").replace(/[\\/]+$/, "");
    const parts = clean.split(/[\\/]/).filter(Boolean);
    return parts.at(-1) || clean;
  }

  function cleanPreviewText(raw) {
    return String(raw || "")
      .replace(/\[([^\]\n]+)\]\((?:file:\/\/|https?:\/\/)[^)\s]*\)?/gi, "$1")
      .replace(/file:\/\/[^\s)\]]+/gi, match => shortPathName(match))
      .replace(/`([^`\n]*)`/g, "$1")
      .replace(/`+/g, "")
      .replace(/\*\*([^*\n]+)\*\*/g, "$1")
      .replace(/__([^_\n]+)__/g, "$1")
      .replace(/(?:^|\s)#{1,6}\s+/g, " ")
      .replace(/(?:^|:\s+|\s)[-•*]\s+/g, (m) => m.startsWith(":") ? ": " : " ")
      .replace(/\s+/g, " ")
      .trim();
  }

  function parseLooseJson(text) {
    const raw = String(text || "").trim();
    if (!raw.startsWith("{")) return null;
    try {
      const parsed = JSON.parse(raw);
      if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) return parsed;
    } catch { /* truncated summary JSON */ }
    const out = {};
    const pair = /"([A-Za-z0-9_]+)"\s*:\s*"((?:\\.|[^"\\])*)(?:"|$)/g;
    let m;
    while ((m = pair.exec(raw)) !== null) {
      out[m[1]] = m[2].replace(/\\"/g, '"').replace(/\\\\/g, "\\");
    }
    return Object.keys(out).length ? out : null;
  }

  function extractToolHint(step) {
    if (!step) return "";
    const obj = parseLooseJson(step.args) || parseLooseJson(step.summary);
    if (obj) {
      const lower = new Map(Object.entries(obj).map(([k, v]) => [k.toLowerCase(), v]));
      const pick = keys => {
        for (const key of keys) {
          const val = lower.get(key);
          if (typeof val === "string" && val.trim()) return val.trim();
        }
        return "";
      };
      const cmdVal = pick(["commandline", "command", "cmd"]);
      if (cmdVal) return cleanPreviewText(cmdVal);
      const pathVal = pick(["path", "filepath", "file_path", "absolutepath", "targetfile", "target_file", "directorypath", "searchpath", "filename", "file"]);
      if (pathVal) return shortPathName(pathVal);
      const urlVal = pick(["url", "href", "address", "page", "uri"]);
      if (urlVal) return /^file:\/\//i.test(urlVal) ? shortPathName(urlVal) : cleanPreviewText(urlVal);
      const queryVal = pick(["query", "pattern", "selector", "element", "ref", "text", "key", "search", "cwd"]);
      if (queryVal) return /^(?:file:\/\/|\/|[a-zA-Z]:[\\/])/.test(queryVal) ? shortPathName(queryVal) : cleanPreviewText(queryVal);
      for (const val of lower.values()) {
        if (typeof val === "string" && val.trim()) {
          const s = val.trim();
          return /^(?:file:\/\/|\/|[a-zA-Z]:[\\/])/.test(s) ? shortPathName(s) : cleanPreviewText(s);
        }
      }
      return "";
    }
    const raw = String(step.summary || "").trim();
    if (!raw) return "";
    if (/^(?:file:\/\/|\/[^\s]*\/)/.test(raw) && !/\s/.test(raw)) return shortPathName(raw);
    return cleanPreviewText(raw);
  }

  function roundPreviewText(thinking, conclusions, used) {
    if (thinking[0]) return cleanPreviewText(thinking[0].summary || thinking[0].text || "");
    if (conclusions[0]) return cleanPreviewText(conclusions[0].summary || conclusions[0].text || "");
    if (used[0]) return join(used[0].tool, extractToolHint(used[0]));
    return "";
  }

  function traceStep(step, stage) {
    const tool = step.kind === "tool", message = step.kind === "message";
    const item = element("li", tool ? "step tool" + (step.status === "failed" ? " tool-fail" : step.status === "running" ? " tool-run" : "")
      : message ? "step msg-step" : "step think");
    item.dataset.kind = tool ? "tool" : message ? "message" : "thinking";
    const meta = join(tool && step.status === "running" ? "đang chạy…" : "", tool && step.duration_ms ? duration(step.duration_ms) : "",
      tool && step.exit_code != null ? "exit " + step.exit_code : "", tool ? step.error : "", step.ts ? time(step.ts) : "");
    item.append(element("span", "kind", tool ? "Công cụ" : message ? "Kết luận" : "Suy luận"),
      element("span", "lbl", tool ? step.tool || "tool" : message ? "Tổng kết phiên" : "Kế hoạch & suy luận"),
      element("span", "sub", " " + meta));
    const part = (name, value, label, options) => {
      const node = codeBlock(value, label, options);
      if (node.tagName === "DETAILS") node.dataset.key = stage + "-" + step.seq + "-" + name;
      else node.classList.add("gd2-step-prose");
      item.append(node);
    };
    if (tool) {
      const hint = step.summary && /^\s*\{/.test(step.summary) ? extractToolHint(step) : step.summary;
      if (hint) item.append(element("div", "gd2-step-summary", hint));
      if (step.args) part("args", step.args, "Tham số", { collapsed: true });
      if (step.result) part("result", step.result, "Kết quả", { collapsed: true });
    } else if (step.text) {
      part("text", step.text, message ? "Nội dung kết luận" : "Nội dung suy luận", { prose: true, collapsed: step.text.length > 700 });
    }
    return item;
  }

  function renderTrace(panel, progress, stage) {
    const steps = progress.trace_steps?.length ? progress.trace_steps : (progress.recent_steps || []).map((step, index) => ({
      kind: "tool", seq: index + 1, round: step.turn, ts: step.ts, tool: step.action === "quota" ? "Chờ hạn mức" : step.action,
      summary: step.detail
    }));
    if (!steps.length) return null;
    const rounds = new Map();
    for (const step of steps) rounds.set(step.round || 1, [...(rounds.get(step.round || 1) || []), step]);
    const tools = steps.filter(step => step.kind === "tool").length;
    const messages = steps.filter(step => step.kind === "message").length;
    const thoughts = steps.length - tools - messages;
    const kinds = [["tool", "Công cụ", tools], ["thinking", "Suy luận", thoughts], ["message", "Kết luận", messages]]
      .filter(([, , count]) => count > 0);
    const section = element("div", "gd2-trace");
    const head = element("div", "gd2-trace-head");
    const filters = kinds.length > 1 ? element("div", "gd2-trace-filters") : null;
    const headParts = [number(rounds.size) + " vòng", tools ? number(tools) + " công cụ" : "",
      thoughts ? number(thoughts) + " suy luận" : "", messages ? number(messages) + " kết luận" : ""].filter(Boolean);
    head.append(element("strong", "", "Chi tiết các vòng xử lý (" + headParts.join(" · ") + ")"));
    if (filters) head.append(filters);
    section.append(head);
    const validModes = new Set(filters ? ["all", ...kinds.map(([mode]) => mode)] : ["all"]);
    const apply = (mode, opened) => {
      const next = validModes.has(mode) ? mode : "all";
      panel.filters.set(stage, next);
      if (filters) for (const button of filters.children) button.setAttribute("aria-pressed", String(button.dataset.mode === next));
      for (const round of section.querySelectorAll(".gd2-round")) {
        let shown = 0;
        for (const item of round.querySelectorAll("li[data-kind]")) {
          item.hidden = next !== "all" && item.dataset.kind !== next;
          if (!item.hidden) shown += 1;
        }
        round.hidden = shown === 0;
        if (opened && next !== "all" && shown) round.open = true;
      }
    };
    if (filters) {
      for (const [mode, label, count] of [["all", "Tất cả", steps.length], ...kinds]) {
        const button = element("button", "chip gd2-filter-chip", label + " (" + number(count) + ")");
        button.type = "button";
        button.dataset.mode = mode;
        button.dataset.key = stage + "-filter-" + mode;
        button.addEventListener("click", () => apply(mode, true));
        filters.append(button);
      }
    }
    const last = Math.max(...rounds.keys());
    for (const [index, items] of [...rounds].sort((a, b) => a[0] - b[0])) {
      const used = items.filter(step => step.kind === "tool");
      const failed = used.filter(step => step.status === "failed").length;
      const thinking = items.filter(step => step.kind !== "tool" && step.kind !== "message");
      const conclusions = items.filter(step => step.kind === "message");
      const round = element("details", "gd2-round");
      round.dataset.key = stage + "-round-" + index;
      round.open = rounds.size === 1 || index === last && !["published", "done"].includes(progress.status);
      const summary = element("summary");
      summary.append(element("span", "gd2-round-title", "Vòng " + number(index)),
        element("span", "gd2-round-meta" + (failed ? " has-error" : ""), join(
          thinking.length ? number(thinking.length) + " suy luận" : "", conclusions.length ? "Kết luận" : "",
          used.length ? number(used.length) + " công cụ" : "", failed ? number(failed) + " lỗi" : "")),
        element("span", "gd2-round-preview", roundPreviewText(thinking, conclusions, used)));
      const list = element("ol", "steps gd2-round-steps");
      list.append(...items.map(step => traceStep(step, stage)));
      round.append(summary, list);
      section.append(round);
    }
    panel.filters ||= new Map();
    apply(panel.filters.get(stage) || "all", false);
    return section;
  }

  const progressElapsed = progress => {
    const running = runningStates.has(progress.status);
    const end = running ? Date.now() / 1000 : progress.finished_at;
    const quiet = progress.updated_at ? Date.now() / 1000 - progress.updated_at : 0;
    const minutes = progress.started_at && end ? Math.max(0, Math.round((end - progress.started_at) / 6) / 10) : null;
    return join(minutes == null ? "" : number(minutes) + " phút", progress.updated_at ? "cập nhật " + dateTime(progress.updated_at) : "",
      running && quiet > 1200 ? "không có tin mới " + number(Math.round(quiet / 60)) + " phút" : "") || "—";
  };

  function progressNodes(panel, stage, progress) {
    const running = runningStates.has(progress.status);
    const head = element("div", "gd2-progress-head");
    const work = stage === "gd2" ? "GĐ2" : { repair: "Sửa lỗi CI",
      live: staged(panel.dataset.project) ? "Kiểm tra trang" : "Kiểm website thật" }[progress.intent] || "GĐ3";
    const { label, tone } = sessionInfo(progress, stage);
    const pill = deliveryTag(label.startsWith(work) ? label : work + " · " + label, tone);
    head.append(pill, element("strong", "gd2-current-step", join(
      progress.turn ? number(progress.turn) + " vòng" : "", progress.tool_calls_count ? number(progress.tool_calls_count) + " công cụ" : "",
      running ? progress.last_detail : progress.verdict)));
    const kv = element("dl", "kv gd2-kv");
    const elapsed = element("dd", "", progressElapsed(progress));
    elapsed.dataset.elapsed = stage;
    const usage = progress.usage || {};
    const tokenText = usage.tokens_in == null && usage.tokens_out == null ? "—" : formatCompactTokens(usage.tokens_in) + " → " + formatCompactTokens(usage.tokens_out);
    for (const [name, value] of [[progress.status === "queued" ? "Model dự kiến" : "Model", join(progress.provider, progress.model) || "—"],
      ["Ảnh minh chứng", progress.evidence_count == null ? "—" : number(progress.evidence_count) + " ảnh"], ["Thời gian", elapsed],
      ["Token", tokenText], ["Chi phí ước tính", formatCostShort(progress.cost_estimate)]]) {
      kv.append(element("dt", "", name), value instanceof Node ? value : element("dd", "", value));
    }
    const nodes = [head, kv], waits = progress.status === "queued";
    const failed = progress.status === "failed" || progress.error;
    if (failed || progress.result_summary || waits) {
      const banner = element("div", "gd2-feedback-banner");
      banner.dataset.tone = failed ? "error" : tone !== "ok" || /không tái hiện|chưa|vẫn còn/i.test(progress.verdict) ? "warn" : "ok";
      banner.append(element("strong", "", failed ? "Lý do dừng" : waits ? "Lý do chờ" : "Kết quả " + work),
        failed || waits ? element("p", "gd2-summary", progress.error ? reasonText(progress.error) : progress.last_detail || label)
          : resultSummary(progress.result_summary));
      if (failed || waits) nodes.splice(1, 0, banner);
      else nodes.push(banner);
    }
    const pub = progress.publish;
    if (pub) nodes.push(element("p", "batch-note", join(pub.skipped ? "Đã bỏ qua đăng GitHub"
      : pub.commentId ? "Bình luận GitHub #" + pub.commentId : "Đã cập nhật GitHub",
      pub.uploadedImages == null ? "" : number(pub.uploadedImages) + " ảnh")));
    nodes.push(renderTrace(panel, progress, stage));
    return nodes.filter(Boolean);
  }

  function paintProgress(panel, data) {
    const onTicket = panel === agentProgress;
    panel.unreadable = false;
    panel.classList.remove("read-stale");
    if (onTicket) {
      const recovering = sourceErrors.has("progressDetail");
      sourceState("progressDetail", true);
      if (recovering) renderDeliveryNotice();
    }
    panel.data = data;
    panel.querySelector(".progress-error")?.remove();
    panel.readAt = Date.now() / 1000;
    const sessions = [data.gd2, data.gd3];
    panel.nextPoll = sessions.some(item => runningStates.has(item?.status)) ? Date.now() + 2000
      : sessions.some(item => item?.status === "queued") ? Date.now() + 5000 : null;
    const key = JSON.stringify(data);
    for (const node of panel.querySelectorAll("[data-elapsed]")) {
      if (data[node.dataset.elapsed]) setText(node, progressElapsed(data[node.dataset.elapsed]));
    }
    if (panel.progressKey === key) {
      if (onTicket) updateTicketProgress();
      return;
    }
    panel.progressKey = key;
    const opened = new Map([...panel.querySelectorAll("details[data-key]")].map(node => [node.dataset.key, node.open]));
    const active = document.activeElement;
    const focused = panel.contains(active) ? active.dataset.key || active.closest("details[data-key]")?.dataset.key : null;
    const nodes = [];
    if (onTicket) {
      panel.results = [];
      for (const stage of ["gd2", "gd3"]) {
        if (!data[stage]) continue;
        const section = element("section", "ticket-session");
        section.id = "ticket-session-" + stage;
        for (const node of progressNodes(panel, stage, data[stage])) {
          if (node.classList.contains("gd2-feedback-banner")) {
            node.id = stage === "gd2" ? "ticket-analysis" : "ticket-result";
            if (data[stage].status !== "failed" && data[stage].status !== "queued") foldResult(node, stage);
            panel.results.push(node);
          } else section.append(node);
        }
        nodes.push(section);
      }
      if (!nodes.length) nodes.push(element("p", "agent-note", "Chưa có tiến trình GĐ2."));
    } else {
      nodes.push(element("h3", "", "Tiến trình"));
      if (data.gd2) nodes.push(renderStepper(analysisPhases, analysisStep(data.gd2)), ...progressNodes(panel, "gd2", data.gd2));
      else nodes.push(element("p", "agent-note", "Chưa có tiến trình GĐ2."));
    }
    panel.replaceChildren(...nodes);
    if (onTicket) updateTicketProgress();
    for (const node of panel.querySelectorAll("details[data-key]")) {
      if (opened.has(node.dataset.key)) node.open = opened.get(node.dataset.key);
    }
    if (focused) {
      const target = panel.querySelector('[data-key="' + CSS.escape(focused) + '"]');
      (target?.tagName === "DETAILS" ? target.querySelector("summary") : target)?.focus({ preventScroll: true });
    }
  }

  function progressPanel() {
    const panel = element("section", "agent-block gd2-panel");
    panel.setAttribute("aria-label", "Tiến trình của Agent");
    panel.hidden = true;
    return panel;
  }
  // One session per selected ticket, including the PR and Telegram tabs.
  const agentProgress = progressPanel();
  let progressTimer;
  let progressRequest = 0;

  function showProgress(panel, issue, followed, id = ticketProject) {
    const key = ticketKey(id, issue);
    if (panel.dataset.key !== key) {
      panel.dataset.project = id;
      panel.dataset.issue = String(issue);
      panel.dataset.key = key;
      panel.filters = new Map();
      panel.readAt = panel.nextPoll = panel.data = null;
      panel.results = [];
      panel.unreadable = false;
      panel.classList.remove("read-stale");
      panel.progressKey = "";
      panel.replaceChildren(element("p", "agent-note", "Đang tải tiến trình…"));
    }
    panel.hidden = !followed;
    return panel;
  }

  async function readTicketProgress(id, number) {
    if (canDecide(id)) {
      const result = await ticketSource(scopedPath("/api/agent-reports/" + number + "/progress", id));
      const data = result.data;
      if (!result.missing) return data?.number === number && (data.project_id ?? defaultOwnerId()) === id
        ? { ...data, project_id: id } : { failed: true };
    }
    return readGd2Progress(id, number);
  }

  async function readGd2Progress(id, number) {
    // A run can have a GĐ2 session before its Agent report exists.
    const result = await ticketSource("/api/gd2/progress/" + number + "?project=" + encodeURIComponent(id));
    const data = result.data;
    if (result.missing || result.failed) return result;
    if (!data || data.progress === undefined || data.project_id && data.project_id !== id || data.progress && (data.progress.issue_number !== number
        || data.progress.project_id && data.progress.project_id !== id)) return { failed: true };
    return { project_id: id, number, title: data.title, headline: data.headline, issue_url: data.issue_url, original: data.original, gd2: data.progress };
  }

  const journeyLine = panel => panel.closest(".round")?.querySelector("[data-gd2-fallback]"); // the same news, above

  function progressError(panel) {
    panel.querySelector(".progress-error")?.remove();
    const box = ticketProblem("Không tải được tiến trình." + (panel.readAt ? " Lần đọc gần nhất " + dateTime(panel.readAt) + "." : ""),
      () => pollProgress(panel));
    box.classList.add("progress-error");
    if (panel === agentProgress) {
      panel.unreadable = true;
      sourceState("progressDetail", false);
      panel.classList.add("read-stale");
      renderDeliveryNotice();
      updateTicketProgress();
    } else if (panel.readAt) panel.prepend(box);
    else panel.replaceChildren(box);
    panel.nextPoll = Date.now() + 5000;
    const summary = journeyLine(panel);
    if (summary && !panel.readAt) setText(summary, "GĐ2 · Không tải được tiến trình.");
  }

  function scheduleProgressPoll() {
    clearTimeout(progressTimer);
    if (!active || paused || document.hidden) return;
    const panels = [...document.querySelectorAll(".gd2-panel[data-issue]")].filter(panel => panel.nextPoll && !panel.closest("[hidden]"));
    if (!panels.length) return;
    const due = Math.min(...panels.map(panel => panel.nextPoll));
    progressTimer = setTimeout(() => {
      const reads = new Map();
      for (const panel of panels) {
        if (panel.nextPoll && panel.nextPoll <= Date.now() + 100) void pollProgress(panel, reads);
      }
    }, Math.max(0, due - Date.now()));
  }

  async function pollProgress(panel = agentProgress, reads = new Map()) {
    if (!active || document.hidden || !panel.isConnected || panel.closest("[hidden]")) return;
    const { project, issue, key } = panel.dataset;
    const generation = progressRequest, token = {};
    panel.reading = token;
    panel.nextPoll = null;
    if (!reads.has(key)) reads.set(key, readTicketProgress(project, Number(issue)));
    const data = await reads.get(key);
    if (!active || progressRequest !== generation || panel.dataset.key !== key || panel.reading !== token || !panel.isConnected) return;
    if (data.failed || data.missing) progressError(panel);
    else {
      paintProgress(panel, data);
      const summary = journeyLine(panel);
      if (summary) {
        setText(summary, join("GĐ2", progressSummary(data.gd2, summary.dataset.gd2Fallback)));
        if (data.gd2) summary.dataset.tone = sessionInfo(data.gd2).tone;
      }
      if (!data.gd2 && !data.gd3) panel.nextPoll = Date.now() + 5000;
      if (panel === agentProgress && key === selectedKey() && data.state && agentItem?.state !== data.state && !agentTyping()) {
        void refreshAgentReports();
      }
    }
    scheduleProgressPoll();
  }

  function jobImages(item, names) {
    const grid = element("div", "agent-shots");
    for (const [name, title] of names) {
      const figure = element("figure"), link = element("a"), image = element("img");
      image.alt = title;
      image.src = reportPath(item, "/" + name + ".png", name === "live" && item.live_image ? { env: item.live_image } : {});
      image.addEventListener("error", () => link.replaceWith(element("p", "agent-error", "Không tải được ảnh.")), { once: true });
      link.href = image.src;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.append(image);
      figure.append(link, element("figcaption", "agent-note", title));
      grid.append(figure);
    }
    return grid;
  }

  /** What the Agent did, in its own words, with the pictures and the checks the system ran. */
  function checkTime(check) {
    return number(check.seconds) + " giây" + (check.known ? " · " + number(check.known) + " lỗi có sẵn trên mã gốc, bản sửa không thêm lỗi" : "");
  }

  function agentWork(item) {
    const work = item.agent;
    const nodes = [];
    for (const [title, value] of [["Nguyên nhân", work.cause], ["Đã sửa", work.change]]) {
      if (value) nodes.push(element("h3", "", title), element("p", "", value));
    }
    const shots = [["before", "Trước khi sửa"], ["after", "Sau khi sửa"]].filter(([name]) => work.images.includes(name));
    if (shots.length) nodes.push(element("h3", "", "Ảnh cùng một tình huống" + (work.page ? " · " + work.page : "")), jobImages(item, shots));
    if (work.reproduced === false) nodes.push(element("p", "agent-note", join("Chưa tái hiện được tại máy, sẽ kiểm trên trang thử", work.reason)));
    if (work.steps.length) {
      const steps = element("ol", "agent-steps");
      steps.append(...work.steps.map(step => element("li", "", step)));
      nodes.push(element("h3", "", "Các bước tái hiện"), steps);
    }
    if (work.checks.length) {
      nodes.push(element("h3", "", "Kiểm thử hệ thống đã chạy"),
        checkList(work.checks.map(check => [check.ok ? "pass" : "fail", check.name, checkTime(check)])));
    }
    if (item.live_image) nodes.push(jobImages(item, [["live", item.live_image === "master" ? "Trang thật" : "Trang thử"]]));
    if (item.live) {
      const words = { fixed: "Agent đã mở lại website thật: lỗi đã hết.", still: "Agent mở lại website thật: lỗi vẫn còn.",
        unsure: "Agent mở lại website thật nhưng chưa đủ căn cứ kết luận." };
      nodes.push(element("h3", "", "Website thật sau triển khai"), element("p", item.live.verdict === "fixed" ? "agent-ok" : "agent-note",
        words[item.live.verdict] || (item.live.state === "running" ? "Agent đang mở lại website thật." : "Không kiểm được website thật. " + reasonText(item.live.code))));
      if (item.live.note) nodes.push(element("p", "", item.live.note));
      if (item.live.image) nodes.push(jobImages(item, [["live", "Website thật"]]));
    }
    return nodes;
  }

  /** What an approval of this proposal allows, in the words the Owner agrees to. */
  function findingPath(finding, item) {
    const prefix = finding.repo ? finding.repo.toUpperCase() + " · " : "";
    return prefix + "`" + finding.path + "`";
  }

  function approvalText(item) {
    const reply = adminSource(null, item) ? " Ticket tạo từ Admin không gửi phản hồi Telegram."
      : " Sau khi xác minh triển khai và tin gốc, hệ thống gửi phản hồi nếu dự án bật tự gửi. Nếu tắt, Chủ hoặc Người duyệt xem lại và gửi.";
    if (item.bases) return agentCarries(item)
      ? "Agent sửa và kiểm tra trên bản sao riêng, mở PR nháp vào staging và master. Mỗi PR cần duyệt riêng. Chỉ Chủ được merge vào master." + reply
      : "Chưa giao việc. Cần cấp quyền GĐ3 cho đúng đề xuất trước khi Agent sửa mã.";
    if (!agentCarries(item)) return "Agent chỉ sửa các tệp đã nêu trên bản sao riêng và kiểm tra bản vá. Website và GitHub giữ nguyên.";
    const merge = !isOwner() && !identity.merge?.includes(item.project_id)
      ? " Cần Chủ merge." : " PR chỉ tự merge khi dự án cho phép và đủ điều kiện.";
    return (item.native ? "Agent tái hiện lỗi, sửa các tệp đã nêu, chụp ảnh trước và sau, chạy kiểm thử"
      : "Agent sửa các tệp đã nêu và commit") + " rồi tạo PR vào main. Nếu CI lỗi, Agent sửa tiếp tối đa 2 lượt."
      + merge + (item.native ? " Agent mở lại website thật để kiểm tra." : "") + reply;
  }

  /** The words for GĐ2 with answers to pick from. What is written is kept by ticket until it is sent. */
  function answerField(item, onlyAnswer, id) {
    const title = element("label", "", onlyAnswer ? "Câu trả lời hoặc chỉ dẫn của bạn" : "Chỉ dẫn của bạn cho GĐ2");
    const answer = element("textarea");
    answer.id = title.htmlFor = id;
    answer.rows = 3;
    answer.maxLength = 2000;
    answer.placeholder = onlyAnswer ? "Chọn câu có sẵn hoặc viết câu trả lời…" : "Ghi điều cần thay đổi…";
    answer.value = agentNotes.get(reportKey(item)) || "";
    answer.addEventListener("input", () => agentNotes.set(reportKey(item), answer.value));
    const nodes = [title, answer];
    const ready = [...(item.plan?.options || []), ...(!onlyAnswer || item.plan?.options?.length ? [] : item.gd2_state === "failed"
      ? ["Phân tích lại theo các chỉ dẫn trước của tôi."]
      : ["Làm trước phần đã đủ thông tin, phần còn thiếu để sau.", "Tự chọn phương án hợp lý nhất, ghi rõ giả định, rồi đề xuất để tôi duyệt."])];
    if (ready.length) {
      const picks = element("div", "agent-picks");
      picks.setAttribute("role", "group");
      picks.setAttribute("aria-label", "Câu trả lời có sẵn");
      for (const choice of ready) {
        const pick = element("button", "action-btn", choice);
        pick.type = "button";
        pick.addEventListener("click", () => {
          const now = answer.value.trim();
          if (!now.split("\n").includes(choice)) answer.value = (now ? now + "\n" : "") + choice;
          agentNotes.set(reportKey(item), answer.value);
          answer.focus();
        });
        picks.append(pick);
      }
      nodes.unshift(picks);
    }
    return { answer, nodes };
  }

  const answerNote = "Câu trả lời vào thẳng hồ sơ của Agent, không gửi lên Telegram. GĐ2 chạy lại sau khoảng một phút, rồi đề xuất mới chờ bạn duyệt.";

  function reportDecisions(item) {
    const ticket = ownerSelected() && selectedKey() === reportKey(item) && deliveryTicket?.number === item.number ? deliveryTicket
      : deliveryTickets(item.project_id).find(row => row.number === item.number);
    return ticketActions(ticket, item).filter(move => reportSteps.has(move.action) && !move.why).map(move => move.action);
  }

  // Keep the post tied to the revision the Owner read. A lost response is never an invitation to submit again.
  const reportPosts = new Map();
  function reportPost(item) {
    const post = reportPosts.get(reportKey(item));
    return post && post.revision === item.revision && post.state === item.state ? post : null;
  }

  async function sendReport(spec, item, block, status) {
    const key = reportKey(item);
    const post = { revision: item.revision, state: item.state, label: "Đang gửi…" };
    reportPosts.set(key, post);
    block.querySelectorAll("button, textarea").forEach(node => { node.disabled = true; });
    status.className = "agent-note";
    setStatus(status, post.label);
    try {
      const response = await spec.send(spec.payload());
      if (!response) return;
      const reply = await response.json();
      if (reportPosts.get(key) !== post) return;
      if (response.ok && reply.accepted === true) {
        post.label = "Chờ cập nhật báo cáo.";
        const message = spec.accepted(reply);
        if (selectedKey() === key) deliveryToast = { tone: "ok", text: message, ticket: key };
      } else {
        reportPosts.delete(key);
        const error = response.status === 409 ? "Báo cáo đã thay đổi. Hãy xem lại trước khi gửi."
          : deliveryRefusals.get(reply.error) || "Không gửi được. Hãy làm mới báo cáo.";
        if (block.isConnected && response.status !== 409) {
          block.querySelectorAll("button, textarea").forEach(node => { node.disabled = false; });
          status.className = "agent-error";
          setStatus(status, error);
          block.querySelector("textarea")?.focus({ preventScroll: true });
          return;
        }
        if (selectedKey() === key) deliveryToast = { tone: "danger", text: error };
      }
    } catch {
      if (reportPosts.get(key) !== post) return;
      post.label = "Chưa rõ kết quả. Đang kiểm tra lại, không tự gửi lần nữa.";
      if (selectedKey() === key) deliveryToast = { tone: "danger", text: post.label };
    }
    if (selectedKey() === key) {
      agentDetailKey = deliveryKey = "";
      renderDelivery();
      void refreshAgentReports();
    }
  }

  function agentDecision(item, actions) {
    const block = element("div", "agent-approval");
    const onlyAnswer = !actions.includes("approve");
    const field = actions.includes("answer") ? answerField(item, onlyAnswer, "agent-answer") : null;
    const optional = field && !onlyAnswer && !item.plan?.questions?.length ? element("details", "delivery-more") : null;
    if (optional) {
      optional.dataset.key = "adjust-proposal";
      optional.open = Boolean(field.answer.value);
      optional.append(element("summary", "", "Yêu cầu GĐ2 điều chỉnh"), ...field.nodes);
    } else if (field) {
      if (item.plan?.questions?.length) block.append(...richLines(item.plan.questions));
      else if (item.note) block.append(richText("p", "agent-quote", item.note));
      else if (onlyAnswer && gd2Asks.has(item.state)) block.append(element("p", "", gd2Asks.get(item.state)));
      block.append(...field.nodes);
    }
    const buttons = element("div", "delivery-actions");
    const status = element("p", "agent-error");
    status.setAttribute("role", "status");
    status.hidden = true;
    const choose = action => {
      if (deliveryDialog.open || reportPost(item)) return;
      const spec = decisionSpec(action, item, field?.answer);
      const blocked = spec.guard();
      if (blocked || action !== "answer" && field?.answer.value.trim()) {
        setStatus(status, blocked || "Bạn có chỉ dẫn chưa gửi. Gửi cho GĐ2 hoặc xóa chỉ dẫn trước khi tiếp tục.");
        if (optional) optional.open = true;
        field?.answer.focus();
        return;
      }
      if (action === "answer" || action === "refresh") return sendReport(spec, item, block, status);
      openDeliveryDialog(spec);
    };
    const order = ["approve", "answer", "refresh", "reject"].filter(action => actions.includes(action));
    for (const [index, action] of order.entries()) {
      const style = index === 0 ? "delivery-primary" : action === "reject" ? "delivery-danger" : "";
      const parent = action === "answer" && optional ? optional : buttons;
      parent.append(deliveryButton(decisionLabels.get(action), style, () => choose(action), "action-" + action));
    }
    block.append(buttons);
    if (optional) block.append(optional);
    block.append(status);
    if (field) (optional || block).append(element("p", "agent-note", "GĐ2 phân tích lại theo câu trả lời của bạn. Không gửi lên Telegram."));
    return block;
  }

  function executionResult(item) {
    const notes = new Map([
      ["queued", item.bases && !deliveryTicket?.permitted ? "Đã duyệt. Chưa giao việc." : "Đã duyệt. Agent sẽ thực thi khi có lượt trống."],
      ["refreshing", "Đang đợi phân tích lại. Đề xuất mới sẽ cần bạn duyệt."],
      ["executing", "Agent đang sửa và kiểm tra trên bản sao riêng."],
      ["rejected", "Đã từ chối. Agent không sửa mã."],
      ["stale", "Ticket, bản phác thảo hoặc mã nguồn đã thay đổi. Đã dừng thực thi."],
      ["execution-failed", ({
        context: "Không xác minh được ticket và mã nguồn. Đã dừng thực thi.",
        edit: "Agent chưa tạo được thay đổi hợp lệ trong phạm vi đã duyệt.",
        check: "Bản vá chưa vượt qua kiểm tra. Không có tệp để tải.",
        interrupted: "Lượt thực thi bị gián đoạn. Agent không tự chạy lại."
      })[item.reason] || agentReasons.get(item.reason) || "Không thực thi được đề xuất."]
    ]);
    const ready = item.state === "review-ready";
    if (!ready && !notes.has(item.state)) return null;
    const block = agentBlock(ready ? item.agent ? "Bản sửa của Agent" : "Bản sửa chờ kiểm tra" : "Kết quả xử lý", []);
    if (item.decided_at && !item.decision_actor_name) {
      const when = dateTime(item.decided_at);
      const verb = item.state === "rejected" ? "Đã từ chối" : item.state === "refreshing" ? "Đã yêu cầu" : "Đã duyệt";
      block.append(element("p", "agent-note", verb + " lúc " + when));
    }
    if (ready) {
      if (item.agent) block.append(...agentWork(item), element("h3", "", "Thay đổi"));
      if (item.patches) {
        for (const [repo, part] of Object.entries(item.patches)) {
          const download = element("a", "delivery-link", "Tải bản vá " + repo.toUpperCase());
          download.href = reportPath(item, "/changes.patch", { repo });
          const diff = element("pre", "agent-diff", part.patch);
          diff.tabIndex = 0;
          diff.setAttribute("aria-label", download.textContent);
          block.append(element("h3", "", repo.toUpperCase() + " · " + part.changed.join(", ")));
          for (const check of part.checks) block.append(element("p", check.ok ? "agent-ok" : "agent-error",
            check.name + " · " + (check.ok ? "Đạt" : "Chưa đạt") + " · " + checkTime(check)));
          if (repo === "be") block.append(element("p", "agent-note", "Không có bộ kiểm thử BE."));
          block.append(ticketDetails("patch-" + repo, "Xem bản vá " + repo.toUpperCase(), diff, download));
        }
        return block;
      }
      block.append(element("p", "agent-ok", "Bản vá đã áp dụng đúng trên bản sao riêng (" + item.changed.length + " tệp)."));
      const diff = element("pre", "agent-diff", item.patch);
      diff.tabIndex = 0;
      diff.setAttribute("aria-label", "Thay đổi trong bản vá");
      const download = element("a", "", "Tải bản vá");
      download.href = reportPath(item, "/changes.patch");
      download.download = reportKey(item) + ".patch";
      if (item.changed.length) block.append(...richLines(item.changed));
      block.append(ticketDetails("patch", "Xem bản vá", diff, download), element("p", "agent-note", item.agent ? "Website đã được chạy thử trên bản sao riêng với bản sửa này." :
        "Chưa chạy thử website, đẩy mã hay triển khai. Hãy kiểm tra thay đổi trước khi sử dụng."));
    } else {
      block.append(element("p", "", notes.get(item.state)));
      if (item.note && item.state === "execution-failed") block.append(element("p", "agent-quote", item.note));
    }
    return block;
  }

  const reportStates = new Map([
    ["new", ["Chờ phân tích", "hold"]], ["queued", ["Đã duyệt, chờ sửa mã", "hold"]], ["executing", ["Đang sửa mã", "run"]],
    ["cancelling", ["Đang hủy", "hold"]], ["cancelled", ["Đã hủy", "idle"]],
    ["review-ready", ["Chờ kiểm tra bản vá", "need"]], ["rejected", ["Đã từ chối đề xuất", "idle"]],
    ["stale", ["Đề xuất đã cũ", "danger"]], ["execution-failed", ["Agent gặp lỗi", "danger"]],
    ["refreshing", ["Chờ phân tích lại", "hold"]], ["waiting-gd2", ["Chờ phân tích", "hold"]],
    ["running", ["Đang phân tích", "run"]], ["retry", ["Chờ thử lại", "hold"]],
    ["awaiting-approval", ["Chờ duyệt đề xuất", "need"]], ["closed", ["Ticket đã đóng", "idle"]],
    ["held", ["Tạm dừng để kiểm tra", "danger"]], ["waiting-model", ["Cần chọn model", "need"]],
    ["model-blocked", ["Model không khả dụng", "danger"]], ["gd2-unclear", ["Cần bổ sung thông tin", "need"]],
    ["needs-human", ["Cần bổ sung thông tin", "need"]], ["invalid", ["Không đọc được báo cáo", "danger"]]
  ]);
  // Bare URLs always refer to the original owner, regardless of the current filter.
  const feeds = new Map();
  const defaultOwnerId = () => isOwner() ? String(boardSource?.report_project ?? 1498903305)
    : projectCatalog.find(p => p.owner_decisions)?.id || identity.projects?.[0] || "";
  // A bare issue number predates the project switcher and always belongs to Microbig.
  const legacyTicketProject = () => isOwner() ? defaultOwnerId() : "1498903305";
  const ownerId = () => canDecide(ticketScope()) ? ticketScope() : defaultOwnerId();
  const feed = (id = ownerId()) => (view === "overview" ? overviewFeeds : feeds).get(id);
  const reportsFor = id => feed(id)?.reports?.items || [];
  const shipFor = id => feed(id)?.delivery;
  const reportProject = () => projectById(ownerId());
  const reportName = (id = ownerId()) => projectById(id)?.project_name || feed(id)?.reports?.project_name || "dự án xử lý ticket";
  const ticketKey = (id, number) => id + "-" + number;
  const reportKey = item => ticketKey(item.project_id ?? defaultOwnerId(), item.number);
  const canDecide = id => Boolean(projectById(id)?.owner_decisions);
  const staged = id => Boolean(projectById(id)?.release_repos);
  const projectBody = id => isOwner() && id === defaultOwnerId() ? {} : { project: id };
  const scopedPath = (path, id, fields = {}) => {
    const query = new URLSearchParams({ ...projectBody(id), ...fields }).toString();
    return path + (query ? "?" + query : "");
  };
  const reportPath = (item, suffix, fields) => scopedPath("/api/agent-reports/" + item.number + suffix,
    item.project_id ?? defaultOwnerId(), fields);
  const feedError = (name, id) => id === defaultOwnerId() ? name : name + ":" + id;
  const inScope = id => activeProjectId === "all" || activeProjectId === id;
  let ticketProject = null;
  const selectedKey = () => ticketProject && agentNumber ? ticketKey(ticketProject, agentNumber) : null;
  const ownerSelected = () => canDecide(ticketProject);
  const sourceErrors = new Map();
  const sourceTimes = new Map();
  let agentNumber = null;
  let agentRequest = 0;
  let agentTimer;
  let agentListKey = "";
  let agentDetailKey = "";
  let agentItem = null;
  let agentWanted = null; // the ticket an address asks for, until it is known in which area it is
  const agentRefreshBtn = $("agent-refresh");
  let agentRefreshCount = 0;
  function stopAgentReports() {
    if (manualDialog.open) manualDialog.close();
    if (manualReview.open) manualReview.close();
    agentItem = ticketProject = null;
    agentRefreshCount = 0;
    delete agentRefreshBtn.dataset.loading;
    agentRefreshBtn.removeAttribute("aria-busy");
    for (const key of ["reportDetail", "shipDetail", "progressDetail", "history"]) sourceErrors.delete(key);
    agentWanted = null;
    clearTimeout(agentTimer);
    stopTicketReads();
    agentRequest++;
    agentDashboard.hidden = true;
    agentDashboard.classList.remove("show-agent");
    agentNumber = null;
    agentBody.replaceChildren();
    agentList.replaceChildren();
    agentDetailKey = agentListKey = "";
    setStatus($("agent-status"), "");
    closeDelivery();
  }

  function reportInfo(item) {
    if (manualLane(item) === "mine") return { label: "Chờ bạn xác nhận", tone: "need" };
    if (manualLane(item) === "confirm") return { label: "Chờ phân tích", tone: "run" };
    const state = item.state;
    if (state === "closed") {
      const c = item.closure;
      if (c?.reason === "completed") {
        const pr = c.prs?.[0];
        return { label: pr ? "Đã xử lý · PR #" + pr.number : "Đã xử lý", tone: "ok" };
      }
      if (c?.reason === "not_planned") return { label: "Đã đóng, không làm", tone: "idle" };
      if (c?.reason === "duplicate") return { label: "Đã đóng, trùng lặp", tone: "idle" };
      if (c?.prs?.length) return { label: "Đã xử lý · PR #" + c.prs[0].number, tone: "ok" };
      return { label: "Ticket đã đóng", tone: "idle" };
    }
    if (state === "waiting-gd2") {
      const status = item.gd2_state;
      if (status === "quota") return sessionInfo({ status: "queued", last_action: "quota" });
      if (sessionStates.has(status)) return sessionInfo({ status });
    }
    if (state === "gd2-unclear" && item.idle) return { label: "Chưa cần sửa mã", tone: "idle" };
    if (state === "review-ready" && item.native) return { label: "Đã có bản sửa", tone: "ok" };
    if (state === "awaiting-approval" && item.actions?.includes("refresh") && !item.actions.includes("approve")) {
      return { label: "Cần phân tích lại", tone: "need" };
    }
    const queued = item.line?.stage === "gd3" && !item.line.running && !cancelling(state);
    const [label, tone] = reportStates.get(queued ? "queued" : state) || ["Chưa xác định", "idle"];
    return { label, tone };
  }

  function reportState(value, item) {
    const { label, tone } = reportInfo({ ...item, state: value });
    return deliveryTag(label, tone);
  }

  const ticketUpdated = card => card.at ? "Cập nhật " + dateTime(card.at) : "Chưa có giờ cập nhật";

  function ticketStamp(card) {
    const since = card.at ? ago(card.at) : "";
    const stamp = element("span", "agent-note", since ? since === "vừa xong" ? since : since + " trước" : "—");
    stamp.title = ticketUpdated(card);
    return stamp;
  }

  // Every card and list row starts with the same three rows, so numbers, times and statuses line up.
  function cardHead(card) {
    const head = element("span", "card-head"), tag = deliveryTag(card.label, card.tone), title = element("strong", "", card.title);
    head.append(element("b", "", "#" + card.number));
    if (activeProjectId === "all") {
      const project = element("span", "card-project", projectName(card));
      project.title = project.textContent;
      head.append(project);
    }
    head.append(ticketStamp(card));
    tag.title = card.label;
    title.title = card.title;
    return [head, tag, title];
  }

  function cardContent(card, index) {
    const nodes = cardHead(card);
    if (card.detail && card.detail !== card.title) nodes.push(element("span", "agent-note", card.detail));
    const step = card.place === "done" ? "" : deliverySteps[card.step - 1];
    const place = index === 0 ? "Việc kế tiếp" : index > 0 ? "Thứ " + (index + 1) + " trong hàng" : step;
    if (place || card.hint) {
      const foot = element("span", "board-foot");
      if (place) foot.append(element("span", index === 0 ? "board-next" : "", place));
      if (card.hint) foot.append(element("span", "board-hint", card.hint + "\u00a0›"));
      nodes.push(foot);
    }
    return nodes;
  }

  function renderReports(cards) {
    const key = JSON.stringify([cards, activeProjectId, selectedKey()]);
    if (agentListKey === key) return;
    agentListKey = key;
    const nodes = [];
    for (const [title, mine] of [["Cần bạn", true], ["Ticket khác", false]]) {
      const rows = cards.filter(card => card.mine === mine).sort(ticketOrder);
      if (!rows.length) continue;
      const heading = element("li", "delivery-group");
      heading.append(element("h3", "", title + " (" + rows.length + ")"));
      nodes.push(heading);
      for (const card of rows) {
        const button = element("button");
        button.type = "button";
        button.dataset.key = card.key;
        button.setAttribute("aria-current", String(card.key === selectedKey()));
        button.append(...cardContent(card, card.line ? card.queueIndex : -1));
        const row = element("li");
        row.append(button);
        nodes.push(row);
      }
    }
    redraw(agentList, nodes);
  }

  const ticketScope = () => ticketProject || activeProjectId;
  const hasDelivery = () => Boolean(shipFor() && !readOnlyScope() && supportsStage(ownerId(), "gd3"));
  const readOnlyScope = () => ticketScope() !== "all" && !canDecide(ticketScope());

  let ticketReads = new AbortController();
  function stopTicketReads() {
    ticketReads.abort();
    ticketReads = new AbortController();
    clearTimeout(progressTimer);
    progressRequest++;
  }

  async function ticketSource(path, signal = ticketReads.signal) {
    try {
      const result = await request(path, { signal: AbortSignal.any([signal, AbortSignal.timeout(8000)]) });
      if (result?.status === 404) return { missing: true };
      if (result?.status === 403) return { failed: true, reason: readFailure(result).reason };
      if (result?.ok) return { data: await result.json() };
    } catch { /* The other sources are independent. */ }
    return { failed: true };
  }

  function setBoardSource(data) {
    boardSource = data;
    for (const row of data.projects) seenProjects.set(projectId(row), row.project_name);
    rebuildProjectCatalog();
  }

  function sourceTimeKey(name) {
    const scope = name.endsWith("Detail") ? selectedKey()
      : name === "board" ? projectId(boardSource?.items[0] || {}) : defaultOwnerId();
    return name + ":" + scope;
  }

  function sourceState(name, ok, read = true, reason = "") {
    if (ok) {
      sourceErrors.delete(name);
      if (read) sourceTimes.set(sourceTimeKey(name), Date.now() / 1000);
    } else sourceErrors.set(name, reason);
    return ok;
  }

  async function currentPerson(signal, fresh) {
    if (isOwner()) return true;
    const response = await request("/api/me", { signal });
    if (!response?.ok || !fresh()) return false;
    const latest = await response.json();
    if (!fresh()) return false;
    if (["role", "projects", "merge", "name", "csrf_token"].some(key => JSON.stringify(latest[key]) !== JSON.stringify(identity[key]))) {
      resetOverview();
      location.reload();
      return false;
    }
    return true;
  }

  async function readTicketSources(fresh, onPage, signal = ticketReads.signal) {
    if (!isOwner() && !await currentPerson(signal, fresh)) return;
    const read = id => Promise.all(["/api/agent-reports", "/api/delivery"].map(path => ticketSource(scopedPath(path, id), signal)));
    const primaryAllowed = isOwner() || canDecide(defaultOwnerId());
    const [original, board] = await Promise.all([primaryAllowed && read(defaultOwnerId()), ticketSource("/api/gd2/progress?board=1", signal),
      switcherProjectRequest?.promise]);
    if (!fresh()) return;
    const validBoard = Array.isArray(board.data?.projects) && Array.isArray(board.data.items);
    if (validBoard) {
      const data = board.data;
      if (data.records_incomplete && boardSource) {
        const freshKeys = new Set(data.items.map(row => ticketKey(projectId(row), row.number)));
        data.items.push(...boardSource.items.filter(row => !freshKeys.has(ticketKey(projectId(row), row.number))));
      }
      setBoardSource(data);
    }
    sourceState("board", validBoard && !board.data.records_incomplete, true, board.reason);
    const primary = defaultOwnerId();
    const owners = [...(primaryAllowed ? [primary] : []), ...projectCatalog.filter(p => p.owner_decisions && p.id !== primary).map(p => p.id)];
    const sources = await Promise.all(owners.map(id => id === primary ? original : read(id)));
    if (!fresh()) return;
    for (const id of feeds.keys()) if (!owners.includes(id)) feeds.delete(id);
    sources.forEach(([reports, ship], index) => {
      const id = owners[index], state = feed(id) || {};
      feeds.set(id, state);
      const belongs = row => row && (row.project_id === id || !row.project_id && id === primary);
      const scoped = row => ({ ...row, project_id: id });
      if (sourceState(feedError("reports", id), belongs(reports.data) && Array.isArray(reports.data.items)
          && reports.data.items.every(belongs), true, reports.reason)) {
        state.reports = { ...reports.data, items: reports.data.items.map(scoped) };
        if (onPage && !state.saving) state.order = isOwner() ? reports.data.order ?? null : null;
      } else state.order = null;
      const overview = ship.data?.overview;
      if (sourceState(feedError("delivery", id), typeof ship.data?.configured === "boolean"
          && (!ship.data.configured || belongs(ship.data))
          && (!overview || Array.isArray(overview.tickets) && overview.tickets.every(belongs)), !ship.data?.stale, ship.reason)) {
        state.delivery = !ship.data.configured ? null : !overview && state.delivery
          ? { ...state.delivery, stale: true } : ship.data;
        if (overview) overview.tickets = overview.tickets.map(scoped);
      } else if (state.delivery) state.delivery = { ...state.delivery, stale: true };
    });
    if (!onPage && projectData) { paintProjectDelivery(); paintReadTimes(); }
    settlePending();
    if (!projectById(primary)) rebuildProjectCatalog();
    paintTicketCount();
  }

  function renderAgentScope() {
    const id = ticketScope(), outside = readOnlyScope();
    const name = projectById(id)?.project_name || "Dự án này";
    $("agent-scope").hidden = !outside || (!isOwner() && !identity.projects.includes(id));
    if (outside) setText($("agent-scope-text"), supportsStage(id, "gd2")
      ? name + " · Chỉ xem GĐ2. Dự án này không có GĐ3, duyệt hoặc hủy ticket."
      : name + " · Chưa có báo cáo Agent cho dự án này.");
    const names = (feed()?.reports?.off || []).map(stage => stageNames[stage]).filter(Boolean);
    $("stages-off").hidden = outside || !names.length;
    $("stages-off").querySelector("a").href = "#secrets/projects/" + ownerId();
    setText($("stages-off-text"), names.join(" và ") + " đang tắt cho " + reportName() + ", ticket mới chờ đến khi bạn bật lại.");
  }

  function changeBoardProject() {
    boardSelection = boardAsk = boardUndo = null;
    deliveryKey = deliveryToast = "";
    if (deliveryArea !== "overview") setDeliveryArea("overview", null);
    else renderDelivery();
  }

  $("board-project").addEventListener("change", event => selectProject(event.target.value));
  $("agent-scope-clear").addEventListener("click", () => {
    selectProject("all");
    $("board-project").focus();
  });

  function openAgentAddress(match) {
    const number = Number(match[2]) || null;
    if (!number) {
      const origin = history.state?.ticketBoard;
      if (origin) {
        selectProject(origin.project, { reload: false });
        boardPosition = origin.position;
        boardCardLeft = origin.key;
      }
      setDeliveryArea("overview", null, null, true);
      return;
    }
    const id = match[1] || legacyTicketProject();
    if (!inScope(id)) selectProject("all", { reload: false });
    setDeliveryArea("ticket", number, id, true);
    agentWanted = { legacyAddress: isOwner() && !match[1] };
  }

  // The Agent writes Markdown. It is drawn with DOM nodes only, never as HTML.
  function richText(tag, className, text) {
    const node = element(tag, className);
    appendInlineMarkdown(node, String(text));
    return node;
  }

  function richLines(lines, ordered = false) {
    if (lines.length < 2) return lines.map(line => richText("p", "", line));
    const list = element(ordered ? "ol" : "ul", "rich-list");
    list.append(...lines.map(line => richText("li", "", line)));
    return [list];
  }

  /** "- **Trang:** …" lines become labelled rows, the conclusion first. */
  function resultSummary(text) {
    const box = element("dl", "gd2-result");
    const rows = String(text).split("\n").map(line => line.trim()).filter(Boolean).map(line => {
      const found = /^(?:[-*•]\s+)?\*\*([^*:]{1,40})(?::\*\*|\*\*\s*:)\s*(.+)$/.exec(line);
      return found ? [found[1].trim().replace(/^Kết luận ngắn$/i, "Kết luận"), found[2]] : ["", line.replace(/^[-*•]\s+/, "")];
    });
    rows.sort((a, b) => (b[0] === "Kết luận") - (a[0] === "Kết luận"));
    for (const [label, value] of rows) {
      const row = element("div");
      if (label) row.append(element("dt", "", label));
      row.append(richText("dd", "", value));
      box.append(row);
    }
    return box;
  }

  function agentBlock(title, lines) {
    const block = element("section", "agent-block");
    block.append(element("h3", "", title));
    for (const line of lines) block.append(richText("p", "", line));
    return block;
  }

  const ticketTitle = item => item?.headline || item?.title;

  function ticketHeading(id, number, ticket, url) {
    const title = ticketTitle(ticket);
    const top = element("div", "ticket-title");
    const heading = element("h2", "", "#" + number + (title && title !== "Ticket #" + number ? " · " + title : ""));
    if (ticket?.headline) heading.title = ticket.title;
    heading.tabIndex = -1;
    heading.setAttribute("aria-describedby", "ticket-state");
    top.append(heading);
    if (githubIssue(id, number, url)) {
      const link = element("a", "delivery-link", "GitHub");
      link.href = url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      top.append(document.createTextNode("\u00a0"), link);
    }
    top.append(element("p", "agent-note", reportName(id)));
    return top;
  }

  function decisionText(name, action, at) {
    const verb = { approve: "duyệt", reject: "từ chối", answer: "trả lời GĐ2", refresh: "yêu cầu phân tích lại",
      cancel: "hủy ticket", rework: "yêu cầu sửa lại" };
    return (name || "Chủ (phiên cũ)") + " " + (verb[action] || "xử lý") + " lúc " + dateTime(at);
  }

  function ticketDetails(key, title, ...parts) {
    const box = element("details", "delivery-card");
    box.dataset.key = key;
    box.append(element("summary", "", title), ...parts.filter(Boolean));
    return box;
  }

  // Keep conclusions and recommendations readable. Move whole nodes so formatted text and links survive.
  function foldResult(node, stage) {
    const list = node.querySelector(".gd2-result");
    if (!list || list.children.length < 4 && list.textContent.length < 480) return;
    const rest = element("dl", "gd2-result");
    for (const [i, row] of [...list.children].entries()) {
      if (i && !/kết luận|đề xuất|khuyến nghị/i.test(row.querySelector("dt")?.textContent || "")) rest.append(row);
    }
    if (rest.childElementCount) node.append(ticketDetails("result-" + stage, "Xem toàn bộ kết quả", rest));
    else if (list.textContent.length > 480) {
      const brief = list.textContent.slice(0, 320).replace(/\s+\S*$/, "");
      list.replaceWith(element("p", "", brief + "…"));
      node.append(ticketDetails("result-" + stage, "Xem toàn bộ kết quả", list));
    }
  }

  function appendSourceImages(block, source, id, issue, url) {
    const links = element("div", "delivery-actions");
    const repo = projectById(id)?.repo;
    for (const image of Array.isArray(source?.images) ? source.images : []) {
      if (!image || typeof image.url !== "string") continue;
      const release = /^https:\/\/github\.com\/([\w.-]+\/[\w.-]+)\/releases\/download\/[\w-][\w.-]*\/[\w.-]+\.(?:png|jpe?g|webp)$/i.exec(image.url);
      if (!/^https:\/\/github\.com\/user-attachments\/assets\/[a-f0-9-]{36}$/i.test(image.url)
          && !(release && repo && release[1].toLowerCase() === repo.toLowerCase())) continue;
      const link = element("a", "delivery-link", image.label || "Ảnh gốc");
      link.href = image.url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      links.append(link);
    }
    if (!links.childElementCount && source?.has_image && githubIssue(id, issue, url)) {
      const link = element("a", "delivery-link", "Xem ảnh gốc trên GitHub");
      link.href = url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      links.append(link);
    }
    if (links.childElementCount) block.append(links);
  }

  function requestBlock(source, item, url) {
    const block = agentBlock("Yêu cầu gốc", []);
    block.id = "ticket-source";
    if (source?.text) block.append(element("p", "delivery-quote", source.text));
    else if (item?.title) block.append(richText("p", "", item.title));
    else return null;
    appendSourceImages(block, source, ticketProject, agentNumber, url);
    if (source?.message_id) block.append(element("p", "agent-note", join(sourceName(source),
      source.topic_id ? "Topic " + source.topic_id : "", "Tin " + source.message_id)));
    return block;
  }

  function renderAgentReport(item, content, tech, impact) {
    const plan = item.plan;
    if (plan) {
      const summary = agentBlock("Kết luận", []);
      summary.id = "ticket-proposal";
      if (plan.summary?.length > 480) {
        summary.append(richText("p", "", plan.summary.slice(0, 320).replace(/\s+\S*$/, "") + "…"),
          ticketDetails("summary", "Đọc hết kết luận", richText("p", "", plan.summary)));
      } else summary.append(richText("p", "", plan.summary));
      if (plan.proposed?.length) {
        summary.append(element("h3", "", "Agent đề xuất"), ...richLines(plan.proposed.slice(0, 3), true));
        if (plan.proposed.length > 3) {
          const more = richLines(plan.proposed.slice(3), true);
          more[0].start = 4;
          summary.append(ticketDetails("proposal", "Xem thêm " + (plan.proposed.length - 3) + " bước", ...more));
        }
      }
      if (plan.questions?.length && !reportDecisions(item).includes("answer")) {
        summary.append(element("h3", "", "Cần xác nhận"), ...richLines(plan.questions));
      }
      content.append(summary);
      if (item.gd2_sha && item.gd2_sha !== item.main) {
        tech.append(element("p", "agent-note", "GĐ2 dùng bản " + short(item.gd2_sha) + ". Agent đã đối chiếu lại trên main."));
      }
    }
    const execution = executionResult(item);
    if (execution) {
      if (["executing", "execution-failed", "review-ready", "stale"].includes(item.state)) execution.id = "ticket-patch";
      if (["queued", "refreshing", "executing", "rejected"].includes(item.state)) {
        content.append(ticketDetails("last-decision", "Quyết định gần nhất", execution));
      } else content.append(execution);
    }
    const attempt = item.attempts > 1 ? " · lần " + item.attempts : "";
    const log = agentBlock("Nhật ký gọi công cụ" + attempt, []);
    log.hidden = Boolean(item.native) && !item.tools.length;
    if (!item.tools.length) log.append(element("p", "agent-note", "Chưa có lần gọi công cụ nào."));
    for (const [index, call] of item.tools.entries()) {
      if (index === item.analysis_calls) log.append(element("h3", "", "Thực thi"));
      const row = element("div", "agent-tool");
      const ok = call.status === "ok";
      const label = ok ? "Thành công" : call.status === "rejected" ? "Bị từ chối" : "Lỗi";
      row.append(element("code", "", call.tool), element("span", ok ? "agent-ok" : "agent-error", label),
        element("span", "", call.ms === 0 ? "< 1 ms" : number(call.ms) + " ms"));
      const range = call.start > 0 ? " · dòng " + call.start + "–" + call.end : "";
      if (call.path) row.append(element("small", "", call.path + range));
      log.append(row);
    }
    if (isOwner()) tech.append(log);
    if (plan) {
      if (plan.ui) {
        const block = agentBlock("Phác thảo giao diện", []);
        const image = element("img");
        image.alt = plan.screen;
        image.src = reportPath(item, "/preview.png");
        image.addEventListener("error", () => image.replaceWith(element("p", "agent-error", "Không tải được ảnh.")), { once: true });
        const open = element("a", "", "Xem ảnh lớn");
        open.href = image.src;
        open.target = "_blank";
        open.rel = "noopener noreferrer";
        block.append(image, open, element("p", "agent-note", "Bản phác thảo giúp bạn đối chiếu đề xuất."));
        content.append(block);
      }
    }
    if (plan?.findings?.length) {
      const files = agentBlock("Tệp liên quan", []);
      for (const finding of plan.findings) {
        files.append(richText("p", "", findingPath(finding, item)), richText("p", "agent-note", finding.observation));
      }
      content.append(files);
    }
    appendTicketImpact(content, impact);
    if (plan?.checks?.length) content.append(ticketDetails("checks", "Cách kiểm thử", ...richLines(plan.checks)));
  }

  function appendTicketImpact(content, row) {
    if (!row) return;
    const section = impactSection([row]);
    if (row.hits.length || row.nearby.length) {
      const holder = element("div", "ticket-impact");
      holder.append(section);
      content.append(holder);
    } else {
      const title = section.querySelector("h3");
      const box = ticketDetails("impact", title.textContent, section);
      title.remove();
      box.classList.add("ticket-impact");
      content.append(box);
    }
  }

  function ticketTechnical(ticket, report) {
    const details = ticketDetails("technical", "Chi tiết kỹ thuật");
    const meta = [];
    if (ticket?.auto) meta.push("GĐ3 · merge " + (ticket.auto.merge ? "được ủy quyền" : "thủ công")
      + (adminSource(ticket, report) ? "" : ", " + (ticket.auto.send ? "tự gửi" : "duyệt phản hồi")));
    if (report?.main || ticket?.report?.main) meta.push("main @ " + short(report?.main || ticket.report.main));
    if (report?.chat_id) meta.push("Nhóm " + report.chat_id);
    if (meta.length) details.append(element("p", "agent-note", meta.join(" · ")));
    for (const [repo, sha] of Object.entries(report?.bases || {})) {
      details.append(element("p", "agent-note", repo.toUpperCase() + " · master @ " + short(sha)));
    }
    for (const pull of ticket?.pr || []) details.append(element("p", "agent-note", join("PR #" + pull.number,
      "Head " + short(pull.head_sha), "Head đã duyệt " + short(pull.approved_head), "main @ " + short(pull.base_sha),
      pull.merge_sha ? "SHA merge " + short(pull.merge_sha) : "")));
    for (const cell of releaseCells(ticket) || []) details.append(element("p", "agent-note", join(cell.repo.toUpperCase(),
      cell.target, "PR #" + cell.pr, "Nguồn " + short(cell.head_sha), "Nền " + short(cell.base_sha),
      cell.merge_sha ? "Bản gộp " + short(cell.merge_sha) : "", cell.run_id ? "Lần dựng #" + cell.run_id + " · Lượt " + (cell.attempt || "chưa rõ") : "")));
    const planned = element("p", "agent-note");
    planned.id = "ticket-planned";
    details.append(planned, agentProgress);
    return details;
  }

  function plannedModels(report, data) {
    const lines = [];
    // The choice saved with a report is a plan, never proof of which provider actually processed it.
    if (report && !data?.gd2 && !report.progress?.includes("gd2") && !report.plan && !report.analysis_calls) {
      const model = report.models?.analysis ? describeModel(report.models.analysis) : join(report.model, report.effort);
      if (model) lines.push("Phân tích dự kiến " + model);
    }
    if (report?.models?.execution && !data?.gd3 && !report.progress?.includes("gd3")
        && !report.execution_verified && !["executing", "review-ready", "execution-failed"].includes(report.state)) {
      lines.push("Thực thi dự kiến " + describeModel(report.models.execution));
    }
    return lines.join(" · ");
  }

  function ticketProblem(text, retry) {
    const box = element("div", "delivery-notice");
    box.dataset.tone = "danger";
    box.setAttribute("role", "alert");
    box.append(element("p", "", text));
    if (retry) box.append(deliveryButton("Thử lại", "", retry, "retry-ticket"));
    return box;
  }

  function updateDecisionDock() {
    const card = $("ticket-decision"), viewport = window.visualViewport;
    const typing = document.activeElement?.matches("textarea, input, [contenteditable]") ||
      viewport && viewport.height + 100 < window.innerHeight;
    $("decision-dock").hidden = !card || agentDashboard.hidden || !agentNumber || !matchMedia("(max-width: 767px)").matches
      || typing || deliveryDialog.open || !card.querySelector("button:not(:disabled)")
      || card.getBoundingClientRect().bottom > Math.max(0, agentDashboard.getBoundingClientRect().top);
  }

  $("decision-jump").addEventListener("click", () => showTicketPart("ticket-decision"));
  agentDashboard.addEventListener("scroll", updateDecisionDock, { passive: true });
  window.addEventListener("resize", updateDecisionDock);
  window.visualViewport?.addEventListener("resize", updateDecisionDock);
  document.addEventListener("focusin", updateDecisionDock);
  document.addEventListener("focusout", () => requestAnimationFrame(updateDecisionDock));

  function closureBanner(report, url) {
    if (report?.state !== "closed" || !report.closure) return null;
    const c = report.closure;
    const p = element("p", "ticket-closure");
    p.id = "ticket-closure";
    p.dataset.tone = c.reason === "completed" || c.prs?.length ? "ok" : "idle";
    const addSep = () => { if (p.childNodes.length) p.append(document.createTextNode(" · ")); };
    const lead = c.reason === "not_planned" ? "Đã đóng, không làm"
      : c.reason === "duplicate" ? "Đã đóng, trùng lặp" : "Đã xử lý ngoài Agent";
    p.append(document.createTextNode(lead));
    const repo = projectById(report.project_id)?.repo;
    for (const pr of c.prs || []) {
      if (!Number.isSafeInteger(pr?.number) || pr.number <= 0) continue;
      addSep();
      const match = typeof pr.url === "string" && /^https:\/\/github\.com\/([\w.-]+\/[\w.-]+)\/pull\/([1-9]\d*)$/i.exec(pr.url);
      const prUrl = match && Number(match[2]) === pr.number && (!repo || match[1].toLowerCase() === repo.toLowerCase()) ? pr.url : "";
      if (prUrl) {
        const a = element("a", "delivery-link", "PR #" + pr.number);
        a.href = prUrl;
        a.target = "_blank";
        a.rel = "noopener noreferrer";
        if (pr.title) a.title = pr.title;
        p.append(a);
      } else {
        p.append(document.createTextNode("PR #" + pr.number));
      }
      p.append(document.createTextNode(" đã merge" + (pr.merged_at ? " " + shortClockDate(pr.merged_at) : "")));
    }
    if (c.at > 0) {
      addSep();
      if (githubIssue(report.project_id, report.number, url)) {
        const a = element("a", "delivery-link", "Issue");
        a.href = url;
        a.target = "_blank";
        a.rel = "noopener noreferrer";
        p.append(a, document.createTextNode(" đóng " + shortClockDate(c.at)));
      } else {
        p.append(document.createTextNode("Issue đóng " + shortClockDate(c.at)));
      }
    }
    return p;
  }

  function updateTicketProgress() {
    if (agentProgress.dataset.key !== selectedKey() || !$("ticket-state")) return;
    const data = agentProgress.hidden ? null : agentProgress.data;
    const info = ticketStatus(deliveryTicket, agentItem, data);
    $("ticket-decision").dataset.tone = info.tone;
    setText($("ticket-state"), info.label);
    $("ticket-state").dataset.tone = info.tone;
    if (!deliveryTicket && !agentItem) {
      const task = $("ticket-decision").querySelector(".ticket-task") || element("p", "ticket-task");
      setStatus(task, nextExplanation(null, null, []));
      if (!task.isConnected) $("ticket-decision").append(task);
    }
    const results = $("ticket-results");
    const gd2Late = Boolean(agentItem?.state === "closed" && agentItem.closure?.at > 0
      && data?.gd2?.started_at > agentItem.closure.at);
    const lateText = "GĐ2 chạy sau khi ticket đã đóng, nên không còn thấy lỗi.";
    const nodes = agentProgress.hidden ? [] : agentProgress.results.filter(node => {
      // The same GĐ2 conclusion can be present in both the proposal and the session.
      const rows = node.querySelectorAll(".gd2-result dd");
      return !(node.id === "ticket-analysis" && !gd2Late && rows.length === 1 && !node.querySelector("details")
        && rows[0].textContent.trim() === agentItem?.plan?.summary?.trim());
    });
    results.classList.toggle("read-stale", Boolean(!agentProgress.hidden && agentProgress.unreadable));
    if (results.childElementCount !== nodes.length || nodes.some((node, i) => results.children[i] !== node)) {
      const opened = new Set([...results.querySelectorAll("details[open]")].map(node => node.dataset.key));
      const focused = results.contains(document.activeElement) && document.activeElement.closest("details")?.dataset.key;
      results.replaceChildren(...nodes);
      for (const section of results.querySelectorAll("details")) {
        if (opened.has(section.dataset.key)) section.open = true;
        if (focused === section.dataset.key) section.querySelector("summary").focus({ preventScroll: true });
      }
    }
    const analysis = results.querySelector("#ticket-analysis");
    const lateHost = analysis || results;
    const existingLate = results.querySelector(".gd2-late-note");
    if (gd2Late) {
      if (!existingLate || existingLate.parentElement !== lateHost) {
        existingLate?.remove();
        const note = element("p", "agent-note gd2-late-note", lateText);
        if (analysis?.firstElementChild) analysis.firstElementChild.after(note);
        else lateHost.prepend(note);
      }
    } else existingLate?.remove();
    setStatus($("ticket-planned"), plannedModels(agentItem, data));
    paintTicketSteps(deliveryTicket, agentItem, data, info);
    updateDecisionDock();
  }

  function renderTicketFrame(ticket, report, fallback, impact) {
    const id = selectedKey(), same = agentBody.dataset.ticket === id;
    const followed = !ticket && !report || Boolean(report?.progress?.length);
    showProgress(agentProgress, agentNumber, followed);
    const data = followed ? agentProgress.data : null;
    const key = JSON.stringify([id, deliveryArea, ticket, report, fallback, impact, deliveryToast, deliveryPending.get(id),
      report && reportPost(report), report && agentCarries(report), ticketActions(ticket, report, true), deliveryPolicy(),
      deliveryOverview()?.gates, deliveryOverview()?.alerts, shipFor(ticketProject)?.stale, [...sourceErrors],
      deliveryToast && boardCards().filter(row => row.mine).map(row => row.key)]);
    if (same && (agentDetailKey === key || agentTyping())) {
      if (agentDetailKey !== key) deliveryKey = ""; // Apply the refresh on the next poll after typing.
      updateTicketProgress();
      return;
    }
    const opened = new Map(), active = document.activeElement;
    const focus = same && agentBody.contains(active) && (active.id || active.dataset.key || active.closest("details")?.dataset.key);
    const scroll = [ticketPane.scrollTop, agentDashboard.scrollTop, $("ticket-decision")?.scrollTop || 0];
    if (same) for (const node of agentBody.querySelectorAll("details[data-key]")) opened.set(node.dataset.key, node.open);
    const item = ticketTitle(ticket) ? ticket : report || fallback;
    const url = ticket?.issue_url || report?.issue_url || data?.issue_url || data?.gd2?.ticket_url;
    deliveryCard.replaceChildren(ticketHeading(ticketProject, agentNumber, item, url));
    const content = element("div", "ticket-content");
    const closedLine = closureBanner(report, url);
    if (closedLine) content.append(closedLine);
    const tech = ticketTechnical(ticket, report);
    const manual = adminSource(ticket, report);
    const source = { ...ticket?.source, ...(report?.original || ticket?.original || data?.original) };
    const request = requestBlock(manual ? { text: report?.manual_details || source.text } : source, item, url);
    if (manual) request?.append(element("p", "agent-note", "Tạo từ Admin · Không gửi phản hồi Telegram."));
    if (request) content.append(request);
    const results = element("div", "ticket-results");
    results.id = "ticket-results";
    if (report && !manualLane(report)) renderAgentReport(report, content, tech, impact);
    else appendTicketImpact(content, impact);
    const proposal = content.querySelector("#ticket-proposal");
    if (proposal) proposal.after(results);
    else if (request) request.after(results);
    else content.prepend(results);
    if (ticket?.patch && !content.querySelector(".agent-diff")) {
      const diff = element("pre", "agent-diff", ticket.patch);
      diff.tabIndex = 0;
      const patch = ticketDetails("changes", "Xem bản vá", ...richLines(ticket.report?.changed || []), diff);
      if (!content.querySelector("#ticket-patch")) patch.id = "ticket-patch";
      content.append(patch);
    }
    if (ticket) {
      const release = staged(ticket.project_id);
      const pr = release ? [releasePanel(ticket)].filter(Boolean)
        : ticket.pr && (ticket.step >= 5 || ticket.pr.length || deliveryArea === "pr") ? prArea(ticket) : [];
      if (pr.length) {
        const section = ticketDetails("pr", "PR & triển khai", ...pr);
        section.id = "ticket-pr";
        section.open = deliveryArea === "pr";
        const deploy = section.querySelector(".release-row, .delivery-grid");
        if (deploy) deploy.id = "ticket-deploy";
        content.append(section);
      }
      const draft = ticket.reply || ticket.draft;
      const reply = manual ? [] : release ? [draft?.text && element("p", "delivery-quote", draft.text),
        replyReceipt(ticket) && element("p", "agent-ok", "Biên nhận tin #" + replyReceipt(ticket))].filter(Boolean)
        : draft || ticket.receipt || deliveryArea === "reply" ? replyArea(ticket) : [];
      if (reply.length) {
        const section = ticketDetails("reply", "Phản hồi Telegram", ...reply);
        section.id = "ticket-reply";
        section.open = deliveryArea === "reply";
        content.append(section);
      }
      if (ticket.history?.length) {
        const history = ticketHistory(ticket);
        history.dataset.key = "history";
        content.append(history);
      }
    }
    const decisions = report?.decision_history || [];
    if (decisions.length || report?.decision_actor_name && report.decided_at) {
      const history = ticketDetails("decisions", "Lịch sử quyết định");
      history.id = "ticket-decisions";
      for (const row of decisions) history.append(element("p", "", decisionText(row.actor_name, row.action, row.at)));
      if (!decisions.length) history.append(element("p", "", decisionText(report.decision_actor_name,
        report.decision_action, report.decided_at)));
      content.append(history);
    }
    content.append(tech);
    const decision = nextCard(ticket, report, data);
    agentBody.replaceChildren(decision, content);
    agentBody.dataset.ticket = id;
    agentDetailKey = key;
    updateTicketProgress();
    for (const node of agentBody.querySelectorAll("details[data-key]")) {
      if (opened.has(node.dataset.key) && !(deliveryFocus && node.dataset.key === deliveryArea)) node.open = opened.get(node.dataset.key);
    }
    if (focus) {
      const node = $(focus) || agentBody.querySelector('[data-key="' + CSS.escape(focus) + '"]');
      (node?.tagName === "DETAILS" ? node.querySelector("summary") : node)?.focus({ preventScroll: true });
    }
    if (same && !deliveryFocus) {
      [ticketPane.scrollTop, agentDashboard.scrollTop, decision.scrollTop] = scroll;
    }
    updateDecisionDock();
  }

  function clearTicketFrame() {
    agentDetailKey = "";
    delete agentBody.dataset.ticket;
    agentBody.classList.remove("read-stale");
    delete agentProgress.dataset.key;
    ticketSteps.current = null;
    ticketSteps.replaceChildren();
    deliveryCard.replaceChildren();
    agentBody.replaceChildren();
    $("decision-dock").hidden = true;
  }

  function showTicketProblem(message, retry = true) {
    clearTicketFrame();
    agentItem = null;
    deliveryCard.append(ticketHeading(ticketProject, agentNumber));
    const problem = ticketProblem(message, retry ? refreshAgentReports : null);
    problem.id = "ticket-state";
    agentBody.append(problem);
  }

  async function readProgressOnly(fresh, id, number) {
    agentItem = null;
    const card = boardCards().find(row => row.key === selectedKey());
    if (!supportsStage(id, "gd2")) {
      showTicketProblem("Dự án này chưa có GĐ2.", false);
      return;
    }
    const token = {};
    agentProgress.reading = token;
    agentProgress.nextPoll = null;
    const data = await readGd2Progress(id, number);
    if (!fresh() || agentProgress.reading !== token) return;
    if (data.failed) {
      if (agentProgress.isConnected && agentProgress.dataset.key === selectedKey()) progressError(agentProgress);
      else {
        sourceState("progressDetail", false);
        clearTicketFrame();
        deliveryCard.append(ticketHeading(id, number));
      }
    } else if (data.missing || !data.gd2 && canDecide(id)) {
      showTicketProblem("Không tìm thấy ticket #" + number + ".", false);
    } else {
      showProgress(agentProgress, number, true);
      agentProgress.data = data;
      renderTicketFrame(null, null, { title: data.title || card?.title, headline: data.headline });
      paintProgress(agentProgress, data);
    }
  }

  async function readSelectedTicket(fresh) {
    const id = ticketProject, number = agentNumber;
    if (!number) return;
    if (!isOwner() && !identity.projects.includes(id)) {
      showTicketProblem("Không tìm thấy ticket #" + number + ".", false);
      return;
    }
    if (!canDecide(id)) return readProgressOnly(fresh, id, number);
    const [report, ship] = await Promise.all([ticketSource(scopedPath("/api/agent-reports/" + number, id)),
      hasDelivery() ? ticketSource(scopedPath("/api/delivery/tickets/" + number, id)) : { missing: true }]);
    if (!fresh()) return;
    const valid = row => row?.number === number && (row.project_id === id || !row.project_id && id === defaultOwnerId());
    const item = valid(report.data) ? { ...report.data, project_id: id } : null;
    deliveryTicket = valid(ship.data) ? { ...ship.data, project_id: id } : null;
    const badReport = !item && !report.missing;
    const badShip = !deliveryTicket && (!ship.missing || deliveryTickets(id).some(t => t.number === number));
    sourceState("shipDetail", !badShip, Boolean(deliveryTicket), ship.reason);
    sourceState("reportDetail", !badReport, Boolean(item), report.reason);
    const stale = badShip || badReport;
    agentBody.classList.toggle("read-stale", stale);
    if (stale && agentBody.dataset.ticket === selectedKey()) {
      // Keep the last frame and draft together until both reads succeed.
      for (const button of agentBody.querySelectorAll("button:enabled")) {
        button.dataset.readLocked = "";
        button.disabled = true;
      }
      agentDetailKey = "";
      agentItem = null;
      deliveryTicket = null;
      deliveryKey = "";
      return;
    }
    if (!stale) for (const button of agentBody.querySelectorAll("[data-read-locked]")) {
      button.disabled = false;
      delete button.dataset.readLocked;
    }
    if (!item && !deliveryTicket) {
      deliveryArea = "ticket";
      if (!stale) return readProgressOnly(fresh, id, number);
      clearTicketFrame();
      deliveryCard.append(ticketHeading(id, number));
      return;
    }
    if (agentWanted) deliveryArea = deliveryTicket ? stateInfo(deliveryTicket, item).area : "ticket";
    if (!deliveryTicket) deliveryArea = "ticket";
    agentItem = item;
    if (item && !reportPost(item)) reportPosts.delete(selectedKey());
  }

  async function refreshAgentReports({ manual = false } = {}) {
    clearTimeout(agentTimer);
    if (!active || view !== "agents" || document.hidden) return;
    const id = ++agentRequest;
    const fresh = () => active && view === "agents" && id === agentRequest;
    if (manual) {
      agentRefreshCount++;
      agentRefreshBtn.dataset.loading = "true";
      agentRefreshBtn.setAttribute("aria-busy", "true");
    }
    try {
      await readTicketSources(fresh, true);
      if (!fresh()) return;
      if (agentWanted?.legacyAddress) ticketProject = defaultOwnerId();
      if (agentNumber && agentWanted) history.replaceState(history.state, "", ticketHref(ticketProject, agentNumber));
      if (deliveryArea === "config" && hasDelivery()) {
        const log = await ticketSource(scopedPath("/api/delivery/history", ownerId()));
        if (!fresh()) return;
        if (sourceState("history", Array.isArray(log.data?.rows), true, log.reason)) deliveryHistory = log.data.rows;
      }
      await readSelectedTicket(fresh);
      if (!fresh()) return;
      agentWanted = null;
      renderDelivery();
      if (agentNumber && ownerSelected() && (agentItem || deliveryTicket)) void pollProgress();
      else scheduleProgressPoll();
    } finally {
      if (manual && --agentRefreshCount <= 0) {
        agentRefreshCount = 0;
        delete agentRefreshBtn.dataset.loading;
        agentRefreshBtn.removeAttribute("aria-busy");
      }
      if (fresh() && !document.hidden) agentTimer = setTimeout(refreshAgentReports, 15000);
    }
  }

  agentList.addEventListener("click", event => {
    const button = event.target.closest("button[data-key]");
    const card = button && boardCards().find(row => row.key === button.dataset.key);
    if (!card) return;
    const area = deliveryInDetail() && canDecide(card.project_id) && deliveryTickets(card.project_id).some(t => t.number === card.number)
      ? deliveryArea : card.area;
    setDeliveryArea(area, card.number, card.project_id);
  });
  agentRefreshBtn.addEventListener("click", () => { void refreshAgentReports({ manual: true }); });
  $("agent-back").addEventListener("click", () => {
    if (history.state?.fromTicketBoard) history.back();
    else setDeliveryArea("overview", null);
  });

  // --- GĐ3 ----------------------------------------------------------------------
  // The server decides what is allowed; this block shows it, locks what cannot be
  // used right now and asks for the Admin password only for project settings and emergency recovery.
  const deliveryBar = $("delivery-bar");
  const deliveryNotice = $("delivery-notice");
  const deliveryView = $("delivery-view");
  const deliveryCard = $("delivery-card");
  const deliveryDialog = $("delivery-confirm");
  const deliveryPassword = $("delivery-confirm-password");
  const deliverySelect = $("delivery-area");
  const deliveryAreas = [["overview", "Bảng ticket"], ["ticket", "Xử lý ticket"], ["pr", "PR & triển khai"],
    ["reply", "Phản hồi Telegram"], ["config", "Cấu hình & lịch sử"]];
  const deliverySteps = ["GĐ1", "GĐ2", "Đề xuất", "Bản vá", "PR & CI", "Triển khai", "Phản hồi"];
  // state: [area, who holds the work, label, tone]
  const deliveryStates = new Map([
    ["tracking", ["ticket", "sys", "Chờ Agent", "hold"]],
    ["patch_pending", ["ticket", "owner", "Chờ duyệt bản vá", "need"]],
    ["pr_pending", ["pr", "owner", "Chờ tạo hoặc liên kết PR", "need"]],
    ["pr_creating", ["pr", "sys", "Đang tạo PR", "run"]],
    ["pr_unknown", ["pr", "owner", "Tạo PR chưa rõ kết quả", "danger"]],
    ["ci_wait", ["pr", "sys", "Chờ CI", "run"]],
    ["pr_blocked", ["pr", "owner", "PR bị chặn", "danger"]],
    ["approval_void", ["pr", "owner", "Cần duyệt lại PR đã đổi", "danger"]],
    ["merge_wait", ["pr", "owner", "Chờ bạn merge", "need"]],
    ["merge_queued", ["pr", "sys", "Chờ tự merge", "hold"]],
    ["merging", ["pr", "sys", "Đang merge", "run"]],
    ["merge_unknown", ["pr", "owner", "Chưa có biên nhận merge", "danger"]],
    ["merge_hold", ["pr", "owner", "Chưa xác nhận được merge", "danger"]],
    ["deploy_wait", ["pr", "sys", "Đang chờ triển khai", "run"]],
    ["deploy_unverified", ["pr", "owner", "Chưa xác minh triển khai", "danger"]],
    ["content_wait", ["reply", "sys", "Chờ đủ nội dung", "hold"]],
    ["reply_wait", ["reply", "owner", "Chờ duyệt phản hồi", "need"]],
    ["reply_queued", ["reply", "sys", "Chờ gửi phản hồi", "hold"]],
    ["reply_held", ["reply", "owner", "Chưa xác minh tin gốc", "danger"]],
    ["reply_unknown", ["reply", "owner", "Chưa rõ đã gửi chưa", "danger"]],
    ["reply_hold_final", ["reply", "owner", "Không thấy tin sau đối soát", "danger"]],
    ["replied", ["reply", "done", "Đã gửi phản hồi", "ok"]],
    ["self_replied", ["reply", "done", "Đã tự trả lời", "ok"]],
    ["skipped", ["reply", "done", "Đã bỏ qua phản hồi", "idle"]],
    ["rejected", ["ticket", "done", "Đã từ chối bản vá", "idle"]]
  ]);
  // state: title, text, primary, secondary, other actions (Product 5.4)
  const deliveryNext = new Map([
    ["tracking", ["Đang chờ Agent", "Agent sửa mã sau khi bạn cho phép, rồi hệ thống tự tạo PR.", null, [], ["stop_ticket"]]],
    ["patch_pending", ["Xem thay đổi rồi duyệt bản vá",
      "Ticket này chưa có quyền chạy tự động nên bạn duyệt riêng bản vá. Bản vá mới được kiểm áp bằng Git, website chưa chạy thử.",
      "approve_patch", ["rework", "reject_patch"], []]],
    ["pr_pending", ["Tạo PR vào main, hoặc liên kết PR phù hợp",
      "Bản vá đã duyệt. PR có sẵn chỉ được liên kết sau khi kiểm đúng repo, nhánh main và phạm vi bản sửa.",
      "create_pr", ["link_pr"], []]],
    ["pr_creating", ["Đang tạo PR", "Yêu cầu đã gửi GitHub. Chờ biên nhận.", null, [], []]],
    ["pr_unknown", ["Chưa biết PR đã được tạo hay chưa", "Không gọi lại. Đọc lại bằng chứng rồi đối soát.",
      "recheck", ["reconcile"], ["link_pr"]]],
    ["ci_wait", ["Đang chờ kiểm tra của PR", "Chỉ merge khi CI đạt đúng head và base.", null, ["recheck"],
      ["stop_ticket", "link_pr"]]],
    ["pr_blocked", ["Gỡ các điểm chặn trên PR", "Hệ thống không merge khi còn điểm chặn dưới đây.",
      "recheck", ["rework"], ["stop_ticket", "link_pr"]]],
    ["approval_void", ["PR đổi sau khi bạn duyệt. Xem lại thay đổi mới",
      "Phê duyệt cũ hết hiệu lực vì head hoặc base đã đổi.", "approve_head", ["rework"], ["link_pr"]]],
    ["merge_wait", ["CI đạt. Bạn quyết định merge",
      "Merge tại đây hoặc trên GitHub, hệ thống đều kiểm lại triển khai. Xem câu trả lời ở khu Phản hồi Telegram trước khi merge.",
      "merge", ["open_pr"], ["stop_ticket", "link_pr"]]],
    ["merge_queued", ["Agent sẽ merge khi đến lượt", "Đã ủy quyền tự merge. Yêu cầu chưa rời máy.", null,
      ["stop_ticket"], ["link_pr"]]],
    ["merging", ["Đang merge", "Yêu cầu đã rời máy. Không gọi lại, chỉ đọc kết quả và đối soát.", "recheck",
      ["reconcile"], []]],
    ["merge_unknown", ["Yêu cầu merge đã rời máy", "Không gọi lại. Chỉ đọc kết quả và đối soát.", "recheck",
      ["reconcile"], []]],
    ["merge_hold", ["Giữ ticket sau đối soát merge", "Không tự merge lại. Đọc lại bằng chứng trước khi tiếp tục.",
      "recheck", [], ["stop_ticket"]]],
    ["deploy_wait", ["Đang chờ triển khai", "Cần đủ 5 bằng chứng mới tính là đã triển khai.", null, ["recheck"],
      ["stop_ticket", "link_pr"]]],
    ["deploy_unverified", ["Chưa xác minh được triển khai",
      "Chưa được báo người phản ánh. Đối soát không chuyển ticket thành đã triển khai.", "recheck", ["reconcile"], []]],
    ["content_wait", ["Đang chờ đủ toàn bộ nội dung", "Chỉ soạn gửi phản hồi khi mọi nội dung đã triển khai.", null,
      ["stop_ticket"], ["link_pr"]]],
    ["reply_wait", ["Đã xác minh triển khai. Duyệt nội dung trả lời", "Một phản hồi duy nhất, gửi vào đúng tin gốc.",
      "approve_send", ["edit_draft", "skip"], ["self_replied", "stop_ticket", "link_pr"]]],
    ["reply_queued", ["Phản hồi đang xếp hàng", "Yêu cầu chưa rời máy. Sửa nháp sẽ chuyển về duyệt tay.", null,
      ["edit_draft", "stop_ticket"], []]],
    ["reply_held", ["Giữ phản hồi vì chưa xác minh được tin gốc",
      "Không gửi khi tin bị xóa, đổi nhóm, mất quyền hoặc xác minh thất bại.", "verify_source",
      ["self_replied", "skip"], []]],
    ["reply_unknown", ["Chưa biết tin đã tới Telegram hay chưa",
      "Hệ thống không tự gửi lại. Bạn kiểm tra nhóm rồi ghi kết quả đối soát.", "reconcile", [], []]],
    ["reply_hold_final", ["Không thấy tin. Hệ thống vẫn không gửi lại",
      "Bạn tự trả lời rồi đánh dấu kèm mã tin, hoặc bỏ qua.", "self_replied", ["skip"], []]],
    ["replied", ["Hoàn tất", "Đã gửi một phản hồi vào tin gốc và lưu biên nhận. Không gửi thêm.", null, [], []]],
    ["self_replied", ["Hoàn tất", "Đã trả lời trực tiếp. Hệ thống không gửi thêm.", null, [], []]],
    ["skipped", ["Đã bỏ qua phản hồi", "Không gửi tin cho ticket này. Lịch sử được giữ.", null, [], []]],
    ["rejected", ["Đã từ chối bản vá", "Không tạo PR. Lịch sử được giữ.", null, [], []]]
  ]);
  const deliveryLabels = new Map([
    ["execute", "Giao việc đã duyệt"], ["approve_patch", "Duyệt bản vá"], ["rework", "Yêu cầu làm lại"], ["reject_patch", "Từ chối"],
    ["create_pr", "Tạo PR"], ["link_pr", "Liên kết PR có sẵn"], ["recheck", "Đọc lại bằng chứng"],
    ["reconcile", "Ghi đối soát"], ["approve_head", "Duyệt lại head mới"], ["merge", "Merge vào main"],
    ["approve_send", "Duyệt và gửi"], ["edit_draft", "Sửa nháp"], ["skip", "Bỏ qua"],
    ["self_replied", "Đã tự trả lời…"], ["verify_source", "Kiểm tra lại tin gốc"], ["stop_ticket", "Dừng ticket này"],
    ["resume_ticket", "Tiếp tục ticket"], ["open_pr", "Mở PR trên GitHub"],
    ["confirm_live", "Tôi đã kiểm, hết lỗi"]
  ]);
  const deliveryPassive = new Set(["recheck", "reconcile"]);
  // The Owner can still edit a draft before delivery reaches the reply step.
  const deliveryEditElsewhere = new Set(["pr_pending", "pr_unknown", "ci_wait", "pr_blocked", "approval_void",
    "merge_wait", "merge_queued", "merging", "merge_unknown", "merge_hold", "deploy_wait", "content_wait"]);
  const deliverySwitches = [
    ["enabled", "Bật GĐ3", "Chỉ nhận ticket mới sau thời điểm bật. Tắt sẽ tắt luôn ba mục dưới và thu hồi ủy quyền đang chờ."],
    ["auto_merge", "Tự merge cho ticket mới", "Agent merge khi đủ điều kiện. Tắt sẽ thu hồi ngay ủy quyền đang chờ."],
    ["auto_send", "Tự gửi phản hồi Telegram", "Áp dụng cho cả Chủ và Người duyệt khi đủ điều kiện. Tắt để từng phản hồi chờ duyệt gửi."],
    ["ops_alert", "Gửi cảnh báo tới nhóm Ops", "Cảnh báo luôn hiện trên Admin dù tắt mục này."]
  ];
  const deliveryBlocks = new Map([
    ["pr_closed", "PR đã đóng."], ["wrong_base", "PR không trỏ vào main."], ["fork", "PR đến từ fork."],
    ["head_changed", "Head đã đổi so với bản đã duyệt."], ["draft", "PR đang là bản nháp (draft)."],
    ["not_mergeable", "Có xung đột hoặc GitHub chưa cho merge."], ["behind_main", "PR chưa theo main mới nhất."], ["main_unknown", "Chưa đọc được đỉnh main trên GitHub."],
    ["ci_changed", "CI vừa chạy lại; đang đọc kết quả mới."], ["issue_closed", "Ticket GitHub đã đóng."],
    ["issue_needs_human", "Ticket được gắn needs-human."], ["ticket_changed", "Ticket GitHub không còn khớp."],
    ["report_changed", "Báo cáo Agent đã đổi sau khi duyệt. Hãy yêu cầu làm lại."],
    ["source_stale", "Chưa có dữ liệu mới của ticket."], ["old_generation", "Ticket thuộc lần cài route cũ."],
    ["changes_requested", "Có review yêu cầu thay đổi."], ["uncovered_files", "PR có tệp ngoài phạm vi đã duyệt."],
    ["shared_blocked", "Một ticket dùng chung PR này đang bị chặn."], ["ci_missing", "Chưa thấy CI trên đúng head và base."],
    ["ci_running", "CI đang chạy."], ["ci_failed", "CI không đạt."], ["job_failed", "Job Verify prototype không đạt."],
    ["rework_pending", "Đang chờ Agent nhận yêu cầu làm lại."], ["deploy_busy", "Đang có merge khác chờ triển khai."],
    ["merge_gate_closed", "Cổng merge trên máy chủ đang đóng."], ["write_gate_closed", "Cổng ghi GitHub trên máy chủ đang đóng."],
    ["github_error", "GitHub trả lỗi."], ["github_denied", "Token GitHub của GĐ3 bị từ chối hoặc thiếu quyền."]
  ]);
  const deliveryRefusals = new Map([
    ["cancel_not_allowed", "Không thể hủy ở trạng thái hiện tại. Đóng hộp và kiểm tra lại ticket."],
    ["cancel_unconfirmed", "Chưa xác nhận được việc dừng GĐ3. Ticket chưa được hủy. Hãy làm mới và kiểm tra lại."],
    ["revision_changed", "Dữ liệu đã đổi. Chưa ghi nhận lệnh này. Đóng hộp này và xem lại bản mới."],
    ["report_changed", "Báo cáo đã đổi. Chưa ghi nhận lệnh này."], ["ticket_changed", "Ticket GitHub đã đổi. Chưa ghi nhận lệnh này."],
    ["not_allowed", "Thao tác không còn hợp với trạng thái hiện tại."], ["disabled", "GĐ3 đang tắt. Chưa ghi nhận lệnh này."],
    ["stopped", "Đang dừng khẩn cấp. Chưa ghi nhận lệnh này."], ["stale", "Dữ liệu cũ. Làm mới được rồi mới thao tác."],
    ["gate_closed", "Cổng phát hành trên máy chủ đang đóng."], ["not_found", "Không còn thấy ticket này."],
    ["revoke_failed", "KHÔNG xác nhận được việc thu hồi. Đừng coi là đã dừng. Kiểm tra máy chủ."],
    ["unavailable", "Máy chủ chưa đọc hoặc ghi được dữ liệu GĐ3."], ["busy", "Admin đang bận. Vui lòng thử lại."],
    ["csrf", "Phiên đã thay đổi. Vui lòng tải lại trang."], ["bad_request", "Yêu cầu không hợp lệ."]
  ]);
  // Results the worker records after it has taken a command.
  const deliveryResults = new Map([
    ["accepted", "đã nhận"], ["revoked", "quyền đã bị thu hồi"], ["expired", "quá hạn 15 phút"],
    ["revision_changed", "dữ liệu đã đổi"], ["report_changed", "báo cáo đã đổi"], ["ticket_changed", "ticket đã đổi"],
    ["not_allowed", "không hợp trạng thái"], ["disabled", "GĐ3 đang tắt"], ["stopped", "đang dừng khẩn cấp"],
    ["route_unavailable", "Listener chưa chạy live"], ["route_changed", "route đã đổi hoặc tạm ngưng"],
    ["source_stale", "chưa có dữ liệu mới của ticket"], ["old_generation", "ticket thuộc route cũ"], ["store_changed", "dữ liệu GĐ3 đã khởi tạo lại, lệnh trước đó không dùng"],
    ["issue_closed", "ticket đã đóng"], ["issue_needs_human", "ticket cần người xử lý"], ["token_missing", "chưa có token GitHub của GĐ3"],
    ["wrong_repo", "token không đúng repo"], ["github_error", "GitHub trả lỗi"], ["gate_closed", "cổng phát hành đang đóng"],
    ["main_changed", "main đã đổi"], ["head_changed", "head đã đổi"], ["draft_changed", "nháp đã đổi"],
    ["source_changed", "tin gốc đã đổi"], ["release_not_ready", "chưa đủ bằng chứng triển khai"],
    ["content_open", "còn nội dung chưa xử lý"], ["pr_unusable", "PR không dùng được"],
    ["pr_unrelated", "PR không liên quan bản vá"], ["pr_unreadable", "không đọc được PR"],
    ["shared_blocked", "ticket dùng chung PR đang bị chặn"], ["tickets_incomplete", "thiếu ticket dùng chung PR"],
    ["path_denied", "bản vá đụng đường dẫn bị cấm"], ["secret", "bản vá chứa nội dung nhạy cảm"],
    ["patch_changed", "bản vá đã đổi"], ["patch_paths", "bản vá không khớp tệp đã duyệt"],
    ["patch_shape", "bản vá không đúng dạng"], ["rework_pending", "yêu cầu làm lại chưa được nhận"],
    ["operation_pending", "còn thao tác chưa rõ kết quả"], ["not_confirmed", "GitHub chưa thấy kết quả"],
    ["observed_done", "GitHub cho thấy đã thực hiện"], ["ambiguous", "Chưa xác định được PR của lần tạo này, hãy liên kết đúng PR"], ["receipt_required", "thiếu mã tin làm biên nhận"],
    ["failed", "xử lý lỗi"], ["blob", "không đọc được tệp trên main"], ["compare", "không so được với main"],
    ["tree_truncated", "cây tệp quá lớn"], ["not_found", "không còn thấy"], ["create_not_sent", "chưa gửi được yêu cầu tạo PR"],
    ["create_not_seen", "đã đối soát, không thấy PR"], ["create_unknown", "tạo PR chưa rõ kết quả"]
  ]);
  const deliveryAlerts = new Map([
    ["pr_unknown", "Tạo PR chưa rõ kết quả"], ["merge_unknown", "Merge đã gọi, chưa có biên nhận"],
    ["no_run", "Không thấy run sau 5 phút"], ["slow_run", "Run chạy quá 35 phút"],
    ["deploy_unverified", "Chưa xác minh triển khai"], ["reply_held", "Giữ phản hồi: chưa xác minh tin gốc"],
    ["reply_unknown", "Gửi phản hồi chưa rõ kết quả"], ["reply_mismatch", "Biên nhận phản hồi không khớp"],
    ["held", "GĐ3 dừng bước tự động, chờ bạn quyết định"], ["fix_failed", "Agent chưa sửa được lỗi CI"],
    ["fix_exhausted", "CI vẫn lỗi sau 2 lượt Agent sửa"], ["fix_unknown", "Đẩy bản sửa CI chưa rõ kết quả"],
    ["live_check", "Website thật chưa xác nhận hết lỗi, chưa tự trả lời"],
    ["pr_ambiguous", "Chưa xác định được PR của lần tạo này: không tạo lại, hãy liên kết đúng PR"],
    ["changed_after_send", "Nội dung ticket đổi sau khi gửi"],
    ["state_lost", "Mất tệp trạng thái GĐ3: đã tự tắt, cần bật lại"],
    ["store_lost", "Mất cơ sở dữ liệu GĐ3: đã khởi tạo lại và đang tắt, cần bật lại"]
  ]);
  const deliveryProofs = [["on_main", "1 · Commit merge nằm trên main"], ["run", "2 · Workflow Prototype CI and deploy"],
    ["job", "3 · Job Verify prototype"], ["pages_smoke", "4 · Triển khai Pages và smoke"],
    ["version", "5 · prototype-version.txt đúng SHA"]];
  let deliveryArea = null;
  let deliveryTicket = null;
  let deliveryHistory = [];
  let deliveryToast = "";
  let deliveryKey = "";
  let deliveryFocus = false;
  let deliveryRowAt = -1000;
  let boardCardLeft = null;
  let deliverySpec = null;
  let deliverySending = false;
  let deliveryOpener = null;
  let deliveryPressed = null;
  let deliveryOpenerKey = "";
  const deliveryPending = new Map();

  const deliveryOverview = id => shipFor(id)?.overview ?? null;
  const deliveryPolicy = id => deliveryOverview(id)?.policy ?? null;
  const deliveryTickets = id => deliveryOverview(id)?.tickets ?? [];
  const deliveryInDetail = () => deliveryArea === "pr" || deliveryArea === "reply";
  const short = value => typeof value === "string" ? value.slice(0, 8) : "—";

  const gd2Asks = new Map([
    ["gd2-unclear", "GĐ2 cần thêm thông tin. Chọn một câu có sẵn hoặc ghi câu trả lời của bạn."],
    ["idle", "GĐ2 đã hiểu việc và chưa cần sửa tệp nào. Khi có thông tin mới, bạn có thể trả lời để làm tiếp."],
    ["waiting-gd2", "GĐ2 không tự chạy lại. Chọn phân tích lại hoặc ghi chỉ dẫn mới."]
  ]);

  const cancelling = state => state === "cancelling" || state === "cancelled";

  function stateInfo(ticket, report = reportsFor(ticket.project_id).find(item => item.number === ticket.number)) {
    const state = cancelling(report?.state) && ticket.state !== "cancelled" ? report.state : ticket.state;
    if (cancelling(state)) return { area: "ticket", who: state === "cancelled" ? "done" : "sys", ...reportInfo({ state }) };
    const [area, who, label, tone] = deliveryStates.get(state) || ["ticket", "sys", "Chưa xác định", "idle"];
    const info = { area, who, label, tone };
    if (ticket.paused) return { ...info, label: "Đã tạm dừng", tone: "hold", who: "owner" };
    if (state === "skipped" && adminSource(ticket, report)) {
      return { area: "ticket", who: "done", label: "Hoàn tất", tone: "ok" };
    }
    if (ticket.needs_owner_merge && state === "merge_wait") return { ...info, label: "Cần Chủ merge", who: "sys" };
    if (staged(ticket.project_id) && state !== "tracking") {
      if (state === "replied") return replyReceipt(ticket) ? { ...info, label: "Đã trả lời" }
        : { ...info, label: "Thiếu biên nhận trả lời", tone: "danger", who: "sys" };
      if (state === "external_wait") return { area: "pr", label: "Chờ nhóm gộp trên GitHub", tone: "hold", who: "sys" };
      if (state === "hold") return { area: "pr", label: ticket.reason || "Cần kiểm tra", tone: "danger",
        who: ticket.actions?.includes("recheck") ? "owner" : "sys" };
      if (state === "pr_pending") return { ...info, label: "Đang chuẩn bị PR", tone: "run", who: "sys" };
      if (state === "live_wait") return { area: "pr", label: ticket.reason || "Đang kiểm tra trang", tone: "run", who: "sys" };
      if (state === "live_hold") return { area: "pr", label: ticket.reason || "Kiểm tra chưa đạt", tone: "danger",
        who: ticket.actions?.includes("confirm_live") ? "owner" : "sys" };
      if (state === "merge_wait") return { ...info, label: "Chờ duyệt gộp PR" };
      if (state === "merge_unknown") return ticket.actions?.includes("approve_external")
        ? { ...info, label: "Nhóm đã gộp, cần bạn xác nhận", tone: "need" }
        : { ...info, label: "Chưa rõ kết quả gộp", who: ticket.actions?.includes("recheck") ? "owner" : "sys" };
      if (["merged", "deploy_wait"].includes(state) && releaseCells(ticket)?.some(p => p.merge_sha && !p.run_id)) {
        return { area: "pr", who: "sys", label: noRun, tone: "hold" };
      }
      if (state === "merged") return { area: "pr", who: "sys", label: "Đã gộp · Chờ triển khai", tone: "run" };
      if (Object.values(ticket.live || {}).some(v => v && ["still", "unsure"].includes(v.verdict))) {
        return { ...info, label: "Kiểm tra chưa đạt", tone: "danger", who: "sys" };
      }
    }
    if (state === "tracking" && report) {
      if (staged(ticket.project_id) && report.approved_revision && ticket.actions?.includes("execute")) {
        return { ...info, label: ticket.prs?.length ? "Đã dừng, cần giao lại" : "Chưa giao việc", tone: "need", who: "owner" };
      }
      const done = ["closed", "rejected"].includes(report.state);
      return { ...info, ...reportInfo(report), who: done ? "done" : report.actions?.length || report.answerable ? "owner" : "sys" };
    }
    if (ticket.state === "pr_blocked" && ticket.reason === "agent_fixing") {
      return { ...info, who: "sys", label: "Đang sửa lỗi CI", tone: "run" };
    }
    if (ticket.state === "reply_wait" && ticket.reason === "agent_checking") {
      return { ...info, who: "sys", label: "Đang kiểm tra website thật", tone: "run" };
    }
    const alert = (deliveryOverview(ticket.project_id)?.alerts || []).find(a => a.ticket === ticket.number
      && (a.kind === "no_run" || a.kind === "slow_run"));
    if (alert && ticket.state === "deploy_wait") {
      return { ...info, who: "owner", tone: "danger", label: alert.kind === "no_run" ? "Chưa thấy lượt triển khai" : "Triển khai quá lâu" };
    }
    return info;
  }

  function nextDecision(actions, info, ticket) {
    if (info.who && info.who !== "owner") return null;
    const retry = staged(ticket?.project_id) && ["hold", "merge_unknown", "deploy_unverified"].includes(ticket.state);
    return actions.find(move => !move.why && (retry && move.action === "recheck"
      || !["stop_ticket", "cancel", "open_pr", "recheck", "verify_source"].includes(move.action)));
  }

  function deliveryCardBlock(title, ...nodes) {
    const card = element("section", "delivery-card");
    if (title) card.append(element("h3", "", title));
    card.append(...nodes.filter(Boolean));
    return card;
  }

  function pairs(rows) {
    const list = element("dl", "delivery-kv");
    for (const [name, value] of rows) {
      const dd = element("dd");
      dd.append(value instanceof Node ? value : document.createTextNode(String(value)));
      list.append(element("dt", "", name), dd);
    }
    return list;
  }

  function checkList(rows) {
    const list = element("ul", "delivery-checks");
    const words = { pass: ["✓", "Đạt"], fail: ["✕", "Không đạt"], wait: ["…", "Chờ"] };
    for (const [state, title, text] of rows) {
      const item = element("li");
      const mark = element("span", "delivery-mark", words[state][0]);
      mark.dataset.state = state;
      mark.setAttribute("aria-hidden", "true");
      const body = element("div");
      body.append(element("b", "", title), element("span", "agent-note", " " + words[state][1]));
      if (text) body.append(element("p", "", text));
      item.append(mark, body);
      list.append(item);
    }
    return list;
  }

  function deliveryToastNode() {
    if (!deliveryToast) return null;
    const action = deliveryToast.tone === "ok" && boardUndo ? deliveryButton("Hoàn tác", "", boardUndo, "board-undo") : null;
    return showNotice(element("p", "delivery-toast"), { ...deliveryToast, action });
  }

  // Why a command cannot be used right now; an empty string when it can.
  function deliveryLock(action, ticket, detail = ticket === deliveryTicket) {
    if (action === "open_pr") return "";
    const policy = deliveryPolicy(ticket.project_id);
    if (!policy) return "Chưa đọc được trạng thái worker GĐ3.";
    if (shipFor(ticket.project_id).stale) return "Dữ liệu cũ: làm mới được rồi mới thao tác.";
    if (!deliveryPassive.has(action)) {
      if (!policy.enabled) return "GĐ3 đang tắt. Chỉ xem, đọc lại và đối soát.";
      if (policy.stopped) return "Đang dừng khẩn cấp. Chỉ xem, đọc lại và đối soát.";
    }
    if (staged(ticket.project_id)) {
      if (action === "execute") {
        if (ticket.permitted !== false || !agentItem?.approved_revision
            || agentItem.approved_revision !== (ticket.report?.decision || ticket.report?.revision)
            || !agentItem.plan || !agentCarries(agentItem)) return "Chưa đối chiếu được đề xuất đã duyệt.";
      }
      if (action === "confirm_live" && !liveAsked(ticket)) return "Chưa có lần kiểm trang nào cần bạn xác nhận.";
      if (action === "edit_draft" && !Number.isInteger(ticket.reply?.draft_revision)) return "Thiếu mã bản nháp.";
      if (action === "approve_send") {
        if (ticket.gates?.telegram_send !== true || deliveryOverview(ticket.project_id)?.gates?.telegram_send !== true) return "Chưa mở quyền gửi Telegram.";
        if (!livePassed(ticket, "master")) return "Chưa kiểm tra đạt bản thật.";
        // The board omits messages. Validate each full preview, even when its summary is checked again.
        if ((detail || ticket.source) && (!ticket.source || !ticket.reply?.text || !ticket.source.message_id || !ticket.source.chat_id
            || !Number.isInteger(ticket.reply.draft_revision) || !/^[a-f0-9]{64}$/.test(ticket.reply.draft_sha)
            || !/^[a-f0-9]{64}$/.test(ticket.source.source_sha) || ticket.reply.source_sha !== ticket.source.source_sha)) return "Thiếu tin gốc hoặc bản nháp.";
      }
    }
    if (ticket.actions?.includes(action)) return "";
    if (action === "approve_send") {
      if (ticket.draft?.needs_description) return "Viết phần mô tả trong nháp trước khi gửi.";
      return "Chưa đủ điều kiện gửi.";
    }
    const code = ticket.blocked?.find(value => deliveryBlocks.has(value));
    return code ? deliveryBlocks.get(code) : "Chưa dùng được ở trạng thái này.";
  }

  function deliveryOffered(action, ticket) {
    if (!isOwner()) return ticket.actions?.includes(action);
    // A summary only lists the actions. The detail also carries the evidence behind a lock.
    if (!ticket.pr || !ticket.ops || !ticket.blocked) return ticket.actions?.includes(action);
    if (action === "reconcile") return ticket.ops.length > 0;
    if (action === "approve_patch" || action === "rework") return !ticket.blocked.includes("rework_pending");
    if (action === "merge" || action === "approve_head" || action === "open_pr") return openPulls(ticket).length > 0;
    return true;
  }

  const openPulls = ticket => ticket.pr.filter(pull => !pull.merge_sha && pull.state === "open");

  function actionLabel(action, ticket) {
    if (staged(ticket.project_id)) {
      if (action === "recheck") return "Thử lại";
      if (action === "execute" && ticket.prs?.length) return "Giao lại việc";
    }
    return action === "recheck" && ticket.state === "pr_blocked" ? "Đọc lại PR" : deliveryLabels.get(action);
  }

  function actionNode(action, ticket, primary) {
    if (action === "open_pr") {
      const pull = openPulls(ticket)[0];
      if (!pullLink(ticket, pull)) return element("span", "delivery-why", "Chưa có liên kết PR hợp lệ.");
      const link = element("a", "action-btn delivery-link", deliveryLabels.get(action));
      link.href = pull.url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      return link;
    }
    const label = actionLabel(action, ticket);
    const danger = action === "reject_patch" || action === "skip";
    const button = deliveryButton(label, primary ? "delivery-primary" : danger ? "delivery-danger" : "",
      () => openTicketAction(action, ticket.number), "action-" + action);
    const why = deliveryLock(action, ticket);
    if (!why) return button;
    button.disabled = true;
    const wrap = element("div", "delivery-locked");
    const note = element("span", "delivery-why", why);
    note.id = "lock-" + action;
    button.setAttribute("aria-describedby", note.id);
    wrap.append(button, note);
    return wrap;
  }

  function ticketStatus(ticket, report, data) {
    if (deliveryPending.has(selectedKey()) || report && reportPost(report)) {
      return { label: "Đang chờ hệ thống", tone: "hold", who: "sys" };
    }
    if (data?.gd2 && (!ticket || ticket.state === "tracking" && !ticket.paused)
        && (!report || ["waiting-gd2", "running"].includes(report.state) && !report.answerable && !report.actions?.length)) {
      const session = data.gd2;
      if (runningStates.has(session.status) && (agentProgress.unreadable || !freshRun(session))) {
        return { label: "Chờ cập nhật từ Agent", tone: "hold", who: "sys" };
      }
      if (["queued", "failed"].includes(session.status) || runningStates.has(session.status)) {
        return { ...sessionInfo(session), who: "sys" };
      }
    }
    if (ticket) {
      const info = stateInfo(ticket, report || undefined);
      if (ticket.state === "merge_wait" && !ticket.paused && !cancelling(report?.state)
          && (ticket.needs_owner_merge || ticket.prs?.some(cell => cell.needs_owner_merge) && !ticket.actions?.includes("merge"))) {
        return { ...info, label: "Cần Chủ merge", who: "sys", needsOwnerMerge: true };
      }
      return info;
    }
    if (report) return { ...reportInfo(report), who: ["closed", "cancelled", "rejected"].includes(report.state)
      ? "done" : reportDecisions(report).length ? "owner" : "sys" };
    if (data?.gd2) return { ...sessionInfo(data.gd2), who: ["done", "published"].includes(data.gd2.status) ? "done" : "sys" };
    return { label: "Chưa có tiến trình GĐ2", tone: "idle", who: "sys" };
  }

  function nextExplanation(ticket, report, actions, info) {
    if (cancelling(ticket?.state) || cancelling(report?.state)) return ticket?.state === "cancelled" || report?.state === "cancelled"
      ? "Không nhận thêm công việc. Lịch sử được giữ." : "Hệ thống chờ GitHub xác nhận đóng issue.";
    if (info?.needsOwnerMerge) return "Ticket đang chờ Chủ gộp PR.";
    if (adminSource(ticket, report) && (ticket?.state === "skipped" || ticket?.state?.startsWith("reply")
        || ticket?.state === "content_wait")) return "Ticket tạo từ Admin không gửi phản hồi Telegram.";
    if (ticket?.state === "reply_wait" && !ticket.paused && ticket.reason !== "agent_checking"
        && (!ticket.live?.status || ticket.live.status === "fixed") && !ticket.auto?.send
        && (!staged(ticket.project_id) || !deliveryPolicy(ticket.project_id)?.auto_send)) return "Chờ Chủ hoặc Người duyệt gửi.";
    if (!isOwner()) {
      if (!ticket?.paused && (["live_hold", "merge_unknown", "deploy_unverified", "reply_unknown", "reply_hold_final",
        "reply_held", "pr_unknown", "approval_void", "merge_hold"].includes(ticket?.state)
        || ticket?.state === "pr_pending" && !staged(ticket.project_id))) {
        return "Ticket đang chờ Chủ kiểm tra và xác nhận.";
      }
      if (identity.role === "viewer") {
        if (ticket?.paused) return "Ticket đang chờ Chủ hoặc Người duyệt cho phép tiếp tục.";
        const waiting = (!ticket || ticket.state === "tracking") && !report?.idle
          && ["gd2-unclear", "needs-human", "awaiting-approval"].includes(report?.state);
        if (waiting || info?.who === "owner") return "Ticket đang chờ Chủ hoặc Người duyệt xử lý.";
      }
      if (report?.gd2_state === "quota") return "GĐ2 sẽ chạy tiếp khi có hạn mức.";
    }
    if (ticket?.paused) return "Hệ thống giữ nguyên lịch sử và chờ bạn cho phép tiếp tục.";
    if (!ticket && !report) {
      const progress = agentProgress.data?.gd2;
      if (runningStates.has(progress?.status) && (agentProgress.unreadable || !freshRun(progress))) {
        return progress.updated_at ? "Lần cập nhật gần nhất " + dateTime(progress.updated_at) + "." : "Chưa xác minh được tiến trình.";
      }
      if (runningStates.has(progress?.status)) return brief(progress.last_detail) || "Agent đang kiểm tra yêu cầu để ghi kết quả lên GitHub.";
      if (progress?.status === "failed") return "Xem lý do dừng trong kết quả GĐ2.";
      if (progress?.status === "queued") return "GĐ2 sẽ tiếp tục khi có lượt trống.";
      return progress?.verdict || "";
    }
    if (actions.includes("approve") && !isOwner() && !identity.merge?.includes(report.project_id) && agentCarries(report)) {
      return "Agent sẽ sửa, kiểm tra và tạo PR. Cần Chủ merge.";
    }
    if (actions.includes("approve")) return report.bases
      ? "Xem đề xuất trước khi cho Agent sửa trên bản sao riêng. PR thử và thật sẽ cần bạn duyệt riêng."
      : agentCarries(report) ? "Agent sẽ sửa, kiểm tra và tạo PR vào main. Bạn quyết định khi nào merge."
      : "Agent sẽ sửa trên bản sao riêng. Bạn kiểm tra bản vá trước khi tạo PR.";
    if (actions.includes("answer")) return "";
    if (actions.includes("refresh")) return "Yêu cầu GĐ2 kiểm tra lại trước khi duyệt đề xuất mới.";
    if (staged(ticket?.project_id) && ticket && ticket.state !== "tracking") {
      if (ticket.state === "merge_wait") return "Chọn đúng kho và nhánh đích. Hệ thống dựng sau khi gộp.";
      if (ticket.state === "live_hold") return "Mở trang và tự kiểm tra trước khi xác nhận đã hết lỗi.";
      if (ticket.state === "reply_wait") return "Gửi một phản hồi vào đúng tin gốc trên Telegram.";
      if (ticket.state === "replied" && replyReceipt(ticket)) return "Đã lưu biên nhận tin #" + replyReceipt(ticket) + ".";
      return ticket.reason && ticket.reason !== stateInfo(ticket).label ? reasonText(ticket.reason) : "";
    }
    if (ticket?.state === "pr_blocked" && ticket.reason === "agent_fixing") return "Agent sẽ đẩy bản sửa vào chính PR này rồi kiểm tra lại.";
    if (ticket?.state === "reply_wait" && ticket.agent) {
      if (ticket.reason === "agent_checking") return ticket.auto?.send
        ? "Nếu lỗi đã hết và đủ điều kiện, hệ thống tự trả lời tin gốc." : "Chờ Chủ hoặc Người duyệt gửi.";
      if (ticket.live && !["fixed", "requested"].includes(ticket.live.status)) {
        return join({ still: "Agent vẫn thấy lỗi", unsure: "Agent chưa đủ căn cứ kết luận" }[ticket.live.status]
          || "Agent không kiểm được website", reasonText(ticket.live.note || ""));
      }
    }
    if (ticket?.state === "merge_wait") return "Gộp vào main sẽ triển khai thay đổi lên trang khách hàng đang dùng.";
    if (ticket?.state === "patch_pending") return "Kiểm tra thay đổi và bằng chứng trước khi cho phép tạo PR.";
    if (ticket && ticket.state !== "tracking") return deliveryNext.get(ticket.state)?.[1] || "Kiểm tra lại trạng thái trước khi tiếp tục.";
    if (ticket?.actions?.includes("execute") && report?.approved_revision) return "Đối chiếu đề xuất đã duyệt trước khi giao việc cho Agent.";
    if (report?.state === "closed" && report.closure && (!ticket || ticket.state === "tracking")) {
      const c = report.closure;
      if (c.reason === "not_planned") return "Issue đã đóng với lý do không làm. Agent không tiếp tục xử lý.";
      if (c.reason === "duplicate") return "Issue đã đóng vì trùng lặp. Agent không tiếp tục xử lý.";
      return c.prs?.length
        ? "PR #" + c.prs[0].number + " đã merge ngoài Agent. Không có biên nhận triển khai hay phản hồi Telegram."
        : "Issue đã đóng ngoài Agent. Không có biên nhận triển khai hay phản hồi Telegram.";
    }
    if (report?.gd2_state === "quota") return "GĐ2 tự chạy tiếp khi có hạn mức. Bạn có thể đổi tài khoản hoặc model trong AI & Provider.";
    if (report?.gd2_state === "failed") return "GĐ2 đã dừng và không tự chạy lại.";
    return ({
      new: "GĐ2 sẽ phân tích khi có lượt trống.", "waiting-gd2": "GĐ2 sẽ kiểm tra yêu cầu và ghi đề xuất.",
      running: "Agent đang đối chiếu yêu cầu với mã nguồn, sau đó sẽ ghi đề xuất.",
      refreshing: "GĐ2 sẽ gửi đề xuất mới để bạn xem lại.", retry: "Hệ thống sẽ thử lại khi có thể.",
      held: "Đã dừng sau nhiều lần thử. Cần kiểm tra nhật ký dịch vụ.",
      "waiting-model": "Kiểm tra lựa chọn trong AI & Provider. Agent tiếp tục khi cả hai model khả dụng.",
      "model-blocked": "Chọn lại model trong AI & Provider rồi yêu cầu phân tích lại.",
      "needs-human": "Cần người xử lý bổ sung thông tin.", closed: "Agent không tiếp tục xử lý.",
      queued: "Agent sẽ bắt đầu khi có lượt trống.", executing: "Agent kiểm tra trên bản sao riêng trước khi giao bản vá.",
      rejected: "Agent không sửa mã. Lịch sử được giữ.", "review-ready": "Xem bản sửa và kết quả kiểm tra.",
      "execution-failed": "Xem lý do dừng trong kết quả xử lý.", stale: "Kiểm tra lại yêu cầu và đề xuất."
    })[report?.state] || (ticket ? deliveryNext.get("tracking")[1] : "");
  }

  function nextCard(ticket, report, data) {
    const card = element("section", "delivery-card delivery-next");
    card.id = "ticket-decision";
    card.setAttribute("aria-label", "Việc tiếp theo");
    const info = ticketStatus(ticket, report, data);
    const state = element("h3", "delivery-kicker", info.label);
    state.id = "ticket-state";
    card.append(state);
    const pending = deliveryPending.get(selectedKey()) || report && reportPost(report);
    const choices = ticketActions(ticket, report, true);
    const mine = nextDecision(choices, info, ticket);
    card.dataset.who = ticket?.paused ? "hold" : mine ? "me" : info.who;
    if (deliveryToast) card.append(deliveryToastNode());
    if (deliveryToast?.ticket === selectedKey()) {
      const others = boardCards().filter(row => row.mine && row.key !== selectedKey()).sort(ticketOrder);
      if (others.length) card.append(deliveryButton("Ticket tiếp theo cần bạn (" + others.length + ")", "",
        () => setDeliveryArea(others[0].area, others[0].number, others[0].project_id), "next-ticket"));
    }
    if (pending) {
      if (!deliveryToast) card.append(element("p", "", pending.label));
      return card;
    }
    if (manualLane(report)) {
      if (manualLane(report) === "mine" && manualGeneration(report.project_id)) {
        card.append(deliveryButton("Xem và xác nhận phân tích", "delivery-primary",
          event => openManualReview(report, event.currentTarget), "manual-open"));
      }
      return card;
    }
    const actions = report?.csrf_token ? reportDecisions(report) : [];
    if (actions.includes("approve") && report.plan?.summary) {
      card.append(richText("p", "ticket-brief", brief(report.plan.summary, 165)));
    }
    const text = nextExplanation(ticket, report, actions, info);
    if (text && text !== info.label) card.append(element("p", "ticket-task", text));
    if (cancelling(ticket?.state) || cancelling(report?.state)) return card;
    if (actions.length) card.append(agentDecision(report, actions));
    const shown = element("div", "delivery-actions"), extra = element("div", "delivery-actions");
    if (ticket) {
      if (ticket.reason === "merge_permission") card.append(element("p", "delivery-why",
        "Lượt duyệt trước không có quyền merge hoặc quyền đã bị thu hồi. PR chờ người có quyền merge."));
      if (["patch_pending", "pr_pending"].includes(ticket.state) && ticket.permitted && deliveryResults.has(ticket.reason)) {
        card.append(element("p", "delivery-why", "Bước tự động đã dừng. " + deliveryResults.get(ticket.reason) + ". Hệ thống không tự thử lại."));
      }
      const reasons = (ticket.blocked || []).filter(code => deliveryBlocks.has(code));
      if (reasons.length) {
        const list = element("ul", "delivery-why");
        for (const code of reasons) list.append(element("li", "", deliveryBlocks.get(code)));
        card.append(list);
      }
      if (ticket.state === "content_wait") {
        const missing = ticket.pr?.filter(pull => !pull.proofs || Object.values(pull.proofs).some(value => value !== "pass"));
        if (missing?.length) card.append(element("p", "delivery-why",
          "Chưa đủ bằng chứng triển khai cho " + missing.map(pull => "PR #" + pull.number).join(", ") + "."));
      }
      if (identity.role === "viewer") return card;
      const stagedTicket = staged(ticket.project_id);
      let primary = mine?.action || deliveryNext.get(ticket.state)?.[2];
      if (stagedTicket) {
        for (const cell of releaseCells(ticket) || []) {
          const moves = releaseActions(ticket, cell);
          if (!moves.length) continue;
          const row = element("div", "delivery-actions");
          card.append(element("h4", "", join(cell.repo.toUpperCase(), "PR #" + cell.pr, cell.target)));
          if (cell.target === "staging" && cell.state === "merge_wait") card.append(element("p", "delivery-why", carriedText(cell)));
          for (const action of moves) {
            row.append(deliveryButton(mergeLabel(cell, action), card.querySelector(".delivery-primary") || row.childElementCount
              ? "" : "delivery-primary", () => confirmMerge(ticket, cell, action), [action, cell.target, cell.repo].join("-")));
          }
          card.append(row);
        }
        if (ticket.actions?.includes("confirm_live") && liveAsked(ticket)) shown.append(siteLink(ticket, liveAsked(ticket)));
      }
      if (!adminSource(ticket, report) && ticket.actions?.includes("approve_send") && (ticket.reply || ticket.draft)?.text) {
        card.append(element("p", "delivery-quote", (ticket.reply || ticket.draft).text));
      }
      const more = deliveryNext.get(ticket.state)?.[4] || [];
      for (const { action } of choices) {
        if (decisionLabels.has(action) || action === "review_release") continue;
        if (stagedTicket && !ticket.actions?.includes(action)) continue;
        const group = action === "stop_ticket" || action !== primary &&
          (more.includes(action) || !ticket.actions?.includes(action) && action !== "open_pr") ? extra : shown;
        group.append(actionNode(action, ticket, action === primary && !card.querySelector(".delivery-primary")));
      }
      if (!adminSource(ticket, report) && (stagedTicket || deliveryEditElsewhere.has(ticket.state)) && ticket.actions?.includes("edit_draft")
          && !choices.some(move => move.action === "edit_draft")) shown.append(actionNode("edit_draft", ticket, false));
      const last = ticket.last_command;
      if (last?.status === "rejected") card.append(element("p", "delivery-why", "Yêu cầu gần nhất (" + (deliveryLabels.get(last.action) || last.action)
        + ") bị từ chối: " + (deliveryResults.get(last.code) || last.code) + "."));
    }
    if (report?.csrf_token && choices.some(move => move.action === "cancel" && !move.why)) {
      extra.append(deliveryButton("Hủy ticket", "delivery-danger", () => openDeliveryDialog(decisionSpec("cancel", report)), "action-cancel"));
    }
    if (shown.childElementCount) card.append(shown);
    if (extra.childElementCount) {
      const details = element("details", "delivery-more");
      details.dataset.key = "other-actions";
      details.append(element("summary", "", "Thao tác khác"), extra);
      card.append(details);
    }
    return card;
  }

  const environments = { staging: "Thử", master: "Thật" };
  const mergeLabels = { approve_external: "Cho nhóm gộp trên GitHub", merge: "Gộp bằng Listener" };
  const mergeLabel = (cell, action) => cell.state === "merge_unknown" ? "Xác nhận lần gộp này" : mergeLabels[action];
  const noRun = "Đã gộp · Chưa thấy lần dựng";
  const siteOf = (ticket, target) => projectById(ticket.project_id)?.release_sites?.[target];
  // The site the Agent could not clear, for this very release. Only then does the word of the Owner count.
  const liveAsked = ticket => ticket.state === "live_hold" && Object.keys(environments).find(target =>
    ["still", "unsure", "failed"].includes(ticket.live?.[target]?.verdict) && /^[a-f0-9]{64}$/.test(ticket.live[target].release_id));
  const replyReceipt = ticket => ticket.receipt?.status === "sent" && Number.isSafeInteger(ticket.receipt.message_id)
    && ticket.receipt.message_id > 0 ? ticket.receipt.message_id : null;
  const releaseRepo = (ticket, cell) => projectById(ticket.project_id)?.release_repos?.[cell.repo];
  function releaseCells(ticket) {
    return Array.isArray(ticket?.prs) && ticket.prs.every(cell => cell && typeof cell.repo === "string"
      && Object.hasOwn(environments, cell.target) && releaseRepo(ticket, cell)) ? ticket.prs : null;
  }

  function pullLink(ticket, pull) {
    const url = /^https:\/\/github\.com\/([\w.-]+\/[\w.-]+)\/pull\/([1-9]\d*)$/i.exec(pull?.url);
    const release = staged(ticket.project_id);
    const repo = release ? releaseRepo(ticket, pull) : projectById(ticket.project_id)?.repo;
    return url && url[1].toLowerCase() === repo?.toLowerCase() && Number(url[2]) === (release ? pull.pr : pull.number);
  }

  function proofText(cell) {
    const { run, build_job, deploy_job, served } = cell.proofs || {};
    if (!cell.merge_sha || !cell.run_id || !cell.attempt || run?.id !== cell.run_id || run.attempt !== cell.attempt
        || !build_job?.id || !deploy_job?.id) return "";
    if (served === "rollout") return "Máy chủ đã chạy bản mới. Kiểm tra sức khỏe đạt.";
    if (served === "page_time") return "Ba lần đọc giờ cập nhật trang đều khớp thời gian dựng.";
    return "";
  }

  function livePassed(ticket, target) {
    const live = ticket.live?.[target];
    const cells = releaseCells(ticket)?.filter(cell => cell.target === target);
    return live?.verdict === "fixed" && /^[a-f0-9]{64}$/.test(live.release_id)
      && cells?.length && cells.every(cell => cell.state === "verified" && proofText(cell));
  }

  const carriedText = cell => "Mang theo " + cell.carried + " thay đổi đã có trên master";
  const mergeStates = {
    draft: ["Bản nháp", "idle"], merge_wait: ["Chờ duyệt", "need"], merging: ["Đang gộp", "run"],
    external_wait: ["Chờ nhóm gộp", "hold"], merged: ["Đã gộp", "run"], deploy_wait: ["Chờ triển khai", "hold"],
    verified: ["Đã chạy đúng bản", "ok"], deploy_unverified: ["Chưa xác minh bản chạy", "danger"],
    merge_unknown: ["Chưa rõ kết quả gộp", "danger"], approval_void: ["Cần duyệt lại", "danger"]
  };

  function releaseLock(ticket, cell) {
    const policy = deliveryPolicy(ticket.project_id);
    if (reportsFor(ticket.project_id).some(r => r.number === ticket.number && cancelling(r.state))) return "Đã yêu cầu hủy ticket.";
    if (!policy?.enabled || policy.stopped || shipFor(ticket.project_id)?.stale) return "GĐ3 đang tắt, tạm dừng hoặc thiếu dữ liệu mới.";
    if (deliveryPending.has(reportKey(ticket))) return "Đang chờ ghi nhận lệnh.";
    const cells = releaseCells(ticket);
    if (!cells || cells.some(p => !pullLink(ticket, p)
        || cells.filter(other => other.repo === p.repo && other.pr === p.pr).length !== 1
        || Object.keys(environments).some(target => cells.filter(other => other.repo === p.repo && other.target === target).length !== 1))) {
      return "Chưa đủ PR thử và thật của từng kho.";
    }
    if (ticket.paused || !["merge_wait", "merge_unknown"].includes(ticket.state) || cell.state !== ticket.state || cell.merge_sha) {
      return "Chưa đến lượt gộp PR này.";
    }
    if (cell.target === "master" && !livePassed(ticket, "staging")) return "Chưa kiểm tra đạt bản thử.";
    if (cell.target === "staging" && cell.state === "merge_wait" && !(Number.isInteger(cell.carried) && cell.carried >= 0)) return "Chưa rõ số thay đổi đi kèm.";
    if (!pullLink(ticket, cell) || !Number.isInteger(cell.pr) || cell.pr < 1 || !Object.hasOwn(environments, cell.target)
        || ![cell.head_sha, cell.base_sha, cell.tree_sha].every(v => /^[a-f0-9]{40}$/.test(v))) return "Thiếu mã PR hoặc mã nguồn đã kiểm.";
    return "";
  }

  function releaseActions(ticket, cell) {
    if (!["merge_wait", "merge_unknown"].includes(cell.state) || releaseLock(ticket, cell)) return [];
    return Object.keys(mergeLabels).filter(action => ticket.actions?.includes(action) && cell.actions?.includes(action)
      && (action === "approve_external" || cell.state === "merge_wait") && (action !== "merge" || cell.can_merge === true && [ticket.gates, deliveryOverview(ticket.project_id)?.gates]
        .every(gates => gates?.github_write === true && gates["merge_" + cell.target] === true)));
  }

  function confirmMerge(ticket, cell, action) {
    const { repo, target, pr, head_sha, base_sha, tree_sha } = cell;
    const payload = { repo, target, pr, head_sha, base_sha, tree_sha,
      staging_release_id: target === "master" ? ticket.live.staging.release_id : null };
    const label = mergeLabel(cell, action), team = action === "approve_external", done = cell.state === "merge_unknown";
    openDeliveryDialog({ project: ticket.project_id, ticket: ticket.number, revision: ticket.revision,
      action, title: label + " · " + repo.toUpperCase() + " #" + pr, ok: label,
      payload: () => payload, body: [
        element("p", "", join(reportName(ticket.project_id), "Ticket #" + ticket.number, ticket.title)),
        pairs([["Đích", environments[target] + " · " + target], ["Nguồn", short(head_sha)],
          ...(team ? [] : [["Nền", short(base_sha)], ["Cây đã kiểm", short(tree_sha)]])]),
        target === "master" ? element("p", "delivery-why", "Bản trên master sẽ được triển khai lên trang khách hàng đang dùng.") : null,
        target === "staging" && !done ? element("p", "delivery-why", carriedText(cell)) : null,
        element("p", "", done ? "Nhóm đã gộp PR này trước khi bạn duyệt. Xác nhận để Listener theo dõi lần dựng và kiểm trang."
          : "PR không chạy CI. " + (team ? "Nhóm bỏ nháp và gộp đúng PR này. Nhánh đích có thêm thay đổi khác thì lượt duyệt vẫn còn hiệu lực."
            : "Listener sẽ bỏ nháp và gộp PR này."))],
      guard: () => {
        const current = deliveryTicket, next = current?.prs?.find(p => p.repo === repo && p.pr === pr);
        if (selectedKey() !== reportKey(ticket) || current?.revision !== ticket.revision || !next
            || next.target !== target || next.state !== cell.state || next.head_sha !== head_sha
            || !team && (next.base_sha !== base_sha || next.tree_sha !== tree_sha || next.carried !== cell.carried) || !releaseActions(current, next).includes(action)
            || target === "master" && current.live.staging.release_id !== payload.staging_release_id) return "PR đã đổi. Hãy kiểm tra lại.";
        return "";
      } });
  }

  function releaseCell(ticket, cell) {
    const box = element("section", "release-cell");
    const name = cell.repo.toUpperCase();
    const top = element("div", "agent-line");
    if (pullLink(ticket, cell)) {
      const link = element("a", "delivery-link", name + " · PR #" + cell.pr);
      link.href = cell.url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      top.append(link);
    } else top.append(element("b", "", name + " · Thiếu PR"));
    const missing = cell.merge_sha && !cell.run_id && ["merged", "deploy_wait"].includes(cell.state);
    const asked = cell.state === "merge_unknown" && cell.actions?.includes("approve_external");
    const proof = cell.state === "verified" && proofText(cell);
    const status = missing ? [noRun, "hold"] : asked ? ["Nhóm đã gộp", "need"]
      : cell.state === "verified" && !proof ? mergeStates.deploy_unverified : mergeStates[cell.state] || ["Chưa rõ trạng thái", "danger"];
    top.append(deliveryTag(...status));
    box.append(top);
    const line = (value, cls = "agent-note") => box.append(element("p", cls, value));
    if (cell.state === "verified") {
      line(proof || "Thiếu bằng chứng bản đang chạy.", proof ? "agent-ok" : "delivery-why");
    }
    const actions = releaseActions(ticket, cell);
    if (cell.state === "merge_wait" || asked) {
      const lock = releaseLock(ticket, cell);
      if (lock) line(lock, "delivery-why");
      else if (cell.target === "staging" && !asked) line(carriedText(cell), "delivery-why");
      if (cell.needs_owner_merge) line("Cần Chủ merge", "delivery-why");
      else if (!asked && !actions.includes("merge") && !cell.reason && !lock) line("Listener chưa có quyền gộp.");
    }
    const reason = cell.target === "staging" && cell.state === "merge_wait"
      ? cell.reason?.split(" · ").filter(text => text !== carriedText(cell)).join(" · ") : cell.reason;
    if (missing) line("Lần dựng kế tiếp của nhóm sẽ mang theo bản này. Bạn chưa cần làm gì.");
    else if (reason) line(reasonText(reason));
    else if (cell.state === "draft") line(cell.target === "master" && ticket.live?.staging?.verdict !== "fixed"
      ? "Chờ kiểm tra đạt bản thử." : "Chờ bước trước hoàn tất.");
    else if (cell.state === "external_wait") line("Nhóm gộp trên GitHub. Listener sẽ đọc lại kết quả.");
    return box;
  }

  function siteLink(ticket, target) {
    const url = siteOf(ticket, target);
    if (!url) return element("span", "delivery-why", "Chưa có địa chỉ trang.");
    const link = element("a", "action-btn delivery-link", "Mở trang " + environments[target].toLowerCase());
    link.href = url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    return link;
  }

  function releasePanel(ticket) {
    if (!releaseCells(ticket)) return deliveryCardBlock("PR và triển khai", element("p", "delivery-why", "Thiếu dữ liệu PR. Hãy tải lại."));
    // A PR the team had merged before the cancel stays merged. The reason names it.
    const merged = ticket.state === "cancelled" && ticket.reason && ticket.reason !== "Đã hủy" ? element("p", "delivery-why", ticket.reason) : null;
    if (!ticket.prs.length && ticket.state === "cancelled") return merged && deliveryCardBlock("PR và triển khai", merged);
    if (!ticket.prs.length && ticket.state === "tracking") return null;
    const panel = deliveryCardBlock("PR và triển khai", element("p", "agent-note", "PR không chạy CI. Hệ thống dựng sau khi gộp."));
    panel.classList.add("release-panel");
    if (merged) panel.append(merged);
    const repos = Object.keys(projectById(ticket.project_id)?.release_repos || {}).filter(key => ticket.prs.some(p => p.repo === key));
    if (!repos.length) panel.append(element("p", "agent-note", ticket.reason || "Chưa có PR."));
    for (const [target, title] of Object.entries(environments)) {
      if (!repos.length) break;
      const row = element("section", "release-row"), grid = element("div", "release-cells");
      const live = ticket.live?.[target], parts = repos.map(key => ticket.prs.find(p => p.repo === key && p.target === target));
      row.append(element("h4", "", title + " · " + target));
      if (parts.some(p => p?.merge_sha) && parts.some(p => !p?.merge_sha)) {
        row.append(element("p", "delivery-why", "Đã gộp một phần · Còn " + repos.filter((_, i) => !parts[i]?.merge_sha).join(", ").toUpperCase()));
      }
      parts.forEach((part, i) => grid.append(part ? releaseCell(ticket, part) : element("p", "delivery-why", repos[i].toUpperCase() + " · Chưa có PR")));
      row.append(grid);
      if (live) {
        const verified = livePassed(ticket, target);
        const verdict = { fixed: "Đã hết lỗi", still: "Vẫn còn lỗi", unsure: "Agent chưa kết luận được",
          failed: "Agent chưa kiểm được", requested: "Agent đang kiểm" }[live.verdict] || "Chưa có kết quả";
        row.append(element("p", verified ? "agent-ok" : "delivery-why", join("Kiểm tra trang " + title.toLowerCase(),
          !verified && live.verdict === "fixed" ? "Thiếu bằng chứng bản đang chạy" : verdict, live.note)));
      }
      panel.append(row);
    }
    if (ticket.reason && repos.length && ticket.reason !== stateInfo(ticket).label) panel.append(element("p", "agent-note", reasonText(ticket.reason)));
    return panel;
  }

  function proofCard(pull, proofs) {
    if (!proofs) {
      return deliveryCardBlock("Bằng chứng triển khai", element("p", "agent-note",
        "Chưa có vì PR chưa merge. Cần đủ 5 bằng chứng mới tính là đã triển khai."));
    }
    const rows = deliveryProofs.map(([key, name]) => [proofs[key] || "wait", name, ""]);
    const passed = rows.filter(row => row[0] === "pass").length;
    return deliveryCardBlock("Bằng chứng triển khai · " + passed + "/5 " + (passed === 5 ? "— Đã triển khai"
      : "— Chưa được tính là đã triển khai"), checkList(rows));
  }

  function ciCard(pull) {
    const reasons = new Set(pull.reasons);
    const state = (bad, waiting) => !pull.checked ? "wait" : bad.some(code => reasons.has(code)) ? "fail"
      : waiting?.some(code => reasons.has(code)) ? "wait" : "pass";
    return deliveryCardBlock("CI và điều kiện merge", checkList([
      [state(["ci_failed", "job_failed"], ["ci_running", "ci_missing"]), "CI trên đúng head và base", ""],
      [state(["draft", "pr_closed"]), "PR đang mở và không còn là draft", ""],
      [state(["not_mergeable"]), "Không xung đột", ""],
      [state(["changes_requested"]), "Không có review chặn", ""],
      [state(["behind_main", "main_unknown", "head_changed", "wrong_base", "fork"]), "Đúng head đã duyệt, theo main mới nhất", ""],
      [state(["uncovered_files", "shared_blocked", "report_changed", "ticket_changed", "issue_closed",
        "issue_needs_human", "source_stale", "old_generation"]), "Chỉ gồm tệp và ticket đã được duyệt",
        pull.uncovered.length ? "Tệp ngoài phạm vi: " + pull.uncovered.join(", ") : ""]
    ]));
  }

  function prArea(ticket) {
    if (ticket.step < 5) {
      return [deliveryCardBlock("PR", element("p", "agent-note", "Chưa tới bước này. Cần duyệt bản vá trước."))];
    }
    if (!ticket.pr.length) {
      return [deliveryCardBlock("PR", element("p", "", "Chưa có PR cho ticket này."),
        pairs([["Repo", reportProject()?.repo || "—"], ["Đích bắt buộc", "main"]])), proofCard(null, null)];
    }
    const nodes = [];
    for (const pull of ticket.pr) {
      const merged = Boolean(pull.merge_sha);
      let link;
      if (pullLink(ticket, pull)) {
        link = element("a", "", "Mở PR trên GitHub");
        link.href = pull.url;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
      }
      const files = element("ul", "delivery-files");
      for (const path of pull.files) files.append(element("li", "", path));
      const others = pull.tickets.filter(t => t.number !== ticket.number);
      nodes.push(deliveryCardBlock("PR #" + pull.number,
        pairs([["Đích", "main"],
          ["Trạng thái", merged ? "Đã merge vào main" : pull.state === "open" ? "Đang mở" : "Đã đóng"]]),
        pull.files.length ? files : null,
        others.length ? element("p", "delivery-why", "PR này dùng chung với ticket "
          + others.map(t => "#" + t.number).join(", ") + ". Mỗi ticket có nháp phản hồi riêng.") : null, link));
      const grid = element("div", "delivery-grid");
      if (merged) grid.append(proofCard(pull, pull.proofs), ciCard(pull));
      else grid.append(ciCard(pull), proofCard(pull, pull.proofs));
      nodes.push(grid);
    }
    return nodes;
  }

  // Listener answers "ok" together with the hash of what it read; anything else it says is a failure.
  function deliverySourceState(source) {
    if (!source.code) return "wait";
    return source.code === "ok" && /^[a-f0-9]{64}$/.test(source.source_sha || "") ? "pass" : "fail";
  }

  const sourceName = source => source.chat_id ? "Nhóm " + source.chat_id : reportName();

  function replyArea(ticket) {
    const state = ticket.state;
    const draft = ticket.draft;
    const reached = state === "content_wait" || state.startsWith("reply") || ["replied", "self_replied", "skipped"].includes(state);
    const nodes = [];
    const source = ticket.source || {};
    let body = null;
    if (ticket.receipt?.status === "sent" && ticket.receipt.message_id) {
      body = deliveryCardBlock("Biên nhận", pairs([["Tin đã gửi", ticket.receipt.message_id],
        ["Trả lời tin", source.message_id], ["Nguồn", ticket.receipt.code === "manual" ? "Đối soát tay" : "Listener gửi"],
        ["Lúc", stamp(ticket.receipt.at)]]), draft ? element("p", "delivery-quote", draft.text) : null);
    } else if (state === "reply_unknown") {
      body = deliveryCardBlock("Lần gửi gần nhất", deliveryTag("Kết quả chưa rõ", "danger"),
        element("p", "", "Đã gọi gửi, chưa nhận biên nhận. Không tự thử lại."),
        draft ? element("p", "delivery-quote", draft.text) : null);
    } else if (draft) {
      const written = draft.origin === "agent" ? "Câu này do Agent soạn. " : "";
      const note = draft.needs_description ? "Cần viết phần mô tả trong nháp trước khi gửi hoặc tự gửi."
        : ticket.auto.send ? written + "Tự gửi khi triển khai xong. Sửa trước khi triển khai xong thì gửi câu đã sửa, "
          + "sửa sau đó thì chờ bạn duyệt gửi."
          : "Chờ Chủ hoặc Người duyệt gửi.";
      body = deliveryCardBlock("Nháp phản hồi (r" + draft.revision + ")",
        element("p", "delivery-quote", draft.text), element("p", "agent-note", note));
    } else {
      body = deliveryCardBlock("Nháp phản hồi", element("p", "agent-note",
        "Chưa có nháp. Nháp được tạo sau khi duyệt bản vá."));
    }
    const sourceState = deliverySourceState(source);
    const gates = deliveryOverview()?.gates || {};
    const conditions = deliveryCardBlock("Điều kiện gửi", checkList([
      [reached ? (state === "content_wait" ? "wait" : "pass") : "wait", "Triển khai đủ toàn bộ nội dung",
        reached ? (state === "content_wait" ? "Còn nội dung chưa triển khai." : "") : "Chưa đủ bằng chứng triển khai."],
      ...(ticket.agent ? [[{ fixed: "pass", requested: "wait" }[ticket.live?.status] || (ticket.live ? "fail" : "wait"),
        "Agent mở lại website thật, lỗi đã hết", reasonText(ticket.live?.note || "")]] : []),
      [sourceState, "Tin gốc theo biên nhận GĐ1", sourceState === "pass" ? "Còn tồn tại, đúng nhóm và topic"
        : sourceState === "fail" ? "Không xác minh được ("
          + (source.code === "ok" ? "thiếu mã kiểm tin gốc" : source.code) + ")" : "Chờ Listener xác minh"],
      [deliveryOverview()?.route_live ? "pass" : "wait", "Nguồn live và phiên route", ""],
      [gates.telegram_send ? "pass" : "fail", "Gửi Telegram đã bật trên máy chủ",
        gates.telegram_send ? "" : "Đang tắt trong cấu hình. Chưa gửi được."]
    ]));
    const grid = element("div", "delivery-grid");
    grid.append(body, conditions);
    nodes.push(grid);
    if (ticket.content_changed) {
      nodes.unshift(element("p", "delivery-why",
        "Nội dung ticket đã đổi sau khi triển khai. Không tự gửi; bạn cần duyệt lại."));
    }
    return nodes;
  }

  const historyWords = new Map([
    ["merge_permission", "Chờ người có quyền merge"],
    ...deliveryLabels, ["set_policy", "Đổi công tắc"], ["emergency_stop", "Dừng khẩn cấp"], ["resume", "Tiếp tục GĐ3"],
    ["admit", "Nhận ticket"], ["state", "Đổi trạng thái"], ["unqueue", "Thu hồi ủy quyền đang chờ"]
  ]);

  function historyText(row) {
    const word = staged(ownerId()) && mergeLabels[row.action] || historyWords.get(row.action) || row.action;
    const move = row.after ? " · " + (deliveryStates.get(row.after)?.[2] || row.after) : "";
    let detail = row.detail || "";
    try {
      const parsed = JSON.parse(detail);
      if (parsed?.result) detail = deliveryResults.get(parsed.result) || parsed.result;
      else if (parsed?.message_id) detail = "tin " + parsed.message_id;
    } catch {
      detail = deliveryResults.get(detail) || detail;
    }
    return [word + move, detail];
  }

  function ticketHistory(ticket) {
    const details = element("details", "delivery-card");
    const list = element("ul", "delivery-rows");
    for (const row of ticket.history) {
      const [word, detail] = historyText(row);
      const item = element("li");
      item.append(element("span", "", stamp(row.at) + " · " + (row.actor_name || row.actor) + " · " + word),
        element("span", "agent-note", detail));
      list.append(item);
    }
    if (!ticket.history.length) list.append(element("li", "", "Chưa có thao tác."));
    details.append(element("summary", "", "Lịch sử của ticket"), list);
    return details;
  }

  // --- The board: who holds each ticket now. A card can be dragged to the column of its next step; that only opens
  // the confirmation of this step. The server still decides what is allowed. ---
  const boardColumns = [["mine", "Cần bạn", "Không có việc nào chờ bạn."], ["confirm", "Đã xác nhận", "Chưa có ticket chờ sửa mã."],
    ["work", "Đang phân tích và sửa", "Chưa có ticket nào."], ["ship", "PR và triển khai", "Chưa có ticket nào."],
    ["done", "Xong", "Chưa có ticket nào xong."], ["cancel", "Đã hủy", "Chưa có ticket nào bị hủy."]];
  const columnTitle = place => boardColumns.find(([key]) => key === place)[1];
  const boardDone = 8;
  const ticketTime = value => {
    const seconds = typeof value === "number" ? value : Date.parse(value) / 1000;
    return Number.isFinite(seconds) && seconds > 0 ? seconds : undefined;
  };

  function reportCard(report, ticket) {
    const id = (ticket || report).project_id, number = ticket?.number ?? report.number;
    const lane = manualLane(report);
    if (lane && (!ticket || ticket.state === "tracking" && !ticket.paused)) {
      const mine = lane === "mine";
      return { ...reportInfo(report), number, project_id: id, key: ticketKey(id, number), title: ticketTitle(report),
        at: ticketTime(report.updated_at || report.seen), mine, place: lane, early: true, phase: "proposal",
        area: "ticket", actions: [], manual: true, hint: mine && manualGeneration(id) ? "Xác nhận phân tích" : "" };
    }
    const status = ticket ? stateInfo(ticket, report) : { area: "ticket", ...reportInfo(report) };
    const cancelled = cancelling(report?.state) || cancelling(ticket?.state);
    const pending = deliveryPending.has(ticketKey(id, number));
    const actions = ticketActions(ticket, report);
    const first = nextDecision(actions, status, ticket);
    const mine = Boolean(first);
    const followsReport = !ticket || ticket.state === "tracking" && !ticket.paused;
    const closed = status.who === "done" || followsReport && ["closed", "rejected"].includes(report?.state);
    const confirm = report?.state === "queued" || report?.line?.stage === "gd3" && !report.line.running;
    const waiting = identity.role === "viewer" && (status.who === "owner" || ticket?.needs_owner_merge
      || followsReport && ["awaiting-approval", "gd2-unclear"].includes(report?.state));
    const place = cancelled ? "cancel" : mine || waiting ? "mine" : closed ? "done" : followsReport && confirm ? "confirm"
      : status.area !== "ticket" || followsReport && report?.state === "review-ready" ? "ship" : "work";
    const finished = cancelled || closed || ["closed", "rejected"].includes(report?.state)
      || ["replied", "self_replied", "skipped", "rejected"].includes(ticket?.state);
    const files = report?.files?.source === "patch" ? report.files : ticket?.files || report?.files;
    // The Owner's column can contain a proposal, a patch or a PR. Compare their actual stages.
    const phase = ticket && (ticket.state !== "tracking" || ticket.open_pr || ticket.prs?.length) || report?.state === "review-ready" ? "ship"
      : confirm ? "queued" : report?.state === "executing" ? "fixing" : "proposal";
    return { ...status, number, project_id: id, key: ticketKey(id, number), title: ticketTitle(ticket) || ticketTitle(report) || "Ticket #" + number,
      phase, files, finished, early: phase === "proposal" && (!report || ["new", "waiting-gd2", "refreshing"].includes(report.state)),
      at: ticketTime(ticket?.updated_at) || ticketTime(report?.updated_at || report?.seen), place, mine, actions,
      hint: first ? first.word || deliveryLabels.get(first.action) : "",
      step: ticket?.step, line: followsReport && ["work", "confirm"].includes(place) ? report?.line : null,
      ...(pending && !cancelled ? { label: "Đang ghi lệnh của bạn", tone: "run" } : {}) };
  }

  function boardCards() {
    const rows = new Map();
    for (const row of view === "overview" ? overviewProgress : boardSource?.items || []) {
      const id = projectId(row);
      if (!inScope(id)) continue;
      const key = ticketKey(id, row.number);
      rows.set(key, { ...sessionInfo(row), number: row.number, key, project_id: id, area: "ticket",
        at: ticketTime(row.updated_at), title: ticketTitle(row) || "Ticket #" + row.number, detail: row.last_detail,
        files: row.files, phase: "proposal", early: true,
        place: ["published", "done"].includes(row.status) ? "done" : "work", actions: [], mine: false });
    }
    const add = (key, card) => {
      card.files ??= rows.get(key)?.files; // GĐ2 can appear on the board before the first report.
      rows.set(key, card);
    };
    for (const id of (view === "overview" ? overviewFeeds : feeds).keys()) {
      if (!inScope(id)) continue;
      const reports = new Map(reportsFor(id).map(item => [reportKey(item), item]));
      for (const ticket of deliveryTickets(id)) {
        const key = reportKey(ticket);
        add(key, reportCard(reports.get(key), ticket));
        reports.delete(key);
      }
      for (const [key, report] of reports) add(key, reportCard(report, null));
    }
    const cards = [...rows.values()];
    if (view === "overview") return cards;
    for (const id of feeds.keys()) {
      if (!feed(id).order) continue;
      for (const stage of ["gd2", "gd3"]) {
        boardLine(cards, stage, id).forEach((card, index) => {
          card.queueIndex = index;
          if (stage === "gd3") card.position = index + 1;
        });
      }
    }
    for (const key of boardAsk?.keys || []) {
      const asked = rows.get(key);
      if (asked) Object.assign(asked, { place: boardAsk.to, label: "Chờ bạn xác nhận", tone: "need", hint: "", line: null, asked: true });
    }
    return cards;
  }

  const fileSources = { repro: "Dự kiến", plan: "Theo đề xuất", patch: "Theo bản vá" };

  /** Compare each pair once. A link is only as certain as its weaker source. */
  function ticketImpact(cards) {
    const result = new Map(), stages = ["ship", "fixing", "queued", "proposal"], levels = Object.keys(fileSources);
    for (const card of cards) {
      if (card.finished || ["done", "cancel"].includes(card.place)) continue;
      const paths = new Set(), dirs = new Set(), hits = [], nearby = [], level = levels.indexOf(card.files?.source);
      for (const file of level >= 0 && Array.isArray(card.files.paths) ? card.files.paths : []) {
        if (!file || typeof file.path !== "string" || !file.path || typeof file.repo !== "string") continue;
        const { repo, path } = file;
        const prefix = repo ? repo.toUpperCase() + " · " : "";
        paths.add(prefix + path);
        const dir = path.slice(0, path.lastIndexOf("/") + 1);
        if (dir && dir !== "src/") dirs.add(prefix + dir);
      }
      if (paths.size) for (const row of result.values()) {
        if (row.card.project_id !== card.project_id || !row.paths.size) continue;
        const shared = [...paths].filter(path => row.paths.has(path));
        const names = shared.length ? shared : [...dirs].filter(dir => row.dirs.has(dir));
        if (!names.length) continue;
        const order = stages.indexOf(card.phase) - stages.indexOf(row.card.phase)
          || (card.position && row.card.position ? card.position - row.card.position : 0);
        const first = order < 0 ? card.number : order > 0 ? row.card.number : null;
        const source = levels[Math.min(level, row.level)];
        (shared.length ? hits : nearby).push({ other: row.card, names, first, source });
        (shared.length ? row.hits : row.nearby).push({ other: card, names, first, source });
      }
      result.set(card.key, { card, level, paths, dirs, hits, nearby });
    }
    return result;
  }

  function impactSection(rows, confirming = false) {
    const overlap = rows.some(row => row.hits.length);
    if (!rows.length || confirming && !overlap) return null;
    const section = deliveryCardBlock("Ảnh hưởng tới ticket khác");
    section.classList.add("impact");
    const selected = new Set(rows.map(row => row.card.key));
    for (const { card, paths, hits, nearby } of rows) {
      if (!confirming && !hits.length) section.append(element("p", "agent-note", paths.size
        ? join(fileSources[card.files.source], "Chưa thấy ticket đang mở nào khác cùng sửa các tệp đã biết.")
        : card.early ? "Chưa xác định. Có sau khi GĐ2 phân tích xong." : "Chưa đủ dữ liệu về các tệp của ticket này."));
      for (const [kind, matches] of [["Trùng tệp", hits], ["Cùng thư mục", confirming ? [] : nearby]]) {
        for (const { other, names, first, source } of matches) {
          if (selected.has(other.key) && other.number < card.number) continue;
          const line = element("div", "impact-row");
          if (confirming) line.append(element("strong", "", "#" + card.number + " và #" + other.number));
          else {
            const title = element("a", "", join("#" + other.number, other.title));
            title.href = ticketHref(other.project_id, other.number);
            line.append(title, deliveryTag(other.label, other.tone));
          }
          const files = element("div", "impact-files");
          const label = source === "repro" && matches === hits ? "Có thể trùng tệp" : kind;
          files.append(element("span", "agent-note", join(label, fileSources[source])), ...names.map(name => element("code", "", name)));
          line.append(element("span", "impact-order", first ? "Nên hoàn tất #" + first + " trước." : "Hai ticket ở cùng bước. Hãy chọn thứ tự."), files);
          section.append(line);
        }
      }
    }
    if (overlap) section.append(element("p", "agent-note", "Sau khi gộp ticket đầu tiên, ticket còn lại có thể cần phân tích lại vì các tệp đã thay đổi."));
    return section;
  }

  /** The cards of one Agent in the order it takes them: the running one, then the line. */
  function boardLine(cards, stage, id) {
    const agentOrder = feed(id)?.order;
    const at = card => { const index = (agentOrder || []).indexOf(card.number); return index < 0 ? Infinity : index; };
    return cards.filter(card => card.project_id === id && card.line?.stage === stage && !card.line.running)
      .sort((a, b) => (at(a) === at(b) ? 0 : at(a) - at(b)) || a.number - b.number);
  }

  // What a drop in a column does. A step that needs more than one answer, like a reconciliation, stays on the ticket.
  const boardSteps = new Map([["approve_patch", "ship"], ["create_pr", "ship"], ["merge", "ship"], ["approve_head", "ship"], ["recheck", "ship"], ["confirm_live", "ship"],
    ["verify_source", "ship"], ["rework", "work"], ["approve_send", "done"], ["skip", "done"], ["reject_patch", "done"], ["stop_ticket", "mine"]]);
  const boardWords = new Map([["review_release", "Xem và duyệt từng PR"], ["approve_patch", "Duyệt bản vá"], ["create_pr", "Tạo PR"], ["merge", "Merge vào main"], ["approve_head", "Duyệt lại head mới"],
    ["recheck", "Đọc lại bằng chứng"], ["verify_source", "Kiểm tra lại tin gốc"], ["rework", "Yêu cầu làm lại"], ["approve_send", "Duyệt và gửi phản hồi"],
    ["skip", "Bỏ qua phản hồi"], ["reject_patch", "Từ chối bản vá"], ["stop_ticket", "Dừng ticket này"], ["resume_ticket", "Cho chạy tiếp"],
    ["approve", "Duyệt, cho Agent sửa"], ["reject", "Từ chối đề xuất"], ["refresh", "Phân tích lại"], ["answer", "Trả lời để GĐ2 làm tiếp"],
    ["cancel", "Hủy ticket và đóng issue"], ["confirm_live", "Tự xác nhận trang đã hết lỗi"], ["execute", "Giao việc đã duyệt"]]);
  const boardWord = (action, id) => action === "recheck" && staged(id) ? "Thử lại" : boardWords.get(action);
  const reportSteps = new Map([["approve", "confirm"], ["answer", "work"], ["refresh", "work"], ["reject", "done"]]);

  function cancelLock(ticket, report) {
    const state = ticket?.state, id = (ticket || report)?.project_id;
    if (releaseCells(ticket)?.some(p => p.merge_sha || ["merged", "deploy_wait", "verified"].includes(p.state))) return "PR đã gộp.";
    if (ticket?.cancel_reason === "finished" || ["closed", "rejected"].includes(report?.state) && !report.can_cancel
        || ["replied", "self_replied", "skipped", "rejected"].includes(state)) return "Ticket đã kết thúc.";
    if (["pr_creating", "pr_unknown"].includes(state)) return "Chưa rõ kết quả tạo PR.";
    if (["merging", "merge_unknown"].includes(state)) return "Chưa rõ kết quả merge.";
    if (["reply_queued", "reply_unknown"].includes(state)) return "Phản hồi đang chờ gửi hoặc chưa rõ kết quả.";
    if (ticket?.cancel_reason === "merged" || /^(deploy_|content_|reply_)/.test(state)) return "PR đã merge.";
    if (ticket?.cancel_reason) return "Còn thao tác chưa rõ kết quả.";
    if (sourceErrors.has(feedError("delivery", id))) return "Chưa đọc được trạng thái GĐ3.";
    if (shipFor(id)?.stale) return "Cần cập nhật trạng thái GĐ3 trước.";
    if (sourceErrors.has(feedError("reports", id)) || !report?.can_cancel) return "Chưa ghi được quyết định hủy.";
    return "";
  }

  // The server grants each action separately. A queue order is never a permission to decide.
  function ticketActions(ticket, report, detail) {
    if (identity.role === "viewer" || manualLane(report)) return [];
    const id = ticket?.project_id || report?.project_id || defaultOwnerId();
    if (!canDecide(id) || cancelling(ticket?.state) || cancelling(report?.state)) return [];
    const moves = [];
    const number = ticket?.number ?? report?.number;
    if (deliveryPending.has(ticketKey(id, number))) return moves;
    const add = (action, to, why = "") => {
      if (adminSource(ticket, report) && ["approve_send", "skip", "self_replied", "verify_source", "edit_draft"].includes(action)) return;
      if (!moves.some(move => move.action === action)) moves.push({ action, to, why, word: boardWord(action, id),
        singleOnly: action === "confirm_live" && liveAsked(ticket) === "master" });
    };
    const resumeTo = () => stateInfo(ticket).area === "ticket" ? "work" : "ship";
    if (report && reportStates.has(report.state) && (!ticket || ticket.state === "tracking" && !ticket.paused)) {
      const blocked = view !== "overview" && sourceErrors.has(feedError("reports", id)) ? "Cần làm mới báo cáo Agent." : "";
      for (const action of report.actions || []) {
        if (reportSteps.has(action)) add(action, reportSteps.get(action), blocked);
      }
      if (report.answerable) add("answer", "work", blocked);
    }
    if (ticket && staged(id)) {
      // The board opens the ticket. Only a cell can authorize its particular repository and target.
      if (releaseCells(ticket)?.some(cell => releaseActions(ticket, cell).length)) add("review_release");
      if (report?.approved_revision && ticket.actions?.includes("execute") && !ticket.paused && agentCarries(report) && deliveryPolicy(id)?.enabled && !deliveryPolicy(id).stopped) add("execute");
      for (const action of ["approve_send", "confirm_live", "recheck", "stop_ticket", "resume_ticket"]) {
        if (ticket.actions?.includes(action)) add(action, action === "resume_ticket" ? resumeTo() : boardSteps.get(action), deliveryLock(action, ticket, detail));
      }
    } else if (ticket && supportsStage(id, "gd3")) {
      let [, , primary, secondary = [], more = []] = deliveryNext.get(ticket.state) || [];
      if (ticket.paused) [primary, secondary, more] = ["resume_ticket", [], []];
      else if (ticket.reason === "agent_fixing" && ticket.state === "pr_blocked") [primary, secondary, more] = [null, ["recheck"], ["stop_ticket"]];
      if (!ticket.paused && ticket.ops?.some(op => op.kind === "deploy")) secondary = [...secondary, "reconcile"];
      for (const action of [primary, ...secondary, ...more]) {
        if (!action || !deliveryOffered(action, ticket)) continue;
        const to = action === "resume_ticket" ? resumeTo() : boardSteps.get(action);
        add(action, to, deliveryLock(action, ticket));
      }
    }
    add("cancel", "cancel", cancelLock(ticket, report));
    return moves;
  }

  function boardMoves(card) {
    return card.asked ? [] : card.actions.filter(move => move.to);
  }

  let boardSelection = null; // Project-qualified keys. An empty set means the Owner is picking cards.
  let boardImpactOnly = false;
  let boardAsk = null; // {keys, to}: dropped, and not confirmed yet
  let boardUndo = null;
  let boardDrag = null;

  function boardPickable(card, cards) {
    if (!canDecide(card.project_id)) return false;
    return boardMoves(card).some(move => !move.why)
      || feed(card.project_id)?.order && card.line && !card.line.running
        && cards.some(other => other !== card && other.project_id === card.project_id && other.line?.stage === card.line.stage && !other.line.running);
  }

  // A column alone is not a decision. For instance, sending a reply and rejecting a patch both lead to Done.
  function boardGroup(cards, keys) {
    const picked = cards.filter(card => keys.has(card.key));
    const id = picked[0]?.project_id;
    if (!picked.length || picked.length !== keys.size || picked.some(card => card.project_id !== id || !boardPickable(card, cards))) return null;
    const moves = [];
    for (const { action, to, word } of boardMoves(picked[0])) {
      const same = picked.map(card => boardMoves(card).find(move => move.action === action && move.to === to));
      if (!same.every(Boolean) || picked.length > 1 && same.some(move => move.singleOnly)) continue;
      const locked = same.findIndex(move => move.why);
      const why = locked < 0 ? "" : (picked.length > 1 ? "#" + picked[locked].number + " · " : "") + same[locked].why;
      moves.push({ action, to, why, word });
    }
    const stage = picked[0].line?.stage;
    const line = stage && feed(id)?.order && picked.every(card => card.line?.stage === stage && !card.line.running)
      ? boardLine(cards, stage, id) : [];
    return { picked, moves, line, sorted: line.length > picked.length };
  }

  function pickBoardCard(key) {
    if (boardAsk) return;
    boardSelection ??= new Set();
    if (boardSelection.has(key)) boardSelection.delete(key);
    else boardSelection.add(key);
    renderDelivery();
  }

  // Owner intake is independent of proposal approval, delivery and queue reordering.
  function manualLane(report) {
    if (report?.manual_status === "mine" && report.state === "manual-pending") return "mine";
    if (report?.manual_status === "confirm" && report.state === "waiting-gd2") return "confirm";
    return null;
  }

  function manualGeneration(id) {
    const reports = feeds.get(id)?.reports;
    const generation = reports?.manual_create?.generation;
    if (identity.role !== "owner" || !identity.csrf_token || !canDecide(id) || !supportsStage(id, "gd2")
        || reports?.project_id !== id || !reports.configured || reports.off?.includes("gd2") || sourceErrors.has(feedError("reports", id))
        || typeof generation !== "string" || !generation.trim()) return null;
    return generation;
  }

  const manualDialog = $("new-ticket"), manualReview = $("manual-review"), manualForm = $("manual-form");
  const manualProject = $("manual-project"), manualTitle = $("manual-title"), manualKind = $("manual-kind");
  const manualDetails = element("textarea", "field");
  Object.assign(manualDetails, { id: "manual-details", rows: 4, required: true, maxLength: 4000,
    placeholder: "Mô tả hiện trạng và kết quả bạn mong muốn" });
  $("manual-description").append(manualDetails);
  // Keep retry keys in this session only. No draft is persisted or sent automatically.
  const manualRetries = new Map();
  function manualRequestId() {
    if (crypto.randomUUID) return crypto.randomUUID();
    // Internal HTTP origins still expose getRandomValues, but not randomUUID or SubtleCrypto.
    const bytes = crypto.getRandomValues(new Uint8Array(16));
    bytes[6] = (bytes[6] & 15) | 64;
    bytes[8] = (bytes[8] & 63) | 128;
    return Array.from(bytes, (value, index) => ([4, 6, 8, 10].includes(index) ? "-" : "")
      + value.toString(16).padStart(2, "0")).join("");
  }
  const manualErrors = new Map([
    ["invalid", "Kiểm tra lại dự án, loại ticket, tiêu đề và mô tả."],
    ["unavailable", "Dự án chưa sẵn sàng nhận ticket. Hãy kiểm tra cấu hình và làm mới bảng."],
    ["conflict", "Dự án hoặc ticket đã thay đổi. Hãy làm mới bảng để kiểm tra."],
    ["forbidden", "Bạn không có quyền thực hiện thao tác này."],
    ["csrf", "Phiên làm việc đã thay đổi. Hãy tải lại trang."],
    ["github", "Không thể hoàn tất thao tác trên GitHub. Hãy kiểm tra lại ticket."],
    ["busy", "Hệ thống đang bận xử lý yêu cầu khác. Hãy thử lại sau ít giây."],
    ["ambiguous", "Chưa rõ kết quả. Hãy kiểm tra trên GitHub trước khi thử lại để tránh tạo trùng."]
  ]);
  let manualOpener = null, manualReceipt = null, manualReading = null;

  function manualButton(place, footer = false) {
    const button = $("manual-action").content.firstElementChild.cloneNode(true);
    button.title = "Tạo ticket";
    button.dataset.key = "create-" + place + (footer ? "-end" : "");
    if (place === "toolbar") {
      button.className = "action-btn manual-toolbar";
      button.append("Tạo ticket");
    } else {
      button.className = footer ? "manual-add" : "icon-btn manual-create";
      if (footer) button.append("Add new");
      button.setAttribute("aria-label", (footer ? "Add new · " : "") + "Tạo ticket từ cột " + columnTitle(place));
    }
    button.addEventListener("click", () => {
      manualOpener = button.dataset.key;
      manualProject.replaceChildren(new Option("Chọn dự án", ""));
      for (const { id, name } of projectCatalog) {
        if (id === "all") continue;
        const generation = manualGeneration(id);
        const option = new Option(generation ? name : name + " · Chỉ xem", id);
        option.disabled = !generation;
        if (generation) option.dataset.generation = generation;
        manualProject.add(option);
      }
      manualProject.value = manualGeneration(activeProjectId) ? activeProjectId : "";
      $(place === "mine" ? "state-mine" : "state-confirm").checked = true;
      manualNote();
      manualDialog.showModal();
      (manualProject.value ? manualTitle : manualProject).focus();
    });
    return button;
  }

  function manualNote() {
    setText($("state-note"), $("state-mine").checked ? "Chờ bạn xác nhận phân tích" : "Vào hàng chờ phân tích");
  }

  for (const id of ["state-mine", "state-confirm"]) $(id).addEventListener("change", manualNote);
  for (const field of [manualTitle, manualDetails]) field.addEventListener("input", () => field.setCustomValidity(""));
  $("manual-dismiss").addEventListener("click", () => manualDialog.close());
  $("manual-done").addEventListener("click", () => manualDialog.close());
  $("hold-back").addEventListener("click", () => manualReview.close());

  for (const dialog of [manualDialog, manualReview]) {
    dialog.addEventListener("cancel", event => {
      if (dialog.hasAttribute("aria-busy")) event.preventDefault();
    });
    dialog.addEventListener("close", () => {
      manualReading = null;
      manualForm.reset();
      manualForm.hidden = false;
      manualDialog.setAttribute("aria-labelledby", "new-title");
      $("manual-receipt").hidden = $("manual-confirm").hidden = true;
      for (const field of [manualTitle, manualDetails]) field.setCustomValidity("");
      for (const id of ["hold-subject", "hold-details", "hold-sub", "manual-result", "manual-from"]) setText($(id), "");
      for (const id of ["manual-error", "hold-error"]) setStatus($(id), "");
      const result = manualReceipt;
      manualReceipt = null;
      if (!active || view !== "agents") return;
      if (result) {
        boardImpactOnly = false;
        if (!inScope(result.project_id)) selectProject(result.project_id, { reload: false });
        if (deliveryArea !== "overview") setDeliveryArea("overview", null);
        void refreshAgentReports({ manual: true }).then(() => {
          if (view !== "agents" || deliveryArea !== "overview" || document.querySelector("dialog[open]")) return;
          const key = ticketKey(result.project_id, result.number);
          const card = deliveryView.querySelector('[data-key="card-' + CSS.escape(key) + '"]');
          if (!card) {
            deliveryToast = { tone: "need", text: "Chưa thấy ticket #" + result.number + " trên bảng. Hãy làm mới để kiểm tra." };
            renderDelivery();
            return;
          }
          card.scrollIntoView({ block: "nearest", inline: "center" });
          markColumn(card.closest(".board"), card.closest(".board-column").dataset.place);
          card.focus({ preventScroll: true });
        });
      } else {
        agentDashboard.querySelector('[data-key="' + CSS.escape(manualOpener) + '"]')?.focus({ preventScroll: true });
      }
    });
  }

  async function manualPost(dialog, path, body) {
    const create = dialog === manualDialog, submit = $(create ? "manual-submit" : "manual-confirm");
    const error = $(create ? "manual-error" : "hold-error"), current = session;
    if (dialog.hasAttribute("aria-busy") || !dialog.open) return;
    if (!body.generation || body.generation !== manualGeneration(body.project_id)) {
      setStatus(error, manualErrors.get("unavailable"));
      return;
    }
    const label = submit.textContent;
    setStatus(error, "");
    dialog.setAttribute("aria-busy", "true");
    setText(submit, create ? "Đang tạo…" : "Đang xác nhận…");
    const controls = [...dialog.querySelectorAll("input, select, textarea, button")];
    for (const control of controls) control.disabled = true;
    try {
      let retryKey;
      if (create) {
        retryKey = JSON.stringify(body);
        body.request_id = manualRetries.get(retryKey) || manualRequestId();
        manualRetries.set(retryKey, body.request_id);
      }
      const response = await request("/api/agent-reports/" + path, { method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": identity.csrf_token },
        body: JSON.stringify(body), signal: AbortSignal.timeout(30000) });
      const result = await response?.json();
      if (current !== session || !dialog.open) return;
      if (!response?.ok || result?.project_id !== body.project_id || !Number.isSafeInteger(result.number)
          || result.number <= 0 || result.status !== (create ? body.status : "confirm")
          || !create && result.number !== manualReading.number) {
        setStatus(error, manualErrors.get(result?.error) || manualErrors.get("ambiguous"));
        return;
      }
      if (create) manualRetries.delete(retryKey);
      manualReceipt = result;
      if (!create) return dialog.close();
      const mine = result.status === "mine";
      $("manual-state").dataset.tone = mine ? "need" : "run";
      setText($("manual-state"), mine ? "Chờ bạn xác nhận" : "Chờ Agent phân tích");
      setText($("manual-result"), "#" + result.number + " · " + body.title);
      setText($("manual-from"), reportName(body.project_id) + " · " + manualKind.selectedOptions[0].textContent + " · Tạo từ Admin");
      manualForm.hidden = true;
      $("manual-receipt").hidden = false;
      manualDialog.setAttribute("aria-labelledby", "manual-heading");
    } catch {
      if (current === session && dialog.open) setStatus(error, manualErrors.get("ambiguous"));
    } finally {
      dialog.removeAttribute("aria-busy");
      for (const control of controls) control.disabled = false;
      setText(submit, label);
      if (dialog.open) (manualReceipt ? $("manual-done") : submit).focus();
    }
  }

  manualForm.addEventListener("submit", event => {
    event.preventDefault();
    for (const field of [manualTitle, manualDetails]) {
      if (field.value.trim()) continue;
      field.setCustomValidity("Hãy nhập nội dung.");
      field.reportValidity();
      return;
    }
    if (!manualForm.hidden) void manualPost(manualDialog, "create", { project_id: manualProject.value,
      generation: manualProject.selectedOptions[0]?.dataset.generation, kind: manualKind.value,
      title: manualTitle.value.trim(), details: manualDetails.value.trim(), status: manualForm.elements.lane.value });
  });

  function canConfirmManual(item) {
    const row = reportsFor(item.project_id).find(entry => entry.number === item.number);
    return manualLane(item) === "mine" && manualLane(row) === "mine" && item.revision === row.revision
      && /^[0-9a-f]{64}$/.test(item.revision) && item.generation && item.generation === manualGeneration(item.project_id);
  }

  async function openManualReview(card, button) {
    const { number, project_id: id } = card;
    const token = manualReading = { number, project_id: id, generation: manualGeneration(id) };
    manualOpener = button.dataset.key;
    setText($("hold-subject"), "#" + number + " · " + card.title);
    setText($("hold-sub"), "Đang đọc ticket…");
    manualReview.showModal();
    const { data } = await ticketSource(scopedPath("/api/agent-reports/" + number, id));
    if (token !== manualReading || !manualReview.open) return;
    if (data?.project_id !== id || data.number !== number || !manualLane(data) || !data.manual_details?.trim()) {
      setText($("hold-sub"), "Không đọc được yêu cầu hiện tại. Hãy làm mới bảng.");
      return;
    }
    Object.assign(token, { state: data.state, manual_status: data.manual_status, revision: data.revision });
    setText($("hold-subject"), "#" + number + " · " + data.title);
    setText($("hold-details"), data.manual_details);
    const allowed = canConfirmManual(token);
    $("manual-confirm").hidden = !allowed;
    setText($("hold-sub"), allowed ? "Xác nhận để chuyển ticket sang hàng chờ phân tích. Sửa mã vẫn cần bạn duyệt."
      : manualLane(data) === "confirm" ? "Đã xác nhận · Chờ Agent phân tích" : "Chưa thể xác nhận. Hãy kiểm tra dự án và làm mới bảng.");
  }

  $("manual-confirm").addEventListener("click", () => {
    if (!manualReading || !canConfirmManual(manualReading)) return setStatus($("hold-error"), manualErrors.get("conflict"));
    const { number, project_id, generation, revision } = manualReading;
    void manualPost(manualReview, number + "/confirm-analysis", { project_id, generation, revision });
  });

  function boardControls(cards, group, affected, create) {
    const touch = matchMedia("(pointer: coarse), (max-width: 767px)").matches;
    const hint = element("span", "agent-note", !isOwner() ? "Dùng ⋯ để chọn thao tác cho từng ticket." : touch
      ? "Giữ thẻ để kéo hoặc dùng ⋯." : "Kéo thẻ hoặc dùng ⋯ để chuyển trạng thái và xếp hàng.");
    const tools = element("div", "board-tools");
    if (affected) {
      const filter = deliveryButton("Có ảnh hưởng (" + affected + ")", "chip", () => {
        boardImpactOnly = !boardImpactOnly;
        boardSelection = null;
        renderDelivery();
      }, "board-impact");
      filter.setAttribute("aria-pressed", String(boardImpactOnly));
      filter.disabled = Boolean(boardAsk);
      tools.append(filter);
    }
    if (!boardSelection && !cards.some(card => boardPickable(card, cards))) {
      tools.append(create ? manualButton("toolbar") : element("span", "agent-note", "Chọn thẻ để xem chi tiết."));
      return tools;
    }
    const toggle = deliveryButton(boardSelection ? "Bỏ chọn" : "Chọn nhiều", "", () => {
      boardAsk = null;
      boardSelection = boardSelection ? null : new Set();
      renderDelivery();
    }, "board-select");
    toggle.setAttribute("aria-pressed", String(Boolean(boardSelection)));
    tools.append(toggle);
    if (boardSelection) {
      hint.setAttribute("role", "status");
      if (boardAsk) hint.textContent = "Đang đọc " + boardAsk.keys.length + " thẻ…";
      else if (!group) hint.textContent = "Chọn các thẻ cần chuyển.";
      else if (!group.sorted && !group.moves.some(move => !move.why)) hint.textContent = "Không có thao tác chung. Hãy bỏ bớt thẻ.";
      else if (touch) {
        hint.classList.add("board-touch-hint");
        hint.textContent = "Giữ thẻ để kéo.";
      } else hint.textContent = "Kéo thẻ đã chọn để chuyển cả nhóm.";
      if (group && !boardAsk) {
        const menu = boardMenu(group);
        if (menu) tools.append(menu);
      }
    }
    tools.append(create ? manualButton("toolbar") : hint);
    return tools;
  }

  /** Preview every ticket, then ask once. An interrupted read must never open a partial confirmation. */
  async function askBoardMove(picked, { action, to }) {
    if (boardAsk || deliveryDialog.open) return;
    const keys = picked.map(card => card.key);
    const group = boardGroup(boardCards(), new Set(keys));
    if (!group?.moves.some(move => move.action === action && move.to === to && !move.why)) {
      deliveryToast = { tone: "danger", text: "Ticket đã đổi. Hãy xem lại các thẻ." };
      renderDelivery();
      return;
    }
    const ask = boardAsk = { keys, to };
    deliveryToast = "";
    boardUndo = null;
    renderDelivery();
    const id = group.picked[0].project_id;
    const mine = () => boardAsk === ask && inScope(id) && active && view === "agents" && deliveryArea === "overview";
    const opener = () => deliveryView.querySelector('[data-key="card-' + keys[0] + '"]');
    const fail = message => {
      if (!mine()) return;
      boardAsk = null;
      deliveryToast = { tone: "danger", text: message };
      renderDelivery();
      opener()?.focus({ preventScroll: true });
    };
    const decision = decisionLabels.has(action), steps = [];
    for (const { number, key } of picked) {
      try {
        const path = (decision ? "/api/agent-reports/" : "/api/delivery/tickets/") + number;
        const { data: item } = await ticketSource(scopedPath(path, id));
        if (!mine()) return;
        if (!item || item.number !== number || key !== reportKey(item) || !canDecide(id)) throw new Error();
        item.project_id = id;
        const ticket = () => deliveryTickets(id).find(row => row.number === number);
        const report = () => reportsFor(id).find(row => row.number === number);
        const allowed = ticketActions(decision ? ticket() : item, decision ? item : report(), !decision)
          .find(move => move.action === action && move.to === to);
        if (!allowed || allowed.why) return fail("#" + number + " · " + (allowed?.why || "Ticket đã đổi. Hãy xem lại.") + " Chưa ghi nhận gì.");
        const step = decision ? decisionSpec(action, item) : ticketSpec(action, item);
        if (picked.length > 1 && step.singleOnly) return fail("Ticket đã đổi. Hãy xem lại các thẻ.");
        const guard = step.guard;
        step.guard = () => {
          if (!mine() || !ticketActions(ticket(), report())
              .some(move => move.action === action && move.to === to && !move.why)) return "Không thể chuyển ticket này nữa.";
          if (decision) return guard();
          if (ticket()?.revision !== step.revision) return "Ticket đã đổi. Đóng hộp và xem lại.";
          return deliveryLock(action, item, true) || step.blocked || "";
        };
        steps.push(step);
      } catch {
        return fail("Không tải được #" + number + ". Chưa ghi nhận gì, hãy thử lại.");
      }
    }
    if (deliveryDialog.open) return fail("Hãy đóng hộp đang mở và thử lại.");
    deliveryPressed = opener();
    if (steps.length === 1) return openDeliveryDialog(steps[0]);
    const count = steps.length + " thẻ";
    const body = [element("p", "agent-note", "Thực hiện lần lượt theo danh sách dưới đây. Nếu gặp lỗi, các thẻ còn lại sẽ dừng. "
      + "Thao tác đã ghi nhận vẫn có hiệu lực.")];
    for (const step of steps) {
      const section = element("section", "board-review");
      section.setAttribute("aria-label", step.title);
      section.append(...step.body.filter(Boolean));
      body.push(section);
    }
    openDeliveryDialog({ project: id, steps, title: boardWord(action, id) + " · " + count, ok: steps[0].ok + " · " + count, action, body });
  }

  /** The dialog of a decision about a proposal: what the Agent found, what it will do, what this allows. */
  function decisionSpec(action, item, inlineAnswer) {
    const number = item.number, plan = item.plan, intro = element("p");
    intro.append(element("b", "", reportName(item.project_id) + " · Ticket #" + number), document.createTextNode(item.title ? " · " + item.title : ""));
    const titles = { approve: "Duyệt đề xuất", reject: "Từ chối đề xuất", refresh: "Phân tích lại", answer: "Trả lời GĐ2" };
    const spec = { project: item.project_id, report: item, title: titles[action] + " · #" + number, ok: decisionLabels.get(action), action, ticket: number, revision: 0, body: [intro], payload: () => ({}) };
    if (action === "cancel") {
      const current = () => deliveryTickets(item.project_id).find(ticket => ticket.number === number);
      spec.title = "Hủy ticket #" + number + "?";
      spec.body.push(element("p", "", staged(item.project_id)
        ? "Ngừng xử lý ticket. Nếu Listener thiếu quyền, nhóm cần đóng phiếu trên GitHub. Chỉ khi GitHub xác nhận đã đóng mới tính là đã hủy."
        : "Agent sẽ ngừng xử lý và đóng issue trên GitHub. Tin nhắn GĐ1 và lịch sử vẫn được giữ."),
        element("p", "agent-note", current()?.open_pr ? "PR đang mở sẽ được giữ nguyên và không được merge."
          : "Nếu có PR đang mở, PR vẫn mở và không được merge."));
      spec.guard = () => cancelLock(current(), reportsFor(item.project_id).find(row => row.number === number));
      spec.send = () => request("/api/agent-reports/" + number + "/decision", { method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": item.csrf_token },
        body: JSON.stringify({ ...projectBody(item.project_id), action }) });
      spec.accepted = () => {
        deliveryPending.delete(reportKey(item));
        feed(item.project_id).reports.items = [...reportsFor(item.project_id).filter(row => row.number !== number), { project_id: item.project_id, number, title: ticketTitle(item), seen: item.seen, state: "cancelling" }];
        return "Đang hủy #" + number + ". Chờ GitHub xác nhận đóng issue.";
      };
      return spec;
    }
    const carries = action === "approve" && agentCarries(item);
    if (plan) {
      const box = element("div", "board-plan");
      box.tabIndex = 0;
      box.setAttribute("role", "group");
      box.setAttribute("aria-label", "Đề xuất của Agent");
      box.append(richText("p", "", plan.summary));
      if (action === "answer") {
        if (plan.questions.length) box.append(element("h3", "", "GĐ2 cần bạn trả lời"), ...richLines(plan.questions));
      } else {
        if (plan.proposed.length) box.append(element("h3", "", "Agent sẽ làm"), ...richLines(plan.proposed, true));
        if (plan.findings.length) box.append(element("h3", "", "Tệp sẽ sửa"), ...richLines(plan.findings.map(found => findingPath(found, item))));
      }
      if (item.bases) {
        if (item.chat_id) box.prepend(element("p", "agent-note", "Nhóm " + item.chat_id));
        for (const finding of plan.findings) box.append(element("p", "agent-note", finding.observation));
        box.append(element("h3", "", "Cách kiểm thử"), ...richLines(plan.checks));
      }
      spec.body.push(box);
    } else if (item.note) spec.body.push(element("p", "agent-quote", item.note));
    let answer = action === "answer" ? inlineAnswer : null;
    if (action === "answer" && !answer) {
      const field = answerField(item, true, "delivery-field-answer-" + number);
      answer = field.answer;
      answer.className = "field";
      answer.required = true;
      const wrap = element("div", "delivery-field");
      wrap.append(...field.nodes);
      spec.body.push(wrap);
    }
    spec.body.push(element("p", "agent-note", action === "approve" ? approvalText(item) : action === "answer" ? answerNote
      : action === "reject" ? "Agent không sửa mã cho đề xuất này. Lịch sử được giữ." : "Agent phân tích lại từ đầu. Đề xuất mới sẽ cần bạn duyệt."));
    spec.guard = () => {
      const now = selectedKey() === reportKey(item) ? agentItem : reportsFor(item.project_id).find(row => row.number === number);
      if (!now || reportPost(item) || now.state !== item.state || now.revision && now.revision !== item.revision || !reportDecisions(now).includes(action)
          || action === "approve" && carries !== agentCarries(item)) return "Báo cáo đã đổi. Đóng hộp và xem lại.";
      return answer && !answer.value.trim() ? "Hãy ghi câu trả lời." : "";
    };
    spec.payload = () => answer ? { note: answer.value.trim() } : {};
    spec.send = payload => request("/api/agent-reports/" + number + "/decision", { method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": item.csrf_token },
      body: JSON.stringify({ ...projectBody(item.project_id), action, revision: item.revision, ...payload, ...(carries ? { delivery: true } : {}) }) });
    spec.accepted = reply => {
      if (answer) agentNotes.delete(reportKey(item));
      reportPosts.set(reportKey(item), { state: item.state, revision: item.revision, label: "Chờ cập nhật báo cáo." });
      // Shown at once; the next reading brings what the server made of it.
      const line = action === "approve" ? { stage: "gd3", running: false } : action === "reject" ? null : { stage: "gd2", running: false };
      feed(item.project_id).reports.items = reportsFor(item.project_id).map(row => row.number !== number ? row
        : { ...row, actions: [], answerable: false, idle: false, line,
          state: { approve: "queued", reject: "rejected", refresh: "refreshing", answer: "refreshing" }[action] });
      if (item.bases && action === "approve" && (!carries || reply.delivery === false)) return "Đã duyệt #" + number + ". Chưa giao việc. Cần kiểm tra lại quyền GĐ3.";
      if (reply.delivery === false) return "Đã duyệt #" + number + ". GĐ3 chưa nhận được quyền, bạn sẽ cần duyệt bản vá.";
      return { approve: "Đã duyệt #" + number + ". Agent sẽ sửa khi tới lượt.", reject: "Đã từ chối đề xuất #" + number + ".",
        refresh: "GĐ2 sẽ phân tích lại #" + number + ".", answer: "Đã gửi câu trả lời. GĐ2 làm tiếp #" + number + " sau khoảng một phút." }[action];
    };
    return spec;
  }

  /** Saves the order of the lines. The board shows it at once and takes it back when the server refuses. */
  async function saveBoardOrder(id, numbers, text, undo = true) {
    const state = feed(id), before = state?.order;
    const mine = { ...projectBody(id), order: numbers, seen: before };
    if (!canDecide(id) || !inScope(id) || !before || JSON.stringify(numbers) === JSON.stringify(before)) return;
    state.order = numbers;
    const saving = deliveryToast = text ? { tone: "run", text: "Đang lưu thứ tự…" } : null;
    boardUndo = null;
    deliveryKey = "";
    renderDelivery();
    let problem = "Chưa rõ đã lưu thứ tự hay chưa. Đang đọc lại.";
    state.saving = true;
    try {
      const response = await request("/api/agent-reports/order", { method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": state.reports.csrf_token }, body: JSON.stringify(mine) });
      if (!response) return;
      if (response.ok) {
        if (saving && deliveryToast === saving) {
          deliveryToast = { tone: "ok", text };
          boardUndo = undo ? () => saveBoardOrder(id, before, "Đã trả lại thứ tự cũ.", false) : null;
          renderDelivery();
        }
        return void refreshAgentReports();
      }
      problem = response.status === 409 ? "Hàng chờ vừa đổi ở nơi khác. Đang đọc lại, hãy xếp lại nếu cần." : "Không lưu được thứ tự. Đã trả lại như cũ.";
    } catch { /* told below */ } finally { state.saving = false; }
    if (state.order === numbers) state.order = before;
    if (!inScope(id) || view !== "agents" || deliveryToast !== saving) return;
    deliveryToast = { tone: "danger", text: problem };
    boardUndo = null;
    deliveryKey = "";
    renderDelivery();
    void refreshAgentReports();
  }

  /** Insert a block in queue order, regardless of which card was picked first. */
  function placeInLine(picked, index, visible) {
    const cards = boardCards(), stage = picked[0].line?.stage;
    const project = picked[0].project_id, agentOrder = feed(project)?.order;
    if (!stage || !agentOrder || !canDecide(project)) return;
    const lines = { gd2: boardLine(cards, "gd2", project), gd3: boardLine(cards, "gd3", project) };
    if (visible.join() !== lines[stage].map(card => card.key).join()) {
      deliveryToast = { tone: "need", text: "Hàng chờ vừa thay đổi. Hãy chọn lại vị trí." };
      boardUndo = null;
      renderDelivery();
      return;
    }
    const keys = new Set(picked.map(card => card.key));
    const block = lines[stage].filter(card => keys.has(card.key)).map(card => card.number);
    if (block.length !== keys.size) return;
    const line = lines[stage].filter(card => !keys.has(card.key)).map(card => card.number);
    line.splice(index, 0, ...block);
    const other = stage === "gd2" ? lines.gd3 : lines.gd2;
    if (line.join() === lines[stage].map(card => card.number).join()) return;
    // Only replace slots from this line. Unloaded tickets and the other Agent keep their places.
    const queued = new Set(line), otherNumbers = new Set(other.map(card => card.number));
    let at = 0;
    const order = agentOrder.map(id => queued.has(id) ? line[at++] : id);
    order.push(...line.slice(at));
    for (const id of otherNumbers) if (!agentOrder.includes(id)) order.push(id);
    const partial = agentOrder.some(id => !queued.has(id) && !otherNumbers.has(id));
    boardSelection = null;
    void saveBoardOrder(project, order, partial ? "" : block.length > 1 ? "Đã xếp " + block.length + " thẻ từ vị trí " + (index + 1) + " trong hàng chờ."
      : index ? "#" + block[0] + " xếp thứ " + (index + 1) + " trong hàng chờ." : "#" + block[0] + " là việc kế tiếp của Agent.");
  }

  function boardMenu({ picked, moves, line, sorted }) {
    const card = picked[0], actions = [];
    for (const move of moves) {
      const { action, why, to } = move;
      actions.push({ operation: action, group: "Chuyển trạng thái",
        text: (picked.every(row => row.place === to) ? "" : columnTitle(to) + " · ") + move.word + (why ? " · " + why : ""),
        disabled: Boolean(why), run: () => void askBoardMove(picked, move) });
    }
    if (sorted) {
      const first = line.findIndex(row => picked.includes(row)), last = line.findLastIndex(row => picked.includes(row));
      const put = (operation, text, to, disabled) => actions.push({ operation, group: "Thứ tự trong hàng chờ",
        text, disabled, run: () => placeInLine(picked, to, line.map(row => row.key)) });
      put("first", picked.length > 1 ? "Đưa nhóm lên đầu hàng" : "Làm việc này trước tiên", 0, last === picked.length - 1);
      put("up", "Lên một bậc", first - 1, first === 0);
      put("down", "Xuống một bậc", last - picked.length + 2, last === line.length - 1);
      if (picked.length > 1) put("last", "Đưa nhóm xuống cuối hàng", line.length - picked.length, first === line.length - picked.length);
    }
    if (!actions.length) return null;
    const name = boardSelection ? picked.length + " thẻ đã chọn" : "#" + card.number;
    const menu = rowActions(name, actions, true);
    const more = menu.querySelector(".icon-btn");
    more.dataset.key = boardSelection ? "board-actions" : "more-" + card.key;
    if (boardSelection) {
      more.className = "action-btn delivery-primary";
      more.textContent = "Thao tác (" + picked.length + ")";
      more.setAttribute("aria-label", "Thao tác với " + name);
      menu.querySelector(".board-menu").setAttribute("aria-label", "Thao tác với " + name);
    } else {
      // The menu also gives touch and keyboard users the full context before choosing an action.
      const context = element("div", "board-context");
      context.append(element("strong", "", projectName(card) + " " + name + " · " + card.label),
        element("div", "", card.title), element("div", "agent-note", ticketUpdated(card)));
      menu.querySelector(".board-menu").prepend(context);
    }
    return menu;
  }

  function jumpToPeer(item, key) {
    const board = item.closest(".board");
    const peer = board.querySelector('[data-number="' + CSS.escape(key) + '"]');
    if (!peer) return;
    const more = peer.closest("details");
    if (more) more.open = true;
    peer.scrollIntoView({ block: "nearest", inline: "nearest", behavior: "instant" });
    markColumn(board, peer.closest(".board-column").dataset.place);
    peer.querySelector(".board-card").focus({ preventScroll: true });
    peer.dataset.arrived = "";
    setTimeout(() => delete peer.dataset.arrived, 1800);
  }

  function impactButtons(item, card, hits) {
    const links = element("div", "board-impact");
    links.id = "links-" + card.key;
    const possible = hit => hit.source === "repro";
    const ordered = [...hits].sort((a, b) => possible(a) - possible(b));
    const mixed = possible(ordered[0]) !== possible(ordered.at(-1));
    if (mixed) ordered.splice(1, 0, ordered.splice(ordered.findIndex(possible), 1)[0]);
    for (const [i, hit] of ordered.slice(0, 3).entries()) {
      const word = possible(hit) ? "Có thể trùng" : "Trùng", peer = "#" + hit.other.number;
      const prefix = mixed ? word + " " : i ? "" : word + (hits.length === 1 ? " " + hit.names.length : "") + " tệp với ";
      const jump = element("button", "", i === 2 ? "+" + (hits.length - 2) : prefix + peer);
      jump.type = "button";
      jump.dataset.key = "jump-" + card.key + "-" + hit.other.key;
      jump.setAttribute("aria-label", word + " " + hit.names.length + " tệp với " + peer + ". Tới thẻ " + peer);
      jump.addEventListener("click", () => jumpToPeer(item, hit.other.key));
      if (i === 1) links.append(document.createTextNode(mixed ? " · " : ", "));
      if (i === 2) links.append(document.createTextNode(" "));
      links.append(jump);
    }
    return links;
  }

  function boardCard(card, group, hits, index = -1, line = []) {
    const item = element("li", "board-item"), button = element("button", "board-card");
    button.type = "button";
    const key = card.key;
    button.dataset.key = "card-" + key;
    button.append(...cardContent(card, index));
    const moves = boardMoves(card), sorted = index >= 0 && line.length > 1;
    const eligible = (!group || group.picked[0].project_id === card.project_id) && (sorted || moves.some(move => !move.why));
    button.addEventListener("click", event => {
      if (boardSelection || event.ctrlKey || event.metaKey) return eligible && pickBoardCard(key);
      deliveryRowAt = event.timeStamp;
      if (card.manual) return openManualReview(card, button);
      setDeliveryArea(card.area, card.number, card.project_id);
    });
    item.dataset.number = key;
    item.classList.toggle("read-stale", Boolean(sourceErrors.has(feedError("reports", card.project_id))
      || sourceErrors.has(feedError("delivery", card.project_id)) || shipFor(card.project_id)?.stale && card.phase === "ship"
      || card.early && sourceErrors.has("board")));
    item.append(button);
    if (hits.length) {
      const links = impactButtons(item, card, hits);
      button.setAttribute("aria-describedby", links.id);
      item.append(links);
    }
    if (boardSelection) {
      button.disabled = !eligible || Boolean(boardAsk);
      if (eligible || card.asked) button.setAttribute("aria-pressed", String(boardSelection.has(key)));
      if (group && boardSelection.has(key) && (group.sorted || group.moves.some(move => !move.why))) {
        item.dataset.drag = group.sorted ? "line" : "step";
      }
    } else {
      if (eligible) item.dataset.drag = sorted ? "line" : "step";
      const menu = boardMenu({ picked: [card], moves, sorted, line });
      if (menu) item.append(menu);
    }
    return item;
  }

  const calm = matchMedia("(prefers-reduced-motion: reduce)");

  // All geometry is read in one frame, relative to the scrolling SVG. The DOM changes only once, at the end.
  function drawBoardLinks(layer, pairs, active) {
    const svg = tag => document.createElementNS(layer.namespaceURI, tag);
    const origin = layer.getBoundingClientRect(), group = layer.querySelector("g");
    if (!origin.width || !pairs.length) return group.replaceChildren();
    const columns = [...layer.parentNode.querySelectorAll(".board-stack")].map((stack, i) => {
      const rect = stack.getBoundingClientRect();
      return { stack, i, above: [], below: [], left: rect.left - origin.left, right: rect.right - origin.left,
        top: rect.top - origin.top, bottom: rect.bottom - origin.top };
    });
    const gap = (columns[1].left - columns[0].right) / 2;
    const boxes = new Map(), marks = new Map(), paths = [];
    function box(item) {
      if (!boxes.has(item)) {
        const col = columns.find(c => c.stack.contains(item)), rect = item.getBoundingClientRect();
        const top = rect.top - origin.top, bottom = rect.bottom - origin.top;
        const edge = !rect.width || top >= col.bottom - 4 ? col.below : bottom <= col.top + 4 ? col.above : null;
        if (edge) edge.push(item);
        const high = Math.max(top, col.top), low = Math.min(bottom, col.bottom);
        boxes.set(item, { col, edge, left: rect.left - origin.left, right: rect.right - origin.left,
          y: edge ? edge === col.above ? col.top - 8 : col.bottom + 8 : (high + low) / 2, room: low - high > 20 });
      }
      return boxes.get(item);
    }
    function port(item, side) {
      const pos = box(item);
      if (!pos.edge) return side < 0 ? pos.left : pos.right;
      if (!marks.has(item)) {
        const { col, edge, y } = pos, text = svg("text");
        const slot = (col.right - col.left - 12) / edge.length;
        text.textContent = item.querySelector(".board-card b").textContent + (edge === col.above ? " ↑" : " ↓");
        const width = Math.max(1, Math.min(slot - 4, text.textContent.length * 8));
        const x = edge.length === 1 ? (side < 0 ? col.left + width / 2 + 12 : col.right - width / 2 - 12)
          : col.left + 6 + slot * (edge.indexOf(item) + .5);
        if (width < text.textContent.length * 8) {
          text.setAttribute("textLength", width);
          text.setAttribute("lengthAdjust", "spacingAndGlyphs");
        }
        text.setAttribute("x", x);
        text.setAttribute("y", y);
        text.setAttribute("text-anchor", "middle");
        text.dataset.peer = item.dataset.number;
        marks.set(item, { text, x, width });
      }
      const mark = marks.get(item);
      return mark.x + side * (mark.width / 2 + 1);
    }
    for (const pair of pairs) { box(pair.from); box(pair.to); }
    for (const [i, { from, to, first, source }] of pairs.entries()) {
      const a = box(from), b = box(to), same = a.col === b.col;
      const dir = a.col.i < b.col.i ? 1 : -1;
      const x = port(from, dir), end = port(to, same ? dir : -dir);
      // Neighbours share one gutter. Longer links cross only the clear strip below the headings.
      const offset = pairs.length === 1 ? 0 : 7 * (i % 6 / Math.min(5, pairs.length - 1) - .5);
      const lane = same ? a.col.left + 3 + offset / 2 : (dir > 0 ? a.col.right + gap : a.col.left - gap) + offset;
      const other = (dir > 0 ? b.col.left - gap : b.col.right + gap) + offset;
      const y = a.y + (a.room ? offset * 2 : 0), last = b.y + (b.room ? offset * 2 : 0);
      const points = [[x, y], [lane, y]];
      if (Math.abs(a.col.i - b.col.i) > 1) {
        const bridge = a.col.top - 8 + offset;
        points.push([lane, bridge], [other, bridge], [other, last]);
      } else points.push([lane, last]);
      points.push([end, last]);
      const path = svg("path");
      path.setAttribute("d", boardRoute(points));
      if (first) path.setAttribute("marker-end", "url(#board-arrow)");
      path.dataset.from = from.dataset.number;
      path.dataset.to = to.dataset.number;
      path.dataset.source = source;
      if (active) path.dataset.emphasis = active === from || active === to ? "strong" : "faint";
      paths.push(path);
    }
    group.replaceChildren(...paths, ...[...marks.values()].map(m => m.text));
  }

  function boardRoute(points) {
    let route = "M" + points[0];
    for (let i = 1; i < points.length - 1; i++) {
      const [x, y] = points[i], before = points[i - 1], after = points[i + 1];
      const room = ([a, b]) => (Math.abs(x - a) + Math.abs(y - b)) / 2;
      const radius = Math.min(6, room(before), room(after));
      const near = ([a, b]) => [x + Math.sign(a - x) * radius, y + Math.sign(b - y) * radius];
      route += " L" + near(before) + " Q" + points[i] + " " + near(after);
    }
    return route + " L" + points.at(-1);
  }

  function connectBoard(board, impact) {
    const nodes = new Map([...board.querySelectorAll(".board-item")].map(item => [item.dataset.number, item]));
    const pairs = [];
    for (const [key, { card, hits }] of impact) {
      for (const { other, first, source } of hits) {
        if (card.number > other.number || !nodes.has(key) || !nodes.has(other.key)) continue;
        const [from, to] = first === other.number ? [other.key, key] : [key, other.key];
        pairs.push({ from: nodes.get(from), to: nodes.get(to), first, source });
      }
    }
    if (!pairs.length) return;
    const layer = $("board-links-template").content.firstElementChild.cloneNode(true);
    board.append(layer);
    let frame, hovered, focused, active;
    const schedule = () => {
      if (frame) return;
      frame = requestAnimationFrame(() => {
        frame = null;
        if (!board.isConnected || board.classList.contains("is-dragging")) return;
        const shown = pairs.length <= 6 || boardImpactOnly ? pairs : pairs.filter(({ from, to }) =>
          active === from || active === to || boardSelection?.has(from.dataset.number) || boardSelection?.has(to.dataset.number));
        drawBoardLinks(layer, shown, active);
      });
    };
    function highlight() {
      const next = hovered || focused;
      if (active === next) return;
      for (const node of board.querySelectorAll("[data-related]")) node.removeAttribute("data-related");
      active = next;
      if (active) for (const { other } of impact.get(active.dataset.number).hits) nodes.get(other.key)?.setAttribute("data-related", "");
      schedule();
    }
    for (const [key, item] of nodes) {
      if (!impact.get(key)?.hits.length) continue;
      for (const control of item.querySelectorAll(".board-card, .board-impact button")) {
        control.addEventListener("mouseenter", () => { hovered = item; highlight(); });
        control.addEventListener("mouseleave", () => { hovered = null; highlight(); });
        control.addEventListener("focus", () => { hovered = null; focused = item; highlight(); });
        control.addEventListener("blur", () => { focused = null; highlight(); });
        if (control === document.activeElement) focused = item;
      }
    }
    board.addEventListener("scroll", schedule, true);
    board.addEventListener("toggle", schedule, true);
    const resize = new ResizeObserver(() => board.isConnected ? schedule() : resize.disconnect());
    resize.observe(board);
    for (const node of board.querySelectorAll(".board-stack, .board-cards")) resize.observe(node);
    for (const animation of board.getAnimations({ subtree: true })) animation.addEventListener("finish", schedule, { once: true });
    highlight();
    schedule();
  }

  let boardDropped = null; // {number, left, top}: where the hand let go of a card
  let boardPosition = null;

  function rememberBoard() {
    const board = deliveryView.querySelector(".board");
    if (!board?.clientWidth) return;
    boardPosition = { project: board.dataset.project, left: board.scrollLeft, current: board.dataset.current, strip: board.previousElementSibling.scrollLeft,
      tops: [...board.querySelectorAll(".board-stack")].map(stack => stack.scrollTop) };
  }

  function markColumn(board, place, reveal = true) {
    board.dataset.current = place;
    const strip = board.previousElementSibling;
    for (const button of strip.children) {
      const current = button.dataset.place === place;
      button.setAttribute("aria-current", String(current));
      if (!current || !reveal) continue;
      const box = button.getBoundingClientRect(), view = strip.getBoundingClientRect();
      if (box.left < view.left) strip.scrollLeft += box.left - view.left;
      else if (box.right > view.right) strip.scrollLeft += box.right - view.right;
    }
  }

  /** Redraws the board; a card that stands elsewhere now glides there, so the eye can follow it. */
  function withBoardMotion(run) {
    const spots = () => new Map([...deliveryView.querySelectorAll(".board-item")].map(node => [node.dataset.number, [node, node.getBoundingClientRect()]]));
    const before = calm.matches ? null : spots();
    rememberBoard();
    run();
    const board = deliveryView.querySelector(".board");
    if (board && boardPosition?.project === board.dataset.project) {
      board.scrollLeft = boardPosition.left;
      board.previousElementSibling.scrollLeft = boardPosition.strip;
      board.querySelectorAll(".board-stack").forEach((stack, i) => { stack.scrollTop = boardPosition.tops[i]; });
      markColumn(board, boardPosition.current, false);
    } else if (board && (readOnlyScope() || identity.role === "viewer")) {
      const first = board.querySelector(".board-item")?.closest(".board-column");
      if (first) {
        if (first.getBoundingClientRect().right <= board.getBoundingClientRect().right + 1) markColumn(board, first.dataset.place);
        else board.previousElementSibling.querySelector('[data-place="' + first.dataset.place + '"]').click();
      }
    }
    const from = boardDropped;
    boardDropped = null;
    if (!before?.size) return;
    for (const [number, [node, now]] of spots()) {
      const was = from?.key === number ? from : before.get(number)?.[1];
      if (!was || !now.width || Math.abs(was.left - now.left) + Math.abs(was.top - now.top) < 2) continue;
      node.animate([{ transform: `translate(${was.left - now.left}px, ${was.top - now.top}px)` }, { transform: "none" }],
        { duration: 220, easing: "cubic-bezier(.2, .8, .2, 1)" });
    }
  }

  // --- dragging a card: with a mouse at once, with a finger after a short hold, so that the page still scrolls ---
  let boardPress = null;
  const inside = (box, x, y) => x >= box.left && x <= box.right && y >= box.top && y <= box.bottom;

  function dropNode(tag, { word, to, why, choices }, where) {
    const node = element(tag, "board-drop"), label = element("div");
    node.dataset.place = to;
    node.dataset.state = why ? "no" : "ok";
    label.append(element("strong", "", choices ? "Chọn thao tác" : word),
      element("span", "", choices ? choices.map(choice => choice.word).join(" / ") : why || where));
    node.append(label);
    return node;
  }

  function startBoardDrag() {
    const { item, button, x, y } = boardPress;
    const board = item.closest(".board"), keys = boardSelection || new Set([item.dataset.number]);
    const group = boardGroup(boardCards(), keys);
    const cards = [...board.querySelectorAll(".board-item")].filter(node => keys.has(node.dataset.number));
    clearTimeout(boardPress.timer);
    if (!group || cards.length !== keys.size || !cards.includes(item) || deliveryDialog.open) { boardPress = null; return; }
    const { picked, moves } = group;
    const box = item.getBoundingClientRect(), ghost = element("div", "board-ghost"), copy = button.cloneNode(true);
    delete copy.dataset.key;
    copy.tabIndex = -1;
    ghost.setAttribute("aria-hidden", "true");
    ghost.append(copy);
    if (cards.length > 1) ghost.append(element("strong", "board-drag-count", cards.length + " thẻ"));
    ghost.style.width = box.width + "px";
    copy.style.transformOrigin = (x - box.left) + "px " + (y - box.top) + "px";
    const columns = [...board.querySelectorAll(".board-column")], drops = [];
    const bounds = board.getBoundingClientRect();
    const hiddenTarget = columns.some(column => {
      if (!moves.some(move => move.to === column.dataset.place && !move.why)) return false;
      const rect = column.getBoundingClientRect();
      return rect.left < Math.max(0, bounds.left) - 1 || rect.right > Math.min(innerWidth, bounds.right) + 1
        || rect.bottom < 44 || rect.top > innerHeight - 44;
    });
    const dock = hiddenTarget ? element("div", "board-dock") : null;
    for (const column of columns) {
      const choices = moves.filter(one => one.to === column.dataset.place && picked.every(card => card.place !== one.to));
      const enabled = choices.filter(move => !move.why);
      const move = enabled.length > 1 ? { to: column.dataset.place, choices: enabled } : enabled[0] || choices[0];
      if (!move) {
        if (picked.every(card => column.dataset.place !== card.place)) column.dataset.dim = "";
        continue;
      }
      const cover = dropNode("div", move, "Thả vào đây");
      column.append(cover);
      drops.push({ move, node: cover, box: () => column.getBoundingClientRect(), column: true });
      if (dock && !move.why) {
        const zone = dropNode("div", move, columnTitle(move.to));
        dock.append(zone);
        drops.unshift({ move, node: zone, box: () => zone.getBoundingClientRect() });
      }
    }
    const scroller = item.closest(".board-stack");
    // The dock must stay readable even when it opens right under a held card.
    for (const node of [ghost, dock]) {
      if (!node) continue;
      agentDashboard.append(node);
      node.popover = "manual"; // above everything, whatever the panels around it do
      node.showPopover?.();
    }
    const list = group.sorted && item.dataset.drag === "line" ? item.parentElement : null;
    boardDrag = { ...boardPress, picked, cards, board, ghost, dock, drops, dx: x - box.left, dy: y - box.top, target: null, moved: false,
      originX: x, originY: y, list, scroller, visible: list && [...list.children].map(node => node.dataset.number),
      fullLine: boardImpactOnly && list && group.line.map(card => card.key) };
    boardPress = null;
    for (const node of cards) node.dataset.lifted = "";
    board.classList.add("is-dragging");
    getSelection()?.removeAllRanges();
    if (boardDrag.touch) navigator.vibrate?.(12);
    moveBoardDrag(boardDrag.x, boardDrag.y);
    const drag = boardDrag;
    const edge = () => {
      if (drag !== boardDrag) return;
      const { x, y } = drag, docked = drag.target?.node.closest(".board-dock");
      const speed = (at, start, end) => Math.max(-16, Math.min(16, at < start + 56 ? (at - start - 56) / 4
        : at > end - 56 ? (at - end + 56) / 4 : 0));
      const rect = board.getBoundingClientRect(), stack = scroller.getBoundingClientRect();
      const dx = drag.touch || docked || !inside(rect, x, y) ? 0 : speed(x, rect.left, rect.right);
      const dy = !drag.list || docked || x < stack.left || x > stack.right ? 0
        : speed(y, Math.max(0, stack.top), Math.min(stack.bottom, dock?.getBoundingClientRect().top ?? innerHeight));
      if (dx || dy) {
        board.scrollLeft += dx;
        scroller.scrollTop += dy;
        moveBoardDrag(x, y);
      }
      requestAnimationFrame(edge);
    };
    requestAnimationFrame(edge);
  }

  function moveBoardDrag(x, y) {
    const drag = boardDrag;
    Object.assign(drag, { x, y });
    drag.ghost.style.translate = (x - drag.dx) + "px " + (y - drag.dy) + "px";
    const inBoard = inside(drag.board.getBoundingClientRect(), x, y);
    const found = drag.drops.find(({ box, column }) => (!column || inBoard) && inside(box(), x, y)) || null;
    if (found !== drag.target) {
      drag.target?.node.removeAttribute("data-over");
      if (found) found.node.dataset.over = "";
      drag.target = found;
    }
    drag.ghost.dataset.over = found ? found.move.why ? "no" : "ok" : "";
    drag.ghost.toggleAttribute("data-docked", Boolean(found?.node.closest(".board-dock"))); // the words under it stay readable
    if (drag.marker) delete drag.marker.dataset.insert;
    drag.ghost.removeAttribute("data-inserting");
    if (!drag.list || found || !inBoard) return;
    const stack = drag.scroller.getBoundingClientRect();
    if (x < stack.left || x > stack.right) return;
    if (drag.cards.length > 1) {
      // Keep every gap still while crossing a non-contiguous selection. Mark the insertion point on an unpicked card.
      const rest = [...drag.list.children].filter(node => !node.hasAttribute("data-lifted"));
      if (!rest.length) return;
      const next = rest.findIndex(node => {
        const box = node.getBoundingClientRect();
        return y < box.top + box.height / 2;
      });
      drag.index = next < 0 ? rest.length : next;
      drag.marker = rest[next] || rest.at(-1);
      drag.marker.dataset.insert = next < 0 ? "after" : "before";
      drag.moved = Math.abs(y - drag.originY) >= 7;
      if (drag.moved) drag.ghost.dataset.inserting = ""; // Keep the count, uncover the insertion line.
      return;
    }
    // The card itself stays in the page and the others step aside: a finger keeps its target that way.
    const top = drag.list.getBoundingClientRect().top;
    for (const other of [...drag.list.children]) {
      if (other === drag.item) continue;
      const middle = top + other.offsetTop + other.offsetHeight / 2;
      const above = Boolean(other.compareDocumentPosition(drag.item) & Node.DOCUMENT_POSITION_FOLLOWING);
      if (above ? y >= middle : y <= middle) continue;
      const was = other.offsetTop;
      if (above) drag.item.after(other);
      else drag.item.before(other);
      drag.moved = true;
      if (!calm.matches) other.animate([{ transform: `translateY(${was - other.offsetTop}px)` }, { transform: "none" }], { duration: 140, easing: "ease-out" });
    }
  }

  function endBoardDrag(drop) {
    const drag = boardDrag;
    clearTimeout(boardPress?.timer);
    boardPress = null;
    if (!drag) return;
    boardDrag = null;
    const box = drag.ghost.getBoundingClientRect(), place = drag.index ?? (drag.list ? [...drag.list.children].indexOf(drag.item) : -1);
    boardDropped = { key: drag.item.dataset.number, left: box.left, top: box.top };
    drag.ghost.remove();
    drag.dock?.remove();
    for (const { node } of drag.drops) node.remove();
    for (const column of drag.board.querySelectorAll("[data-dim]")) delete column.dataset.dim;
    for (const node of drag.cards) delete node.dataset.lifted;
    if (drag.marker) delete drag.marker.dataset.insert;
    drag.board.classList.remove("is-dragging");
    // The click that ends a drag does not open the ticket.
    const swallow = event => { event.preventDefault(); event.stopImmediatePropagation(); };
    window.addEventListener("click", swallow, true);
    setTimeout(() => window.removeEventListener("click", swallow, true));
    // A long press alone can reveal a target under the finger. It is not a drop.
    if (drag.touch && Math.hypot(drag.x - drag.originX, drag.y - drag.originY) < 7) drop = false;
    const move = drop ? drag.target?.move : null;
    clearTimeout(deliveryHeld);
    deliveryHeld = 0;
    deliveryOwed = false;
    deliveryKey = "";
    if (move?.choices) {
      // A drop cannot decide between sending and skipping a response. Reuse the keyboard/touch menu.
      const menu = boardSelection ? deliveryView.querySelector('[data-key="board-actions"]') : drag.item.querySelector(".icon-btn");
      setTimeout(() => { if (menu?.isConnected) { menu.focus(); menu.click(); } });
      return;
    }
    if (move && !move.why) return void askBoardMove(drag.picked, move);
    if (move) {
      deliveryToast = { tone: "danger", text: (drag.picked.length > 1 ? "Nhóm thẻ" : "#" + drag.picked[0].number) + " chưa chuyển được. " + move.why };
      boardUndo = null;
    } else if (drop && drag.moved && inside(drag.scroller.getBoundingClientRect(), drag.x, drag.y)) {
      if (drag.fullLine) {
        // The drop is relative to a visible neighbour, the order still includes the hidden tickets.
        const picked = new Set(drag.picked.map(card => card.key));
        const visible = drag.visible.filter(key => !picked.has(key)), full = drag.fullLine.filter(key => !picked.has(key));
        if (visible.length) placeInLine(drag.picked, place < visible.length ? full.indexOf(visible[place])
          : full.indexOf(visible.at(-1)) + 1, drag.fullLine);
      } else placeInLine(drag.picked, place, drag.visible);
    }
    renderDelivery();
  }

  deliveryView.addEventListener("pointerdown", event => {
    const button = event.target.closest(".board-card"), item = button?.closest(".board-item");
    if (!item?.dataset.drag || event.button !== 0 || !event.isPrimary || boardDrag || boardAsk || deliveryDialog.open) return;
    boardPress = { item, button, pointer: event.pointerId, x: event.clientX, y: event.clientY, touch: event.pointerType === "touch" };
    if (boardPress.touch) boardPress.timer = setTimeout(startBoardDrag, 300);
  });
  window.addEventListener("pointermove", event => {
    const held = boardDrag || boardPress;
    if (!held || event.pointerId !== held.pointer) return;
    if (!boardDrag) {
      if (Math.hypot(event.clientX - held.x, event.clientY - held.y) < 7) return;
      if (held.touch) return endBoardDrag(false); // the finger scrolls the page
      startBoardDrag();
      if (!boardDrag) return;
    }
    moveBoardDrag(event.clientX, event.clientY);
  });
  window.addEventListener("pointerup", event => {
    const held = boardDrag || boardPress;
    if (held && event.pointerId === held.pointer) {
      if (boardDrag) moveBoardDrag(event.clientX, event.clientY);
      endBoardDrag(true);
    }
  });
  window.addEventListener("pointercancel", () => endBoardDrag(false));
  window.addEventListener("blur", () => endBoardDrag(false));
  window.addEventListener("keydown", event => {
    if (event.key !== "Escape" || !boardDrag && (!boardSelection || document.querySelector("dialog[open]"))) return;
    event.preventDefault();
    event.stopImmediatePropagation();
    const dragging = Boolean(boardDrag);
    endBoardDrag(false);
    if (dragging) return;
    boardSelection = boardAsk = null;
    renderDelivery();
  }, true);
  deliveryView.addEventListener("touchmove", event => { if (boardDrag) event.preventDefault(); }, { passive: false });
  deliveryView.addEventListener("contextmenu", event => { if (boardDrag || boardPress?.touch) event.preventDefault(); });
  // What a menu held back is drawn once it is closed.
  deliveryView.addEventListener("focusout", () => setTimeout(releaseDelivery));

  // Decisions put problems first, then the oldest item. Other tickets show the latest news first.
  function ticketOrder(a, b) {
    if (a.mine !== b.mine) return Number(b.mine) - Number(a.mine);
    return a.mine ? (b.tone === "danger") - (a.tone === "danger") || (a.at || 0) - (b.at || 0) : (b.at || 0) - (a.at || 0);
  }

  function boardNode(cards, group, impact, create) {
    const hits = card => impact.get(card.key)?.hits || [];
    const shown = card => !boardImpactOnly || hits(card).length;
    const wrap = element("div", "board-wrap"), strip = element("nav", "board-status"), board = element("div", "board");
    const warnings = cards.filter(card => !card.mine && card.tone === "danger");
    if (warnings.length) {
      const notice = element("div", "delivery-notice board-warnings");
      notice.dataset.tone = "danger";
      notice.append(element("strong", "", "Cần kiểm tra (" + warnings.length + ")"));
      for (const card of warnings) {
        const link = element("a", "delivery-link", join(projectName(card) + " #" + card.number, card.label));
        link.href = ticketHref(card.project_id, card.number);
        link.addEventListener("click", event => {
          if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
          event.preventDefault();
          setDeliveryArea(card.area, card.number, card.project_id);
        });
        notice.append(link);
      }
      wrap.append(notice);
    }
    const unavailable = activeProjectId !== "all" && !supportsStage(activeProjectId, "gd2");
    const incomplete = sourceErrors.has("board") || !readOnlyScope() && [...feeds.keys()].some(id => inScope(id) && (sourceErrors.has(feedError("reports", id)) || sourceErrors.has(feedError("delivery", id))));
    if (!cards.length && !create) {
      if (!incomplete) wrap.append(element("p", "agent-note", "Chưa có ticket trong dự án này."));
      return wrap;
    }
    strip.setAttribute("aria-label", "Trạng thái ticket");
    board.dataset.project = activeProjectId;
    wrap.append(strip, board);
    strip.addEventListener("keydown", event => {
      const index = [...strip.children].indexOf(event.target), last = strip.childElementCount - 1;
      const next = { ArrowRight: Math.min(last, index + 1), ArrowLeft: Math.max(0, index - 1), Home: 0, End: last }[event.key];
      if (next === undefined) return;
      event.preventDefault();
      strip.children[next].focus({ preventScroll: true });
      strip.children[next].click();
    });
    board.addEventListener("scroll", () => {
      const edge = board.getBoundingClientRect(), columns = [...board.querySelectorAll(".board-column")];
      const selected = columns.find(column => column.dataset.place === board.dataset.current).getBoundingClientRect();
      if (selected.left >= edge.left - 1 && selected.right <= edge.right + 1) return;
      const left = column => Math.abs(column.getBoundingClientRect().left - edge.left);
      const next = board.scrollLeft + board.clientWidth >= board.scrollWidth - 1 ? columns.at(-1)
        : columns.reduce((best, column) => left(column) < left(best) ? column : best);
      markColumn(board, next.dataset.place);
    });
    for (const [place, heading, message] of boardColumns) {
      const watching = identity.role === "viewer" && place === "mine";
      const title = watching ? "Chờ xử lý" : heading;
      const empty = watching ? "Không có ticket chờ xử lý." : message;
      const rows = cards.filter(card => card.place === place && shown(card)).sort(ticketOrder);
      const column = element("section", "board-column"), list = element("ul", "board-cards");
      column.id = "board-" + place;
      column.dataset.place = place;
      column.setAttribute("aria-label", title);
      const jump = element("button", "chip", title + " ");
      jump.type = "button";
      jump.dataset.key = "status-" + place;
      jump.dataset.place = place;
      jump.setAttribute("aria-controls", column.id);
      const unused = unavailable || readOnlyScope() && ["mine", "confirm", "ship", "cancel"].includes(place);
      const count = unused ? "Không áp dụng" : !rows.length && incomplete ? "—" : String(rows.length);
      jump.append(element("span", unused ? "agent-note" : "delivery-count", count));
      jump.addEventListener("click", () => {
        board.scrollLeft += column.getBoundingClientRect().left - board.getBoundingClientRect().left;
        markColumn(board, place);
      });
      strip.append(jump);
      const stack = element("div", "board-stack");
      const add = create && !unused && (place === "mine" || place === "confirm");
      const caption = countHeading(title, unused ? "" : count);
      if (add) {
        const cap = element("div", "manual-cap");
        cap.append(caption, manualButton(place));
        column.append(cap, stack);
      } else column.append(caption, stack);
      if (!rows.length && (!add || incomplete || boardImpactOnly)) stack.append(element("p", "agent-note", unused ? "Không áp dụng" : incomplete ? "Chưa đọc đủ dữ liệu."
        : boardImpactOnly ? "Không có thẻ phù hợp." : empty));
      const stage = place === "work" ? "gd2" : place === "confirm" ? "gd3" : null;
      const queues = stage ? [...feeds.keys()].filter(id => canDecide(id) && feed(id).order)
        .map(id => boardLine(rows, stage, id)).filter(line => line.length) : [];
      for (const card of queues.flat()) rows.splice(rows.indexOf(card), 1);
      const most = place === "done" ? boardDone : rows.length;
      list.append(...rows.slice(0, most).map(card => boardCard(card, group, hits(card))));
      if (rows.length) stack.append(list);
      for (const waiting of queues) {
        const name = (stage === "gd3" ? "Chờ sửa mã" : "Chờ phân tích")
          + (queues.length > 1 ? " · " + reportName(waiting[0].project_id) : "");
        const line = element("ul", "board-cards board-line");
        line.setAttribute("aria-label", name + ", việc làm trước ở trên");
        const full = boardImpactOnly ? boardLine(cards, stage, waiting[0].project_id) : waiting;
        line.append(...waiting.map(card => boardCard(card, group, hits(card), full.indexOf(card), full)));
        stack.append(element("h4", "board-line-name", name + " · Agent làm từ trên xuống"), line);
      }
      if (rows.length > most) {
        const more = element("details", "delivery-more"), rest = element("ul", "board-cards");
        rest.append(...rows.slice(most).map(card => boardCard(card, group, hits(card))));
        more.append(element("summary", "", "Xem thêm " + (rows.length - most) + " ticket"), rest);
        stack.append(more);
      }
      if (add) stack.append(manualButton(place, true));
      board.append(column);
    }
    markColumn(board, "mine", false);
    return wrap;
  }

  function readFailure(response) {
    const error = new Error();
    if (response?.status === 403) error.reason = "Bạn không có quyền xem phần này.";
    return error;
  }

  function readProblem(node, failures, retry) {
    node.hidden = !failures.length;
    node.removeAttribute("data-tone");
    node.replaceChildren();
    if (!failures.length) return;
    node.dataset.tone = "danger";
    const byTime = new Map(), reasons = new Set();
    for (const [name, at, reason] of failures) {
      if (reason) reasons.add(reason);
      const stamp = at ? "Lần đọc thành công gần nhất " + dateTime(at) : "chưa có dữ liệu trước đó";
      if (!byTime.has(stamp)) byTime.set(stamp, []);
      byTime.get(stamp).push(name);
    }
    const parts = [...byTime].map(([stamp, names]) => [...new Set(names)].join(", ") + " (" + stamp + ")");
    node.append(element("span", "", join("Chưa đọc được " + parts.join(" · "), ...reasons)), actionButton("Thử lại", "", retry));
  }

  const overviewFeeds = new Map(), overviewTimes = new Map();
  let overviewData = null, overviewProgress = [], overviewScope = null, overviewExpanded = false;
  const overviewLabels = { projects: "dự án", catalogue: "danh sách dự án", stages: "giai đoạn", progress: "tiến trình GĐ2", reports: "báo cáo",
    delivery: "trạng thái GĐ3", costs: "chi phí", prices: "giá model", keys: "hạn dùng key", checks: "kiểm tra model",
    vendors: "kết nối hãng AI", bot: "trạng thái bot", stopped: "dịch vụ dự án", last_message: "tin gần nhất", quota: "hạn mức AI" };

  function resetOverview() {
    overviewData = overviewScope = null;
    overviewFeeds.clear();
    overviewTimes.clear();
    overviewProgress = [];
    overviewExpanded = false;
    for (const id of ["overview-tasks", "overview-summary", "overview-projects"]) {
      $(id).hidden = true;
      $(id).replaceChildren();
      $(id).classList.remove("read-stale");
    }
    setStatus($("overview-status"), "Đang đọc…");
  }

  function overviewLink(label, href) {
    const link = element("a", "action-btn", label);
    link.href = href;
    return link;
  }

  function overviewActions(data, cards) {
    const tasks = cards.filter(card => card.mine).map(card => ({
      project: card.project_id, title: join(reportName(card.project_id) + " #" + card.number, card.title),
      reason: card.label, at: card.at, label: card.hint || "Mở ticket", href: ticketHref(card.project_id, card.number)
    }));
    if (!isOwner()) return tasks;
    function add(source, title, reason, label, href, at, stamp) {
      tasks.push({ source, title, reason, label, href, at, stamp });
    }
    const models = "#secrets/models/";
    const unpriced = data.prices?.unpriced || {}, offered = data.prices?.proposals || [];
    for (const [name, at] of Object.entries(unpriced)) {
      if (offered.includes(name)) continue;
      add("prices", name, "Đã có lượt chưa tính giá", "Nhập giá", models + "prices-missing/" + encodeURIComponent(name), at);
    }
    for (const name of offered) {
      add("prices", name, name in unpriced ? "Có lượt chưa tính giá. Đã tra được giá" : "Có đề xuất giá mới", "Xem đề xuất",
        models + "prices-proposals/" + encodeURIComponent(name), unpriced[name] || data.prices.checked);
    }
    for (const key of data.keys || []) {
      const at = Date.parse(key.expires) / 1000;
      add("keys", key.label, key.days < 0 ? "Đã hết hạn" : key.days ? "Còn " + key.days + " ngày" : "Hết hạn hôm nay",
        "Xem key", "#secret-card-" + key.name, at - 14 * 86400, "Hạn " + dateTime(key.expires, { dateOnly: true }));
    }
    for (const check of data.checks || []) {
      add("checks", check.name || "Model", "Lần chạy thử gần nhất không đạt", "Xem model", "#secret-card-" + microbigName, check.at);
    }
    const failedVendors = new Set(data.vendors);
    for (const account of data.quota?.failed || []) {
      if (account.kind === "vendor") failedVendors.add(account.name);
      else add("quota", "Codex · " + account.name, "Cần đăng nhập lại", "Xem tài khoản", models + "profiles-title/" + encodeURIComponent(account.name));
    }
    for (const name of failedVendors) {
      add(data.vendors?.includes(name) ? "vendors" : "quota", name, "Kết nối chưa thành công", "Xem kết nối", models + "vendors-title/" + encodeURIComponent(name));
    }
    if (data.bot === "stopped") add("bot", "Bot", "Dịch vụ đã dừng", "Xem trạng thái", "#secret-bot-state");
    for (const row of data.projects || []) {
      if (data.stopped?.includes(row.project_id)) {
        add("stopped", row.project_name, "Dịch vụ nhận tin đã dừng", "Kiểm tra dự án", "#secrets/projects/" + row.project_id);
      }
      const service = row.delivery;
      if (service?.stale || service?.overview?.policy?.stopped) {
        add("delivery:" + row.project_id, row.project_name, service.overview?.policy?.stopped ? "GĐ3 đã dừng khẩn cấp" : "GĐ3 ngừng cập nhật",
          "Kiểm tra GĐ3", "#secrets/projects/" + row.project_id + "/warnings", service.overview?.heartbeat_at);
      }
    }
    return tasks;
  }

  function renderOverview() {
    const data = overviewData, projects = data.projects || [], missing = data.missing;
    const cards = boardCards();
    paintTicketCount(cards);
    const tasks = overviewActions(data, cards).sort((a, b) => (a.at || Infinity) - (b.at || Infinity));
    const queue = $("overview-tasks"), summary = $("overview-summary"), list = $("overview-projects");
    queue.classList.remove("read-stale");
    list.classList.remove("read-stale");
    const heading = element("h3", "", "Cần bạn xử lý (" + tasks.length + ")");
    heading.id = "overview-queue";
    queue.hidden = false;
    queue.replaceChildren(heading);
    if (!tasks.length) queue.append(element("div", "overview-row agent-note",
      missing.length ? "Chưa đủ dữ liệu để kết luận" : "Không có việc nào cần bạn"));
    for (const task of tasks.slice(0, overviewExpanded ? tasks.length : 8)) {
      const row = element("div", "overview-row");
      // An undefined force would switch the class on.
      row.classList.toggle("read-stale", Boolean(missing.includes(task.source) || task.project &&
        (missing.includes("projects") || projects.some(p => p.cached && p.project_id === task.project)
          || missing.some(key => key.endsWith(":" + task.project)))));
      const about = element("div");
      about.append(element("strong", "", task.title), element("div", "agent-note", join(task.reason,
        task.stamp || (task.at ? "Từ " + dateTime(task.at) : "Chưa rõ thời điểm"))));
      row.append(about, overviewLink(task.label, task.href));
      queue.append(row);
    }
    if (tasks.length > 8) {
      const more = actionButton(overviewExpanded ? "Thu gọn" : "Xem tất cả", "", () => {
        overviewExpanded = !overviewExpanded;
        renderOverview();
        $("overview-more").focus({ preventScroll: true });
      });
      more.id = "overview-more";
      more.setAttribute("aria-expanded", String(overviewExpanded));
      const footer = element("footer");
      footer.append(more);
      queue.append(footer);
    }
    const running = card => !card.finished && card.tone === "run";
    const ticketError = missing.some(k => /^(projects|catalogue|progress:|reports:|delivery:)/.test(k));
    summary.hidden = !isOwner();
    summary.replaceChildren();
    if (isOwner()) {
      function tile(label, href, value, note, stale) {
        const node = element("article", "cost-kpi");
        const link = element("a");
        link.href = href;
        node.classList.toggle("read-stale", stale);
        link.append(element("span", "cost-kpi-label", label), element("strong", "cost-kpi-value", value || "—"));
        node.append(link);
        if (note instanceof Node) node.append(note);
        else link.append(element("span", "agent-note", note));
        summary.append(node);
      }
      const state = { running: "Đang chạy", stopped: "Đã dừng", transitioning: "Đang chuyển", unknown: "Chưa xác nhận" }[data.bot];
      paintSidebarBot({ state: data.bot || "unknown" }, state || "Chưa xác nhận");
      tile("Bot", "#messages", state, join(data.last_message ? "Tin cuối " + dateTime(data.last_message) : missing.includes("last_message") ? "" : "Chưa có tin",
        cards.filter(running).length + " đang làm", cards.filter(card => !card.finished && !running(card) && !["cancel", "done"].includes(card.place)).length + " đang chờ"),
        ticketError || missing.includes("bot") || missing.includes("last_message"));
      const { current, comparison } = data.costs || {};
      const change = missing.includes("costs") ? { reason: "missing_source" }
        : current?.unknown ? { reason: "unpriced" } : comparison;
      tile("Chi phí 7 ngày", "#costs", current?.unknown ? "Chưa đủ giá" : formatUsd(current?.total),
        change ? costComparison(change, 7, current?.unknown) : "", missing.includes("costs"));
      const lowest = data.quota?.lowest;
      tile("Hạn mức AI", "#secrets/models", lowest ? "Còn " + number(lowest.left) + "%" : data.quota ? "Chưa có số liệu" : "",
        lowest ? join(lowest.name, lowest.resets ? "Đặt lại " + dateTime(lowest.resets) : "Chưa rõ lúc đặt lại") : "", missing.includes("quota"));
    }
    list.hidden = false;
    const title = element("h3", "", "Dự án");
    title.id = "overview-project-list";
    list.replaceChildren(title);
    if (!projects.length) list.append(element("div", "overview-row agent-note", missing.includes("projects") ? "—" : "Chưa có dự án"));
    for (const project of projects) {
      const id = project.project_id, own = cards.filter(card => card.project_id === id);
      const row = element("div", "overview-row"), info = element("div"), links = element("div", "delivery-actions");
      row.classList.toggle("read-stale", Boolean(project.cached) || missing.some(k => k.endsWith(":" + id) || k === "stages" || k === "projects"));
      const counts = [own.filter(card => card.mine).length + " cần bạn", own.filter(running).length + " đang làm"];
      if (isOwner()) for (const stage of ["gd2", "gd3"]) {
        const flag = data.stages?.[id]?.[stage];
        counts.push("GĐ" + stage.at(-1) + " " + (!project.stages.includes(stage) ? "chưa có" : flag == null ? "chưa rõ" : flag ? "bật" : "tắt"));
      }
      info.append(element("strong", "", project.project_name), element("div", "agent-note", join(...counts)));
      const board = overviewLink("Mở bảng", "#agent-reports");
      board.addEventListener("click", () => selectProject(id, { reload: false }));
      links.append(board);
      if (isOwner()) links.append(overviewLink("Chi tiết", "#secrets/projects/" + id));
      row.append(info, links);
      list.append(row);
    }
    readProblem($("overview-status"), missing.map(key => {
      const [name, id] = key.split(":");
      return [join(overviewLabels[name], id ? reportName(id) : ""), overviewTimes.get(key)];
    }), watchTickets);
  }

  async function readOverview(fresh, signal) {
    const scope = activeProjectId;
    if (overviewScope !== scope) {
      resetOverview();
    }
    overviewScope = scope;
    try {
      if (!isOwner() && !await currentPerson(signal, fresh)) throw new Error();
      const query = projectQuery(new URLSearchParams()).toString();
      const response = await request("/api/overview" + (query ? "?" + query : ""),
        { signal: AbortSignal.any([signal, AbortSignal.timeout(15000)]) });
      if (!response?.ok) throw readFailure(response);
      const data = await response.json();
      if (!fresh() || scope !== activeProjectId) return;
      const now = Date.now() / 1000;
      const previous = overviewData || {};
      if (data.projects === null) data.projects = previous.projects;
      if (data.missing.includes("catalogue") && previous.projects) {
        const ids = new Set(data.projects.map(project => project.project_id));
        for (const project of previous.projects) {
          if (ids.has(project.project_id)) continue;
          data.projects.push({ ...project, cached: true });
        }
      }
      if (scope === "all" && data.projects && !data.missing.includes("projects")) {
        // Keep the switcher and the action rules in sync with this same authorized catalogue.
        switcherProjectData = { complete: !data.missing.includes("catalogue"),
          projects: data.projects.map(({ reports, delivery, progress, ...project }) => project) };
        rebuildProjectCatalog();
      }
      for (const key of Object.keys(overviewLabels)) {
        if (data.missing.includes(key)) data[key] = previous[key] ?? data[key];
        else overviewTimes.set(key, now);
      }
      overviewFeeds.clear();
      overviewProgress = [];
      for (const project of data.projects || []) {
        const id = project.project_id;
        if (!inScope(id)) continue;
        const scoped = entry => ({ ...entry, project_id: id });
        const last = previous.projects?.find(row => row.project_id === id);
        for (const part of ["reports", "delivery", "progress"]) {
          const key = part + ":" + id;
          if (data.missing.includes(key)) project[part] = last?.[part];
          else if (!project.cached && !data.missing.includes("projects")) overviewTimes.set(key, now);
        }
        overviewProgress.push(...(project.progress || []).map(scoped));
        const delivery = project.delivery;
        if (delivery?.overview) delivery.overview.tickets = delivery.overview.tickets.map(scoped);
        overviewFeeds.set(id, { reports: { items: (project.reports || []).map(scoped), project_name: project.project_name }, delivery });
      }
      overviewData = data;
      overviewTimes.set("page", now);
      renderOverview();
    } catch (error) {
      if (!fresh()) return;
      readProblem($("overview-status"), [["Tổng quan", overviewTimes.get("page"), error.reason]], watchTickets);
      $("overview-summary").querySelector(".cost-change")?.replaceWith(costComparison({ reason: "missing_source" }, 7));
      for (const node of $("overview-dashboard").querySelectorAll("section, .cost-kpi")) node.classList.add("read-stale");
    }
  }

  $("overview-refresh").addEventListener("click", watchTickets);

  const overviewTarget = /^#secrets\/models\/(prices-missing|prices-proposals|vendors-title|profiles-title)(?:\/(.+))?$/;

  function focusOverviewTarget() {
    const match = overviewTarget.exec(location.hash);
    if (!match || view !== "secrets") return;
    const host = $(match[1]);
    const selector = match[1] === "vendors-title" ? "li[data-vendor]" : match[1] === "profiles-title" ? "li[data-alias]" : "#" + match[1] + " [data-model]";
    const exact = [...secretsDashboard.querySelectorAll(selector)]
      .find(node => encodeURIComponent(node.dataset.model || node.dataset.vendor || node.dataset.alias) === match[2]);
    if (exact?.dataset.alias && $("profiles-body").hidden) $("profiles-toggle").click();
    const target = exact || (match[1] === "vendors-title" && vendorState ? host : null);
    if (!target?.getClientRects().length) return;
    target.tabIndex = -1;
    target.focus({ preventScroll: true });
    target.scrollIntoView({ block: "center" });
    history.replaceState(history.state, "", "#secrets/models");
  }

  // The menu and title always use the same signed-in decision count.
  function paintTicketCount(cards = boardCards()) {
    const count = cards.filter(card => card.mine).length, badge = $("nav-agent-count");
    badge.hidden = !count;
    setText(badge, count ? number(count) : "");
    document.title = count ? "(" + number(count) + ") Cần bạn · Listener Admin" : "Listener Admin";
    badge.title = count ? number(count) + " ticket cần bạn" : "";
    if (count) $("agent-view-link").setAttribute("aria-label", "Báo cáo Agent, " + number(count) + " ticket cần bạn");
    else $("agent-view-link").removeAttribute("aria-label");
  }

  let ticketTimer = null, ticketWatcher = null, ticketGeneration = 0;
  function stopTicketWatcher() {
    ticketGeneration++;
    clearTimeout(ticketTimer);
    ticketWatcher?.abort();
    ticketWatcher = null;
  }

  async function watchTickets() {
    stopTicketWatcher();
    if (!active || view === "agents") return;
    const generation = ticketGeneration;
    const fresh = () => active && generation === ticketGeneration && view !== "agents";
    try {
      if (!document.hidden) {
        ticketWatcher = new AbortController();
        // The navigation count belongs to the selected project. Let its catalogue finish first.
        if (switcherProjectRequest) await switcherProjectRequest.promise;
        if (!fresh()) return;
        if (view === "overview") await readOverview(fresh, ticketWatcher.signal);
        else await readTicketSources(fresh, false, ticketWatcher.signal);
      }
    } catch {
      // The number on the menu stays; the next reading corrects it.
    } finally {
      if (fresh()) {
        ticketWatcher = null;
        ticketTimer = setTimeout(watchTickets, 60000);
      }
    }
  }

  const areaButton = (area, label, primary) => deliveryButton(label, primary ? "delivery-primary" : "",
    () => setDeliveryArea(area, null), "goto-" + area);

  function countHeading(text, count) {
    const heading = element("h3", "", text + " ");
    if (count !== "") heading.append(element("span", "delivery-count", String(count)));
    return heading;
  }

  function ticketLimits() {
    const notes = [];
    const add = (name, shown, total) => {
      if (total > shown) notes.push(name + " · Đang hiện " + number(shown) + "/" + number(total));
    };
    if (boardSource && inScope(projectId(boardSource.items[0] || {}))) add(boardSource.main, boardSource.items.length, boardSource.total);
    for (const id of feeds.keys()) {
      if (!inScope(id)) continue;
      add("Báo cáo Agent · " + reportName(id), reportsFor(id).length, feed(id).reports?.total);
      if (deliveryTickets(id).length >= 200) notes.push("GĐ3 · " + reportName(id) + " · Nguồn chỉ hiển thị tối đa 200 ticket.");
    }
    return notes.join(" · ");
  }

  function overviewNodes(cards, group, impact) {
    const overview = deliveryOverview(ownerId());
    const head = element("div", "agent-line board-heading");
    const link = element("a", "delivery-link", "Quản lý dự án");
    link.href = activeProjectId === "all" ? "#secrets/projects" : "#secrets/projects/" + activeProjectId;
    head.append(element("h2", "", "Báo cáo Agent"));
    if (overview && hasDelivery()) {
      const stamp = element("span", "agent-note");
      const updated = ticketTime(overview.heartbeat_at);
      stamp.append(element("span", "board-updated", "GĐ3 · Cập nhật " + dateTime(updated, { dateOnly: true }) + " "), clock(updated));
      head.append(stamp);
    }
    if (isOwner()) head.append(link);
    const limits = ticketLimits();
    if (limits) head.append(element("span", "agent-note board-limits", limits));
    const affected = cards.filter(card => impact.get(card.key)?.hits.length);
    if (!affected.length || group?.picked.some(card => !affected.includes(card))) boardImpactOnly = false;
    const create = !boardSelection && projectCatalog.some(p => inScope(p.id) && manualGeneration(p.id));
    const tools = readOnlyScope() && !affected.length ? null : boardControls(boardImpactOnly ? affected : cards, group, affected.length, create);
    if (tools) head.append(tools);
    return [head, boardNode(cards, group, impact, create)];
  }

  function switchRow([key, title, text]) {
    const policy = deliveryPolicy();
    const child = key !== "enabled";
    const on = Boolean(policy[key]);
    let why = "";
    if (shipFor()?.stale) why = " Dữ liệu cũ: làm mới rồi mới đổi.";
    else if (!on && policy.stopped) why = " Đang dừng khẩn cấp.";
    else if (!on && child && !policy.enabled) why = " Bật GĐ3 trước.";
    else if (staged(ownerId())) {
      if (!deliveryOverview().actions?.includes("set_policy")) why = " Chưa có quyền đổi công tắc.";
    } else if (!on && !child && !deliveryOverview().route_live) why = " Listener chưa chạy live.";
    const row = element("label", "delivery-switch");
    const input = element("input");
    input.type = "checkbox";
    input.checked = on;
    input.disabled = Boolean(why) || deliveryPending.has(ticketKey(ownerId(), "policy"));
    input.dataset.key = "switch-" + key;
    input.addEventListener("change", () => {
      const value = input.checked;
      input.checked = !value;
      openSwitch(key, value);
    });
    const body = element("span");
    body.append(element("b", "", title), element("span", "agent-note", text + why));
    row.append(input, body, deliveryTag(on ? "Đang bật" : "Đang tắt", on ? "ok" : "idle"));
    return row;
  }

  function configNodes() {
    const policy = element("section", "delivery-card");
    const switches = staged(ownerId()) ? [["enabled", "Bật giao hàng",
      "Chỉ nhận ticket mới sau khi bật. Tắt sẽ thu hồi quyền đã cấp và dừng việc đang chạy."],
      deliverySwitches.find(([key]) => key === "auto_send")] : deliverySwitches;
    policy.append(element("h3", "", "Chính sách GĐ3 · " + reportName()), ...switches.map(switchRow));
    if (deliveryPending.has(ticketKey(ownerId(), "policy"))) {
      policy.append(element("p", "delivery-why", "Đang chờ worker: " + deliveryPending.get(ticketKey(ownerId(), "policy")).label));
    }
    const history = element("section", "delivery-card");
    history.append(element("h3", "", "Lịch sử thao tác"));
    if (!deliveryHistory.length) history.append(element("p", "agent-note", "Chưa có thao tác GĐ3."));
    else {
      const table = element("table", "delivery-table");
      const head = element("thead");
      const titles = ["Giờ", "Ai", "Ticket", "Thao tác", "Chi tiết"];
      const top = element("tr");
      top.append(...titles.map(name => element("th", "", name)));
      head.append(top);
      const body = element("tbody");
      for (const row of deliveryHistory) {
        const [word, detail] = historyText(row);
        const line = element("tr");
        const cells = [stamp(row.at), row.actor_name || row.actor, row.ticket ? "#" + row.ticket : "—", word, detail];
        cells.forEach((value, i) => {
          const cell = element("td", "", value);
          cell.dataset.label = titles[i];
          line.append(cell);
        });
        body.append(line);
      }
      table.append(head, body);
      history.append(table);
    }
    return [element("h2", "", "Cấu hình & lịch sử"),
      element("p", "agent-note", "Mặc định khi cài: tất cả đang tắt. Mọi thay đổi cần nhập lại mật khẩu."), policy, history];
  }

  // Redrawing keeps the focused control, found again by its key.
  function redraw(container, nodes) {
    const focused = container.contains(document.activeElement) ? document.activeElement.dataset.key : null;
    const open = [...container.querySelectorAll("details")].map(node => node.open);
    container.replaceChildren(...nodes.filter(Boolean));
    container.querySelectorAll("details").forEach((node, i) => { if (open[i]) node.open = true; });
    if (focused) container.querySelector('[data-key="' + CSS.escape(focused) + '"]')?.focus({ preventScroll: true });
  }

  function renderDeliveryBar() {
    const policy = deliveryPolicy(), agentOff = feed()?.reports?.off || [];
    const phase = $("delivery-phase");
    const unknown = !policy;
    phase.hidden = !hasDelivery() || unknown;
    phase.classList.toggle("read-stale", Boolean(shipFor()?.stale));
    setText(phase, (activeProjectId === "all" ? reportName() + " · " : "") + (unknown ? "GĐ3: chưa đọc được trạng thái" : !policy.enabled ? "GĐ3: đang tắt"
      : policy.stopped ? "GĐ3: đang dừng khẩn cấp" : agentOff.includes("gd3") ? "GĐ3: không nhận việc mới" : "GĐ3: đang bật"));
    phase.dataset.tone = unknown || !policy.enabled ? "idle" : policy.stopped ? "danger" : agentOff.includes("gd3") ? "idle" : "ok";
    const stop = $("delivery-stop");
    stop.hidden = !isOwner() || !hasDelivery();
    const resume = Boolean(policy?.stopped);
    setText(stop, resume ? "Tiếp tục GĐ3" : "Dừng khẩn cấp");
    stop.classList.toggle("delivery-primary", resume);
    stop.classList.toggle("delivery-danger", !resume);
    // Stopping stays possible with an old view; resuming does not.
    stop.disabled = resume ? shipFor()?.stale : Boolean(policy) && !policy.enabled && !shipFor()?.stale;
    for (const [area] of deliveryAreas) {
      const tab = $("delivery-tab-" + area);
      const selected = area === deliveryArea;
      tab.hidden = (!isOwner() && area === "config") || !hasDelivery() && !["overview", "ticket"].includes(area)
        || area === "reply" && adminSource(deliveryTicket, agentItem);
      deliverySelect.querySelector('[value="' + area + '"]').hidden = tab.hidden;
      tab.setAttribute("aria-selected", String(selected));
      tab.tabIndex = selected ? 0 : -1;
    }
    deliverySelect.value = deliveryArea;
  }

  function renderDeliveryNotice() {
    const overview = deliveryOverview();
    const policy = deliveryPolicy();
    const notices = [];
    const add = (tone, strong, text, button) => {
      const box = element("div", "delivery-notice");
      box.dataset.tone = tone;
      const line = element("p");
      line.append(element("b", "", strong), document.createTextNode(" " + text));
      box.append(line);
      if (button) box.append(button);
      notices.push(box);
    };
    const names = { reports: "báo cáo Agent", board: "tiến trình GĐ2", delivery: "trạng thái GĐ3",
      history: "lịch sử GĐ3", reportDetail: "báo cáo của ticket", shipDetail: "chi tiết GĐ3 của ticket",
      progressDetail: "tiến trình của ticket" };
    const failed = [];
    for (const [key] of sourceErrors) {
      const [name, project = defaultOwnerId()] = key.split(":");
      if (["delivery", "reports"].includes(name) && ticketScope() !== "all" && project !== ticketScope()) continue;
      failed.push([names[name] + (feeds.size > 1 && ["delivery", "reports"].includes(name) ? " · " + reportName(project) : ""),
        sourceTimes.get(sourceTimeKey(key)), sourceErrors.get(key)]);
    }
    for (const [project, entry] of feeds) {
      const key = feedError("delivery", project);
      if (!entry.delivery?.stale || sourceErrors.has(key) || ticketScope() !== "all" && ticketScope() !== project) continue;
      failed.push([join("trạng thái GĐ3 mới", reportName(project)),
        sourceTimes.get(sourceTimeKey(key)) || ticketTime(entry.delivery.overview?.heartbeat_at),
        isOwner() ? "Các thao tác GĐ3 đang khóa, trừ dừng khẩn cấp." : "Các thao tác GĐ3 đang khóa."]);
    }
    if (boardSource?.complete === false) failed.push(["danh sách dự án"]);
    if (failed.length) {
      const line = element("div", "delivery-notice");
      line.classList.toggle("progress-error", sourceErrors.has("progressDetail"));
      readProblem(line, failed, refreshAgentReports);
      notices.push(line);
    }
    if (!shipFor() && !sourceErrors.has(feedError("delivery", ownerId())) && !readOnlyScope() && supportsStage(ownerId(), "gd3")) {
      add("idle", "GĐ3 · " + reportName(), "Chưa cấu hình dịch vụ. Các báo cáo hiện có vẫn xem được.");
    }
    if (hasDelivery() && policy) {
      if (!policy.enabled && deliveryArea !== "config") {
        add("idle", "GĐ3 đang tắt.", staged(ownerId()) ? "Chưa giao việc, tạo PR hoặc gửi tin. Bạn vẫn xem được báo cáo."
          : "Không tạo PR, không merge, không gửi. Duyệt đề xuất, xem và tải bản vá vẫn dùng được.",
          isOwner() ? areaButton("config", "Mở cấu hình GĐ3") : null);
      }
      if (policy.stopped) add("danger", "Đã dừng khẩn cấp.",
        "Không có thao tác GĐ3 mới, kể cả việc đang xếp hàng. Yêu cầu đã gửi ra ngoài vẫn được đọc kết quả và đối soát.");
      if (policy.enabled && overview.capabilities?.github_denied) {
        add("need", "Thiếu quyền GitHub.", "Không tạo được PR và không merge được. Vẫn xem được trạng thái.");
      }
      if (policy.enabled && !(overview.capabilities || overview.gates)?.github_write) {
        add("need", "Chưa được ghi GitHub.", "Không tạo được PR và không merge được. Vẫn xem được trạng thái.");
      }
    }
    redraw(deliveryNotice, notices);
  }

  // A redraw replaces the controls, and every poll carries a new worker heartbeat. While a press is under way
  // the redraw waits, so the click lands on the control the Owner aimed at.
  let deliveryHeld = 0, deliveryOwed = false;

  function holdDelivery() {
    clearTimeout(deliveryHeld);
    deliveryHeld = setTimeout(releaseDelivery, 10000);
  }

  function releaseDelivery() {
    clearTimeout(deliveryHeld);
    deliveryHeld = 0;
    if (!deliveryOwed) return;
    deliveryOwed = false;
    renderDelivery();
  }

  function renderDelivery() {
    const main = agentDashboard;
    if (main.hidden) {
      for (const node of [deliveryNotice, deliveryView]) node.replaceChildren();
      clearTicketFrame();
      deliveryKey = "";
      return;
    }
    if (deliveryHeld || boardDrag || deliveryView.querySelector(".row-menu:not([hidden])")) {
      deliveryOwed = true;
      return;
    }
    if (!deliveryArea || !hasDelivery() && !["overview", "ticket"].includes(deliveryArea)) {
      deliveryArea = agentNumber ? "ticket" : "overview";
    }
    const overview = deliveryOverview();
    const ticket = ownerSelected() && deliveryTicket?.number === agentNumber ? deliveryTicket : null;
    const cards = boardCards();
    const group = boardSelection && boardGroup(cards, boardSelection);
    if (boardSelection?.size && !group && !boardAsk) {
      // Never turn a stale selection into a smaller operation behind the Owner's back.
      boardSelection = null;
      deliveryToast = { tone: "need", text: "Một thẻ đã thay đổi. Hãy chọn lại nhóm." };
    }
    const key = JSON.stringify([[...feeds], deliveryArea, selectedKey(), ticket, activeProjectId, boardSource,
      deliveryHistory, [...sourceErrors], deliveryToast, [...deliveryPending], boardImpactOnly, boardSelection && [...boardSelection], boardAsk, Boolean(boardUndo), agentItem]);
    main.classList.add("delivery-on");
    deliveryBar.hidden = deliveryNotice.hidden = false;
    deliveryView.dataset.area = deliveryArea;
    renderAgentScope();
    renderDeliveryBar();
    renderReports(cards);
    setStatus($("agent-status"), cards.length || sourceErrors.size ? ticketLimits() : "Chưa có ticket trong dự án này.");
    if (key === deliveryKey && !deliveryFocus && !boardCardLeft) return;
    deliveryKey = key;
    renderDeliveryNotice();
    const impact = ticketImpact(cards);
    let wide = null;
    if (deliveryArea === "config") {
      wide = overview ? configNodes() : [];
    } else if (deliveryArea === "overview") {
      wide = overviewNodes(cards, group, impact);
    } else if (!agentNumber) {
      wide = [deliveryEmpty("Chưa có ticket ở khu này", "Chọn một ticket trên bảng để xem chi tiết.",
        areaButton("overview", "Mở bảng ticket", true))];
    }
    main.classList.toggle("delivery-wide", Boolean(wide));
    deliveryView.hidden = !wide;
    withBoardMotion(() => redraw(deliveryView, wide ? [deliveryToastNode(), ...wide] : []));
    if (deliveryArea === "overview" && deliveryView.querySelector(".board")) connectBoard(deliveryView.querySelector(".board"), impact);
    agentList.hidden = false;
    if (!wide && (ticket || agentItem)) renderTicketFrame(ticket, agentItem, null, impact.get(selectedKey()));
    if (deliveryFocus) {
      const host = wide ? deliveryView : deliveryCard;
      const title = host.querySelector("h2");
      if (title) {
        deliveryFocus = false;
        title.tabIndex = -1;
        title.focus({ preventScroll: true });
        ticketPane.scrollTop = agentDashboard.scrollTop = 0;
        window.scrollTo(0, 0);
      }
    }
    if (boardCardLeft && deliveryArea === "overview") {
      const card = deliveryView.querySelector('[data-key="card-' + CSS.escape(boardCardLeft) + '"]');
      const details = card?.closest("details");
      if (details) details.open = true;
      const target = card || deliveryView.querySelector("h2");
      if (target) {
        if (!card) target.tabIndex = -1;
        target.focus();
      }
      boardCardLeft = null;
    }
  }

  function settlePending() {
    for (const [target, sent] of deliveryPending) {
      const view = target === ticketKey(sent.project, "policy") ? deliveryPolicy(sent.project) : deliveryTickets(sent.project).find(t => reportKey(t) === target);
      if (!view || view.revision !== sent.revision) deliveryPending.delete(target);
    }
  }

  function setDeliveryArea(area, number, id = defaultOwnerId(), fromAddress = false) {
    rememberBoard();
    const previous = selectedKey();
    if (area === "config" && !isOwner()) area = "overview";
    if (area === "config") {
      deliveryHistory = [];
      if (feeds.size > 1 && canDecide(ticketProject)) selectProject(ticketProject, { reload: false });
    }
    if (!number && ["ticket", "pr", "reply"].includes(area)) {
      const candidates = boardCards().filter(row => area === "ticket" ||
        canDecide(row.project_id) && deliveryTickets(row.project_id).some(t => t.number === row.number));
      const first = candidates.find(row => row.key === previous) || candidates.find(row => row.mine && row.area === area)
        || candidates.find(row => row.area === area) || candidates[0];
      number = first?.number ?? null;
      id = first?.project_id;
    }
    const target = number ? ticketKey(id, number) : null;
    if (!fromAddress) {
      const hash = number ? ticketHref(id, number) : "#agent-reports";
      if (target && location.hash === "#agent-reports" && deliveryArea === "overview") {
        history.replaceState({ ticketBoard: { key: target, project: activeProjectId, position: boardPosition } }, "", location.hash);
        history.pushState({ fromTicketBoard: true }, "", hash);
      } else if (location.hash !== hash) history.replaceState(number ? history.state : null, "", hash);
    }
    if (area === "overview" && previous && !boardCardLeft) boardCardLeft = previous;
    agentWanted = null;
    ticketProject = number ? id : null;
    agentNumber = number;
    agentDashboard.classList.toggle("from-board", Boolean(number));
    agentDashboard.classList.toggle("show-agent", Boolean(number));
    setText($("agent-back"), "‹ Bảng ticket");
    deliveryArea = area;
    deliveryKey = deliveryToast = "";
    boardSelection = boardAsk = boardUndo = null;
    deliveryFocus = Boolean(number);
    for (const key of ["reportDetail", "shipDetail", "progressDetail", "history"]) sourceErrors.delete(key);
    if (target !== previous || !target) {
      deliveryTicket = agentItem = null;
      clearTicketFrame();
      agentBody.append(element("p", "agent-note", "Đang tải ticket…"));
      stopTicketReads();
    }
    if (boardSource || feeds.size) renderDelivery();
    void refreshAgentReports();
  }

  // --- confirmation dialog -------------------------------------------------------
  function openDeliveryDialog(spec) {
    spec.project ??= ownerId();
    deliverySpec = spec;
    deliverySending = false;
    // WebKit does not focus a button on a mouse click, so the pressed control is remembered itself.
    deliveryOpener = deliveryPressed?.isConnected ? deliveryPressed : document.activeElement;
    deliveryPressed = null;
    deliveryOpenerKey = deliveryOpener?.dataset?.key || deliveryOpener?.id || "";
    setText($("delivery-confirm-title"), spec.title);
    const content = spec.body.filter(Boolean);
    if (["approve", "execute", "approve_patch", "create_pr", "approve_head", "approve_external", "merge"].includes(spec.action)) {
      const impact = ticketImpact(boardCards());
      const rows = (spec.steps || [spec]).map(step => impact.get(ticketKey(spec.project, step.ticket))).filter(Boolean);
      const warning = impactSection(rows, true);
      if (warning) content.splice(1, 0, warning);
    }
    $("delivery-confirm-body").replaceChildren(...content);
    const ok = $("delivery-ok");
    ok.textContent = spec.ok;
    ok.classList.toggle("delivery-danger", spec.action === "cancel");
    ok.classList.toggle("delivery-primary", spec.action !== "cancel");
    ok.disabled = false;
    setText($("delivery-cancel"), spec.action === "cancel" ? "Quay lại" : "Hủy");
    $("delivery-cancel").disabled = false;
    deliveryPassword.value = "";
    deliveryPassword.removeAttribute("aria-invalid");
    setStatus($("delivery-confirm-error"), "");
    const askPassword = spec.action === "set_policy" || spec.action === "resume";
    $("delivery-confirm-ask").hidden = deliveryPassword.disabled = !askPassword;
    deliveryDialog.showModal();
    deliveryDialog.scrollTop = 0;
    $("delivery-confirm-title").focus({ preventScroll: true });
  }

  function dialogField(labelText, control, ticket) {
    const wrap = element("div", "delivery-field");
    control.id = "delivery-field-" + control.name + (ticket ? "-" + ticket : "");
    const label = element("label", "", labelText);
    label.htmlFor = control.id;
    wrap.append(label, control);
    return wrap;
  }

  function textInput(name, value, required, numeric) {
    const input = element("input", "field");
    input.name = name;
    input.type = "text";
    input.value = value || "";
    input.required = required;
    input.autocomplete = "off";
    if (numeric) {
      input.inputMode = "numeric";
      input.pattern = "[1-9][0-9]{0,11}";
    }
    return input;
  }

  function textArea(name, value, limit, required) {
    const area = element("textarea", "field");
    area.name = name;
    area.rows = 4;
    area.maxLength = limit;
    area.value = value || "";
    area.required = required;
    return area;
  }

  const fieldValue = name => $("delivery-field-" + name).value;

  // Build the dialog for one ticket command from the ticket view now on screen.
  function ticketSpec(action, ticket) {
    const number = ticket.number;
    const report = ticket.report;
    const draft = ticket.reply || ticket.draft;
    const label = actionLabel(action, ticket).replace("…", "");
    const intro = element("p");
    intro.append(element("b", "", reportName(ticket.project_id) + " · Ticket #" + number), document.createTextNode(ticket.title ? " · " + ticket.title : ""));
    const spec = { project: ticket.project_id, title: label + " · #" + number, ok: label, action, ticket: number, revision: ticket.revision,
      body: [intro], payload: () => ({}) };
    const note = text => spec.body.push(element("p", "", text));
    if (action === "execute") {
      const revision = agentItem.approved_revision;
      spec.body = decisionSpec("approve", agentItem).body;
      spec.payload = () => ({ report_revision: revision });
    } else if (action === "approve_patch") {
      spec.payload = () => ({ report_revision: report.revision, patch_sha: report.patch_sha, main: report.main });
      note((report.changed?.length || 0) + " tệp · main @ " + short(report.main) + " · bản vá " + short(report.patch_sha));
      const patch = element("pre", "agent-diff", ticket.patch || "Chưa đọc được bản vá.");
      patch.tabIndex = 0;
      patch.setAttribute("aria-label", "Bản vá sẽ được duyệt");
      spec.body.push(patch);
      note("Duyệt xong mới được tạo PR. Chưa ghi GitHub ở bước này.");
      spec.blocked = ticket.patch ? "" : "Chưa đọc được bản vá để duyệt.";
    } else if (action === "rework") {
      spec.payload = () => ({ report_revision: report.revision });
      note("Phê duyệt cũ không được giữ. Agent phân tích lại và bản mới phải duyệt lại.");
    } else if (action === "reject_patch") note("Không tạo PR cho bản vá này. Lịch sử được giữ.");
    else if (action === "create_pr") {
      spec.payload = () => ({ patch_sha: report.patch_sha });
      note("Đích: main. Bản vá đã duyệt " + short(report.patch_sha) + ". Tiêu đề và mô tả đã lọc nội dung riêng tư.");
    } else if (action === "link_pr") {
      note("Hệ thống kiểm đúng repo, base main và phạm vi bản sửa trước khi nhận.");
      spec.body.push(dialogField("Số PR", textInput("pr", "", true, true)));
      spec.payload = () => ({ pr: Number(fieldValue("pr")) });
    } else if (action === "merge" || action === "approve_head") {
      if (action === "merge") note("Gộp vào main sẽ triển khai thay đổi lên trang khách hàng đang dùng.");
      const pulls = openPulls(ticket);
      const select = element("select");
      select.name = "pull";
      for (const pull of pulls) select.append(new Option("PR #" + pull.number + " · head " + short(pull.head_sha), String(pull.number)));
      const facts = element("div");
      const chosen = () => pulls.find(pull => pull.number === Number(select.value)) || pulls[0];
      const paint = () => {
        const pull = chosen();
        const rows = [["PR", "#" + pull.number], ["Head", short(pull.head_sha)],
          ["Base main", short(pull.base_sha)], ["Ticket liên quan", pull.tickets.map(t => "#" + t.number).join(", ")]];
        if (pull.differs?.length) rows.push(["Khác bản vá đã duyệt", pull.differs.join(", ")]);
        rows.push(["Sau đó", action === "merge" ? "Squash vào main, xác minh push, Pages, smoke và phiên bản website"
          : "Kiểm CI rồi chờ quyết định merge"]);
        facts.replaceChildren(pairs(rows));
      };
      if (pulls.length > 1) {
        const field = dialogField("PR", select, number);
        spec.body.push(field);
        wrapControl(select);
        select.addEventListener("change", paint);
      }
      spec.body.push(facts);
      paint();
      spec.payload = () => {
        const pull = chosen();
        return { pr: pull.number, head_sha: pull.head_sha, base_sha: pull.base_sha,
          tickets: pull.tickets.map(t => ({ number: t.number, revision: t.revision })) };
      };
    } else if (action === "confirm_live") {
      const env = liveAsked(ticket), live = ticket.live[env], link = siteLink(ticket, env);
      spec.singleOnly = env === "master";
      if (env === "master") note("Bạn xác nhận đã kiểm tra bản master trên trang khách hàng đang dùng.");
      spec.payload = () => ({ env, release_id: live.release_id });
      note("Agent chưa xác nhận được trang " + environments[env].toLowerCase() + (live.note ? ": " + live.note : "."));
      spec.body.push(link);
      if (agentItem?.plan?.checks.length) spec.body.push(element("p", "", "Hãy tự kiểm:"), ...richLines(agentItem.plan.checks, true));
      note(env !== "master" ? "Xác nhận xong, hệ thống mở bước gộp vào master."
        : adminSource(ticket, agentItem) ? "Ticket tạo từ Admin không gửi phản hồi Telegram."
        : "Xác nhận xong, hệ thống chuyển sang bước trả lời Telegram.");
    } else if (action === "recheck" && staged(ticket.project_id)) {
      if (ticket.reason) note("Đang dừng vì: " + ticket.reason);
      note("Hệ thống làm lại bước vừa dừng. Việc đã tới GitHub thì chỉ đọc kết quả, không làm hai lần.");
    } else if (action === "recheck") note("Chỉ đọc lại GitHub và website. Không ghi gì ra ngoài.");
    else if (action === "reconcile") reconcileSpec(spec, ticket);
    else if (action === "edit_draft") {
      note("Chỉ sửa phần mô tả, giữ nguyên câu khung. Lưu nháp không gửi tin.");
      spec.body.push(dialogField("Nội dung nháp của ticket #" + number, textArea("draft", draft?.text, 400, true)));
      spec.payload = () => ({ draft_revision: draft.draft_revision ?? draft.revision, text: fieldValue("draft") });
      spec.ok = "Lưu nháp";
    } else if (action === "approve_send") {
      spec.title = "Gửi một phản hồi vào tin gốc · #" + number;
      spec.ok = "Gửi phản hồi";
      spec.body.push(pairs([["Nhóm", sourceName(ticket.source)], ["Topic", ticket.source.topic_id || "Không dùng topic cho tin gốc"],
        ["Trả lời tin", ticket.source.message_id]]),
      ticket.source.text ? element("p", "agent-note", "Tin gốc") : null, ticket.source.text ? element("p", "delivery-quote", ticket.source.text) : null,
      element("p", "agent-note", "Nội dung được duyệt (nháp r" + (draft.draft_revision ?? draft.revision) + ")"),
      element("p", "delivery-quote", draft.text), element("p", "", "Mỗi ticket chỉ có một phản hồi."));
      spec.payload = () => ({ draft_revision: draft.draft_revision ?? draft.revision, draft_sha: draft.draft_sha,
        source_sha: ticket.source.source_sha });
    } else if (action === "skip") {
      note("Ticket này sẽ không được trả lời tự động.");
      const reason = textArea("note", "", 500, true);
      spec.body.push(dialogField("Lý do", reason, number));
      spec.payload = () => ({ note: reason.value.trim() });
    } else if (action === "self_replied") {
      note("Tin gốc " + ticket.source.message_id + ". Hệ thống không gửi thêm sau khi lưu.");
      spec.body.push(dialogField("Mã tin bạn đã gửi", textInput("message", "", true, true)),
        dialogField("Ghi chú", textArea("note", "", 500, false)));
      spec.payload = () => ({ message_id: Number(fieldValue("message")), note: fieldValue("note") });
      spec.ok = "Lưu bằng chứng";
    } else if (action === "verify_source") note("Listener đọc lại tin gốc. Không gửi tin.");
    else if (action === "stop_ticket") note("Ngừng thao tác tự động cho ticket này. Lịch sử được giữ.");
    else if (action === "resume_ticket") note("Hệ thống kiểm lại phiên bản và bằng chứng trước khi làm tiếp.");
    return spec;
  }

  function reconcileSpec(spec, ticket) {
    const names = { create_ref: "Tạo nhánh", create_pr: "Tạo PR", update_ref: "Đẩy bản sửa CI", merge: "Merge", send: "Gửi phản hồi", deploy: "Triển khai" };
    const ops = ticket.ops;
    const select = element("select");
    select.name = "op";
    ops.forEach(op => select.append(new Option((names[op.kind] || op.kind) + " · " + short(op.op_key.split(":").pop()), op.op_key)));
    const chosen = () => ops.find(op => op.op_key === select.value) || ops[0];
    if (ops.length > 1) {
      const field = dialogField("Thao tác cần đối soát", select);
      spec.body.push(field);
      wrapControl(select);
    }
    const form = element("div");
    const paint = () => {
      const kind = chosen().kind;
      const nodes = [];
      if (kind === "deploy") {
        nodes.push(element("p", "", "Đối soát không chuyển ticket thành đã triển khai. Vẫn cần đủ 5 bằng chứng. "
          + "Xác nhận này được ghi vào lịch sử và giải phóng lượt merge đang giữ, nếu có."));
      } else {
        const set = element("fieldset", "delivery-radios");
        set.append(element("legend", "", "Kết quả kiểm tra"));
        for (const [value, text] of [["done", kind === "send" ? "Đã thấy phản hồi trên Telegram" : "Đã thấy kết quả trên GitHub"],
          ["not_seen", kind === "send" ? "Không thấy phản hồi" : "Không thấy kết quả"]]) {
          const label = element("label");
          const radio = element("input");
          radio.type = "radio";
          radio.name = "observed";
          radio.value = value;
          radio.required = true;
          label.append(radio, document.createTextNode(text));
          set.append(label);
        }
        nodes.push(set);
        if (kind === "send") {
          const found = textInput("message", "", false, true);
          set.addEventListener("change", event => { found.required = event.target.value === "done"; });
          nodes.push(dialogField("Mã tin tìm thấy (bắt buộc nếu đã thấy)", found));
        }
      }
      nodes.push(dialogField("Bạn đã kiểm gì", textArea("note", "", 500, true)));
      form.replaceChildren(...nodes);
    };
    select.addEventListener("change", paint);
    spec.body.push(form);
    paint();
    spec.ok = "Lưu đối soát";
    spec.payload = () => {
      const op = chosen();
      const observed = op.kind === "deploy" ? "not_seen"
        : form.querySelector('[name="observed"]:checked').value;
      const payload = { op_key: op.op_key, observed, note: fieldValue("note") };
      if (op.kind === "send") payload.message_id = observed === "done" && fieldValue("message") ? Number(fieldValue("message")) : null;
      return payload;
    };
  }

  function openTicketAction(action, number) {
    const id = deliveryTicket?.project_id;
    const currentTicket = () => selectedKey() === ticketKey(id, number) && canDecide(id)
      && deliveryTicket?.number === number ? deliveryTicket : null;
    const ticket = currentTicket();
    if (!ticket || deliveryDialog.open) return;
    const reason = deliveryLock(action, ticket);
    if (reason) {
      deliveryToast = { tone: "danger", text: reason };
      renderDelivery();
      return;
    }
    const spec = ticketSpec(action, ticket);
    spec.guard = () => {
      const current = currentTicket();
      const summary = deliveryTickets(id).find(t => t.number === number);
      if (!current) return "Không còn thấy ticket này.";
      if (current.revision !== spec.revision || summary && summary.revision !== spec.revision) return "Ticket đã đổi. Đóng hộp và xem lại.";
      return deliveryLock(action, current) || spec.blocked || "";
    };
    openDeliveryDialog(spec);
  }

  function openSwitch(key, value) {
    const id = ownerId(), policy = deliveryPolicy(id);
    const names = { enabled: "GĐ3", auto_merge: "tự merge", auto_send: "tự gửi phản hồi", ops_alert: "cảnh báo Ops" };
    // Counted by the worker: a manual approval survives turning an automatic switch off.
    const waiting = deliveryOverview()?.revocable?.[key] || 0;
    const body = staged(id) && key === "auto_send" ? [element("p", "", value
      ? "Hệ thống tự gửi khi đã xác nhận bản thật, hết lỗi và tin gốc hợp lệ."
      : "Phản hồi sẽ chờ Chủ hoặc Người duyệt gửi. Yêu cầu đã rời máy chỉ được đối soát.")]
      : staged(id) ? [element("p", "", value
      ? "Chỉ nhận ticket mới kể từ khi bật. Agent cần bạn duyệt đề xuất, rồi duyệt từng PR thử và thật."
      : "Thu hồi quyền, dừng việc đang chạy và chặn lệnh chưa phát. Yêu cầu đã gửi sẽ được đối soát.")] : value
      ? [element("p", "", "Chỉ áp dụng cho ticket nhận sau khi bật. Không chạy bù cho ticket đang có."),
        key === "enabled" ? element("p", "", "Duyệt và thực thi cho phép Agent sửa mã và tạo PR. Tự merge và tự gửi phản hồi có công tắc riêng.") : null]
      : [element("p", "", "Thu hồi ngay " + waiting + " ủy quyền đang chờ và chuyển về thủ công."),
        element("p", "", "Yêu cầu đã rời máy chỉ được đối soát. Bật lại không chạy bù.")];
    const label = staged(id) && key === "enabled" ? "giao hàng · " + reportName(id) : names[key];
    openDeliveryDialog({ project: id, title: (value ? "Bật " : "Tắt ") + label, ok: value ? "Bật" : "Tắt", action: "set_policy",
      ticket: null, revision: policy.revision, body, payload: () => ({ key, value }),
      guard: () => {
        const current = deliveryPolicy(id);
        if (id !== ownerId() || !current || current.revision !== policy.revision) return "Cấu hình đã đổi. Hãy xem lại.";
        if (shipFor(id)?.stale) return "Dữ liệu cũ: làm mới được rồi mới thao tác.";
        if (!value) return "";
        if (current.stopped) return "Đang dừng khẩn cấp.";
        return key !== "enabled" && !current.enabled ? "GĐ3 đang tắt." : "";
      } });
  }

  function openStop() {
    const id = ownerId(), policy = deliveryPolicy(id);
    const resume = Boolean(policy?.stopped);
    const title = (resume ? "Tiếp tục GĐ3" : "Dừng khẩn cấp GĐ3") + (feeds.size > 1 ? " · " + reportName(id) : "");
    openDeliveryDialog({ project: id, title, ok: resume ? "Tiếp tục" : "Dừng ngay",
      action: resume ? "resume" : "emergency_stop", ticket: null, revision: policy?.revision ?? 0, payload: () => ({}),
      body: [element("p", "", resume ? "Hệ thống đối soát thao tác dở trước khi làm tiếp. Không tự chạy lại thao tác cũ."
        : "Chặn mọi thao tác GĐ3 mới và thu hồi ủy quyền đang xếp hàng. Yêu cầu đã gửi vẫn được đọc kết quả.")],
      guard: () => id !== ownerId() ? "Dự án đã đổi. Hãy xem lại."
        : resume && shipFor(id)?.stale ? "Dữ liệu cũ: làm mới được rồi mới tiếp tục." : "" });
  }

  function acceptedText(spec, reply) {
    const kinds = { create_ref: "tạo nhánh", create_pr: "tạo PR", update_ref: "đẩy bản sửa CI", merge: "merge", send: "gửi phản hồi" };
    const outside = (reply.inflight || []).map(item => (kinds[item.kind] || item.kind) + (item.ticket ? " #" + item.ticket : ""));
    if (reply.revocation === "pending") {
      return "CHƯA xác nhận thu hồi. Yêu cầu đã hoặc có thể đã rời máy phải đối soát."
        + (outside.length ? " Đang ngoài máy: " + outside.join(", ") + "." : "");
    }
    if (outside.length) return "Đã ghi nhận. Đã rời máy, phải đối soát: " + outside.join(", ") + ".";
    if (reply.revocation === "confirmed") return "Đã thu hồi quyền. Chờ worker cập nhật trạng thái.";
    const next = {
      approve_patch: "Đã duyệt bản vá. Tiếp theo, tạo hoặc liên kết PR.",
      create_pr: "Đã yêu cầu tạo PR. Hệ thống sẽ kiểm tra CI khi GitHub trả kết quả.",
      merge: "Đã yêu cầu gộp PR. Hệ thống sẽ kiểm tra kết quả trên GitHub và theo dõi triển khai.",
      approve_external: "Đã ghi nhận. Hệ thống theo dõi lần gộp của nhóm trên GitHub.",
      approve_send: "Đã duyệt phản hồi. Hệ thống sẽ gửi vào tin gốc và lưu biên nhận.",
      confirm_live: "Đã xác nhận kiểm tra trang. Hệ thống sẽ đối chiếu bản triển khai trước khi tiếp tục.",
      execute: "Đã giao việc. Agent sẽ sửa và kiểm tra trên bản sao riêng.",
      reject_patch: "Đã từ chối bản vá. Hệ thống sẽ không tạo PR.",
      edit_draft: "Đã yêu cầu lưu nháp. Hãy xem lại nội dung trước khi gửi.",
      resume_ticket: "Đã yêu cầu tiếp tục. Hệ thống sẽ kiểm tra lại ticket trước khi làm tiếp."
    };
    return next[spec.action] || "Đã ghi nhận yêu cầu. Chờ hệ thống cập nhật trạng thái.";
  }

  async function submitDelivery(event) {
    event.preventDefault();
    const form = $("delivery-confirm-form");
    const spec = deliverySpec;
    if (!spec || deliverySending || !form.reportValidity()) return;
    const error = $("delivery-confirm-error");
    const ok = $("delivery-ok");
    const refuse = message => {
      ok.disabled = true;
      ok.textContent = spec.ok;
      deliveryPassword.value = "";
      setStatus(error, message);
      $("delivery-cancel").focus({ preventScroll: true });
      deliveryDialog.scrollTop = deliveryDialog.scrollHeight;
    };
    const steps = spec.steps || [spec], accepted = [], warnings = [];
    const pulls = new Set(), commands = [];
    for (const step of steps) {
      const blocked = step.guard?.();
      if (blocked) return refuse((spec.steps ? "#" + step.ticket + " · " : "") + blocked + " Chưa ghi nhận gì.");
      const payload = step.payload();
      if (step.action === "merge" || step.action === "approve_head") {
        if (pulls.has(payload.pr)) return refuse("PR #" + payload.pr + " trùng trong nhóm. Chỉ chọn một thẻ cho mỗi PR. Chưa ghi nhận gì.");
        pulls.add(payload.pr);
      }
      commands.push({ ...projectBody(step.project), action: step.action, ticket: step.ticket, revision: step.revision, payload });
    }
    const fields = spec.steps ? $("delivery-confirm-body").querySelectorAll(":is(button, input, textarea, select):enabled") : [];
    const sending = busy => {
      deliverySending = $("delivery-cancel").disabled = busy;
      for (const field of fields) field.disabled = busy;
    };
    const summary = () => "Đã ghi nhận " + accepted.length + "/" + steps.length + " thẻ"
      + (accepted.length === steps.length ? "." : " (" + accepted.join(", ") + ").")
      + (spec.action === "cancel" ? " Đang hủy, chờ GitHub xác nhận." : "") + (warnings.length ? " " + warnings.join(" ") : "");
    const stop = message => {
      sending(false);
      if (spec.steps) {
        message = (accepted.length ? summary() + " " : "") + "Dừng ở #" + steps[accepted.length].ticket + ". " + message;
        if (accepted.length + 1 < steps.length) message += " Các thẻ sau chưa được gửi.";
        boardAsk = boardSelection = null;
        deliveryToast = { tone: "danger", text: message };
        renderDelivery();
      }
      refuse(message);
      deliveryKey = "";
      void refreshAgentReports();
    };
    sending(true);
    ok.disabled = true;
    setStatus(error, "");
    let text;
    try {
      for (const [index, step] of steps.entries()) {
        // A previous command or a poll may have changed another ticket while this dialog was open.
        const blocked = index && step.guard?.();
        if (blocked) return stop(blocked);
        ok.textContent = spec.steps ? "Đang xác nhận " + (index + 1) + "/" + steps.length + "…" : "Đang xác nhận…";
        const typed = deliveryPassword.disabled ? undefined : deliveryPassword.value;
        const pending = step.send ? step.send(commands[index].payload) : request("/api/delivery/commands", { method: "POST",
          headers: { "Content-Type": "application/json", "X-CSRF-Token": shipFor(step.project).csrf_token },
          body: JSON.stringify({ ...commands[index], confirm_password: typed }) });
        deliveryPassword.value = "";
        const response = await pending;
        if (!response || deliverySpec !== spec) return;
        const reply = await response.json();
        if (deliverySpec !== spec) return;
        if (response.status !== 202 || !reply.accepted) {
          if (reply.error === "reauth_failed" && !deliveryPassword.disabled) {
            sending(false);
            ok.disabled = false;
            ok.textContent = spec.ok;
            deliveryPassword.setAttribute("aria-invalid", "true");
            setStatus(error, "Mật khẩu Admin không đúng. Vui lòng nhập lại.");
            deliveryPassword.focus();
            error.scrollIntoView({ block: "nearest" });
            return;
          }
          if (reply.error === "locked") return stop("Tạm khóa xác nhận. Vui lòng thử lại sau " + (reply.retry_after || 60) + " giây.");
          return stop(deliveryRefusals.get(reply.error) || "Không xác nhận được. Chưa rõ kết quả, hãy làm mới.");
        }
        text = step.accepted ? step.accepted(reply) : acceptedText(step, reply);
        accepted.push("#" + step.ticket);
        if (reply.delivery === false || reply.revocation === "pending" || reply.inflight?.length) warnings.push(text);
        // A stop must never look finished while revocation is unconfirmed.
        if (!step.send && step.action !== "emergency_stop" && reply.revocation !== "pending") {
          deliveryPending.set(ticketKey(step.project, step.ticket ?? "policy"), { project: step.project, revision: step.revision, label: step.title });
        }
      }
    } catch {
      if (deliverySpec !== spec) return;
      const step = steps[accepted.length];
      if (step?.ticket) {
        const key = ticketKey(step.project, step.ticket);
        const label = "Chưa rõ kết quả. Không tự gửi lại. Đang chờ trạng thái mới từ máy chủ.";
        if (step.report) reportPosts.set(key, { revision: step.report.revision, state: step.report.state, label });
        else deliveryPending.set(key, { project: step.project, revision: step.revision, label });
      }
      return stop("Chưa rõ kết quả. Không tự gửi lại. Đóng hộp và chờ trạng thái mới từ máy chủ.");
    }
    sending(false);
    deliveryToast = { tone: warnings.length ? "need" : "ok", text: spec.steps ? summary() : text,
      ticket: spec.ticket ? ticketKey(spec.project, spec.ticket) : null };
    boardSelection = boardUndo = boardAsk = null;
    deliveryDialog.close();
    deliveryKey = "";
    renderDelivery();
    void refreshAgentReports();
  }

  function closeDelivery() {
    deliverySpec = null;
    deliverySending = false;
    deliveryPassword.value = "";
    if (deliveryDialog.open) deliveryDialog.close();
    // Keep the three summaries for the project filter and the navigation count until logout.
    deliveryTicket = boardSelection = boardAsk = boardUndo = boardPosition = null;
    boardImpactOnly = false;
    deliveryHistory = [];
    deliveryArea = null;
    deliveryToast = "";
    renderDelivery();
  }

  function revealInDialog() {
    const node = document.activeElement;
    if (!deliveryDialog.open || node === $("delivery-confirm-title") || !deliveryDialog.contains(node)
        || !node.matches(":focus-visible")) return;
    const box = deliveryDialog.getBoundingClientRect();
    const rect = node.getBoundingClientRect();
    const gap = 12;
    const above = box.top + gap - rect.top;
    const below = rect.bottom + gap - box.bottom;
    if (above > 0) deliveryDialog.scrollTop -= above;
    else if (below > 0) deliveryDialog.scrollTop += Math.min(below, -above);
  }

  for (const [area] of deliveryAreas) {
    $("delivery-tab-" + area).addEventListener("click", () => setDeliveryArea(area, null));
  }
  $("delivery-tabs").addEventListener("keydown", event => {
    const visible = deliveryAreas.filter(([area]) => !$("delivery-tab-" + area).hidden);
    const index = visible.findIndex(a => a[0] === deliveryArea);
    const count = visible.length;
    const next = { ArrowRight: (index + 1) % count, ArrowLeft: (index + count - 1) % count, Home: 0, End: count - 1 }[event.key];
    if (next === undefined) return;
    event.preventDefault();
    setDeliveryArea(visible[next][0], null);
    $("delivery-tab-" + visible[next][0]).focus();
  });
  deliverySelect.addEventListener("change", () => setDeliveryArea(deliverySelect.value, null));
  wrapControl(deliverySelect);
  wrapControl($("board-project"));
  agentDashboard.addEventListener("pointerdown", holdDelivery, true);
  agentDashboard.addEventListener("keydown", event => {
    if (event.key === " " && event.target.closest("button")) holdDelivery();
  }, true);
  // The click follows in the same turn; releasing after it also covers a press that ends elsewhere.
  for (const type of ["pointerup", "pointercancel", "keyup", "contextmenu"]) {
    window.addEventListener(type, () => { if (deliveryHeld) setTimeout(releaseDelivery); }, true);
  }
  window.addEventListener("blur", releaseDelivery);
  // Capture phase: recorded before the control's own handler opens the dialog.
  agentDashboard.addEventListener("click", event => {
    // The click has its target: its handler may redraw at once.
    clearTimeout(deliveryHeld);
    deliveryHeld = 0;
    const control = event.target.closest("button, input");
    if (control && !deliveryDialog.contains(control)) deliveryPressed = control;
  }, true);
  $("delivery-stop").addEventListener("click", openStop);
  // The second click of a double click lands on the new view; ignore it.
  agentDashboard.addEventListener("click", event => {
    if (event.detail > 1 && event.timeStamp - deliveryRowAt < 700) {
      event.preventDefault();
      event.stopPropagation();
    }
  }, true);
  $("delivery-confirm-form").addEventListener("submit", submitDelivery);
  $("delivery-cancel").addEventListener("click", () => deliveryDialog.close());
  deliveryDialog.addEventListener("focusin", () => requestAnimationFrame(revealInDialog));
  deliveryDialog.addEventListener("input", () => requestAnimationFrame(revealInDialog));
  window.visualViewport?.addEventListener("resize", () => requestAnimationFrame(revealInDialog));
  deliveryDialog.addEventListener("keydown", event => {
    if (event.key === "Escape" && deliverySending) return event.preventDefault();
    if (event.key !== "Tab") return;
    const stops = [...deliveryDialog.querySelectorAll("input, textarea, select, button, [tabindex='0']")]
      .filter(node => !node.disabled && node.getClientRects().length && !(node.type === "radio" && !node.checked
        && deliveryDialog.querySelector('[name="' + node.name + '"]:checked')));
    if (!stops.length) return event.preventDefault();
    const at = document.activeElement;
    const first = stops[0];
    const last = stops[stops.length - 1];
    if (event.shiftKey && (at === first || at === $("delivery-confirm-title"))) {
      event.preventDefault();
      last.focus();
    } else if (!event.shiftKey && at === last) {
      event.preventDefault();
      first.focus();
    }
  });
  deliveryDialog.addEventListener("cancel", event => { if (deliverySending) event.preventDefault(); });
  deliveryDialog.addEventListener("close", () => {
    // A queued close from an earlier confirmation must not clear a newly opened one.
    if (deliveryDialog.open) return;
    deliveryPassword.value = "";
    $("delivery-confirm-body").replaceChildren();
    deliverySpec = null;
    if (!active || view !== "agents") return;
    if (boardAsk) { // not confirmed: the card goes back to where it was
      boardAsk = null;
      deliveryKey = "";
      renderDelivery();
    }
    if (deliveryOpener?.isConnected && !deliveryOpener.disabled) return deliveryOpener.focus();
    const again = deliveryOpenerKey && (document.querySelector('#agent-dashboard [data-key="' + CSS.escape(deliveryOpenerKey) + '"]')
      || $(deliveryOpenerKey));
    const target = again && !again.disabled ? again : agentDashboard.querySelector(".delivery-next h3, h2") || $("delivery-stop");
    if (target.matches("h2, h3")) target.tabIndex = -1;
    target.focus({ preventScroll: true });
  });

  function syncNavState() {
    $("people-link").setAttribute("aria-current", String(view === "people"));
    const batchView = view === "messages";
    const costView = view === "costs";
    const agentView = view === "agents";
    const secretView = view === "secrets";
    $("batch-view-link")?.setAttribute("aria-current", String(batchView));
    $("costs-view-link")?.setAttribute("aria-current", String(costView));
    $("agent-view-link")?.setAttribute("aria-current", String(agentView));
    $("overview-link").setAttribute("aria-current", String(view === "overview"));
    for (const link of document.querySelectorAll("[data-resource-link]")) {
      const target = link.dataset.resourceLink || (/^#secrets\/([a-z]+)$/.exec(link.getAttribute("href") || "")?.[1] ?? "all");
      link.setAttribute("aria-current", String(secretView && resourceTab === target));
    }
  }

  function syncTopbar() {
    const groupNode = $("topbar-group");
    const titleNode = $("topbar-title");
    if (!groupNode && !titleNode) return;
    let group = "Giám sát";
    let title = "Tin nhắn";
    if (view === "overview") { group = "Listener Admin"; title = "Tổng quan"; }
    else if (view === "costs") title = "Chi phí";
    else if (view === "agents") title = "Báo cáo Agent";
    else if (view === "people") {
      group = "Tài nguyên & Cài đặt";
      title = "Người dùng";
    }
    else if (view === "secrets") {
      group = "Tài nguyên & Cài đặt";
      title = (resourceMeta[resourceTab] || resourceMeta.all).title;
    }
    if (groupNode) setText(groupNode, group);
    if (titleNode) setText(titleNode, title);
  }

  function applyResourceTab(tab) {
    resourceTab = Object.hasOwn(resourceMeta, tab) ? tab : "all";
    if (resourceTab === "models" || resourceTab === "all") void loadPrices();
    if (secretsDashboard) secretsDashboard.dataset.resourceTab = resourceTab;
    paintReadTimes();
    const meta = resourceMeta[resourceTab] || resourceMeta.all;
    if ($("secrets-title")) setText($("secrets-title"), meta.title);
    if ($("secrets-subtitle")) setText($("secrets-subtitle"), meta.subtitle);
    syncNavState();
    syncTopbar();
  }

  function syncView() {
    const ticketAddress = /^#agent-reports(?:\/(?:(\w[\w-]{0,63})\/)?([1-9]\d{0,9}))?$/;
    if (!location.hash || location.hash === "#secrets") history.replaceState(null, "", "#overview");
    if (!isOwner() && location.hash !== "#overview" && !ticketAddress.test(location.hash)) {
      history.replaceState(null, "", "#agent-reports");
    }
    projectAnchor = /^#secrets\/projects\/([\w-]+)(\/warnings)?$/.exec(location.hash);
    const secretTabMatch = projectAnchor ? [location.hash, "projects"] : /^#secrets\/(projects|accounts|models|keys|history)$/.exec(location.hash);
    // The Codex accounts had a page of their own. Its address opens them on the page they are on now.
    const oldAccounts = secretTabMatch?.[1] === "accounts";
    const secretAnchor = oldAccounts ? [location.hash, "secret-card-codex-accounts"] : /^#(secret-card-[\w.-]+|secret-bot-state)$/.exec(location.hash);
    const modelAnchor = overviewTarget.exec(location.hash);
    const modelCard = secretAnchor && (["secret-card-codex-accounts", "secret-card-vendors"].includes(secretAnchor[1])
      || modelUnits.has(secretAnchor[1].slice("secret-card-".length)) || secretAnchor[1] === "secret-card-codex-auth" && secretsData?.codex_accounts);
    const nextResourceTab = oldAccounts || modelAnchor || modelCard
      ? "models" : secretTabMatch ? secretTabMatch[1] : "keys";
    const ticketMatch = ticketAddress.exec(location.hash);
    const messageAddress = /^#(?:messages|batches|runs|rounds?)(?:[/?]|$)|^#run-\d+$/.test(location.hash);
    const nextView = messageAddress ? "messages"
      : location.hash === "#people" && isOwner() ? "people"
      : location.hash === "#overview" ? "overview"
      : secretTabMatch || secretAnchor || modelAnchor ? "secrets"
      : location.hash === "#costs" ? "costs"
      : ticketMatch ? "agents"
      : "messages";
    if (narrowNav.matches) closeSidebarDrawer();
    if (priceDialog.open && (nextView !== view || nextResourceTab !== resourceTab)) priceDialog.close();
    if (view === "secrets" && (nextView !== view || nextResourceTab !== resourceTab)) {
      monitorRequest++;
      for (const input of secretsDashboard.querySelectorAll('input[type="password"], #vendors-code')) input.value = "";
      paintSecretHint();
      stagesPassword.value = "";
      stageAsked = null;
      if (stagesDialog.open) stagesDialog.close();
      if (mainDialog.open) mainDialog.close();
      closeModelsDialog();
    }
    if (nextView === view) {
      if (view === "messages") {
        openMessages();
      } else if (view === "costs") {
        refreshCosts();
      } else if (view === "agents") {
        openAgentAddress(ticketMatch);
      } else if (view === "secrets") {
        applyResourceTab(nextResourceTab);
        followProjectLink();
        if (secretAnchor) scrollSecretAnchor(secretAnchor[1]);
        else if (nextResourceTab === "projects" && !projectData && !projectRequest && secretsData?.csrf_token) {
          void loadProjects(false);
        }
      }
      return;
    }
    const leavingBoard = view === "agents", leavingOverview = view === "overview";
    if ($("people-dialog").open) $("people-dialog").close();
    if (leavingBoard) stopAgentReports();
    else stopTicketReads();
    view = nextView;
    if (view === "agents") stopTicketWatcher();
    else if (view === "overview" || leavingBoard || leavingOverview) void watchTickets();
    if (leavingOverview && view !== "secrets") void refreshSecrets();
    $("overview-dashboard").hidden = view !== "overview";
    if (view === "overview") {
      if (overviewScope !== activeProjectId) resetOverview();
      clearTimeout(secretsTimer);
      $("expiry-banner").hidden = true;
    }
    // Pause belongs to the screen that was visible when the button was pressed.
    paused = false;
    pausedAt = null;
    const batchView = view === "messages";
    const costView = view === "costs";
    $("people-dashboard").hidden = view !== "people";
    agentDashboard.hidden = view !== "agents";
    batchDashboard.hidden = !batchView;
    costsDashboard.hidden = !costView;
    secretsDashboard.hidden = view !== "secrets";
    $("live-status").hidden = $("pause-button").hidden = !batchView;
    if (view === "secrets") {
      applyResourceTab(nextResourceTab);
    } else {
      resourceTab = "all";
      if (secretsDashboard) secretsDashboard.dataset.resourceTab = "all";
      syncNavState();
      syncTopbar();
    }
    document.body.classList.toggle("show-batch-list", batchListOnPhone);
    if (view !== "secrets") {
      leaveModels();
      stopVendors();
      closeProject(true);
      stopSecretPolling();
      clearDevice();
      closeProfile();
      clearSecretInputs();
      if (!secretPendingId) closeSecretEditor({ restore: false });
    }
    if (batchView) {
      openMessages();
      connect();
    } else if (costView) {
      stopBatchUpdates();
      stopRunUpdates();
      refreshCosts();
    } else if (view === "agents") {
      stopRunUpdates();
      stopBatchUpdates();
      openAgentAddress(ticketMatch);
    } else if (view === "overview") {
      stopBatchUpdates();
      stopRunUpdates();
    } else if (view === "people") {
      stopBatchUpdates();
      stopRunUpdates();
      void loadPeople();
    } else {
      stopBatchUpdates();
      stopRunUpdates();
      const models = loadMicrobigModels();
      void loadPriceAgent();
      loadVendors();
      if (resourceTab === "projects" && !projectData && !projectRequest && secretsData?.csrf_token) {
        void loadProjects(false);
      }
      Promise.all([refreshSecrets(), (oldAccounts || modelCard) && models]).then(() => {
        if (secretAnchor && location.hash === secretAnchor[0]) scrollSecretAnchor(secretAnchor[1]);
        if (view === "secrets" && resourceTab === "projects" && !projectData && !projectRequest && secretsData?.csrf_token) {
          void loadProjects(false);
        }
      });
      refreshSecretHistory();
    }
    renderLive();
  }

  function scrollSecretAnchor(id) {
    const jump = id === "secret-card-codex-accounts"; // past the whole board
    if (id === "secret-card-codex-auth" && secretsData?.codex_accounts) {
      if (resourceTab !== "models") applyResourceTab("models");
      id = "secret-card-codex-accounts";
    }
    const card = $(id);
    if (!card || !secretsDashboard.contains(card)) return;
    if (id === "secret-bot-state") card.tabIndex = -1;
    const group = card.closest("details");
    if (group) group.open = true;
    card.focus({ preventScroll: true });
    card.scrollIntoView({ behavior: jump || matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth" });
  }

  function showLogin(message) {
    manualRetries.clear();
    identity = {};
    resetOverview();
    $("overview-dashboard").hidden = true;
    $("personal-button").hidden = $("people-dashboard").hidden = true;
    $("personal-button").replaceChildren();
    $("personal-button").removeAttribute("aria-label");
    $("personal-button").title = "Đổi mật khẩu";
    $("people-list").replaceChildren();
    delete $("people-list").readAt;
    delete $("people-list").projectsAt;
    if ($("people-dialog").open) $("people-dialog").close();
    session++;
    priceRequest++;
    prices = null;
    for (const id of ["prices-missing", "prices-proposals", "prices-table", "plans-summary", "costs-offers", "costs-missing"]) $(id).replaceChildren();
    costPrices = null;
    pricesAt = 0;
    $("prices-new").disabled = $("plans-add").disabled = $("prices-check").disabled = true;
    clearTimeout(priceTimer);
    priceWait = null;
    $("prices-check").removeAttribute("aria-disabled");
    if (priceDialog.open) priceDialog.close();
    active = false;
    try { sessionStorage.removeItem(monitorKey); } catch { /* Storage is optional. */ }
    costsDays = 7;
    costsStage = "all";
    costsSort = "cost";
    document.title = "Listener Admin";
    deliveryArea = ticketProject = null;
    feeds.clear();
    sourceErrors.clear();
    sourceTimes.clear();
    for (const panel of [agentProgress]) {
      delete panel.dataset.key;
      panel.replaceChildren();
    }
    agentNotes.clear();
    reportPosts.clear();
    deliveryPending.clear();
    stopTicketWatcher();
    $("nav-agent-count").hidden = $("logout").hidden = true;
    for (const field of messageControls.values()) field.value = "";
    chatNames.clear();
    fillChatOptions("");
    messageQuery = null;
    view = null;
    resourceTab = "all";
    if (secretsDashboard) secretsDashboard.dataset.resourceTab = "all";
    document.body.classList.add("is-login");
    closeSidebarDrawer();
    closeProjectSwitcher(false);
    switcherProjectRequest?.controller.abort();
    switcherProjectRequest = null;
    switcherProjectData = null;
    boardSource = null;
    seenProjects.clear();
    activeProjectId = "all";
    rebuildProjectCatalog();
    if ($("project-switcher")) $("project-switcher").hidden = true;
    if ($("project-scope-pill")) $("project-scope-pill").hidden = true;
    if ($("message-count")) {
      $("message-count").hidden = true;
      setText($("message-count"), "");
    }
    const sidebarBotState = $("sidebar-bot-state");
    if (sidebarBotState) {
      delete sidebarBotState.dataset.state;
      setText(sidebarBotState, "Bot chưa rõ");
      const pill = sidebarBotState.closest(".sidebar-bot-pill");
      if (pill) {
        delete pill.dataset.state;
        pill.removeAttribute("title");
      }
    }
    const sidebarBotDot = $("sidebar-bot-dot");
    if (sidebarBotDot) delete sidebarBotDot.dataset.state;
    stopBatchUpdates();
    stopRunUpdates();
    stopAgentReports();
    batchDashboard.hidden = true;
    costsDashboard.hidden = true;
    secretsDashboard.hidden = true;
    costsRequest?.abort();
    costsRequest = null;
    costsData = null;
    secretsRequest = null;
    secretsSnapshot = null;
    secretsData = null;
    forgetModels();
    stopVendors();
    closeProject(true);
    profileSnapshot = null;
    profileJob = null;
    clearDevice();
    closeProfile();
    profileMessage("");
    profilePlace = null;
    placeProfileTools();
    expandProfiles(true);
    $("profiles-rows").replaceChildren();
    $("secret-card-codex-accounts").hidden = true;
    showProviders();
    codexModelChange = null;
    secretHistoryRequest = null;
    openingSecretEditor = false;
    secretPendingId = null;
    secretSubmission = null;
    secretLastDoneId = null;
    secretAccepted = false;
    secretRetryId = null;
    secretPollDelay = 1000;
    stopSecretPolling();
    clearTimeout(secretsTimer);
    clearSecretInputs();
    closeSecretEditor({ force: true, restore: false });
    $("expiry-banner").hidden = true;
    $("secrets-list").replaceChildren();
    $("secrets-other-list").replaceChildren();
    $("secrets-other").open = false;
    $("secrets-other").hidden = true;
    $("secrets-overview").replaceChildren();
    resourceReads.clear();
    setStatus($("quota-status"), "");
    setText($("quota-read"), "");
    setStatus($("secrets-updated"), "");
    $("secret-history-rows").replaceChildren();
    $("secret-history-table").hidden = true;
    setStatus($("secret-history-status"), "Đang đọc lịch sử…");
    setStatus($("secret-resume"), "");
    setStatus($("secrets-status"), "Đang đọc trạng thái key…");
    $("live-status").hidden = true;
    $("pause-button").hidden = true;
    $("view-nav").hidden = true;
    $("startup-status").hidden = true;
    resetMessages();
    batchListOnPhone = true;
    for (const id of ["batch-messages", "batch-scope", "batch-receipts", "batch-kpis", "run-meta"]) $(id).replaceChildren();
    for (const node of detail.querySelectorAll(".round")) node.remove();
    $("login-view").hidden = false;
    showLoginError(message);
    $("login-form").hidden = Boolean(invitation);
    $("invitation-form").hidden = !invitation;
    setText($("login-title"), invitation ? "Đặt mật khẩu" : "Đăng nhập");
    $(invitation ? "invitation-password" : "password").focus();
  }

  function showLoginError(message, invalid = false) {
    setStatus($("login-error"), message);
    $("password").setAttribute("aria-invalid", String(invalid));
    if (invalid) $("password").focus();
  }

  async function showDashboard() {
    active = true;
    const current = ++session;
    for (const node of document.querySelectorAll("#view-nav .nav-group:last-child, #batch-view-link, #costs-view-link, .sidebar-bot-pill")) {
      node.hidden = !isOwner();
    }
    const label = isOwner() ? "Chủ" : identity.name + " · " + roleNames[identity.role];
    const account = $("personal-button");
    account.hidden = !identity.csrf_token;
    if (isOwner()) setText(account, label);
    else account.replaceChildren(element("span", "", identity.name), " · " + roleNames[identity.role]);
    account.title = label + " · Đổi mật khẩu";
    account.setAttribute("aria-label", label + " · Đổi mật khẩu");
    const saved = isOwner() && savedMonitorFilters();
    if (!isOwner()) {
      await loadProjectsForSwitcher();
      if (!active || session !== current) return;
    }
    if (isOwner() && !saved && /[?&]project=/.test(location.hash)) {
      await loadProjectsForSwitcher();
      if (!active || session !== current) return;
    }
    if (saved) {
      // Validate the saved scope before issuing the first request for amounts or runs.
      await loadProjectsForSwitcher();
      if (!active || session !== current) return;
      activeProjectId = projectById(saved.project)?.id || "all";
      costsDays = saved.days;
      costsStage = saved.stage;
      costsSort = saved.sort;
      syncCostFilters();
    }
    paused = false;
    document.body.classList.remove("is-login");
    if ($("project-switcher")) $("project-switcher").hidden = false;
    updateProjectSwitcherUI();
    $("load-more").hidden = true;
    $("login-view").hidden = true;
    $("startup-status").hidden = true;
    $("live-status").hidden = false;
    $("pause-button").hidden = false;
    $("view-nav").hidden = $("logout").hidden = false;
    if (isOwner() && !saved && !switcherProjectData && location.hash && !["#overview", "#secrets"].includes(location.hash)) {
      void loadProjectsForSwitcher();
    }
    syncView();
    if (view !== "overview") {
      refreshSecrets();
      void watchTickets();
    }
  }

  const peopleDialog = $("people-dialog");
  const personActions = { invite: "Mời người dùng", edit: "Sửa quyền", block: "Khóa tài khoản",
    remove: "Xóa tài khoản", reset: "Tạo liên kết mới", revoke: "Thu hồi liên kết", password: "Đổi mật khẩu" };
  const personStates = { active: ["Đang hoạt động", "ok"], blocked: ["Đã khóa", "danger"],
    pending: ["Chờ nhận lời mời", "need"], expired: ["Liên kết hết hạn", "idle"], revoked: ["Đã thu hồi", "idle"] };
  let personEdit = null;

  async function loadPeople() {
    const status = $("people-status");
    const list = $("people-list");
    setStatus(status, "Đang tải người dùng…");
    $("people-add").disabled = true;
    try {
      const [response, catalogue] = await Promise.all([request("/api/people"), loadProjectsForSwitcher()]);
      if (!response || view !== "people") return;
      if (!response.ok) throw readFailure(response);
      const { people } = await response.json();
      if (view !== "people") return;
      const projects = ids => ids.map(id => projectById(id)?.name || id).join(", ") || "Không";
      const rows = people.map(person => {
        const row = element("div", "person-row");
        const name = element("div", "person-name");
        name.append(element("strong", "", person.name), element("span", "agent-note", roleNames[person.role]));
        const scope = element("div", "person-scope");
        scope.append(element("span", "", projects(person.projects)), element("span", "agent-note", "Merge · " + projects(person.merge)));
        const state = element("div", "person-state");
        state.append(statusBadge(...personStates[person.state]), element("span", "agent-note",
          person.last_login ? "Đăng nhập · " + dateTime(person.last_login) : "Chưa đăng nhập"));
        const options = ["edit", "reset", ...(person.state === "pending" ? ["revoke"] : []),
          ...(person.state === "blocked" ? [] : ["block"]), "remove"];
        row.append(name, scope, state, rowActions(person.name, options.map(action => ({
          operation: action, main: action === "edit", text: personActions[action],
          disabled: action === "edit" && !catalogue?.complete, tone: action === "remove" ? "danger" : "",
          run: () => editPerson(action, person)
        })), true));
        return row;
      });
      list.replaceChildren(...rows);
      list.readAt = Date.now() / 1000;
      list.classList.remove("read-stale");
      status.removeAttribute("data-tone");
      $("people-add").disabled = !catalogue?.complete;
      if (!catalogue?.complete) readProblem(status, [["dự án", list.projectsAt, "Chưa thể mời hoặc sửa quyền."]], loadPeople);
      else {
        list.projectsAt = list.readAt;
        setStatus(status, rows.length ? "" : "Chưa có người dùng. Mời một người để chia sẻ công việc.");
      }
      for (const node of list.querySelectorAll(".person-scope")) node.classList.toggle("read-stale", !catalogue?.complete);
    } catch (error) {
      if (view !== "people") return;
      list.classList.add("read-stale");
      readProblem(status, [["danh sách người dùng", list.readAt, error.reason]], loadPeople);
    }
  }

  function editPerson(action, person) {
    const own = action === "password", editing = action === "invite" || action === "edit";
    const form = $("person-form");
    form.reset();
    form.hidden = false;
    peopleDialog.setAttribute("aria-labelledby", "person-title");
    $("person-result").hidden = true;
    personEdit = { action, person };
    const notes = {
      invite: "Gửi riêng liên kết cho người nhận. Liên kết dùng một lần trong 48 giờ.",
      edit: "Quyền mới có hiệu lực ngay. Với Nexora, quyền merge chỉ áp dụng cho staging.",
      reset: "Mọi phiên, mật khẩu và liên kết cũ sẽ hết hiệu lực. Người nhận có 48 giờ để đặt mật khẩu mới.",
      revoke: "Người nhận sẽ không thể dùng liên kết này để đặt mật khẩu.",
      block: "Mọi phiên và liên kết mời sẽ hết hiệu lực. Tạo liên kết mới để mở lại tài khoản.",
      remove: "Người này sẽ mất quyền truy cập ngay. Lịch sử ticket vẫn giữ tên.",
      password: "Sau khi đổi mật khẩu, hãy đăng nhập lại trên các thiết bị."
    };
    setText($("person-title"), personActions[action] + (person ? " · " + person.name : ""));
    setText($("person-note"), notes[action]);
    setText($("person-submit"), action === "edit" ? "Lưu thay đổi" : action === "invite" ? "Tạo liên kết" : personActions[action]);
    $("person-submit").disabled = false;
    setText($("person-old-label"), own ? "Mật khẩu hiện tại" : "Mật khẩu Admin");
    $("person-fields").hidden = $("person-name").disabled = !editing;
    $("person-passwords").hidden = $("person-new").disabled = $("person-repeat").disabled = !own;
    setStatus($("person-error"), "");
    if (editing) {
      $("person-name").value = person?.name || "";
      const role = $("person-role");
      role.value = person?.role || "viewer";
      const box = $("person-projects");
      box.replaceChildren(element("legend", "", "Dự án được giao"));
      for (const project of projectCatalog.filter(p => p.id !== "all")) {
        const line = element("div", "project-right");
        const check = (word, kind, checked) => {
          const label = element("label"), input = element("input");
          input.type = "checkbox";
          input.dataset.right = kind;
          input.value = project.id;
          input.checked = Boolean(checked);
          label.append(input, word);
          line.append(label);
          return input;
        };
        const access = check(project.name, "project", person?.projects.includes(project.id));
        const merge = check(project.release_repos ? "Merge staging" : "Merge", "merge", person?.merge.includes(project.id));
        const sync = () => {
          merge.parentElement.hidden = !project.owner_decisions || role.value !== "reviewer";
          merge.disabled = merge.parentElement.hidden || !access.checked;
          if (merge.disabled) merge.checked = false;
        };
        access.onchange = sync;
        line.syncRights = sync;
        sync();
        box.append(line);
      }
      role.onchange = () => box.querySelectorAll(".project-right").forEach(line => line.syncRights());
    }
    peopleDialog.showModal();
    $(editing ? "person-name" : "person-old").focus();
  }

  $("people-add").addEventListener("click", () => editPerson("invite"));
  $("personal-button").addEventListener("click", () => editPerson("password"));
  for (const id of ["person-done", "person-cancel"]) $(id).addEventListener("click", () => peopleDialog.close());
  peopleDialog.addEventListener("close", () => {
    personEdit = null;
    $("person-form").reset();
    $("person-url").value = "";
  });
  $("person-copy").addEventListener("click", async () => {
    const url = $("person-url");
    url.select();
    try {
      await navigator.clipboard.writeText(url.value);
      setText($("invite-copy-status"), "Đã sao chép. Hãy gửi riêng cho người nhận.");
    } catch {
      setText($("invite-copy-status"), "Đã chọn liên kết. Dùng lệnh sao chép trên thiết bị của bạn.");
    }
  });
  $("person-form").addEventListener("submit", async event => {
    event.preventDefault();
    const current = personEdit, { action, person } = current;
    const own = action === "password", error = $("person-error");
    const payload = { confirm_password: $("person-old").value };
    if (own) {
      if ($("person-new").value !== $("person-repeat").value) return setStatus(error, "Hai mật khẩu mới chưa khớp.");
      payload.password = $("person-new").value;
    } else {
      payload.action = action;
      if (person) Object.assign(payload, { id: person.id, revision: person.revision });
      if (action === "invite" || action === "edit") {
        const selected = key => Array.from(document.querySelectorAll('[data-right="' + key + '"]:checked:not(:disabled)'), node => node.value);
        Object.assign(payload, { name: $("person-name").value.trim(), role: $("person-role").value,
          projects: selected("project"), merge: selected("merge") });
        if (!payload.projects.length) return setStatus(error, "Hãy chọn ít nhất một dự án.");
      }
    }
    $("person-old").value = $("person-new").value = $("person-repeat").value = "";
    $("person-submit").disabled = true;
    setStatus(error, "Đang lưu…");
    try {
      const response = await request(own ? "/api/password" : "/api/people", {
        method: "POST", headers: { "Content-Type": "application/json", "X-CSRF-Token": identity.csrf_token },
        body: JSON.stringify(payload)
      });
      if (!response) return;
      if (!response.ok) {
        if (response.status === 409 && !own) void loadPeople();
        if (current !== personEdit) return;
        const errors = { 400: "Kiểm tra tên, dự án và độ dài mật khẩu.", 401: "Mật khẩu hiện tại không đúng.",
          409: "Tên đã có hoặc tài khoản vừa thay đổi. Đóng hộp và thử lại.", 429: "Đã thử quá nhiều lần. Hãy thử lại sau." };
        return setStatus(error, errors[response.status] || "Chưa lưu được. Kiểm tra dịch vụ trên máy chủ.");
      }
      if (own) return showLogin("Đã đổi mật khẩu. Hãy đăng nhập lại.");
      const result = await response.json();
      if (view === "people") void loadPeople();
      if (current !== personEdit) return;
      if (!result.token) return peopleDialog.close();
      $("person-form").hidden = true;
      $("person-result").hidden = false;
      peopleDialog.setAttribute("aria-labelledby", "person-link-title");
      setText($("person-expires"), result.person.name + " · Dùng một lần trước " + dateTime(result.person.expires));
      setText($("invite-copy-status"), "Gửi riêng cho người nhận. Hệ thống không gửi email.");
      $("person-url").value = location.origin + "/#invite=" + result.token;
      $("person-copy").focus();
    } catch {
      setStatus(error, "Chưa rõ kết quả. Tải lại danh sách trước khi thử lại.");
    } finally {
      $("person-submit").disabled = false;
    }
  });

  $("invitation-form").addEventListener("submit", async event => {
    event.preventDefault();
    const form = event.currentTarget, error = $("invitation-error");
    const password = $("invitation-password").value;
    if (password !== $("invitation-repeat").value) return setStatus(error, "Hai mật khẩu chưa khớp.");
    form.reset();
    $("invitation-submit").disabled = true;
    try {
      const response = await request("/api/invitation", { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ token: invitation, password }) });
      if (!response?.ok) return setStatus(error, response?.status === 400 ? "Mật khẩu cần ít nhất 12 ký tự."
        : "Liên kết không còn hiệu lực. Hãy xin Chủ một liên kết mới.");
      $("login-name").value = (await response.json()).name;
      invitation = "";
      showLogin("Đã đặt mật khẩu. Hãy đăng nhập bằng tên bên dưới.");
    } catch {
      setStatus(error, "Không kết nối được. Hãy thử lại.");
    } finally {
      $("invitation-submit").disabled = false;
    }
  });

  async function checkLogin() {
    if (invitation) return showLogin("");
    const response = await request("/api/me");
    if (!response) return;
    if (!response.ok) throw new Error();
    identity = await response.json();
    await showDashboard();
  }

  $("login-form").addEventListener("submit", async event => {
    event.preventDefault();
    const password = $("password");
    const submit = $("login-submit");
    const body = JSON.stringify({ name: $("login-name").value.trim(), password: password.value });
    password.value = "";
    submit.disabled = true;
    showLoginError("");
    try {
      const response = await request("/api/login", {
        method: "POST", headers: { "Content-Type": "application/json" }, body
      });
      if (!response) return;
      if (response.status === 401) showLoginError("Tên đăng nhập hoặc mật khẩu không đúng.", true);
      else if (response.status === 429) {
        const { retry_after: seconds } = await response.json();
        const retryAt = time(Date.now() / 1000 + seconds);
        showLoginError("Đăng nhập tạm khóa. Thử lại lúc " + retryAt + " (sau " + number(seconds) + " giây).", true);
      } else if (response.status === 204) {
        history.replaceState(null, "", "#overview");
        await checkLogin();
      }
      else throw new Error();
    } catch {
      showLoginError("Không thể đăng nhập. Vui lòng thử lại.");
    } finally {
      submit.disabled = false;
    }
  });

  $("load-more").addEventListener("click", () => {
    if (!nextBefore || appendMessages) return;
    appendMessages = true;
    $("load-more").disabled = true;
    refreshBatches({ manual: true });
  });
  $("message-new").addEventListener("click", () => {
    loadNew = true;
    refreshBatches({ cancel: true, manual: true });
  });
  $("pause-button").addEventListener("click", () => {
    paused = !paused;
    pausedAt = paused ? Date.now() / 1000 : null;
    scheduleProgressPoll();
    if (paused) stopBatchUpdates();
    else {
      batchDetailUpdated = 0;
      refreshBatches();
    }
    renderLive();
  });
  $("choose-batch").addEventListener("click", () => setMessageAddress("", true));
  $("batch-scope").addEventListener("change", event => setBatchScope(event.target.value || null));
  $("profiles-who").prepend(vendorIcon("codex"));
  $("profiles-toggle").addEventListener("click", () => expandProfiles($("profiles-body").hidden));
  $("profiles-add").addEventListener("click", event => {
    if (profileForm?.operation === "add") closeProfile(true);
    else openProfile("add", null, event.currentTarget);
  });
  $("profiles-form").addEventListener("submit", submitProfile);
  $("profiles-form").addEventListener("keydown", event => {
    if (event.key === "Escape") closeProfile(true);
  });
  $("profiles-close").addEventListener("click", () => closeProfile(true));
  $("profiles-cancel").addEventListener("click", cancelProfile);
  $("profiles-copy").addEventListener("click", () => {
    void copySecretText($("profiles-device"), $("profiles-code"), $("profiles-copy"));
  });
  $("secret-form").addEventListener("submit", submitSecret);
  $("secret-close").addEventListener("click", () => closeSecretEditor());
  $("secret-rollback").addEventListener("click", event => submitSecret(event, "rollback"));
  $("secret-value").addEventListener("input", event => {
    const size = event.currentTarget.value.length;
    if (size) setText($("secret-value-hint"), number(size) + " ký tự");
    else paintSecretHint();
  });
  $("secret-panel").addEventListener("keydown", event => {
    if (event.key === "Escape") {
      event.preventDefault();
      closeSecretEditor();
    }
  });
  $("secrets-overview").addEventListener("click", event => {
    const link = event.target.closest(".secret-tile");
    if (!link || event.button !== 0 || event.metaKey || event.ctrlKey || event.altKey || event.shiftKey) return;
    event.preventDefault();
    if (location.hash !== link.hash) history.pushState(null, "", link.hash);
    syncView();
  });
  $("logout").addEventListener("click", async () => {
    $("logout").disabled = true;
    setStatus($("logout-error"), "");
    try {
      const response = await request("/api/logout", { method: "POST" });
      if (response?.ok) {
        $("login-name").value = "";
        showLogin("Bạn đã đăng xuất.");
      }
      else if (response) throw new Error();
    } catch {
      setStatus($("logout-error"), "Chưa đăng xuất được. Thử lại.");
    } finally {
      $("logout").disabled = false;
    }
  });
  $("theme-toggle")?.addEventListener("click", () => applyTheme(currentTheme === "dark" ? "light" : "dark"));
  $("login-theme-toggle")?.addEventListener("click", () => applyTheme(currentTheme === "dark" ? "light" : "dark"));
  $("sidebar-toggle")?.addEventListener("click", () => {
    if (narrowNav.matches) {
      const open = document.body.classList.toggle("sidebar-open");
      const backdrop = $("sidebar-backdrop");
      if (backdrop) backdrop.hidden = !open;
    } else {
      sidebarCollapsed = !sidebarCollapsed;
      document.body.classList.toggle("sidebar-collapsed", sidebarCollapsed);
      writeStorage(sidebarStorageKey, sidebarCollapsed ? "collapsed" : "expanded");
    }
    syncSidebarToggleAria();
  });
  $("sidebar-backdrop")?.addEventListener("click", closeSidebarDrawer);
  narrowNav.addEventListener("change", syncSidebarState);
  $("view-nav")?.addEventListener("click", event => {
    if (narrowNav.matches && event.target.closest("a")) closeSidebarDrawer();
  });
  $("res-projects-link")?.addEventListener("click", () => {
    if (view === "secrets" && resourceTab === "projects" && !projectData && !projectRequest && secretsData?.csrf_token) {
      void loadProjects(false);
    }
  });
  $("secrets-refresh-btn")?.addEventListener("click", async () => {
    const models = resourceTab === "models" || resourceTab === "all";
    const projects = resourceTab === "projects" || (resourceTab === "all" && projectData);
    if (models) {
      void loadPrices();
      void loadMicrobigModels();
      void loadPriceAgent();
      void loadVendors();
    }
    if (resourceTab === "history" || resourceTab === "all") void refreshSecretHistory();
    const payload = await refreshSecrets();
    if (projects && view === "secrets" && !projectRequest && (payload || secretsData)?.csrf_token) {
      void loadProjects(false);
    }
  });
  $("project-switcher-btn")?.addEventListener("click", () => {
    if (isProjectSwitcherOpen()) closeProjectSwitcher(true);
    else openProjectSwitcher();
  });
  $("project-switcher-search")?.addEventListener("input", renderProjectSwitcherOptions);
  $("project-switcher-pop")?.addEventListener("keydown", event => {
    if (event.key === "Escape") {
      event.preventDefault();
      closeProjectSwitcher(true);
      return;
    }
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      const options = [...($("project-switcher-list")?.querySelectorAll("button.switcher-opt") || [])];
      if (!options.length) return;
      event.preventDefault();
      const idx = options.indexOf(document.activeElement);
      const nextIdx = event.key === "ArrowDown"
        ? (idx < 0 ? 0 : (idx + 1) % options.length)
        : (idx <= 0 ? options.length - 1 : idx - 1);
      options[nextIdx].focus();
    }
  });
  $("project-scope-clear")?.addEventListener("click", () => selectProject("all"));
  document.addEventListener("click", event => {
    if (isProjectSwitcherOpen() && !$("project-switcher")?.contains(event.target)) {
      closeProjectSwitcher(false);
    }
  });
  document.addEventListener("keydown", event => {
    if (event.key !== "Escape") return;
    if (isProjectSwitcherOpen()) {
      event.preventDefault();
      closeProjectSwitcher(true);
    } else if (document.body.classList.contains("sidebar-open")) {
      event.preventDefault();
      closeSidebarDrawer();
      $("sidebar-toggle")?.focus({ preventScroll: true });
    }
  });
  document.addEventListener("visibilitychange", () => {
    document.documentElement.classList.toggle("tab-hidden", document.hidden);
    scheduleProgressPoll();
    if (view === "agents") {
      if (document.hidden) {
        clearTimeout(agentTimer);
        agentRequest++;
        stopTicketReads();
      } else refreshAgentReports();
    }
    if (view !== "agents" && !document.hidden && !ticketWatcher) void watchTickets();
    if (document.hidden) stopSecretPolling();
    else {
      refreshSecrets();
      refreshSecretHistory();
      resumeSecretTracking(secretsData?.active_job);
    }
    if (view !== "messages") return;
    if (document.hidden) stopBatchUpdates();
    else refreshBatches();
  });
  $("costs-refresh").addEventListener("click", () => refreshCosts());
  for (const button of document.querySelectorAll("[data-cost-sort]")) {
    button.addEventListener("click", () => {
      costsSort = button.dataset.costSort;
      saveMonitorFilters();
      refreshCosts();
    });
  }
  for (const button of document.querySelectorAll("[data-cost-days]")) {
    button.addEventListener("click", () => {
      costsDays = Number(button.dataset.costDays);
      saveMonitorFilters();
      refreshCosts();
    });
  }
  for (const button of document.querySelectorAll("[data-cost-stage]")) {
    button.addEventListener("click", () => {
      costsStage = button.dataset.costStage;
      saveMonitorFilters();
      refreshCosts();
    });
  }

  window.addEventListener("hashchange", () => {
    if (active) syncView();
  });

  initTheme();
  initSidebar();
  rebuildProjectCatalog();
  checkLogin().catch(() => showLogin("Không kiểm tra được phiên. Vui lòng thử đăng nhập."));
})();
