(() => {
  "use strict";

  const $ = id => document.getElementById(id);
  const list = $("runs-list");
  const dashboard = $("dashboard");
  const batchDashboard = $("batch-dashboard");
  const costsDashboard = $("costs-dashboard");
  const secretsDashboard = $("secrets-dashboard");
  const detail = $("run-detail");
  const roundTemplate = $("run-round").cloneNode(true);
  const dialog = $("filter-dialog");
  const filterButtons = [...document.querySelectorAll("[data-filter]")];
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
      title: "Dự án & nhóm Telegram",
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
      title: "Lịch sử thay đổi",
      subtitle: "Nhật ký kiểm toán các thao tác thay key, đổi tài khoản và cập nhật cấu hình."
    }
  };
  let currentTheme = "light";
  let sidebarCollapsed = false;
  let resourceTab = "all";
  let activeProjectId = "all";
  let switcherProjectData = null;
  let switcherProjectRequest = null;
  const knownChats = new Map();
  let projectCatalog = [];
  let boardSource = null;
  const timeFormat = new Intl.DateTimeFormat("vi-VN", {
    hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23"
  });
  const dateTimeFormat = new Intl.DateTimeFormat("vi-VN", {
    day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23"
  });
  const numberFormat = new Intl.NumberFormat("vi-VN");
  const decimalFormat = new Intl.NumberFormat("vi-VN", {
    minimumFractionDigits: 1, maximumFractionDigits: 1
  });
  const badgeClasses = new Map([
    ["READY", "READY"], ["APPEND", "APPEND"], ["NEED_INFO", "NEED"],
    ["HOLD", "HOLD"], ["CHAT", "CHAT"], ["ESCALATED", "ESC"], ["SUPERSEDED", "CHAT"],
    ["CODE_REPRO", "CHAT"]
  ]);
  const actions = new Map([
    ["READY", "Tạo ticket mới, trả lời đúng tin gốc"],
    ["APPEND", "Bổ sung vào ticket hiện có"],
    ["NEED_INFO", "Hỏi thêm thông tin"],
    ["MEDIA_ONLY", "Chờ mô tả cho ảnh"],
    ["CHAT", "Bỏ qua tin nhắn"],
    ["HOLD", "Tạm giữ lượt xử lý"],
    ["ESCALATED", "Báo cho nhóm vận hành"],
    ["SUPERSEDED", "Đã thay thế"],
    ["CODE_REPRO", "Tái hiện trên code (chỉ đọc)"],
    ["MULTI", "Xử lý theo quyết định của từng nhóm tin"]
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

  const filters = { state: "", model: "", chat: "" };
  const runs = new Map();
  const rows = new Map();
  const pending = new Map();
  let pendingCount = 0;
  let active = false;
  let session = 0;
  let pageRequest = null;
  let needsSnapshot = false;
  let nextBefore = null;
  let selectedId = null;
  let detailRequest = 0;
  let filterKey = "";
  let follow = true;
  let paused = false;
  let stream = null;
  let streamTimer;
  let sessionCheck = null;
  let connected = false;
  let everConnected = false;
  let lastUpdate = null;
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
  let costsRequest = null;
  let costsData = null;
  let gd2PollTimer = null;
  const gd2ActiveStatuses = new Set(["queued", "running", "publishing"]);
  const gd2StatusLabels = new Map([
    ["queued", "Chờ GĐ2 nhận"],
    ["running", "Đang chạy QA"],
    ["publishing", "Đang đăng GitHub"],
    ["published", "Đã đăng GitHub"],
    ["done", "Hoàn tất"],
    ["failed", "Lỗi GĐ2"],
  ]);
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

  function setText(node, value) {
    if (node.textContent !== value) node.textContent = value;
  }

  function time(seconds) {
    return Number.isFinite(seconds) ? timeFormat.format(seconds * 1000) : "—";
  }

  const clockFormat = new Intl.DateTimeFormat("vi-VN", { hour: "2-digit", minute: "2-digit", hourCycle: "h23" });
  const clock = seconds => Number.isFinite(seconds) ? clockFormat.format(seconds * 1000) : "—";

  function number(value) {
    return Number.isFinite(value) ? numberFormat.format(value) : "—";
  }

  function duration(ms) {
    return Number.isFinite(ms) ? decimalFormat.format(ms / 1000) + " s" : "";
  }

  function dateTime(seconds) {
    return Number.isFinite(seconds) ? dateTimeFormat.format(seconds * 1000) : "—";
  }

  function formatUsd(amount, mode = null) {
    if (amount == null || !Number.isFinite(amount)) return mode === "unknown" ? "Chưa rõ giá" : "";
    if (mode === "local") return "$0 (local)";
    if (amount === 0) return "$0";
    if (amount < 0.0001) return "<$0.0001";
    if (amount < 1) return "$" + amount.toFixed(4);
    return "$" + amount.toFixed(2);
  }

  function formatCostShort(est) {
    if (!est || typeof est !== "object") return "";
    if (est.billing_mode === "zero") return "$0";
    if (est.billing_mode === "local") return "$0 (local)";
    if (est.cost_usd == null) return "";
    const base = "~" + formatUsd(est.cost_usd, est.billing_mode);
    if (est.billing_mode === "oauth_equivalent") return base + " (quy đổi API)";
    return base;
  }

  function formatCompactTokens(value) {
    if (!Number.isFinite(value)) return "0";
    if (value >= 1_000_000) return (value / 1_000_000).toFixed(2) + "M";
    if (value >= 10_000) return (value / 1_000).toFixed(1) + "K";
    return numberFormat.format(value);
  }

  function join(...parts) {
    return parts.filter(value => value !== "" && value != null).join(" · ");
  }

  function badge(run) {
    const color = run.in_progress ? "RUN" : badgeClasses.get(run.final_state);
    return element("span", color ? "badge " + color : "badge",
      run.in_progress ? "ĐANG CHẠY" : run.final_state || "—");
  }

  function chatLabel(run) {
    return run.chat_label || (run.chat_id == null ? "Chat —" : "Chat " + run.chat_id);
  }

  const batchCode = batch => /^[a-f0-9]{32}$/i.test(batch.batch_id) ? batch.batch_id.slice(0, 8) : batch.batch_id;
  const batchLabel = batch => "Batch #" + batchCode(batch);
  const batchState = batch => batchStates.get(batch.status) || "Trạng thái chưa rõ";
  const batchIsOpen = batch => ["collecting", "queued", "processing"].includes(batch.status);

  function formatTime(node, seconds) {
    setText(node, time(seconds));
    if (Number.isFinite(seconds)) node.dateTime = new Date(seconds * 1000).toISOString();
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

  function rememberChat(chatId, label) {
    if (chatId == null) return;
    const id = Number(chatId);
    if (!Number.isFinite(id)) return;
    const next = label || ("Chat " + id);
    const prev = knownChats.get(id);
    if (!prev || (prev === "Chat " + id && label)) {
      knownChats.set(id, next);
      if (!switcherProjectData) rebuildProjectCatalog();
    }
  }

  function activeProject() {
    return projectCatalog.find(item => item.id === activeProjectId) || projectCatalog[0] || null;
  }

  // The server names the project of every run, batch and cost. What has none belongs to the main Listener.
  const mainProject = "Dự án hiện tại";
  const seenProjects = new Map();

  function rememberProject(row) {
    if (row.project == null || seenProjects.has(String(row.project))) return;
    seenProjects.set(String(row.project), row.project_name);
    if (!switcherProjectData) rebuildProjectCatalog();
  }

  function matchesProject(row) {
    if (activeProjectId === "all") return true;
    if (activeProjectId.startsWith("chat:")) return "chat:" + row.chat_id === activeProjectId;
    return String(row.project ?? "legacy") === activeProjectId;
  }

  const projectName = row => row.project_name || (seenProjects.size || switcherProjectData ? mainProject : "");

  /** The chosen project as the server knows it. Before the list of projects is loaded only a chat can be chosen. */
  function projectQuery(query) {
    if (activeProjectId.startsWith("chat:")) query.set("chat", activeProjectId.slice(5));
    else if (activeProjectId !== "all") query.set("project", activeProjectId);
    return query;
  }

  const missingNote = data => data?.missing?.length ? "Chưa đọc được dữ liệu của " + data.missing.join(", ") + "." : "";

  // Each project counts its runs from 1. The address keeps the whole number, the page shows the short one.
  const runNumber = id => "#" + id % 1_000_000_000;

  function rebuildProjectCatalog() {
    const next = [{
      id: "all",
      name: "Tất cả dự án",
      sub: "Tất cả nhóm đang theo dõi",
      groups: null,
      groupSet: null,
      excludeGroups: null,
      badge: "",
      tone: "",
      searchText: normalizeSearch("Tất cả dự án all")
    }];
    if (switcherProjectData) {
      const data = switcherProjectData;
      const namedGroups = new Set((data.projects || []).flatMap(item => (item.groups || []).map(Number).filter(Number.isFinite)));
      const legacyGroups = (data.legacy_groups || []).map(Number).filter(Number.isFinite);
      next.push({
        id: "legacy",
        name: boardSource?.main || mainProject,
        repo: data.legacy_repo || "",
        sub: join(data.legacy_repo || "Luồng mặc định",
          data.wildcard ? "Tất cả nhóm còn lại" : number(legacyGroups.length) + " nhóm"),
        groups: data.wildcard ? null : legacyGroups,
        groupSet: data.wildcard ? null : new Set(legacyGroups),
        excludeGroups: data.wildcard ? namedGroups : null,
        badge: data.live_allowed ? "Đang chạy" : "Chạy thử",
        tone: "ok",
        searchText: normalizeSearch([mainProject, boardSource?.main, data.legacy_repo, ...legacyGroups.map(String)].join(" "))
      });
      for (const item of data.projects || []) {
        const groups = (item.groups || []).map(Number).filter(Number.isFinite);
        const titles = (item.groups || []).map(id => item.titles?.[id]).filter(Boolean);
        const shadow = item.mode === "shadow";
        const state = item.mode === "paused" ? "Tạm dừng" : !item.running ? "Cần kiểm tra"
          : shadow ? "Thử nghiệm" : "Ghi ticket thật";
        next.push({
          id: String(item.id),
          name: item.name,
          repo: item.repo || "",
          mode: item.mode,
          sub: join(item.repo, groups.length ? number(groups.length) + " nhóm" : "Chưa gán nhóm"),
          groups,
          groupSet: new Set(groups),
          excludeGroups: null,
          badge: state,
          tone: !item.running ? "warn" : shadow ? "shadow" : "ok",
          searchText: normalizeSearch([item.name, item.repo, state, ...titles, ...groups.map(String)].join(" "))
        });
      }
    } else if ((seenProjects.size || boardSource) && !activeProjectId.startsWith("chat:")) {
      // The rows on the page already say which projects there are, also while the bot is not running.
      for (const [id, name] of [["legacy", boardSource?.main || mainProject], ...seenProjects]) {
        next.push({ id, name, sub: "", groups: null, groupSet: null, excludeGroups: null, badge: "", tone: "",
          searchText: normalizeSearch(name) });
      }
    } else {
      for (const [cid, label] of knownChats) {
        next.push({
          id: "chat:" + cid,
          name: label,
          sub: "Chat " + cid,
          groups: [cid],
          groupSet: new Set([cid]),
          excludeGroups: null,
          badge: "",
          tone: "",
          searchText: normalizeSearch(label + " " + cid)
        });
      }
    }
    projectCatalog = next;
    const before = activeProjectId;
    if (activeProjectId.startsWith("chat:") && switcherProjectData) {
      const cid = Number(activeProjectId.slice(5));
      const matched = projectCatalog.find(item => item.id !== "all" && item.id !== "legacy" && item.groupSet?.has(cid))
        || projectCatalog.find(item => item.id === "legacy" && (item.excludeGroups ? !item.excludeGroups.has(cid) : item.groupSet?.has(cid)));
      activeProjectId = matched ? matched.id : "all";
    } else if (activeProjectId !== "all" && !projectCatalog.some(item => item.id === activeProjectId)) {
      activeProjectId = "all";
    }
    if (view === "costs" && before !== activeProjectId) refreshCosts();
    updateProjectSwitcherUI();
    if (isProjectSwitcherOpen()) renderProjectSwitcherOptions();
  }

  function setSwitcherProjectData(data) {
    switcherProjectData = data;
    rebuildProjectCatalog();
    if (view === "batches") applyProjectFilterToBatches(false);
    else if (view === "runs") renderList();
    else if (view === "agents") {
      renderAgentScope();
      renderDelivery();
      paintTicketCount();
    }
  }

  function updateProjectSwitcherUI() {
    const proj = activeProject() || { id: "all", name: "Tất cả dự án", sub: "Tất cả nhóm đang theo dõi" };
    const label = $("project-switcher-label");
    if (label) setText(label, proj.name);
    const sub = $("project-switcher-sub");
    if (sub) setText(sub, proj.sub || "Tất cả nhóm đang theo dõi");
    const pill = $("project-scope-pill");
    if (pill) pill.hidden = !active || proj.id === "all";
    const pillName = $("project-scope-name");
    if (pillName) setText(pillName, proj.id === "all" ? "" : proj.name);
    const picker = $("board-project");
    const choices = projectCatalog.map(item => [item.id, item.id === "all" ? "Tất cả" : item.name]);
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
      btn.title = join(item.name, item.sub, item.badge);
      btn.append(element("span", "switcher-opt-name", item.name));
      const detailText = item.id === "all" ? "" : (item.badge || item.sub);
      if (detailText) btn.append(element("small", "switcher-opt-sub", detailText));
      btn.addEventListener("click", () => {
        selectProject(item.id);
        closeProjectSwitcher(true);
        if (narrowNav.matches && (view === "batches" || view === "runs")) closeSidebarDrawer();
      });
      return btn;
    });
    if (!nodes.length) {
      nodes.push(element("p", "switcher-empty batch-note", "Không tìm thấy dự án phù hợp."));
    }
    if (switcherProjectRequest && !switcherProjectData) {
      nodes.push(element("p", "switcher-empty batch-note", "Đang tải danh sách dự án…"));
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
    if (!switcherProjectData && !projectData && !projectRequest && !switcherProjectRequest) {
      if (secretsData?.csrf_token) {
        void loadProjectsForSwitcher();
      } else if (secretsRequest) {
        secretsRequest.then(() => {
          if (isProjectSwitcherOpen() && !switcherProjectData && !projectData
              && !projectRequest && !switcherProjectRequest && secretsData?.csrf_token) {
            void loadProjectsForSwitcher();
          }
        });
      }
    }
  }

  function closeProjectSwitcher(restoreFocus = false) {
    const pop = $("project-switcher-pop");
    const btn = $("project-switcher-btn");
    if (!pop || pop.hidden) return;
    pop.hidden = true;
    btn?.setAttribute("aria-expanded", "false");
    if (restoreFocus) btn?.focus({ preventScroll: true });
  }

  async function loadProjectsForSwitcher() {
    if (switcherProjectData || projectData || projectRequest || switcherProjectRequest || !secretsData?.csrf_token) {
      return null;
    }
    const currentSession = session;
    const controller = new AbortController();
    switcherProjectRequest = controller;
    if (isProjectSwitcherOpen()) renderProjectSwitcherOptions();
    try {
      const response = await request("/api/secrets/projects/list", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": secretsData.csrf_token },
        body: "{}",
        signal: AbortSignal.any([controller.signal, AbortSignal.timeout(15000)])
      });
      if (!response || currentSession !== session || switcherProjectRequest !== controller) return null;
      if (!response.ok) return null;
      const data = await response.json();
      if (currentSession !== session || switcherProjectRequest !== controller) return null;
      setSwitcherProjectData(data);
      return data;
    } catch {
      return null;
    } finally {
      if (switcherProjectRequest === controller) {
        switcherProjectRequest = null;
        if (isProjectSwitcherOpen()) renderProjectSwitcherOptions();
      }
    }
  }

  function selectProject(id, { reload = true } = {}) {
    activeProjectId = projectCatalog.some(item => item.id === id) ? id : "all";
    updateProjectSwitcherUI();
    if (isProjectSwitcherOpen()) renderProjectSwitcherOptions();
    if (!reload) return;
    if (view === "batches") applyProjectFilterToBatches(true);
    else if (view === "runs") changeFilters();
    else if (view === "costs") refreshCosts();
    else if (view === "agents") changeBoardProject();
  }

  function monitorProject(id) {
    selectProject(id, { reload: false });
    if (location.hash !== "#batches") location.hash = "#batches";
    else syncView();
  }

  function visibleBatchesList() {
    return [...batches.values()].filter(matchesProject);
  }

  function clearSelectedBatch() {
    batchId = null;
    messageId = null;
    batchData = null;
    batchDetailUpdated = 0;
    batchRoundCache.clear();
    $("batch-rounds").replaceChildren();
    $("batch-content").hidden = true;
    setStatus($("batch-detail-status"), "");
  }

  function applyProjectFilterToBatches(triggerFetch = false) {
    const visible = visibleBatchesList();
    if (!visible.length) {
      clearSelectedBatch();
      renderBatches();
    } else if (batchId === null || !visible.some(b => b.batch_id === batchId)) {
      selectBatch(visible[0].batch_id);
      if (triggerFetch) refreshBatches({ cancel: true, manual: true });
    } else {
      renderBatches();
    }
    setStatus($("batches-status"), visible.length ? ""
      : batches.size && activeProjectId !== "all" ? "Không có batch nào thuộc dự án đang chọn."
      : "Chưa có batch nào được ghi lại.");
    $("batch-empty").hidden = Boolean(visible.length || batchId !== null);
  }

  // What a batch came to, the thing that needs a look first.
  function batchOutcome(batch) {
    const results = batch.results || {}, tickets = (batch.tickets || []).map(ticket => "#" + ticket).join(", ");
    if (batchIsOpen(batch)) return [batchState(batch), "run"];
    if (batch.status === "interrupted") return [batchState(batch), "danger"];
    if (results.error) return [messageDecisions.get("error"), "danger"];
    for (const key of ["needs_human", "pending_review"]) if (results[key]) return [messageDecisions.get(key), "need"];
    if (tickets) return [(results.issue ? "Đã tạo " : "Đã ghi vào ") + tickets, "ok"];
    const kinds = Object.keys(results);
    if (kinds.length && kinds.every(key => ["chat", "noise", "duplicate"].includes(key))) return ["Bỏ qua", "idle"];
    return [kinds.length === 1 ? messageDecisions.get(kinds[0]) ?? kinds[0] : batchState(batch), "idle"];
  }

  const batchNeedsLook = batch => ["danger", "need"].includes(batchOutcome(batch)[1]);
  let batchFilter = "";

  function listedBatches(visible) {
    const words = normalizeSearch($("batch-search").value).split(/\s+/).filter(Boolean);
    return visible.filter(batch => {
      if (batchFilter === "look" && !batchNeedsLook(batch) || batchFilter === "ticket" && !batch.tickets?.length) return false;
      if (!words.length) return true;
      const text = normalizeSearch([projectName(batch), chatLabel(batch), batch.sender, batch.preview, batch.batch_id, batchOutcome(batch)[0],
        ...(batch.tickets || []).map(ticket => "#" + ticket)].join(" "));
      return words.every(word => text.includes(word));
    });
  }

  /** "Hôm nay", "Hôm qua" or the date. */
  function dayName(seconds) {
    const day = new Date(seconds * 1000), today = new Date();
    if (Number.isNaN(day.getTime())) return "Chưa rõ ngày";
    const ago = Math.round((new Date(today).setHours(0, 0, 0, 0) - day.setHours(0, 0, 0, 0)) / 86400000);
    return ago === 0 ? "Hôm nay" : ago === 1 ? "Hôm qua" : day.toLocaleDateString("vi-VN", { day: "2-digit", month: "2-digit", year: "numeric" });
  }

  function renderBatches() {
    const visible = visibleBatchesList();
    const listed = listedBatches(visible), look = visible.filter(batchNeedsLook).length;
    $("batch-tools").hidden = !batches.size;
    for (const chip of document.querySelectorAll("[data-batch-filter]")) {
      chip.setAttribute("aria-pressed", String(chip.dataset.batchFilter === batchFilter));
      if (chip.dataset.batchFilter === "look") setText(chip, "Cần xem" + (look ? " (" + number(look) + ")" : ""));
    }
    setStatus($("batches-none"), !visible.length || listed.length ? ""
      : batchFilter === "look" && !$("batch-search").value.trim() ? "Không có batch nào cần xem." : "Không có batch nào khớp.");
    const entries = [];
    let group = null;
    for (const batch of listed) {
      const name = batchIsOpen(batch) ? "Đang xử lý" : dayName(batch.started_at);
      if (name !== group) entries.push({ group: name });
      group = name;
      entries.push(batch);
    }
    const navBatchCount = $("nav-batch-count");
    if (navBatchCount) {
      navBatchCount.hidden = !visible.length;
      setText(navBatchCount, visible.length ? number(visible.length) : "");
    }
    reconcileRows($("batches-list"), entries, batch => batch.group ? "group:" + batch.group : batch.batch_id, (row, batch, id) => {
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
        button.addEventListener("click", () => selectBatch(id, true));
        row.append(button);
      }
      const button = row.firstChild;
      const [head, preview, foot] = button.children;
      const [tag, count, projTag] = foot.children;
      const [outcome, tone] = batchOutcome(batch);
      const projName = projectName(batch);
      button.setAttribute("aria-current", String(id === batchId));
      button.title = "Batch #" + id;
      setText(head.firstChild, chatLabel(batch));
      projTag.hidden = !projName;
      setText(projTag, projName || "");
      setText(head.lastChild, clock(batch.started_at));
      if (Number.isFinite(batch.started_at)) head.lastChild.dateTime = new Date(batch.started_at * 1000).toISOString();
      setText(preview, batch.preview ? join(batch.sender, batch.preview) : "Không có văn bản");
      setText(tag, outcome);
      tag.dataset.tone = tone;
      setText(count, number(batch.message_count) + " tin");
    });
  }

  $("batch-search").addEventListener("input", renderBatches);
  for (const chip of document.querySelectorAll("[data-batch-filter]")) {
    chip.addEventListener("click", () => {
      batchFilter = chip.dataset.batchFilter;
      renderBatches();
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

  function renderBatchDetail() {
    const { batch, messages } = batchData;
    const title = batchLabel(batch);
    setText($("batch-crumb"), "Theo dõi batch / " + chatLabel(batch));
    setText($("batch-title"), title);
    $("batch-title").title = "Batch #" + batch.batch_id;
    setText($("batch-badge"), batchState(batch));
    $("batch-badge").dataset.state = batch.status;
    const costSum = batchData.cost_summary;
    const batchCostText = costSum && costSum.runs_count
      ? join(
          formatCostShort(costSum),
          costSum.tokens_in || costSum.tokens_out
            ? formatCompactTokens(costSum.tokens_in) + " → " + formatCompactTokens(costSum.tokens_out) + " tok"
            : ""
        )
      : "";
    setText($("batch-meta"), join(chatLabel(batch), "Bắt đầu " + time(batch.started_at), number(batch.message_count) + " tin", batchCostText));
    setText($("batch-messages-title"), "Tin trong batch (" + number(messages.length) + ")");
    reconcileRows($("batch-messages"), messages, message => String(message.message_id), (row, message, id) => {
      if (!row.firstChild) {
        const button = element("button", "batch-message-grid batch-message");
        button.type = "button";
        button.setAttribute("aria-controls", "batch-trace");
        const body = element("span", "batch-message-body");
        body.append(element("strong"), element("span", "message-text"));
        const status = element("span", "batch-message-state");
        status.append(element("span"), element("span", "batch-note", "Xem chi tiết ↓"));
        button.append(element("time"), body, status);
        button.addEventListener("click", () => setBatchScope(id, true));
        row.append(button);
      }
      const [when, body, status] = row.firstChild.children;
      formatTime(when, message.received_at);
      setText(body.firstChild, join(message.sender_name || "Không rõ người gửi", "#" + id));
      setText(body.lastChild, message.text || "Không có văn bản");
      setText(status.firstChild, messageState(message, batch));
    });
    const picker = $("batch-scope");
    const choices = [
      ["", "Toàn batch #" + batchCode(batch)],
      ...messages.map(message => [String(message.message_id), join("Tin #" + message.message_id, message.sender_name)])
    ];
    reconcileRows(picker, choices, ([id]) => id, (option, [, label], id) => {
      option.value = id;
      setText(option, label);
    }, "option");
    $("batch-content").hidden = false;
    renderBatchKpis(costSum);
    renderBatchTrace();
  }

  function renderBatchKpis(costSum) {
    const host = $("batch-kpis");
    if (!host) return;
    if (!costSum || !costSum.runs_count && !costSum.gd2_tickets?.length && !costSum.gd3_tickets?.length) {
      host.hidden = true;
      host.replaceChildren();
      return;
    }
    const gd2Tickets = Array.isArray(costSum.gd2_tickets) ? costSum.gd2_tickets : [];
    const gd3Tickets = Array.isArray(costSum.gd3_tickets) ? costSum.gd3_tickets : [];
    const agentTickets = [...new Set([...gd2Tickets, ...gd3Tickets])];
    const totalTokens = (costSum.total_tokens_in || 0) + (costSum.total_tokens_out || 0);
    const cards = [
      {
        label: "Tổng chi phí batch",
        value: formatUsd(costSum.total_cost_usd, costSum.billing_mode) || "$0",
        sub: join(costSum.billing_label, agentTickets.length
          ? ["GĐ1", gd2Tickets.length && "GĐ2", gd3Tickets.length && "GĐ3"].filter(Boolean).join(" + ") + " (" + agentTickets.join(", ") + ")"
          : "Chỉ GĐ1"),
      },
      {
        label: "GĐ1 · Phân loại",
        value: formatUsd(costSum.gd1_cost_usd) || "$0",
        sub: join(
          costSum.gd1_runs ? number(costSum.gd1_runs) + " lượt AI" : "0 token (code lọc)",
          costSum.gd1_tokens_in || costSum.gd1_tokens_out
            ? formatCompactTokens(costSum.gd1_tokens_in) + " → " + formatCompactTokens(costSum.gd1_tokens_out) + " tok"
            : ""
        ),
      },
      {
        label: "GĐ2 · Tái hiện QA",
        value: gd2Tickets.length ? (formatUsd(costSum.gd2_cost_usd) || "$0") : "—",
        sub: gd2Tickets.length
          ? join(
              "Ticket " + gd2Tickets.join(", "),
              costSum.gd2_tokens_in || costSum.gd2_tokens_out
                ? formatCompactTokens(costSum.gd2_tokens_in) + " → " + formatCompactTokens(costSum.gd2_tokens_out) + " tok"
                : "Chưa ghi token"
            )
          : "Không phát sinh GĐ2",
      },
      ...(gd3Tickets.length ? [{
        label: "GĐ3 · Sửa mã & kiểm tra",
        value: formatUsd(costSum.gd3_cost_usd) || "$0",
        sub: join("Ticket " + gd3Tickets.join(", "),
          formatCompactTokens(costSum.gd3_tokens_in) + " → " + formatCompactTokens(costSum.gd3_tokens_out) + " tok"),
      }] : []),
      {
        label: "Tổng token & Cache",
        value: formatCompactTokens(totalTokens),
        sub: totalTokens
          ? "In " + formatCompactTokens(costSum.total_tokens_in || 0)
            + " · Cache " + decimalFormat.format(costSum.cache_hit_rate || 0) + "%"
            + " · Out " + formatCompactTokens(costSum.total_tokens_out || 0)
          : "0 token",
      },
    ];
    host.replaceChildren(...cards.map(k => {
      const card = element("article", "cost-kpi");
      card.append(
        element("span", "cost-kpi-label", k.label),
        element("strong", "cost-kpi-value", k.value),
        element("small", "batch-note", k.sub)
      );
      return card;
    }));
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
    const available = records.some(record => record?.result);
    const loading = records.some(record => !record || record.result === undefined);
    const unresolved = scoped.filter(message => !message.run_ids.length).length;
    const incomplete = records.some(record => record?.result && (!record.result.run.final_state || record.result.run.in_progress));
    return join(
      batch.status === "interrupted" ? "Batch đã bị gián đoạn. Nhật ký của các tin có thể gồm lượt xử lý lại sau đó." : "",
      loading && !failed ? "Đang tải nhật ký lượt…" : "",
      failed ? (available ? "Không tải được một phần nhật ký lượt." : "Không tải được nhật ký lượt. Đang thử lại.") : "",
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
    const title = selected ? "tin #" + selected.message_id : "batch #" + batchCode(batch);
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
    renderBatchRounds(recorded);
  }

  function renderBatchRounds(recorded) {
    // Filter out redundant 0-token `extract` shell rounds when a sibling `assistant_live` round ran for the same turn.
    const visible = recorded.filter(({ round }) => {
      const r = round.result.run;
      if (r.phase === "extract" && !r.model && !r.model_calls) {
        const hasLiveSibling = recorded.some(other => {
          const o = other.round.result.run;
          return o.run_id !== r.run_id
            && (o.phase === "assistant_live" || o.phase === "assistant_decide")
            && Math.abs((o.created_at || 0) - (r.created_at || 0)) <= 5;
        });
        if (hasLiveSibling) return false;
      }
      return true;
    });
    const finalId = visible.length ? visible.at(-1).id : null;
    const hasMultiple = visible.length > 1;
    // Show the final decisive round first, followed by collapsible intermediate steps if any.
    const ordered = hasMultiple ? [visible.at(-1), ...visible.slice(0, -1)] : visible;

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
      const metaText = join(time(run.created_at), run.activity_label, number(run.message_count) + " tin",
        run.model || run.provider, number(run.model_calls) + " lần gọi", duration(run.latency_ms),
        formatCostShort(run.cost_estimate));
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
        link.href = "#run-" + id;
        linkWrap.append("Bước kiểm tra sơ bộ trước khi gộp hồ sơ · ", link);
        box.append(summary, linkWrap, entry);
        wrapper.replaceChildren(box);
      } else {
        const heading = element("h4", "batch-run-title");
        const link = element("a", "", roleLabel);
        link.href = "#run-" + id;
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
      batchId = id;
      messageId = null;
      batchData = null;
      batchDetailUpdated = 0;
      batchRoundCache.clear();
      $("batch-rounds").replaceChildren();
      $("batch-content").hidden = true;
      $("batch-empty").hidden = true;
      setStatus($("batch-detail-status"), "Đang tải batch…");
      $("batch-detail").scrollTop = 0;
      renderBatches();
    }
    if (explicit) {
      if (phone.matches) window.scrollTo(0, 0);
      if (batchData) $("batch-title").focus({ preventScroll: true });
      else $("batch-detail-status").focus({ preventScroll: true });
      refreshBatches({ cancel: true, manual: true });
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
    const payload = await fetchBatchJson("/api/batches", signal);
    if (signal.aborted) return;
    if (!payload) throw new Error();
    // A project that is busy for a moment keeps what the page already shows of it.
    const kept = [...batches.values()].filter(batch => payload.missing?.includes(batch.project_name));
    batches.clear();
    for (const batch of [...payload.batches, ...kept].sort((a, b) =>
      batchIsOpen(b) - batchIsOpen(a) || b.started_at - a.started_at)) {
      batches.set(batch.batch_id, batch);
      rememberProject(batch);
      rememberChat(batch.chat_id, batch.chat_label);
    }
    const visible = visibleBatchesList();
    if (!visible.length) {
      clearSelectedBatch();
      renderBatches();
    } else if (batchId === null || !visible.some(batch => batch.batch_id === batchId)) {
      selectBatch(visible[0].batch_id);
    } else {
      renderBatches();
    }
    setStatus($("batches-status"), missingNote(payload) || (visible.length ? ""
      : batches.size && activeProjectId !== "all" ? "Không có batch nào thuộc dự án đang chọn."
      : "Chưa có batch nào được ghi lại."));
    $("batch-empty").hidden = Boolean(visible.length || batchId !== null);
  }

  async function updateBatchDetail(signal) {
    const id = batchId;
    if (id === null) return;
    const summary = batches.get(id);
    // A closed batch may receive run links or message outcomes after its collector work ends.
    const recentlyRead = Date.now() - batchDetailUpdated < savedTraceRefreshDelay;
    if (recentlyRead && batchData && !batchIsOpen(batchData.batch) && (!summary || (
      summary.status === batchData.batch.status && summary.message_count === batchData.batch.message_count
      && chatLabel(summary) === chatLabel(batchData.batch)
    ))) {
      setStatus($("batch-detail-status"), "");
      return;
    }
    const payload = await fetchBatchJson("/api/batches/" + encodeURIComponent(id), signal);
    if (signal.aborted || id !== batchId) return;
    if (!payload) {
      batchData = null;
      $("batch-content").hidden = true;
      setStatus($("batch-detail-status"), "Không tìm thấy batch này.");
      return;
    }
    const wasLoading = document.activeElement === $("batch-detail-status");
    batchData = payload;
    batchDetailUpdated = Date.now();
    setStatus($("batch-detail-status"), "");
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
        const result = await fetchBatchJson("/api/rounds/" + id, signal);
        if (signal.aborted) return;
        if (result && result.run.run_id !== id) throw new Error();
        const previous = batchRoundCache.get(id);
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
    return active && view === "batches" && !paused && !document.hidden;
  }

  async function refreshBatches({ cancel = false, manual = false } = {}) {
    clearTimeout(batchTimer);
    if (!active || view !== "batches" || document.hidden || (paused && !manual)) return;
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
      if (!manual) await updateBatchList(signal);
      if (signal.aborted) return;
      if (!manual || !batchData) await updateBatchDetail(signal);
      if (signal.aborted) return;
      if (!manual) {
        batchConnected = true;
        batchUnavailable = false;
        batchLastUpdate = Date.now() / 1000;
      }
      renderLive();
      if (batchData && !(phone.matches && batchListOnPhone)) await updateBatchRounds(signal);
    } catch {
      if (signal.aborted) return;
      batchConnected = false;
      batchUnavailable = true;
      $("batch-empty").hidden = true;
      if (!batches.size) setStatus($("batches-status"), "Không tải được danh sách batch.");
      if (batchId !== null) setStatus($("batch-detail-status"), batchData
        ? "Mất kết nối · Đang hiển thị dữ liệu lần cập nhật trước."
        : "Không tải được batch. Đang thử kết nối lại.");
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

  function ticketLink(url, label) {
    try {
      const target = new URL(url);
      if (target.protocol === "https:" && !target.username && !target.password) {
        const link = element("a", "", label || target.href);
        link.href = target.href;
        return link;
      }
    } catch {
      // Some historical runs have a ticket reference without a URL.
    }
    return element("span", "", label || "—");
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
      if (input.issue_url) body.append(ticketLink(input.issue_url, "Ticket của tin nhắn"));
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
          formatCostShort(step.cost_estimate),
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
    const cls = code === "READY" || code === "APPEND" ? code
      : code === "NEED_INFO" ? "NEED"
      : code === "HOLD" || code === "RELATED" || code === "APPEND_CLOSED" ? "HOLD"
      : code === "CHAT" ? "CHAT"
      : "ESC";
    return element("span", "badge " + cls, code);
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
      ["Ticket", ticketLink(run.ticket_url, run.ticket_ref)], ["Lượt thử", run.attempt_no]
    ];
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
    const label = code => labels.get(code) || "Chưa ghi nhận";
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
    const decision = phrase(data.decision, data.topics?.length === 1 && label(data.topics[0].intent));
    for (const [title, value] of [["Code lọc trước", pre], ["Trợ lý đề xuất", proposed],
                                 ["Code quyết định", decision || "Chưa ghi nhận"]]) {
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
    const gd2 = run.gd2_progress;
    const gd2Summary = gd2
      ? join(
          gd2StatusLabels.get(gd2.status) || gd2.status,
          gd2.verdict,
          gd2.turn ? "vòng " + number(gd2.turn) : "",
          gd2.last_action && gd2.status === "running" ? gd2.last_action : "",
          gd2.evidence_count ? number(gd2.evidence_count) + " ảnh" : ""
        )
      : (wait || (ready ? ready + " phiên bản có kết quả" : "Chưa có kết quả đã xác minh"));
    for (const line of [
      phrase(time(run.created_at), "GĐ1", pre),
      phrase("Trợ lý", proposed),
      phrase("Code", decision, allVersions.length && allVersions.length + " phiên bản"),
      phrase("GĐ2", gd2Summary)
    ]) timeline.append(element("li", "", line));
    if (wait) timeline.lastElementChild.setAttribute("role", "status");
    card.append(heading, values, timeline);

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
    else if (!wait && !gd2) card.append(element("p", "", "Chưa xác minh được mục tiêu từ nguồn của lượt này."));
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

  function gd2IssueNumber(run) {
    if (run.gd2_progress?.issue_number) return run.gd2_progress.issue_number;
    const ref = run.ticket_ref || run.ticket_url || "";
    const match = /(?:issues\/|#)(\d+)$/.exec(String(ref).trim());
    return match ? Number(match[1]) : null;
  }

  function gd2StageMetrics(progress) {
    const status = progress?.status || "queued";
    const action = String(progress?.last_action || "").toLowerCase();
    const evidence = Number(progress?.evidence_count || 0);
    const turn = Number(progress?.turn || 0);
    // 5-stage index: 0=GĐ1 Tiếp nhận, 1=Tạo Ticket, 2=GĐ2 Phân tích, 3=Tái hiện QA, 4=Đăng GitHub
    let activeIdx = 2;
    let pct = 28;
    if (status === "published" || status === "done") {
      activeIdx = 5;
      pct = 100;
    } else if (status === "publishing" || progress?.stage === "publish") {
      activeIdx = 4;
      pct = 88;
    } else if (status === "running") {
      const inBrowser = evidence > 0 || action.startsWith("browser_") || action === "write_result" || action === "wrapup";
      activeIdx = inBrowser ? 3 : 2;
      pct = inBrowser
        ? Math.min(82, 56 + evidence * 4 + Math.min(14, Math.floor(turn / 8)))
        : Math.min(54, 34 + Math.min(18, turn * 2));
    } else if (status === "failed") {
      activeIdx = progress?.stage === "publish" ? 4 : (evidence > 0 ? 3 : 2);
      pct = activeIdx === 4 ? 85 : activeIdx === 3 ? 65 : 40;
    } else {
      activeIdx = 2;
      pct = 24;
    }
    return { status, activeIdx, pct };
  }

  function renderGd2Stepper(progress) {
    const { status, activeIdx, pct } = gd2StageMetrics(progress);
    const isRunning = gd2ActiveStatuses.has(status);
    const isFailed = status === "failed";
    const labels = ["GĐ1 Phân loại", "Tạo Ticket", "GĐ2 Phân tích", "Tái hiện QA", "Đăng GitHub"];
    const wrap = element("div", "gd2-visual");

    const stepper = element("ol", "gd2-stepper");
    labels.forEach((label, idx) => {
      let state = "pending";
      if (idx < activeIdx) state = "done";
      else if (idx === activeIdx) state = isFailed ? "failed" : "active";
      const li = element("li", "gd2-step");
      li.dataset.state = state;
      const dot = element("span", "gd2-step-dot", state === "done" ? "✓" : state === "failed" ? "!" : String(idx + 1));
      li.append(dot, element("span", "gd2-step-label", label));
      stepper.append(li);
    });

    const track = element("div", "gd2-bar-track");
    track.setAttribute("role", "progressbar");
    track.setAttribute("aria-valuemin", "0");
    track.setAttribute("aria-valuemax", "100");
    track.setAttribute("aria-valuenow", String(pct));
    const bucket = pct >= 100 ? 100 : Math.max(20, Math.min(90, Math.round(pct / 10) * 10));
    const fill = element("div", "gd2-bar-fill");
    fill.dataset.state = isFailed ? "failed" : isRunning ? "active" : "done";
    fill.dataset.pct = String(bucket);
    track.append(fill);

    wrap.append(stepper, track);
    return wrap;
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

  function clipSentence(text, max = 450) {
    const clean = String(text || "").trim();
    if (clean.length <= max) return clean;
    const cut = clean.slice(0, max);
    const sent = Math.max(cut.lastIndexOf(". "), cut.lastIndexOf("! "), cut.lastIndexOf("? "));
    if (sent >= Math.floor(max * 0.35)) return cut.slice(0, sent + 1).trim();
    const semi = cut.lastIndexOf("; ");
    if (semi >= Math.floor(max * 0.35)) return cut.slice(0, semi).trim() + ".";
    const space = cut.lastIndexOf(" ");
    return (space > 40 ? cut.slice(0, space) : cut).replace(/[,;:\-–—]+$/, "").trim() + "…";
  }

  function renderGd2Summary(summaryText, verdict) {
    const lines = [];
    for (const rawLine of String(summaryText || "").split(/\r?\n/)) {
      const line = rawLine.trim();
      if (!line) continue;
      if (/^#{1,6}\s/.test(line) || /^[-*•]?\s*\*?\*?2\.\s*Lỗi/i.test(line)) break;
      if (verdict && /^[-*•]?\s*\*?\*?Trạng thái GĐ2\s*:?/i.test(line)) continue;
      lines.push(line);
      if (lines.length >= 2) break;
    }
    if (!lines.length) return null;
    const ul = element("ul", "gd2-summary-list");
    for (const raw of lines) {
      const cleaned = raw.replace(/^[-*•]\s+/, "");
      const li = element("li");
      const kv = /^\*\*([^*]+?)\*\*\s*:?\s*(.+)$/.exec(cleaned);
      if (kv) {
        const label = kv[1].replace(/:$/, "").trim();
        li.append(element("span", "gd2-summary-key", label + ": "));
        appendInlineMarkdown(li, clipSentence(kv[2].trim(), 450));
      } else {
        appendInlineMarkdown(li, clipSentence(cleaned, 450));
      }
      ul.append(li);
    }
    return ul;
  }

  function renderGd2Trace(panel, progress, isRunning, status, prevOpenKeys) {
    const traceSteps = Array.isArray(progress.trace_steps) ? progress.trace_steps : [];
    if (!traceSteps.length) return null;

    const byRound = new Map();
    let totalTools = 0;
    let totalThinking = 0;
    for (const s of traceSteps) {
      const r = Number(s.round) || 1;
      if (!byRound.has(r)) byRound.set(r, []);
      byRound.get(r).push(s);
      if (s.kind === "tool") totalTools += 1;
      else if (s.kind === "thinking" || s.kind === "message") totalThinking += 1;
    }
    const roundNums = [...byRound.keys()].sort((a, b) => a - b);
    const activeFilter = panel.dataset.gd2Filter || "all";

    const section = element("div", "gd2-trace");
    const head = element("div", "gd2-trace-head");
    const title = element("strong", "",
      "Chi tiết các vòng xử lý (" + number(roundNums.length) + " vòng · "
      + number(totalTools) + " công cụ · " + number(totalThinking) + " thinking)");
    const filterGroup = element("div", "gd2-trace-filters");
    const filterDefs = [
      ["all", "Tất cả (" + number(traceSteps.length) + ")"],
      ["tool", "Công cụ (" + number(totalTools) + ")"],
      ["thinking", "Thinking (" + number(totalThinking) + ")"],
    ];
    const filterButtons = [];
    const roundNodes = [];

    function applyFilter(mode, userTriggered = false) {
      panel.dataset.gd2Filter = mode;
      for (const { btn, key } of filterButtons) {
        btn.setAttribute("aria-pressed", String(key === mode));
      }
      for (const { det, items } of roundNodes) {
        let visibleCount = 0;
        for (const { li, kind } of items) {
          const show = mode === "all"
            || (mode === "tool" && kind === "tool")
            || (mode === "thinking" && (kind === "thinking" || kind === "message"));
          li.hidden = !show;
          if (show) visibleCount += 1;
        }
        det.hidden = visibleCount === 0;
        if (userTriggered && mode !== "all" && visibleCount > 0) det.open = true;
      }
    }

    for (const [key, label] of filterDefs) {
      const btn = element("button", "chip gd2-filter-chip", label);
      btn.type = "button";
      btn.setAttribute("aria-pressed", String(key === activeFilter));
      btn.addEventListener("click", () => applyFilter(key, true));
      filterButtons.push({ btn, key });
      filterGroup.append(btn);
    }
    head.append(title, filterGroup);
    section.append(head);

    const lastRound = roundNums.at(-1);
    for (const r of roundNums) {
      const rSteps = byRound.get(r);
      const rTools = rSteps.filter(s => s.kind === "tool");
      const rThink = rSteps.filter(s => s.kind === "thinking" || s.kind === "message");
      const rFails = rTools.filter(s => s.status === "failed");
      const rKey = "gd2-round-" + r;

      const det = element("details", "gd2-round");
      det.dataset.key = rKey;
      if (prevOpenKeys.has(rKey)) {
        det.open = prevOpenKeys.get(rKey);
      } else {
        det.open = (isRunning || status === "failed") ? r === lastRound : roundNums.length === 1;
      }

      const sum = element("summary");
      const sumTitle = element("span", "gd2-round-title", "Vòng " + number(r));
      const metaParts = [];
      if (rThink.length) {
        const isOnlyConclusion = rThink.every(s => s.kind === "message");
        metaParts.push(isOnlyConclusion ? "Kết luận" : number(rThink.length) + " thinking");
      }
      if (rTools.length) metaParts.push(number(rTools.length) + " công cụ");
      if (rFails.length) metaParts.push(number(rFails.length) + " lỗi");
      const meta = element("span", "gd2-round-meta" + (rFails.length ? " has-error" : ""), metaParts.join(" · "));

      const previewSource = rThink[0]?.summary || rTools[0]?.tool + (rTools[0]?.summary ? ": " + rTools[0].summary : "");
      const preview = element("span", "gd2-round-preview", previewSource || "");
      sum.append(sumTitle, meta, preview);
      det.append(sum);

      const ol = element("ol", "steps gd2-round-steps");
      const itemRefs = [];
      for (const step of rSteps) {
        const isTool = step.kind === "tool";
        const isMsg = step.kind === "message";
        const cls = isTool
          ? (step.status === "failed" ? "step tool tool-fail" : step.status === "running" ? "step tool tool-run" : "step tool")
          : (isMsg ? "step msg-step" : "step think");
        const li = element("li", cls);
        const kindLabel = isTool
          ? "Công cụ"
          : (isMsg ? "Kết luận" : (step.subtype === "reasoning" ? "Suy luận" : "Thinking"));
        const lblText = isTool
          ? (step.tool || "tool")
          : (isMsg ? "Tổng kết phiên" : "Kế hoạch & suy luận");
        const metaText = isTool
          ? join(
              step.status === "running" ? "đang chạy…" : "",
              duration(step.duration_ms),
              step.exit_code != null ? "exit " + step.exit_code : "",
              step.error,
              step.ts ? time(step.ts) : ""
            )
          : join(step.ts ? time(step.ts) : "");

        li.append(
          element("span", "kind", kindLabel),
          element("span", "lbl", lblText),
          metaText ? element("span", "sub", " " + metaText) : ""
        );

        if (isTool) {
          if (step.summary) li.append(element("div", "gd2-step-summary", step.summary));
          if (step.args != null && (typeof step.args !== "object" || Object.keys(step.args).length > 0)) {
            const argsKey = "gd2-step-" + step.seq + "-args";
            const argsNode = codeBlock(step.args, "Tham số", { json: typeof step.args !== "string", collapsed: true });
            if (argsNode.tagName === "DETAILS") {
              argsNode.dataset.key = argsKey;
              if (prevOpenKeys.has(argsKey)) argsNode.open = prevOpenKeys.get(argsKey);
            }
            li.append(argsNode);
          }
          if (step.result) {
            const resKey = "gd2-step-" + step.seq + "-res";
            const resNode = codeBlock(step.result, "Kết quả", { collapsed: true });
            if (resNode.tagName === "DETAILS") {
              resNode.dataset.key = resKey;
              if (prevOpenKeys.has(resKey)) resNode.open = prevOpenKeys.get(resKey);
            }
            li.append(resNode);
          }
        } else if (step.text) {
          const textNode = codeBlock(step.text, isMsg ? "Nội dung kết luận" : "Nội dung thinking", {
            prose: true,
            collapsed: step.text.length > 700,
          });
          if (textNode.tagName === "DETAILS") {
            const txtKey = "gd2-step-" + step.seq + "-text";
            textNode.dataset.key = txtKey;
            if (prevOpenKeys.has(txtKey)) textNode.open = prevOpenKeys.get(txtKey);
          } else {
            textNode.classList.add("gd2-step-prose");
          }
          li.append(textNode);
        }
        ol.append(li);
        itemRefs.push({ li, kind: step.kind });
      }
      det.append(ol);
      section.append(det);
      roundNodes.push({ det, items: itemRefs });
    }

    applyFilter(activeFilter);
    return section;
  }

  function paintGd2Panel(panel, progress, issueNum, fallbackTicketUrl = null) {
    const prevOpenKeys = new Map();
    for (const det of panel.querySelectorAll("details[data-key]")) {
      const rawKey = det.dataset.key;
      prevOpenKeys.set(rawKey, det.open);
      const stripped = rawKey.replace(/^\d+-/, "");
      if (stripped !== rawKey) prevOpenKeys.set(stripped, det.open);
    }

    const status = progress?.status || "queued";
    const isRunning = gd2ActiveStatuses.has(status);
    const head = element("div", "gd2-progress-head");
    const pill = element("span", "gd2-pill");
    pill.dataset.status = status;
    if (isRunning) pill.append(element("span", "gd2-pulse-dot"));
    pill.append(gd2StatusLabels.get(status) || status);

    if (!progress) {
      head.append(pill, element("strong", "gd2-current-step",
        issueNum ? "Ticket #" + issueNum + " đang chờ worker GĐ2 nhận việc…" : "Đang chờ GĐ2…"));
      panel.replaceChildren(head, renderGd2Stepper(null));
      return;
    }

    const traceSteps = Array.isArray(progress.trace_steps) ? progress.trace_steps : [];
    const roundCount = traceSteps.length
      ? Math.max(...traceSteps.map(s => Number(s.round) || 1))
      : Number(progress.turn || 0);
    const toolCount = progress.tool_calls_count != null
      ? Number(progress.tool_calls_count)
      : traceSteps.filter(s => s.kind === "tool").length;

    const stepText = join(
      roundCount ? (isRunning ? "Vòng " + number(roundCount) : number(roundCount) + " vòng") : "",
      toolCount ? number(toolCount) + " công cụ" : "",
      isRunning && progress.last_action && progress.last_action !== "done" ? progress.last_action : "",
      progress.verdict || (isRunning ? progress.last_detail : "")
    );
    head.append(pill, element("strong", "gd2-current-step", stepText || "Đang xử lý…"));

    const elapsedS = progress.started_at
      ? Math.max(0, Math.round(((progress.finished_at || (Date.now() / 1000)) - progress.started_at)))
      : null;
    const usage = progress.usage || {};
    const stats = element("dl", "kv gd2-kv");
    const pairs = [
      ["Model", join(progress.provider, progress.model) || "Chưa gán"],
      ["Ảnh evidence", number(progress.evidence_count || 0) + " ảnh"],
      ["Thời gian", join(
        elapsedS != null ? number(elapsedS) + " s" : "",
        progress.updated_at ? "cập nhật " + time(progress.updated_at) : ""
      ) || "—"],
      ["Token & chi phí", join(
        usage.tokens_in || usage.tokens_out
          ? formatCompactTokens(usage.tokens_in || 0) + " → " + formatCompactTokens(usage.tokens_out || 0) + " tok"
          : "0 tok",
        formatCostShort(progress.cost_estimate)
      )],
    ];
    for (const [k, v] of pairs) {
      stats.append(element("dt", "", k), element("dd", "", v));
    }

    const children = [head, renderGd2Stepper(progress), stats];

    if (progress.error) {
      const errBox = element("div", "gd2-feedback-banner");
      errBox.dataset.tone = "error";
      errBox.append(
        element("strong", "", "Phát hiện lỗi GĐ2 ngay lập tức"),
        element("p", "", progress.error)
      );
      children.push(errBox);
    } else if (progress.result_summary || progress.verdict) {
      const okBox = element("div", "gd2-feedback-banner");
      okBox.dataset.tone = /không tái hiện|chưa xác minh/i.test(progress.verdict || "") ? "warn" : "ok";
      const boxHead = element("div", "gd2-feedback-head");
      boxHead.append(element("strong", "", join("Kết quả GĐ2", progress.verdict)));
      const ticketUrl = progress.ticket_url || fallbackTicketUrl;
      if (/^https:\/\/github\.com\/[\w.-]+\/[\w.-]+\/issues\/\d+$/.test(ticketUrl)) {
        const ghLink = element("a", "gd2-ticket-btn", "Xem chi tiết trên Ticket " + (progress.ticket_label || (issueNum ? "#" + issueNum : "")) + " ↗");
        ghLink.href = ticketUrl;
        ghLink.target = "_blank";
        ghLink.rel = "noopener noreferrer";
        boxHead.append(ghLink);
      }
      okBox.append(boxHead);
      if (progress.result_summary) {
        const formatted = renderGd2Summary(progress.result_summary, progress.verdict);
        if (formatted) okBox.append(formatted);
      }
      children.push(okBox);
    }

    if (progress.publish && !progress.publish.skipped) {
      const pub = progress.publish;
      const pubNote = join(
        pub.commentId ? "Comment #" + pub.commentId : "Đã cập nhật Issue",
        pub.uploadedImages != null ? number(pub.uploadedImages) + " ảnh inline" : ""
      );
      children.push(element("p", "batch-note", "Xuất bản GitHub: " + pubNote));
    }

    const richTrace = renderGd2Trace(panel, progress, isRunning, status, prevOpenKeys);
    if (richTrace) {
      children.push(richTrace);
    } else {
      const steps = Array.isArray(progress.recent_steps) ? progress.recent_steps : [];
      if (steps.length) {
        const box = element("details");
        box.dataset.key = "gd2-legacy-steps";
        box.open = prevOpenKeys.has("gd2-legacy-steps") ? prevOpenKeys.get("gd2-legacy-steps") : (isRunning || status === "failed");
        box.append(element("summary", "", "Nhật ký thao tác GĐ2 (" + number(steps.length) + " bước)"));
        const ol = element("ol", "gd2-steps-list");
        for (const s of [...steps].reverse()) {
          const li = element("li");
          li.append(
            element("span", "cost-mono", time(s.ts)),
            " ",
            element("strong", "", join(s.turn ? "Vòng " + s.turn : "", s.action)),
            s.detail ? " — " + s.detail : ""
          );
          ol.append(li);
        }
        box.append(ol);
        children.push(box);
      }
    }
    panel.replaceChildren(...children);
  }

  function scheduleGd2Poll() {
    clearTimeout(gd2PollTimer);
    gd2PollTimer = null;
    if (!active || (view !== "runs" && view !== "batches")) return;
    const panels = [...document.querySelectorAll("[data-gd2-issue][data-gd2-active='true']")]
      .filter(node => !node.closest("[hidden]"));
    if (!panels.length) return;
    gd2PollTimer = setTimeout(async () => {
      gd2PollTimer = null;
      const seen = new Map();
      for (const panel of panels) {
        if (!panel.isConnected || panel.closest("[hidden]")) continue;
        // The same number is another ticket in another project.
        const number = panel.dataset.gd2Issue;
        const issue = number + (panel.dataset.gd2Project ? "?project=" + panel.dataset.gd2Project : "");
        if (!seen.has(issue)) {
          try {
            const resp = await request("/api/gd2/progress/" + issue);
            if (resp && resp.ok) {
              const payload = await resp.json();
              seen.set(issue, payload.progress || null);
            }
          } catch {}
        }
        if (seen.has(issue)) {
          const prog = seen.get(issue);
          panel.dataset.gd2Active = String(!prog || gd2ActiveStatuses.has(prog.status));
          paintGd2Panel(panel, prog, Number(number), panel.dataset.gd2Url || null);
        }
      }
      scheduleGd2Poll();
    }, 2000);
  }

  function renderGd2Progress(panel, run, showGd2 = true) {
    const card = panel.closest(".gd2-progress-card");
    const issueNum = gd2IssueNumber(run);
    if (!showGd2 || (!run.gd2_progress && issueNum == null)) {
      if (card) card.hidden = true;
      return;
    }
    if (card) card.hidden = false;
    const ticketUrl = run.gd2_progress?.ticket_url || run.ticket_url
      || (/^https?:\/\//.test(String(run.ticket_ref || "")) ? run.ticket_ref : null);
    if (issueNum != null) {
      panel.dataset.gd2Issue = String(issueNum);
      if (run.project != null) panel.dataset.gd2Project = String(run.project);
      panel.dataset.gd2Active = String(!run.gd2_progress || gd2ActiveStatuses.has(run.gd2_progress.status));
      if (ticketUrl) panel.dataset.gd2Url = ticketUrl;
    }
    paintGd2Panel(panel, run.gd2_progress || null, issueNum, ticketUrl);
    queueMicrotask(scheduleGd2Poll);
  }

  function renderRound({ run, inputs, steps, round_index }, index, { batch = false, scope = null, chatId = null, showGd2 = true } = {}) {
    const round = roundTemplate.cloneNode(true);
    const panel = key => round.querySelector("#run-" + key);
    const roundNumber = round_index ?? (index + 1);
    round.querySelector(".round-title").after(renderJourney(run));
    round.querySelector(".round-title").textContent = join(
      "Vòng " + roundNumber,
      run.activity_label,
      time(run.created_at),
      formatCostShort(run.cost_estimate)
    );
    renderPrecheck(panel("precheck"), run);
    renderInputs(panel("inputs"), inputs, run, { batch, scope, chatId });
    const orderedSteps = [...steps].sort(stepOrder);
    renderSteps(panel("steps"), orderedSteps, run.effort);
    renderProposal(panel("proposal"), orderedSteps, run);
    renderDecision(panel("decision"), run);
    renderGd2Progress(panel("gd2"), run, showGd2);
    for (const disclosure of round.querySelectorAll("details")) {
      disclosure.dataset.key = run.run_id + "-" + keyForDisclosure(disclosure);
    }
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
    $("run-badge").replaceChildren(badge(run));
    const when = element("li");
    when.append(element("b", "", time(run.created_at)), " · " + join(chatLabel(run), projectName(run)));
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
    const totalRoundCost = detailRounds.reduce((acc, item) => acc + (item.run.cost_estimate?.cost_usd || 0), 0);
    const anyCost = detailRounds.some(item => item.run.cost_estimate);
    if (anyCost) {
      const latestEst = run.cost_estimate || {};
      const costItem = element("li");
      const label = detailRounds.length > 1 ? "Tổng chi phí " + detailRounds.length + " vòng: " : "Chi phí ước tính: ";
      const shownCost = detailRounds.length > 1
        ? (totalRoundCost > 0 ? "~" + formatUsd(totalRoundCost) : "$0")
        : (formatCostShort(latestEst) || "$0");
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
    setStatus($("detail-status"), "");
    detail.hidden = false;
    for (const disclosure of detail.querySelectorAll("details")) {
      const key = keyForDisclosure(disclosure);
      disclosure.open = expanded.has(key);
      if (key === focusedKey) disclosure.firstChild.focus({ preventScroll: true });
    }
  }

  function keyForDisclosure(disclosure) {
    return disclosure.dataset.key || disclosure.firstChild.textContent;
  }

  function matchesFilters(run) {
    const stateMatches = filters.state === "hold-errors"
      ? run.final_state === "HOLD" || Boolean(run.error_class)
      : !filters.state || run.final_state === filters.state;
    return stateMatches
      && (!filters.model || String(run.model ?? "").toLowerCase().includes(filters.model.toLowerCase()))
      && (!filters.chat || String(run.chat_id) === filters.chat)
      && matchesProject(run);
  }

  function renderList() {
    const sorted = [...runs.values()].sort(newestFirst);
    const navRunCount = $("nav-run-count");
    if (navRunCount) {
      navRunCount.hidden = !sorted.length;
      setText(navRunCount, sorted.length ? number(sorted.length) : "");
    }
    for (const [id, row] of rows) {
      if (!runs.has(id)) {
        row.remove();
        rows.delete(id);
      }
    }
    let position = list.firstElementChild;
    for (const run of sorted) {
      const id = run.run_id;
      let item = rows.get(id);
      if (!item) {
        item = element("li");
        const button = element("button", "row");
        button.type = "button";
        button.addEventListener("click", () => showRun(id, true));
        item.append(button);
        rows.set(id, item);
      }
      const button = item.firstElementChild;
      button.setAttribute("aria-current", String(id === selectedId));
      const updated = run.updated_at ?? run.created_at;
      const when = element("time", "", time(updated));
      if (Number.isFinite(updated)) when.dateTime = new Date(updated * 1000).toISOString();
      const titleNode = element("span", "title");
      titleNode.append(runNumber(id) + " · " + chatLabel(run));
      const projName = projectName(run);
      const sub = element("span", "sub");
      if (projName) sub.append(element("span", "proj-tag", projName), " ");
      sub.append(join(
          run.activity_label || run.decided_by, number(run.round_count) + " vòng", number(run.message_count) + " tin",
          run.template, run.model || run.provider,
          run.tool_calls == null ? "" : number(run.tool_calls) + " công cụ",
          duration(run.latency_ms), formatCostShort(run.cost_estimate), run.ticket_ref, run.error_class,
          run.fallback_reason ? "fallback: " + run.fallback_reason : ""
        ));
      button.replaceChildren(badge(run), titleNode, when, sub);
      if (item !== position) list.insertBefore(item, position);
      position = item.nextElementSibling;
    }
  }

  function refreshSelection() {
    for (const [id, item] of rows) {
      item.firstElementChild.setAttribute("aria-current", String(id === selectedId));
    }
  }

  function hashId() {
    const match = /^#run-([1-9]\d*)$/.exec(location.hash);
    const id = match ? Number(match[1]) : null;
    return Number.isSafeInteger(id) ? id : null;
  }

  function updatePhoneView() {
    document.body.classList.toggle("show-detail", hashId() !== null);
  }

  function showRun(id, explicit = false) {
    const wasDetail = hashId() !== null;
    const url = "#run-" + id;
    if (explicit && location.hash !== url) history.pushState(null, "", url);
    else if (wasDetail && location.hash !== url) history.replaceState(null, "", url);
    updatePhoneView();
    selectRun(id);
    if (explicit && phone.matches) {
      window.scrollTo(0, 0);
      $("run-title").focus({ preventScroll: true });
    }
  }

  function backToList() {
    history.replaceState(null, "", "#runs");
    updatePhoneView();
    const row = rows.get(selectedId);
    if (row) row.firstElementChild.focus();
    else filterButtons[0].focus();
  }

  async function request(path, options) {
    const current = session;
    const secretPost = (path.startsWith("/api/secrets/") || path.startsWith("/api/agent-reports/")
      || path.startsWith("/api/delivery/")) && options?.method === "POST";
    const pending = fetch(path, options);
    options = null;
    const response = await pending;
    // These session probes only use the status. Release their response bodies promptly.
    if (path === "/api/me" || (path === "/api/secrets" && !response.ok)) await response.body?.cancel();
    if (current !== session) return null;
    if (response.status === 401 && path !== "/api/login") {
      if (secretPost) {
        const rejected = await response.clone().json().catch(() => null);
        if (current !== session) return null;
        if (["reauth_failed", "reauth_required"].includes(rejected?.error)) return response;
      }
      showLogin(active ? "Phiên đăng nhập đã hết hạn. Vui lòng đăng nhập lại." : "");
      return null;
    }
    return response;
  }

  // Load routes on demand. Refreshing the secrets panel never resets an edited project.
  const projectForm = $("project-form");
  let projectData = null;
  let editingProject = null;
  let projectRequest = null;
  let projectGroups = [];
  const projectErrors = {
    invalid_repo: "Nhập owner/repo hoặc đường dẫn repo trên github.com.",
    invalid_name: "Nhập tên dự án từ 1 đến 80 ký tự.",
    invalid_groups: "Chọn ít nhất một nhóm hợp lệ. Nếu đã quét từ lâu, hãy quét lại.",
    group_taken: "Nhóm đã được dùng, có việc cần giữ hoặc là nhóm cuối của luồng cũ. Hãy quét lại và chọn nhóm khác.",
    confirm_transfer: "Hãy quét lại và xác nhận đúng các nhóm cần chuyển từ luồng cũ.",
    repo_taken: "Repo đã có trong danh sách. Mở cấu hình dự án đó để thêm nhóm.",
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
    status.dataset.tone = tone;
    setStatus(status, message);
    if (tone === "error") status.focus();
  }

  function closeProject(reset = false) {
    projectForm.reset();
    projectForm.hidden = true;
    $("project-token").value = $("project-password").value = "";
    $("project-drafts").hidden = true;
    $("project-drafts").replaceChildren();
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
      stageRequest++;
      if (stagesDialog.open) stagesDialog.close();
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
      if (!response.ok) throw new Error(data.error);
      projectStatus("");
      return data;
    } catch (error) {
      if (projectRequest === controller) {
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

  function projectButton(text, action) {
    const button = element("button", "action-btn", text);
    button.type = "button";
    button.addEventListener("click", action);
    return button;
  }

  // Which stage starts new work for a project. The models are the same for all of them, see AI & Provider.
  const stagesPath = "/api/agent-reports/stages", stagesDialog = $("stages-confirm"), stagesPassword = $("stages-password");
  const stageNames = { gd2: "GĐ2 · Phân tích", gd3: "GĐ3 · Sửa lỗi" };
  let stageState = null, stageAsked = null, stageRequest = 0;

  function paintStages(line, project, name, intake) {
    const state = stageState?.projects?.[project];
    const first = element("div", "stage");
    first.append(element("span", null, "GĐ1 · Đọc tin"), element("small", null, intake));
    line.replaceChildren(first, ...Object.entries(stageNames).map(([stage, label]) => {
      if (typeof state?.[stage] !== "boolean") {
        const item = element("div", "stage");
        item.append(element("span", null, label), element("small", null, !stageState ? "Đang đọc…" : stageState.failed ? "Chưa đọc được" : "Chưa có cho dự án này"));
        return item;
      }
      const item = element("label", "stage stage-switch"), input = element("input"), text = element("span", null, label);
      input.type = "checkbox";
      input.setAttribute("role", "switch");
      input.setAttribute("aria-label", label + " cho " + name);
      input.checked = state[stage];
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
  }

  async function loadStages() {
    const seq = ++stageRequest;
    let next = { failed: true };
    try {
      const response = await request(stagesPath);
      if (!response || seq !== stageRequest) return;
      if (response.ok) next = await response.json();
    } catch { /* shown in each row */ }
    if (seq !== stageRequest) return;
    stageState = next;
    paintAllStages();
  }

  function askStage(project, stage, name, on) {
    if (stagesDialog.open) return;
    stageAsked = { project, stage, on, name };
    setText($("stages-confirm-title"), (on ? "Bật " : "Tắt ") + stageNames[stage] + " cho " + name);
    setText($("stages-confirm-note"), on ? "Ticket đang chờ sẽ được chạy ngay theo thứ tự, bằng model chung ở AI & Provider."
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

  function renderProjects(data) {
    closeProject();
    projectData = data;
    setSwitcherProjectData(data);
    $("project-body").hidden = false;
    setText($("project-refresh"), "Tải lại");
    const rows = $("project-rows");
    rows.replaceChildren();
    function row(name, summary, state, tone) {
      const line = element("div");
      const info = element("div");
      info.append(element("strong", null, name), element("div", "batch-note", summary));
      const badge = element("span", "badge", state);
      badge.dataset.tone = tone;
      line.append(info, badge);
      rows.append(line);
      return line;
    }
    function stagesOf(line, project, name, intake) {
      const part = element("div", "project-stages");
      part.setAttribute("role", "group");
      part.setAttribute("aria-label", "Giai đoạn của " + name);
      Object.assign(part.dataset, { project, name, intake });
      paintStages(part, project, name, intake);
      line.append(part);
    }
    const scope = data.wildcard ? "Tất cả nhóm" : data.legacy_groups.join(", ");
    const legacy = row("Dự án hiện tại", [data.legacy_repo || "Chưa cấu hình repo", scope, "Chỉ xem"].join(" · "),
      data.live_allowed ? "Đang chạy" : "Chạy thử", "ok");
    legacy.append(projectButton("Theo dõi", () => monitorProject("legacy")));
    if (data.wildcard) legacy.append(projectButton("Xác nhận nhóm cũ", () => editProject()));
    stagesOf(legacy, "legacy", "Dự án hiện tại", data.live_allowed ? "Đang chạy" : "Chạy thử");
    for (const item of data.projects) {
      const shadow = item.mode === "shadow";
      const state = item.mode === "paused" ? "Tạm dừng" : !item.running ? "Cần kiểm tra"
        : shadow ? "Thử nghiệm" : "Ghi ticket thật";
      const ops = item.ops_chat_id ? item.ops_title + " (" + item.ops_chat_id + ")" : "Ops hiện tại";
      const line = row(item.name, [item.repo, item.groups.map(id => item.titles[id]).join(", "), ops].join(" · "),
        state, !item.running ? "warn" : shadow ? "shadow" : "ok");
      if (shadow) line.append(projectButton("Xem bản nháp", () => showDrafts(item)));
      line.append(projectButton("Theo dõi", () => monitorProject(String(item.id))));
      line.append(projectButton("Cấu hình", () => editProject(item)));
      stagesOf(line, String(item.id), item.name, state);
    }
    void loadStages();
  }

  async function showDrafts(item) {
    closeProject();
    const data = await projectCall("drafts", { id: item.id });
    if (!data) return;
    const panel = $("project-drafts");
    panel.append(element("h4", null, "Bản nháp · " + item.repo));
    if (!data.drafts.length) panel.append(element("p", "batch-note", "Chưa có tin mới đủ điều kiện tạo ticket."));
    for (const draft of data.drafts) {
      const summary = element("div");
      summary.append(element("strong", null, draft.title),
        element("p", null, draft.summary), element("p", "batch-note",
          item.titles[draft.chat_id] + " · Tin " + draft.message_id + " · " + draft.processed_at));
      panel.append(summary);
    }
    panel.append(projectButton("Đóng", () => closeProject()));
    panel.hidden = false;
    panel.focus();
  }

  function selectedGroups() {
    return Array.from($("project-groups").querySelectorAll("input:checked"), node => Number(node.value));
  }

  function transfers() {
    if (editingProject || projectData.wildcard) return [];
    const ids = new Set([...selectedGroups(), Number($("project-ops").value)]);
    return projectGroups.filter(group => group.transferable && ids.has(group.id));
  }

  function showGroups() {
    const list = $("project-groups");
    const chosen = new Set(selectedGroups());
    list.replaceChildren();
    const freeze = projectData.wildcard;
    const used = new Set(projectData.projects.flatMap(item => [...item.groups, item.ops_chat_id]));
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
      ops.add(new Option(group.title + " (" + group.id + ")" + (canTransfer(group) ? " · Chuyển từ luồng cũ" : ""),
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
        : used.has(group.id) ? "Đã có dự án" : canTransfer(group) ? "Chuyển từ luồng cũ"
          : group.locked ? "Luồng cũ" : matches(group.title) ? "Tên khớp với repo" : "";
      if (hint) {
        const badge = element("span", "badge", hint);
        if (!check.disabled) badge.dataset.tone = "shadow";
        label.append(badge);
      }
      list.append(label);
    }
  }

  function updateProjectMode() {
    const freeze = projectData.wildcard;
    const sources = new Set(selectedGroups());
    const ops = $("project-ops");
    for (const option of ops.options) {
      option.disabled = sources.has(Number(option.value)) || (option.selected && !ops.validity.valid);
    }
    const added = [...sources].some(id => !editingProject?.groups.includes(id));
    const live = $("project-live");
    const needsTrial = !!editingProject && (editingProject.mode === "paused" || added);
    live.disabled = freeze || !projectData.live_allowed || needsTrial;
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
      projectData.legacy_repo + " sang " + repo + ". Lịch sử xử lý vẫn ở luồng cũ.");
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
    closeProject();
    editingProject = item;
    const freeze = projectData.wildcard;
    projectForm.hidden = false;
    projectStatus("");
    setText($("project-heading"), freeze ? "Xác nhận phạm vi luồng cũ" : item ? "Cấu hình " + item.name : "Thêm dự án");
    for (const id of ["project-repo-fields", "project-ai", "project-settings"]) $(id).hidden = freeze;
    setText($("project-guide"), freeze
      ? "Listener đang nghe tất cả nhóm. Quét và giữ các nhóm đang chạy trước khi mời Listener vào nhóm mới. Sau khi lưu, các nhóm chưa gán sẽ được bỏ qua. Nhóm đã có lịch sử luôn được giữ."
      : "Tên nhóm chỉ dùng để gợi ý. Chọn nhóm theo ID. Nếu chuyển nhóm từ luồng cũ, bạn cần xác nhận trước khi lưu.");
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
    $("project-heading").focus();
    $("project-heading").scrollIntoView({ block: "nearest" });
  }

  function projectArgs() {
    const credential = $("project-credential").value;
    return { id: editingProject?.id, revision: projectData.revision, repo: $("project-repo").value,
      credential, token: credential === "custom" ? $("project-token").value : undefined };
  }

  async function loadProjects(add) {
    const data = await projectCall("list");
    if (data) {
      renderProjects(data);
      if (add) editProject();
    }
  }

  $("project-refresh").addEventListener("click", () => loadProjects(false));
  $("project-add").addEventListener("click", () => loadProjects(true));
  $("project-cancel").addEventListener("click", () => {
    closeProject();
    projectStatus("");
    $("project-add").focus();
  });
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
    const freeze = projectData.wildcard;
    const groups = selectedGroups();
    if (!groups.length) return projectStatus(projectErrors.invalid_groups, "error");
    const pauseOnly = editingProject && projectForm.elements["project-mode"].value === "paused";
    const args = freeze ? { revision: projectData.revision } : pauseOnly ? {
      revision: projectData.revision, id: editingProject.id, repo: editingProject.repo,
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
      projectStatus(freeze ? "Đã giữ phạm vi nhóm cũ. Có thể thêm dự án mới." : "Đã lưu cấu hình dự án.", "ok");
      $("project-status").focus();
    }
  });

  function secretBadge(item) {
    const badge = element("span", "badge secret-state", item.status);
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

  function renderSecrets(payload) {
    const expired = payload.secrets.filter(item => item.expiry_state === "expired").length;
    const expiring = payload.secrets.filter(item => item.expiry_state === "expiring").length;
    const banner = $("expiry-banner");
    banner.hidden = !expired && !expiring;
    banner.dataset.state = expired ? "expired" : "expiring";
    setText($("expiry-message"), [expired && expired + " key đã hết hạn",
      expiring && expiring + " key sắp hết hạn"].filter(Boolean).join(" · "));

    const bot = payload.bot;
    const botLabel = {
      running: "Đang chạy", stopped: "Đang dừng",
      transitioning: "Đang chuyển trạng thái", unknown: "Chưa xác nhận"
    };
    const indicator = $("secret-bot-state");
    const botText = "Bot: " + join(botLabel[bot.state], bot.state === "running" ? "mã tiến trình (PID) " + bot.pid : null);
    indicator.dataset.state = bot.state;
    setText(indicator, botText);
    const sidebarBotState = $("sidebar-bot-state");
    if (sidebarBotState) {
      sidebarBotState.dataset.state = bot.state;
      setText(sidebarBotState, { running: "Bot đang chạy", stopped: "Bot đang dừng",
        transitioning: "Bot đang chuyển" }[bot.state] || "Bot chưa rõ");
      const pill = sidebarBotState.closest(".sidebar-bot-pill");
      if (pill) {
        pill.dataset.state = bot.state;
        pill.title = botText + (bot.state === "running" ? ". Số này đổi mỗi khi bot khởi động lại." : "");
      }
    }
    const sidebarBotDot = $("sidebar-bot-dot");
    if (sidebarBotDot) sidebarBotDot.dataset.state = bot.state;
    const now = new Date();
    const updated = $("secrets-updated");
    updated.dateTime = now.toISOString();
    setStatus(updated, "Cập nhật lúc " + now.toLocaleTimeString("vi-VN", { hour: "2-digit", minute: "2-digit" }));
    let status = "";
    if (!payload.helper.available) status = "Dịch vụ ghi key chưa chạy trên server. Có thể dùng lệnh CLI.";
    else if (!payload.helper.write_ready) status = auditWriteBlockMessages[payload.helper.write_block_reason]
      || "Chưa thể ghi key. Kiểm tra trạng thái trên server.";
    setStatus($("secrets-status"), status);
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

  function codexStamp(stamp) {
    const date = new Date(stamp);
    if (!Number.isFinite(date.getTime())) return null;
    const pad = value => String(value).padStart(2, "0");
    return pad(date.getDate()) + "/" + pad(date.getMonth() + 1) + "/" + date.getFullYear() + " "
      + pad(date.getHours()) + ":" + pad(date.getMinutes());
  }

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
        ["Verify lúc", info.verified_at && codexStamp(info.verified_at)],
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
      ["admin-password", "Mật khẩu Admin", items["admin-password"], "Chỉ đổi trên server"],
      ["telegram-session", "Phiên Telegram", payload.telegram_session, "Đăng nhập bằng CLI"]
    ];
    for (const [id, label, item, value] of rows) {
      let tile = overview.querySelector('[href="#secret-card-' + id + '"]');
      if (!tile) {
        tile = element("a", "secret-tile");
        tile.href = "#secret-card-" + id;
        tile.append(element("strong", null, label), element("span", "batch-note"), element("span", "badge secret-state"));
        overview.append(tile);
      }
      tile.hidden = !item;
      const [, description, badge] = tile.children;
      setText(description, value || "—");
      badge.dataset.state = item?.state ?? "missing";
      setText(badge, item?.state === "missing" ? "Chưa cấu hình"
        : item?.expiry_state === "expired" ? "Cần thay" : item?.status ?? "Chưa xác nhận");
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

  /** One line for each limit of an account, or what is left of its money. The reset time is on the page once little is left. */
  function quotaLines(quota, problem) {
    if (!quota) return [];
    const { windows, money, state } = quota;
    if (money) {
      const line = element("small", null, (money.kind === "spent" ? "Đã tiêu tháng này " : "Số dư ") + money.amount + " " + money.currency);
      if (money.kind === "balance" && Number(money.amount) <= 0) line.dataset.tone = "danger";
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
      line.append(element("span", null, used != null ? "đã dùng " + used + "%" : "còn " + left));
      const reset = resets && "Làm mới lúc " + codexStamp(resets * 1000);
      if (reset) line.title = reset;
      if (reset && used >= 80) nodes.push(element("small", null, reset));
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

  function paintQuotaRead(message) {
    const times = Object.values(secretsData?.quota_read ?? {});
    $("quota-ask").hidden = !times.length;
    if (!times.length || quotaWaiting && !message) return;
    const text = message || "Quota đọc lúc " + codexStamp(Math.min(...times) * 1000);
    if ($("quota-read").textContent !== text) $("quota-read").textContent = text;
  }

  $("quota-refresh").addEventListener("click", async () => {
    if (quotaWaiting) return;
    const current = session, button = $("quota-refresh"), failed = "Chưa gửi được yêu cầu. Vui lòng thử lại.";
    let message = failed;
    quotaWaiting = true;
    button.setAttribute("aria-disabled", "true"); // a disabled button would lose the focus
    $("quota-read").setAttribute("aria-live", "polite");
    paintQuotaRead("Đang đọc quota…");
    try {
      const response = await request("/api/quota", { method: "POST", headers: { "X-CSRF-Token": secretsData.csrf_token }, signal: AbortSignal.timeout(8000) });
      if (response?.ok) {
        const { asked } = await response.json();
        message = "Chưa đọc xong. Số mới sẽ tự hiện sau.";
        // An account takes a few seconds, and they are read one after another.
        for (const end = Date.now() + 120000; Date.now() < end && current === session;) {
          await new Promise(resolve => setTimeout(resolve, 2000));
          const read = (await refreshSecrets())?.quota_read;
          if (read && Object.values(read).every(time => time >= asked)) { message = ""; break; }
        }
      }
    } catch {
      message = failed;
    } finally {
      quotaWaiting = false;
      button.removeAttribute("aria-disabled");
      if (current === session) paintQuotaRead(message);
      setTimeout(() => $("quota-read").setAttribute("aria-live", "off"), 1000);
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
    $("profiles-message").dataset.tone = tone;
    setStatus($("profiles-message"), text);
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
      $("profiles-current").dataset.tone = "warn";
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
    $("profiles-current").dataset.tone = data.active ? "ok" : "warn";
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
      const badge = element("span", "badge", label);
      badge.dataset.tone = item.check && item.check !== "verified" ? "warn" : current ? "ok" : "";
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
    paintVendorQuota();
    paintQuotaRead();
    for (const unit of modelUnits.values()) if (unit.name !== microbigName) unit.update(payload);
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
      payload.telegram_session, busy, payload.codex_accounts?.managed, payload.codex_accounts === null]);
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
        ["Hết hạn", item.expires_at],
      ]);
      content.append(element("code", null, item.name), metadata);
      const codexItem = item.name === codexName;
      if (codexItem) {
        const account = element("dl", "secret-details");
        account.id = "secret-codex-account";
        const unavailable = element("p", "batch-note");
        unavailable.id = "secret-codex-unavailable";
        content.append(account, unavailable);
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
        const cliOnly = item.name === "admin-password";
        const recovery = payload.helper.available && !payload.helper.write_ready && !cliOnly;
        const noCli = codexItem; // The account swap has no CLI fallback.
        const message = cliOnly ? "Chỉ đổi trên server." : recovery ? "Kiểm tra trước khi ghi tiếp."
          : noCli ? "Đổi tài khoản cần dịch vụ ghi key chạy trên server." : "Lưu bằng CLI không khởi động bot.";
        const command = payload.helper.write_block_reason === "audit_migration_required" ? migrateAuditCommand
          : Object.hasOwn(auditWriteBlockMessages, payload.helper.write_block_reason) ? "sudo tg-triage secrets status"
          : cliOnly ? item.command : recovery ? "sudo tg-triage secrets status" : noCli ? null : secretCli(item.name);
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
    if (!active || document.hidden) return Promise.resolve(null);
    if (secretsRequest) return secretsRequest;
    clearTimeout(secretsTimer);
    const refresh = (async () => {
      try {
        const response = await request("/api/secrets", { signal: AbortSignal.timeout(8000) });
        if (!response) return null;
        if (!response.ok) throw new Error();
        const payload = await response.json();
        if (secretsRequest !== refresh) return null;
        secretsData = payload;
        renderSecrets(payload);
        if (view === "secrets") resumeSecretTracking(payload.active_job);
        return payload;
      } catch {
        if (secretsRequest === refresh) setStatus($("secrets-status"), "Không đọc được trạng thái key. Đang thử lại…");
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

  function secretDate(stamp) {
    if (!stamp) return null;
    const date = new Date(stamp);
    return Number.isFinite(date.getTime()) ? date.toLocaleString("vi-VN", {
      day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit"
    }) : null;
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
    result.dataset.tone = tone;
    setStatus(result, message);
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
    model_staged: "Đã lưu cấu hình dự kiến",
    ok_restarted: "Đã lưu, bot chạy lại", saved_next_start: "Đã lưu, hiệu lực lần tới",
    restart_failed_rolled_back: "Đã quay về key cũ", rollback_failed: "Rollback hỏng",
    recovery_required: "Cần kiểm tra trên server", restart_interrupted: "Restart bị ngắt",
    rollback_restart_failed: "Bot chưa chạy lại khoẻ", interrupted_no_change: "Bị ngắt trước khi ghi",
    bot_state_changed: "Bot đổi trạng thái", bad_format: "Sai định dạng", verify_failed: "Verify thất bại",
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
      if (!response.ok) throw new Error();
      const { entries } = await response.json();
      if (secretHistoryRequest !== run || view !== "secrets") return;
      const labels = ["Thời điểm", "Thao tác", "Mục", "Người thay", "Kết quả"];
      const rows = entries.map(entry => {
        const row = element("tr");
        const action = { set: "Thay key", rollback: "Quay về", migrate: "Chuyển key" };
        const outcome = entry.name === codexName && entry.result === "saved_next_start" ? "Đã lưu, áp dụng ở kết nối kế tiếp"
          : entry.name === limitName && entry.result === "model_staged" ? "Đã lưu lựa chọn dự phòng"
          : entry.name === "assistant-models" && entry.result === "model_staged" ? "Đã lưu lựa chọn model"
          : Object.hasOwn(secretHistoryLabels, entry.result) ? secretHistoryLabels[entry.result] : "Cần đối soát";
        const workflow = workflowNames[entry.name];
        const name = workflow ? "Model " + workflow
          : entry.name === codexModelName ? join(entry.name, entry.model, entry.effort) : entry.name;
        const cells = [secretDate(entry.ts), Object.hasOwn(profileSuccess, entry.result) ? "Tài khoản Codex"
          : workflow && entry.action === "set" ? "Lưu model" : action[entry.action],
          name, entry.actor, outcome];
        row.append(...cells.map((value, index) => {
          const cell = element("td", null, value || "—");
          cell.dataset.label = labels[index];
          return cell;
        }));
        return row;
      });
      $("secret-history-rows").replaceChildren(...rows);
      $("secret-history-table").hidden = !rows.length;
      setStatus($("secret-history-status"), rows.length ? "" : "Chưa có lần thay key nào.");
    } catch {
      if (secretHistoryRequest === run && view === "secrets") {
        setStatus($("secret-history-status"), "Chưa đọc được lịch sử. Thử lại khi dịch vụ sẵn sàng.");
      }
    } finally {
      if (secretHistoryRequest === run) secretHistoryRequest = null;
    }
  }

  async function selectRun(id, refresh = false) {
    const ticket = ++detailRequest;
    selectedId = id;
    if (!refresh) {
      refreshSelection();
      $("run-title").textContent = id === null ? "Chi tiết lượt" : "Lượt " + runNumber(id);
      $("run-badge").replaceChildren();
      detail.hidden = true;
      for (const panel of detail.querySelectorAll(".meta, .c")) panel.replaceChildren();
      $("detail-pane").scrollTop = 0;
      setStatus($("detail-status"), id === null ? "Chọn một lượt để xem chi tiết." : "Đang tải chi tiết…");
    }
    if (id === null) return;
    try {
      const response = await request("/api/runs/" + id);
      if (!response || ticket !== detailRequest) return;
      if (response.status === 404) {
        detail.hidden = true;
        setStatus($("detail-status"), "Không tìm thấy lượt này.");
        return;
      }
      if (!response.ok) throw new Error();
      const payload = await response.json();
      if (ticket === detailRequest) renderDetail(payload);
    } catch {
      if (ticket === detailRequest) setStatus($("detail-status"), "Không tải được chi tiết lượt.");
    }
  }

  async function fetchPage(before) {
    const query = new URLSearchParams({ limit: "50" });
    if (before !== null) query.set("before", before);
    if (filters.model) query.set("model", filters.model);
    if (filters.state) query.set("state", filters.state);
    projectQuery(query);
    if (filters.chat) query.set("chat", filters.chat);
    const response = await request("/api/runs?" + query);
    if (!response) return null;
    if (!response.ok) throw new Error();
    return response.json();
  }

  const latestRound = run => run?.latest_run_id ?? run?.run_id ?? null;
  // Numbers of two projects say nothing about which run is newer.
  const runTime = run => run?.updated_at ?? run?.created_at ?? 0;
  const newestFirst = (a, b) => runTime(b) - runTime(a) || latestRound(b) - latestRound(a);

  function latestId() {
    return [...runs.values()].sort(newestFirst)[0]?.run_id ?? null;
  }

  async function loadPage({ append = false, reconcile = false } = {}) {
    const before = append ? nextBefore : null;
    const job = { changes: new Map() };
    pageRequest = job;
    if (!reconcile) setStatus($("list-status"), "Đang tải danh sách…");
    $("load-more").disabled = true;
    try {
      const page = await fetchPage(before);
      if (!page || pageRequest !== job) return;
      if (reconcile) {
        const freshIds = new Set(page.runs.map(run => run.run_id));
        const last = page.next_before == null ? null : page.runs.at(-1);
        for (const [id, run] of runs) {
          if ((!last || newestFirst(run, last) <= 0) && !page.missing?.includes(run.project_name) && !freshIds.has(id) && !job.changes.has(id)) runs.delete(id);
        }
      }
      for (const run of page.runs) {
        rememberProject(run);
        rememberChat(run.chat_id, run.chat_label);
        const updated = job.changes.get(run.run_id);
        if (!job.changes.has(run.run_id)) {
          if (matchesProject(run)) runs.set(run.run_id, run);
        } else if (updated && matchesFilters(updated)) {
          runs.set(run.run_id, updated);
        }
      }
      if (!reconcile || nextBefore === null) nextBefore = page.next_before;
      renderList();
      setStatus($("list-status"), missingNote(page) || (runs.size ? "" : "Không có lượt phù hợp."));
      const newest = latestId();
      if (hashId() === null && (selectedId === null || (!append && !reconcile && !runs.has(selectedId)))) {
        selectRun(newest);
      } else if (reconcile && hashId() === null && follow && newest !== null && newest !== selectedId) {
        showRun(newest);
      } else if (reconcile && selectedId !== null) {
        selectRun(selectedId, true);
      }
    } catch {
      if (pageRequest === job) setStatus($("list-status"), "Không tải được danh sách. Vui lòng thử lại.");
    } finally {
      if (pageRequest === job) {
        pageRequest = null;
        $("load-more").disabled = false;
        $("load-more").hidden = nextBefore === null;
        reconcileSnapshot();
      }
    }
  }

  function changeFilters() {
    runs.clear();
    nextBefore = null;
    $("load-more").hidden = true;
    renderList();
    loadPage();
  }

  function renderLive() {
    const status = $("live-status");
    const batchView = view === "batches";
    const online = batchView ? batchConnected : connected;
    const updated = batchView ? batchLastUpdate : lastUpdate;
    status.dataset.status = paused ? "paused" : online ? "live" : "offline";
    setText($("connection-label"), paused
      ? batchView ? "Tạm dừng" : join("Tạm dừng (" + number(pendingCount) + ")", connected ? "" : "Mất kết nối")
      : online ? "Realtime" : batchView && batchUnavailable ? "Mất kết nối · Đang thử lại"
      : !batchView && everConnected ? "Đang kết nối lại" : "Đang kết nối");
    $("last-update").hidden = updated === null;
    formatTime($("update-time"), updated);
    const button = $("pause-button");
    button.setAttribute("aria-pressed", String(paused));
    button.setAttribute("aria-label", paused ? "Tiếp tục cập nhật realtime" : "Tạm dừng cập nhật realtime");
    button.title = paused ? "Tiếp tục" : "Tạm dừng";
    $("pause-icon").toggleAttribute("hidden", paused);
    $("resume-icon").toggleAttribute("hidden", !paused);
  }

  function applyChanges(changes) {
    let createdId = null;
    let selectedChanged = false;
    const oldest = nextBefore === null ? null : [...runs.values()].sort(newestFirst).at(-1);
    for (const { run, created } of changes) {
      rememberProject(run);
      rememberChat(run.chat_id, run.chat_label);
      const id = run.run_id;
      if (run.replaced_thread_id != null) {
        runs.delete(run.replaced_thread_id);
        pageRequest?.changes.set(run.replaced_thread_id, null);
        if (selectedId === run.replaced_thread_id) showRun(id);
      }
      if (matchesFilters(run)) {
        if (created || !oldest || newestFirst(run, oldest) <= 0 || runs.has(id)) runs.set(id, run);
        if (created && (createdId === null || newestFirst(run, runs.get(createdId)) < 0)) createdId = id;
      } else {
        runs.delete(id);
      }
      pageRequest?.changes.set(id, run);
      if (id === selectedId) selectedChanged = true;
    }
    renderList();
    if (!pageRequest) setStatus($("list-status"), runs.size ? "" : "Không có lượt phù hợp.");
    if (follow && createdId !== null && latestId() === createdId && selectedId !== createdId) showRun(createdId);
    else if (selectedChanged) selectRun(selectedId, true);
    lastUpdate = Date.now() / 1000;
  }

  function handleEvent(event) {
    let run;
    try {
      run = JSON.parse(event.data);
    } catch {
      return;
    }
    if (!Number.isSafeInteger(run?.run_id)) return;
    const created = event.type === "run.created";
    if (paused) {
      const earlier = pending.get(run.run_id);
      pending.set(run.run_id, { run, created: created || Boolean(earlier?.created) });
      pendingCount++;
    } else {
      applyChanges([{ run, created }]);
    }
    renderLive();
  }

  function reconcileSnapshot() {
    if (needsSnapshot && !pageRequest && !paused) {
      needsSnapshot = false;
      loadPage({ reconcile: true });
    }
  }

  function connect() {
    const source = new EventSource("/api/stream");
    stream = source;
    source.addEventListener("hello", event => {
      if (source !== stream) return;
      connected = true;
      everConnected = true;
      if (!paused && lastUpdate === null) {
        try {
          lastUpdate = JSON.parse(event.data).server_time ?? null;
        } catch {
          lastUpdate = null;
        }
      }
      // Refresh the first page after opening or reconnecting the stream.
      needsSnapshot = true;
      reconcileSnapshot();
      renderLive();
    });
    for (const type of ["run.created", "run.updated"]) {
      source.addEventListener(type, event => {
        if (source === stream) handleEvent(event);
      });
    }
    source.onerror = () => {
      if (source !== stream) return;
      connected = false;
      renderLive();
      // EventSource exposes no HTTP status. Probe the session before retrying a closed stream.
      if (!sessionCheck) {
        const probe = request("/api/me").catch(() => null).finally(() => {
          if (sessionCheck === probe) sessionCheck = null;
        });
        sessionCheck = probe;
      }
      if (source.readyState === EventSource.CLOSED) {
        clearTimeout(streamTimer);
        streamTimer = setTimeout(() => {
          if (source === stream && active) connect();
        }, 3000);
      }
    };
  }

  function stopRunUpdates() {
    stream?.close();
    stream = null;
    clearTimeout(streamTimer);
    pageRequest = null;
    detailRequest++;
    connected = false;
    everConnected = false;
    lastUpdate = null;
    needsSnapshot = false;
    pending.clear();
    pendingCount = 0;
    if (dialog.open) dialog.close();
  }

  function costPill(mode, label) {
    const span = element("span", "cost-pill", label || mode || "—");
    span.dataset.mode = mode || "unknown";
    return span;
  }

  function renderCosts(data) {
    costsData = data;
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
    const periodLabel = costsDays === 0 ? "toàn bộ lịch sử" : costsDays === 1 ? "24 giờ qua" : costsDays + " ngày qua";
    setStatus($("costs-status"), join(
      "Phạm vi: " + periodLabel,
      activeProjectId === "all" ? "mọi dự án" : activeProject()?.name,
      number(summary.total_turns) + " lượt (" + number(summary.model_turns) + " gọi model, " + number(summary.zero_token_turns) + " lọc 0 token)",
      summary.unknown_model_turns ? number(summary.unknown_model_turns) + " lượt chưa có bảng giá" : "",
      missingNote(data)
    ));

    const kpis = [
      {
        label: "Tổng chi phí ước tính",
        value: formatUsd(summary.total_cost_usd) || "$0",
        sub: join(
          "API trực tiếp: " + (formatUsd(summary.api_cost_usd) || "$0"),
          summary.oauth_equivalent_usd > 0 ? "Quy đổi OAuth: " + formatUsd(summary.oauth_equivalent_usd) : ""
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
        value: formatUsd(summary.avg_cost_per_model_turn) || "$0",
        sub: number(summary.model_turns) + " lượt gọi model",
      },
    ];
    $("costs-kpis").replaceChildren(...kpis.map(k => {
      const card = element("article", "cost-kpi");
      card.append(element("span", "cost-kpi-label", k.label), element("strong", "cost-kpi-value", k.value), element("small", "batch-note", k.sub));
      return card;
    }));

    const cost = (turns, usd) => turns || usd ? formatUsd(usd) || "$0" : "—";
    $("costs-project-card").hidden = projects.length < 2;
    $("costs-project-rows").replaceChildren(...projects.map(row => {
      const tr = element("tr");
      const nameCell = element("td");
      const choose = element("button", "text-button", row.project_name);
      choose.type = "button";
      choose.title = "Chỉ xem chi phí của " + row.project_name;
      choose.addEventListener("click", () => {
        selectProject(String(row.project ?? "legacy"));
        $("costs-title").focus();
      });
      nameCell.append(choose);
      if (row.repo) nameCell.append(element("div", "batch-note", row.repo));
      const totalCell = element("td", "num-col");
      totalCell.append(element("strong", "", formatUsd(row.cost_usd) || "$0"));
      const share = summary.total_cost_usd > 0 ? row.cost_usd / summary.total_cost_usd * 100 : 0;
      tr.append(nameCell, element("td", "num-col", number(row.turns) + " (" + number(row.model_turns) + " AI)"),
        ...["gd1", "gd2", "gd3"].map(stage => element("td", "num-col", cost(0, row[stage + "_cost_usd"]))),
        totalCell, element("td", "num-col", decimalFormat.format(share) + "%"));
      return tr;
    }));

    const stageBody = $("costs-stage-rows");
    const stageFoot = $("costs-stage-foot");
    stageBody.replaceChildren(...stages.map(row => {
      const tr = element("tr");
      const nameCell = element("td");
      nameCell.append(element("strong", "", row.stage_label));
      const turnsCell = element("td", "num-col",
        row.zero_token_turns
          ? number(row.turns) + " (" + number(row.model_turns) + " AI · " + number(row.zero_token_turns) + " code)"
          : number(row.turns));
      const inCell = element("td", "num-col cost-mono",
        formatCompactTokens(row.tokens_in) + (row.cache_hit_tokens ? " / " + formatCompactTokens(row.cache_hit_tokens) : ""));
      const outCell = element("td", "num-col cost-mono",
        formatCompactTokens(row.tokens_out) + (row.reasoning_tokens ? " (+" + formatCompactTokens(row.reasoning_tokens) + ")" : ""));
      const apiCell = element("td", "num-col", formatUsd(row.api_cost_usd) || "$0");
      const oauthCell = element("td", "num-col", formatUsd(row.oauth_equivalent_usd) || "$0");
      const totalCell = element("td", "num-col");
      totalCell.append(element("strong", "", formatUsd(row.cost_usd) || "$0"));
      tr.append(nameCell, turnsCell, inCell, outCell, apiCell, oauthCell, totalCell);
      return tr;
    }));
    const footRow = element("tr", "costs-total-row");
    const footLabel = element("td");
    footLabel.append(element("strong", "", costsStage === "all" ? "Tổng cả 3 giai đoạn" : "Tổng phạm vi đang lọc"));
    const footTurns = element("td", "num-col", number(summary.total_turns) + " (" + number(summary.model_turns) + " AI)");
    const footIn = element("td", "num-col cost-mono",
      formatCompactTokens(summary.tokens_in) + (summary.cache_hit_tokens ? " / " + formatCompactTokens(summary.cache_hit_tokens) : ""));
    const footOut = element("td", "num-col cost-mono",
      formatCompactTokens(summary.tokens_out) + (summary.reasoning_tokens ? " (+" + formatCompactTokens(summary.reasoning_tokens) + ")" : ""));
    const footApi = element("td", "num-col", formatUsd(summary.api_cost_usd) || "$0");
    const footOauth = element("td", "num-col", formatUsd(summary.oauth_equivalent_usd) || "$0");
    const footTotal = element("td", "num-col");
    footTotal.append(element("strong", "", formatUsd(summary.total_cost_usd) || "$0"));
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
        const avgCell = element("td", "num-col", formatUsd(row.avg_cost_usd) || "$0");
        avgCell.dataset.label = "TB / lượt gọi";
        const totalCell = element("td", "num-col");
        totalCell.dataset.label = "Ước tính ($)";
        totalCell.append(element("strong", "", formatUsd(row.cost_usd) || "$0"));
        tr.append(nameCell, turnsCell, inCell, outCell, avgCell, totalCell);
        return tr;
      }));
    }

    const ticketSummaryEl = $("costs-ticket-summary");
    if (ticketTotals && ticketTotals.ticket_count) {
      setText(ticketSummaryEl, join(
        number(ticketTotals.ticket_count) + " ticket",
        "Tổng " + (formatUsd(ticketTotals.total_cost_usd) || "$0"),
        "TB " + (formatUsd(ticketTotals.avg_cost_per_ticket) || "$0") + "/ticket"
      ));
    } else {
      setText(ticketSummaryEl, "");
    }
    const ticketBody = $("costs-ticket-rows");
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
        if (row.ticket_url) {
          const gh = element("a", "", row.ticket_label);
          gh.href = row.ticket_url;
          gh.target = "_blank";
          gh.rel = "noopener noreferrer";
          tCell.append(gh);
        } else {
          tCell.append(element("strong", "", row.ticket_label));
        }
        if (projectName(row)) tCell.append(" ", element("span", "proj-tag", projectName(row)));
        const subBits = element("div", "batch-note");
        subBits.append(dateTime(row.latest_ts));
        if (row.latest_run_id != null) {
          subBits.append(" · ");
          const runLink = element("a", "", "lượt " + runNumber(row.latest_run_id));
          runLink.href = "#run-" + row.latest_run_id;
          subBits.append(runLink);
        }
        tCell.append(subBits);
        const stageCells = ["gd1", "gd2", "gd3"].map(stage => element("td", "num-col", row[stage + "_turns"]
          ? number(row[stage + "_turns"]) + " lượt · " + (formatUsd(row[stage + "_cost_usd"]) || "$0") : "—"));
        const tokCell = element("td", "num-col cost-mono",
          formatCompactTokens(row.total_tokens_in) + " / " + formatCompactTokens(row.total_cache_hit_tokens) + " / " + formatCompactTokens(row.total_tokens_out));
        const sumCell = element("td", "num-col");
        sumCell.append(element("strong", "", formatUsd(row.total_cost_usd) || "$0"));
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
        const rateText = row.rate_in == null
          ? "Chưa có bảng giá"
          : "$" + row.rate_in + " / $" + row.rate_cache + " / $" + row.rate_out
            + (row.off_peak_multiplier !== 1 ? " (Off-Peak 0.5×)" : "");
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
        costCell.append(element("strong", "", formatUsd(row.cost_usd, row.billing_mode) || "$0"));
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
        if (row.run_id != null) {
          const link = element("a", "", runNumber(row.run_id) + " · " + row.activity_label);
          link.href = "#run-" + row.run_id;
          actCell.append(link);
        } else {
          actCell.append(element("strong", "", row.activity_label));
        }
        if (projectName(row)) actCell.append(" ", element("span", "proj-tag", projectName(row)));
        if (row.model_calls) actCell.append(element("div", "batch-note", join(number(row.model_calls) + " lần gọi", duration(row.latency_ms))));
        const modelCell = element("td");
        modelCell.dataset.label = "Model";
        modelCell.append(
          element("code", "", row.model || "Code (0 token)"),
          element("div", "batch-note", join(row.platform_label || row.provider, row.peak === true ? "Peak" : row.peak === false ? "Off-Peak 0.5×" : ""))
        );
        const resCell = element("td", "", join(row.final_state, row.decision_rule, row.ticket_ref));
        resCell.dataset.label = "Kết quả / Ticket";
        const tokCell = element("td", "num-col cost-mono",
          row.tokens_in || row.tokens_out
            ? formatCompactTokens(row.tokens_in) + " / " + formatCompactTokens(row.cache_hit_tokens) + " / " + formatCompactTokens(row.tokens_out)
            : "0");
        tokCell.dataset.label = "Token (In / Cache / Out)";
        const costCell = element("td", "num-col");
        costCell.dataset.label = "Ước tính ($)";
        costCell.append(
          element("strong", "", formatUsd(row.cost_usd, row.billing_mode) || "$0"),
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
    costsRequest?.abort();
    const controller = new AbortController();
    costsRequest = controller;
    setStatus($("costs-status"), "Đang tải thống kê chi phí…");
    try {
      const response = await request("/api/costs?" + projectQuery(new URLSearchParams({ days: costsDays, stage: costsStage })), {
        signal: AbortSignal.any([controller.signal, AbortSignal.timeout(15000)]),
      });
      if (!response || controller.signal.aborted) return;
      if (!response.ok) throw new Error();
      const data = await response.json();
      if (controller.signal.aborted) return;
      renderCosts(data);
    } catch {
      if (!controller.signal.aborted) setStatus($("costs-status"), "Không tải được dữ liệu chi phí. Nhấn Làm mới để thử lại.");
    } finally {
      if (costsRequest === controller) costsRequest = null;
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
  const agentTyping = () => $("agent-confirm")?.value || $("agent-answer") && $("agent-answer") === document.activeElement;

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

  /** What a picker offers for one id of the server: "claude:claude-opus-5-6" belongs to Claude, a bare name to Codex. */
  function modelEntry(id, efforts) {
    const end = id.indexOf(":");
    return { key: id, vendor: end < 1 ? "codex" : id.slice(0, end), name: id.slice(end + 1), efforts };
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
        const text = normalizeSearch([entry.name, vendorLabel(entry.vendor), entry.note, entry.key].join(" "));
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
        if (entry.missing) row.setAttribute("aria-disabled", "true");
        if (entry.vendor) row.append(vendorIcon(entry.vendor));
        row.append(element("span", "model-name", entry.typed ? "Dùng ID “" + entry.name + "”" : entry.name + (entry.missing ? lost : "")));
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
      if (!entry || entry.missing) return;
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
        return entry ? !entry.missing && (!entry.efforts.length || entry.efforts.includes(value.effort)) : Boolean(empty);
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
  const stages = ["analysis", "execution"];
  const spares = ["analysis_fallback", "execution_fallback"];
  const modelsDialog = $("models-confirm");
  const modelsPassword = $("models-password");
  const modelUnits = new Map();
  let modelState = null, modelTimer = null, modelRequest = 0;
  let modelRun = null, modelsPending = null, modelsNotice = null;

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
      result.dataset.tone = tone;
      setStatus(result, text && group.length > 1 ? spec.short + ": " + text : text);
    }

    function fill(values) {
      for (const key of keys) pickers[key].update(unit.entries(key), values[key], unit.complete?.(values[key].key) ?? true);
    }

    unit.values = () => pick(key => pickers[key].value);
    unit.changes = () => !unit.saved || !unit.ready ? [] : keys.filter(key => !same(pickers[key].value, unit.saved[key]))
      .map(key => ({ label: title + " · " + spec.slots[key].label, from: pickers[key].describe(unit.saved[key]), to: pickers[key].describe() }));
    unit.problem = () => !keys.every(key => pickers[key].valid()) ? "Hãy chọn lại model ở " + title + "." : unit.conflict?.() ?? "";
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
      const next = unit.read(data);
      const before = unit.saved, draft = unit.changes().length ? unit.values() : null;
      block.hidden = false;
      Object.assign(unit, { ready: false, warning: "Chưa đọc được cấu hình. Hệ thống sẽ tự đọc lại." }, next);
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
      for (const key of keys) {
        const off = unit.off?.(key) ?? "";
        pickers[key].disabled = !unit.ready || unit.running || Boolean(off);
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
      if (name === microbigName) openModelsDialog("check", [unit]);
      else {
        const usable = group.filter(one => one.ready && !one.idle?.()), changed = usable.filter(one => one.changes().length);
        void runModels("check", changed.length ? changed : usable, "");
      }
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
    bar.dataset.tone = modelRun ? "" : modelsNotice?.tone ?? (problem ? "warning" : "");
    setText($("models-bar-text"), modelRun ? (action === "check" ? "Đang chạy thử " : action === "rollback" ? "Đang quay về · " : "Đang chạy thử và lưu ")
        + (units.length > 1 ? at + 1 + "/" + units.length + " · " : "") + units[at].title + "…"
      : modelsNotice?.text ?? join(count + " thay đổi chưa lưu", problem));
    $("models-discard").hidden = $("models-save").hidden = Boolean(modelRun) || !count;
    $("models-save").disabled = Boolean(problem);
  }

  function openModelsDialog(action, units) {
    if (modelsBlocked() || modelsDialog.open) return;
    const saving = action === "set", own = units.some(unit => unit.name === microbigName);
    modelsPending = { action, units, refs: new Map(units.map(unit => [unit, unit.previousRef])) };
    setText($("models-confirm-title"), saving ? "Lưu thay đổi model" : (action === "check" ? "Chạy thử " : "Quay về lần lưu trước · ") + units[0].title);
    $("models-confirm-list").replaceChildren(...units.flatMap(unit => saving ? [...unit.changes(), ...(unit.extra?.() ?? [])]
      : [{ label: unit.title, to: action === "check" ? unit.tried().map(key => unit.describe(key)).join(" / ")
        : unit.previousLabel || "Cặp model của lần lưu trước" }]).map(({ label, from, to }) => {
      const row = element("li");
      const line = element("p");
      row.append(element("strong", null, label), line);
      if (from) line.append(element("span", null, from), " → ");
      line.append(element("b", null, to));
      return row;
    }));
    setText($("models-confirm-note"), action === "rollback" ? "Quay về ngay, không chạy thử lại."
      : action === "check" ? "Chạy thử dùng dữ liệu mẫu và có thể tốn hạn mức. Cấu hình đang dùng giữ nguyên."
      : (units.some(unit => unit.name !== microbigName) ? "Model của Listener được chạy thử trước, không đạt thì giữ cấu hình cũ. " : "")
        + (own ? "Model GĐ2 và GĐ3 được lưu ngay rồi chạy thử sau. " : "") + "Chỉ chạy thử ô bạn vừa đổi, có thể tốn hạn mức.");
    setText($("models-confirm-ok"), saving ? "Chạy thử và lưu" : action === "check" ? "Chạy thử" : "Quay về");
    modelsPassword.value = "";
    modelsSending(false);
    modelsDialog.showModal();
    modelsPassword.focus();
  }

  function modelsSending(sending, error = "") {
    $("models-confirm-ok").disabled = modelsPassword.disabled = sending;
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
  async function runModels(action, units, password, refs = null) {
    if (modelsBlocked()) return;
    const run = modelRun = { action, units, at: 0, password };
    const verb = { set: "lưu", check: "chạy thử", rollback: "quay về" }[action];
    const stop = ["reauth_failed", "locked", "rate_limited", "csrf", "unknown", "helper_unavailable", "write_not_ready", "left"];
    let done = 0, last = null;
    modelsNotice = null;
    for (; run.at < units.length; run.at++) {
      const unit = units[run.at];
      unit.running = true;
      paintModels();
      last = await unit.send(unit, action, run.password, refs?.get(unit));
      if (modelRun !== run) return;
      unit.running = false;
      if (last.ok) done++;
      else if (stop.includes(last.code)) break;
    }
    run.password = "";
    modelRun = null;
    if (modelsDialog.open && !last.ok && ["reauth_failed", "locked"].includes(last.code)) {
      units[0].show("", "");
      modelsSending(false, last.message);
      modelsPassword.value = "";
      modelsPassword.focus();
    } else {
      closeModelsDialog();
      const left = units.length - done;
      modelsNotice = { tone: left ? "danger" : "ok", text: left
        ? (done ? "Đã " + verb + " " + done + " nhóm. " : "") + left + " nhóm chưa " + verb + " được. Xem lý do ở từng nhóm."
        : "Đã " + verb + " xong " + units.map(unit => unit.title).join(", ") + "." };
      if (action === "check") modelsNotice = null;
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
    const seq = ++modelRequest;
    clearTimeout(modelTimer);
    try {
      const response = await request(modelPath, { method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": modelState.csrf_token },
        body: JSON.stringify({ action, selected, ...(only ? { only } : {}), revision: modelState.revision, catalog: modelState.catalog, confirm_password: password }) });
      if (!response || seq !== modelRequest) return { ok: false, code: "left" };
      const reply = await response.json();
      if (seq !== modelRequest) return { ok: false, code: "left" };
      if (response.ok && reply.accepted) return { ok: true };
      const retry = Number.isFinite(reply.retry_after) ? " Thử lại sau " + time(Date.now() / 1000 + reply.retry_after) + "." : "";
      return response.status === 409 ? { ok: false, code: "changed", message: "Cấu hình đã thay đổi hoặc đang có lượt chạy thử khác. Đã tải lại." }
        : { ok: false, code: reply.error ?? "", message: reply.error === "locked" ? codexModelErrors.locked + retry
          : response.status === 401 ? secretErrors.reauth_failed
          : response.status === 429 ? "Quá nhiều yêu cầu. Thử lại sau ít phút." : "Máy chủ chưa nhận lựa chọn này. Hãy tải lại rồi thử lại." };
    } catch {
      return { ok: false, code: "unknown", message: "Chưa xác nhận được kết quả. Hãy xem lại lựa chọn đang dùng trước khi thử tiếp." };
    }
  }

  async function sendMicrobig(unit, action, password) {
    const selected = action === "rollback" ? modelState.previous : unit.write(unit.values());
    const tried = unit.changes().length ? unit.tried() : null;
    unit.show("busy", action === "check" ? "Đang gửi yêu cầu chạy thử…" : "Đang lưu…");
    const outcome = await postMicrobig({ set: "save", rollback: "restore", check: "check" }[action], password, selected, action === "check" && tried?.length ? tried : null);
    if (outcome.code === "left") return outcome;
    if (outcome.ok) closeModelsDialog();
    unit.show(outcome.ok ? "success" : "danger", outcome.message ?? (action === "check" ? "" : "Đã lưu. Áp dụng từ lần phân tích tiếp theo."));
    await loadMicrobigModels();
    if (action === "set" && outcome.ok && modelState && tried?.length) {
      const trial = await postMicrobig("check", password, selected, tried);
      if (trial.code === "left") return trial;
      if (!trial.ok) unit.show("warning", "Đã lưu. Chưa chạy thử được, hãy bấm Chạy thử sau ít phút.");
      await loadMicrobigModels();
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
    return [tone, problem ? "Chạy thử chưa thành công: " + (check.model ? modelName(check.model) + " " : "") + problem + rest + "."
      : states[check.state] + (tried === describeStages(modelState.selected) ? "." : " · " + tried + ".")];
  }

  function describeStages(pair) {
    return stages.map((key, index) => ["Phân tích ", "Sửa lỗi "][index] + describeModel(pair[key])
      + (pair[spares[index]] ? ", dự phòng " + describeModel(pair[spares[index]]) : "")).join(" · ");
  }

  /** The models of the connected providers are also offered by the units of the bot. */
  function refillVendors() {
    for (const unit of modelUnits.values()) if (unit.name !== microbigName) unit.refill();
  }

  async function loadMicrobigModels() {
    const seq = ++modelRequest;
    clearTimeout(modelTimer);
    const fresh = () => seq === modelRequest && active && view === "secrets";
    const unit = modelUnits.get(microbigName);
    let wait = 30000;
    try {
      const response = await request(modelPath);
      if (!response || !fresh()) return;
      const data = await response.json();
      if (!fresh()) return;
      if (!response.ok) throw new Error();
      if (!data.configured) {
        modelState = null;
        unit.block.hidden = true;
        refillVendors();
        return;
      }
      modelState = data;
      unit.update(data);
      if (data.check) unit.show(...microbigCheck(data.check));
      refillVendors();
      wait = ["pending", "running"].includes(data.check?.state) ? 5000 : 60000;
    } catch {
      if (!fresh()) return;
      unit.update(null);
    }
    paintModels();
    modelTimer = setTimeout(loadMicrobigModels, wait);
  }

  /** The unsaved choices stay while the Owner looks at another page. The password never does. */
  function leaveModels() {
    modelRequest++;
    clearTimeout(modelTimer);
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
    modelState = null;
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
      return [...(flash ? [{ key: flashModel, vendor: "deepseek", name: ownFlash[key], note: "DeepSeek · khóa của bot", efforts: [] }] : []),
        ...modelEntries().filter(entry => allowed.includes(entry.vendor === "codex" ? "app_server" : "vendor"))];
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
    idle: () => ["pending", "running"].includes(modelState?.check?.state),
    read(data) {
      if (!data) return null;
      const value = pair => Object.fromEntries([...stages, ...spares].map(key => [key, { key: pair[key]?.model ?? "", effort: pair[key]?.effort ?? null }]));
      const usable = data.previous && Object.values(data.previous).every(choice => !choice || data.options[choice.model]?.includes(choice.effort));
      return { ready: Boolean(data.catalog), saved: value(data.selected), previousRef: usable ? data.revision : null,
        previousLabel: usable && describeStages(data.previous),
        warning: !data.catalog ? "Chưa có danh sách model. Hệ thống sẽ tự đọc lại."
          : data.shared ? "" : "Chưa dùng chung: GĐ2 của Dự án hiện tại vẫn theo cấu hình cũ, đi cùng model đọc tin. Chọn dự phòng rồi lưu một lần để áp dụng cho mọi dự án." };
    },
    extra: () => modelState?.shared ? [] : [{ label: "GĐ2 của Dự án hiện tại", from: "Cấu hình cũ", to: "Dùng chung dòng này" }],
    painted(blocked) {
      if (!this.adopt) return;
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
    const { action, units, refs } = modelsPending;
    const password = modelsPassword.value;
    modelsSending(true);
    void runModels(action, units, password, refs);
  });
  $("models-confirm-cancel").addEventListener("click", closeModelsDialog);
  modelsDialog.addEventListener("close", () => { if (!modelsDialog.open) closeModelsDialog(); });

  for (const id of ["project-credential", "project-ops", "batch-scope", "vendors-provider"]) wrapControl($(id));

  // Other Agent CLIs for Microbig. The server signs in; this page opens the link, takes the code and shows where it stands.
  const vendorPath = "/api/agent-reports/vendors";
  const vendorTools = $("vendors-tools");
  const vendorEnded = job => !job || ["done", "failed", "cancelled"].includes(job.phase);
  let vendorState = null, vendorsOpen = false, vendorForm = null, vendorTimer = null, vendorRequest = 0, vendorRows = "", vendorShown = "", vendorChoices = "";

  /** The block opens in the row of its vendor. A provider without a row of its own uses the one with the list. */
  function placeVendorTools(name) {
    const row = $("vendors-list").querySelector(`li[data-vendor="${name}"]`) || $("vendors-other");
    if (vendorTools.parentElement !== row) row.append(vendorTools);
  }

  function vendorMessage(text, tone = "") {
    $("vendors-message").dataset.tone = tone;
    setStatus($("vendors-message"), text);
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
      if (job.phase === "done" && !first) loadMicrobigModels();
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
      const badge = element("span", "badge", busy ? "Đang kết nối" : vendor.connected ? "Đã kết nối" : "Chưa kết nối");
      badge.dataset.tone = busy ? "warn" : vendor.connected ? "ok" : "";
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
    const seq = ++vendorRequest;
    clearTimeout(vendorTimer);
    const fresh = () => seq === vendorRequest && active && view === "secrets";
    let wait = 0;
    try {
      const response = await request(vendorPath);
      if (!response || !fresh()) return;
      const data = await response.json();
      if (!fresh()) return;
      if (!response.ok) throw new Error();
      if (!data.configured) { stopVendors(); return; }
      renderVendors(data);
      if (!vendorEnded(data.job)) wait = 1500;
    } catch {
      if (!fresh()) return;
      vendorsOpen = true;
      showProviders();
      vendorMessage("Chưa hỏi được máy chủ về các vendor. Hệ thống sẽ tự thử lại.", "danger");
      wait = 5000;
    }
    if (wait) vendorTimer = setTimeout(loadVendors, wait);
  }

  async function sendVendor(body, control) {
    const seq = ++vendorRequest;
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
  const agentCarries = item => Boolean(delivery && !delivery.stale)
    && deliveryTickets().some(t => t.number === item.number && t.actions.includes("execute"));

  // --- live progress of the Agent, the same view GĐ2 has ---------------------------
  const agentPhases = ["Chuẩn bị", "Tái hiện lỗi", "Sửa mã", "Kiểm chứng", "PR & CI", "Merge", "Triển khai",
    "Kiểm website", "Trả lời"];
  const analysisPhases = ["Tạo ticket", "Phân tích", "Tái hiện lỗi", "Ghi ticket", "Bạn duyệt"];
  const runningStates = new Set(["running", "publishing"]);
  const progressWords = new Map([["running", "Đang chạy"], ["publishing", "Đang ghi ticket"], ["published", "Hoàn tất"],
    ["done", "Hoàn tất"], ["failed", "Đã dừng"], ["queued", "Đang chờ"]]);
  const agentReasons = new Map([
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

  // Where the ticket is: [step, how it stands]. GĐ3's own state decides once there is a patch.
  function agentStep(progress, state, ticket) {
    const where = ticket?.state || "";
    if (["replied", "self_replied", "skipped"].includes(where)) return [agentPhases.length, "done"];
    const how = ticket && !ticket.paused && stateInfo(ticket).tone === "danger" ? "failed"
      : ticket && stateInfo(ticket).who === "owner" ? "wait" : "active";
    if (where.startsWith("reply") || where === "content_wait") {
      const live = ticket.live?.status;
      if (where === "content_wait" || ticket.reason === "agent_checking" || live === "requested") return [7, "active"];
      return ticket.agent && live && live !== "fixed" ? [7, "failed"] : [8, how];
    }
    if (where.startsWith("deploy")) return [6, how];
    if (where.startsWith("merg")) return [5, how];
    if (/^(pr_|ci_|patch_|approval_)/.test(where)) return [4, how];
    const index = { prepare: 0, reproduce: 1, fix: 2, prove: 3, check: 3, done: 4 }[progress?.stage] ?? 0;
    const stopped = progress?.status === "failed" || ["execution-failed", "stale"].includes(state) || where === "rejected";
    return [index, stopped ? "failed" : "active"];
  }

  function analysisStep(progress, state, idle) {
    const done = ["published", "done"].includes(progress?.status);
    if (done) return state === "awaiting-approval" || idle ? [4, "wait"] : state === "gd2-unclear" ? [4, "failed"]
      : ["waiting-gd2", "waiting-model", "running"].includes(state) ? [4, "active"] : [5, "done"];
    const index = progress?.status === "publishing" || progress?.stage === "publish" ? 3
      : progress?.evidence_count > 0 || /^browser_|^write_result$|^wrapup$/.test(progress?.last_action || "") ? 2 : 1;
    return [index, { failed: "failed", queued: "wait" }[progress?.status] || "active"];
  }

  function renderStepper(labels, [current, how]) {
    const wrap = element("div", "gd2-visual");
    const stepper = element("ol", "gd2-stepper");
    stepper.dataset.steps = String(labels.length);
    stepper.setAttribute("aria-label", "Tiến trình");
    labels.forEach((label, index) => {
      const state = index < current ? "done" : index === current ? how : "pending";
      const item = element("li", "gd2-step");
      item.dataset.state = state;
      if (index === current) item.setAttribute("aria-current", "step");
      const dot = element("span", "gd2-step-dot", state === "done" ? "✓" : state === "failed" ? "!" : String(index + 1));
      item.append(dot, element("span", "gd2-step-label", label));
      stepper.append(item);
    });
    const percent = Math.min(100, Math.round((current + (how === "done" ? 0 : .5)) / labels.length * 10) * 10);
    const track = element("div", "gd2-bar-track");
    track.setAttribute("role", "progressbar");
    track.setAttribute("aria-label", "Tiến độ");
    track.setAttribute("aria-valuemin", "0");
    track.setAttribute("aria-valuemax", "100");
    track.setAttribute("aria-valuenow", String(percent));
    const fill = element("div", "gd2-bar-fill");
    fill.dataset.state = how;
    fill.dataset.pct = String(percent);
    track.append(fill);
    wrap.append(stepper, track);
    return wrap;
  }

  function traceStep(step, stage) {
    const tool = step.kind === "tool", message = step.kind === "message";
    const item = element("li", tool ? "step tool" + (step.status === "failed" ? " tool-fail" : step.status === "running" ? " tool-run" : "")
      : message ? "step msg-step" : "step think");
    item.dataset.kind = tool ? "tool" : "thinking";
    const meta = join(tool && step.status === "running" ? "đang chạy…" : "", tool && step.duration_ms ? duration(step.duration_ms) : "",
      tool && step.exit_code != null ? "exit " + step.exit_code : "", tool ? step.error : "", step.ts ? time(step.ts) : "");
    item.append(element("span", "kind", tool ? "Công cụ" : message ? "Kết luận" : step.subtype === "reasoning" ? "Suy luận" : "Thinking"),
      element("span", "lbl", tool ? step.tool || "tool" : message ? "Tổng kết phiên" : "Kế hoạch & suy luận"),
      element("span", "sub", " " + meta));
    const part = (name, value, label, options) => {
      const node = codeBlock(value, label, options);
      if (node.tagName === "DETAILS") node.dataset.key = stage + "-" + step.seq + "-" + name;
      else node.classList.add("gd2-step-prose");
      item.append(node);
    };
    if (tool) {
      if (step.summary) item.append(element("div", "gd2-step-summary", step.summary));
      if (step.args) part("args", step.args, "Tham số", { collapsed: true });
      if (step.result) part("result", step.result, "Kết quả", { collapsed: true });
    } else if (step.text) {
      part("text", step.text, message ? "Nội dung kết luận" : "Nội dung thinking", { prose: true, collapsed: step.text.length > 700 });
    }
    return item;
  }

  function renderTrace(panel, progress, stage) {
    const steps = progress.trace_steps;
    if (!steps.length) return null;
    const rounds = new Map();
    for (const step of steps) rounds.set(step.round || 1, [...(rounds.get(step.round || 1) || []), step]);
    const tools = steps.filter(step => step.kind === "tool").length;
    const section = element("div", "gd2-trace");
    const head = element("div", "gd2-trace-head");
    const filters = element("div", "gd2-trace-filters");
    head.append(element("strong", "", "Chi tiết các vòng xử lý (" + number(rounds.size) + " vòng · " + number(tools) + " công cụ · "
      + number(steps.length - tools) + " thinking)"), filters);
    section.append(head);
    const apply = (mode, opened) => {
      panel.dataset.filter = mode;
      for (const button of filters.children) button.setAttribute("aria-pressed", String(button.dataset.mode === mode));
      for (const round of section.querySelectorAll(".gd2-round")) {
        let shown = 0;
        for (const item of round.querySelectorAll("li[data-kind]")) {
          item.hidden = mode !== "all" && item.dataset.kind !== mode;
          if (!item.hidden) shown += 1;
        }
        round.hidden = shown === 0;
        if (opened && mode !== "all" && shown) round.open = true;
      }
    };
    for (const [mode, label, count] of [["all", "Tất cả", steps.length], ["tool", "Công cụ", tools], ["thinking", "Thinking", steps.length - tools]]) {
      const button = element("button", "chip gd2-filter-chip", label + " (" + number(count) + ")");
      button.type = "button";
      button.dataset.mode = mode;
      button.dataset.key = stage + "-filter-" + mode;
      button.addEventListener("click", () => apply(mode, true));
      filters.append(button);
    }
    const last = Math.max(...rounds.keys());
    for (const [index, items] of [...rounds].sort((a, b) => a[0] - b[0])) {
      const used = items.filter(step => step.kind === "tool");
      const failed = used.filter(step => step.status === "failed").length;
      const thinking = items.filter(step => step.kind !== "tool");
      const round = element("details", "gd2-round");
      round.dataset.key = stage + "-round-" + index;
      round.open = rounds.size === 1 || index === last && !["published", "done"].includes(progress.status);
      const summary = element("summary");
      summary.append(element("span", "gd2-round-title", "Vòng " + number(index)),
        element("span", "gd2-round-meta" + (failed ? " has-error" : ""), join(
          thinking.length ? thinking.every(step => step.kind === "message") ? "Kết luận" : number(thinking.length) + " thinking" : "",
          used.length ? number(used.length) + " công cụ" : "", failed ? number(failed) + " lỗi" : "")),
        element("span", "gd2-round-preview", thinking[0]?.summary || join(used[0]?.tool, used[0]?.summary)));
      const list = element("ol", "steps gd2-round-steps");
      list.append(...items.map(step => traceStep(step, stage)));
      round.append(summary, list);
      section.append(round);
    }
    apply(panel.dataset.filter || "all", false);
    return section;
  }

  const progressElapsed = progress => {
    const end = runningStates.has(progress.status) || !progress.finished_at ? Date.now() / 1000 : progress.finished_at;
    const quiet = Date.now() / 1000 - progress.updated_at;
    const minutes = Math.max(0, Math.round((end - progress.started_at) / 6) / 10);
    return join(number(minutes) + " phút", "cập nhật " + time(progress.updated_at),
      runningStates.has(progress.status) && quiet > 1200 ? "không có tin mới " + number(Math.round(quiet / 60)) + " phút" : "");
  };

  function progressNodes(panel, stage, progress) {
    const running = runningStates.has(progress.status);
    const head = element("div", "gd2-progress-head");
    const pill = element("span", "gd2-pill");
    pill.dataset.status = progress.status;
    if (running) pill.append(element("span", "gd2-pulse-dot"));
    const work = stage === "gd2" ? "GĐ2" : { repair: "Sửa lỗi CI", live: "Kiểm website thật" }[progress.intent] || "GĐ3";
    pill.append(work + " · " + (progressWords.get(progress.status) || progress.status));
    head.append(pill, element("strong", "gd2-current-step", join(
      progress.turn ? number(progress.turn) + " vòng" : "", progress.tool_calls_count ? number(progress.tool_calls_count) + " công cụ" : "",
      running ? progress.last_detail || progress.last_action : progress.verdict)));
    const kv = element("dl", "kv gd2-kv");
    const elapsed = element("dd", "", progressElapsed(progress));
    elapsed.dataset.elapsed = stage;
    const tokens = value => value >= 1e6 ? (value / 1e6).toFixed(2) + "M" : value >= 1e4 ? (value / 1e3).toFixed(1) + "K" : number(value);
    for (const [name, value] of [["Model", join(progress.provider, progress.model) || "Chưa gán"],
      ["Ảnh evidence", number(progress.evidence_count) + " ảnh"], ["Thời gian", elapsed],
      ["Token", tokens(progress.usage.tokens_in) + " → " + tokens(progress.usage.tokens_out)]]) {
      kv.append(element("dt", "", name), value instanceof Node ? value : element("dd", "", value));
    }
    const nodes = [head, kv], waits = progress.status === "queued";
    if (progress.error || progress.result_summary || waits) {
      const banner = element("div", "gd2-feedback-banner");
      banner.dataset.tone = progress.error ? "error"
        : waits || /không tái hiện|chưa|vẫn còn/i.test(progress.verdict) ? "warn" : "ok";
      banner.append(element("strong", "", progress.error ? "Lý do dừng" : waits ? "Lý do chờ" : "Kết quả " + work),
        progress.error || waits ? element("p", "gd2-summary", progress.error ? reasonText(progress.error) : progress.last_detail)
          : resultSummary(progress.result_summary));
      nodes.push(banner);
    }
    nodes.push(renderTrace(panel, progress, stage));
    return nodes.filter(Boolean);
  }

  function paintProgress(panel, data) {
    const ticket = [deliveryTicket, ...deliveryTickets()].find(item => item?.number === data.number);
    const key = JSON.stringify([data, ticket?.state, ticket?.reason, ticket?.paused, ticket?.live, deliveryReports.find(r => r.number === data.number)?.state]);
    for (const node of panel.querySelectorAll("[data-elapsed]")) {
      if (data[node.dataset.elapsed]) setText(node, progressElapsed(data[node.dataset.elapsed]));
    }
    if (panel.progressKey === key) return;
    panel.progressKey = key;
    const opened = new Map([...panel.querySelectorAll("details[data-key]")].map(node => [node.dataset.key, node.open]));
    const active = document.activeElement;
    const focused = panel.contains(active) ? active.dataset.key || active.closest("details[data-key]")?.dataset.key : null;
    const fixing = data.gd3 || ["queued", "executing", "execution-failed", "review-ready"].includes(data.state);
    const nodes = [element("h3", "", "Tiến trình"),
      fixing ? renderStepper(agentPhases, agentStep(data.gd3, data.state, ticket))
        : renderStepper(analysisPhases, analysisStep(data.gd2, data.state, deliveryReports.find(r => r.number === data.number)?.idle))];
    if (data.gd3) nodes.push(...progressNodes(panel, "gd3", data.gd3));
    else if (fixing) nodes.push(element("p", "agent-note", "Agent sẽ bắt đầu khi có lượt trống."));
    if (data.gd2 && fixing) {
      const earlier = element("details", "gd2-earlier");
      earlier.dataset.key = "gd2-all";
      earlier.append(element("summary", "", "Phiên phân tích GĐ2"), ...progressNodes(panel, "gd2", data.gd2));
      nodes.push(earlier);
    } else if (data.gd2) nodes.push(...progressNodes(panel, "gd2", data.gd2));
    panel.replaceChildren(...nodes);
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
  // One for the report page, one for the PR and reply pages.
  const agentProgress = progressPanel(), deliveryProgress = progressPanel();
  let progressTimer;
  let progressRequest = 0;

  function showProgress(panel, issue, followed) {
    if (panel.dataset.issue !== String(issue)) {
      panel.dataset.issue = String(issue);
      panel.progressKey = "";
      panel.replaceChildren(element("p", "agent-note", "Đang tải tiến trình…"));
    }
    panel.hidden = !followed;
    return panel;
  }

  async function pollProgress() {
    clearTimeout(progressTimer);
    const id = ++progressRequest;
    const panel = delivery && deliveryInDetail() ? deliveryProgress : agentProgress;
    const issue = panel.dataset.issue;
    if (!active || view !== "agents" || document.hidden || panel.hidden || !panel.isConnected) return;
    let wait = 5000;
    try {
      const response = await request("/api/agent-reports/" + issue + "/progress");
      if (id !== progressRequest || !response) return;
      if (!response.ok) throw new Error();
      const data = await response.json();
      if (id !== progressRequest || panel.dataset.issue !== issue) return;
      paintProgress(panel, data);
      wait = [data.gd2, data.gd3].some(item => runningStates.has(item?.status)) ? 2000 : 0;
      // The report moved on: load it now, unless a password is being typed.
      if (panel === agentProgress && agentItem?.number === data.number && agentItem.state !== data.state && !agentTyping()) {
        void refreshAgentReports();
        return;
      }
    } catch {
      // The next round reads it again; the page keeps what it last knew.
    }
    if (id === progressRequest && wait) progressTimer = setTimeout(pollProgress, wait);
  }

  function jobImages(item, names) {
    const grid = element("div", "agent-shots");
    for (const [name, title] of names) {
      const figure = element("figure"), link = element("a"), image = element("img");
      image.alt = title;
      image.src = "/api/agent-reports/" + item.number + "/" + name + ".png";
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
  function agentWork(item) {
    const work = item.agent;
    const nodes = [];
    for (const [title, value] of [["Nguyên nhân", work.cause], ["Đã sửa", work.change]]) {
      if (value) nodes.push(element("h3", "", title), element("p", "", value));
    }
    const shots = [["before", "Trước khi sửa"], ["after", "Sau khi sửa"]].filter(([name]) => work.images.includes(name));
    if (shots.length) nodes.push(element("h3", "", "Ảnh cùng một tình huống" + (work.page ? " · " + work.page : "")), jobImages(item, shots));
    if (work.steps.length) {
      const steps = element("ol", "agent-steps");
      steps.append(...work.steps.map(step => element("li", "", step)));
      nodes.push(element("h3", "", "Các bước tái hiện"), steps);
    }
    if (work.checks.length) {
      nodes.push(element("h3", "", "Kiểm thử hệ thống đã chạy"),
        checkList(work.checks.map(check => [check.ok ? "pass" : "fail", check.name, number(check.seconds) + " giây"])));
    }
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
  function approvalText(item) {
    return !agentCarries(item)
      ? "Agent chỉ sửa các tệp đã nêu trên bản sao riêng và kiểm tra bản vá. Website và GitHub giữ nguyên."
      : item.native
      ? "Bạn cho phép một lần: Agent tái hiện lại lỗi, sửa các tệp đã nêu, chụp ảnh trước và sau, chạy kiểm thử rồi tạo PR vào main; "
        + "nếu CI lỗi thì sửa tiếp tối đa 2 lượt. Bạn merge PR. Khi triển khai xong, Agent mở lại website thật để xác nhận, "
        + "rồi hệ thống tự trả lời tin gốc trên Telegram. Bạn xem và sửa được câu này trước đó."
      : "Bạn cho phép một lần: Agent sửa các tệp đã nêu, commit và tạo PR vào main; nếu CI lỗi thì sửa tiếp tối đa 2 lượt. "
        + "Bạn merge PR. Khi GitHub Actions triển khai xong, hệ thống tự trả lời tin gốc trên Telegram bằng câu Agent soạn. "
        + "Bạn xem và sửa được câu này trước đó.";
  }

  /** The words for GĐ2 with answers to pick from. What is written is kept by ticket until it is sent. */
  function answerField(item, onlyAnswer, id) {
    const title = element("label", "", onlyAnswer ? "Câu trả lời hoặc chỉ dẫn của bạn" : "Muốn chỉnh? Ghi chỉ dẫn để GĐ2 phân tích lại (không bắt buộc)");
    const answer = element("textarea");
    answer.id = title.htmlFor = id;
    answer.rows = onlyAnswer ? 5 : 3;
    answer.maxLength = 2000;
    answer.placeholder = onlyAnswer ? "Ví dụ: Duyệt mẫu hiện tại cho cả 27 sản phẩm. Design giao ảnh tách nền." : "Ví dụ: Giữ nguyên tiêu đề, chỉ đổi màu nút.";
    answer.value = agentNotes.get(item.number) || "";
    answer.addEventListener("input", () => agentNotes.set(item.number, answer.value));
    const nodes = [title, answer];
    const ready = [...(item.plan?.options || []), ...(!onlyAnswer ? [] : item.gd2_state === "failed"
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
          agentNotes.set(item.number, answer.value);
          answer.focus();
        });
        picks.append(pick);
      }
      nodes.unshift(element("p", "agent-note", "Bấm để chọn, sửa lại được trong ô bên dưới:"), picks);
    }
    return { answer, nodes };
  }

  const answerNote = "Câu trả lời vào thẳng hồ sơ của Agent, không gửi lên Telegram. GĐ2 chạy lại sau khoảng một phút, rồi đề xuất mới chờ bạn duyệt.";

  function agentDecision(item) {
    const canApprove = item.actions.includes("approve");
    const carries = canApprove && agentCarries(item);
    const onlyAnswer = !item.actions.length;
    const actions = item.answerable ? [...item.actions, "answer"] : item.actions;
    const block = agentBlock((canApprove ? "Duyệt đề xuất #" : onlyAnswer ? "Trả lời GĐ2 #" : "Cập nhật đề xuất #") + item.number, []);
    block.classList.add("agent-approval");
    block.append(element("p", "agent-note", onlyAnswer ? answerNote : canApprove ? approvalText(item)
      : "Cần phân tích lại trước khi duyệt. Agent sẽ dừng ở đề xuất mới."));
    let answer = null;
    if (item.answerable) {
      const field = answerField(item, onlyAnswer, "agent-answer");
      answer = field.answer;
      block.append(...field.nodes);
    }
    const ask = element("div", "delivery-field"), label = element("label", "", "Mật khẩu Admin");
    const hint = element("p", "agent-note"), kept = element("p", "agent-note confirm-kept");
    const password = element("input");
    ask.id = "agent-confirm-ask";
    hint.id = "agent-confirm-hint";
    kept.id = "agent-confirm-kept";
    password.setAttribute("aria-describedby", hint.id);
    password.id = "agent-confirm";
    password.type = "password";
    password.autocomplete = "current-password";
    password.placeholder = "Xác nhận quyết định";
    password.required = true;
    label.htmlFor = password.id;
    const controls = element("div", "agent-controls");
    const status = element("p", "agent-note");
    status.setAttribute("role", "status");
    status.hidden = true;
    ask.append(label, password, hint);
    block.append(ask, kept, controls, status);
    let pending = false;
    const buttons = [];
    for (const action of actions) {
      if (!decisionLabels.has(action)) continue;
      const button = element("button", "action-btn", decisionLabels.get(action));
      button.type = "button";
      if (action === "answer" ? onlyAnswer : action !== "reject") button.classList.add("agent-primary");
      buttons.push(button);
      controls.append(button);
      button.addEventListener("click", async () => {
        if (pending || !block.isConnected || item.number !== agentNumber) return;
        const note = answer?.value.trim() || "";
        if (action === "answer" ? !note : note) {
          status.className = "agent-error";
          setStatus(status, action === "answer" ? "Hãy ghi câu trả lời trước khi gửi."
            : "Bạn đang có chỉ dẫn chưa gửi. Bấm Gửi cho GĐ2, hoặc xóa chỉ dẫn rồi bấm lại.");
          answer.focus();
          return;
        }
        // Without a password to type, a decision still takes a second, deliberate step.
        if (password.disabled && action !== "answer") return openDeliveryDialog(decisionSpec(action, item));
        if (!password.disabled && !password.reportValidity()) return;
        const typed = password.disabled ? undefined : password.value;
        pending = true;
        password.dataset.sending = "1";
        buttons.forEach(b => { b.disabled = true; });
        password.disabled = true;
        status.className = "agent-note";
        setStatus(status, "Đang xác nhận…");
        try {
          const response = request("/api/agent-reports/" + item.number + "/decision", {
            method: "POST", headers: { "Content-Type": "application/json", "X-CSRF-Token": item.csrf_token },
            body: JSON.stringify({ action, revision: item.revision, confirm_password: typed,
              ...(action === "answer" ? { note } : {}), ...(carries && action === "approve" ? { delivery: true } : {}) })
          });
          password.value = "";
          const result = await response;
          if (!result || !block.isConnected) return;
          const reply = await result.json();
          if (reply.accepted === true && result.ok || result.status === 409) {
            setStatus(status, result.ok ? (reply.delivery === false
              ? "Đã ghi nhận quyết định. GĐ3 chưa nhận được quyền, bạn sẽ cần duyệt bản vá." : "Đã ghi nhận quyết định.") : "Báo cáo đã thay đổi. Đang tải lại…");
            if (result.ok) agentNotes.delete(item.number);
            answer?.blur();
            agentDetailKey = "";
            await refreshAgentReports();
            return;
          }
          const problem = reply;
          if (problem.error === "reauth_required") confirmUntil = 0;
          const errors = {
            reauth_failed: "Mật khẩu Admin không đúng. Vui lòng nhập lại.", reauth_required: confirmAgain,
            locked: "Tạm khóa xác nhận. Vui lòng thử lại sau " + (problem.retry_after || 60) + " giây.",
            csrf: "Phiên đã thay đổi. Vui lòng tải lại trang.",
            busy: "Admin đang bận. Vui lòng thử lại."
          };
          status.className = "agent-error";
          setStatus(status, errors[problem.error] || "Không xác nhận được. Vui lòng làm mới báo cáo.");
        } catch {
          status.className = "agent-error";
          setStatus(status, "Chưa rõ kết quả. Hãy làm mới báo cáo để kiểm tra.");
        } finally {
          pending = false;
          password.value = "";
          password.disabled = false;
          delete password.dataset.sending;
          paintConfirm();
          buttons.forEach(b => { b.disabled = false; });
          if (block.isConnected && status.className === "agent-error") password.focus();
        }
      });
    }
    return block;
  }

  function executionResult(item) {
    const notes = new Map([
      ["queued", "Đã duyệt. Agent sẽ thực thi khi có lượt trống."],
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
    if (item.decided_at) {
      const when = new Date(item.decided_at * 1000).toLocaleString("vi-VN");
      const verb = item.state === "rejected" ? "Đã từ chối" : item.state === "refreshing" ? "Đã yêu cầu" : "Đã duyệt";
      block.append(element("p", "agent-note", verb + " lúc " + when + " · main @ " + item.main.slice(0, 8)));
    }
    if (ready) {
      if (item.agent) block.append(...agentWork(item), element("h3", "", "Thay đổi"));
      block.append(element("p", "agent-ok", "Bản vá đã áp dụng đúng trên bản sao riêng (" + item.changed.length + " tệp)."));
      const diff = element("pre", "agent-diff", item.patch);
      diff.tabIndex = 0;
      diff.setAttribute("aria-label", "Thay đổi trong bản vá");
      const download = element("a", "", "Tải bản vá");
      download.href = "/api/agent-reports/" + item.number + "/changes.patch";
      download.download = "microbig-" + item.number + ".patch";
      block.append(diff, download, element("p", "agent-note", item.agent ? "Website đã được chạy thử trên bản sao riêng với bản sửa này." :
        "Chưa chạy thử website, đẩy mã hay triển khai. Hãy kiểm tra thay đổi trước khi sử dụng."));
    } else {
      block.append(element("p", "", notes.get(item.state)));
      if (item.note && item.state === "execution-failed") block.append(element("p", "agent-quote", item.note));
    }
    return block;
  }

  const agentLabels = new Map([
    ["new", "Chờ phân tích"], ["queued", "Đã duyệt"], ["executing", "Đang thực thi"],
    ["cancelling", "Đang hủy"], ["cancelled", "Đã hủy"],
    ["review-ready", "Chờ kiểm tra"], ["rejected", "Đã từ chối"], ["stale", "Đề xuất đã cũ"],
    ["execution-failed", "Cần kiểm tra"], ["refreshing", "Chờ phân tích lại"],
    ["waiting-gd2", "Đợi GĐ2"], ["running", "Đang phân tích"], ["retry", "Đợi thử lại"],
    ["awaiting-approval", "Chờ duyệt"], ["closed", "Ticket đã đóng"], ["held", "Cần kiểm tra"],
    ["waiting-model", "Chờ chọn model"], ["model-blocked", "Cần chọn lại model"],
    ["gd2-unclear", "GĐ2 cần thêm thông tin"],
    ["needs-human", "Cần bổ sung"], ["invalid", "Không đọc được báo cáo"]
  ]);
  let agentNumber = null;
  let agentRequest = 0;
  let agentTimer;
  let agentListKey = "";
  let agentDetailKey = "";
  let agentItem = null;
  let agentChat = null;
  let agentWanted = null; // the ticket an address asks for, until it is known in which area it is
  let agentFromBoard = false;
  let agentOrder = null; // the tickets the Owner moved up; null while the order cannot be changed
  let agentToken = "";
  let agentOff = []; // the stages that start nothing new

  // --- One password for the steps of many tickets. The server keeps the time; the page only knows when to ask again. ---
  let confirmUntil = 0;
  let confirmTimer;
  const confirmKept = () => Date.now() < confirmUntil;
  const confirmAgain = "Đã hết thời gian dùng lại mật khẩu. Nhập mật khẩu để tiếp tục.";

  function setConfirm(seconds) {
    // A few seconds early: the page asks before the server has to refuse.
    const until = seconds > 5 ? Date.now() + (seconds - 5) * 1000 : 0;
    if (!until || Math.abs(until - confirmUntil) > 3000) confirmUntil = until;
    clearTimeout(confirmTimer);
    if (confirmUntil) confirmTimer = setTimeout(() => setConfirm(0), confirmUntil - Date.now());
    paintConfirm();
  }

  /** The password field, or the words that it is not needed. A half-typed password is never taken away. */
  function paintAsk(id, reusable) {
    const ask = $(id + "-ask"), input = ask?.querySelector("input");
    if (!input || input.dataset.sending) return;
    const kept = reusable && confirmKept() && !input.value;
    ask.hidden = input.disabled = kept;
    setText($(id + "-hint"), reusable ? "Nhập một lần, dùng cho mọi ticket trong 30 phút." : "Bước này ảnh hưởng mọi ticket nên luôn hỏi mật khẩu.");
    $(id + "-kept").hidden = !kept;
    setText($(id + "-kept"), "Không cần nhập lại mật khẩu đến " + clockFormat.format(confirmUntil) + ".");
  }

  function paintConfirm() {
    const lock = $("confirm-lock"), clock = clockFormat.format(confirmUntil);
    if (!confirmKept() && document.activeElement === lock) $("delivery-stop").focus({ preventScroll: true });
    lock.hidden = !confirmKept();
    setText(lock, "Khóa duyệt · " + clock);
    lock.title = "Không hỏi lại mật khẩu đến " + clock + ". Bấm để khóa ngay.";
    paintAsk("delivery-confirm", !deliverySpec || deliverySpec.ticket !== null || deliverySpec.action === "emergency_stop");
    paintAsk("agent-confirm", true);
  }

  $("confirm-lock").addEventListener("click", async () => {
    let done = false;
    try {
      const response = await request("/api/agent-reports/confirm-end", { method: "POST", headers: { "X-CSRF-Token": agentToken } });
      if (!response) return;
      done = response.ok;
    } catch { /* told below */ }
    if (done) setConfirm(0);
    deliveryToast = done ? "Đã khóa. Lần duyệt sau sẽ hỏi mật khẩu." : "Chưa khóa được. Hãy thử lại hoặc đăng xuất.";
    boardUndo = null;
    renderDelivery();
    void refreshAgentReports();
  });

  function stopAgentReports() {
    $("board-progress").close();
    agentWanted = null;
    clearTimeout(agentTimer);
    clearTimeout(progressTimer);
    progressRequest++;
    agentRequest++;
    agentDashboard.hidden = true;
    agentDashboard.classList.remove("show-agent");
    agentNumber = null;
    agentBody.replaceChildren();
    agentList.replaceChildren();
    agentDetailKey = agentListKey = "";
    setText($("agent-status"), "");
    closeDelivery();
  }

  function reportState(value, item) {
    // The new loop has proved its own fix; what is left happens on the pull request.
    if (value === "review-ready" && item?.native) return element("span", "agent-ok", "Đã sửa xong");
    if (value === "waiting-gd2" && item?.gd2_state === "failed") return element("span", "agent-error", "GĐ2 đã dừng");
    if (value === "waiting-gd2" && item?.gd2_state === "quota") return element("span", "agent-wait", "Chờ hạn mức");
    if (value === "gd2-unclear" && item?.idle) return element("span", "agent-wait", "Chưa cần sửa mã");
    const tone = ["invalid", "held", "execution-failed", "stale", "gd2-unclear"].includes(value) ? "agent-error"
      : value === "review-ready" ? "agent-ok" : "agent-wait";
    return element("span", tone, agentLabels.get(value) || "Chưa xác định");
  }

  // With GĐ3 on, the same list is grouped by who holds the work; otherwise it is unchanged.
  function reportGroups(items) {
    const tickets = new Map(deliveryTickets().map(ticket => [ticket.number, ticket]));
    if (!tickets.size) return null;
    const groups = [["Cần bạn làm ở khu này", []], ["Ticket GĐ3 khác", []], ["Báo cáo Agent ngoài GĐ3", []]];
    for (const item of items) {
      const ticket = tickets.get(item.number);
      const index = !ticket ? 2 : actionable(ticket) && stateInfo(ticket).area === "ticket" ? 0 : 1;
      groups[index][1].push(item);
    }
    return groups.filter(group => group[1].length);
  }

  function renderReports(items) {
    const groups = reportGroups(items);
    const key = JSON.stringify(groups ? [items, groups.map(g => [g[0], g[1].map(item => item.number)])] : items);
    if (agentListKey !== key) {
      agentListKey = key;
      const selected = agentList.contains(document.activeElement) ? document.activeElement.dataset.issue : null;
      agentList.replaceChildren();
      const headings = new Map((groups || []).map(([title, rows]) => [rows[0].number, title + " (" + rows.length + ")"]));
      for (const item of groups ? groups.flatMap(group => group[1]) : items) {
        if (headings.has(item.number)) {
          const heading = element("li", "delivery-group");
          heading.append(element("h3", "", headings.get(item.number)));
          agentList.append(heading);
        }
        const button = element("button");
        button.type = "button";
        button.dataset.issue = String(item.number);
        const top = element("span", "agent-line");
        top.append(element("b", "", "#" + item.number), reportState(item.state, item));
        button.append(top);
        if (item.title) button.append(element("strong", "", item.title));
        if (item.seen) button.append(element("span", "agent-note", new Date(item.seen * 1000).toLocaleString("vi-VN")));
        const li = element("li");
        li.append(button);
        agentList.append(li);
        if (button.dataset.issue === selected) button.focus({ preventScroll: true });
      }
    }
    for (const button of agentList.querySelectorAll("button")) {
      button.setAttribute("aria-current", String(Number(button.dataset.issue) === agentNumber));
    }
  }

  // GĐ3 and Owner decisions belong to one repository, even when two projects have the same issue number.
  function otherProject() {
    if (activeProjectId === "all") return false;
    if (activeProjectId === "legacy") return true;
    if (boardSource && !activeProjectId.startsWith("chat:")) return activeProjectId !== String(boardSource.report_project);
    return !activeProject()?.groupSet?.has(agentChat);
  }

  async function readBoardSource() {
    try {
      const response = await request("/api/gd2/progress?board=1");
      const data = response?.ok ? await response.json() : null;
      if (Array.isArray(data?.projects) && Array.isArray(data.items)) return data;
    } catch { /* a missing GĐ2 feed must not hide the Microbig board */ }
    return null;
  }

  function setBoardSource(data) {
    if (!data) return;
    boardSource = data;
    for (const row of data.projects) seenProjects.set(String(row.project), row.project_name);
    rebuildProjectCatalog();
  }

  function renderAgentScope() {
    const outside = otherProject();
    agentDashboard.toggleAttribute("data-other-project", outside);
    $("agent-scope").hidden = !outside;
    if (outside) setText($("agent-scope-text"), activeProjectId === "legacy"
      ? !boardSource ? "Chưa tải được tiến trình GĐ2." : "Chỉ xem tiến trình GĐ2 của " + boardSource.main + "."
      : boardSource?.complete === false ? "Chưa đọc đủ danh sách dự án."
      : "Chưa có báo cáo Agent cho " + (activeProject()?.name || "dự án này") + ".");
  }

  function changeBoardProject() {
    renderAgentScope();
    boardAsk = boardUndo = null;
    deliveryKey = deliveryToast = "";
    if (otherProject() && deliveryArea !== "overview") setDeliveryArea("overview", null);
    else renderDelivery();
    paintTicketCount();
  }

  $("board-project").addEventListener("change", event => selectProject(event.target.value));

  $("agent-scope-clear").addEventListener("click", () => {
    selectProject("all");
    agentDashboard.querySelector("h2")?.focus();
  });

  // Every ticket has an address, so a link opens it and the Back button returns to the board.
  function agentAddress(number) {
    const hash = "#agent-reports" + (number ? "/" + number : "");
    if (location.hash !== hash) history.pushState(null, "", hash);
  }

  function openAgentAddress(number) {
    if (number) {
      agentWanted = agentNumber = number;
      agentDetailKey = "";
      void refreshAgentReports();
    } else if (delivery) setDeliveryArea("overview", null);
    else agentDashboard.classList.remove("show-agent");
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

  function renderAgentReport(item) {
    // What the approval covers is part of the page: it changes when GĐ3 loads or its switches move.
    const key = JSON.stringify([item, Boolean(item.actions?.includes("approve")) && agentCarries(item)]);
    agentItem = item;
    if (agentDetailKey === key) return;
    const top = element("div", "agent-line");
    const heading = element("h2", "", "#" + item.number + (item.title ? " · " + item.title : ""));
    heading.tabIndex = -1;
    const link = element("a", "", "Mở ticket GitHub");
    link.href = item.issue_url;
    link.target = "_blank";
    link.rel = "noopener noreferrer";
    top.append(heading, link);
    const meta = ["PersonalProjectJob/microbig", item.main && "main @ " + item.main.slice(0, 8)];
    if (item.models) {
      meta.push((item.analysis_verified ? "Đã phân tích " : "Phân tích ") + describeModel(item.models.analysis),
        (item.execution_verified ? "Đã thực thi " : "Thực thi dự kiến ") + describeModel(item.models.execution));
    } else {
      meta.push(item.model, item.effort);
    }
    const ready = Boolean(item.gd2_sha);
    const stage = item.gd2_state === "failed" ? "Gặp lỗi" : item.state === "waiting-gd2" ? "Đang đợi" : item.gd2_state === "skipped" ? "Đã bỏ qua"
      : ready ? "Đã phân tích" : "Chưa có kết quả";
    const flow = element("div", "agent-step");
    const status = reportState(item.state, item);
    flow.append(element("strong", "agent-ok", "GĐ1 · Đã tạo ticket"),
      element("strong", ready ? "agent-ok" : "", "GĐ2 · " + stage),
      element("strong", status.className, "Agent · " + status.textContent));
    const content = element("div", item.plan?.ui ? "agent-grid" : "");
    const left = element("div");
    content.append(left);
    const plan = item.plan;
    if (plan) {
      const summary = agentBlock("Đề xuất xử lý", [plan.summary]);
      summary.append(...richLines(plan.proposed, true));
      if (ready && item.gd2_sha !== item.main) {
        summary.append(element("p", "agent-note", "GĐ2 dùng bản " + item.gd2_sha.slice(0, 8) + ". Agent đã đối chiếu lại trên main."));
      }
      if (plan.findings.length) summary.append(element("h3", "", "Tệp liên quan"));
      for (const finding of plan.findings) {
        summary.append(richText("p", "", "`" + finding.path + "`"), richText("p", "agent-note", finding.observation));
      }
      if (plan.questions.length) summary.append(element("h3", "", "Cần xác nhận"),
        ...richLines(plan.questions));
      left.append(summary);
    } else {
      const notes = new Map([
        ["waiting-gd2", item.gd2_state === "failed" ? "GĐ2 đã dừng và không tự chạy lại. Ghi chỉ dẫn bên dưới để GĐ2 làm lại."
          : item.gd2_state === "quota" ? "Agent hết hạn mức nên GĐ2 chưa phân tích được ticket này." : item.native ? "Chờ GĐ2 tái hiện lỗi và ghi đề xuất vào ticket."
          : "Chờ kết quả GĐ2 tối đa 5 phút trước khi phân tích trên main."],
        ["running", "Agent đang kiểm tra ticket và mã nguồn."],
        ["retry", "Hệ thống sẽ thử lại khi có thể."], ["held", "Đã tạm dừng sau nhiều lần thử. Cần kiểm tra nhật ký dịch vụ."],
        ["waiting-model", "Kiểm tra model Microbig trong AI & Provider. Agent sẽ tiếp tục khi cả hai lựa chọn khả dụng."],
        ["model-blocked", "Model đã chọn không khả dụng. Chọn lại trong AI & Provider rồi yêu cầu phân tích lại."],
        ["needs-human", "Cần người xử lý bổ sung thông tin."], ["closed", "Ticket đã đóng. Agent không tiếp tục xử lý."],
        ["cancelling", "Đang chờ GitHub xác nhận đóng issue. Hệ thống sẽ thử lại nếu cần."],
        ["cancelled", "Issue trên GitHub đã đóng. Tin nhắn GĐ1 và lịch sử vẫn được giữ."]
      ]);
      left.append(element("p", "agent-note", notes.get(item.state) || "Chưa có đề xuất."));
    }
    const execution = executionResult(item);
    if (execution) left.append(execution);
    if ((item.actions?.length || item.answerable) && item.csrf_token) left.append(agentDecision(item));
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
    left.append(log);
    if (plan) {
      const checks = agentBlock("Cách kiểm thử", []);
      checks.append(...richLines(plan.checks));
      left.append(checks);
      if (plan.ui) {
        const block = agentBlock("Phác thảo giao diện", []);
        const image = element("img");
        image.alt = plan.screen;
        image.src = "/api/agent-reports/" + item.number + "/preview.png";
        image.addEventListener("error", () => image.replaceWith(element("p", "agent-error", "Không tải được ảnh.")), { once: true });
        const open = element("a", "", "Xem ảnh lớn");
        open.href = image.src;
        open.target = "_blank";
        open.rel = "noopener noreferrer";
        block.append(image, open, element("p", "agent-note", "Bản phác thảo giúp bạn đối chiếu đề xuất."));
        content.append(block);
      }
    }
    agentBody.replaceChildren(top, element("p", "agent-note", meta.filter(Boolean).join(" · ")), flow,
      showProgress(agentProgress, item.number, item.progress), content);
    agentDetailKey = key;
    paintConfirm();
  }

  async function refreshAgentReports() {
    clearTimeout(agentTimer);
    if (!active || view !== "agents" || document.hidden) return;
    const id = ++agentRequest;
    const fresh = () => active && view === "agents" && id === agentRequest;
    const status = $("agent-status");
    if (!agentListKey) setText(status, "Đang tải báo cáo…");
    try {
      const [result, source] = await Promise.all([request("/api/agent-reports"),
        !deliveryArea || deliveryArea === "overview" ? readBoardSource() : null]);
      if (!result?.ok) throw new Error();
      const { items, configured, chat_id: chat = null, order = null, csrf_token: token = "", confirm_seconds: kept = 0, off = [] } = await result.json();
      if (!fresh()) return;
      agentOff = off;
      renderDeliveryBar();
      const names = off.map(stage => stageNames[stage]).filter(Boolean);
      $("stages-off").hidden = !names.length;
      setText($("stages-off-text"), names.join(" và ") + " đang tắt cho Microbig, ticket mới chờ đến khi bạn bật lại.");
      setConfirm(kept);
      if (!boardSaving) agentOrder = order; // a reading that began before the change would bring the old one
      agentToken = token;
      agentChat = chat;
      setBoardSource(source);
      renderAgentScope();
      // A ticket of GĐ3 may have no report yet. It is never swapped for another one behind its own address.
      const alone = !items.some(item => item.number === agentNumber)
        && (agentWanted !== null || deliveryArea === "ticket" && deliveryTickets().some(t => t.number === agentNumber));
      if (!alone && !items.some(item => item.number === agentNumber)) {
        agentNumber = items[0]?.number ?? null;
        if (/\/\d+$/.test(location.hash) && deliveryArea === "ticket") {
          history.replaceState(null, "", "#agent-reports" + (agentNumber ? "/" + agentNumber : ""));
        }
      }
      deliveryReports = items;
      renderReports(items);
      setText(status, items.length ? "" : configured ? "Chưa có ticket mới." : "Chưa bật báo cáo cho Microbig.");
      if (!agentNumber) {
        agentDashboard.classList.remove("show-agent");
        agentBody.replaceChildren(element("p", "agent-note", status.textContent));
        agentDetailKey = "";
        return;
      }
      if (alone) {
        agentBody.replaceChildren(element("p", "agent-note", agentWanted !== null ? "Đang tải ticket…" : "Ticket này chưa có báo cáo Agent."));
        agentDetailKey = "";
        agentItem = null;
        return;
      }
      const detail = await request("/api/agent-reports/" + agentNumber);
      if (!detail?.ok) throw new Error();
      const item = await detail.json();
      if (fresh() && item.number === agentNumber) renderAgentReport(item);
    } catch {
      if (!fresh()) return;
      const message = "Không tải được báo cáo. Vui lòng thử lại.";
      setText(status, message);
      agentBody.replaceChildren(element("p", "agent-error", message));
      agentDetailKey = "";
    } finally {
      if (fresh()) void refreshDelivery().finally(() => {
        if (fresh()) paintTicketCount();
        void pollProgress();
      });
      if (fresh() && !document.hidden) agentTimer = setTimeout(refreshAgentReports, 15000);
    }
  }

  agentList.addEventListener("click", event => {
    const button = event.target.closest("button[data-issue]");
    if (!button) return;
    agentNumber = Number(button.dataset.issue);
    agentAddress(agentNumber);
    agentDashboard.classList.add("show-agent");
    agentDetailKey = "";
    agentBody.replaceChildren(element("p", "agent-note", "Đang tải báo cáo…"));
    void refreshAgentReports().then(() => {
      if (phone.matches && agentDashboard.classList.contains("show-agent")) agentBody.querySelector("h2")?.focus();
    });
  });
  $("agent-refresh").addEventListener("click", refreshAgentReports);
  $("agent-back").addEventListener("click", () => {
    const input = $("agent-confirm");
    if (input) input.value = "";
    if (agentFromBoard) { setDeliveryArea("overview", null); return; }
    history.replaceState(null, "", "#agent-reports");
    agentDashboard.classList.remove("show-agent");
    (agentList.hidden ? deliveryList : agentList).querySelector('[aria-current="true"]')?.focus();
  });

  // --- GĐ3 Microbig -------------------------------------------------------------
  // The server decides what is allowed; this block shows it, locks what cannot be
  // used right now and confirms every command, with the Admin password unless it was typed a short while ago.
  const deliveryBar = $("delivery-bar");
  const deliveryNotice = $("delivery-notice");
  const deliveryView = $("delivery-view");
  const deliveryCard = $("delivery-card");
  const deliveryDetail = $("delivery-detail");
  const deliveryList = $("delivery-list");
  const deliveryDialog = $("delivery-confirm");
  const deliveryPassword = $("delivery-confirm-password");
  const deliverySelect = $("delivery-area");
  const deliveryAreas = [["overview", "Bảng ticket"], ["ticket", "Xử lý ticket"], ["pr", "PR & triển khai"],
    ["reply", "Phản hồi Telegram"], ["config", "Cấu hình & lịch sử"]];
  const deliverySteps = ["GĐ1", "GĐ2", "Đề xuất", "Bản vá", "PR & CI", "Triển khai", "Phản hồi"];
  // state: [area, who holds the work, label, tone]
  const deliveryStates = new Map([
    ["tracking", ["ticket", "sys", "Đang chờ hệ thống", "run"]],
    ["patch_pending", ["ticket", "owner", "Chờ duyệt bản vá", "need"]],
    ["pr_pending", ["pr", "owner", "Chưa có PR", "need"]],
    ["pr_creating", ["pr", "sys", "Đang tạo PR", "run"]],
    ["pr_unknown", ["pr", "owner", "Tạo PR chưa rõ kết quả", "danger"]],
    ["ci_wait", ["pr", "sys", "Đang chờ CI", "run"]],
    ["pr_blocked", ["pr", "owner", "PR bị chặn", "danger"]],
    ["approval_void", ["pr", "owner", "Phê duyệt đã hủy", "danger"]],
    ["merge_wait", ["pr", "owner", "Chờ merge thủ công", "need"]],
    ["merge_queued", ["pr", "sys", "Xếp hàng tự merge", "run"]],
    ["merging", ["pr", "sys", "Đang merge", "run"]],
    ["merge_unknown", ["pr", "owner", "Đã gọi merge, chưa có biên nhận", "danger"]],
    ["merge_hold", ["pr", "owner", "Giữ: merge chưa được xác nhận", "danger"]],
    ["deploy_wait", ["pr", "sys", "Đang chờ triển khai", "run"]],
    ["deploy_unverified", ["pr", "owner", "Chưa xác minh triển khai", "danger"]],
    ["content_wait", ["reply", "sys", "Chờ đủ nội dung", "run"]],
    ["reply_wait", ["reply", "owner", "Chờ duyệt phản hồi", "need"]],
    ["reply_queued", ["reply", "sys", "Đang xếp hàng gửi", "run"]],
    ["reply_held", ["reply", "owner", "Giữ: chưa xác minh tin gốc", "danger"]],
    ["reply_unknown", ["reply", "owner", "Gửi chưa rõ kết quả", "danger"]],
    ["reply_hold_final", ["reply", "owner", "Giữ: không thấy tin", "danger"]],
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
    ["self_replied", ["Hoàn tất", "Bạn đã tự trả lời. Hệ thống không gửi thêm.", null, [], []]],
    ["skipped", ["Đã bỏ qua phản hồi", "Không gửi tin cho ticket này. Lịch sử được giữ.", null, [], []]],
    ["rejected", ["Đã từ chối bản vá", "Không tạo PR. Lịch sử được giữ.", null, [], []]]
  ]);
  const deliveryLabels = new Map([
    ["approve_patch", "Duyệt bản vá"], ["rework", "Yêu cầu làm lại"], ["reject_patch", "Từ chối"],
    ["create_pr", "Tạo PR"], ["link_pr", "Liên kết PR có sẵn"], ["recheck", "Đọc lại bằng chứng"],
    ["reconcile", "Ghi đối soát"], ["approve_head", "Duyệt lại head mới"], ["merge", "Merge vào main"],
    ["approve_send", "Duyệt và gửi"], ["edit_draft", "Sửa nháp"], ["skip", "Bỏ qua"],
    ["self_replied", "Đã tự trả lời…"], ["verify_source", "Kiểm tra lại tin gốc"], ["stop_ticket", "Dừng ticket này"],
    ["resume_ticket", "Tiếp tục ticket"], ["open_pr", "Mở PR trên GitHub"]
  ]);
  const deliveryPassive = new Set(["recheck", "reconcile"]);
  // Before the reply stage the next-action card sits in another area, so the draft card offers editing.
  const deliveryEditElsewhere = new Set(["pr_pending", "pr_unknown", "ci_wait", "pr_blocked", "approval_void",
    "merge_wait", "merge_queued", "merging", "merge_unknown", "merge_hold", "deploy_wait", "content_wait"]);
  const deliverySwitches = [
    ["enabled", "Bật GĐ3 cho Microbig", "Chỉ nhận ticket mới sau thời điểm bật. Tắt sẽ tắt luôn ba mục dưới và thu hồi ủy quyền đang chờ."],
    ["auto_merge", "Tự merge cho ticket mới", "Agent merge khi đủ điều kiện. Tắt sẽ thu hồi ngay ủy quyền đang chờ."],
    ["auto_send", "Tự gửi phản hồi cho ticket duyệt từng bước", "Ticket bạn đã cho Agent xử lý thì luôn tự trả lời khi triển khai xong, không cần mục này. Tắt sẽ thu hồi ngay mọi ủy quyền đang chờ."],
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
    ["revision_changed", "Dữ liệu đã đổi. Chưa ghi nhận gì. Đóng hộp này và xem lại bản mới."],
    ["report_changed", "Báo cáo đã đổi. Chưa ghi nhận gì."], ["ticket_changed", "Ticket GitHub đã đổi. Chưa ghi nhận gì."],
    ["not_allowed", "Thao tác không còn hợp với trạng thái hiện tại."], ["disabled", "GĐ3 đang tắt. Chưa ghi nhận gì."],
    ["stopped", "Đang dừng khẩn cấp. Chưa ghi nhận gì."], ["stale", "Dữ liệu cũ. Làm mới được rồi mới thao tác."],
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
  const dayFormat = new Intl.DateTimeFormat("vi-VN", {
    day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23"
  });

  let delivery = null;
  let deliveryArea = null;
  let deliveryNumber = null;
  let deliveryTicket = null;
  let deliveryHistory = [];
  let deliveryRequest = 0;
  let deliveryFailed = false;
  let deliveryToast = "";
  let deliveryReports = [];
  let deliveryKey = "";
  let deliveryCardKey = "";
  let deliveryFocus = false;
  let deliveryRowAt = -1000;
  let boardCardLeft = null;
  let deliverySpec = null;
  let deliverySending = false;
  let deliveryOpener = null;
  let deliveryPressed = null;
  let deliveryOpenerKey = "";
  const deliveryPending = new Map();

  const deliveryOverview = () => delivery?.overview ?? null;
  const deliveryPolicy = () => deliveryOverview()?.policy ?? null;
  const deliveryTickets = () => deliveryOverview()?.tickets ?? [];
  const deliveryInDetail = () => deliveryArea === "pr" || deliveryArea === "reply";
  const short = value => typeof value === "string" ? value.slice(0, 8) : "—";

  function stamp(value) {
    const date = new Date(typeof value === "number" ? value * 1000 : value);
    return Number.isNaN(date.getTime()) ? "—" : dayFormat.format(date);
  }

  // The new loop stops on purpose and says why; the next move is the Owner's.
  const agentStopped = new Map([["execution-failed", "Agent đã dừng"], ["stale", "Đề xuất đã cũ"],
    ["gd2-unclear", "GĐ2 cần thêm thông tin"]]);

  const gd2Asks = new Map([
    ["GĐ2 cần thêm thông tin", "Bấm Trả lời GĐ2, chọn một câu có sẵn hoặc tự ghi. GĐ2 chạy lại sau khoảng một phút rồi đưa đề xuất để bạn duyệt."],
    ["Chưa cần sửa mã", "GĐ2 đã hiểu việc nhưng lúc này không có tệp nào phải sửa, lý do ở phần Đề xuất xử lý. Khi có thêm ảnh, video hoặc quyết định thì bấm Trả lời GĐ2 để làm tiếp."],
    ["GĐ2 đã dừng", "GĐ2 gặp lỗi và không tự chạy lại. Bấm Trả lời GĐ2 rồi chọn Phân tích lại, hoặc ghi chỉ dẫn mới."]
  ]);

  const cancelling = state => state === "cancelling" || state === "cancelled";

  function stateInfo(ticket) {
    const report = deliveryReports.find(item => item.number === ticket.number);
    const state = cancelling(report?.state) ? report.state : ticket.state;
    if (cancelling(state)) return { area: "ticket", who: state === "cancelled" ? "done" : "sys",
      label: agentLabels.get(state), tone: state === "cancelled" ? "idle" : "hold" };
    const [area, who, label, tone] = deliveryStates.get(ticket.state) || ["ticket", "sys", "Chưa xác định", "idle"];
    const info = { area, who, label, tone };
    if (ticket.paused) return { ...info, label: "Đang dừng", tone: "hold", who: "owner" };
    if (ticket.state === "tracking") {
      if (report?.state === "awaiting-approval") return { ...info, who: "owner", label: "Chờ duyệt đề xuất", tone: "need" };
      if (report?.state === "waiting-gd2" && report.gd2_state === "failed") return { ...info, who: "owner", label: "GĐ2 đã dừng", tone: "danger" };
      if (report?.state === "waiting-gd2" && report.gd2_state === "quota") return { ...info, label: "Chờ hạn mức", tone: "hold" };
      if (report?.idle) return { ...info, who: "owner", label: "Chưa cần sửa mã", tone: "need" };
      if (report?.native && agentStopped.has(report.state)) return { ...info, who: "owner", label: agentStopped.get(report.state), tone: "danger" };
    }
    if (ticket.state === "pr_blocked" && ticket.reason === "agent_fixing") {
      return { ...info, who: "sys", label: "Agent đang sửa lỗi CI", tone: "run" };
    }
    if (ticket.state === "reply_wait" && ticket.reason === "agent_checking") {
      return { ...info, who: "sys", label: "Agent đang kiểm website thật", tone: "run" };
    }
    const alert = (deliveryOverview()?.alerts || []).find(a => a.ticket === ticket.number
      && (a.kind === "no_run" || a.kind === "slow_run"));
    if (alert && ticket.state === "deploy_wait") {
      return { ...info, who: "owner", tone: "danger", label: alert.kind === "no_run" ? "Cảnh báo: chưa thấy run" : "Cảnh báo: chạy quá lâu" };
    }
    return info;
  }

  function actionable(ticket) {
    if (deliveryPending.has(ticket.number) || delivery?.stale) return false;
    const info = stateInfo(ticket);
    if (info.who !== "owner") return false;
    if (info.label === "Chờ duyệt đề xuất" || ticket.state === "tracking" && !ticket.paused) return true;
    return ticket.actions.length > 0;
  }

  function deliveryTag(text, tone) {
    const tag = element("span", "delivery-tag", text);
    tag.dataset.tone = tone;
    return tag;
  }

  function deliveryButton(label, className, run, key) {
    const button = element("button", "action-btn" + (className ? " " + className : ""), label);
    button.type = "button";
    if (key) button.dataset.key = key;
    button.addEventListener("click", run);
    return button;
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
    const node = element("p", "delivery-toast", deliveryToast);
    node.setAttribute("role", "status");
    if (boardUndo) node.append(deliveryButton("Hoàn tác", "", boardUndo, "board-undo"));
    return node;
  }

  // Why a command cannot be used right now; an empty string when it can.
  function deliveryLock(action, ticket) {
    if (action === "open_pr") return "";
    const policy = deliveryPolicy();
    if (!policy) return "Chưa đọc được trạng thái worker GĐ3.";
    if (delivery.stale) return "Dữ liệu cũ: làm mới được rồi mới thao tác.";
    if (!deliveryPassive.has(action)) {
      if (!policy.enabled) return "GĐ3 đang tắt. Chỉ xem, đọc lại và đối soát.";
      if (policy.stopped) return "Đang dừng khẩn cấp. Chỉ xem, đọc lại và đối soát.";
    }
    if (ticket.actions.includes(action)) return "";
    if (action === "approve_send") {
      if (ticket.draft?.needs_description) return "Viết phần mô tả trong nháp trước khi gửi.";
      return "Chưa đủ điều kiện gửi.";
    }
    const code = ticket.blocked.find(value => deliveryBlocks.has(value));
    return code ? deliveryBlocks.get(code) : "Chưa dùng được ở trạng thái này.";
  }

  function deliveryOffered(action, ticket) {
    if (action === "reconcile") return ticket.ops.length > 0;
    if (action === "approve_patch" || action === "rework") return !ticket.blocked.includes("rework_pending");
    if (action === "merge" || action === "approve_head" || action === "open_pr") return openPulls(ticket).length > 0;
    return true;
  }

  const openPulls = ticket => ticket.pr.filter(pull => !pull.merge_sha && pull.state === "open");

  function actionNode(action, ticket, primary) {
    if (action === "open_pr") {
      const pull = openPulls(ticket)[0];
      const link = element("a", "action-btn delivery-link", deliveryLabels.get(action));
      link.href = pull.url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      return link;
    }
    const label = action === "recheck" && ticket.state === "pr_blocked" ? "Đọc lại PR" : deliveryLabels.get(action);
    const danger = action === "reject_patch" || action === "skip";
    const button = deliveryButton(label, primary ? "delivery-primary" : danger ? "delivery-danger" : "",
      () => openTicketAction(action, ticket.number), "action-" + action);
    button.disabled = Boolean(deliveryLock(action, ticket));
    return button;
  }

  function nextCard(ticket, area) {
    const info = stateInfo(ticket);
    const card = element("section", "delivery-card delivery-next");
    card.setAttribute("aria-label", "Việc tiếp theo");
    if (cancelling(ticket.state) || deliveryReports.some(row => row.number === ticket.number && cancelling(row.state))) {
      card.append(element("h3", "", info.label), element("p", "", "Ticket không nhận thêm công việc. Lịch sử được giữ."));
      return card;
    }
    if (deliveryPending.has(ticket.number)) {
      card.dataset.who = "sys";
      card.append(element("p", "delivery-kicker", "ĐANG CHỜ HỆ THỐNG"),
        element("h3", "", deliveryPending.get(ticket.number).label),
        element("p", "", "Không cần bấm lại. Trạng thái tự cập nhật khi worker trả kết quả."));
      return card;
    }
    let [title, text, primary, secondary, more] = deliveryNext.get(ticket.state) || [info.label, "", null, [], []];
    if (ticket.paused) {
      [title, text, primary, secondary, more] = ["Bạn đã dừng ticket này",
        "Không có thao tác tự động mới. Lịch sử được giữ.", "resume_ticket", [], []];
    }
    // A failed deployment holds the merge slot whatever the ticket is doing now.
    const failedDeploy = !ticket.paused && ticket.ops.some(op => op.kind === "deploy");
    if (failedDeploy && ![primary, ...secondary, ...more].includes("reconcile")) secondary = [...secondary, "reconcile"];
    // GĐ2 waits for a word of the Owner: say what to do, and what to do when there is nothing to say yet.
    const asks = ticket.state === "tracking" && !ticket.paused && gd2Asks.get(info.label);
    if (asks) {
      [title, text, secondary, more] = [info.label, asks + " Chưa muốn làm lúc này thì bấm Dừng ticket này, tiếp tục lại lúc nào cũng được.", ["stop_ticket"], []];
    } else if (ticket.state === "tracking" && info.tone === "danger" && !ticket.paused) {
      title = info.label;
      text = "Xem lý do trong báo cáo bên dưới. Muốn làm tiếp thì bấm Phân tích lại, rồi duyệt đề xuất mới.";
    } else if (ticket.state === "tracking" && info.who === "owner" && !ticket.paused) {
      title = "Cho phép Agent xử lý";
      text = "Xem đề xuất rồi bấm Duyệt và thực thi trong báo cáo bên dưới. Đây là lần cho phép duy nhất tới khi có PR.";
    } else if (info.label === "Chờ hạn mức") {
      title = info.label;
      text = "Có hạn mức là GĐ2 tự chạy tiếp, bạn chưa cần làm gì. Muốn chạy ngay thì đổi tài khoản hoặc đổi model trong AI & Provider.";
    }
    if (ticket.state === "pr_blocked" && ticket.reason === "agent_fixing" && !ticket.paused) {
      title = "Agent đang sửa lỗi CI";
      text = "Agent đọc lỗi CI và đẩy thêm commit vào chính PR này, lượt " + Math.max(1, ticket.fixes?.length || 0)
        + "/2. Bạn chưa cần làm gì.";
      [primary, secondary, more] = [null, ["recheck"], ["stop_ticket"]];
    }
    if (ticket.state === "reply_wait" && ticket.agent && !ticket.paused) {
      if (ticket.reason === "agent_checking") {
        title = "Agent đang mở lại website thật";
        text = "Nếu lỗi đã hết, hệ thống tự trả lời tin gốc. Bạn chưa cần làm gì.";
        [primary, secondary, more] = [null, ["edit_draft"], ["approve_send", "skip", "self_replied", "stop_ticket"]];
      } else if (ticket.live && !["fixed", "requested"].includes(ticket.live.status)) {
        title = "Website thật chưa xác nhận hết lỗi. Bạn quyết định trả lời";
        text = join({ still: "Agent vẫn thấy lỗi", unsure: "Agent chưa đủ căn cứ kết luận" }[ticket.live.status]
          || "Agent không kiểm được website", reasonText(ticket.live.note || ""));
        [primary, secondary] = ["edit_draft", ["approve_send", "skip"]];
      }
    }
    if (["patch_pending", "pr_pending"].includes(ticket.state) && !ticket.paused && ticket.permitted
        && deliveryResults.has(ticket.reason)) {
      text = "Bước tự động đã dừng: " + deliveryResults.get(ticket.reason) + ". Hệ thống không tự thử lại, bạn quyết định tiếp.";
    }
    card.dataset.who = ticket.paused ? "hold" : info.who === "owner" ? "me" : info.who;
    const kicker = ticket.paused ? "ĐANG DỪNG" : info.who === "owner" ? "VIỆC TIẾP THEO · CẦN BẠN"
      : info.who === "sys" ? "VIỆC TIẾP THEO · HỆ THỐNG ĐANG CHỜ" : "ĐÃ XONG";
    card.append(element("p", "delivery-kicker", kicker), element("h3", "", title), element("p", "", text));
    const reasons = ticket.blocked.filter(code => deliveryBlocks.has(code));
    if (reasons.length) {
      const why = element("div", "delivery-why");
      const list = element("ul");
      for (const code of reasons) list.append(element("li", "", "✕ " + deliveryBlocks.get(code)));
      why.append(element("b", "", "Đang bị chặn vì:"), list);
      card.append(why);
    }
    if (ticket.state === "content_wait") {
      const missing = ticket.pr.filter(pull => !pull.proofs || Object.values(pull.proofs).some(value => value !== "pass"));
      if (missing.length) card.append(element("p", "delivery-why",
        "Chưa đủ bằng chứng triển khai: " + missing.map(pull => "PR #" + pull.number).join(", ") + "."));
    }
    // A deployment finding is recorded where the deployment is shown.
    const home = ticket.paused || (failedDeploy && area === "pr") ? area : info.area;
    if (home !== area && (primary || secondary.length)) {
      const actions = element("div", "delivery-actions");
      actions.append(deliveryButton("Mở khu " + deliveryAreas.find(a => a[0] === home)[1], "delivery-primary",
        () => setDeliveryArea(home, ticket.number), "goto"));
      card.append(actions);
    } else {
      const offered = action => deliveryOffered(action, ticket);
      const shown = element("div", "delivery-actions");
      if (primary && offered(primary)) shown.append(actionNode(primary, ticket, true));
      for (const action of secondary.filter(offered)) shown.append(actionNode(action, ticket, false));
      if (asks) {
        shown.prepend(deliveryButton("Trả lời GĐ2", "delivery-primary", () => {
          $("agent-answer")?.scrollIntoView({ block: "center" });
          $("agent-answer")?.focus();
        }, "answer"));
      }
      if (shown.childElementCount) card.append(shown);
      const extra = more.filter(offered);
      if (extra.length) {
        const details = element("details", "delivery-more");
        const row = element("div", "delivery-actions");
        for (const action of extra) row.append(actionNode(action, ticket, false));
        details.append(element("summary", "", "Thao tác khác"), row);
        card.append(details);
      }
      const locks = new Set([primary, ...secondary, ...more].filter(action => action && offered(action))
        .map(action => deliveryLock(action, ticket)).filter(Boolean));
      if (locks.size) card.append(element("p", "delivery-why", [...locks].join(" ")));
    }
    const last = ticket.last_command;
    if (last?.status === "rejected") {
      card.append(element("p", "delivery-why", "Yêu cầu gần nhất (" + (deliveryLabels.get(last.action) || last.action)
        + ") bị từ chối: " + (deliveryResults.get(last.code) || last.code) + "."));
    }
    return card;
  }

  // The live panel already shows every step of these tickets.
  const followed = ticket => Boolean(deliveryReports.find(item => item.number === ticket.number)?.progress);

  function stepNodes(ticket) {
    if (followed(ticket)) return [];
    const done = ["replied", "self_replied", "skipped"].includes(ticket.state);
    const index = done ? deliverySteps.length : ticket.state === "rejected" ? 3 : ticket.step - 1;
    const list = element("ol", "delivery-steps");
    list.setAttribute("aria-label", "Tiến trình ticket");
    deliverySteps.forEach((name, i) => {
      const item = element("li", i < index ? "done" : i === index ? "now" : "", (i < index ? "✓ " : "") + name);
      if (i === index) item.setAttribute("aria-current", "step");
      list.append(item);
    });
    const summary = element("p", "delivery-steps-short", done ? "Đã qua đủ 7 bước"
      : "Đang ở bước " + (index + 1) + "/7: " + deliverySteps[index]);
    return [list, summary];
  }

  function detailHead(ticket) {
    const info = stateInfo(ticket);
    const head = element("div", "agent-line");
    const title = element("h2", "", "#" + ticket.number + (ticket.title ? " · " + ticket.title : ""));
    title.tabIndex = -1;
    head.append(title, deliveryTag(info.label, info.tone));
    return head;
  }

  const modeText = ticket => "PersonalProjectJob/microbig · thuộc GĐ3 · merge "
    + (ticket.auto.merge ? "được ủy quyền" : "thủ công") + ", " + (ticket.auto.send ? "tự gửi" : "duyệt phản hồi");

  function proofCard(pull, proofs) {
    if (!proofs) {
      return deliveryCardBlock("Bằng chứng triển khai", element("p", "agent-note",
        "Chưa có vì PR chưa merge. Cần đủ 5 bằng chứng mới tính là đã triển khai."));
    }
    const rows = deliveryProofs.map(([key, name]) => [proofs[key] || "wait", name, ""]);
    const passed = rows.filter(row => row[0] === "pass").length;
    return deliveryCardBlock("Bằng chứng triển khai · " + passed + "/5 " + (passed === 5 ? "— Đã triển khai"
      : "— Chưa được tính là đã triển khai"), pull?.merge_sha ? element("p", "agent-note", "SHA merge " + short(pull.merge_sha)) : null,
    checkList(rows));
  }

  function ciCard(pull) {
    const reasons = new Set(pull.reasons);
    const state = (bad, waiting) => !pull.checked ? "wait" : bad.some(code => reasons.has(code)) ? "fail"
      : waiting?.some(code => reasons.has(code)) ? "wait" : "pass";
    return deliveryCardBlock("CI và điều kiện merge", checkList([
      [state(["ci_failed", "job_failed"], ["ci_running", "ci_missing"]), "CI trên đúng head và base",
        "head " + short(pull.head_sha) + " → main @ " + short(pull.base_sha)],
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
        pairs([["Repo", "PersonalProjectJob/microbig"], ["Đích bắt buộc", "main"]])), proofCard(null, null)];
    }
    const nodes = [];
    for (const pull of ticket.pr) {
      const merged = Boolean(pull.merge_sha);
      const link = element("a", "", "Mở PR trên GitHub");
      link.href = pull.url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      const files = element("ul", "delivery-files");
      for (const path of pull.files) files.append(element("li", "", path));
      const others = pull.tickets.filter(t => t.number !== ticket.number);
      nodes.push(deliveryCardBlock("PR #" + pull.number,
        pairs([["Đích", "main"], ["Head", short(pull.head_sha)], ["Head đã duyệt", short(pull.approved_head)],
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

  function replyArea(ticket) {
    const state = ticket.state;
    const draft = ticket.draft;
    const reached = state === "content_wait" || state.startsWith("reply") || ["replied", "self_replied", "skipped"].includes(state);
    const nodes = [];
    const source = ticket.source;
    const quote = element("p", "delivery-quote", source.text || "Không có nội dung để hiển thị.");
    nodes.push(deliveryCardBlock("Tin gốc của ticket #" + ticket.number,
      element("p", "agent-note", "Microbig-DEV" + (source.topic_id ? " · topic " + source.topic_id : "")
        + " · tin " + source.message_id), quote));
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
          : "Chế độ: Owner duyệt trước khi gửi.";
      const early = deliveryEditElsewhere.has(state);
      const lock = early ? deliveryLock("edit_draft", ticket) : "";
      body = deliveryCardBlock("Nháp phản hồi (r" + draft.revision + ")",
        element("p", "delivery-quote", draft.text), element("p", "agent-note", note),
        early ? actionNode("edit_draft", ticket, false) : null, lock ? element("p", "delivery-why", lock) : null);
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
    ...deliveryLabels, ["set_policy", "Đổi công tắc"], ["emergency_stop", "Dừng khẩn cấp"], ["resume", "Tiếp tục GĐ3"],
    ["admit", "Nhận ticket"], ["state", "Đổi trạng thái"], ["unqueue", "Thu hồi ủy quyền đang chờ"]
  ]);

  function historyText(row) {
    const word = historyWords.get(row.action) || row.action;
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
      item.append(element("span", "", stamp(row.at) + " · " + row.actor + " · " + word),
        element("span", "agent-note", detail));
      list.append(item);
    }
    if (!ticket.history.length) list.append(element("li", "", "Chưa có thao tác."));
    details.append(element("summary", "", "Lịch sử của ticket"), list);
    return details;
  }

  function deliveryEmpty(title, text, ...buttons) {
    const box = element("div", "delivery-empty");
    const row = element("div", "delivery-actions");
    row.append(...buttons);
    box.append(element("h2", "", title), element("p", "agent-note", text), row);
    return box;
  }

  // --- The board: who holds each ticket now. A card can be dragged to the column of its next step; that only opens
  // the confirmation of this step. The server still decides what is allowed and asks for the password. ---
  const boardColumns = [["mine", "Cần bạn", "Không có việc nào chờ bạn."], ["confirm", "Đã xác nhận", "Chưa có ticket chờ sửa mã."],
    ["work", "Đang phân tích và sửa", "Chưa có ticket nào."], ["ship", "PR và triển khai", "Chưa có ticket nào."],
    ["done", "Xong", "Chưa có ticket nào xong."], ["cancel", "Đã hủy", "Chưa có ticket nào bị hủy."]];
  const columnTitle = place => boardColumns.find(([key]) => key === place)[1];
  const boardMine = new Set(["awaiting-approval", "gd2-unclear", "needs-human", "held", "execution-failed", "stale", "waiting-model",
    "model-blocked", "invalid"]);
  const boardHints = new Map([["Chờ duyệt đề xuất", "Đọc đề xuất rồi duyệt"], ["Chờ duyệt", "Đọc đề xuất rồi duyệt"],
    ["GĐ2 cần thêm thông tin", "Trả lời câu hỏi của GĐ2"], ["GĐ2 đã dừng", "Xem lý do rồi cho GĐ2 làm lại"],
    ["Chưa cần sửa mã", "Đọc lý do, trả lời nếu muốn làm tiếp"], ["Agent đã dừng", "Xem lý do rồi quyết định"],
    ["Đề xuất đã cũ", "Yêu cầu phân tích lại"], ["Cần chọn lại model", "Chọn model ở AI & Provider"],
    ["Chờ chọn model", "Chọn model ở AI & Provider"], ["Đang dừng", "Mở ticket để tiếp tục"], ["Chờ kiểm tra", "Kiểm tra bản vá"],
    ["Cần kiểm tra", "Xem lý do trong ticket"], ["Cần bổ sung", "Bổ sung thông tin vào ticket"]]);
  const boardDone = 8;

  function reportCard(item) {
    const place = cancelling(item.state) ? "cancel" : ["closed", "rejected"].includes(item.state) ? "done"
      : item.state === "queued" || item.line?.stage === "gd3" && !item.line.running ? "confirm"
      : boardMine.has(item.state) || item.idle || item.state === "waiting-gd2" && item.gd2_state === "failed" ? "mine"
      : item.state === "review-ready" ? (item.native ? "ship" : "mine") : "work";
    const label = reportState(place === "confirm" ? "queued" : item.state, item).textContent;
    const tone = place === "cancel" ? item.state === "cancelled" ? "idle" : "hold" : place === "done" ? "idle" : item.gd2_state === "quota" && place === "work" ? "hold" : place !== "mine" ? "run"
      : ["awaiting-approval", "review-ready", "waiting-model"].includes(item.state) || item.idle ? "need" : "danger";
    return { number: item.number, title: item.title, area: "ticket", at: item.seen, step: null, place, label, tone,
      line: place === "work" || place === "confirm" ? item.line : null };
  }

  function boardCards() {
    const main = activeProjectId === "all" || activeProjectId === "legacy" ? (boardSource?.items || []).map(row => {
      const running = gd2ActiveStatuses.has(row.status), failed = row.status === "failed" || !gd2StatusLabels.has(row.status);
      return { number: row.number, legacy: true, at: row.updated_at || undefined, title: row.title || "Tiến trình GĐ2",
        label: gd2StatusLabels.get(row.status) || "Chưa xác định", place: running ? "work" : failed ? "mine" : "done",
        tone: running ? "run" : failed ? "danger" : "idle", hint: "Xem tiến trình GĐ2" };
    }) : [];
    if (otherProject()) return main;
    const tickets = deliveryTickets(), reports = new Map(deliveryReports.map(item => [item.number, item]));
    const cards = tickets.map(ticket => {
      const { area, who, label, tone } = stateInfo(ticket), report = reports.get(ticket.number);
      reports.delete(ticket.number);
      if (cancelling(report?.state) || cancelling(ticket.state)) {
        return { number: ticket.number, title: ticket.title || report?.title, area, label, tone, place: "cancel", at: report?.seen };
      }
      const card = { number: ticket.number, title: ticket.title, area, label, tone, step: ticket.step, at: Date.parse(ticket.updated_at) / 1000,
        place: who === "owner" ? "mine" : who === "done" ? "done" : area === "ticket" ? "work" : "ship" };
      if (deliveryPending.has(ticket.number)) return { ...card, label: "Đang ghi lệnh của bạn", tone: "run", place: area === "ticket" ? "work" : "ship" };
      // "Waiting for the system" hides what the Agent does, and that it may wait for the Owner.
      if (ticket.state === "tracking" && who === "sys" && report) {
        const { place, label: said, tone: color, line } = reportCard(report);
        return { ...card, place, label: said, tone: color, line };
      }
      const hint = card.place === "mine" && ticket.state !== "tracking" && !ticket.paused ? deliveryNext.get(ticket.state)?.[0] : "";
      return { ...card, hint };
    });
    const all = [...cards, ...[...reports.values()].map(reportCard)];
    const asked = boardAsk && all.find(card => card.number === boardAsk.number);
    if (asked) Object.assign(asked, { place: boardAsk.to, label: "Chờ bạn xác nhận", tone: "need", hint: "", line: null, asked: true });
    return all.concat(main);
  }

  /** The cards of one Agent in the order it takes them: the running one, then the line. */
  function boardLine(cards, stage) {
    const at = card => { const index = (agentOrder || []).indexOf(card.number); return index < 0 ? Infinity : index; };
    return cards.filter(card => card.line?.stage === stage && !card.line.running)
      .sort((a, b) => (at(a) === at(b) ? 0 : at(a) - at(b)) || a.number - b.number);
  }

  // What a drop in a column does. A step that needs more than one answer, like a reconciliation, stays on the ticket.
  const boardSteps = new Map([["approve_patch", "ship"], ["create_pr", "ship"], ["merge", "ship"], ["approve_head", "ship"], ["recheck", "ship"],
    ["verify_source", "ship"], ["rework", "work"], ["approve_send", "done"], ["skip", "done"], ["reject_patch", "done"], ["stop_ticket", "mine"]]);
  const boardWords = new Map([["approve_patch", "Duyệt bản vá"], ["create_pr", "Tạo PR"], ["merge", "Merge vào main"], ["approve_head", "Duyệt lại head mới"],
    ["recheck", "Đọc lại bằng chứng"], ["verify_source", "Kiểm tra lại tin gốc"], ["rework", "Yêu cầu làm lại"], ["approve_send", "Duyệt và gửi phản hồi"],
    ["skip", "Bỏ qua phản hồi"], ["reject_patch", "Từ chối bản vá"], ["stop_ticket", "Dừng ticket này"], ["resume_ticket", "Cho chạy tiếp"],
    ["approve", "Duyệt, cho Agent sửa"], ["reject", "Từ chối đề xuất"], ["refresh", "Phân tích lại"], ["answer", "Trả lời để GĐ2 làm tiếp"],
    ["cancel", "Hủy ticket và đóng issue"]]);
  const approvals = new Set(["approve_patch", "create_pr", "approve_head", "merge", "approve_send"]);

  function cancelLock(ticket, report) {
    const state = ticket?.state;
    if (ticket?.cancel_reason === "finished" || ["closed", "rejected"].includes(report?.state) && !report.can_cancel
        || ["replied", "self_replied", "skipped", "rejected"].includes(state)) return "Ticket đã kết thúc.";
    if (["pr_creating", "pr_unknown"].includes(state)) return "Chưa rõ kết quả tạo PR.";
    if (["merging", "merge_unknown"].includes(state)) return "Chưa rõ kết quả merge.";
    if (["reply_queued", "reply_unknown"].includes(state)) return "Phản hồi đang chờ gửi hoặc chưa rõ kết quả.";
    if (ticket?.cancel_reason === "merged" || /^(deploy_|content_|reply_)/.test(state)) return "PR đã merge.";
    if (ticket?.cancel_reason) return "Còn thao tác chưa rõ kết quả.";
    if (delivery?.stale) return "Cần cập nhật trạng thái GĐ3 trước.";
    if (report?.state === "invalid" || !agentOrder || report && !report.can_cancel) return "Chưa ghi được quyết định hủy.";
    return "";
  }

  /** The steps of a card: [{action, to, why}], at most one for each column. `why` says what is missing now. */
  function boardMoves(card) {
    if (card.legacy) return [];
    const ticket = deliveryTickets().find(t => t.number === card.number), report = deliveryReports.find(item => item.number === card.number);
    const moves = [], add = (action, to, why = "") => {
      if (to !== card.place && !moves.some(move => move.to === to)) moves.push({ action, to, why });
    };
    if (card.asked || card.place === "cancel") return moves;
    add("cancel", "cancel", cancelLock(ticket, report));
    if (card.place === "done" || deliveryPending.has(card.number)) return moves;
    if (ticket?.paused) {
      add("resume_ticket", card.area === "ticket" ? "work" : "ship", deliveryLock("resume_ticket", ticket));
      return moves;
    }
    if (card.place === "mine" && report && (!ticket || ticket.state === "tracking")) {
      const why = agentOrder ? "" : "Admin chưa ghi được quyết định.";
      if (report.state === "awaiting-approval") {
        if (report.actions?.includes("refresh")) add("refresh", "work", why);
        else {
          add("approve", "confirm", why);
          if (report.answerable) add("answer", "work", why);
        }
        add("reject", "done", why);
      } else if (report.state === "gd2-unclear" || report.state === "waiting-gd2") add("answer", "work", why);
      else if (["execution-failed", "stale", "model-blocked"].includes(report.state)) add("refresh", "work", why);
      return moves;
    }
    const [, , primary, secondary = [], more = []] = ticket && deliveryNext.get(ticket.state) || [];
    for (const action of [primary, ...secondary, ...more]) {
      if (!boardSteps.has(action)) continue;
      const why = deliveryLock(action, { blocked: [], ...ticket });
      if (approvals.has(action)) add(action, "confirm", why);
      add(action, boardSteps.get(action), why);
    }
    return moves;
  }

  let boardAsk = null; // {number, to}: dropped, and not confirmed yet
  let boardUndo = null;
  let boardSaving = 0;
  let boardDrag = null;

  /** Opens the confirmation of a step. The card already stands in its new column and goes back when it is not confirmed. */
  async function askBoardMove(number, { action, to }) {
    const id = {};
    boardAsk = { number, to };
    askBoardMove.last = id;
    deliveryToast = "";
    boardUndo = null;
    deliveryKey = "";
    renderDelivery();
    const mine = () => askBoardMove.last === id && boardAsk?.number === number && active && view === "agents" && deliveryArea === "overview";
    const fail = message => {
      if (!mine()) return;
      boardAsk = null;
      deliveryToast = message;
      deliveryKey = "";
      renderDelivery();
      deliveryView.querySelector('[data-key="card-' + number + '"]')?.focus({ preventScroll: true });
    };
    const decision = decisionLabels.has(action);
    try {
      const response = await request((decision ? "/api/agent-reports/" : "/api/delivery/tickets/") + number);
      if (!mine()) return;
      if (!response?.ok) throw new Error();
      const item = await response.json();
      if (!mine()) return;
      deliveryPressed = deliveryView.querySelector('[data-key="card-' + number + '"]');
      if (decision) {
        const allowed = action === "cancel" ? item.can_cancel : action === "answer" ? item.answerable : item.actions?.includes(action);
        if (!allowed) return fail("#" + number + " đã đổi, chưa ghi nhận gì. Mở ticket để xem bản mới.");
        openDeliveryDialog(decisionSpec(action, item));
        return;
      }
      const reason = deliveryLock(action, item);
      if (reason) return fail("#" + number + ": " + reason);
      deliveryTicket = item;
      openTicketAction(action, number);
    } catch {
      fail("Không tải được #" + number + ". Chưa ghi nhận gì, hãy thử lại.");
    }
  }

  /** The dialog of a decision about a proposal: what the Agent found, what it will do, what this allows. */
  function decisionSpec(action, item) {
    const number = item.number, plan = item.plan, intro = element("p");
    intro.append(element("b", "", "Ticket #" + number), document.createTextNode(item.title ? " · " + item.title : ""));
    const titles = { approve: "Duyệt đề xuất", reject: "Từ chối đề xuất", refresh: "Phân tích lại", answer: "Trả lời GĐ2" };
    const spec = { title: titles[action] + " · #" + number, ok: decisionLabels.get(action), action, ticket: number, revision: 0, body: [intro], payload: () => ({}) };
    if (action === "cancel") {
      const current = () => deliveryTickets().find(ticket => ticket.number === number);
      spec.title = "Hủy ticket #" + number + "?";
      spec.body.push(element("p", "", "Agent sẽ ngừng xử lý và đóng issue trên GitHub. Tin nhắn GĐ1 và lịch sử vẫn được giữ."),
        element("p", "agent-note", current()?.open_pr ? "PR đang mở sẽ được giữ nguyên và không được merge."
          : "Nếu có PR đang mở, PR vẫn mở và không được merge."));
      spec.guard = () => cancelLock(current(), deliveryReports.find(row => row.number === number));
      spec.send = password => request("/api/agent-reports/" + number + "/decision", { method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": item.csrf_token },
        body: JSON.stringify({ action, confirm_password: password }) });
      spec.accepted = () => {
        deliveryPending.delete(number);
        deliveryReports = [...deliveryReports.filter(row => row.number !== number), { number, title: item.title, seen: item.seen, state: "cancelling" }];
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
        if (plan.findings.length) box.append(element("h3", "", "Tệp sẽ sửa"), ...richLines(plan.findings.map(found => "`" + found.path + "`")));
      }
      spec.body.push(box);
    } else if (item.note) spec.body.push(element("p", "agent-quote", item.note));
    let answer = null;
    if (action === "answer") {
      const field = answerField(item, true, "delivery-field-answer");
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
      const now = deliveryReports.find(row => row.number === number);
      return !now || now.state !== item.state ? "Báo cáo đã đổi. Đóng hộp và xem lại." : answer && !answer.value.trim() ? "Hãy ghi câu trả lời." : "";
    };
    spec.send = password => request("/api/agent-reports/" + number + "/decision", { method: "POST",
      headers: { "Content-Type": "application/json", "X-CSRF-Token": item.csrf_token },
      body: JSON.stringify({ action, revision: item.revision, confirm_password: password,
        ...(answer ? { note: answer.value.trim() } : {}), ...(carries ? { delivery: true } : {}) }) });
    spec.accepted = reply => {
      if (answer) agentNotes.delete(number);
      // Shown at once; the next reading brings what the server made of it.
      const line = action === "approve" ? { stage: "gd3", running: false } : action === "reject" ? null : { stage: "gd2", running: false };
      deliveryReports = deliveryReports.map(row => row.number !== number ? row
        : { ...row, idle: false, line, state: { approve: "queued", reject: "rejected", refresh: "refreshing", answer: "refreshing" }[action] });
      if (reply.delivery === false) return "Đã duyệt #" + number + ". GĐ3 chưa nhận được quyền, bạn sẽ cần duyệt bản vá.";
      return { approve: "Đã duyệt #" + number + ". Agent sẽ sửa khi tới lượt.", reject: "Đã từ chối đề xuất #" + number + ".",
        refresh: "GĐ2 sẽ phân tích lại #" + number + ".", answer: "Đã gửi câu trả lời. GĐ2 làm tiếp #" + number + " sau khoảng một phút." }[action];
    };
    return spec;
  }

  /** Saves the order of the lines. The board shows it at once and takes it back when the server refuses. */
  async function saveBoardOrder(numbers, text, undo = true) {
    const before = agentOrder;
    const mine = { order: numbers, seen: before };
    if (!before || JSON.stringify(numbers) === JSON.stringify(before)) return;
    agentOrder = numbers;
    deliveryToast = text;
    boardUndo = undo ? () => saveBoardOrder(before, "Đã trả lại thứ tự cũ.", false) : null;
    deliveryKey = "";
    renderDelivery();
    let problem = "Chưa rõ đã lưu thứ tự hay chưa. Đang đọc lại.";
    boardSaving++;
    try {
      const response = await request("/api/agent-reports/order", { method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": agentToken }, body: JSON.stringify(mine) });
      if (!response) return;
      if (response.ok) return void refreshAgentReports();
      problem = response.status === 409 ? "Hàng chờ vừa đổi ở nơi khác. Đang đọc lại, hãy xếp lại nếu cần." : "Không lưu được thứ tự. Đã trả lại như cũ.";
    } catch { /* told below */ } finally { boardSaving--; }
    if (agentOrder === numbers) agentOrder = before;
    deliveryToast = problem;
    boardUndo = null;
    deliveryKey = "";
    renderDelivery();
    void refreshAgentReports();
  }

  /** Puts a ticket at a place of its line, 0 first. The other line keeps its order. */
  function placeInLine(number, index) {
    const cards = boardCards(), stage = cards.find(card => card.number === number)?.line?.stage;
    if (!stage) return;
    const lines = { gd2: boardLine(cards, "gd2"), gd3: boardLine(cards, "gd3") };
    const line = lines[stage].map(card => card.number).filter(other => other !== number);
    line.splice(index, 0, number);
    const other = stage === "gd2" ? lines.gd3 : lines.gd2;
    if (line.join() === lines[stage].map(card => card.number).join()) return;
    void saveBoardOrder([...line, ...other.map(card => card.number)],
      index ? "#" + number + " xếp thứ " + (index + 1) + " trong hàng chờ." : "#" + number + " là việc kế tiếp của Agent.");
  }

  function ago(seconds) {
    const minutes = Math.floor((Date.now() / 1000 - seconds) / 60);
    if (!Number.isFinite(minutes)) return "";
    return minutes < 1 ? "vừa xong" : minutes < 60 ? minutes + " phút" : minutes < 1440 ? Math.floor(minutes / 60) + " giờ" : Math.floor(minutes / 1440) + " ngày";
  }

  async function openBoardProgress(number) {
    const dialog = $("board-progress"), body = $("board-progress-body");
    const key = String(number);
    dialog.dataset.ticket = key;
    setText($("board-progress-title"), boardSource.main + " · #" + key);
    setText(body, "Đang tải tiến trình GĐ2…");
    dialog.showModal();
    try {
      const response = await request("/api/gd2/progress/" + key + "?project=legacy");
      if (!response?.ok) throw new Error();
      const { progress } = await response.json();
      if (!dialog.open || dialog.dataset.ticket !== key) return;
      if (!progress || progress.issue_number !== number) throw new Error();
      paintGd2Panel(body, progress, number);
    } catch {
      if (dialog.open && dialog.dataset.ticket === key) setText(body, "Không tải được tiến trình GĐ2 của ticket này.");
    }
  }

  function boardCard(card, index = -1, line = []) {
    const item = element("li", "board-item"), button = element("button", "board-card"), top = element("span", "agent-line"), foot = element("span", "board-foot");
    button.type = "button";
    const key = (card.legacy ? "legacy-" : "") + card.number;
    button.dataset.key = "card-" + key;
    top.append(element("b", "", "#" + card.number), deliveryTag(card.label, card.tone));
    if (activeProjectId === "all" && boardSource?.items.length) {
      button.append(element("span", "board-project-name", card.legacy ? boardSource.main
        : seenProjects.get(String(boardSource.report_project)) || "Microbig"));
    }
    button.append(top, element("strong", "", card.title || "Chưa đọc được tên ticket"));
    const hint = card.legacy || card.place === "mine" ? card.hint || boardHints.get(card.label) : "";
    if (hint) button.append(element("span", "board-hint", hint + " ›"));
    const since = ago(card.at), step = card.place === "done" ? 0 : card.step;
    foot.append(element("span", index === 0 ? "board-next" : "", index === 0 ? "Việc kế tiếp" : index > 0 ? "Thứ " + (index + 1) + " trong hàng"
      : step ? "Bước " + step + "/7 · " + deliverySteps[step - 1] : ""),
      element("span", "", since === "vừa xong" || !since ? since : card.place === "mine" ? "chờ " + since : since + " trước"));
    button.append(foot);
    button.addEventListener("click", event => {
      if (card.legacy) return void openBoardProgress(card.number);
      deliveryRowAt = event.timeStamp;
      setDeliveryArea(card.area, card.number, true);
    });
    item.dataset.number = key;
    item.append(button);
    const moves = boardMoves(card), sorted = index >= 0 && line.length > 1;
    if (moves.some(move => !move.why) || sorted) item.dataset.drag = sorted ? "line" : "step";
    const locked = moves.find(move => move.action === "cancel")?.why;
    if (locked) button.append(element("span", "board-lock", "Không thể hủy. " + locked));
    // A delivery approval can be dropped on two columns. Offer the same action just once.
    const actions = [];
    for (const [to, title] of boardColumns) {
      const move = moves.find(entry => entry.to === to);
      if (!move || actions.some(item => item.operation === move.action)) continue;
      const { action, why } = move;
      actions.push({ operation: action, group: "Chuyển trạng thái", text: title + " · " + boardWords.get(action) + (why ? " · " + why : ""),
        disabled: Boolean(why), run: () => void askBoardMove(card.number, move) });
    }
    if (sorted) {
      const put = (operation, text, to, disabled) => actions.push({ operation, group: "Thứ tự trong hàng chờ",
        text, disabled, run: () => placeInLine(card.number, to) });
      put("first", "Làm việc này trước tiên", 0, index === 0);
      put("up", "Lên một bậc", index - 1, index === 0);
      put("down", "Xuống một bậc", index + 1, index === line.length - 1);
    }
    if (actions.length) {
      const more = rowActions("#" + card.number, actions, true);
      more.querySelector(".icon-btn").dataset.key = "more-" + card.number;
      item.append(more);
    }
    return item;
  }

  const calm = matchMedia("(prefers-reduced-motion: reduce)");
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
    } else if (board && otherProject()) {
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
      const was = from?.number === Number(number) ? from : before.get(number)?.[1];
      if (!was || !now.width || Math.abs(was.left - now.left) + Math.abs(was.top - now.top) < 2) continue;
      node.animate([{ transform: `translate(${was.left - now.left}px, ${was.top - now.top}px)` }, { transform: "none" }],
        { duration: 220, easing: "cubic-bezier(.2, .8, .2, 1)" });
    }
  }

  // --- dragging a card: with a mouse at once, with a finger after a short hold, so that the page still scrolls ---
  let boardPress = null;
  const inside = (box, x, y) => x >= box.left && x <= box.right && y >= box.top && y <= box.bottom;

  function dropNode(tag, { action, to, why }, where) {
    const node = element(tag, "board-drop"), label = element("div");
    node.dataset.place = to;
    node.dataset.state = why ? "no" : "ok";
    label.append(element("strong", "", boardWords.get(action)), element("span", "", why || where));
    node.append(label);
    return node;
  }

  function startBoardDrag() {
    const { item, button, x, y } = boardPress, number = Number(item.dataset.number);
    const card = boardCards().find(one => one.number === number), board = item.closest(".board");
    clearTimeout(boardPress.timer);
    if (!card || !board || deliveryDialog.open) { boardPress = null; return; }
    const box = item.getBoundingClientRect(), ghost = element("div", "board-ghost"), copy = button.cloneNode(true);
    delete copy.dataset.key;
    copy.tabIndex = -1;
    ghost.setAttribute("aria-hidden", "true");
    ghost.append(copy);
    ghost.style.width = box.width + "px";
    copy.style.transformOrigin = (x - box.left) + "px " + (y - box.top) + "px";
    const columns = [...board.querySelectorAll(".board-column")], moves = boardMoves(card), drops = [];
    const bounds = board.getBoundingClientRect();
    const hiddenTarget = columns.some(column => {
      if (!moves.some(move => move.to === column.dataset.place && !move.why)) return false;
      const rect = column.getBoundingClientRect();
      return rect.left < Math.max(0, bounds.left) - 1 || rect.right > Math.min(innerWidth, bounds.right) + 1
        || rect.bottom < 44 || rect.top > innerHeight - 44;
    });
    const dock = hiddenTarget ? element("div", "board-dock") : null;
    for (const column of columns) {
      const move = moves.find(one => one.to === column.dataset.place);
      if (!move) {
        if (column.dataset.place !== card.place) column.dataset.dim = "";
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
    boardDrag = { ...boardPress, number, card, board, ghost, dock, drops, dx: x - box.left, dy: y - box.top, target: null, moved: false,
      originX: x, originY: y,
      list: item.dataset.drag === "line" ? item.parentElement : null, scroller };
    boardPress = null;
    item.dataset.lifted = "";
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
    if (!drag.list || found || !inBoard) return;
    const stack = drag.scroller.getBoundingClientRect();
    if (x < stack.left || x > stack.right) return;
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
    const box = drag.ghost.getBoundingClientRect(), place = drag.list ? [...drag.list.children].indexOf(drag.item) : -1;
    boardDropped = { number: drag.number, left: box.left, top: box.top };
    drag.ghost.remove();
    drag.dock?.remove();
    for (const { node } of drag.drops) node.remove();
    for (const column of drag.board.querySelectorAll("[data-dim]")) delete column.dataset.dim;
    delete drag.item.dataset.lifted;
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
    if (move && !move.why) return void askBoardMove(drag.number, move);
    if (move) {
      deliveryToast = "#" + drag.number + " chưa chuyển được. " + move.why;
      boardUndo = null;
    } else if (drop && drag.moved && inside(drag.scroller.getBoundingClientRect(), drag.x, drag.y)) placeInLine(drag.number, place);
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
    if (!boardDrag || event.key !== "Escape") return;
    event.preventDefault();
    event.stopImmediatePropagation();
    endBoardDrag(false);
  }, true);
  deliveryView.addEventListener("touchmove", event => { if (boardDrag) event.preventDefault(); }, { passive: false });
  deliveryView.addEventListener("contextmenu", event => { if (boardDrag || boardPress?.touch) event.preventDefault(); });
  // What a menu held back is drawn once it is closed.
  deliveryView.addEventListener("focusout", () => setTimeout(releaseDelivery));

  function boardNode() {
    const wrap = element("div", "board-wrap"), strip = element("nav", "board-status"), board = element("div", "board"), cards = boardCards();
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
      const edge = board.getBoundingClientRect(), columns = [...board.children];
      const selected = columns.find(column => column.dataset.place === board.dataset.current).getBoundingClientRect();
      if (selected.left >= edge.left - 1 && selected.right <= edge.right + 1) return;
      const left = column => Math.abs(column.getBoundingClientRect().left - edge.left);
      const next = board.scrollLeft + board.clientWidth >= board.scrollWidth - 1 ? columns.at(-1)
        : columns.reduce((best, column) => left(column) < left(best) ? column : best);
      markColumn(board, next.dataset.place);
    });
    for (const [place, title, empty] of boardColumns) {
      const rows = cards.filter(card => card.place === place);
      // What waits for the Owner: trouble first, then the longest wait. Elsewhere: the latest news first.
      rows.sort((a, b) => place === "mine" ? (b.tone === "danger") - (a.tone === "danger") || (a.at || 0) - (b.at || 0) : (b.at || 0) - (a.at || 0));
      const column = element("section", "board-column"), list = element("ul", "board-cards");
      column.id = "board-" + place;
      column.dataset.place = place;
      column.setAttribute("aria-label", title);
      const jump = element("button", "chip", title + " ");
      jump.type = "button";
      jump.dataset.key = "status-" + place;
      jump.dataset.place = place;
      jump.setAttribute("aria-controls", column.id);
      jump.append(element("span", "delivery-count", String(rows.length)));
      jump.addEventListener("click", () => {
        board.scrollLeft += column.getBoundingClientRect().left - board.getBoundingClientRect().left;
        markColumn(board, place);
      });
      strip.append(jump);
      const stack = element("div", "board-stack");
      column.append(countHeading(title, rows.length), stack);
      if (!rows.length) stack.append(element("p", "agent-note", empty));
      const stage = place === "work" ? "gd2" : place === "confirm" ? "gd3" : null;
      const waiting = stage && agentOrder ? boardLine(rows, stage) : [];
      for (const card of waiting) rows.splice(rows.indexOf(card), 1);
      const most = place === "done" ? boardDone : rows.length;
      list.append(...rows.slice(0, most).map(card => boardCard(card)));
      if (rows.length) stack.append(list);
      if (waiting.length) {
        const name = stage === "gd3" ? "Chờ sửa mã" : "Chờ phân tích";
        const line = element("ul", "board-cards board-line");
        line.setAttribute("aria-label", name + ", việc làm trước ở trên");
        line.append(...waiting.map((card, index) => boardCard(card, index, waiting)));
        stack.append(element("h4", "board-line-name", name + " · Agent làm từ trên xuống"), line);
      }
      if (rows.length > most) {
        const more = element("details", "delivery-more"), rest = element("ul", "board-cards");
        rest.append(...rows.slice(most).map(card => boardCard(card)));
        more.append(element("summary", "", "Xem thêm " + (rows.length - most) + " ticket"), rest);
        stack.append(more);
      }
      board.append(column);
    }
    markColumn(board, "mine", false);
    return wrap;
  }

  // The menu tells on every page how many tickets wait for the Owner.
  function paintTicketCount() {
    const count = boardCards().filter(card => card.place === "mine").length, badge = $("nav-agent-count");
    badge.hidden = !count;
    setText(badge, count ? number(count) : "");
    badge.title = count ? number(count) + " ticket cần bạn" : "";
    if (count) $("agent-view-link").setAttribute("aria-label", "Báo cáo Agent, " + number(count) + " ticket cần bạn");
    else $("agent-view-link").removeAttribute("aria-label");
  }

  let ticketTimer = null;
  async function watchTickets() {
    clearTimeout(ticketTimer);
    if (!active) return;
    const current = session, elsewhere = () => active && current === session && view !== "agents"; // that page reads them itself
    try {
      if (elsewhere() && !document.hidden) {
        const [reports, state, source] = await Promise.all([request("/api/agent-reports"), request("/api/delivery"), readBoardSource()]);
        if (reports?.ok && state && elsewhere()) {
          const { items, chat_id: chat } = await reports.json(), data = state.ok ? await state.json() : null;
          if (elsewhere()) {
            agentChat = chat ?? null;
            setBoardSource(source);
            deliveryReports = items;
            delivery = data?.configured === true ? data : null;
            paintTicketCount();
            deliveryReports = [];
            delivery = null;
          }
        }
      }
    } catch {
      // The number on the menu stays; the next reading corrects it.
    } finally {
      if (active && current === session) ticketTimer = setTimeout(watchTickets, 60000);
    }
  }

  const areaButton = (area, label, primary) => deliveryButton(label, primary ? "delivery-primary" : "",
    () => setDeliveryArea(area, null), "goto-" + area);

  function overviewRow(number, title, note, area) {
    const item = element("li");
    const button = element("button", "delivery-row");
    button.type = "button";
    button.dataset.key = "row-" + number + "-" + note;
    const main = element("span", "delivery-row-main");
    const name = element("b");
    name.append(element("span", "sr", "Mở ticket "), document.createTextNode("#" + number + (title ? " · " + title : "")));
    main.append(name, element("span", "agent-note", note));
    const go = element("span", "delivery-row-go", "Mở ›");
    go.setAttribute("aria-hidden", "true");
    button.append(main, element("span", "sr", ", xem tại khu " + deliveryAreas.find(a => a[0] === area)[1]), go);
    button.addEventListener("click", event => {
      deliveryRowAt = event.timeStamp;
      setDeliveryArea(area, number);
    });
    item.append(button);
    return item;
  }

  function countHeading(text, count) {
    const heading = element("h3", "", text + " ");
    heading.append(element("span", "delivery-count", String(count)));
    return heading;
  }

  function overviewNodes() {
    const overview = deliveryOverview();
    const tickets = deliveryTickets();
    const head = element("div", "agent-line board-heading");
    const link = element("a", "delivery-link", "Quản lý dự án");
    link.href = "#secrets/projects";
    head.append(element("h2", "", "Bảng ticket"));
    if (overview && !otherProject()) {
      const stamp = element("span", "agent-note");
      stamp.append(element("span", "board-updated", "Cập nhật "), time(overview.heartbeat_at));
      head.append(stamp);
    }
    head.append(link);
    if (otherProject()) return [head, boardNode()];
    const about = element("p", "agent-note", matchMedia("(pointer: coarse), (max-width: 767px)").matches
      ? "Dùng ⋯ hoặc giữ thẻ để chuyển bước." : "Dùng ⋯ hoặc kéo thẻ để chuyển trạng thái và xếp lại hàng chờ.");
    if (!overview) return [head, about, boardNode()];
    const alerts = element("section", "delivery-card");
    alerts.setAttribute("aria-label", "Cảnh báo Admin");
    const alertList = element("ul", "delivery-list-rows");
    for (const alert of overview.alerts) {
      if (alert.ticket === null) {
        alertList.append(element("li", "", deliveryAlerts.get(alert.kind) + " · " + stamp(alert.first_at)));
        continue;
      }
      const ticket = tickets.find(t => t.number === alert.ticket);
      if (!ticket) continue;
      alertList.append(overviewRow(ticket.number, ticket.title,
        (deliveryAlerts.get(alert.kind) || alert.kind) + " · " + stamp(alert.first_at), stateInfo(ticket).area));
    }
    const found = alertList.childElementCount;
    if (found) alerts.classList.add("delivery-alerts");
    else alertList.append(element("li", "", "Không có cảnh báo."));
    alerts.append(countHeading("Cảnh báo Admin", found), alertList, element("p", "agent-note",
      "Gửi thêm tới nhóm Ops: " + (overview.policy.ops_alert ? "đang bật" : "đang tắt") + ". Không bao giờ gửi lỗi vào nhóm nguồn."));
    const policy = overview.policy;
    const mode = deliveryCardBlock("Chế độ cho ticket mới", pairs([["GĐ3", policy.enabled ? "Đang bật" : "Đang tắt"],
      ["Merge", policy.auto_merge ? "Agent được ủy quyền" : "Thủ công (mặc định)"],
      ["Phản hồi", policy.auto_send ? "Tự gửi khi đủ điều kiện" : "Tự gửi với ticket đã cho Agent xử lý, còn lại Owner duyệt"],
      ["Xếp hàng tự làm", tickets.filter(t => t.state === "merge_queued" || t.state === "reply_queued").length + " ticket"]]));
    if (found) return [head, about, alerts, boardNode(), mode]; // trouble stands above the board
    const grid = element("div", "delivery-grid");
    grid.append(alerts, mode);
    return [head, about, boardNode(), grid];
  }

  function switchRow([key, title, text]) {
    const policy = deliveryPolicy();
    const child = key !== "enabled";
    const on = Boolean(policy[key]);
    let why = "";
    if (delivery.stale) why = " Dữ liệu cũ: làm mới rồi mới đổi.";
    else if (!on && policy.stopped) why = " Đang dừng khẩn cấp.";
    else if (!on && child && !policy.enabled) why = " Bật GĐ3 trước.";
    else if (!on && !child && !deliveryOverview().route_live) why = " Listener chưa chạy live.";
    const row = element("label", "delivery-switch");
    const input = element("input");
    input.type = "checkbox";
    input.checked = on;
    input.disabled = Boolean(why) || deliveryPending.has("policy");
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
    policy.append(element("h3", "", "Chính sách GĐ3 · Microbig"), ...deliverySwitches.map(switchRow));
    if (deliveryPending.has("policy")) {
      policy.append(element("p", "delivery-why", "Đang chờ worker: " + deliveryPending.get("policy").label));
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
        const cells = [stamp(row.at), row.actor, row.ticket ? "#" + row.ticket : "—", word, detail];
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
    const policy = deliveryPolicy();
    const phase = $("delivery-phase");
    const unknown = !policy;
    setText(phase, unknown ? "GĐ3: chưa đọc được trạng thái" : !policy.enabled ? "GĐ3: đang tắt"
      : policy.stopped ? "GĐ3: đang dừng khẩn cấp" : agentOff.includes("gd3") ? "GĐ3: không nhận việc mới" : "GĐ3: đang bật");
    phase.dataset.tone = unknown || !policy.enabled ? "idle" : policy.stopped ? "danger" : agentOff.includes("gd3") ? "idle" : "ok";
    const stop = $("delivery-stop");
    const resume = Boolean(policy?.stopped);
    setText(stop, resume ? "Tiếp tục GĐ3" : "Dừng khẩn cấp");
    stop.classList.toggle("delivery-primary", resume);
    stop.classList.toggle("delivery-danger", !resume);
    // Stopping stays possible with an old view; resuming does not.
    stop.disabled = resume ? delivery.stale : Boolean(policy) && !policy.enabled && !delivery.stale;
    for (const [area] of deliveryAreas) {
      const tab = $("delivery-tab-" + area);
      const selected = area === deliveryArea;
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
    const refresh = () => deliveryButton("Làm mới", "", () => refreshAgentReports(), "refresh");
    if (deliveryFailed) add("need", "Không tải được trạng thái GĐ3.", "Chưa có thao tác nào được thực hiện.", refresh());
    else if (delivery.stale) add("need", overview ? "Dữ liệu cũ (" + time(overview.heartbeat_at) + ")." : "Worker GĐ3 chưa ghi trạng thái.",
      "Các thao tác GĐ3 đang khóa, trừ dừng khẩn cấp.", refresh());
    if (policy) {
      if (!policy.enabled && deliveryArea !== "config") {
        add("idle", "GĐ3 đang tắt.", "Không tạo PR, không merge, không gửi. Duyệt đề xuất, xem và tải bản vá vẫn dùng được.",
          areaButton("config", "Mở cấu hình GĐ3"));
      }
      if (policy.stopped) add("danger", "Đã dừng khẩn cấp.",
        "Không có thao tác GĐ3 mới, kể cả việc đang xếp hàng. Yêu cầu đã gửi ra ngoài vẫn được đọc kết quả và đối soát.");
      if (policy.enabled && overview.capabilities.github_denied) {
        add("need", "Thiếu quyền GitHub.", "Không tạo được PR và không merge được. Vẫn xem được trạng thái.");
      }
      if (policy.enabled && !overview.capabilities.github_write) {
        add("need", "Chưa được ghi GitHub.", "Không tạo được PR và không merge được. Vẫn xem được trạng thái.");
      }
    }
    if (deliveryToast && !deliveryInDetail()) {
      add("idle", "Thông báo:", deliveryToast);
    }
    redraw(deliveryNotice, notices);
  }

  function deliveryListNodes() {
    const tickets = deliveryTickets();
    const mine = tickets.filter(t => actionable(t) && stateInfo(t).area === deliveryArea);
    const rest = tickets.filter(t => !mine.includes(t));
    const nodes = [];
    for (const [title, rows] of [["Cần bạn làm ở khu này", mine], ["Ticket GĐ3 khác", rest]]) {
      if (!rows.length) continue;
      const heading = element("li", "delivery-group");
      heading.append(element("h3", "", title + " (" + rows.length + ")"));
      nodes.push(heading);
      for (const ticket of rows) {
        const info = stateInfo(ticket);
        const item = element("li");
        const button = element("button");
        button.type = "button";
        button.dataset.issue = button.dataset.key = String(ticket.number);
        button.setAttribute("aria-current", String(ticket.number === deliveryNumber));
        const top = element("span", "agent-line");
        top.append(element("b", "", "#" + ticket.number), deliveryTag(info.label, info.tone));
        button.append(top, element("strong", "", ticket.title));
        item.append(button);
        nodes.push(item);
      }
    }
    return nodes;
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
    if (delivery && (deliveryHeld || boardDrag || $("board-progress").open || deliveryView.querySelector(".row-menu:not([hidden])"))) {
      deliveryOwed = true;
      return;
    }
    const main = agentDashboard;
    const outside = !main.hidden && otherProject();
    if (!delivery && !outside) {
      main.classList.remove("delivery-on", "delivery-wide", "delivery-detailed");
      for (const node of [deliveryBar, deliveryNotice, deliveryView, deliveryCard, deliveryDetail, deliveryList]) node.hidden = true;
      for (const node of [deliveryNotice, deliveryView, deliveryCard, deliveryDetail, deliveryList]) node.replaceChildren();
      deliveryKey = deliveryCardKey = "";
      agentList.hidden = agentBody.hidden = false;
      if (deliveryReports.length) renderReports(deliveryReports);
      return;
    }
    const overview = deliveryOverview();
    if (outside) deliveryArea = "overview";
    else if (!deliveryArea) deliveryArea = overview?.policy.enabled || deliveryReports.length ? "overview" : "ticket";
    const tickets = deliveryTickets();
    if (!tickets.some(t => t.number === deliveryNumber)) {
      deliveryNumber = (tickets.find(t => actionable(t) && stateInfo(t).area === deliveryArea) || tickets[0])?.number ?? null;
    }
    const number = deliveryInDetail() ? deliveryNumber : agentNumber;
    const ticket = deliveryTicket?.number === number ? deliveryTicket : null;
    const key = JSON.stringify([delivery?.stale, overview, deliveryArea, number, ticket, deliveryReports, activeProjectId, boardSource,
      deliveryHistory, deliveryFailed, deliveryToast, [...deliveryPending], boardAsk, agentOrder, Boolean(boardUndo)]);
    main.classList.add("delivery-on");
    deliveryBar.hidden = deliveryNotice.hidden = false;
    deliveryView.dataset.area = deliveryArea;
    renderDeliveryBar();
    if (deliveryReports.length) renderReports(deliveryReports);
    if (key === deliveryKey) return;
    deliveryKey = key;
    if (outside) deliveryNotice.replaceChildren();
    else renderDeliveryNotice();
    const hasTickets = tickets.length > 0;
    let wide = null;
    if (deliveryArea === "config") {
      wide = overview ? configNodes() : [deliveryEmpty("Chưa đọc được cấu hình", "Worker GĐ3 chưa ghi trạng thái.")];
    } else if (deliveryArea === "overview" && (hasTickets || deliveryReports.length || otherProject() || boardSource?.items.length)) {
      wide = overviewNodes();
    } else if (deliveryArea !== "ticket" && !hasTickets) {
      wide = [overview?.policy.enabled
        ? deliveryEmpty("Chưa có ticket GĐ3 mới", "GĐ3 đã bật. Ticket tạo trước thời điểm bật không được đưa vào đây.",
          areaButton("ticket", "Xem báo cáo Agent hiện có", true))
        : deliveryEmpty("GĐ3 đang tắt", "Báo cáo Agent hiện có vẫn dùng được ở Xử lý ticket.",
          areaButton("ticket", "Mở Xử lý ticket", true), areaButton("config", "Mở Cấu hình & lịch sử"))];
    }
    main.classList.toggle("delivery-wide", Boolean(wide));
    deliveryView.hidden = !wide;
    withBoardMotion(() => redraw(deliveryView, wide ? [deliveryToastNode(), ...wide] : []));
    const detailed = !wide && deliveryInDetail();
    main.classList.toggle("delivery-detailed", detailed);
    deliveryList.hidden = deliveryDetail.hidden = !detailed;
    agentList.hidden = agentBody.hidden = detailed;
    redraw(deliveryList, detailed ? deliveryListNodes() : []);
    redraw(deliveryDetail, !detailed ? [] : !ticket ? [element("p", "agent-note", "Đang tải ticket…")]
      : [deliveryToastNode(), detailHead(ticket), element("p", "agent-note", modeText(ticket)), ...stepNodes(ticket),
        nextCard(ticket, deliveryArea), followed(ticket) ? showProgress(deliveryProgress, ticket.number, true) : null,
        ...(deliveryArea === "pr" ? prArea(ticket) : replyArea(ticket)), ticketHistory(ticket)]);
    deliveryCard.hidden = !(deliveryArea === "ticket" && (ticket || deliveryToast));
    redraw(deliveryCard, deliveryCard.hidden ? [] : !ticket ? [deliveryToastNode()]
      : [deliveryToastNode(), detailHead(ticket), element("p", "agent-note", modeText(ticket)), ...stepNodes(ticket), nextCard(ticket, "ticket")]);
    if (deliveryFocus) {
      const host = detailed ? deliveryDetail : deliveryArea !== "ticket" ? deliveryView
        : deliveryCard.hidden || !ticket ? agentBody : deliveryCard;
      const title = host.querySelector("h2");
      if (title && (!detailed || ticket)) {
        deliveryFocus = false;
        title.tabIndex = -1;
        title.focus({ preventScroll: true });
        window.scrollTo(0, 0);
      }
    }
  }

  function settlePending() {
    for (const [target, sent] of deliveryPending) {
      const view = target === "policy" ? deliveryPolicy() : deliveryTickets().find(t => t.number === target);
      if (!view || view.revision !== sent.revision) deliveryPending.delete(target);
    }
  }

  /** Opens the ticket of the address once it is known where it is. True when that starts a new reading. */
  function openWanted() {
    const wanted = agentWanted, ticket = deliveryTickets().find(t => t.number === wanted);
    agentWanted = null;
    if (wanted === null) return false;
    const found = ticket || deliveryReports.some(item => item.number === wanted);
    // Existing deep links always name a Microbig ticket.
    if (found && otherProject()) {
      selectProject("all", { reload: false });
      renderAgentScope();
    }
    if (found && delivery) {
      setDeliveryArea(ticket ? stateInfo(ticket).area : "ticket", wanted, true);
      return true;
    }
    if (found) agentDashboard.classList.add("show-agent"); // no board without GĐ3: the report itself
    else {
      history.replaceState(null, "", "#agent-reports");
      deliveryArea = "overview";
      deliveryToast = "Không tìm thấy ticket #" + wanted + " ở đây.";
    }
    return false;
  }

  async function refreshDelivery() {
    const id = ++deliveryRequest;
    const fresh = () => active && view === "agents" && id === deliveryRequest;
    try {
      const response = await request("/api/delivery");
      if (!response || !fresh()) return;
      if (response.status === 404) { delivery = null; openWanted(); renderDelivery(); return; }
      if (!response.ok) throw new Error();
      const data = await response.json();
      if (!fresh()) return;
      delivery = data.configured === true ? data : null;
      deliveryFailed = false;
      if (!delivery) { openWanted(); renderDelivery(); return; }
      settlePending();
      if (openWanted()) return;
      if (!deliveryArea) deliveryArea = deliveryPolicy()?.enabled || deliveryReports.length ? "overview" : "ticket";
      if (!deliveryTickets().some(t => t.number === deliveryNumber)) deliveryNumber = null;
      if (deliveryArea === "config") {
        const history = await request("/api/delivery/history");
        if (history?.ok) deliveryHistory = (await history.json()).rows;
        if (!fresh()) return;
      }
      if (deliveryInDetail() && deliveryNumber === null) {
        deliveryNumber = (deliveryTickets().find(t => actionable(t) && stateInfo(t).area === deliveryArea)
          || deliveryTickets()[0])?.number ?? null;
      }
      const number = deliveryInDetail() ? deliveryNumber : deliveryArea === "ticket" ? agentNumber : null;
      if (deliveryTickets().some(t => t.number === number)) {
        const detail = await request("/api/delivery/tickets/" + number);
        if (!fresh()) return;
        deliveryTicket = detail?.ok ? await detail.json() : null;
        if (!fresh()) return;
      } else deliveryTicket = null;
      renderDelivery();
      // A half-typed password is never thrown away; the next poll catches up.
      if (agentItem?.number === agentNumber && agentDetailKey && !agentTyping()) renderAgentReport(agentItem);
    } catch {
      if (!fresh() || !delivery) return;
      deliveryFailed = true;
      delivery = { ...delivery, stale: true };
      renderDelivery();
    }
  }

  function setDeliveryArea(area, number, fromBoard = false) {
    rememberBoard();
    const left = area === "overview" && agentFromBoard ? /\/(\d+)$/.exec(location.hash)?.[1] ?? boardCardLeft : null;
    agentFromBoard = fromBoard;
    boardCardLeft = fromBoard ? number : null;
    agentDashboard.classList.toggle("from-board", fromBoard);
    setText($("agent-back"), fromBoard ? "‹ Bảng ticket" : "Danh sách ticket");
    agentAddress(number);
    deliveryArea = area;
    deliveryToast = "";
    boardUndo = null;
    deliveryFocus = number !== null;
    if (number !== null) {
      if (area === "ticket") {
        agentNumber = number;
        agentDetailKey = "";
        agentBody.replaceChildren(element("p", "agent-note", "Đang tải báo cáo…"));
      } else deliveryNumber = number;
      agentDashboard.classList.add("show-agent");
    } else {
      if (area === "pr" || area === "reply") deliveryNumber = null;
      agentDashboard.classList.remove("show-agent");
    }
    deliveryKey = "";
    renderDelivery();
    // Back on the board: at the card it came from, which may be in another column by now.
    if (left && !document.activeElement?.closest("#delivery-bar")) deliveryView.querySelector('[data-key="card-' + left + '"]')?.focus();
    void refreshAgentReports();
  }

  // --- confirmation dialog -------------------------------------------------------
  function openDeliveryDialog(spec) {
    deliverySpec = spec;
    deliverySending = false;
    // WebKit does not focus a button on a mouse click, so the pressed control is remembered itself.
    deliveryOpener = deliveryPressed?.isConnected ? deliveryPressed : document.activeElement;
    deliveryPressed = null;
    deliveryOpenerKey = deliveryOpener?.dataset?.key || deliveryOpener?.id || "";
    setText($("delivery-confirm-title"), spec.title);
    $("delivery-confirm-body").replaceChildren(...spec.body.filter(Boolean));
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
    paintConfirm();
    deliveryDialog.showModal();
    deliveryDialog.scrollTop = 0;
    $("delivery-confirm-title").focus({ preventScroll: true });
  }

  function dialogField(labelText, control) {
    const wrap = element("div", "delivery-field");
    control.id = "delivery-field-" + control.name;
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
    const label = action === "recheck" && ticket.state === "pr_blocked" ? "Đọc lại PR" : deliveryLabels.get(action).replace("…", "");
    const intro = element("p");
    intro.append(element("b", "", "Ticket #" + number), document.createTextNode(ticket.title ? " · " + ticket.title : ""));
    const spec = { title: label + " · #" + number, ok: label, action, ticket: number, revision: ticket.revision,
      body: [intro], payload: () => ({}) };
    const note = text => spec.body.push(element("p", "", text));
    if (action === "approve_patch") {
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
        const field = dialogField("PR", select);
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
    } else if (action === "recheck") note("Chỉ đọc lại GitHub và website. Không ghi gì ra ngoài.");
    else if (action === "reconcile") reconcileSpec(spec, ticket);
    else if (action === "edit_draft") {
      note("Chỉ sửa phần mô tả, giữ nguyên câu khung. Lưu nháp không gửi tin.");
      spec.body.push(dialogField("Nội dung nháp của ticket #" + number, textArea("draft", ticket.draft?.text, 400, true)));
      spec.payload = () => ({ draft_revision: ticket.draft.revision, text: fieldValue("draft") });
      spec.ok = "Lưu nháp";
    } else if (action === "approve_send") {
      spec.title = "Gửi một phản hồi vào tin gốc · #" + number;
      spec.ok = "Gửi phản hồi";
      spec.body.push(pairs([["Nhóm", "Microbig-DEV"], ["Topic", ticket.source.topic_id || "Không dùng topic cho tin gốc"],
        ["Trả lời tin", ticket.source.message_id]]),
      element("p", "agent-note", "Tin gốc"), element("p", "delivery-quote", ticket.source.text),
      element("p", "agent-note", "Nội dung được duyệt (nháp r" + ticket.draft.revision + ")"),
      element("p", "delivery-quote", ticket.draft.text), element("p", "", "Mỗi ticket chỉ có một phản hồi."));
      spec.payload = () => ({ draft_revision: ticket.draft.revision, draft_sha: ticket.draft.draft_sha,
        source_sha: ticket.source.source_sha });
    } else if (action === "skip") {
      note("Ticket này sẽ không được trả lời tự động.");
      spec.body.push(dialogField("Lý do", textArea("note", "", 500, true)));
      spec.payload = () => ({ note: fieldValue("note") });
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
    const ticket = deliveryTicket?.number === number ? deliveryTicket : null;
    if (!ticket || deliveryDialog.open) return;
    const reason = deliveryLock(action, ticket);
    if (reason) {
      deliveryToast = reason;
      renderDelivery();
      return;
    }
    const spec = ticketSpec(action, ticket);
    spec.guard = () => {
      const current = deliveryTickets().find(t => t.number === number);
      if (!current) return "Không còn thấy ticket này.";
      if (current.revision !== spec.revision) return "Ticket đã đổi. Đóng hộp và xem lại.";
      return deliveryLock(action, ticket) || spec.blocked || "";
    };
    openDeliveryDialog(spec);
  }

  function openSwitch(key, value) {
    const policy = deliveryPolicy();
    const names = { enabled: "GĐ3", auto_merge: "tự merge", auto_send: "tự gửi phản hồi", ops_alert: "cảnh báo Ops" };
    // Counted by the worker: a manual approval survives turning an automatic switch off.
    const waiting = deliveryOverview()?.revocable?.[key] || 0;
    const body = value
      ? [element("p", "", "Chỉ áp dụng cho ticket nhận sau khi bật. Không chạy bù cho ticket đang có."),
        key === "enabled" ? element("p", "", "Ticket nào bạn bấm Duyệt và thực thi thì Agent sửa mã, tạo PR và tự trả lời tin gốc "
          + "khi triển khai xong. Tự merge vẫn tắt, bạn là người merge.") : null]
      : [element("p", "", "Thu hồi ngay " + waiting + " ủy quyền đang chờ và chuyển về thủ công."),
        element("p", "", "Yêu cầu đã rời máy chỉ được đối soát. Bật lại không chạy bù.")];
    openDeliveryDialog({ title: (value ? "Bật " : "Tắt ") + names[key], ok: value ? "Bật" : "Tắt", action: "set_policy",
      ticket: null, revision: policy.revision, body, payload: () => ({ key, value }),
      guard: () => {
        const current = deliveryPolicy();
        if (delivery.stale) return "Dữ liệu cũ: làm mới được rồi mới thao tác.";
        if (!value) return "";
        if (current.stopped) return "Đang dừng khẩn cấp.";
        return key !== "enabled" && !current.enabled ? "GĐ3 đang tắt." : "";
      } });
  }

  function openStop() {
    const policy = deliveryPolicy();
    const resume = Boolean(policy?.stopped);
    openDeliveryDialog({ title: resume ? "Tiếp tục GĐ3" : "Dừng khẩn cấp GĐ3", ok: resume ? "Tiếp tục" : "Dừng ngay",
      action: resume ? "resume" : "emergency_stop", ticket: null, revision: policy?.revision ?? 0, payload: () => ({}),
      body: [element("p", "", resume ? "Hệ thống đối soát thao tác dở trước khi làm tiếp. Không tự chạy lại thao tác cũ."
        : "Chặn mọi thao tác GĐ3 mới và thu hồi ủy quyền đang xếp hàng. Yêu cầu đã gửi vẫn được đọc kết quả.")],
      guard: () => resume && delivery.stale ? "Dữ liệu cũ: làm mới được rồi mới tiếp tục." : "" });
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
    return "Đã ghi nhận yêu cầu. Chờ worker xử lý.";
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
    const blocked = spec.guard?.();
    if (blocked) return refuse(blocked + " Chưa ghi nhận gì.");
    const typed = deliveryPassword.disabled ? undefined : deliveryPassword.value;
    const command = { action: spec.action, ticket: spec.ticket, revision: spec.revision, payload: spec.payload() };
    deliverySending = true;
    ok.disabled = $("delivery-cancel").disabled = true;
    ok.textContent = "Đang xác nhận…";
    setStatus(error, "");
    try {
      const pending = spec.send ? spec.send(typed) : request("/api/delivery/commands", { method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": delivery.csrf_token },
        body: JSON.stringify({ ...command, confirm_password: typed }) });
      deliveryPassword.value = "";
      const response = await pending;
      if (!response || deliverySpec !== spec) return;
      const reply = await response.json();
      if (deliverySpec !== spec) return;
      deliverySending = false;
      $("delivery-cancel").disabled = false;
      if (response.status === 202 && reply.accepted) {
        deliveryToast = spec.accepted ? spec.accepted(reply) : acceptedText(spec, reply);
        boardAsk = null;
        // A stop must never look finished while revocation is unconfirmed.
        if (!spec.send && spec.action !== "emergency_stop" && reply.revocation !== "pending") {
          deliveryPending.set(spec.ticket ?? "policy", { revision: spec.revision, label: spec.title });
        }
        deliveryDialog.close();
        deliveryKey = "";
        renderDelivery();
        void refreshAgentReports();
        return;
      }
      if (reply.error === "reauth_failed" || reply.error === "reauth_required") {
        const late = reply.error === "reauth_required";
        ok.disabled = false;
        ok.textContent = spec.ok;
        if (late) setConfirm(0);
        else deliveryPassword.setAttribute("aria-invalid", "true");
        setStatus(error, late ? confirmAgain : "Mật khẩu Admin không đúng. Vui lòng nhập lại.");
        deliveryPassword.focus();
        error.scrollIntoView({ block: "nearest" });
        return;
      }
      if (reply.error === "locked") return refuse("Tạm khóa xác nhận. Vui lòng thử lại sau " + (reply.retry_after || 60) + " giây.");
      refuse(deliveryRefusals.get(reply.error) || "Không xác nhận được. Chưa rõ kết quả, hãy làm mới.");
      deliveryKey = "";
      void refreshAgentReports();
    } catch {
      if (deliverySpec !== spec) return;
      deliverySending = false;
      $("delivery-cancel").disabled = false;
      refuse("Chưa rõ kết quả. Không tự gửi lại. Đóng hộp và chờ trạng thái mới từ máy chủ.");
    }
  }

  function closeDelivery() {
    deliveryRequest++;
    deliverySpec = null;
    deliverySending = false;
    deliveryPassword.value = "";
    if (deliveryDialog.open) deliveryDialog.close();
    delivery = deliveryTicket = boardAsk = boardUndo = agentOrder = boardPosition = null;
    deliveryReports = [];
    deliveryHistory = [];
    deliveryFailed = false;
    deliveryToast = "";
    setConfirm(0);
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
    const index = deliveryAreas.findIndex(a => a[0] === deliveryArea);
    const count = deliveryAreas.length;
    const next = { ArrowRight: (index + 1) % count, ArrowLeft: (index + count - 1) % count, Home: 0, End: count - 1 }[event.key];
    if (next === undefined) return;
    event.preventDefault();
    setDeliveryArea(deliveryAreas[next][0], null);
    $("delivery-tab-" + deliveryAreas[next][0]).focus();
  });
  deliverySelect.addEventListener("change", () => setDeliveryArea(deliverySelect.value, null));
  wrapControl(deliverySelect);
  wrapControl($("board-project"));
  $("board-progress").addEventListener("close", () => {
    $("board-progress-body").replaceChildren();
    setText($("board-progress-title"), "");
    releaseDelivery();
  });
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
  deliveryList.addEventListener("click", event => {
    const button = event.target.closest("button[data-issue]");
    if (!button) return;
    deliveryNumber = Number(button.dataset.issue);
    agentAddress(deliveryNumber);
    agentDashboard.classList.add("show-agent");
    deliveryToast = "";
    deliveryFocus = phone.matches;
    deliveryKey = "";
    renderDelivery();
    void refreshDelivery();
  });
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
    const batchView = view === "batches";
    const runView = view === "runs";
    const costView = view === "costs";
    const agentView = view === "agents";
    const secretView = view === "secrets";
    $("batch-view-link")?.setAttribute("aria-current", String(batchView));
    $("run-view-link")?.setAttribute("aria-current", String(runView));
    $("costs-view-link")?.setAttribute("aria-current", String(costView));
    $("agent-view-link")?.setAttribute("aria-current", String(agentView));
    $("secrets-view-link")?.setAttribute("aria-current", String(secretView && resourceTab === "all"));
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
    let title = "Theo dõi batch";
    if (view === "runs") title = "Nhật ký lượt";
    else if (view === "costs") title = "Chi phí";
    else if (view === "agents") title = "Báo cáo Agent";
    else if (view === "secrets") {
      group = "Tài nguyên & Cài đặt";
      title = (resourceMeta[resourceTab] || resourceMeta.all).title;
    }
    if (groupNode) setText(groupNode, group);
    if (titleNode) setText(titleNode, title);
  }

  function applyResourceTab(tab) {
    resourceTab = Object.hasOwn(resourceMeta, tab) ? tab : "all";
    if (secretsDashboard) secretsDashboard.dataset.resourceTab = resourceTab;
    const meta = resourceMeta[resourceTab] || resourceMeta.all;
    if ($("secrets-title")) setText($("secrets-title"), meta.title);
    if ($("secrets-subtitle")) setText($("secrets-subtitle"), meta.subtitle);
    syncNavState();
    syncTopbar();
  }

  function syncView() {
    const id = hashId();
    const secretTabMatch = /^#secrets\/(projects|accounts|models|keys|history)$/.exec(location.hash);
    // The Codex accounts had a page of their own. Its address opens them on the page they are on now.
    const oldAccounts = secretTabMatch?.[1] === "accounts";
    const secretAnchor = oldAccounts ? [location.hash, "secret-card-codex-accounts"] : /^#(secret-card-[\w.-]+)$/.exec(location.hash);
    const nextResourceTab = oldAccounts ? "models" : secretTabMatch ? secretTabMatch[1] : "all";
    const ticketMatch = /^#agent-reports(?:\/([1-9]\d{0,9}))?$/.exec(location.hash);
    const nextView = location.hash === "#secrets" || secretTabMatch || secretAnchor ? "secrets"
      : location.hash === "#costs" ? "costs"
      : ticketMatch ? "agents"
      : id !== null || location.hash === "#runs" ? "runs" : "batches";
    if (narrowNav.matches) closeSidebarDrawer();
    if (nextView === view) {
      if (view === "runs") {
        updatePhoneView();
        selectRun(id ?? latestId());
      } else if (view === "costs") {
        refreshCosts();
      } else if (view === "agents") {
        openAgentAddress(Number(ticketMatch[1]) || null);
      } else if (view === "secrets") {
        applyResourceTab(nextResourceTab);
        if (secretAnchor) scrollSecretAnchor(secretAnchor[1]);
        else if (nextResourceTab === "projects" && !projectData && !projectRequest && secretsData?.csrf_token) {
          void loadProjects(false);
        }
      }
      return;
    }
    if (view === "agents") stopAgentReports();
    view = nextView;
    const batchView = view === "batches";
    const runView = view === "runs";
    const costView = view === "costs";
    dashboard.hidden = !runView;
    agentDashboard.hidden = view !== "agents";
    batchDashboard.hidden = !batchView;
    costsDashboard.hidden = !costView;
    secretsDashboard.hidden = view !== "secrets";
    $("filters").hidden = !runView;
    $("live-status").hidden = view === "secrets" || view === "agents" || costView;
    $("pause-button").hidden = view === "secrets" || view === "agents" || costView;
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
      stopRunUpdates();
      batchConnected = false;
      batchUnavailable = false;
      batchLastUpdate = null;
      refreshBatches();
    } else if (runView) {
      stopBatchUpdates();
      updatePhoneView();
      selectRun(id);
      if (runs.size) loadPage({ reconcile: true });
      else loadPage();
      connect();
    } else if (costView) {
      stopBatchUpdates();
      stopRunUpdates();
      refreshCosts();
    } else if (view === "agents") {
      stopRunUpdates();
      stopBatchUpdates();
      if (ticketMatch[1]) openAgentAddress(Number(ticketMatch[1]));
      else refreshAgentReports();
    } else {
      stopBatchUpdates();
      stopRunUpdates();
      const models = loadMicrobigModels(); // the board stands above the accounts and grows with it
      loadVendors();
      if (resourceTab === "projects" && !projectData && !projectRequest && secretsData?.csrf_token) {
        void loadProjects(false);
      }
      Promise.all([refreshSecrets(), oldAccounts && models]).then(() => {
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
    if (id === "secret-card-codex-auth" && secretsData?.codex_accounts) id = "secret-card-codex-accounts";
    const card = $(id);
    if (!card || !secretsDashboard.contains(card)) return;
    card.focus({ preventScroll: true });
    card.scrollIntoView({ behavior: jump || matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth" });
  }

  function showLogin(message) {
    session++;
    active = false;
    deliveryArea = deliveryNumber = null;
    deliveryPending.clear();
    clearTimeout(ticketTimer);
    $("nav-agent-count").hidden = $("logout").hidden = true;
    batchFilter = $("batch-search").value = "";
    view = null;
    resourceTab = "all";
    if (secretsDashboard) secretsDashboard.dataset.resourceTab = "all";
    document.body.classList.add("is-login");
    closeSidebarDrawer();
    closeProjectSwitcher(false);
    switcherProjectRequest?.abort();
    switcherProjectRequest = null;
    switcherProjectData = null;
    boardSource = null;
    knownChats.clear();
    seenProjects.clear();
    activeProjectId = "all";
    rebuildProjectCatalog();
    if ($("project-switcher")) $("project-switcher").hidden = true;
    if ($("project-scope-pill")) $("project-scope-pill").hidden = true;
    if ($("nav-batch-count")) {
      $("nav-batch-count").hidden = true;
      setText($("nav-batch-count"), "");
    }
    if ($("nav-run-count")) {
      $("nav-run-count").hidden = true;
      setText($("nav-run-count"), "");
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
    sessionCheck = null;
    dashboard.hidden = true;
    stopAgentReports();
    batchDashboard.hidden = true;
    costsDashboard.hidden = true;
    secretsDashboard.hidden = true;
    costsRequest?.abort();
    costsRequest = null;
    costsData = null;
    clearTimeout(gd2PollTimer);
    gd2PollTimer = null;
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
    $("secrets-updated").removeAttribute("datetime");
    setStatus($("secrets-updated"), "");
    $("secret-history-rows").replaceChildren();
    $("secret-history-table").hidden = true;
    setStatus($("secret-history-status"), "Đang đọc lịch sử…");
    setStatus($("secret-resume"), "");
    setStatus($("secrets-status"), "Đang đọc trạng thái key…");
    $("live-status").hidden = true;
    $("pause-button").hidden = true;
    $("view-nav").hidden = true;
    $("filters").hidden = true;
    $("startup-status").hidden = true;
    if (dialog.open) dialog.close();
    runs.clear();
    batches.clear();
    batchRoundCache.clear();
    batchId = null;
    batchData = null;
    batchDetailUpdated = 0;
    messageId = null;
    batchListOnPhone = true;
    for (const id of ["batches-list", "batch-messages", "batch-scope", "batch-receipts", "batch-rounds", "batch-kpis"]) {
      $(id).replaceChildren();
    }
    $("batch-kpis").hidden = true;
    $("batch-content").hidden = true;
    $("batch-empty").hidden = true;
    setStatus($("batches-status"), "Đang tải danh sách batch…");
    setStatus($("batch-detail-status"), "");
    renderList();
    selectRun(null);
    $("login-view").hidden = false;
    showLoginError(message);
    $("password").focus();
  }

  function showLoginError(message, invalid = false) {
    setStatus($("login-error"), message);
    $("password").setAttribute("aria-invalid", String(invalid));
    if (invalid) $("password").focus();
  }

  function showDashboard() {
    active = true;
    session++;
    connected = false;
    everConnected = false;
    paused = false;
    pendingCount = 0;
    lastUpdate = null;
    nextBefore = null;
    needsSnapshot = false;
    document.body.classList.remove("is-login");
    if ($("project-switcher")) $("project-switcher").hidden = false;
    updateProjectSwitcherUI();
    $("load-more").hidden = true;
    $("login-view").hidden = true;
    $("startup-status").hidden = true;
    $("live-status").hidden = false;
    $("pause-button").hidden = false;
    $("view-nav").hidden = $("logout").hidden = false;
    syncView();
    refreshSecrets();
    void watchTickets();
  }

  async function checkLogin() {
    const response = await request("/api/me");
    if (!response) return;
    if (!response.ok) throw new Error();
    showDashboard();
  }

  $("login-form").addEventListener("submit", async event => {
    event.preventDefault();
    const password = $("password");
    const submit = $("login-submit");
    const body = JSON.stringify({ password: password.value });
    password.value = "";
    submit.disabled = true;
    showLoginError("");
    try {
      const response = await request("/api/login", {
        method: "POST", headers: { "Content-Type": "application/json" }, body
      });
      if (!response) return;
      if (response.status === 401) showLoginError("Mật khẩu không đúng.", true);
      else if (response.status === 429) {
        const { retry_after: seconds } = await response.json();
        const retryAt = time(Date.now() / 1000 + seconds);
        showLoginError("Đăng nhập tạm khóa. Thử lại lúc " + retryAt + " (sau " + number(seconds) + " giây).", true);
      } else if (response.status === 204) await checkLogin();
      else throw new Error();
    } catch {
      showLoginError("Không thể đăng nhập. Vui lòng thử lại.");
    } finally {
      submit.disabled = false;
    }
  });

  for (const button of filterButtons) {
    button.addEventListener("click", () => {
      filters.state = button.dataset.filter;
      for (const item of filterButtons) item.setAttribute("aria-pressed", String(item === button));
      changeFilters();
    });
  }

  function openFilter(key, label) {
    filterKey = key;
    $("filter-label").textContent = label;
    $("filter-value").value = filters[key];
    $("filter-value").inputMode = key === "chat" ? "text" : "search";
    dialog.showModal();
    $("filter-value").select();
  }

  function setFilter(value) {
    filters[filterKey] = value;
    const button = $(filterKey + "-filter");
    const label = filterKey === "model" ? "Model" : "Chat";
    button.textContent = (value ? label + ": " + value : label) + " ▾";
    button.setAttribute("aria-pressed", String(Boolean(value)));
    dialog.close();
    changeFilters();
  }

  $("model-filter").addEventListener("click", () => openFilter("model", "Tên model chứa"));
  $("chat-filter").addEventListener("click", () => openFilter("chat", "Mã chat"));
  $("filter-form").addEventListener("submit", event => {
    event.preventDefault();
    setFilter($("filter-value").value.trim());
  });
  $("clear-filter").addEventListener("click", () => setFilter(""));
  $("cancel-filter").addEventListener("click", () => dialog.close());
  $("load-more").addEventListener("click", () => {
    if (!pageRequest && nextBefore !== null) loadPage({ append: true });
  });

  $("follow-button").addEventListener("click", () => {
    follow = !follow;
    $("follow-button").setAttribute("aria-pressed", String(follow));
    const newest = latestId();
    if (follow && !paused && newest !== null) showRun(newest);
  });

  $("pause-button").addEventListener("click", () => {
    paused = !paused;
    if (view === "batches") {
      if (paused) stopBatchUpdates();
      else refreshBatches();
      renderLive();
      return;
    }
    if (!paused && pendingCount) {
      applyChanges(pending.values());
      pending.clear();
      pendingCount = 0;
    }
    reconcileSnapshot();
    renderLive();
  });

  $("back-button").addEventListener("click", backToList);
  $("choose-batch").addEventListener("click", () => {
    batchListOnPhone = true;
    document.body.classList.add("show-batch-list");
    $("batches-title").focus({ preventScroll: true });
    window.scrollTo(0, 0);
  });
  $("batch-trace-jump").addEventListener("click", () => setBatchScope(null, true));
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
    if (resourceTab !== "all") applyResourceTab("all");
    scrollSecretAnchor(link.hash.slice(1));
  });
  $("logout").addEventListener("click", async () => {
    $("logout").disabled = true;
    setStatus($("logout-error"), "");
    try {
      const response = await request("/api/logout", { method: "POST" });
      if (response?.ok) showLogin("Bạn đã đăng xuất.");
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
  $("secrets-refresh-btn")?.addEventListener("click", () => {
    void refreshSecrets();
    void refreshSecretHistory();
    if (view === "secrets" && resourceTab === "projects" && !projectRequest && secretsData?.csrf_token) {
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
    if (view === "agents") {
      if (document.hidden) clearTimeout(agentTimer);
      else refreshAgentReports();
    }
    if (document.hidden) stopSecretPolling();
    else {
      refreshSecrets();
      refreshSecretHistory();
      resumeSecretTracking(secretsData?.active_job);
    }
    if (view !== "batches") return;
    if (document.hidden) stopBatchUpdates();
    else refreshBatches();
  });
  $("costs-refresh").addEventListener("click", () => refreshCosts());
  for (const button of document.querySelectorAll("[data-cost-days]")) {
    button.addEventListener("click", () => {
      costsDays = Number(button.dataset.costDays);
      for (const item of document.querySelectorAll("[data-cost-days]")) {
        item.setAttribute("aria-pressed", String(item === button));
      }
      refreshCosts();
    });
  }
  for (const button of document.querySelectorAll("[data-cost-stage]")) {
    button.addEventListener("click", () => {
      costsStage = button.dataset.costStage;
      for (const item of document.querySelectorAll("[data-cost-stage]")) {
        item.setAttribute("aria-pressed", String(item === button));
      }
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
