(() => {
  "use strict";

  const $ = id => document.getElementById(id);
  const list = $("runs-list");
  const dashboard = $("dashboard");
  const batchDashboard = $("batch-dashboard");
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
      subtitle: "Quản lý tập trung dự án, tài khoản Codex, model AI, key và lịch sử thay đổi."
    },
    projects: {
      title: "Dự án & nhóm Telegram",
      subtitle: "Quản lý liên kết repo GitHub, nhóm Telegram nguồn, nhóm Ops và chế độ vận hành."
    },
    accounts: {
      title: "Tài khoản Codex",
      subtitle: "Quản lý tài khoản ChatGPT / Codex dùng cho App Server và chuyển đổi phiên đăng nhập."
    },
    models: {
      title: "Cấu hình AI & Model",
      subtitle: "Chọn model và mức suy luận cho Assistant, Code Repro, Agent Microbig và cấu hình dự phòng."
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
  const timeFormat = new Intl.DateTimeFormat("vi-VN", {
    hour: "2-digit", minute: "2-digit", second: "2-digit", hourCycle: "h23"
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
  let batchListOnPhone = false;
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
  const secretIdKey = "listener-admin.secret-job";
  const codexTargetKey = "listener-admin.codex-choice-job";
  const secretIdPattern = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;

  function element(tag, className, value) {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (value != null) node.textContent = value;
    return node;
  }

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

  function number(value) {
    return Number.isFinite(value) ? numberFormat.format(value) : "—";
  }

  function duration(ms) {
    return Number.isFinite(ms) ? decimalFormat.format(ms / 1000) + " s" : "";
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
    if (toggle) toggle.setAttribute("aria-pressed", String(isDark));
    const loginToggle = $("login-theme-toggle");
    if (loginToggle) {
      loginToggle.setAttribute("aria-pressed", String(isDark));
      setText(loginToggle, label);
    }
    const sun = $("theme-sun");
    if (sun) sun.hidden = isDark;
    const moon = $("theme-moon");
    if (moon) moon.hidden = !isDark;
    const themeLabel = $("theme-label");
    if (themeLabel) setText(themeLabel, label);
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

  function matchesProjectChat(chatId) {
    if (activeProjectId === "all") return true;
    const proj = activeProject();
    if (!proj || proj.id === "all") return true;
    if (chatId == null) return false;
    const num = Number(chatId);
    if (!Number.isFinite(num)) return false;
    if (proj.excludeGroups) return !proj.excludeGroups.has(num);
    if (proj.groupSet) return proj.groupSet.has(num);
    return true;
  }

  function effectiveChatFilter() {
    if (filters.chat) return filters.chat;
    const proj = activeProject();
    if (proj && proj.id !== "all" && Array.isArray(proj.groups) && proj.groups.length === 1) {
      return String(proj.groups[0]);
    }
    return "";
  }

  function projectForChat(chatId) {
    if (!switcherProjectData || chatId == null) return null;
    const num = Number(chatId);
    if (!Number.isFinite(num)) return null;
    for (const item of switcherProjectData.projects || []) {
      if ((item.groups || []).some(id => Number(id) === num)) return item.name;
    }
    if (switcherProjectData.wildcard || (switcherProjectData.legacy_groups || []).some(id => Number(id) === num)) {
      return "Dự án hiện tại";
    }
    return null;
  }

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
        name: "Dự án hiện tại",
        repo: data.legacy_repo || "",
        sub: join(data.legacy_repo || "Luồng mặc định",
          data.wildcard ? "Tất cả nhóm còn lại" : number(legacyGroups.length) + " nhóm"),
        groups: data.wildcard ? null : legacyGroups,
        groupSet: data.wildcard ? null : new Set(legacyGroups),
        excludeGroups: data.wildcard ? namedGroups : null,
        badge: data.live_allowed ? "Đang chạy" : "Chạy thử",
        tone: "ok",
        searchText: normalizeSearch(["Dự án hiện tại", data.legacy_repo, ...legacyGroups.map(String)].join(" "))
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
    if (activeProjectId.startsWith("chat:") && switcherProjectData) {
      const cid = Number(activeProjectId.slice(5));
      const matched = projectCatalog.find(item => item.id !== "all" && item.id !== "legacy" && item.groupSet?.has(cid))
        || projectCatalog.find(item => item.id === "legacy" && (item.excludeGroups ? !item.excludeGroups.has(cid) : item.groupSet?.has(cid)));
      activeProjectId = matched ? matched.id : "all";
    } else if (activeProjectId !== "all" && !projectCatalog.some(item => item.id === activeProjectId)) {
      activeProjectId = "all";
    }
    updateProjectSwitcherUI();
    if (isProjectSwitcherOpen()) renderProjectSwitcherOptions();
  }

  function setSwitcherProjectData(data) {
    switcherProjectData = data;
    rebuildProjectCatalog();
    if (view === "batches") applyProjectFilterToBatches(false);
    else if (view === "runs") renderList();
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
  }

  function monitorProject(id) {
    selectProject(id, { reload: false });
    if (location.hash !== "#batches") location.hash = "#batches";
    else syncView();
  }

  function visibleBatchesList() {
    return [...batches.values()].filter(batch => matchesProjectChat(batch.chat_id));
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

  function renderBatches() {
    const visible = visibleBatchesList();
    const navBatchCount = $("nav-batch-count");
    if (navBatchCount) {
      navBatchCount.hidden = !visible.length;
      setText(navBatchCount, visible.length ? number(visible.length) : "");
    }
    reconcileRows($("batches-list"), visible, batch => batch.batch_id, (row, batch, id) => {
      if (!row.firstChild) {
        const button = element("button", "batch-item");
        button.type = "button";
        const head = element("span", "batch-item-head");
        head.append(element("strong"), " ", element("span", "proj-tag"));
        button.append(head, element("span", "batch-note"));
        button.addEventListener("click", () => selectBatch(id, true));
        row.append(button);
      }
      const button = row.firstChild;
      const head = button.firstChild;
      const projTag = head.lastChild;
      const projName = projectForChat(batch.chat_id);
      button.setAttribute("aria-current", String(id === batchId));
      button.title = "Batch #" + id;
      setText(head.firstChild, chatLabel(batch));
      projTag.hidden = !projName;
      setText(projTag, projName || "");
      setText(button.lastChild, join("#" + batchCode(batch), batchState(batch), number(batch.message_count) + " tin"));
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
    setText($("batch-meta"), join(chatLabel(batch), "Bắt đầu " + time(batch.started_at), number(batch.message_count) + " tin"));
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
    renderBatchTrace();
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
    reconcileRows($("batch-rounds"), recorded, ({ id }) => String(id), (wrapper, { id, round }) => {
      const rendered = renderedBatchRounds.get(wrapper);
      if (rendered?.scope === messageId && rendered.revision === round.revision) return;
      // Only replace rounds whose data or message highlight changed.
      renderedBatchRounds.set(wrapper, { scope: messageId, revision: round.revision });
      const focused = document.activeElement;
      const expanded = new Set([...wrapper.querySelectorAll("details[open]")].map(keyForDisclosure));
      const focusedLink = wrapper.querySelector(".batch-run-title a") === focused;
      const focusedKey = focused.tagName === "SUMMARY" && wrapper.contains(focused)
        ? keyForDisclosure(focused.parentElement) : null;
      const { run } = round.result;
      const heading = element("h4", "batch-run-title");
      const link = element("a", "", "Lượt #" + id);
      link.href = "#run-" + id;
      heading.append(link, badge(run));
      const meta = element("p", "batch-note", join(time(run.created_at), number(run.message_count) + " tin",
        run.model || run.provider, number(run.model_calls) + " lần gọi", duration(run.latency_ms)));
      const entry = renderRound(round.result, 0, { batch: true, scope: messageId, chatId: batchData.batch.chat_id });
      wrapper.replaceChildren(heading, meta, entry);
      for (const disclosure of entry.querySelectorAll("details")) {
        const key = keyForDisclosure(disclosure);
        disclosure.open = expanded.has(key);
        if (key === focusedKey) disclosure.firstChild.focus({ preventScroll: true });
      }
      if (focusedLink) link.focus({ preventScroll: true });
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
    batchListOnPhone = false;
    document.body.classList.remove("show-batch-list");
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
    batches.clear();
    for (const batch of payload.batches) {
      batches.set(batch.batch_id, batch);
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
    setStatus($("batches-status"), visible.length ? ""
      : batches.size && activeProjectId !== "all" ? "Không có batch nào thuộc dự án đang chọn."
      : "Chưa có batch nào được ghi lại.");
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
          step.timeout_s == null ? "" : "giới hạn " + number(step.timeout_s) + " s",
          step.finish_reason, step.error_class, step.schema_error_kind)
        : join(duration(step.latency_ms), step.result_bytes == null ? "" : number(step.result_bytes) + " B", step.error);
      item.append(
        element("span", "kind", isListener ? "Listener" : isModel ? "Thinking" : "Công cụ"),
        element("span", "lbl", isListener ? "Bước 1" : isModel ? "Lần gọi " + step.seq : step.tool || "—"),
        element("span", "sub", " " + metadata)
      );
      if (isModel) {
        if (step.reasoning_text) item.append(codeBlock(step.reasoning_text, "Nội dung suy luận"));
        if (step.content_text) item.append(codeBlock(step.content_text, "Đầu ra thô", { collapsed: true }));
        if (step.tool_calls != null) item.append(codeBlock(step.tool_calls, "Yêu cầu gọi công cụ", { json: typeof step.tool_calls !== "string", collapsed: true }));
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
      panel.append(codeBlock(run.proposal, "Đề xuất", { json: true }));
      return;
    }
    const finalOutput = (run.phase === "assistant_decide" || run.phase === "code_repro") && modelSteps.findLast(step =>
      step.finish_reason !== "tool_calls" && step.content_text?.trim());
    if (finalOutput) {
      panel.append(element("div", "sub", "Đầu ra thô của lần gọi " + finalOutput.seq),
        codeBlock(finalOutput.content_text, "Xem đầu ra thô"));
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
    for (const line of [
      phrase(time(run.created_at), "GĐ1", pre),
      phrase("Trợ lý", proposed),
      phrase("Code", decision, allVersions.length && allVersions.length + " phiên bản"),
      phrase("GĐ2", wait || (ready ? ready + " phiên bản có kết quả" : "Chưa có kết quả đã xác minh"))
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
    else if (!wait) card.append(element("p", "", "Chưa xác minh được mục tiêu từ nguồn của lượt này."));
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

  function renderRound({ run, inputs, steps, round_index }, index, { batch = false, scope = null, chatId = null } = {}) {
    const round = roundTemplate.cloneNode(true);
    const panel = key => round.querySelector("#run-" + key);
    const roundNumber = round_index ?? (index + 1);
    round.querySelector(".round-title").after(renderJourney(run));
    round.querySelector(".round-title").textContent = join("Vòng " + roundNumber, time(run.created_at));
    renderPrecheck(panel("precheck"), run);
    renderInputs(panel("inputs"), inputs, run, { batch, scope, chatId });
    const orderedSteps = [...steps].sort(stepOrder);
    renderSteps(panel("steps"), orderedSteps, run.effort);
    renderProposal(panel("proposal"), orderedSteps, run);
    renderDecision(panel("decision"), run);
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
    when.append(element("b", "", time(run.created_at)), " · " + chatLabel(run));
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
      && matchesProjectChat(run.chat_id);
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
      titleNode.append("#" + id + " · " + chatLabel(run));
      const projName = projectForChat(run.chat_id);
      if (projName) titleNode.append(" ", element("span", "proj-tag", projName));
      button.replaceChildren(
        badge(run), titleNode, when,
        element("span", "sub", join(
          run.decided_by, number(run.round_count) + " vòng", number(run.message_count) + " tin",
          run.template, run.model || run.provider,
          run.tool_calls == null ? "" : number(run.tool_calls) + " công cụ",
          duration(run.latency_ms), run.ticket_ref, run.error_class,
          run.fallback_reason ? "fallback: " + run.fallback_reason : ""
        ))
      );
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
    const secretPost = (path.startsWith("/api/secrets/") || path.startsWith("/api/agent-reports/"))
      && options?.method === "POST";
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
        if (rejected?.error === "reauth_failed") return response;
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
    projectGroups = [];
    editingProject = null;
    if (reset) {
      projectRequest?.abort();
      projectRequest = projectData = null;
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
    const scope = data.wildcard ? "Tất cả nhóm" : data.legacy_groups.join(", ");
    const legacy = row("Dự án hiện tại", [data.legacy_repo || "Chưa cấu hình repo", scope, "Chỉ xem"].join(" · "),
      data.live_allowed ? "Đang chạy" : "Chạy thử", "ok");
    legacy.append(projectButton("Theo dõi", () => monitorProject("legacy")));
    if (data.wildcard) legacy.append(projectButton("Xác nhận nhóm cũ", () => editProject()));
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
    }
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
      const option = new Option("Nhóm " + selectedOps + " không còn khả dụng. Chọn lại nhóm Ops.", String(selectedOps));
      option.disabled = true;
      ops.add(option);
      option.selected = true;
    }
    ops.setCustomValidity(missingOps ? "Hãy chọn lại nhóm Ops trước khi lưu." : "");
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
    const label = button.id === "profiles-copy" ? "mã" : "lệnh";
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
    const botText = "Bot: " + join(botLabel[bot.state], bot.state === "running" ? "PID " + bot.pid : null);
    indicator.dataset.state = bot.state;
    setText(indicator, botText);
    const sidebarBotState = $("sidebar-bot-state");
    if (sidebarBotState) {
      sidebarBotState.dataset.state = bot.state;
      setText(sidebarBotState, botText);
      const pill = sidebarBotState.closest(".sidebar-bot-pill");
      if (pill) pill.dataset.state = bot.state;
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
  const connectionNames = { app_server: "Codex App Server", deepseek: "DeepSeek", router: "Router" };
  const workflowPickers = new Map();
  const primarySecretNames = ["gh-token", codexName, "admin-password", "telegram-session"];
  let codexModelPicker = null;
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
  const effortSourceLabel = {
    admin: "Chọn trên Admin",
    config: "Mặc định cấu hình",
    model_default: "Mặc định của model"
  };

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
    const label = codexPairLabel(model, effort || (defaultEffort ? "theo cấu hình" : null));
    if (!backup || backup === "~") return label;
    const [backupModel, backupEffort] = backup.split(" ");
    return label + " · dự phòng " + codexPairLabel(backupModel, backupEffort);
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

  function bindCodexCombobox(input, toggle, menu, choicesFor, onEdit, onChoose) {
    let choices = [];
    let active = -1;
    let filtered = false;

    function expanded(value) {
      menu.hidden = !value;
      input.setAttribute("aria-expanded", String(value));
      toggle.setAttribute("aria-expanded", String(value));
    }

    function close() {
      expanded(false);
      input.removeAttribute("aria-activedescendant");
      menu.children[active]?.setAttribute("aria-selected", "false");
      active = -1;
    }

    function highlight(index) {
      menu.children[active]?.setAttribute("aria-selected", "false");
      const option = menu.children[index];
      option.setAttribute("aria-selected", "true");
      input.setAttribute("aria-activedescendant", option.id);
      active = index;
      option.scrollIntoView({ block: "nearest", inline: "nearest" });
    }

    function open(filter = false, previous = null) {
      if (input.matches(":disabled")) return;
      filtered = filter;
      choices = choicesFor(filter ? input.value.toLowerCase() : "");
      close();
      menu.replaceChildren(...choices.map((choice, index) => {
        const option = element("li", null, choice.label);
        option.id = menu.id + "-" + index;
        option.dataset.index = index;
        option.setAttribute("role", "option");
        option.setAttribute("aria-selected", "false");
        return option;
      }));
      if (!choices.length) return;
      expanded(true);
      if (previous) {
        const index = choices.findIndex(choice => choice.id === previous.id && choice.custom === previous.custom);
        if (index >= 0) highlight(index);
      }
    }

    function choose(index) {
      const option = choices[index];
      if (!option || input.matches(":disabled")) return;
      input.value = option.id;
      close();
      onChoose(option);
      input.focus({ preventScroll: true });
    }

    input.addEventListener("input", () => {
      if (input.readOnly || input.matches(":disabled")) return;
      onEdit();
      open(true);
    });
    input.addEventListener("click", () => { if (menu.hidden) open(); });
    input.addEventListener("blur", close);
    toggle.addEventListener("pointerdown", event => event.preventDefault());
    toggle.addEventListener("click", () => {
      input.focus({ preventScroll: true });
      if (menu.hidden) open();
      else close();
    });
    menu.addEventListener("pointerdown", event => {
      if (event.target.closest("[role=option]")) event.preventDefault();
    });
    menu.addEventListener("click", event => {
      const option = event.target.closest("[role=option]");
      if (option && !menu.hidden) choose(Number(option.dataset.index));
    });
    input.addEventListener("keydown", event => {
      if (event.isComposing || input.matches(":disabled")) return;
      if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        event.preventDefault();
        if (menu.hidden) open();
        if (!menu.hidden) {
          const index = event.key === "ArrowDown" ? (active + 1) % choices.length
            : (active < 1 ? choices.length - 1 : active - 1);
          highlight(index);
        }
      } else if (event.key === "Enter") {
        event.preventDefault();
        if (active >= 0 && !menu.hidden) choose(active);
        else close();
      } else if (event.key === "Escape" && !menu.hidden) {
        event.preventDefault();
        close();
      }
    });

    return { close, refresh: () => { if (!menu.hidden) open(filtered, choices[active]); } };
  }

  function createCodexModelPicker() {
    const block = $("codex-model-template").content.firstElementChild.cloneNode(true);
    const part = name => block.querySelector("#codex-model-" + name);
    const modelInput = part("select");
    const fallbackInput = part("fallback");
    const fallbackEffort = part("fallback-effort");
    const toggle = part("toggle");
    const fallbackToggle = part("fallback-toggle");
    const fallbackMenu = part("fallback-options");
    const check = part("check");
    const effort = part("effort");
    const form = part("form");
    const password = part("password");
    const rollback = part("rollback");
    const confirmation = part("confirm");
    const cancel = part("cancel-rollback");
    const confirm = part("confirm-rollback");
    const passwordField = part("password-field");
    const result = part("result");
    const progress = part("progress");
    const submit = part("submit");
    let model, previousRef, optionsSignature, efforts;
    let editable = false;
    let busy = false;
    let needsReset = false;
    let note = "";
    let customChoice = false;
    const primaryPicker = bindCodexCombobox(modelInput, toggle, part("options"), primaryOptions,
      () => { customChoice = true; changeSelection(); },
      choice => { customChoice = choice.custom; changeSelection(); });
    // A page loaded during rollout can still have the previous HTML.
    const fallbackPicker = fallbackToggle
      ? bindCodexCombobox(fallbackInput, fallbackToggle, fallbackMenu, fallbackOptions, changeSelection, changeSelection)
      : null;
    if (!fallbackPicker) fallbackInput.addEventListener("input", changeSelection);

    function validSelection() {
      return codexModelIdPattern.test(modelInput.value)
        && (customChoice ? model.custom_supported : model.allowed.includes(modelInput.value));
    }

    function fallbackError() {
      if (fallbackInput.disabled || !fallbackInput.value) return "";
      if (!codexModelIdPattern.test(fallbackInput.value)) return "ID model dự phòng không hợp lệ.";
      return fallbackInput.value === modelInput.value ? "Chọn model dự phòng khác model chính." : "";
    }

    function modelOptions(query, excluded = null) {
      return model.allowed.filter(id => id !== excluded && id.toLowerCase().includes(query)).map(id => ({
        id, custom: false, label: id + (id === model.default ? " (mặc định)" : "")
      }));
    }

    function primaryOptions(query) {
      const choices = modelOptions(query);
      const value = modelInput.value;
      const storedCustom = model.selected_custom && model.selected_state === "ok" ? model.effective : null;
      if (storedCustom && storedCustom.toLowerCase().includes(query)) {
        choices.push({ id: storedCustom, custom: true, label: storedCustom + " (tùy chỉnh)" });
      }
      if (customChoice && value !== storedCustom && codexModelIdPattern.test(value)) {
        const label = model.allowed.includes(value) ? "Dùng ID tùy chỉnh “" + value + "”" : "Thêm “" + value + "”";
        choices.push({ id: value, custom: true, label });
      }
      return choices;
    }

    function fallbackOptions(query) {
      const primary = modelInput.value;
      const choices = [{ id: "", custom: false, label: "Để trống" }, ...modelOptions(query, primary)];
      const stored = model.fallback_model;
      if (stored && stored !== primary && !model.allowed.includes(stored) && stored.toLowerCase().includes(query)) {
        choices.push({ id: stored, custom: true, label: stored + " (tùy chỉnh)" });
      }
      const draft = fallbackInput.value;
      if (draft !== primary && codexModelIdPattern.test(draft) && !choices.some(choice => choice.id === draft)) {
        choices.push({ id: draft, custom: true, label: "Thêm “" + draft + "”" });
      }
      return choices;
    }

    function paintSelection() {
      const selected = modelInput.value;
      const valid = validSelection();
      const invalid = customChoice && selected !== "" && !valid;
      if (invalid) modelInput.setAttribute("aria-invalid", "true");
      else modelInput.removeAttribute("aria-invalid");
      setStatus(part("error"), invalid ? "ID model không hợp lệ." : "");
      const backupError = fallbackError();
      fallbackEffort.disabled = fallbackInput.disabled || !fallbackInput.value || !efforts.length;
      if (backupError) fallbackInput.setAttribute("aria-invalid", "true");
      else fallbackInput.removeAttribute("aria-invalid");
      setStatus(part("fallback-error"), backupError);
      check.disabled = !valid || Boolean(backupError);
      const usingDefault = !customChoice && selected === model.default && effort.value === "";
      const resetting = needsReset && usingDefault;
      const storedEffort = codexEffortSource(model) === "admin" ? model.selected_effort : "";
      const storedCustom = model.selected_state === "ok" && model.selected_custom === true;
      const unchanged = selected === model.effective && effort.value === storedEffort && customChoice === storedCustom
        && fallbackInput.value === (model.fallback_model ?? "")
        && (!fallbackInput.value || fallbackEffort.value === (model.fallback_effort ?? ""));
      submit.disabled = !valid || Boolean(backupError) || (unchanged && !resetting);
      setText(submit, resetting ? "Chạy thử và lưu mặc định" : "Chạy thử và lưu");
      part("effort-note").hidden = (effort.value || model.default_effort) !== "high";
    }

    function paintControls() {
      const working = !progress.hidden;
      const oneModel = model.allowed.length <= 1;
      const locked = model.transport === "app_server" && Array.isArray(model.efforts) && oneModel && !efforts.length;
      form.hidden = !editable && !locked;
      part("write").hidden = !editable;
      part("applies").hidden = !editable;
      const disabled = working || busy || !editable;
      part("fields").disabled = disabled;
      check.hidden = !model.custom_supported;
      modelInput.disabled = oneModel && !model.custom_supported;
      modelInput.readOnly = !model.custom_supported;
      modelInput.placeholder = model.custom_supported ? "Chọn hoặc nhập ID model" : "";
      toggle.disabled = modelInput.disabled;
      if (disabled || modelInput.disabled) primaryPicker.close();
      effort.disabled = !efforts.length;
      fallbackInput.disabled = !Object.hasOwn(model, "fallback_model");
      if (fallbackToggle) fallbackToggle.disabled = fallbackInput.disabled;
      part("fallback-row").hidden = fallbackInput.disabled;
      if (disabled || fallbackInput.disabled) fallbackPicker?.close();
      rollback.disabled = !previousRef || (!model.previous_custom && !model.allowed.includes(model.previous))
        || [model.previous_effort, model.previous_fallback_effort].some(level => level && !efforts.includes(level));
      setStatus(part("note"), note || (busy && !working ? "Đang có thao tác khác trong Key & cấu hình." : ""));
      const context = working ? " codex-model-progress-text" : "";
      modelInput.setAttribute("aria-describedby", "codex-model-note codex-model-error" + context);
      effort.setAttribute("aria-describedby", "codex-model-note codex-model-effort-note" + context
        + (model.selected_state === "effort_not_allowed" ? " codex-model-warning" : ""));
      paintSelection();
    }

    function resetInputs() {
      primaryPicker.close();
      fallbackPicker?.close();
      customChoice = Boolean(model.custom_supported && model.selected_custom && model.selected_state === "ok");
      modelInput.value = customChoice || model.allowed.includes(model.effective) ? model.effective : model.allowed[0] ?? "";
      effort.value = codexEffortSource(model) === "admin" ? model.selected_effort : "";
      fallbackInput.value = model.fallback_model ?? "";
      fallbackEffort.value = model.fallback_effort ?? "";
    }

    function update(payload, locked) {
      const next = payload.codex_model ?? { allowed: [] };
      const previous = payload.previous[codexModelName];
      const ref = previous?.available ? previous.ref : null;
      const keepDraft = editable && model?.effective === next.effective
        && model?.effective_effort === next.effective_effort && model?.selected_effort === next.selected_effort
        && model?.selected_state === next.selected_state && model?.selected_custom === next.selected_custom
        && model?.fallback_model === next.fallback_model && model?.fallback_effort === next.fallback_effort;
      const previousChanged = next.previous !== model?.previous || next.previous_effort !== model?.previous_effort
        || next.previous_custom !== model?.previous_custom || next.previous_fallback_model !== model?.previous_fallback_model
        || next.previous_fallback_effort !== model?.previous_fallback_effort || ref !== previousRef;
      const draftModel = modelInput.value;
      const draftCustom = customChoice;
      const modelOptionsChanged = next.default !== model?.default
        || JSON.stringify(next.allowed) !== JSON.stringify(model?.allowed);
      const draftEffort = effort.value;
      const draftFallbackEffort = fallbackEffort.value;
      efforts = next.efforts ?? [];
      const signature = JSON.stringify([efforts, next.default_effort]);
      if (signature !== optionsSignature) {
        optionsSignature = signature;
        effort.replaceChildren(...["", ...efforts].map(value => {
          const option = element("option", null, value || "Theo cấu hình — " + (next.default_effort || modelDefaultEffort));
          option.value = value;
          return option;
        }));
        fallbackEffort.replaceChildren(...["", ...efforts].map(value => {
          const option = element("option", null, value || "Mặc định");
          option.value = value;
          return option;
        }));
      }
      model = next;
      previousRef = ref;
      busy = locked;
      const router = model.transport === "router";
      const oneModel = model.allowed.length === 1;
      const outsideModel = model.selected_state === "not_allowed";
      const outsideEffort = model.selected_state === "effort_not_allowed";
      effort.toggleAttribute("data-warning", outsideEffort);
      const invalid = model.selected_state === "bad_format" || model.selected_state === "unreadable";
      needsReset = (outsideModel || outsideEffort || invalid) && model.allowed.includes(model.default);
      const hasChoices = model.custom_supported || model.allowed.length > 1 || efforts.length > 0;
      const effortSource = codexEffortSource(model);
      editable = model.transport === "app_server" && effortSource !== null
        && (hasChoices || needsReset) && payload.helper.write_ready;
      const restoreFocus = !confirmation.hidden && confirmation.contains(document.activeElement);
      if (!editable || locked || previousChanged) closeConfirmation();
      if (!editable || !keepDraft) password.value = "";
      setText(part("current"), model.effective || "—");
      const showFallback = !router && Object.hasOwn(model, "fallback_model");
      part("fallback-term").hidden = part("fallback-current").hidden = !showFallback;
      if (!fallbackPicker && showFallback) {
        fallbackMenu.replaceChildren(...model.allowed.map(value => {
          const option = element("option");
          option.value = value;
          return option;
        }));
      }
      setText(part("fallback-current"), codexPairLabel(model.fallback_model, model.fallback_effort) || "Để trống");
      setText(part("source"), !model.effective ? "—"
        : model.selected_state === "ok" ? "Chọn trên Admin" : "Mặc định cấu hình");
      setText(part("effort-current"), !effortSource ? "—"
        : model.effective_effort ? join(model.effective_effort, effortSourceLabel[effortSource]) : modelDefaultEffort);
      setText(part("updated"), (model.updated_at && codexStamp(model.updated_at)) || "—");
      const previousEffort = model.previous_effort || (model.default_effort && "theo cấu hình");
      const previousLabel = effortSource ? codexPairLabel(model.previous, previousEffort) : model.previous;
      setText(part("previous"), join(previousLabel,
        model.previous_fallback_model ? "dự phòng " + codexPairLabel(model.previous_fallback_model,
          model.previous_fallback_effort) : "") || "—");
      const warning = outsideModel ? "Model đã chọn không còn trong danh sách duyệt"
        : outsideEffort ? "Mức suy luận đã chọn không còn trong danh sách duyệt"
        : invalid ? "Lựa chọn đã lưu không đọc được hoặc sai định dạng" : "";
      setStatus(part("warning"), warning && model.default
        ? warning + " — đang dùng mặc định " + codexPairLabel(model.default, model.default_effort) + "." : warning);
      note = router ? "Bot đang dùng router; lựa chọn này áp dụng khi bật App Server."
        : !payload.helper.available ? "Chưa đọc được lựa chọn. Dịch vụ ghi key chưa sẵn sàng."
        : !effortSource ? "Chưa đọc được cấu hình mức suy luận. Kiểm tra phiên bản dịch vụ ghi key."
        : !payload.helper.write_ready ? "Chưa thể đổi lựa chọn. Kiểm tra dịch vụ ghi key trên server."
        : !model.custom_supported && oneModel && !efforts.length ? "Chỉ có 1 model và không có mức suy luận để chọn trong cấu hình."
        : !model.custom_supported && oneModel ? "Chỉ có 1 model trong cấu hình."
        : !efforts.length ? "Chưa có mức suy luận để chọn trong cấu hình." : "";
      const draftAvailable = draftCustom ? model.custom_supported : model.allowed.includes(draftModel);
      if (editable && keepDraft && draftAvailable && (!draftEffort || efforts.includes(draftEffort))) {
        // Leave the live text input intact so refreshing status cannot move its caret or selection.
        if (effort.value !== draftEffort) effort.value = draftEffort;
        fallbackEffort.value = efforts.includes(draftFallbackEffort) ? draftFallbackEffort : "";
        if (modelOptionsChanged && !locked) {
          primaryPicker.refresh();
          fallbackPicker?.refresh();
        }
      } else {
        resetInputs();
      }
      paintControls();
      if (!keepDraft && result.dataset.action === "check") setStatus(result, "");
      if (restoreFocus && confirmation.hidden) (rollback.matches(":enabled") ? rollback : block).focus();
    }

    function closeConfirmation(restoreFocus = false) {
      if (confirmation.hidden) return;
      confirmation.hidden = true;
      rollback.setAttribute("aria-expanded", "false");
      password.value = "";
      part("password-slot").append(passwordField);
      if (restoreFocus) rollback.focus({ preventScroll: true });
    }

    function close() {
      closeConfirmation();
      password.value = "";
      resetInputs();
      paintControls();
    }

    function save(action) {
      const checking = action === "check";
      if (!editable || busy || secretEditor || secretPendingId || secretSubmission
          || openingSecretEditor || !progress.hidden || (!checking && !password.reportValidity())) return;
      const restore = action === "rollback";
      if (!restore && (!validSelection() || fallbackError())) return;
      const backup = fallbackInput.value || (Object.hasOwn(model, "fallback_model") ? "~" : "");
      const target = restore
        ? codexChoice(model.previous, model.previous_effort, model.previous_fallback_model, model.previous_fallback_effort)
        : (customChoice ? customModelPrefix : "") + codexChoice(modelInput.value, effort.value, backup,
          fallbackInput.value ? fallbackEffort.value : "");
      const defaultEffort = model.default_effort;
      const body = JSON.stringify({ ...(checking ? {} : { confirm_password: password.value }),
        ...(restore ? { prev_ref: previousRef } : { value: target }) });
      if (!checking) password.value = "";
      closeConfirmation();
      setStatus(result, "");
      const retry = codexModelChange;
      const sameChange = retry?.id === secretRetryId && retry.action === action && retry.target === target
        && (restore ? retry.previousRef === previousRef : retry.defaultEffort === defaultEffort);
      const id = sameChange ? retry.id : secretId();
      codexModelChange = { id, action, target, previousRef, defaultEffort };
      void sendSecretChange(codexModelName, action, id, body);
    }

    function showProgress(message) {
      form.setAttribute("aria-busy", "true");
      progress.hidden = false;
      setStatus(result, "");
      setText(part("progress-text"), message);
      paintControls();
    }

    function showResult(tone, message, action) {
      progress.hidden = true;
      form.removeAttribute("aria-busy");
      const activeJob = secretsData?.active_job;
      busy = Boolean(secretEditor || secretPendingId || (activeJob && activeJob.id !== secretLastDoneId));
      if (tone === "success" && action !== "check") close();
      paintControls();
      result.dataset.tone = tone;
      result.dataset.action = action;
      setStatus(result, message);
      if (view === "secrets" && !secretEditor && !document.hidden) {
        const focus = action === "rollback" && rollback.matches(":enabled") ? rollback
          : action === "check" && check.matches(":enabled") ? check
          : tone === "success" || !editable || password.matches(":disabled") ? block : password;
        focus.focus({ preventScroll: true });
      }
    }

    function changeSelection() {
      paintSelection();
      setStatus(result, "");
    }
    effort.addEventListener("change", changeSelection);
    fallbackEffort.addEventListener("change", changeSelection);
    check.addEventListener("click", () => {
      if (confirmation.hidden && !check.disabled) save("check");
    });
    form.addEventListener("submit", event => {
      event.preventDefault();
      if (confirmation.hidden && !submit.disabled) save("set");
    });
    rollback.addEventListener("click", () => {
      setStatus(result, "");
      const target = codexChoice(model.previous, model.previous_effort, model.previous_fallback_model,
        model.previous_fallback_effort);
      setText(part("confirm-text"), "Quay về " + codexTargetLabel(target, model.default_effort)
        + "? Không chạy thử lại.");
      password.value = "";
      part("confirm-text").after(passwordField);
      confirmation.hidden = false;
      rollback.setAttribute("aria-expanded", "true");
      cancel.focus({ preventScroll: true });
    });
    cancel.addEventListener("click", () => closeConfirmation(true));
    confirmation.addEventListener("keydown", event => {
      if (event.key === "Escape") {
        event.preventDefault();
        closeConfirmation(true);
      } else if (event.key === "Tab"
          && (event.shiftKey ? document.activeElement === password : document.activeElement === cancel)) {
        event.preventDefault();
        (event.shiftKey ? cancel : password).focus();
      }
    });
    confirmation.addEventListener("focusout", event => {
      if (event.relatedTarget && !confirmation.hidden && !confirmation.contains(event.relatedTarget)) {
        cancel.focus({ preventScroll: true });
      }
    });
    confirm.addEventListener("click", () => {
      if (!confirmation.hidden && !rollback.disabled) save("rollback");
    });
    return { block, update, close, showProgress, showResult };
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
    setText($("profiles-add"), "＋ Thêm tài khoản");
    if (restore && trigger?.isConnected) trigger.focus();
  }

  function openProfile(operation, alias, trigger) {
    if (secretPendingId || secretEditor || !secretsData?.codex_accounts) return;
    closeProfile();
    const add = operation === "add";
    profileForm = { operation, alias, trigger, ref: secretsData.codex_accounts.ref };
    profileMessage("");
    $("profiles-form").hidden = false;
    $("profiles-add").setAttribute("aria-expanded", String(add));
    if (add) setText($("profiles-add"), "× Thêm tài khoản");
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
    if (host.hidden) return;
    const disabled = !data || !payload.helper.write_ready || busy || Boolean(secretEditor);
    $("profiles-add").disabled = disabled;
    $("profiles-submit").disabled = disabled;
    if (!data) {
      closeProfile();
      $("profiles-table").hidden = true;
      setText($("profiles-current"), "Chưa đọc được tài khoản");
      setText($("profiles-count"), "—");
      profileSnapshot = null;
      return;
    }
    if (profileForm && profileForm.ref !== data.ref) {
      closeProfile();
      profileMessage("Danh sách đã thay đổi. Hãy chọn lại tài khoản.");
    }
    const signature = JSON.stringify([data, disabled]);
    if (signature === profileSnapshot) return;
    profileSnapshot = signature;
    setText($("profiles-current"), data.active ? "Đang dùng: " + data.active : "Chưa chọn tài khoản");
    $("profiles-current").dataset.tone = data.active ? "ok" : "warn";
    setText($("profiles-count"), data.accounts.length + " tài khoản");
    $("profiles-table").hidden = !data.accounts.length;
    const rows = data.accounts.map(item => {
      const current = item.alias === data.active;
      const expired = item.check === "auth";
      const row = element("tr");
      row.dataset.active = String(current);
      const email = element("td", null, item.account || "—");
      const plan = element("td", null, codexPlan(item) || "—");
      email.dataset.label = "Email";
      plan.dataset.label = "Gói";
      const status = element("td");
      const label = expired ? "Cần đăng nhập lại" : item.check === "network" ? "Lỗi kết nối"
        : item.check === "timeout" ? "Quá thời gian" : item.check && item.check !== "verified" ? "Cần kiểm tra"
        : current ? "Đang dùng" : item.check === "verified" ? "Đã xác minh" : "Chưa kiểm tra";
      const badge = element("span", "badge", label);
      badge.dataset.tone = item.check && item.check !== "verified" ? "warn" : current ? "ok" : "";
      status.append(badge);
      if (item.verified_at) {
        const stamp = element("time", null, codexStamp(item.verified_at));
        stamp.dateTime = item.verified_at;
        stamp.title = "Xác minh thành công gần nhất";
        status.append(stamp);
      }
      const actions = element("div", "profiles-actions");
      for (const operation of ["check", "use", "login", "remove"]) {
        if (operation === "use" && (current || expired) || current && operation === "remove") continue;
        const button = element("button", "action-btn", profileLabels[operation]);
        button.type = "button";
        button.dataset.operation = operation;
        button.disabled = disabled;
        if (expired && operation === "login") button.dataset.tone = "warn";
        button.addEventListener("click", () => openProfile(operation, item.alias, button));
        actions.append(button);
      }
      const cell = element("td");
      cell.append(actions);
      row.append(element("td", null, item.alias), email, plan, status, cell);
      return row;
    });
    $("profiles-rows").replaceChildren(...rows);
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
    const workflowsHost = $("secrets-workflow-models");
    for (const [name, title] of Object.entries(workflowNames)) {
      // Code Repro uses the live picker below. Keep the staged name for pending jobs and history.
      if (name === stagedCodeReproName) continue;
      if (!workflowPickers.has(name)) {
        const picker = createWorkflowPicker(name, title);
        workflowPickers.set(name, picker);
        workflowsHost.append(picker.block);
      }
      workflowPickers.get(name).update(payload, busy || Boolean(secretEditor));
    }
    const pickerHost = $("secrets-code-repro");
    codexModelPicker ??= createCodexModelPicker();
    if (!pickerHost.contains(codexModelPicker.block)) pickerHost.append(codexModelPicker.block);
    codexModelPicker.update(payload, busy || Boolean(secretEditor));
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

  function createWorkflowPicker(name, title) {
    const block = $("codex-model-template").content.firstElementChild.cloneNode(true);
    for (const node of [block, ...block.querySelectorAll("[id], [for], [aria-labelledby], [aria-describedby], [aria-controls]")]) {
      for (const attribute of ["id", "for", "aria-labelledby", "aria-describedby", "aria-controls"]) {
        if (node.hasAttribute(attribute)) node.setAttribute(attribute, node.getAttribute(attribute).replaceAll("codex-model", name));
      }
    }
    const part = suffix => block.querySelector("#" + name + "-" + suffix);
    const form = part("form");
    const password = part("password");
    const fields = part("fields");
    const check = part("check");
    const submit = part("submit");
    const rollback = part("rollback");
    const confirmation = part("confirm");
    const result = part("result");
    const progress = part("progress");
    const summary = block.querySelector(".secret-details");
    const summaryHeading = block.querySelector(".codex-model-summary h4");
    const selectors = block.querySelector(".codex-model-selects");
    const input = part("select").cloneNode(false);
    for (const attr of ["role", "aria-controls", "aria-expanded", "aria-autocomplete", "aria-describedby", "required"]) {
      input.removeAttribute(attr);
    }
    let status, previousRef, catalog, busy, ready;
    let confirmationRef = null;
    selectors.replaceChildren();
    selectors.className = "secret-fields";
    part("fallback-row").remove();
    check.hidden = false;
    form.hidden = false;
    part("title").textContent = title;
    const assistant = name === "assistant-models";
    const limits = name === limitName;
    summaryHeading.textContent = "Cấu hình dự kiến";
    part("applies").hidden = false;
    part("applies").textContent = assistant
      ? "Model chính qua Codex App Server và mức suy luận có hiệu lực từ lượt Assistant kế tiếp sau khi lưu thành công. Các lựa chọn khác được lưu dự kiến. Chọn cách xử lý khi hết hạn mức ở mục Dự phòng bên dưới."
      : "Cấu hình dự kiến cho giai đoạn định tuyến tiếp theo. Bot hiện dùng cấu hình vận hành.";
    part("note").hidden = false;
    part("note").textContent = "Kiểm tra khả dụng dùng dữ liệu giả. Nhập lại mật khẩu để lưu hoặc quay về. Kết quả App Server xác nhận relay riêng và hồ sơ OAuth. Socket của Listener chưa được kiểm tra.";
    part("confirm-text").textContent = "Quay về cặp model trước của " + title + "?";
    part("confirm-rollback").textContent = "Xác nhận quay về";

    function labelField(id, label, field, style = "") {
      field.id = id;
      const wrapper = element("div");
      const caption = element("label", null, label);
      caption.htmlFor = id;
      wrapper.append(caption);
      if (style) {
        const surface = element("div", style);
        surface.append(field);
        wrapper.append(surface);
      } else {
        wrapper.append(field);
      }
      return wrapper;
    }

    function option(value, label) {
      const node = element("option", null, label);
      node.value = value;
      return node;
    }

    const limitLabels = { primary: "Chỉ có chữ", fallback: "Có ảnh" };
    const limitModels = { primary: "DeepSeek Flash", fallback: "DeepSeek Flash Vision" };
    const waitText = "Chờ App Server";
    if (limits) {
      part("applies").textContent = "Áp dụng từ lượt phân loại kế tiếp. Tin có ảnh phải có đủ ảnh, tối đa 4. Nếu thiếu ảnh, Assistant sẽ chờ.";
      part("note").textContent = "Khi hết hạn mức, Assistant có thể gửi nội dung tin và ảnh đến DeepSeek theo quyền đã cấp. Cả hai dùng deepseek-flash. Chạy thử chỉ kiểm tra kết nối bằng chữ mẫu.";
      part("confirm-text").textContent = "Quay về cách xử lý trước khi hết hạn mức?";
    }

    function makeLimit(key) {
      const field = element("select", "field");
      const id = name + "-" + key;
      field.setAttribute("aria-describedby", name + "-note " + name + "-applies");
      selectors.append(labelField(id, limitLabels[key], field, "codex-select"));
      field.addEventListener("change", () => { setStatus(result, ""); controls(); });
      function update(value) {
        const enabled = status?.allowed[key] === true;
        field.replaceChildren(option("", waitText), option("deepseek-flash", limitModels[key]));
        field.options[1].disabled = !enabled;
        field.value = enabled && value ? "deepseek-flash" : "";
        field.disabled = !enabled;
      }
      return {
        update, validate: () => true,
        current: () => field.value ? { connection: "deepseek", model: field.value, effort: null } : null
      };
    }

    function makeSlot(key, label) {
      if (limits) return makeLimit(key);
      const host = element("div", "secret-fields");
      const chooser = element("select", "field");
      const connection = element("select", "field");
      const model = input.cloneNode(false);
      const effort = element("select", "field");
      const prefix = name + "-" + key;
      const connectionField = labelField(prefix + "-connection", "Kết nối", connection, "codex-select");
      const modelField = labelField(prefix + "-id", "ID model", model);
      const effortField = labelField(prefix + "-effort", "Mức suy luận", effort, "codex-select");
      const invalid = element("p", "secret-result", "Kiểm tra lại ID hoặc mức suy luận.");
      invalid.dataset.tone = "danger";
      invalid.id = prefix + "-error";
      invalid.hidden = true;
      model.setAttribute("aria-describedby", invalid.id);
      model.placeholder = "Nhập đúng ID hoặc alias";
      connection.replaceChildren(...Object.entries(connectionNames).map(([value, text]) => option(value, text)));
      const row = element("div", "codex-model-selects");
      row.append(labelField(prefix, label, chooser, "codex-select"), effortField);
      const manualFields = element("div", "codex-model-selects");
      manualFields.append(connectionField, modelField);
      host.append(row, manualFields, invalid);
      selectors.append(host);
      effort.setAttribute("aria-label", "Mức suy luận – " + label.toLowerCase());

      function current() {
        if (!chooser.value) return null;
        const [selected, id] = chooser.value === "manual" ? [connection.value, model.value] : chooser.value.split(" ");
        return { connection: selected, model: id, effort: effort.value || null };
      }

      function syncEfforts(selected, value) {
        const values = catalog?.[selected]?.efforts ?? [];
        const label = !selected || values.length ? "Mặc định" : "Theo kết nối";
        effort.replaceChildren(option("", label), ...values.map(level => option(level, level)));
        if (value && !values.includes(value)) effort.append(option(value, value + " (ngoài cấu hình)"));
        effort.value = value ?? "";
        effort.disabled = !values.length;
      }

      function paint(value = current()?.effort) {
        const manual = chooser.value === "manual";
        manualFields.hidden = !manual;
        syncEfforts(current()?.connection, value);
      }

      function update(value) {
        const known = value && value.connection + " " + value.model;
        chooser.replaceChildren(option("", key === "fallback" ? "Để trống" : "Chọn model"),
          ...Object.entries(catalog ?? {}).flatMap(([id, entry]) => entry.models.map(modelId =>
            option(id + " " + modelId, connectionNames[id] + " · " + modelId))), option("manual", "Nhập model"));
        chooser.value = !known ? "" : Array.from(chooser.options).some(item => item.value === known) ? known : "manual";
        connection.value = value?.connection ?? "app_server";
        model.value = value?.model ?? "";
        paint(value?.effort ?? null);
      }

      function validate() {
        const value = current();
        const valid = value ? Boolean((value.connection === "router"
          ? /^(ag|cx)\/[A-Za-z0-9_.-]+$/ : codexModelIdPattern).test(value.model)
          && (value.connection !== "router" || !value.model.toLowerCase().startsWith("ag/claude-"))
          && value.model.length <= 128 && !value.model.split("/").some(piece => piece === "." || piece === "..")
          && (!value.effort || catalog?.[value.connection]?.efforts.includes(value.effort))) : key === "fallback";
        const showError = Boolean(value?.model) && !valid;
        invalid.hidden = !showError;
        if (showError) model.setAttribute("aria-invalid", "true");
        else model.removeAttribute("aria-invalid");
        return valid;
      }

      function changed() {
        setStatus(result, "");
        controls();
      }
      chooser.addEventListener("change", () => {
        if (chooser.value !== "manual" && chooser.value) {
          [connection.value, model.value] = chooser.value.split(" ");
        }
        paint(null);
        if (chooser.value === "manual") connection.focus();
        changed();
      });
      connection.addEventListener("change", () => { paint(null); changed(); });
      model.addEventListener("input", changed);
      effort.addEventListener("change", changed);
      return { current, update, validate };
    }

    const primary = makeSlot("primary", "Model chính");
    const fallback = makeSlot("fallback", assistant ? "Dự phòng dự kiến" : "Model dự phòng");

    function controls() {
      const disabled = !ready || busy || !progress.hidden;
      fields.disabled = disabled;
      const validPrimary = primary.validate();
      const validFallback = fallback.validate();
      check.disabled = submit.disabled = disabled || confirmationRef !== null || !validPrimary || !validFallback;
      if (limits && !primary.current() && !fallback.current()) check.disabled = true;
      rollback.disabled = disabled || !previousRef || confirmationRef !== null;
      part("confirm-rollback").disabled = disabled || confirmationRef === null || confirmationRef !== previousRef;
    }

    function description(value) {
      return value ? join(connectionNames[value.connection], value.model, value.effort) : "Để trống";
    }

    function update(payload, working) {
      const next = payload.workflow_models?.[name];
      const newRef = status === undefined || next?.ref !== status?.ref;
      const catalogChanged = JSON.stringify(next?.connections) !== JSON.stringify(catalog);
      const draft = !newRef && { primary: primary.current(), fallback: fallback.current() };
      status = next ?? null;
      catalog = next?.connections;
      previousRef = payload.previous?.[name]?.ref;
      ready = Boolean(next && payload.helper.write_ready);
      busy = working;
      const closeRollback = confirmationRef !== null && (!ready || busy || newRef || confirmationRef !== previousRef);
      const restoreFocus = closeRollback && confirmation.contains(document.activeElement);
      if (closeRollback) closeConfirmation();
      if (newRef || catalogChanged) {
        summaryHeading.textContent = next?.app_server_live ? "Cấu hình đang áp dụng" : "Cấu hình dự kiến";
        primary.update(draft?.primary ?? next?.pair.primary);
        fallback.update(draft ? draft.fallback : next?.pair.fallback);
        if (limits) {
          summaryHeading.textContent = "Đang áp dụng";
          detailRows(summary, Object.entries(limitLabels).map(([key, label]) => [label,
            !next ? "Chưa đọc được cấu hình" : !next.allowed[key] ? "Chờ · cấu hình chưa cho phép"
              : next.pair[key] ? limitModels[key] : waitText]));
        } else detailRows(summary, [
          ["Trạng thái", !next ? "Chưa đọc được cấu hình" : next.app_server_live ? "Đang áp dụng từ Admin"
            : next.staged ? "Đã lưu cấu hình dự kiến" : "Từ cấu hình hiện hành"],
          ...(assistant && next?.effective_app_server
            ? [["App Server đang dùng", description(next.effective_app_server)]] : []),
          ["Model chính", next ? description(next.pair.primary) : "Chưa rõ"],
          [assistant ? "Dự phòng dự kiến" : "Model dự phòng", next ? description(next.pair.fallback) : "Chưa rõ"]
        ]);
      }
      controls();
      if (restoreFocus) (rollback.matches(":enabled") ? rollback : block).focus({ preventScroll: true });
    }

    function closeConfirmation() {
      if (confirmation.hidden) return;
      confirmationRef = null;
      confirmation.hidden = true;
      rollback.setAttribute("aria-expanded", "false");
      part("password-slot").append(part("password-field"));
      password.value = "";
    }

    function close() {
      closeConfirmation();
      password.value = "";
      primary.update(status?.pair.primary);
      fallback.update(status?.pair.fallback);
      controls();
    }

    async function save(action) {
      const restore = action === "rollback";
      const checking = action === "check";
      if ((restore ? part("confirm-rollback").disabled : (checking ? check.disabled : submit.disabled))
          || secretPendingId || secretSubmission
          || (codexModelChange && !secretRetryId) || secretEditor || openingSecretEditor
          || (!checking && !password.reportValidity())) return;
      const currentRef = status.ref;
      const ref = restore ? confirmationRef : currentRef;
      const target = restore ? ref : JSON.stringify({ primary: primary.current(), fallback: fallback.current() });
      const body = JSON.stringify({ ...(checking ? {} : { confirm_password: password.value }),
        ...(restore ? { prev_ref: ref } : { value: target, model_ref: ref }) });
      if (!checking) password.value = "";
      closeConfirmation();
      const attempt = secretId();
      secretSubmission = attempt;
      controls();
      const digest = restore ? ref : await workflowTargetDigest(target);
      if (secretSubmission !== attempt) return;
      secretSubmission = null;
      if (!ready || busy || view !== "secrets" || currentRef !== status?.ref || (restore && ref !== previousRef)) {
        controls();
        return;
      }
      const retry = codexModelChange;
      const sameChange = retry?.id === secretRetryId && retry.name === name && retry.action === action
        && retry.ref === ref && (retry.target === target || (digest !== null && retry.digest === digest));
      const id = sameChange ? retry.id : attempt;
      codexModelChange = { id, name, action, target, digest, ref };
      void sendSecretChange(name, action, id, body);
    }

    form.addEventListener("submit", event => { event.preventDefault(); save("set"); });
    check.addEventListener("click", () => save("check"));
    rollback.addEventListener("click", () => {
      if (rollback.disabled || secretSubmission) return;
      confirmationRef = previousRef;
      confirmation.hidden = false;
      rollback.setAttribute("aria-expanded", "true");
      setStatus(result, "");
      password.value = "";
      confirmation.insertBefore(part("password-field"), part("confirm-rollback").parentElement);
      controls();
      password.focus();
    });
    part("cancel-rollback").addEventListener("click", () => { closeConfirmation(); controls(); rollback.focus(); });
    confirmation.addEventListener("keydown", event => {
      if (event.key === "Enter" && event.target === password) event.preventDefault();
      if (event.key === "Escape") {
        event.preventDefault();
        closeConfirmation();
        controls();
        rollback.focus();
      }
    });
    part("confirm-rollback").addEventListener("click", () => save("rollback"));

    function showProgress(message) {
      form.setAttribute("aria-busy", "true");
      progress.hidden = false;
      setText(part("progress-text"), message);
      setStatus(result, "");
      controls();
    }

    function showResult(tone, message, action) {
      progress.hidden = true;
      form.removeAttribute("aria-busy");
      busy = Boolean(secretPendingId);
      if (tone === "success" && action !== "check") close();
      controls();
      result.dataset.tone = tone;
      setStatus(result, message);
      if (view === "secrets" && !secretEditor && !document.hidden) {
        const focus = action === "check" && check.matches(":enabled") ? check
          : tone === "danger" && password.matches(":enabled") ? password : block;
        focus.focus({ preventScroll: true });
      }
    }

    return { block, update, close, showProgress, showResult };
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
    codexModelPicker?.close();
    for (const picker of workflowPickers.values()) picker.close();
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
      const picker = workflowPickers.get(workflow);
      const message = note || (codexModelChange.action === "rollback" ? "Đang quay về lựa chọn trước…"
        : "Đang chạy thử " + workflowNames[workflow] + "…");
      if (picker) picker.showProgress(message);
      else setStatus($("secret-resume"), message);
      return;
    }
    if (job?.name === codexModelName || (!job && codexModelChange)) {
      codexModelChange ??= { id: job.id, action: job.action };
      const { action, target, defaultEffort } = codexModelChange;
      const operation = action === "rollback" ? "Đang quay về" : "Đang chạy thử";
      const message = note || operation + (target ? " " + codexTargetLabel(target, defaultEffort) : " lựa chọn Code Repro") + "…";
      if (codexModelPicker) codexModelPicker.showProgress(message);
      else setStatus($("secret-resume"), message);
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

  function showCodexModelResult(tone, message, action) {
    if (codexModelPicker) codexModelPicker.showResult(tone, message, action);
    else setStatus($("secret-resume"), message);
  }

  function showTrackedModelResult(tone, message, action) {
    const name = codexModelChange?.name;
    if (Object.hasOwn(workflowNames, name)) {
      const picker = workflowPickers.get(name);
      if (picker) picker.showResult(tone, message, action);
      else setStatus($("secret-resume"), message);
    } else {
      showCodexModelResult(tone, message, action);
    }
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
    tool_round_failed: "Model chưa hoàn tất lượt gọi công cụ thử của Code Repro.",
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
    const slot = change.name === limitName ? "Dự phòng DeepSeek"
      : failedProbe?.slot === "primary" ? "Model chính" : "Model dự phòng";
    const connection = connectionNames[failedProbe?.connection];
    const probeMessage = workflowCheckErrors[check];
    const failure = code === "verify_failed" && probeMessage
      ? (connection ? slot + " · " + connection + ". " : "") + probeMessage
      : code === "model_changed" ? "Cấu hình hoặc thông tin xác thực đã thay đổi. Hãy chọn lại và chạy thử."
        : codexModelErrors[code] || secretErrors[code] || "Chưa cập nhật được cấu hình dự kiến.";
    const retryText = code === "locked" && Number.isFinite(retry)
      ? " Thử lại sau " + time(Date.now() / 1000 + retry) + "." : "";
    const assistant = change.name === "assistant-models";
    const selected = assistant ? secretsData?.workflow_models?.[change.name] : null;
    const live = selected?.app_server_live;
    const deferred = selected?.pair.primary?.connection === "app_server" && !live;
    const message = saved && change.name === limitName
      ? (change.action === "rollback" ? "Đã khôi phục lựa chọn dự phòng trước." : "Đã lưu. Áp dụng từ lượt phân loại kế tiếp.")
      : saved ? (change.action === "rollback" ? (assistant ? "Đã quay về lựa chọn trước."
      : "Đã quay về cấu hình dự kiến trước.") : live ? "Đã lưu. Model chính và mức suy luận áp dụng từ lượt Assistant kế tiếp."
      : deferred ? "Đã lưu lựa chọn. Xem App Server đang dùng để xác nhận hiệu lực."
        : "Đã chạy thử và lưu cấu hình dự kiến.") : verified ? "Đã chạy thử thành công. Chưa lưu lựa chọn."
      : failure + retryText;
    showTrackedModelResult(saved || verified ? "success" : "danger", message, change.action);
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
    if (verified) {
      const target = codexTargetLabel(change.target, change.defaultEffort);
      showCodexModelResult("success", (target || "Model") + " dùng được với tài khoản Codex hiện tại. Chưa lưu lựa chọn.", "check");
    } else if (success) {
      // E3 does not return a target in job status. A different tab's selection may already be active.
      const target = codexTargetLabel(change.target, change.defaultEffort);
      const operation = change.action === "rollback" ? "Đã quay về" : "Đã lưu";
      const message = operation + (target ? " " + target : " lựa chọn") + ". Áp dụng từ ca kế tiếp.";
      showCodexModelResult("success", message, change.action);
    } else {
      const check = job?.check;
      const message = code === "verify_failed" && Object.hasOwn(codexModelCheckErrors, check)
        ? codexModelCheckErrors[check]
        : Object.hasOwn(codexModelErrors, code) ? codexModelErrors[code]
        : code !== "verify_failed" && Object.hasOwn(secretErrors, code) ? secretErrors[code]
        : "Chưa đổi được lựa chọn. Đã giữ lựa chọn cũ.";
      const retryText = code === "locked" && Number.isFinite(retry)
        ? " Thử lại sau " + time(Date.now() / 1000 + retry) + "." : "";
      const slot = job?.failed_slot === "fallback" ? "Model dự phòng. " : "";
      showCodexModelResult("danger", slot + message + retryText, change.action);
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
          showTrackedModelResult("warning", note);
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
          showTrackedModelResult("warning", note);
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
      $("run-title").textContent = id === null ? "Chi tiết lượt" : "Lượt #" + id;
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
    const chatQuery = effectiveChatFilter();
    if (chatQuery) query.set("chat", chatQuery);
    async function fetchRuns(params) {
      const response = await request("/api/runs?" + params);
      if (!response) return null;
      if (!response.ok) throw new Error();
      return response.json();
    }
    if (filters.state !== "hold-errors") {
      if (filters.state) query.set("state", filters.state);
      return fetchRuns(query);
    }
    const holds = new URLSearchParams(query);
    const errors = new URLSearchParams(query);
    holds.set("state", "HOLD");
    errors.set("errors", "1");
    const pages = await Promise.all([fetchRuns(holds), fetchRuns(errors)]);
    if (pages.some(page => page === null)) return null;
    // Both pages start at the same cursor. The newest 50 unique rows form the union page.
    const combined = new Map();
    for (const page of pages) for (const run of page.runs) combined.set(run.run_id, run);
    const sorted = [...combined.values()].sort(newestFirst);
    const union = sorted.slice(0, 50);
    const hasMore = sorted.length > union.length || pages.some(page => page.next_before != null);
    return {
      runs: union,
      next_before: hasMore ? latestRound(union.at(-1)) : null
    };
  }

  const latestRound = run => run?.latest_run_id ?? run?.run_id ?? null;
  const newestFirst = (a, b) => latestRound(b) - latestRound(a);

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
        const floor = page.next_before ?? 0;
        for (const [id, run] of runs) {
          if (latestRound(run) >= floor && !freshIds.has(id) && !job.changes.has(id)) runs.delete(id);
        }
      }
      for (const run of page.runs) {
        rememberChat(run.chat_id, run.chat_label);
        const updated = job.changes.get(run.run_id);
        if (!job.changes.has(run.run_id)) {
          if (matchesProjectChat(run.chat_id)) runs.set(run.run_id, run);
        } else if (updated && matchesFilters(updated)) {
          runs.set(run.run_id, updated);
        }
      }
      if (!reconcile || nextBefore === null) nextBefore = page.next_before;
      renderList();
      setStatus($("list-status"), runs.size ? "" : "Không có lượt phù hợp.");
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
    for (const { run, created } of changes) {
      rememberChat(run.chat_id, run.chat_label);
      const id = run.run_id;
      if (run.replaced_thread_id != null) {
        runs.delete(run.replaced_thread_id);
        pageRequest?.changes.set(run.replaced_thread_id, null);
        if (selectedId === run.replaced_thread_id) showRun(id);
      }
      if (matchesFilters(run)) {
        if (created || nextBefore === null || latestRound(run) >= nextBefore || runs.has(id)) runs.set(id, run);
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

  const agentDashboard = $("agent-dashboard");
  const agentList = $("agent-list");
  const agentBody = $("agent-body");
  const decisionLabels = new Map([
    ["approve", "Duyệt và thực thi"], ["reject", "Từ chối"], ["refresh", "Phân tích lại"]
  ]);

  // Microbig has a separate settings file. Never submit these controls to the shared secrets helper.
  const modelPanel = $("secret-card-microbig-models");
  const modelPath = "/api/agent-reports/models";
  const stages = ["analysis", "execution"];
  const modelPassword = $("mb-password");
  let modelState = null, modelTimer = null, modelRequest = 0, savingModels = false;

  function stopMicrobigModels() {
    modelRequest++;
    clearTimeout(modelTimer);
    modelPassword.value = "";
    modelState = null;
    modelPanel.hidden = true;
    savingModels = false;
    setStatus($("mb-feedback"), "");
  }

  function selectedModels() {
    return Object.fromEntries(stages.map(key => [key, {
      model: $("mb-" + key).value, effort: $("mb-" + key + "-effort").value
    }]));
  }

  function describeModel(choice) {
    return choice.model + " · " + choice.effort;
  }

  function modelHint(text, failed = false) {
    const node = $("mb-feedback");
    node.classList.toggle("agent-error", failed);
    setStatus(node, text);
  }

  function updateModelActions() {
    const s = modelState;
    const selected = selectedModels();
    const supported = pair => pair && stages.every(key => Object.hasOwn(s.options, pair[key].model)
      && s.options[pair[key].model].includes(pair[key].effort));
    const valid = s && supported(selected);
    const checking = ["pending", "running"].includes(s?.check?.state);
    for (const input of modelPanel.querySelectorAll("select")) input.disabled = savingModels || !s?.catalog;
    modelPassword.disabled = savingModels || !s?.catalog;
    $("mb-check").disabled = savingModels || !valid || checking;
    $("mb-save").disabled = savingModels || !valid || stages.every(key =>
      describeModel(selected[key]) === describeModel(s.selected[key]));
    $("mb-restore").disabled = savingModels || !s || !supported(s.previous);
    const previous = s?.previous;
    setStatus($("mb-previous"), previous ? "Khôi phục về cấu hình trước · Phân tích " +
      describeModel(previous.analysis) + " · Thực thi " + describeModel(previous.execution) : "");
  }

  function fillChoices(input, choices, current) {
    const entries = choices.map(value => new Option(value, value));
    if (current && !choices.includes(current)) {
      const unavailable = new Option(current + " (không khả dụng)", current);
      unavailable.disabled = true;
      entries.unshift(unavailable);
    }
    input.replaceChildren(...entries);
    if (current) input.value = current;
  }

  function fillEfforts(key, current) {
    const model = $("mb-" + key).value;
    const options = modelState.options;
    const choices = Object.hasOwn(options, model) ? options[model] : [];
    fillChoices($("mb-" + key + "-effort"), choices, current);
  }

  function showModelCheck(check) {
    const states = { pending: "Chờ worker rảnh để kiểm tra", running: "Đang kiểm tra qua App Server",
      ok: "Kiểm tra thành công", failed: "Kiểm tra chưa thành công. Vui lòng thử lại khi App Server rảnh",
      expired: "Kết quả đã hết hạn. Hãy kiểm tra lại" };
    const node = $("mb-check-result");
    node.classList.toggle("agent-error", ["failed", "expired"].includes(check?.state));
    setStatus(node, check ? states[check.state] + " · Phân tích " + describeModel(check.selected.analysis)
      + " · Thực thi " + describeModel(check.selected.execution) : "");
  }

  async function loadMicrobigModels(message = "", polling = false, draft = null) {
    const seq = ++modelRequest;
    clearTimeout(modelTimer);
    const fresh = () => seq === modelRequest && active && view === "secrets";
    try {
      const response = await request(modelPath);
      if (!response || !fresh()) return;
      const data = await response.json();
      if (!fresh()) return;
      if (!response.ok) throw new Error();
      if (!data.configured) { stopMicrobigModels(); return; }
      const keep = polling && modelState?.revision === data.revision && modelState.catalog === data.catalog;
      modelPanel.hidden = false;
      modelState = data;
      const models = Object.keys(data.options);
      const levels = new Set(Object.values(data.options).flat());
      $("mb-catalog").textContent = models.length ? models.length + " model · " + levels.size + " mức suy luận"
        : "Chưa có danh sách model từ App Server";
      if (!keep) {
        modelPassword.value = "";
        for (const key of stages) {
          const choice = draft && data.check && stages.every(k =>
            describeModel(data.check.selected[k]) === describeModel(draft[k])) ? draft[key] : data.selected[key];
          fillChoices($("mb-" + key), models, choice.model);
          fillEfforts(key, choice.effort);
          $("mb-" + key + "-current").textContent = describeModel(data.selected[key]);
        }
        modelHint(polling ? "Danh sách hoặc cấu hình đã thay đổi. Đã tải lại." : message);
      }
      showModelCheck(data.check);
      savingModels = false;
      updateModelActions();
      const checking = ["pending", "running"].includes(data.check?.state);
      modelTimer = setTimeout(() => loadMicrobigModels("", true), checking ? 5000 : 60000);
    } catch {
      if (!fresh()) return;
      savingModels = false;
      modelState = null;
      modelPassword.value = "";
      modelPanel.hidden = false;
      $("mb-catalog").textContent = "";
      modelHint("Chưa đọc được cấu hình Microbig. Hệ thống sẽ tải lại sau 30 giây.", true);
      updateModelActions();
      modelTimer = setTimeout(() => loadMicrobigModels(), 30000);
    }
  }

  async function changeModels(action) {
    if (!modelState || savingModels || !modelPassword.reportValidity()) return;
    const s = modelState;
    const seq = ++modelRequest;
    clearTimeout(modelTimer);
    modelTimer = null;
    const selected = action === "restore" ? s.previous : selectedModels();
    savingModels = true;
    updateModelActions();
    modelHint("Đang xác nhận…");
    try {
      const result = request(modelPath, { method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": s.csrf_token },
        body: JSON.stringify({ action, selected, revision: s.revision, catalog: s.catalog,
          confirm_password: modelPassword.value }) });
      modelPassword.value = "";
      const response = await result;
      if (!response || seq !== modelRequest) return;
      const reply = await response.json();
      if (seq !== modelRequest) return;
      if (response.ok && reply.accepted) {
        const message = action === "check" ? "Đã gửi yêu cầu kiểm tra. Cấu hình đang dùng giữ nguyên."
          : action === "restore" ? "Đã khôi phục cấu hình trước." : "Đã lưu cấu hình Microbig.";
        return loadMicrobigModels(message, false, action === "check" ? selected : null);
      }
      if (response.status === 409) return loadMicrobigModels("Cấu hình đã thay đổi hoặc đang có yêu cầu kiểm tra. Đã tải lại.");
      modelHint(response.status === 401 ? "Mật khẩu Admin chưa đúng."
        : response.status === 429 ? "Quá nhiều yêu cầu. Vui lòng thử lại sau."
        : "Không thể xác nhận lựa chọn. Vui lòng tải lại trang.", true);
    } catch {
      if (seq === modelRequest) modelHint("Chưa xác nhận được kết quả. Hãy tải lại trước khi thử tiếp.", true);
    } finally {
      if (seq === modelRequest) {
        modelPassword.value = "";
        savingModels = false;
        updateModelActions();
        const checking = ["pending", "running"].includes(modelState?.check?.state);
        modelTimer = setTimeout(() => loadMicrobigModels("", true), checking ? 5000 : 60000);
      }
    }
  }

  for (const key of stages) {
    const effort = $("mb-" + key + "-effort");
    $("mb-" + key).addEventListener("change", () => {
      const selected = modelState.options[$("mb-" + key).value];
      fillEfforts(key, selected.includes(effort.value) ? effort.value : selected[0]);
      updateModelActions();
    });
    effort.addEventListener("change", updateModelActions);
  }
  for (const action of ["check", "save", "restore"]) {
    $("mb-" + action).addEventListener("click", () => changeModels(action));
  }


  function agentDecision(item) {
    const canApprove = item.actions.includes("approve");
    const block = agentBlock((canApprove ? "Duyệt đề xuất #" : "Cập nhật đề xuất #") + item.number, []);
    block.classList.add("agent-approval");
    block.append(element("p", "agent-note", canApprove
      ? "Agent chỉ sửa các tệp đã nêu trên bản sao riêng và kiểm tra bản vá. Website và GitHub giữ nguyên."
      : "Cần phân tích lại trước khi duyệt. Agent sẽ dừng ở đề xuất mới."));
    const label = element("label", "", "Mật khẩu Admin");
    const password = element("input");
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
    block.append(label, password, controls, status);
    let pending = false;
    const buttons = [];
    for (const action of item.actions) {
      if (!decisionLabels.has(action)) continue;
      const button = element("button", "action-btn", decisionLabels.get(action));
      button.type = "button";
      if (action !== "reject") button.classList.add("agent-primary");
      buttons.push(button);
      controls.append(button);
      button.addEventListener("click", async () => {
        if (pending || !block.isConnected || item.number !== agentNumber || !password.reportValidity()) return;
        pending = true;
        buttons.forEach(b => { b.disabled = true; });
        password.disabled = true;
        status.className = "agent-note";
        setStatus(status, "Đang xác nhận…");
        try {
          const response = request("/api/agent-reports/" + item.number + "/decision", {
            method: "POST", headers: { "Content-Type": "application/json", "X-CSRF-Token": item.csrf_token },
            body: JSON.stringify({ action, revision: item.revision, confirm_password: password.value })
          });
          password.value = "";
          const result = await response;
          if (!result || !block.isConnected) return;
          const reply = await result.json();
          if (reply.accepted === true && result.ok || result.status === 409) {
            setStatus(status, result.ok ? "Đã ghi nhận quyết định." : "Báo cáo đã thay đổi. Đang tải lại…");
            agentDetailKey = "";
            await refreshAgentReports();
            return;
          }
          const problem = reply;
          const errors = {
            reauth_failed: "Mật khẩu Admin không đúng. Vui lòng nhập lại.",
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
      })[item.reason] || "Không thực thi được đề xuất."]
    ]);
    const ready = item.state === "review-ready";
    if (!ready && !notes.has(item.state)) return null;
    const block = agentBlock(ready ? "Bản sửa chờ kiểm tra" : "Kết quả xử lý", []);
    if (item.decided_at) {
      const when = new Date(item.decided_at * 1000).toLocaleString("vi-VN");
      const verb = item.state === "rejected" ? "Đã từ chối" : item.state === "refreshing" ? "Đã yêu cầu" : "Đã duyệt";
      block.append(element("p", "agent-note", verb + " lúc " + when + " · main @ " + item.main.slice(0, 8)));
    }
    if (ready) {
      block.append(element("p", "agent-ok", "Bản vá đã áp dụng đúng trên bản sao riêng (" + item.changed.length + " tệp)."));
      const diff = element("pre", "agent-diff", item.patch);
      diff.tabIndex = 0;
      diff.setAttribute("aria-label", "Thay đổi trong bản vá");
      const download = element("a", "", "Tải bản vá");
      download.href = "/api/agent-reports/" + item.number + "/changes.patch";
      download.download = "microbig-" + item.number + ".patch";
      block.append(diff, download, element("p", "agent-note",
        "Chưa chạy thử website, đẩy mã hay triển khai. Hãy kiểm tra thay đổi trước khi sử dụng."));
    } else {
      block.append(element("p", "", notes.get(item.state)));
    }
    return block;
  }

  const agentLabels = new Map([
    ["new", "Chờ phân tích"], ["queued", "Đã duyệt"], ["executing", "Đang thực thi"],
    ["review-ready", "Chờ kiểm tra"], ["rejected", "Đã từ chối"], ["stale", "Đề xuất đã cũ"],
    ["execution-failed", "Cần kiểm tra"], ["refreshing", "Chờ phân tích lại"],
    ["waiting-gd2", "Đợi GĐ2"], ["running", "Đang phân tích"], ["retry", "Đợi thử lại"],
    ["awaiting-approval", "Chờ duyệt"], ["closed", "Ticket đã đóng"], ["held", "Cần kiểm tra"],
    ["waiting-model", "Chờ chọn model"], ["model-blocked", "Cần chọn lại model"],
    ["needs-human", "Cần bổ sung"], ["invalid", "Không đọc được báo cáo"]
  ]);
  let agentNumber = null;
  let agentRequest = 0;
  let agentTimer;
  let agentListKey = "";
  let agentDetailKey = "";

  function stopAgentReports() {
    clearTimeout(agentTimer);
    agentRequest++;
    agentDashboard.hidden = true;
    agentDashboard.classList.remove("show-agent");
    agentNumber = null;
    agentBody.replaceChildren();
    agentList.replaceChildren();
    agentDetailKey = agentListKey = "";
    setText($("agent-status"), "");
  }

  function reportState(value) {
    const tone = ["invalid", "held", "execution-failed", "stale"].includes(value) ? "agent-error"
      : value === "review-ready" ? "agent-ok" : "agent-wait";
    return element("span", tone, agentLabels.get(value) || "Chưa xác định");
  }

  function renderReports(items) {
    const key = JSON.stringify(items);
    if (agentListKey !== key) {
      agentListKey = key;
      const selected = agentList.contains(document.activeElement) ? document.activeElement.dataset.issue : null;
      agentList.replaceChildren();
      for (const item of items) {
        const button = element("button");
        button.type = "button";
        button.dataset.issue = String(item.number);
        const top = element("span", "agent-line");
        top.append(element("b", "", "#" + item.number), reportState(item.state));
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

  function agentBlock(title, lines) {
    const block = element("section", "agent-block");
    block.append(element("h3", "", title));
    for (const line of lines) block.append(element("p", "", line));
    return block;
  }

  function renderAgentReport(item) {
    const key = JSON.stringify(item);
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
    const stage = item.state === "waiting-gd2" ? "Đang đợi" : item.gd2_state === "skipped" ? "Đã bỏ qua"
      : item.gd2_state === "failed" ? "Gặp lỗi" : ready ? "Đã phân tích" : "Chưa có kết quả";
    const flow = element("div", "agent-step");
    const status = reportState(item.state);
    flow.append(element("strong", "agent-ok", "GĐ1 · Đã tạo ticket"),
      element("strong", ready ? "agent-ok" : "", "GĐ2 · " + stage),
      element("strong", status.className, "Agent · " + status.textContent));
    const content = element("div", item.plan?.ui ? "agent-grid" : "");
    const left = element("div");
    content.append(left);
    const plan = item.plan;
    if (plan) {
      const summary = agentBlock("Đề xuất xử lý", [plan.summary, ...plan.proposed]);
      if (ready && item.gd2_sha !== item.main) {
        summary.append(element("p", "agent-note", "GĐ2 dùng bản " + item.gd2_sha.slice(0, 8) + ". Agent đã đối chiếu lại trên main."));
      }
      summary.append(element("h3", "", "Tệp liên quan"));
      for (const finding of plan.findings) {
        summary.append(element("p", "", finding.path), element("p", "agent-note", finding.observation));
      }
      if (plan.questions.length) summary.append(element("h3", "", "Cần xác nhận"),
        ...plan.questions.map(question => element("p", "", question)));
      left.append(summary);
    } else {
      const notes = new Map([
        ["waiting-gd2", "Chờ kết quả GĐ2 tối đa 5 phút trước khi phân tích trên main."],
        ["running", "Agent đang kiểm tra ticket và mã nguồn."],
        ["retry", "Hệ thống sẽ thử lại khi có thể."], ["held", "Đã tạm dừng sau nhiều lần thử. Cần kiểm tra nhật ký dịch vụ."],
        ["waiting-model", "Kiểm tra model Microbig trong Key & cấu hình. Agent sẽ tiếp tục khi cả hai lựa chọn khả dụng."],
        ["model-blocked", "Model đã chọn không khả dụng. Chọn lại trong Key & cấu hình rồi yêu cầu phân tích lại."],
        ["needs-human", "Cần người xử lý bổ sung thông tin."], ["closed", "Ticket đã đóng. Agent không tiếp tục xử lý."]
      ]);
      left.append(element("p", "agent-note", notes.get(item.state) || "Chưa có đề xuất."));
    }
    const execution = executionResult(item);
    if (execution) left.append(execution);
    if (item.actions?.length && item.csrf_token) left.append(agentDecision(item));
    const attempt = item.attempts > 1 ? " · lần " + item.attempts : "";
    const log = agentBlock("Nhật ký gọi công cụ" + attempt, []);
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
      left.append(agentBlock("Cách kiểm thử", plan.checks));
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
    agentBody.replaceChildren(top, element("p", "agent-note", meta.filter(Boolean).join(" · ")), flow, content);
    agentDetailKey = key;
  }

  async function refreshAgentReports() {
    clearTimeout(agentTimer);
    if (!active || view !== "agents" || document.hidden) return;
    const id = ++agentRequest;
    const fresh = () => active && view === "agents" && id === agentRequest;
    const status = $("agent-status");
    if (!agentListKey) setText(status, "Đang tải báo cáo…");
    try {
      const result = await request("/api/agent-reports");
      if (!result?.ok) throw new Error();
      const { items, configured } = await result.json();
      if (!fresh()) return;
      if (!items.some(item => item.number === agentNumber)) agentNumber = items[0]?.number ?? null;
      renderReports(items);
      setText(status, items.length ? "" : configured ? "Chưa có ticket mới." : "Chưa bật báo cáo cho Microbig.");
      if (!agentNumber) {
        agentDashboard.classList.remove("show-agent");
        agentBody.replaceChildren(element("p", "agent-note", status.textContent));
        agentDetailKey = "";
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
      if (fresh() && !document.hidden) agentTimer = setTimeout(refreshAgentReports, 15000);
    }
  }

  agentList.addEventListener("click", event => {
    const button = event.target.closest("button[data-issue]");
    if (!button) return;
    agentNumber = Number(button.dataset.issue);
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
    agentDashboard.classList.remove("show-agent");
    agentList.querySelector('[aria-current="true"]')?.focus();
  });

  function syncNavState() {
    const batchView = view === "batches";
    const runView = view === "runs";
    const agentView = view === "agents";
    const secretView = view === "secrets";
    $("batch-view-link")?.setAttribute("aria-current", String(batchView));
    $("run-view-link")?.setAttribute("aria-current", String(runView));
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
    const secretAnchor = /^#(secret-card-[\w.-]+)$/.exec(location.hash);
    const nextResourceTab = secretTabMatch ? secretTabMatch[1] : "all";
    const nextView = location.hash === "#secrets" || secretTabMatch || secretAnchor ? "secrets"
      : location.hash === "#agent-reports" ? "agents"
      : id !== null || location.hash === "#runs" ? "runs" : "batches";
    if (narrowNav.matches) closeSidebarDrawer();
    if (nextView === view) {
      if (view === "runs") {
        updatePhoneView();
        selectRun(id ?? latestId());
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
    dashboard.hidden = !runView;
    agentDashboard.hidden = view !== "agents";
    batchDashboard.hidden = !batchView;
    secretsDashboard.hidden = view !== "secrets";
    $("filters").hidden = !runView;
    $("live-status").hidden = view === "secrets" || view === "agents";
    $("pause-button").hidden = view === "secrets" || view === "agents";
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
      stopMicrobigModels();
      closeProject(true);
      stopSecretPolling();
      clearDevice();
      closeProfile();
      clearSecretInputs();
      if (!secretPendingId) codexModelPicker?.close();
      if (!secretPendingId) for (const picker of workflowPickers.values()) picker.close();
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
    } else if (view === "agents") {
      stopRunUpdates();
      stopBatchUpdates();
      refreshAgentReports();
    } else {
      stopBatchUpdates();
      stopRunUpdates();
      loadMicrobigModels();
      if (resourceTab === "projects" && !projectData && !projectRequest && secretsData?.csrf_token) {
        void loadProjects(false);
      }
      refreshSecrets().then(() => {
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
    if (id === "secret-card-codex-auth" && secretsData?.codex_accounts) id = "secret-card-codex-accounts";
    const card = $(id);
    if (!card || !secretsDashboard.contains(card)) return;
    card.focus({ preventScroll: true });
    card.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth" });
  }

  function showLogin(message) {
    session++;
    active = false;
    view = null;
    resourceTab = "all";
    if (secretsDashboard) secretsDashboard.dataset.resourceTab = "all";
    document.body.classList.add("is-login");
    closeSidebarDrawer();
    closeProjectSwitcher(false);
    switcherProjectRequest?.abort();
    switcherProjectRequest = null;
    switcherProjectData = null;
    knownChats.clear();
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
      setText(sidebarBotState, "Bot: Chưa xác nhận");
      const pill = sidebarBotState.closest(".sidebar-bot-pill");
      if (pill) delete pill.dataset.state;
    }
    const sidebarBotDot = $("sidebar-bot-dot");
    if (sidebarBotDot) delete sidebarBotDot.dataset.state;
    stopBatchUpdates();
    stopRunUpdates();
    sessionCheck = null;
    dashboard.hidden = true;
    stopAgentReports();
    batchDashboard.hidden = true;
    secretsDashboard.hidden = true;
    secretsRequest = null;
    secretsSnapshot = null;
    secretsData = null;
    stopMicrobigModels();
    closeProject(true);
    profileSnapshot = null;
    profileJob = null;
    clearDevice();
    closeProfile();
    profileMessage("");
    $("profiles-rows").replaceChildren();
    $("secret-card-codex-accounts").hidden = true;
    codexModelPicker = null;
    workflowPickers.clear();
    $("secrets-workflow-models").replaceChildren();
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
    $("secrets-code-repro").replaceChildren();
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
    batchListOnPhone = false;
    for (const id of ["batches-list", "batch-messages", "batch-scope", "batch-receipts", "batch-rounds"]) {
      $(id).replaceChildren();
    }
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
    $("view-nav").hidden = false;
    syncView();
    refreshSecrets();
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
  window.addEventListener("hashchange", () => {
    if (active) syncView();
  });

  initTheme();
  initSidebar();
  rebuildProjectCatalog();
  checkLogin().catch(() => showLogin("Không kiểm tra được phiên. Vui lòng thử đăng nhập."));
})();
