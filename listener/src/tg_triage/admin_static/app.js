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

  function renderBatches() {
    reconcileRows($("batches-list"), batches.values(), batch => batch.batch_id, (row, batch, id) => {
      if (!row.firstChild) {
        const button = element("button", "batch-item");
        button.type = "button";
        button.append(element("strong"), element("span", "batch-note"));
        button.addEventListener("click", () => selectBatch(id, true));
        row.append(button);
      }
      const button = row.firstChild;
      button.setAttribute("aria-current", String(id === batchId));
      button.title = "Batch #" + id;
      setText(button.firstChild, chatLabel(batch));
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
    if (!costSum || (!costSum.runs_count && !(costSum.gd2_tickets && costSum.gd2_tickets.length))) {
      host.hidden = true;
      host.replaceChildren();
      return;
    }
    const gd2Tickets = Array.isArray(costSum.gd2_tickets) ? costSum.gd2_tickets : [];
    const totalTokens = (costSum.total_tokens_in || 0) + (costSum.total_tokens_out || 0);
    const cards = [
      {
        label: "Tổng chi phí batch",
        value: formatUsd(costSum.total_cost_usd, costSum.billing_mode) || "$0",
        sub: join(costSum.billing_label, gd2Tickets.length ? "GĐ1 + GĐ2 (" + gd2Tickets.join(", ") + ")" : "Chỉ GĐ1"),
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
        ? "Lượt #" + id
        : isFinal
          ? "Kết quả cuối · Lượt #" + id
          : "Bước trung gian · Lượt #" + id;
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
        const link = element("a", "", "Mở riêng lượt #" + id + " →");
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
    for (const batch of payload.batches) batches.set(batch.batch_id, batch);
    if (batchId === null && batches.size) selectBatch(batches.keys().next().value);
    else renderBatches();
    setStatus($("batches-status"), batches.size ? "" : "Chưa có batch nào được ghi lại.");
    $("batch-empty").hidden = Boolean(batches.size || batchId !== null);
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
      if (ticketUrl) {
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
        const issue = panel.dataset.gd2Issue;
        if (!seen.has(issue)) {
          try {
            const resp = await request("/api/gd2/progress/" + encodeURIComponent(issue));
            if (resp && resp.ok) {
              const payload = await resp.json();
              seen.set(issue, payload.progress || null);
            }
          } catch {}
        }
        if (seen.has(issue)) {
          const prog = seen.get(issue);
          panel.dataset.gd2Active = String(!prog || gd2ActiveStatuses.has(prog.status));
          paintGd2Panel(panel, prog, Number(issue), panel.dataset.gd2Url || null);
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
      && (!filters.chat || String(run.chat_id) === filters.chat);
  }

  function renderList() {
    const sorted = [...runs.values()].sort(newestFirst);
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
      button.replaceChildren(
        badge(run), element("span", "title", "#" + id + " · " + chatLabel(run)), when,
        element("span", "sub", join(
          run.activity_label || run.decided_by, number(run.round_count) + " vòng", number(run.message_count) + " tin",
          run.template, run.model || run.provider,
          run.tool_calls == null ? "" : number(run.tool_calls) + " công cụ",
          duration(run.latency_ms), formatCostShort(run.cost_estimate), run.ticket_ref, run.error_class,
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
    const secretPost = path.startsWith("/api/secrets/") && options?.method === "POST";
    const pending = fetch(path, options);
    options = null;
    const response = await pending;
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
    button.addEventListener("click", async () => {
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
      setText($("copy-status"), copied ? "Đã sao chép lệnh." : "Đã chọn lệnh để sao chép thủ công.");
    });
    row.append(code, button);
    return row;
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
    indicator.dataset.state = bot.state;
    setText(indicator, "Bot: " + join(botLabel[bot.state], bot.state === "running" ? "PID " + bot.pid : null));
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

  function renderSecretCards(payload) {
    const busy = Boolean((payload.active_job && payload.active_job.id !== secretLastDoneId) || secretPendingId);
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
      payload.telegram_session, busy]);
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
        const cells = [secretDate(entry.ts), workflow && entry.action === "set" ? "Lưu model" : action[entry.action],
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
    if (filters.chat) query.set("chat", filters.chat);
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
        const updated = job.changes.get(run.run_id);
        if (!job.changes.has(run.run_id)) runs.set(run.run_id, run);
        else if (updated && matchesFilters(updated)) runs.set(run.run_id, updated);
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

  function costPill(mode, label) {
    const span = element("span", "cost-pill", label || mode || "—");
    span.dataset.mode = mode || "unknown";
    return span;
  }

  function renderCosts(data) {
    costsData = data;
    const {
      summary,
      by_stage: stages = [],
      by_activity: activities = [],
      by_ticket: tickets = [],
      ticket_totals: ticketTotals = null,
      by_model: models = [],
      recent_turns: turns = [],
    } = data;
    const periodLabel = costsDays === 0 ? "toàn bộ lịch sử" : costsDays === 1 ? "24 giờ qua" : costsDays + " ngày qua";
    setStatus($("costs-status"), join(
      "Phạm vi: " + periodLabel,
      number(summary.total_turns) + " lượt (" + number(summary.model_turns) + " gọi model, " + number(summary.zero_token_turns) + " lọc 0 token)",
      summary.unknown_model_turns ? number(summary.unknown_model_turns) + " lượt chưa có bảng giá" : ""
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
        sub: number(summary.model_turns) + " lượt gọi trợ lý / QA",
      },
    ];
    $("costs-kpis").replaceChildren(...kpis.map(k => {
      const card = element("article", "cost-kpi");
      card.append(element("span", "cost-kpi-label", k.label), element("strong", "cost-kpi-value", k.value), element("small", "batch-note", k.sub));
      return card;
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
    footLabel.append(element("strong", "", costsStage === "all" ? "Tổng cả 2 giai đoạn (GĐ1 + GĐ2)" : "Tổng phạm vi đang lọc"));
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
      td.colSpan = 5;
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
        const subBits = element("div", "batch-note");
        subBits.append(dateTime(row.latest_ts));
        if (row.latest_run_id != null) {
          subBits.append(" · ");
          const runLink = element("a", "", "lượt #" + row.latest_run_id);
          runLink.href = "#run-" + row.latest_run_id;
          subBits.append(runLink);
        }
        tCell.append(subBits);
        const g1Cell = element("td", "num-col",
          row.gd1_turns ? number(row.gd1_turns) + " lượt · " + (formatUsd(row.gd1_cost_usd) || "$0") : "—");
        const g2Cell = element("td", "num-col",
          row.gd2_turns ? number(row.gd2_turns) + " lượt · " + (formatUsd(row.gd2_cost_usd) || "$0") : "—");
        const tokCell = element("td", "num-col cost-mono",
          formatCompactTokens(row.total_tokens_in) + " / " + formatCompactTokens(row.total_cache_hit_tokens) + " / " + formatCompactTokens(row.total_tokens_out));
        const sumCell = element("td", "num-col");
        sumCell.append(element("strong", "", formatUsd(row.total_cost_usd) || "$0"));
        tr.append(tCell, g1Cell, g2Cell, tokCell, sumCell);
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
          const link = element("a", "", "#" + row.run_id + " · " + row.activity_label);
          link.href = "#run-" + row.run_id;
          actCell.append(link);
        } else {
          actCell.append(element("strong", "", row.activity_label));
        }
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
      const response = await request("/api/costs?days=" + encodeURIComponent(costsDays) + "&stage=" + encodeURIComponent(costsStage), {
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

  function syncView() {
    const id = hashId();
    const secretAnchor = /^#(secret-card-[\w.-]+)$/.exec(location.hash);
    const nextView = location.hash === "#secrets" || secretAnchor ? "secrets"
      : location.hash === "#costs" ? "costs"
      : id !== null || location.hash === "#runs" ? "runs" : "batches";
    if (nextView === view) {
      if (view === "runs") {
        updatePhoneView();
        selectRun(id ?? latestId());
      } else if (view === "costs") {
        refreshCosts();
      } else if (secretAnchor) {
        scrollSecretAnchor(secretAnchor[1]);
      }
      return;
    }
    view = nextView;
    const batchView = view === "batches";
    const runView = view === "runs";
    const costView = view === "costs";
    dashboard.hidden = !runView;
    batchDashboard.hidden = !batchView;
    costsDashboard.hidden = !costView;
    secretsDashboard.hidden = view !== "secrets";
    $("filters").hidden = !runView;
    $("live-status").hidden = view === "secrets" || costView;
    $("pause-button").hidden = view === "secrets" || costView;
    $("batch-view-link").setAttribute("aria-current", String(batchView));
    $("run-view-link").setAttribute("aria-current", String(runView));
    $("costs-view-link").setAttribute("aria-current", String(costView));
    $("secrets-view-link").setAttribute("aria-current", String(view === "secrets"));
    document.body.classList.toggle("show-batch-list", batchListOnPhone);
    if (view !== "secrets") {
      stopSecretPolling();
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
    } else if (costView) {
      stopBatchUpdates();
      stopRunUpdates();
      refreshCosts();
    } else {
      stopBatchUpdates();
      stopRunUpdates();
      refreshSecrets().then(() => {
        if (secretAnchor && location.hash === secretAnchor[0]) scrollSecretAnchor(secretAnchor[1]);
      });
      refreshSecretHistory();
    }
    renderLive();
  }

  function scrollSecretAnchor(id) {
    const card = $(id);
    if (!card || !secretsDashboard.contains(card)) return;
    card.focus({ preventScroll: true });
    card.scrollIntoView({ behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "instant" : "smooth" });
  }

  function showLogin(message) {
    session++;
    active = false;
    view = null;
    stopBatchUpdates();
    stopRunUpdates();
    sessionCheck = null;
    dashboard.hidden = true;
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
    scrollSecretAnchor(link.hash.slice(1));
  });
  document.addEventListener("visibilitychange", () => {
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

  checkLogin().catch(() => showLogin("Không kiểm tra được phiên. Vui lòng thử đăng nhập."));
})();
