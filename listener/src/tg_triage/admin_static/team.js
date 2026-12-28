// The page "Agent system". app.js hands over the parts it is built from: controls, dialog, stepper, trace and requests.
// It only shows what agent-team/core/owner.mjs says and sends what the Owner decides. No rule of a ticket is repeated here.
window.agentTeam = parts => {
  "use strict";
  const { $, element, setText, setStatus, reconcileRows, request, renderStepper, renderTrace, deliveryButton, deliveryTag, deliveryCardBlock,
    pairs, textArea, textInput, dialogField, fieldValue, wrapControl, openDeliveryDialog, setConfirm, secretCommand,
    formatUsd = v => "$" + Number(v || 0).toFixed(2), formatCompactTokens = v => String(v || 0), number = v => String(v || 0),
    active, onlyAgentTeam = () => false } = parts;
  const POLL = 5000;
  const main = $("team-dashboard"), body = $("team-body"), stepBox = $("team-step");
  const labels = ["Làm rõ", "Tái hiện", "Đề xuất", "Duyệt", "Sửa", "Kiểm", "Merge", "Kiểm trang", "Xong"];
  const at = { "dang-lam-ro": 0, "cho-khach": 0, "dang-tai-hien": 1, "dang-de-xuat": 2, "cho-duyet": 3, "san-sang": 4, "dang-lam": 4, "dang-chuyen": 4,
    "dang-kiem": 5, "dang-giao": 5, "cho-merge": 6, "da-trien-khai": 7, "hoan-thanh": 9 };
  const tones = { "cho-duyet": "need", "cho-owner": "need", "cho-merge": "need", "cho-khach": "hold", "hoan-thanh": "ok", "da-dung": "idle" };
  const mine = ticket => !ticket.bot && ["cho-duyet", "cho-owner"].includes(ticket.trang_thai) || ticket.trang_thai === "cho-merge" && !ticket.uy_quyen;
  const FULL = 2; // `uy_quyen` of a ticket, as in flow.mjs
  const places = [["dang-lam-ro", "BA làm rõ lại"], ["dang-tai-hien", "QA tái hiện lại"], ["dang-de-xuat", "DEV đề xuất lại"], ["san-sang", "Làm tiếp theo đề xuất đã duyệt"]];
  const alwaysAsk = ["uy-quyen", "uy-quyen-nhanh", "chay-lai", "kenh", "may-them", "may-duyet", "may-go", "gh-bat-dau", "gh-khoa", "gh-go",
    "ket-noi-them", "ket-noi-go", "bao-cao-chon", "du-an-luu", "du-an-bo", "tk-them"]; // as in agent_team_admin.py
  const botNames = { listener: "Listener", ba: "BA", dev: "DEV", qa: "QA", giao: "QA & Release", "dieu-phoi": "Điều phối", "cong-may": "Cổng máy", telegram: "Cổng Telegram" };
  const procStates = { "dang-chay": ["Đang chạy", "ok"], "cho-chay-lai": ["Chờ chạy lại", "hold"], "dang-khoi-dong": ["Đang khởi động", "run"], "dang-dung": ["Đang dừng", "hold"], dung: ["Đã dừng", "idle"] };
  const said = { tao: "Tạo ticket", "hoi-khach": "Hỏi người gửi", "khach-tra-loi": "Người gửi trả lời", "bo-sung": "Người gửi bổ sung", "ro-loi": "Đã rõ, cần tái hiện", "ro-viec": "Đã rõ",
    "tai-hien-duoc": "Tái hiện được", "khong-tai-hien": "Không tái hiện được", "de-xuat": "Đề xuất cách sửa", duyet: "Duyệt đề xuất", "tra-lai": "Trả lại đề xuất", "giao-may": "Giao cho máy", "bat-dau": "Bắt đầu sửa", "tra-ba": "Hỏi lại BA", "tra-qa": "Hỏi lại QA", "thieu-bang-chung": "Thiếu ảnh nghiệm thu, QA kiểm lại",
    "tra-ban-sua": "Đã có bản sửa", "mat-may": "Mất kết nối máy", "nghiem-thu-dat": "Nghiệm thu đạt", "khong-dat": "Không đạt, sửa lại", "da-tao-pr": "Đã có PR", "ci-loi": "CI không đạt", "bat-dau-merge": "Bắt đầu merge",
    "da-merge": "Đã merge và triển khai", "merge-loi": "Merge có vấn đề", "kiem-dat": "Trang thật đã đúng", "kiem-khong-dat": "Trang thật chưa đúng", "hoi-owner": "Hỏi Owner", "tra-loi": "Trả lời",
    "uu-tien": "Đổi ưu tiên", "uy-quyen": "Ủy quyền merge", "thu-hoi": "Thu hồi ủy quyền", dung: "Dừng ticket" };
  let data = null, ticket = null, numbers = null, costs = null, costsDays = 7, costsBot = "all", costsAsked = 0, install = null, guide = null, serverGuide = null, ghNotice = null, tgNotice = null, scanNotice = null, scanningGroups = false, reportLink = null, projNotice = null, sysNotice = null;
  let pendingReqs = new Map(); // id -> action label for requests that exceeded 15s
  let listKey = "", bodyKey = "", stepKey = "", stepOf = "github", tgLeft = "", drawn = "", timer = 0, asked = 0, shown = false;

  const chosen = () => Number(/^#agent-team\/([1-9]\d{0,9})$/.exec(location.hash)?.[1]) || null;
  const section = () => {
    if (chosen() !== null) return "tickets";
    const match = /^#agent-team\/(tickets|costs|metrics|projects|machines|telegram|github)$/.exec(location.hash);
    return match ? match[1] : "overview";
  };
  const cardSections = {
    "team-card-setup": "overview", "team-card-system": "overview",
    "team-card-projects": "projects", "team-card-server": "machines", "team-card-machines": "machines",
    "team-card-telegram": "telegram", "team-card-channels": "telegram",
    "team-card-github": "github",
  };
  const when = iso => new Date(iso).toLocaleString("vi-VN", { hour: "2-digit", minute: "2-digit", day: "2-digit", month: "2-digit" });
  const projectName = ma => data.du_an.find(project => project.ma === ma)?.ten || ma;
  const quote = text => element("p", "delivery-quote team-said", text);
  const bullets = lines => { const list = element("ul", "team-bullets"); list.append(...lines.map(line => element("li", "", line))); return list; };
  const line = text => element("p", "", text);
  const cardWithId = (id, title, ...children) => { const c = deliveryCardBlock(title, ...children); c.id = id; return c; };
  const focusCard = id => { const target = $(id); if (target) { target.scrollIntoView({ block: "start" }); target.querySelector("button")?.focus({ preventScroll: true }); } };
  const jumpTo = id => {
    const dest = onlyAgentTeam() ? cardSections[id] : null;
    if (dest && section() !== dest) {
      location.hash = dest === "overview" ? "#agent-team" : "#agent-team/" + dest;
      setTimeout(() => focusCard(id), 0);
      return;
    }
    focusCard(id);
  };

  // --- decisions ----------------------------------------------------------------
  /** `spec`: { title, ok, action, body, payload, clearSecret }. Nothing is sent before the Owner has confirmed. */
  function decide(spec) {
    const id = spec.id ?? null, seen = id === null ? null : ticket.da_xem, askNow = typeof spec.action === "function" ? true : alwaysAsk.includes(spec.action);
    openDeliveryDialog({ payload: () => ({}), ...spec, done: undefined, askPassword: askNow, ticket: askNow ? null : id ?? 0, revision: null, // null always asks for the password
      accepted: reply => {
        if (reply?.result?.dang_lam && reply.result.ma_yeu_cau) {
          pendingReqs.set(reply.result.ma_yeu_cau, spec.title);
          sysNotice = reply.result.thong_bao || "Đang làm, kết quả sẽ hiện trên trang.";
        }
        spec.done?.(reply);
        void load().then(() => { if (spec.show && shown) jumpTo(spec.show); });
        return "";
      },
      send: async password => {
        const action = typeof spec.action === "function" ? spec.action() : spec.action;
        const payloadData = spec.payload?.() ?? {};
        // Clear any password/token input immediately upon submit before awaiting network response.
        spec.clearSecret?.();
        const response = await request("/api/agent-team/commands", { method: "POST", headers: { "Content-Type": "application/json", "X-CSRF-Token": data.csrf_token },
          body: JSON.stringify({ action, id, seen, data: payloadData, confirm_password: password }) });
        if (response?.status === 409) void load();
        return response;
      } });
  }

  /** What the full authority is, in the same words wherever it is given. */
  const fullMeans = () => [bullets(["Bot Orca được duyệt đề xuất, chọn máy và trả lời câu hỏi của các bot. Hệ thống tự merge và triển khai khi QA và CI đều đạt.",
    "Nếu thư không gửi được hoặc bot im lặng 10 phút, bạn sẽ quyết việc đang chờ duyệt hoặc trả lời. Điều phối có thể tự chọn máy.",
    "Sau hai lần chuyển, chỉ máy cũ được nhận lại việc. Nếu máy bận, ticket sẽ chờ. Nếu máy không dùng được hoặc hết lượt sửa, bạn quyết cách làm tiếp."]),
    line("Nếu đề xuất đã được duyệt lúc bạn cấp quyền hoặc được duyệt sau đó, quyền sẽ hết khi tiêu chí đổi hoặc người gửi bổ sung, kể cả khi DEV đã lập lại đề xuất."),
    line("Bạn có thể thu hồi bất cứ lúc nào. Quyền cũng hết khi dừng ticket, merge xong hoặc gặp sự cố khi merge.")];

  function actions(t) {
    const list = [], id = t.id, name = "#" + t.so, add = (action, label, style, spec) => list.push(deliveryButton(label, style, () => decide({ id, action, title: label + " · " + name, ok: label, ...spec() }), "team-" + action + (label === "Ủy quyền toàn bộ" ? "-toan-bo" : "")));
    const open = !["hoan-thanh", "da-dung"].includes(t.trang_thai);
    const reason = label => ({ body: [line(name + " " + t.tieu_de), dialogField(label, textArea("why", "", 2000, true))], payload: () => ({ ly_do: fieldValue("why") }) });
    if (t.trang_thai === "cho-duyet") {
      add("duyet", "Duyệt đề xuất", "delivery-primary", () => ({ body: [line(name + " " + t.tieu_de), line("DEV chỉ được sửa các tệp sau:"), bullets(t.de_xuat.tep), line(t.uy_quyen === FULL ? "Ticket này đã được ủy quyền toàn bộ, nên sẽ tự merge khi mọi bước kiểm đều đạt." : "Duyệt chưa cho phép tự merge.")] }));
      add("tra-lai", "Trả lại", "", () => reason("Cần đổi gì"));
    }
    if (["cho-owner", "cho-khach", "da-dung"].includes(t.trang_thai)) add("tra-loi", "Trả lời và cho làm tiếp", "delivery-primary", () => {
      const select = element("select");
      select.name = "to";
      for (const [value, text] of places) {
        if (value === "san-sang" ? t.duyet : value === "dang-lam-ro" || t.tieu_chi?.length) select.append(new Option(text, value));
      }
      const from = ticket.lich_su.findLast(event => event.den === t.trang_thai && event.tu !== event.den)?.du_lieu, model = from?.quota ? textInput("model", "", false) : null;
      select.value = from?.den || (from?.quota || from?.het_luot ? "san-sang" : t.trang_thai === "cho-khach" ? "dang-lam-ro" : select.value);
      if (select.selectedIndex < 0) select.selectedIndex = 0;
      const field = dialogField("Làm tiếp từ đâu", select);
      queueMicrotask(() => wrapControl(select));
      return { body: [line(name + " " + t.tieu_de), field, dialogField("Câu trả lời hoặc chỉ dẫn", textArea("text", "", 4000, false)), model && dialogField("Đổi model (bỏ trống là giữ nguyên)", model)],
        payload: () => ({ den: fieldValue("to"), noi_dung: fieldValue("text"), ...(model && fieldValue("model").trim() ? { model: fieldValue("model").trim() } : {}) }) };
    });
    if (open && t.duyet && !t.uy_quyen && !t.commit_merge) add("uy-quyen", "Ủy quyền merge", t.trang_thai === "cho-merge" ? "delivery-primary" : "", () => ({
      body: [line("Cho phép hệ thống tự merge " + name + (t.pr ? " (PR #" + t.pr + ")" : "") + " khi mọi bước kiểm đều đạt."), line("Merge vào main sẽ tự cập nhật bản prototype. Quyền này chỉ dùng cho ticket này.")] }));
    if (open && t.uy_quyen !== FULL) add("uy-quyen", "Ủy quyền toàn bộ", "", () => ({ body: [line(name + " " + t.tieu_de), ...fullMeans()], payload: () => ({ toan_bo: true }) }));
    if (open && t.uy_quyen) add("thu-hoi", "Thu hồi ủy quyền", "", () => ({ body: [line(name + (t.uy_quyen === FULL ? " sẽ chờ bạn quyết định và merge." : " sẽ chờ bạn merge."))] }));
    if (open) {
      add("uu-tien", "Đổi ưu tiên", "", () => {
        const select = element("select");
        select.name = "level";
        for (const [value, text] of [[1, "1 · Gấp"], [2, "2 · Thường"], [3, "3 · Để sau"]]) select.append(new Option(text, value));
        select.value = String(t.uu_tien);
        queueMicrotask(() => wrapControl(select));
        return { body: [dialogField("Mức ưu tiên của " + name, select)], payload: () => ({ uu_tien: Number(fieldValue("level")) }) };
      });
      add("dung", "Dừng ticket", "delivery-danger", () => reason("Lý do dừng"));
    }
    return list;
  }

  // --- one ticket ---------------------------------------------------------------
  function ticketNodes() {
    const t = ticket.ticket, stopped = ["cho-owner", "da-dung"].includes(t.trang_thai), needsMe = mine(t);
    const came = ticket.lich_su.findLast(event => event.den === t.trang_thai && event.tu !== event.den); // what brought it here
    const before = stopped ? came?.tu : t.trang_thai;
    const head = element("div", "team-head"), current = at[before] ?? 0;
    const known = ticket.lich_su.findLast(event => event.su_kien.startsWith("ro-"))?.su_kien === "ro-viec"; // a task: there is no bug to reproduce
    const titleRow = element("div", "team-title-row");
    titleRow.append(element("h2", "", "#" + t.so + " " + t.tieu_de), element("span", "proj-tag", projectName(t.du_an)));
    head.append(titleRow, renderStepper(known ? labels.filter((_, step) => step !== 1) : labels, [known && current > 1 ? current - 1 : current, t.trang_thai === "hoan-thanh" ? "done" : stopped ? "failed" : tones[t.trang_thai] ? "wait" : "active"]));
    const buttons = element("div", "delivery-actions");
    buttons.append(...actions(t));
    const question = stopped || t.trang_thai === "cho-khach" ? came?.du_lieu.cau_hoi || came?.du_lieu.ly_do : "";
    const decision = element("section", "delivery-card delivery-next");
    decision.id = "team-decision";
    if (needsMe) decision.dataset.who = "me";
    else if (stopped) decision.dataset.tone = "danger";
    else if (t.trang_thai !== "hoan-thanh") decision.dataset.who = "sys";
    const kicker = needsMe ? "Cần bạn quyết định" : t.trang_thai === "hoan-thanh" ? "Đã hoàn thành" : t.trang_thai === "da-dung" ? "Đã dừng" : "Việc tiếp theo";
    decision.append(
      element("span", "delivery-kicker", kicker),
      element("h3", "", "Hiện tại"),
      pairs([["Dự án", projectName(t.du_an)], ["Trạng thái", deliveryTag(t.ten_trang_thai, tones[t.trang_thai] || "run")], ["Ưu tiên", t.uu_tien], ["Độ khó", { de: "Dễ", vua: "Vừa", kho: "Khó" }[t.do_kho] || "Chưa rõ"],
        ["Nguồn", t.nguon === "owner" ? "Owner giao" : t.nguon || "Chưa rõ"], ...(t.may ? [["Máy", t.may], ["Model", t.model]] : []), ...(t.pr ? [["PR", "#" + t.pr]] : []), ["Ủy quyền", t.uy_quyen === FULL ? "Toàn bộ" : t.uy_quyen ? "Tự merge" : "Chưa"]]),
      ...(question ? [quote(question)] : []),
      ...(buttons.childElementCount ? [buttons] : [])
    );
    const contentNodes = [];
    if (t.de_xuat) contentNodes.push(deliveryCardBlock("Đề xuất", element("p", "team-said", t.de_xuat.nguyen_nhan), element("p", "team-said", t.de_xuat.cach_sua), element("p", "agent-note", "Tệp được sửa"), bullets(t.de_xuat.tep),
      ...(t.de_xuat.ke_hoach?.checks?.length ? [element("p", "agent-note", "DEV sẽ kiểm"), bullets(t.de_xuat.ke_hoach.checks)] : [])));
    if (t.tieu_chi) contentNodes.push(deliveryCardBlock("Tiêu chí nghiệm thu", bullets(t.tieu_chi)));
    if (t.noi_dung) contentNodes.push(deliveryCardBlock("Nội dung người gửi", quote(t.noi_dung)));
    if (ticket.tien_do) {
      const panel = element("div"), work = ticket.tien_do, trace = renderTrace(panel, work, "team");
      panel.append(element("p", "agent-note", [work.model, work.last_detail || work.last_action, work.error].filter(Boolean).join(" · ")), ...(trace ? [trace] : []));
      contentNodes.push(deliveryCardBlock(work.status === "running" ? "Agent đang làm" : "Lần làm gần nhất", panel));
    }
    const history = element("ol", "team-rows");
    for (const event of [...ticket.lich_su].reverse()) {
      const row = element("li"), text = event.du_lieu.cau_hoi || event.du_lieu.ly_do || event.du_lieu.noi_dung || event.du_lieu.bang_chung || "", order = event.du_lieu.lenh, what = element("div", "team-name");
      const action = event.su_kien === "uy-quyen" && event.du_lieu.toan_bo ? "Ủy quyền toàn bộ"
        : event.su_kien === "mat-may" && event.du_lieu.con_noi ? "Chủ động chuyển máy" : said[event.su_kien] || event.su_kien;
      what.append(element("div", "", event.ten_vai + ": " + action), ...[text, order && "Theo lệnh của bạn: “" + order + "”"].filter(Boolean).map(note => element("div", "agent-note team-said", note)));
      row.append(what, element("span", "agent-note", when(event.luc)));
      history.append(row);
    }
    contentNodes.push(deliveryCardBlock("Lịch sử", history));
    if (onlyAgentTeam()) {
      const grid = element("div", "team-ticket-grid"), content = element("div", "ticket-content");
      content.append(...contentNodes);
      grid.append(decision, content);
      return [head, grid];
    }
    return [head, decision, ...contentNodes];
  }

  // --- helpers ------------------------------------------------------------------
  function svgIcon(paths, size = 16) {
    const ns = document.querySelector("svg")?.namespaceURI;
    if (!ns) return null;
    const svg = document.createElementNS(ns, "svg");
    for (const [k, v] of [["width", String(size)], ["height", String(size)], ["viewBox", "0 0 24 24"], ["stroke", "currentColor"],
      ["stroke-width", "1.75"], ["fill", "none"], ["stroke-linecap", "round"], ["stroke-linejoin", "round"], ["aria-hidden", "true"]]) {
      svg.setAttribute(k, v);
    }
    for (const item of paths) {
      const node = document.createElementNS(ns, item.tag || "path");
      for (const [k, v] of Object.entries(item)) if (k !== "tag") node.setAttribute(k, v);
      svg.append(node);
    }
    return svg;
  }

  function infoButton(ariaLabel, run, key) {
    const btn = deliveryButton("", "team-info", run, key);
    btn.title = ariaLabel;
    btn.setAttribute("aria-label", ariaLabel);
    const icon = svgIcon([
      { tag: "circle", cx: "12", cy: "12", r: "9" },
      { d: "M12 16v-4" },
      { d: "M12 8h.01" },
    ], 16);
    if (icon) btn.append(icon);
    else btn.textContent = "i";
    return btn;
  }
  const rows = (items, make) => { const list = element("ul", "team-rows"); for (const item of items) { const row = element("li"); row.append(...make(item).filter(Boolean)); list.append(row); } return list; };
  const nameOf = (text, note) => { const node = element("div", "team-name"); node.append(element("div", "", text), ...(note ? [element("div", "agent-note", note)] : [])); return node; };
  const part = (title, ...nodes) => { const node = element("section"); node.append(element("p", "agent-note", title), ...nodes.filter(Boolean)); return node; };

  /** Parse one command line into argv with single/double quotes, without invoking a shell. */
  function parseCommandLine(raw) {
    const args = [];
    let current = "", q = null, has = false;
    for (let i = 0; i < raw.length; i++) {
      const ch = raw[i];
      if (q) {
        if (ch === "\\" && q === '"' && i + 1 < raw.length && ['"', "\\"].includes(raw[i + 1])) { current += raw[++i]; has = true; }
        else if (ch === q) q = null;
        else { current += ch; has = true; }
      } else if (ch === '"' || ch === "'") { q = ch; has = true; }
      else if (/\s/.test(ch)) { if (has) { args.push(current); current = ""; has = false; } }
      else { current += ch; has = true; }
    }
    if (q) throw new Error("Lệnh có dấu nháy chưa đóng: " + raw);
    if (has) args.push(current);
    return args;
  }
  const formatCommandLine = argv => (argv || []).map(arg => /\s|["']/.test(arg) ? '"' + arg.replaceAll("\\", "\\\\").replaceAll('"', '\\"') + '"' : arg).join(" ");

  /** The address comes from the server, and only GitHub or Telegram becomes an external link. */
  const externalLink = (url, fallbackText = "trang cài đặt của GitHub") => {
    const parsed = URL.canParse(url) ? new URL(url) : {};
    if (parsed.protocol !== "https:" || !["github.com", "t.me", "my.telegram.org"].includes(parsed.host) || parsed.username) return element("span", "", fallbackText);
    const a = element("a", "", url);
    a.href = url;
    a.target = "_blank";
    a.rel = "noopener noreferrer";
    return a;
  };

  /** Clickable "i" buttons sharing one collapsible help panel placed below the active field's label row. */
  function fieldHelp(panelId, ariaLabel, contentNodes) {
    const panel = element("section", "team-guide"), closeRow = element("div", "delivery-actions"), buttons = [];
    panel.id = panelId;
    panel.hidden = true;
    panel.setAttribute("aria-label", ariaLabel);
    let opener = null, escStop = null;
    const sync = () => { for (const btn of buttons) btn.setAttribute("aria-expanded", String(btn === opener)); };
    const unbind = () => { escStop?.abort(); escStop = null; };
    const close = (refocus = false) => {
      if (!opener) return;
      const back = opener;
      opener = null;
      panel.hidden = true;
      unbind();
      sync();
      if (refocus && back.isConnected) back.focus({ preventScroll: true });
    };
    const bindEsc = () => {
      unbind();
      const host = panel.closest("dialog") || document;
      escStop = new AbortController();
      const { signal } = escStop;
      const stop = event => { event.preventDefault(); event.stopImmediatePropagation(); close(true); };
      host.addEventListener("keydown", event => { if (event.key === "Escape" && opener) stop(event); }, { capture: true, signal });
      if (host.tagName === "DIALOG") {
        host.addEventListener("cancel", event => { if (opener) stop(event); }, { capture: true, signal });
        host.addEventListener("close", unbind, { once: true, signal });
      }
    };
    const toggle = (btn, head) => {
      if (opener === btn) return close(true);
      opener = btn;
      head.after(panel);
      panel.hidden = false;
      bindEsc();
      sync();
    };
    closeRow.append(deliveryButton("Đóng hướng dẫn", "", () => close(true), panelId + "-close"));
    panel.append(...contentNodes, closeRow);
    return (field, key) => {
      const label = field.querySelector("label"), head = element("div", "team-field-head");
      const btn = infoButton(ariaLabel, () => toggle(btn, head), key);
      btn.setAttribute("aria-expanded", "false");
      btn.setAttribute("aria-controls", panelId);
      buttons.push(btn);
      head.append(label, btn);
      field.prepend(head);
      if (buttons.length === 1) head.after(panel);
      return field;
    };
  }

  // --- setup checklist & system health ------------------------------------------
  function setupChecklistNode() {
    const sup = data.bo_chay || { chay: false, bot: {} };
    const caiDat = data.cai_dat || { ket_noi: [], bao_cao: null };
    const gh = data.github || { ds: [], du_an: [] };
    const validProjects = (data.du_an || []).filter(p => !p.loi), conns = caiDat.ket_noi || [];
    const activeConns = (caiDat.ket_noi || []).filter(c => !c.loi || c.cho_den);
    const hasGitHub = (gh.ds || []).some(a => a.trang_thai === "ok") || (gh.du_an || []).some(p => p.trang_thai === "ok") || (sup.routes_du_an || []).length > 0;
    const hasMachine = (data.may_tram?.ds || []).some(m => m.trang_thai === "san-sang") || (data.may || []).some(m => m.noi);

    const items = [
      { id: "bo-chay", ten: "Bộ chạy", bat_buoc: true, xong: Boolean(sup.chay),
        thieu: data.chua_khoi_tao ? "Bộ chạy Agent system chưa chạy lần nào trên máy chủ." : "Bộ chạy Agent system chưa chạy trên máy chủ.",
        nut: "Xem tình trạng", mo: () => jumpTo("team-card-system") },
      { id: "github", ten: "GitHub", bat_buoc: true, xong: hasGitHub,
        thieu: "Chưa kết nối tài khoản GitHub để đọc và gửi mã nguồn.",
        nut: "Kết nối GitHub", mo: () => connectGitHub() },
      { id: "du-an", ten: "Dự án", bat_buoc: true, xong: validProjects.length > 0,
        thieu: "Chưa có hồ sơ dự án hợp lệ nào.",
        nut: "Thêm dự án", mo: () => openProjectDialog(null) },
      { id: "telegram", ten: "Telegram", bat_buoc: true, xong: activeConns.length > 0,
        thieu: conns.length ? "Kết nối Telegram đang lỗi. Xem thẻ Telegram." : "Chưa kết nối tài khoản Telegram.",
        nut: conns.length ? "Xem lỗi" : "Kết nối tài khoản", mo: () => conns.length ? jumpTo("team-card-telegram") : openAccountDialog(null) },
      { id: "kenh", ten: "Kênh", bat_buoc: true, xong: (data.kenh || []).some(c => c.bat),
        thieu: "Chưa gán và bật kênh nhận tin nào cho Listener.",
        nut: "Gán kênh", mo: () => validProjects.length ? decide({ id: null, ...channelSpec(null) }) : jumpTo("team-card-channels") },
      { id: "bao-cao", ten: "Nơi nhận báo cáo", bat_buoc: false, xong: Boolean(caiDat.bao_cao?.den),
        thieu: "Chưa chọn cuộc trò chuyện nhận báo cáo cho Owner.",
        nut: "Chọn nơi nhận", mo: () => activeConns.length ? openReportChooseDialog() : jumpTo("team-card-telegram") },
      { id: "models", ten: "Model AI", bat_buoc: true, xong: sup.co_models === true,
        thieu: onlyAgentTeam()
          ? (sup.chay ? "Chưa có tệp cấu hình model AI hợp lệ. " : "Cần bộ chạy để kiểm tra cấu hình model AI. ") + "Model đang được chọn ở trang Admin của hệ cũ."
          : (sup.chay ? "Chưa có tệp cấu hình model AI hợp lệ." : "Cần bộ chạy để kiểm tra cấu hình model AI."),
        xongText: onlyAgentTeam() ? "Đã sẵn sàng. Model đang được chọn ở trang Admin của hệ cũ." : "Đã sẵn sàng.",
        nut: onlyAgentTeam() ? null : "Mở AI & Provider", mo: onlyAgentTeam() ? null : () => { location.hash = "#secrets/models"; } },
      { id: "may-tram", ten: "Máy trạm", bat_buoc: false, xong: hasMachine,
        thieu: "Chưa có máy trạm sẵn sàng nhận việc sửa mã.",
        nut: "Thêm máy trạm", mo: () => data.may_tram?.cong?.chay ? addMachine() : jumpTo("team-card-machines") },
    ];

    const doneCount = items.filter(item => item.xong).length;
    const missingRequired = items.filter(item => item.bat_buoc && !item.xong).length;
    const missingOptional = items.filter(item => !item.bat_buoc && !item.xong).length;
    const list = rows(items, item => [
      nameOf(item.ten, item.xong ? (item.xongText || "Đã sẵn sàng.") : item.thieu),
      deliveryTag(item.bat_buoc ? "Bắt buộc" : "Nên có", item.bat_buoc ? "idle" : "idle"),
      deliveryTag(item.xong ? "Xong" : "Còn thiếu", item.xong ? "ok" : item.bat_buoc ? "need" : "hold"),
      !item.xong && item.nut ? deliveryButton(item.nut, item.bat_buoc ? "delivery-primary" : "", item.mo, "team-setup-" + item.id) : null,
    ]);

    if (missingRequired === 0 && missingOptional === 0) {
      const box = element("details", "team-setup-compact");
      box.dataset.key = "team-setup-done";
      box.append(element("summary", "", "Cài đặt: Đã đủ (" + doneCount + "/" + items.length + ")"), list);
      return cardWithId("team-card-setup", "Cài đặt", box);
    }
    const summaryText = missingRequired
      ? "Còn thiếu " + missingRequired + " mục bắt buộc" + (missingOptional ? " và " + missingOptional + " mục nên có." : ".")
      : "Các mục bắt buộc đã đủ. Còn " + missingOptional + " mục nên có.";
    return cardWithId("team-card-setup", "Cài đặt", line(summaryText), list);
  }

  const serverSystems = { macos: "macOS", linux: "Linux" };

  async function openServerGuide(he, where = "server") {
    serverGuide = { he, where };
    draw();
    let next;
    try {
      const response = await request("/api/agent-team/server-guide/" + he);
      if (!response) return;
      if (!response.ok) throw new Error();
      next = { he, where, muc: (await response.json()).muc };
    } catch { next = { he, where, failed: true }; }
    if (serverGuide?.he !== he || serverGuide?.where !== where || !data) return;
    serverGuide = next;
    draw();
  }

  function serverGuideNode() {
    const panel = element("section", "team-guide"), head = element("div", "delivery-actions team-choices");
    head.append(...Object.entries(serverSystems).map(([he, text]) => {
      const button = deliveryButton(text, "", () => { void openServerGuide(he, serverGuide.where); }, "team-server-guide-" + he);
      button.setAttribute("aria-pressed", String(serverGuide.he === he));
      return button;
    }), deliveryButton("Đóng hướng dẫn", "", () => { serverGuide = null; draw(); }, "team-server-guide-close"));
    panel.append(element("h3", "", "Hướng dẫn cài máy chủ " + serverSystems[serverGuide.he]), head);
    if (!serverGuide.muc) {
      panel.append(line(serverGuide.failed ? "Chưa tải được hướng dẫn cài máy chủ. Bấm lại tên hệ điều hành để thử lại." : "Đang tải…"));
      return panel;
    }
    const steps = element("ol", "team-steps");
    for (const step of serverGuide.muc) {
      const item = element("li"), title = element("div", "team-line");
      title.append(element("strong", "", step.so + ". " + step.ten));
      item.append(title, ...step.loi.map(line));
      for (const { cho, lenh } of step.lenh) item.append(element("p", "agent-note", cho), secretCommand(lenh));
      steps.append(item);
    }
    panel.append(steps);
    return panel;
  }

  function systemNode() {
    const sup = data.bo_chay || { chay: false, bot: {} };
    const caiDat = data.cai_dat || {};
    const restartConfirm = (bot, label) => decide({
      id: null, action: "he-chay-lai", title: "Chạy lại " + label, ok: "Chạy lại",
      body: [line(label + " sẽ được dừng sạch rồi khởi động lại. Việc đang làm đã được lưu và sẽ tự làm tiếp từ bước gần nhất.")],
      payload: () => ({ bot }),
      done: reply => {
        if (reply?.result?.da_chay_lai) sysNotice = "Đã chạy lại " + label + ".";
      },
    });
    const headParts = [
      data.chua_khoi_tao
        ? line("Bộ chạy Agent system chưa chạy lần nào trên máy chủ. Hãy khởi động bộ chạy để tạo dữ liệu và bắt đầu cài đặt.")
        : line(sup.chay
          ? "Bộ chạy đang hoạt động" + (sup.nhip ? " · nhịp gần nhất lúc " + when(sup.nhip) : "") + "."
          : "Bộ chạy Agent system chưa chạy trên máy chủ (nhịp đã quá 15 giây hoặc chưa khởi động)."),
    ];
    if (caiDat.loi) headParts.push(quote(caiDat.loi));
    if (sysNotice) headParts.push(element("p", "agent-note team-said", sysNotice));

    const entries = Object.entries(sup.bot || {});
    const listNode = entries.length ? rows(entries, ([ma, info]) => {
      const [label, tone] = procStates[info.trang_thai] || [info.trang_thai || "Không rõ", "idle"];
      const meta = [
        info.tu ? "chạy từ " + when(info.tu) : "",
        info.so_lan_chay_lai ? "chạy lại " + info.so_lan_chay_lai + " lần" : "chưa chạy lại lần nào",
      ].filter(Boolean).join(" · ");
      const about = nameOf(botNames[ma] || ma, meta);
      if (info.loi_gan_nhat) about.append(element("div", "agent-note team-said", "Lỗi gần nhất: " + info.loi_gan_nhat));
      return [about, deliveryTag(label, tone), sup.chay ? deliveryButton("Chạy lại", "", () => restartConfirm(ma, botNames[ma] || ma), "team-sys-restart-" + ma) : null];
    }) : null;

    const openInSystem = serverGuide?.where === "system";
    const actionsBar = element("div", "delivery-actions team-choices");
    if (sup.chay && entries.length) actionsBar.append(deliveryButton("Chạy lại tất cả", "", () => restartConfirm("tat-ca", "tất cả bot"), "team-sys-restart-all"));
    const guideBtn = deliveryButton("Hướng dẫn cài máy chủ", "", () => { if (openInSystem) { serverGuide = null; draw(); } else void openServerGuide("macos", "system"); }, "team-server-guide");
    guideBtn.setAttribute("aria-expanded", String(openInSystem));
    actionsBar.append(guideBtn);

    return cardWithId("team-card-system", "Tình trạng hệ thống", ...headParts, listNode, actionsBar, openInSystem && serverGuideNode());
  }

  // --- telegram & reports -------------------------------------------------------
  function openTelegramDialog(existingName) {
    const isEdit = Boolean(existingName);
    const nameInput = textInput("tg-name", existingName || "", true);
    nameInput.maxLength = 31;
    nameInput.readOnly = isEdit;
    const tokenInput = textInput("tg-token", "", true);
    tokenInput.type = "password";
    tokenInput.autocomplete = "off";
    tokenInput.maxLength = 500;
    const bodyNodes = [
      line(isEdit
        ? "Dán token mới của đúng bot này. Muốn dùng bot khác thì thêm một kết nối với tên mới."
        : "Tạo bot riêng cho hệ này ở @BotFather, rồi dán token vào đây. Hệ thống kiểm tra bot trước khi lưu."),
      dialogField("Tên kết nối (chữ thường, số, gạch ngang)", nameInput),
      dialogField("Token bot Telegram (từ @BotFather)", tokenInput),
    ];
    decide({
      id: null,
      action: "ket-noi-them",
      title: isEdit ? "Thay token: " + existingName : "Dùng bot Telegram",
      ok: "Lưu kết nối",
      body: bodyNodes,
      payload: () => ({
        ten: fieldValue("tg-name").trim(),
        token: fieldValue("tg-token").trim(),
      }),
      clearSecret: () => { tokenInput.value = ""; },
      done: reply => {
        const r = reply?.result;
        if (!r || r.dang_lam) return;
        tgNotice = "Đã lưu kết nối " + r.ten + (r.ten_bot ? " (@" + r.ten_bot + ")" : "") + "."
          + (r.huong_dan_privacy ? " " + r.huong_dan_privacy : "");
      },
    });
  }

  const isAccount = c => c?.loai === "telegram-user";
  const callName = c => c.ten_bot ? "@" + c.ten_bot : c.ten_hien || (isAccount(c) ? "không có username" : "chưa rõ tên bot");
  const tgLogin = () => data?.cai_dat?.dang_nhap_telegram || null;

  /** The first step of a login. It asks for the password of Admin, the steps after it belong to `phien`. */
  function openAccountDialog(existingName) {
    if (tgLogin()) return openStep("telegram"); // the login that waits, not a second one
    const hidden = (name, limit) => { const input = textInput(name, "", true); input.type = "password"; input.maxLength = limit; return input; };
    const taken = (data.cai_dat?.ket_noi || []).some(c => c.ten === "telegram");
    const nameInput = textInput("tk-name", existingName || (taken ? "" : "telegram"), true), idInput = textInput("tk-id", "", true, true), hashInput = hidden("tk-hash", 64), phoneInput = hidden("tk-phone", 30);
    nameInput.maxLength = 31;
    nameInput.readOnly = Boolean(existingName);
    phoneInput.inputMode = "tel";
    const steps = element("ol", "team-bullets"), firstStep = element("li");
    firstStep.append("Mở ", externalLink(data.cai_dat?.trang_api_telegram, "trang my.telegram.org"), ", nhập số điện thoại của tài khoản sẽ dùng (có mã quốc gia, ví dụ +84), rồi bấm Next để sang ô nhập mã.");
    steps.append(firstStep, ...[
      "Nhập mã xác nhận để vào trang chính. Mã thường tới trong ứng dụng Telegram, không phải tin nhắn SMS. Đây chưa phải mã đăng nhập ở bước sau của trang này.",
      "Bấm “API development tools”.",
      "Lần đầu sẽ hiện mẫu “Create new application”. Điền App title (tên bất kỳ, ví dụ Agent system) và Short name (chữ và số không dấu, viết liền, ví dụ agentsystem). URL có thể để trống. Platform chọn Desktop. Bấm “Create application” để hiện hai giá trị.",
      "Chép “App api_id” (một dãy số) và “App api_hash” (32 ký tự) vào hai ô api_id và api_hash trên trang này.",
    ].map(text => element("li", "", text)));
    const apiHelp = fieldHelp("team-tk-api-guide", "Cách lấy api_id và api_hash", [
      line("Làm trên trình duyệt bất kỳ, nhớ cầm sẵn điện thoại đang đăng nhập tài khoản Telegram sẽ dùng."),
      steps,
      element("p", "agent-note", "Mỗi số điện thoại chỉ có một api_id. Đã tạo trước đây thì bước 3 hiện luôn hai giá trị, dùng lại được."),
      element("p", "agent-note", "Giữ kín api_hash như mật khẩu: Telegram không cho thu hồi. Không gửi qua chat hay chụp màn hình có nó."),
    ]);
    decide({
      id: null,
      action: "tk-them",
      title: existingName ? "Đăng nhập lại: " + existingName : "Kết nối tài khoản Telegram",
      ok: "Gửi mã đăng nhập",
      body: [
        bullets(["Telegram coi đây là một thiết bị đăng nhập mới.", "Hệ thống chỉ lưu tin của nhóm bạn đã gán.", "Telegram có thể hạn chế tài khoản gửi tự động quá nhiều."]),
        dialogField("Tên kết nối (chữ thường, số, gạch ngang)", nameInput),
        element("p", "agent-note", "Chưa có api_id và api_hash? Bấm nút i để xem từng bước."),
        apiHelp(dialogField("api_id", idInput), "team-tk-id-info"),
        apiHelp(dialogField("api_hash", hashInput), "team-tk-hash-info"),
        dialogField("Số điện thoại, có mã quốc gia (ví dụ +84)", phoneInput),
      ],
      payload: () => ({ ten: nameInput.value.trim(), api_id: idInput.value.trim(), api_hash: hashInput.value.trim(), so: phoneInput.value.trim() }),
      clearSecret: () => { hashInput.value = phoneInput.value = ""; },
      done: reply => {
        const step = reply?.result;
        if (!step?.phien) return;
        tgNotice = null;
        data.cai_dat.dang_nhap_telegram = { ...step, loi: null }; // until the next answer of the server
        openStep("telegram");
      },
    });
  }

  /** A step of the login that is going on. It needs no password: the server knows it by `phien`. */
  async function loginCommand(action, payload) {
    try {
      const response = await request("/api/agent-team/commands", { method: "POST", headers: { "Content-Type": "application/json", "X-CSRF-Token": data.csrf_token },
        body: JSON.stringify({ action, id: null, seen: null, data: payload }) });
      if (!response) return { loi: "" };
      const reply = await response.json();
      return response.ok ? reply.result || {} : { loi: reply.message || "Máy chủ đang bận. Hãy thử lại." };
    } catch { return { loi: "Chưa gửi được. Hãy thử lại." }; }
  }

  function accountForm(login) {
    const code = login.buoc === "ma", form = element("form"), input = textInput("tk-step", "", true), error = element("p", "delivery-error"), send = element("button", "action-btn delivery-primary", code ? "Gửi mã" : "Gửi mật khẩu"), foot = element("div", "delivery-actions");
    form.autocomplete = "off";
    input.type = "password";
    input.maxLength = code ? 20 : 300;
    if (code) input.inputMode = "numeric";
    error.id = "team-step-error";
    error.setAttribute("role", "alert");
    input.setAttribute("aria-describedby", error.id);
    send.type = "submit";
    foot.append(send);
    const left = element("p", "agent-note");
    left.id = "team-step-left";
    form.append(line(code ? "Telegram vừa gửi mã đăng nhập cho số có 2 số cuối " + login.so_cuoi + ". Mã thường tới trong ứng dụng Telegram." : "Tài khoản này có mật khẩu hai lớp. Nhập mật khẩu đó để xong."), left,
      dialogField(code ? "Mã đăng nhập Telegram" : "Mật khẩu hai lớp", input), error, foot);
    form.addEventListener("submit", async event => {
      event.preventDefault();
      if (send.disabled) return;
      const typed = input.value;
      input.value = "";
      send.disabled = true;
      setStatus(error, "Đang chờ Telegram trả lời…");
      const r = await loginCommand(code ? "tk-ma" : "tk-mat-khau", code ? { phien: login.phien, ma: typed } : { phien: login.phien, mat_khau: typed });
      if (!data) return; // logged out of Admin
      if (r.dang_lam) pendingReqs.set(r.ma_yeu_cau, "Đăng nhập Telegram");
      else if (r.buoc === "xong") {
        tgNotice = "Đã kết nối tài khoản " + r.ten + " (" + callName({ ...r, loai: "telegram-user" }) + "). Nhóm của tài khoản sẽ hiện ở thẻ Kênh khi có tin mới.";
        leaveStep();
        data.cai_dat.dang_nhap_telegram = null;
      } else if (r.buoc) data.cai_dat.dang_nhap_telegram = { ...login, buoc: r.buoc, loi: null };
      await load();
      if (r.buoc === "xong") { if (shown) jumpTo("team-card-telegram"); return; }
      if (!form.isConnected) { if (r.loi && !tgLogin()) paintEnd(r.loi); return; } // the step is over
      setStatus(error, r.loi || (r.dang_lam ? "Telegram trả lời chậm. Trang tự cập nhật khi xong." : ""));
      send.disabled = false;
      input.focus({ preventScroll: true });
    });
    return form;
  }

  const paintEnd = why => {
    if (!stepBox.open || stepOf !== "telegram") return;
    $("team-step-body").replaceChildren(quote(why), deliveryButton("Đăng nhập lại từ đầu", "", () => { leaveStep(); openAccountDialog(null); }, "team-step-again"));
  };
  function paintAccount() {
    const login = tgLogin(), key = login ? login.phien + login.buoc : "end";
    $("team-step-cancel").hidden = !login;
    if (key !== stepKey) {
      stepKey = key;
      if (!login) return paintEnd("Lượt đăng nhập đã kết thúc hoặc hết hạn. Xem kết quả ở thẻ Telegram.");
      $("team-step-body").replaceChildren(accountForm(login));
      setStatus($("team-step-error"), login.loi || "");
      $("delivery-field-tk-step").focus({ preventScroll: true });
    }
    if (login) setText($("team-step-left"), "Còn khoảng " + Math.max(1, Math.ceil((login.het_han - Date.now()) / 60000)) + " phút.");
  }
  /** Closed by the Owner: this login is not opened by itself again, only by its button. */
  function leaveStep() {
    if (stepOf === "telegram") { tgLeft = tgLogin()?.phien || tgLeft; $("team-step-body").replaceChildren(); }
    stepBox.close();
  }
  async function stopAccount() {
    const phien = tgLogin()?.phien;
    leaveStep();
    if (!phien) return;
    const r = await loginCommand("tk-huy", { phien });
    tgNotice = r.loi || "Đã hủy đăng nhập Telegram.";
    void load();
  }

  function openReportChooseDialog() {
    const conns = (data.cai_dat?.ket_noi || []).filter(c => c.ten_bot || isAccount(c));
    const select = element("select");
    select.name = "report-conn";
    for (const c of conns) select.append(new Option(c.ten + " (" + callName(c) + ")", c.ten));
    queueMicrotask(() => wrapControl(select));
    decide({
      id: null,
      action: "bao-cao-chon",
      title: "Chọn nơi nhận báo cáo",
      ok: "Tạo mã",
      show: "team-card-telegram", // where the link is
      body: [
        line("Máy chủ tạo một mã dùng một lần (hết hạn sau 15 phút). Bạn gửi mã đó từ tài khoản Telegram dùng hằng ngày, và báo cáo sẽ tới tài khoản ấy."),
        conns.length > 1 ? dialogField("Gửi qua kết nối", select) : conns.length === 1 ? line("Báo cáo gửi qua: " + conns[0].ten + " (" + callName(conns[0]) + ").") : line("Cần kiểm tra kết nối Telegram trước khi chọn nơi nhận báo cáo."),
      ],
      payload: () => ({ ket_noi: conns.length > 1 ? fieldValue("report-conn") : conns[0]?.ten || "" }),
      done: reply => {
        const r = reply?.result;
        if (r?.url || r?.ma) {
          reportLink = { url: r.url, ma: r.ma, het_han: r.het_han, ket_noi: r.ket_noi };
          tgNotice = null;
        }
      },
    });
  }

  function openReportHourDialog(currentHour) {
    const select = element("select");
    select.name = "report-hour";
    for (let h = 0; h < 24; h++) select.append(new Option(String(h).padStart(2, "0") + ":00 (giờ Việt Nam)", String(h)));
    select.value = String(Number.isInteger(currentHour) ? currentHour : 18);
    queueMicrotask(() => wrapControl(select));
    decide({
      id: null,
      action: "bao-cao-gio",
      title: "Đổi giờ gửi báo cáo",
      ok: "Lưu giờ gửi",
      body: [line("Báo cáo ngày và báo cáo Chủ nhật sẽ gửi theo giờ Việt Nam."), dialogField("Giờ gửi", select)],
      payload: () => ({ gio: Number(fieldValue("report-hour")) }),
      done: reply => {
        if (reply?.result?.bao_cao) tgNotice = "Đã đặt giờ gửi báo cáo lúc " + String(reply.result.bao_cao.gio).padStart(2, "0") + ":00.";
      },
    });
  }

  function telegramNode() {
    const caiDat = data.cai_dat || { ket_noi: [], bao_cao: null, bao_cao_dang_cho: null };
    const conns = caiDat.ket_noi || [];
    const baoCao = caiDat.bao_cao;
    // Clear one-time report link once confirmed or expired.
    if (reportLink && (baoCao?.den && !caiDat.bao_cao_dang_cho || Date.now() >= reportLink.het_han)) reportLink = null;

    const topActions = element("div", "delivery-actions team-choices");
    topActions.append(deliveryButton(tgLogin() ? "Tiếp tục đăng nhập Telegram" : "Kết nối tài khoản Telegram", "delivery-primary", () => openAccountDialog(null), "team-tk-add"),
      deliveryButton("Dùng bot thay thế", "", () => openTelegramDialog(null), "team-tg-add"));

    const connList = conns.length ? rows(conns, c => {
      const real = isAccount(c), who = c.ten_bot ? "@" + c.ten_bot : callName(c);
      const meta = [real ? "Tài khoản thật" : "Bot", real && c.ten_bot && c.ten_hien ? c.ten_hien : "", who, real && c.so_cuoi ? "số điện thoại có 2 số cuối " + c.so_cuoi : "", c.kiem_luc ? "kiểm lúc " + when(c.kiem_luc) : ""].filter(Boolean).join(" · ");
      const about = nameOf(c.ten, meta);
      if (c.loi) about.append(element("div", "agent-note team-said", "Lỗi: " + c.loi));
      if (c.cho_den) about.append(element("div", "agent-note team-said", "Telegram yêu cầu chờ đến " + when(c.cho_den) + ". Hệ thống tự gửi tiếp sau đó."));
      if (c.quyen_doc_nhom === false) about.append(element("div", "agent-note team-said", "Privacy đang bật: mở @BotFather, gửi /setprivacy chọn Disable rồi thêm lại bot vào nhóm."));
      const tag = c.cho_den ? deliveryTag("Đang chờ Telegram", "hold") : c.loi ? deliveryTag("Lỗi", "danger") : c.quyen_doc_nhom === false ? deliveryTag("Privacy đang bật", "hold") : deliveryTag("Hoạt động", "ok");
      const checkBtn = deliveryButton("Kiểm tra", "", () => decide({
        id: null, action: "ket-noi-kiem", title: "Kiểm tra kết nối " + c.ten, ok: "Kiểm tra",
        body: [line(real ? "Hỏi Telegram xem tài khoản " + c.ten + " còn đăng nhập không." : "Kiểm tra token, webhook và quyền đọc nhóm của kết nối " + c.ten + ".")],
        payload: () => ({ ten: c.ten }),
        done: reply => {
          const r = reply?.result;
          if (!r || r.dang_lam) return;
          tgNotice = r.trang_thai === "ok"
            ? "Kết nối " + r.ten + " (" + who + ") hoạt động bình thường." + (r.huong_dan_privacy ? " " + r.huong_dan_privacy : "")
            : "Kết nối " + r.ten + " lỗi: " + r.loi;
        },
      }), "team-tg-check-" + c.ten);
      const swapBtn = real ? deliveryButton("Đăng nhập lại", "", () => openAccountDialog(c.ten), "team-tk-again-" + c.ten) : deliveryButton("Thay token", "", () => openTelegramDialog(c.ten), "team-tg-swap-" + c.ten);
      const removeBtn = deliveryButton("Gỡ", "delivery-danger", () => decide({
        id: null, action: "ket-noi-go", title: "Gỡ kết nối " + c.ten, ok: "Gỡ kết nối",
        body: [line((real ? "Đăng xuất tài khoản khỏi Telegram, xóa tệp phiên của " : "Xóa tệp token của ") + c.ten + ", tắt các kênh thuộc kết nối này và tắt báo cáo nếu đang gửi qua nó.")],
        payload: () => ({ ten: c.ten }),
        done: reply => { tgNotice = "Đã gỡ kết nối " + c.ten + "." + (reply?.result?.huong_dan ? " " + reply.result.huong_dan : ""); },
      }), "team-tg-remove-" + c.ten);
      return [about, tag, checkBtn, swapBtn, removeBtn];
    }) : line("Chưa có kết nối Telegram nào.");

    const reportBtns = element("div", "delivery-actions team-choices");
    if (conns.some(c => c.ten_bot || isAccount(c))) reportBtns.append(deliveryButton("Chọn nơi nhận báo cáo", "", openReportChooseDialog, "team-report-choose"));
    if (baoCao?.den) {
      reportBtns.append(
        deliveryButton("Đổi giờ gửi", "", () => openReportHourDialog(baoCao.gio), "team-report-hour"),
        deliveryButton("Gửi tin thử", "", () => decide({
          id: null, action: "bao-cao-thu", title: "Gửi tin báo cáo thử", ok: "Gửi tin thử",
          body: [line("Gửi một tin thử tới nơi nhận báo cáo hiện tại qua " + baoCao.ket_noi + ".")],
          done: reply => { if (reply?.result?.da_gui) tgNotice = "Đã gửi tin thử tới nơi nhận báo cáo."; },
        }), "team-report-test"),
        deliveryButton("Tắt báo cáo", "delivery-danger", () => decide({
          id: null, action: "bao-cao-tat", title: "Tắt báo cáo", ok: "Tắt báo cáo",
          body: [line("Ngừng gửi báo cáo ngày và tuần tới Telegram.")],
          done: () => { reportLink = null; tgNotice = "Đã tắt báo cáo Telegram."; },
        }), "team-report-off"),
      );
    }

    let reportLinkNode = null;
    const waiting = conns.find(c => c.ten === (reportLink || caiDat.bao_cao_dang_cho)?.ket_noi);
    if (reportLink?.ma) {
      const openLine = element("p", "");
      openLine.append("Từ tài khoản Telegram bạn dùng hằng ngày, gửi đúng mã này cho " + (waiting ? callName(waiting) : reportLink.ket_noi) + ".", ...(reportLink.url ? [" Hoặc mở ", externalLink(reportLink.url, "liên kết Telegram"), " rồi bấm gửi."] : []), " Mã hết hạn sau 15 phút. Trang tự cập nhật khi xong.");
      reportLinkNode = part("Mã xác nhận nơi nhận báo cáo (dùng một lần)", secretCommand(reportLink.ma), openLine);
    } else if (reportLink) {
      const openLine = element("p", "");
      openLine.append("Mở ", externalLink(reportLink.url, "liên kết Telegram"), " trên điện thoại và bấm Start (hết hạn sau 15 phút). Trang tự cập nhật khi xong.");
      reportLinkNode = part("Liên kết xác nhận nơi nhận báo cáo (dùng một lần)", secretCommand(reportLink.url), openLine);
    } else if (caiDat.bao_cao_dang_cho) {
      reportLinkNode = line((isAccount(waiting) ? "Đang chờ bạn gửi mã xác nhận tới " : "Đang chờ bấm Start trên Telegram qua ") + caiDat.bao_cao_dang_cho.ket_noi + " (hết hạn lúc " + when(caiDat.bao_cao_dang_cho.het_han) + ").");
    }

    const reportSummary = baoCao?.den
      ? line("Đang gửi qua " + baoCao.ket_noi + " tới " + (baoCao.ten_den ? baoCao.ten_den + " (" + baoCao.den + ")" : baoCao.den) + ", lúc " + String(baoCao.gio ?? 18).padStart(2, "0") + ":00 giờ Việt Nam.")
      : line("Chưa chọn nơi nhận báo cáo.");

    return cardWithId("team-card-telegram", "Telegram & Báo cáo",
      topActions,
      tgNotice && element("p", "agent-note team-said", tgNotice),
      connList,
      part("Nơi nhận báo cáo cho Owner", reportSummary, reportLinkNode, reportBtns.childElementCount ? reportBtns : null));
  }

  // --- channels & unassigned chats ----------------------------------------------
  async function scanTelegramGroups() {
    try {
      const resp = await request("/api/agent-team/commands", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRF-Token": data.csrf_token },
        body: JSON.stringify({ action: "kenh-quet", id: null, seen: null, data: {} }),
      });
      if (!resp) return { error: "Phiên đăng nhập đã hết." };
      const reply = await resp.json();
      if (!resp.ok) return { error: reply.message || "Không quét được danh sách nhóm." };
      return reply.result || { nhom: [], loi: [] };
    } catch {
      return { error: "Chưa quét được nhóm từ Telegram. Thử lại sau." };
    }
  }

  function channelSpec(channel, seenPlace) {
    const check = (name, label, on) => { const wrap = element("label", "agent-note"), box = element("input"); box.type = "checkbox"; box.id = "delivery-field-" + name; box.checked = on; wrap.append(box, " " + label); return wrap; };
    const id = textInput("channel", channel?.ma || seenPlace?.ma || "", true);
    id.readOnly = Boolean(channel);
    const project = element("select"), known = data.du_an.filter(item => !item.loi);
    project.name = "project";
    for (const item of known) project.append(new Option(item.ten, item.ma));
    if (channel && !known.some(item => item.ma === channel.du_an)) project.prepend(new Option(projectName(channel.du_an), channel.du_an));
    if (channel) project.value = channel.du_an;
    queueMicrotask(() => wrapControl(project));
    const peopleInput = textInput("people", channel?.nguoi_gui?.join(", ") || "", false);

    let groupScanner = null;
    const hasRealAccount = (data.cai_dat?.ket_noi || []).some(isAccount);
    if (!channel && !seenPlace && (hasRealAccount || (data.kenh_thay || []).length)) {
      groupScanner = element("div", "delivery-field");
      const status = element("p", "agent-note");
      status.setAttribute("role", "status");
      status.hidden = true;
      const pickerWrap = element("div", "delivery-field");
      pickerWrap.hidden = true;
      let scanned = (data.kenh_thay || []).map(p => ({ ma: p.ma, ten: p.ten || p.ma, da_gan: false }));
      let filterText = "";

      const renderGroups = () => {
        pickerWrap.replaceChildren();
        if (!scanned.length) { pickerWrap.hidden = true; return; }
        pickerWrap.hidden = false;
        if (scanned.length > 5) {
          const search = element("input", "field");
          search.type = "search";
          search.placeholder = "Tìm nhanh theo tên nhóm…";
          search.value = filterText;
          search.addEventListener("input", () => {
            filterText = search.value.trim().toLowerCase();
            renderList();
          });
          pickerWrap.append(search);
        }
        const fieldset = element("fieldset", "delivery-radios team-messages");
        const legend = element("legend", "", "Chọn nhanh nhóm thực tế");
        fieldset.append(legend);
        const listHost = element("div");
        fieldset.append(listHost);
        const renderList = () => {
          listHost.replaceChildren();
          const shownList = filterText
            ? scanned.filter(g => g.ten.toLowerCase().includes(filterText) || g.ma.toLowerCase().includes(filterText))
            : scanned;
          if (!shownList.length) {
            listHost.append(element("p", "agent-note", "Không thấy nhóm nào khớp từ khóa."));
            return;
          }
          for (const g of shownList) {
            const label = element("label"), radio = element("input");
            radio.type = "radio";
            radio.name = "team-scanned-group";
            radio.value = g.ma;
            radio.checked = id.value.trim() === g.ma;
            radio.addEventListener("change", () => { if (radio.checked) id.value = g.ma; });
            const meta = g.ma + (g.da_gan ? " · đã gán" : "");
            label.append(radio, nameOf(g.ten, meta));
            listHost.append(label);
          }
        };
        renderList();
        pickerWrap.append(fieldset);
      };

      if (hasRealAccount) {
        const scanRow = element("div", "delivery-actions team-choices");
        const scanBtn = deliveryButton("Quét nhóm từ Telegram", "", async () => {
          scanBtn.disabled = true;
          setStatus(status, "Đang quét danh sách nhóm từ tài khoản Telegram…");
          const r = await scanTelegramGroups();
          scanBtn.disabled = false;
          if (r.error) { setStatus(status, r.error); return; }
          if (r.dang_lam) { setStatus(status, r.thong_bao || "Telegram phản hồi chậm, chờ ít giây rồi bấm quét lại."); return; }
          scanned = r.nhom || [];
          filterText = "";
          renderGroups();
          const note = scanned.length
            ? "Đã quét được " + scanned.length + " nhóm. Bấm chọn 1 nhóm bên dưới để điền nhanh Mã kênh."
            : "Tài khoản Telegram chưa tham gia nhóm nào.";
          setStatus(status, r.loi?.length ? note + " (" + r.loi.join("; ") + ")" : note);
          void load();
        }, "team-kenh-scan");
        scanRow.append(scanBtn);
        groupScanner.append(scanRow, status, pickerWrap);
      } else {
        groupScanner.append(status, pickerWrap);
      }
      renderGroups();
    }

    let senderPicker = null;
    if (seenPlace?.nguoi_thay?.length) {
      senderPicker = element("fieldset", "delivery-radios team-messages");
      senderPicker.append(element("legend", "", "Người gửi bot đã thấy (bấm chọn để điền mã)"));
      const boxes = seenPlace.nguoi_thay.map(person => {
        const label = element("label"), box = element("input");
        box.type = "checkbox";
        box.value = person.ma;
        label.append(box, nameOf(person.ten || person.ma, "Mã: " + person.ma));
        senderPicker.append(label);
        return box;
      });
      senderPicker.addEventListener("change", () => {
        const chosenIds = boxes.filter(b => b.checked).map(b => b.value);
        peopleInput.value = chosenIds.join(", ");
      });
    }

    return { action: "kenh", title: channel ? "Sửa kênh" : "Gán kênh", ok: "Lưu kênh",
      body: [
        line("Listener chỉ đọc kênh đã gán. Mỗi kênh chỉ để một hệ thống xử lý."),
        groupScanner,
        dialogField("Mã kênh, dạng ket-noi:id", id),
        dialogField("Dự án", project),
        senderPicker,
        dialogField("Mã người được gửi yêu cầu, cách nhau bằng dấu phẩy (bỏ trống là mọi người)", peopleInput),
        check("readonly", "Chỉ đọc, không trả lời trên kênh", channel?.chi_doc ?? false),
        check("on", "Đang bật", channel?.bat ?? true),
      ],
      payload: () => {
        const people = fieldValue("people").split(",").map(text => text.trim()).filter(Boolean);
        return { ma: fieldValue("channel").trim(), du_an: fieldValue("project"), nguoi_gui: people.length ? people : null, chi_doc: $("delivery-field-readonly").checked, bat: $("delivery-field-on").checked };
      } };
  }

  function channelsNode() {
    const assignedNode = data.kenh.length ? rows(data.kenh, channel => [
      nameOf(channel.ma, [projectName(channel.du_an), channel.chi_doc ? "chỉ đọc" : "được trả lời", channel.nguoi_gui ? channel.nguoi_gui.length + " người được gửi" : "mọi người được gửi", channel.tin_cho ? channel.tin_cho + " tin chờ xử lý" : "", channel.loi].filter(Boolean).join(" · ")),
      deliveryTag(channel.loi ? "Lỗi kết nối" : channel.bat ? "Đang bật" : "Đã tắt", channel.loi ? "danger" : channel.bat ? "ok" : "hold"),
      deliveryButton("Sửa", "", () => decide({ id: null, ...channelSpec(channel) }), "team-kenh-" + channel.ma),
    ]) : line("Chưa gán kênh nào.");

    const seen = data.kenh_thay || [];
    const seenNode = seen.length ? part("Nhóm bot nhìn thấy nhưng chưa gán (không lưu nội dung tin)", rows(seen, place => {
      const peopleSummary = (place.nguoi_thay || []).slice(0, 4).map(p => (p.ten && p.ten !== p.ma ? p.ten + " (" + p.ma + ")" : p.ma)).join(", ");
      const meta = [place.loai === "rieng" ? "Chat riêng" : "Nhóm", place.ma, place.lan_cuoi ? "lần cuối " + when(place.lan_cuoi) : "", peopleSummary ? "người gửi: " + peopleSummary : ""].filter(Boolean).join(" · ");
      return [
        nameOf(place.ten || place.ma, meta),
        deliveryButton("Gán cho dự án", "", () => decide({ id: null, ...channelSpec(null, place) }), "team-assign-" + place.ma),
      ];
    })) : null;

    const actions = element("div", "delivery-actions team-choices");
    actions.append(deliveryButton("Gán kênh", "", () => decide({ id: null, ...channelSpec(null) }), "team-kenh"));
    if ((data.cai_dat?.ket_noi || []).some(isAccount)) {
      const scanCardBtn = deliveryButton("Quét nhóm từ Telegram", "", async () => {
        if (scanningGroups) return;
        scanningGroups = true;
        scanNotice = "Đang quét danh sách nhóm từ tài khoản Telegram…";
        draw();
        const r = await scanTelegramGroups();
        scanningGroups = false;
        if (r.error) scanNotice = r.error;
        else if (r.dang_lam) scanNotice = r.thong_bao || "Telegram phản hồi chậm, chờ ít giây rồi làm mới trang.";
        else {
          const total = (r.nhom || []).length, fresh = (r.nhom || []).filter(g => !g.da_gan).length;
          scanNotice = total
            ? "Đã quét được " + total + " nhóm (" + fresh + " nhóm chưa gán)." + (r.loi?.length ? " Lỗi: " + r.loi.join("; ") : "")
            : "Tài khoản Telegram chưa tham gia nhóm nào.";
        }
        await load();
        draw();
      }, "team-kenh-scan-card");
      scanCardBtn.disabled = scanningGroups;
      actions.append(scanCardBtn);
    }

    return cardWithId("team-card-channels", "Kênh của Listener", assignedNode,
      actions,
      scanNotice && element("p", "agent-note team-said", scanNotice),
      seenNode);
  }

  // --- projects -----------------------------------------------------------------
  async function fetchProjectDetail(ma) {
    try {
      const resp = await request("/api/agent-team/projects/" + encodeURIComponent(ma));
      if (!resp || !resp.ok) return null;
      return (await resp.json()).du_an || null;
    } catch { return null; }
  }

  async function openProjectDialog(existing) {
    const isEdit = Boolean(existing);
    const templates = (data.du_an || []).filter(p => !p.loi);
    let detailed = existing;
    if (isEdit && !existing.ho_so) {
      detailed = (await fetchProjectDetail(existing.ma)) || existing;
    }
    let firstTemplate = templates[0] || null;
    if (!isEdit && firstTemplate && !firstTemplate.ho_so) {
      firstTemplate = (await fetchProjectDetail(firstTemplate.ma)) || firstTemplate;
    }
    const initial = detailed?.ho_so || firstTemplate?.ho_so || {};

    const maInput = textInput("proj-ma", detailed?.ma || "", true);
    maInput.maxLength = 41;
    maInput.readOnly = isEdit;
    const tenInput = textInput("proj-ten", detailed?.ho_so?.ten || detailed?.ten || "", true);
    const repoInput = textInput("proj-repo", detailed?.ho_so?.repo || detailed?.repo || "", true);
    const siteInput = textInput("proj-site", detailed?.ho_so?.trang_that || "", true);
    const moTaInput = textArea("proj-mota", detailed?.mo_ta || "", 20000, true);
    const journalInput = textInput("proj-journal", detailed?.nhat_ky || "", false);

    // Technical fields inside expandable details
    // What says which project this is comes from its own profile or from GitHub, never from the project used as a model.
    const own = detailed?.ho_so || {};
    const maRepoInput = textInput("proj-marepo", own.ma_repo ? String(own.ma_repo) : "", true, true);
    repoInput.addEventListener("input", () => { maRepoInput.value = ""; });
    const duocSuaInput = textInput("proj-duocsua", initial.tep?.duoc_sua || "", true);
    const khongTuSuaInput = textInput("proj-khongtusua", initial.tep?.khong_tu_sua || "", false);
    const kiemThuMoiInput = textInput("proj-kiemthumoi", initial.tep?.kiem_thu_moi || "", false);
    const boQuaInput = textInput("proj-boqua", initial.tep?.bo_qua || "", false);
    const tuSinhInput = textInput("proj-tusinh", initial.tep?.tu_sinh || "", false);

    const caiDatKhoaInput = textInput("proj-cd-khoa", initial.cai_dat?.khoa || "", false);
    const caiDatCanInput = textInput("proj-cd-can", (initial.cai_dat?.can || []).join(", "), false);
    const caiDatLenhInput = textInput("proj-cd-lenh", initial.cai_dat ? formatCommandLine(initial.cai_dat.lenh) : "", false);
    const caiDatRaInput = textInput("proj-cd-ra", initial.cai_dat?.ra || "", false);

    const chuanBiInput = textArea("proj-chuanbi", (initial.chuan_bi || []).map(formatCommandLine).join("\n"), 4000, false);
    chuanBiInput.rows = 2;
    const kiemTraText = (initial.kiem_tra || []).map(k => k.ten + (k.chay_lai ? " [chay-lai]" : "") + ": " + formatCommandLine(k.lenh)).join("\n");
    const kiemTraInput = textArea("proj-kiemtra", kiemTraText, 8000, true);
    kiemTraInput.rows = 3;

    const wfIdInput = textInput("proj-wfid", own.phat_hanh?.workflow_id ? String(own.phat_hanh.workflow_id) : "", true, true);
    const wfPathInput = textInput("proj-wfpath", own.phat_hanh?.workflow || "", true);
    const wfJobInput = textInput("proj-wfjob", own.phat_hanh?.job || "", true);
    const wfDeployInput = textInput("proj-wfdeploy", own.phat_hanh?.buoc_dua_len || "", true);
    const wfCheckInput = textInput("proj-wfcheck", own.phat_hanh?.buoc_kiem || "", true);
    const wfVerInput = textInput("proj-wfver", own.phat_hanh?.phien_ban || "", true);

    const fillTech = src => {
      if (!src) return;
      duocSuaInput.value = src.tep?.duoc_sua || "";
      khongTuSuaInput.value = src.tep?.khong_tu_sua || "";
      kiemThuMoiInput.value = src.tep?.kiem_thu_moi || "";
      boQuaInput.value = src.tep?.bo_qua || "";
      tuSinhInput.value = src.tep?.tu_sinh || "";
      caiDatKhoaInput.value = src.cai_dat?.khoa || "";
      caiDatCanInput.value = (src.cai_dat?.can || []).join(", ");
      caiDatLenhInput.value = src.cai_dat ? formatCommandLine(src.cai_dat.lenh) : "";
      caiDatRaInput.value = src.cai_dat?.ra || "";
      chuanBiInput.value = (src.chuan_bi || []).map(formatCommandLine).join("\n");
      kiemTraInput.value = (src.kiem_tra || []).map(k => k.ten + (k.chay_lai ? " [chay-lai]" : "") + ": " + formatCommandLine(k.lenh)).join("\n");
    };

    // The steps are only offered: which one puts the site up is for the Owner to say, a guess could wait for the wrong one.
    const stepList = element("datalist");
    stepList.id = "team-proj-steps";
    for (const input of [wfDeployInput, wfCheckInput]) input.setAttribute("list", stepList.id);
    const offerSteps = job => {
      stepList.replaceChildren(...(job?.steps || []).filter(name => !/^(Post |Set up job$|Complete job$)/.test(name)).map(name => new Option(name)));
      wfJobInput.value = job?.name || "";
      wfDeployInput.value = wfCheckInput.value = "";
    };

    const readStatus = element("p", "agent-note");
    const wfPickerWrap = element("div");
    let loadedWorkflows = [];

    const renderWorkflowPicker = () => {
      wfPickerWrap.replaceChildren();
      if (!loadedWorkflows.length) return;
      const wfSel = element("select");
      wfSel.name = "proj-wf-pick";
      wfSel.append(new Option("Chọn workflow đọc từ GitHub…", ""));
      for (const wf of loadedWorkflows) wfSel.append(new Option(wf.name + " (" + wf.path + ")", String(wf.id)));
      const jobSel = element("select");
      jobSel.name = "proj-job-pick";
      jobSel.hidden = true;
      const stepsNote = element("p", "agent-note");
      wfSel.addEventListener("change", () => {
        const wf = loadedWorkflows.find(w => String(w.id) === wfSel.value);
        if (!wf) return;
        wfIdInput.value = String(wf.id);
        wfPathInput.value = wf.path || wf.name;
        jobSel.replaceChildren();
        if (wf.jobs?.length) {
          jobSel.hidden = false;
          for (const j of wf.jobs) jobSel.append(new Option(j.name, j.name));
          const first = wf.jobs[0];
          offerSteps(first);
          stepsNote.textContent = first.steps?.length ? "Các bước gần nhất: " + first.steps.join(" → ") : "";
        } else {
          jobSel.hidden = true;
          stepsNote.textContent = "Chưa có lần chạy gần nhất cho workflow này.";
        }
      });
      jobSel.addEventListener("change", () => {
        const wf = loadedWorkflows.find(w => String(w.id) === wfSel.value);
        const job = wf?.jobs?.find(j => j.name === jobSel.value);
        if (!job) return;
        offerSteps(job);
        stepsNote.textContent = job.steps?.length ? "Các bước gần nhất: " + job.steps.join(" → ") : "";
      });
      wfPickerWrap.append(dialogField("Workflow từ GitHub", wfSel), jobSel, stepsNote);
    };

    const readBtn = deliveryButton("Đọc từ GitHub", "", async () => {
      const repo = repoInput.value.trim();
      if (!repo) { readStatus.textContent = "Nhập kho GitHub dạng to-chuc/ten-kho trước."; return; }
      readStatus.textContent = "Đang đọc thông tin từ GitHub…";
      readBtn.disabled = true;
      try {
        const pw = $("delivery-confirm-password")?.value || undefined;
        const resp = await request("/api/agent-team/commands", {
          method: "POST",
          headers: { "Content-Type": "application/json", "X-CSRF-Token": data.csrf_token },
          body: JSON.stringify({ action: "du-an-doc", id: null, seen: null, data: { repo }, ...(pw ? { confirm_password: pw } : {}) }),
        });
        if (!resp) return;
        const body = await resp.json();
        if (!resp.ok) {
          readStatus.textContent = body.error === "reauth_required" || body.error === "reauth_failed"
            ? "Nhập mật khẩu Admin ở ô bên dưới rồi bấm Đọc từ GitHub."
            : (body.message || "Không đọc được từ GitHub.");
          return;
        }
        const r = body.result;
        if (r?.dang_lam) { readStatus.textContent = r.thong_bao; return; }
        if (r) {
          if (r.repo) repoInput.value = r.repo; // as GitHub writes it
          maRepoInput.value = String(r.ma_repo);
          if (!tenInput.value.trim() && r.ten) tenInput.value = r.ten;
          if (!siteInput.value.trim() && r.trang_that) siteInput.value = r.trang_that;
          loadedWorkflows = r.workflows || [];
          renderWorkflowPicker();
          readStatus.textContent = "Đã đọc mã kho " + r.ma_repo + " và " + loadedWorkflows.length + " workflow. Mở phần kỹ thuật để chọn workflow và các bước.";
        }
      } catch {
        readStatus.textContent = "Chưa đọc được từ GitHub. Thử lại sau.";
      } finally {
        readBtn.disabled = false;
      }
    }, "team-proj-read");

    let templateField = null;
    if (!isEdit && templates.length) {
      const tplSel = element("select");
      tplSel.name = "proj-tpl";
      for (const p of templates) tplSel.append(new Option(p.ten + " (" + p.ma + ")", p.ma));
      tplSel.addEventListener("change", async () => {
        const chosenTpl = templates.find(p => p.ma === tplSel.value);
        if (!chosenTpl) return;
        const full = chosenTpl.ho_so ? chosenTpl : await fetchProjectDetail(chosenTpl.ma);
        if (full?.ho_so) fillTech(full.ho_so);
      });
      templateField = dialogField("Điền phần kỹ thuật từ dự án mẫu", tplSel);
    }

    const techDetails = element("details", "team-tech");
    techDetails.append(
      element("summary", "", "Phần kỹ thuật (mẫu tệp, lệnh, phát hành)"),
      templateField,
      wfPickerWrap, stepList,
      dialogField("Mã kho GitHub (bấm Đọc từ GitHub để điền)", maRepoInput),
      dialogField("Mẫu tệp được sửa (regex)", duocSuaInput),
      dialogField("Mẫu tệp không tự sửa (tùy chọn)", khongTuSuaInput),
      dialogField("Mẫu tệp kiểm thử mới (tùy chọn)", kiemThuMoiInput),
      dialogField("Mẫu tệp bỏ qua (tùy chọn)", boQuaInput),
      dialogField("Mẫu tệp tự sinh (tùy chọn)", tuSinhInput),
      dialogField("Cài thư viện · tệp khóa (bỏ trống nếu không cần)", caiDatKhoaInput),
      dialogField("Cài thư viện · tệp cần (cách nhau bằng dấu phẩy)", caiDatCanInput),
      dialogField("Cài thư viện · lệnh", caiDatLenhInput),
      dialogField("Cài thư viện · thư mục ra", caiDatRaInput),
      dialogField("Lệnh chuẩn bị (mỗi dòng một lệnh)", chuanBiInput),
      dialogField("Lệnh kiểm tra (mỗi dòng dạng: ten: lenh)", kiemTraInput),
      dialogField("Workflow ID (phat_hanh.workflow_id)", wfIdInput),
      dialogField("Đường dẫn workflow (phat_hanh.workflow)", wfPathInput),
      dialogField("Tên job triển khai (phat_hanh.job)", wfJobInput),
      dialogField("Bước đưa lên (phat_hanh.buoc_dua_len)", wfDeployInput),
      dialogField("Bước kiểm trang (phat_hanh.buoc_kiem)", wfCheckInput),
      dialogField("URL tệp phiên bản (phat_hanh.phien_ban)", wfVerInput),
    );

    techDetails.addEventListener("invalid", () => { techDetails.open = true; }, true); // a field nobody sees cannot be filled in

    const buildPayload = () => {
      const chuan_bi = chuanBiInput.value.split(/\r?\n/).map(s => s.trim()).filter(Boolean).map(parseCommandLine);
      const kiem_tra = kiemTraInput.value.split(/\r?\n/).map(s => s.trim()).filter(Boolean).map(row => {
        const idx = row.indexOf(":");
        if (idx <= 0) throw new Error("Mỗi dòng lệnh kiểm tra cần dạng 'ten: lenh'.");
        let ten = row.slice(0, idx).trim();
        const retry = /\[chay-lai\]$/i.test(ten);
        if (retry) ten = ten.replace(/\[chay-lai\]$/i, "").trim();
        const lenh = parseCommandLine(row.slice(idx + 1).trim());
        if (!lenh.length) throw new Error("Thiếu lệnh kiểm tra cho '" + ten + "'.");
        return { ten, lenh, ...(retry ? { chay_lai: true } : {}) };
      });
      const cai_dat = caiDatKhoaInput.value.trim()
        ? {
          khoa: caiDatKhoaInput.value.trim(),
          can: caiDatCanInput.value.split(",").map(s => s.trim()).filter(Boolean),
          lenh: parseCommandLine(caiDatLenhInput.value.trim()),
          ra: caiDatRaInput.value.trim(),
        }
        : null;
      const tep = { duoc_sua: duocSuaInput.value.trim() };
      if (khongTuSuaInput.value.trim()) tep.khong_tu_sua = khongTuSuaInput.value.trim();
      if (kiemThuMoiInput.value.trim()) tep.kiem_thu_moi = kiemThuMoiInput.value.trim();
      if (boQuaInput.value.trim()) tep.bo_qua = boQuaInput.value.trim();
      if (tuSinhInput.value.trim()) tep.tu_sinh = tuSinhInput.value.trim();
      return {
        ma: maInput.value.trim(),
        da_xem: detailed ? (detailed.da_xem ?? null) : null,
        mo_ta: moTaInput.value,
        nhat_ky: journalInput.value.trim(),
        ho_so: {
          ten: tenInput.value.trim(),
          repo: repoInput.value.trim(),
          ma_repo: Number(maRepoInput.value.trim()),
          trang_that: siteInput.value.trim(),
          tep,
          cai_dat,
          chuan_bi,
          kiem_tra,
          phat_hanh: {
            workflow_id: Number(wfIdInput.value.trim()),
            workflow: wfPathInput.value.trim(),
            job: wfJobInput.value.trim(),
            buoc_dua_len: wfDeployInput.value.trim(),
            buoc_kiem: wfCheckInput.value.trim(),
            phien_ban: wfVerInput.value.trim(),
          },
        },
      };
    };

    let builtPayload = null;
    decide({
      id: null,
      action: "du-an-luu",
      title: isEdit ? "Sửa dự án: " + existing.ten : "Thêm dự án mới",
      ok: "Lưu dự án",
      guard: () => {
        try {
          builtPayload = buildPayload();
          return "";
        } catch (error) {
          techDetails.open = true;
          return error.message || "Dữ liệu lệnh kỹ thuật chưa hợp lệ.";
        }
      },
      body: [
        line(isEdit ? "Hồ sơ sẽ được kiểm tra hợp lệ trước khi thay bản cũ." : "Lưu hồ sơ dự án mới vào thư mục dữ liệu riêng của máy chủ."),
        dialogField("Mã dự án (chữ thường, số, gạch ngang)", maInput),
        dialogField("Tên dự án", tenInput),
        dialogField("Kho GitHub (to-chuc/ten-kho)", repoInput),
        readBtn,
        readStatus,
        dialogField("Website đang chạy", siteInput),
        dialogField("Mô tả cho AI", moTaInput),
        dialogField("Repo nhật ký từng bước (tùy chọn)", journalInput),
        techDetails,
      ],
      payload: () => builtPayload || buildPayload(),
      done: reply => {
        if (reply?.result?.ma) projNotice = "Đã lưu dự án " + reply.result.ma + ".";
      },
    });
  }

  function projectsNode() {
    const actionsBar = element("div", "delivery-actions team-choices");
    actionsBar.append(deliveryButton("Thêm dự án", "", () => openProjectDialog(null), "team-proj-add"));
    const listNode = (data.du_an || []).length ? rows(data.du_an, project => {
      const notes = [project.loi || project.repo, project.nhat_ky ? "có nhật ký" : ""].filter(Boolean).join(" · ");
      const btns = [];
      btns.push(deliveryButton("Sửa", "", () => openProjectDialog(project), "team-proj-edit-" + project.ma));
      if (project.trong_home) {
        btns.push(deliveryButton("Bỏ", "delivery-danger", () => decide({
          id: null, action: "du-an-bo", title: "Bỏ dự án " + project.ten, ok: "Bỏ dự án",
          body: [line("Chỉ xóa tệp hồ sơ trong thư mục dữ liệu. Không bỏ được nếu còn ticket đang mở hoặc kênh đang bật.")],
          payload: () => ({ ma: project.ma }),
          done: () => { projNotice = "Đã bỏ dự án " + project.ma + "."; },
        }), "team-proj-del-" + project.ma));
      }
      return [
        nameOf(project.ten, notes),
        project.loi ? deliveryTag("Hồ sơ lỗi", "danger") : project.kem_ma_nguon && !project.trong_home ? deliveryTag("Kèm mã nguồn", "idle") : null,
        ...btns,
      ];
    }) : line("Chưa có dự án nào.");
    return cardWithId("team-card-projects", "Dự án", actionsBar, projNotice && element("p", "agent-note team-said", projNotice), listNode);
  }

  // --- unclear groups & quick delegation ----------------------------------------
  /** Only the selected messages are decided together. */
  function groupSpec(group) {
    const choices = element("fieldset", "delivery-radios team-messages");
    choices.append(element("legend", "", "Chọn tin cần xử lý"));
    const boxes = group.chi_tiet.map(message => {
      const label = element("label"), box = element("input");
      box.type = "checkbox";
      box.value = message.ma;
      box.checked = true;
      label.append(box, nameOf("Tin " + message.ma + (message.anh ? " · " + message.anh + " ảnh" : ""), message.noi_dung.trim() || "Chỉ có ảnh"));
      choices.append(label);
      return box;
    });
    const selected = () => boxes.filter(box => box.checked).map(box => box.value);
    choices.addEventListener("change", () => boxes[0].setCustomValidity(selected().length ? "" : "Chọn ít nhất một tin."));
    const select = element("select");
    select.name = "target";
    select.append(new Option("Tạo ticket mới", ""));
    for (const item of data.ticket) if (item.khach && [group.du_an, ...(group.du_an_cu || "").split(",")].includes(item.du_an) && !["hoan-thanh", "da-dung"].includes(item.trang_thai)) select.append(new Option((group.du_an_cu ? projectName(item.du_an) + " " : "") + "#" + item.so + " " + item.tieu_de, item.id));
    select.append(new Option("Bỏ qua tin trò chuyện", "bo-qua"));
    const title = dialogField("Tiêu đề ticket mới", textInput("title", "", true)), input = title.querySelector("input");
    input.maxLength = 100;
    select.addEventListener("change", () => { title.hidden = Boolean(select.value); input.required = !select.value; });
    queueMicrotask(() => wrapControl(select));
    return { action: "nhom", title: "Xử lý tin chưa rõ", ok: "Lưu", body: [line(projectName(group.du_an) + " · " + group.kenh), group.du_an_cu && line("Lúc nhận tin, kênh thuộc " + group.du_an_cu.split(",").map(projectName).join(" hoặc ") + ". Ticket mới sẽ vào " + projectName(group.du_an) + "."), choices, dialogField("Cách xử lý", select), title],
      payload: () => ({ kenh: group.kenh, nhom: group.nhom, tin: selected(),
        ...(select.value === "bo-qua" ? { bo_qua: true } : select.value ? { ticket: Number(select.value) } : { tieu_de: input.value.trim() }) }) };
  }

  /** Several tickets with one password. */
  function fullSpec(open) {
    const choices = element("fieldset", "delivery-radios team-messages");
    choices.append(element("legend", "", "Chọn ticket"));
    const boxes = open.map(item => {
      const label = element("label"), box = element("input");
      box.type = "checkbox";
      box.value = String(item.id);
      label.append(box, nameOf("#" + item.so + " " + item.tieu_de, projectName(item.du_an) + " · " + item.ten_trang_thai));
      choices.append(label);
      return box;
    });
    const selected = () => open.filter((item, i) => boxes[i].checked).map(item => ({ id: item.id, da_xem: item.da_xem })), check = () => boxes[0].setCustomValidity(selected().length ? "" : "Chọn ít nhất một ticket.");
    choices.addEventListener("change", check);
    check();
    return { action: "uy-quyen-nhanh", title: "Ủy quyền toàn bộ", ok: "Ủy quyền", body: [choices, ...fullMeans()], payload: () => ({ ds: selected() }) };
  }

  function botNode(pause) {
    const bot = data.bot_orca || {}, full = data.ticket.filter(item => item.toan_bo && !["hoan-thanh", "da-dung"].includes(item.trang_thai)), open = data.ticket.filter(item => !item.toan_bo && !["hoan-thanh", "da-dung"].includes(item.trang_thai)).slice(0, 50);
    const tail = element("div", "delivery-actions team-choices");
    if (open.length) tail.append(deliveryButton("Ủy quyền nhanh", "", () => decide({ id: null, ...fullSpec(open) }), "team-uy-quyen-nhanh"));
    if (!data.dung_het) tail.append(pause("bot-orca", "Bot Orca", bot.tam_dung));
    return deliveryCardBlock("Bot Orca", line(bot.tam_dung || data.dung_het ? "Đang tạm dừng, không quyết định gì." : bot.luc ? "Hoạt động gần nhất lúc " + when(bot.luc) + "." : "Chưa hoạt động lần nào. Tạo bot theo hướng dẫn BOT-ORCA."),
      line(full.length ? "Được quyết thay bạn ở " + full.map(item => "#" + item.so).join(", ") + "." : "Chưa được ủy quyền ticket nào, nên chỉ xem và đề nghị."), tail);
  }

  function refreshIconButton(onRefresh) {
    const btn = element("button", "icon-btn");
    btn.type = "button";
    btn.dataset.key = "team-refresh";
    btn.title = "Làm mới";
    btn.setAttribute("aria-label", "Làm mới");
    const icon = svgIcon([{ d: "M21 12a9 9 0 1 1-2.64-6.36" }, { d: "M21 3v6h-6" }], 16);
    if (icon) btn.append(icon);
    else btn.textContent = "↻";
    btn.addEventListener("click", () => { void load(); onRefresh?.(); });
    return btn;
  }

  function pageHead(title, note, onRefresh) {
    const bar = element("div", "costs-heading team-page-head"), left = element("div");
    left.append(element("h2", "", title), ...(note ? [element("p", "agent-note", note)] : []));
    bar.append(left, refreshIconButton(onRefresh));
    return bar;
  }

  function kpiTile(label, value, note, href, onClick) {
    const tile = element("article", "cost-kpi");
    const link = element("a");
    link.href = href;
    if (onClick) link.addEventListener("click", event => { event.preventDefault(); onClick(); });
    link.append(element("span", "cost-kpi-label", label), element("strong", "cost-kpi-value", value || "—"),
      ...(note ? [element("span", "agent-note", note)] : []));
    tile.append(link);
    return tile;
  }

  function ticketBoardNodes() {
    const all = data.ticket || [], mineList = all.filter(mine);
    const note = data.chua_khoi_tao ? "Bộ chạy chưa chạy lần nào" : all.length ? (mineList.length ? mineList.length + " việc cần bạn quyết định" : "Không có việc nào chờ bạn") + " · " + all.length + " ticket" : "Chưa có ticket nào";
    const columns = [
      { key: "mine", title: "Cần bạn", items: mineList },
      { key: "work", title: "Đang phân tích & sửa", items: all.filter(t => !mine(t) && !["cho-merge", "da-trien-khai", "hoan-thanh", "da-dung"].includes(t.trang_thai)) },
      { key: "ship", title: "PR & triển khai", items: all.filter(t => !mine(t) && ["cho-merge", "da-trien-khai"].includes(t.trang_thai)) },
      { key: "done", title: "Xong", items: all.filter(t => t.trang_thai === "hoan-thanh") },
      { key: "stop", title: "Đã dừng", items: all.filter(t => t.trang_thai === "da-dung") },
    ];
    const board = element("div", "team-board");
    for (const col of columns) {
      const sectionNode = element("section", "board-column");
      sectionNode.dataset.place = col.key;
      const head = element("h3");
      head.append(element("span", "", col.title), element("span", "delivery-count", String(col.items.length)));
      const stack = element("div", "board-stack");
      if (!col.items.length) {
        stack.append(element("p", "agent-note", "Chưa có ticket"));
      } else {
        const list = element("ul", "board-cards");
        for (const item of col.items) {
          const li = element("li", "board-item");
          const card = element("button", "board-card");
          card.type = "button";
          const meta = element("span", "team-card-head");
          meta.append(element("strong", "", "#" + item.so), element("span", "proj-tag", projectName(item.du_an)), element("span", "agent-note", "Ưu tiên " + item.uu_tien));
          const tag = deliveryTag(item.bot ? "Bot Orca đang quyết" : item.ten_trang_thai, item.bot ? "run" : tones[item.trang_thai] || "run");
          const title = element("span", "team-card-title", item.tieu_de);
          const foot = element("span", "team-card-foot");
          foot.append(element("span", "agent-note", item.may ? "Máy: " + item.may : item.pr ? "PR #" + item.pr : ""),
            mine(item) ? element("span", "board-hint", "Cần bạn quyết →") : element("span", "agent-note", "Mở →"));
          card.append(meta, tag, title, foot);
          card.addEventListener("click", () => { location.hash = "#agent-team/" + item.id; });
          li.append(card);
          list.append(li);
        }
        stack.append(list);
      }
      sectionNode.append(head, stack);
      board.append(sectionNode);
    }
    return [pageHead("Ticket", note), board];
  }

  function overviewActionCard() {
    const todoTickets = (data.ticket || []).filter(mine), unknownMsgs = data.khong_ro || [], waitGroups = data.nhom_cho || [];
    const total = todoTickets.length + unknownMsgs.length + waitGroups.length + (data.nhom_con_lai || 0);
    const card = element("section", "card costs-card team-overview-card");
    const heading = element("h3", "", "Cần bạn xử lý (" + total + ")");
    card.append(heading);
    if (!total) {
      card.append(element("div", "overview-row agent-note", "Không có việc nào cần bạn."));
      return card;
    }
    const destination = m => [projectName(m.du_an), "#" + m.so, m.nguon, "tin gửi " + m.id].join(" · ");
    for (const item of todoTickets) {
      const row = element("div", "overview-row"), about = element("div");
      about.append(element("strong", "", "#" + item.so + " " + item.tieu_de), element("div", "agent-note", projectName(item.du_an) + " · " + item.ten_trang_thai));
      const openLink = element("a", "action-btn", "Mở");
      openLink.href = "#agent-team/" + item.id;
      row.append(about, openLink);
      card.append(row);
    }
    for (const message of unknownMsgs) {
      const row = element("div", "overview-row"), about = element("div"), btns = element("div", "delivery-actions");
      about.append(element("strong", "", message.noi_dung), element("div", "agent-note", "Không rõ đã gửi tới khách chưa · " + destination(message)));
      btns.append(...[["Đã tới", true], ["Chưa tới, gửi lại", false]].map(([label, arrived]) => deliveryButton(label, "", () => decide({ id: null, action: "tin", title: label, ok: label,
        body: [line(destination(message)), quote(message.noi_dung), ...(arrived && message.nguon ? [dialogField("Mã tin trên kênh, để nhận ra khi khách trả lời (có thể bỏ trống)", textInput("receipt", "", false))] : [])],
        payload: () => { const code = arrived && message.nguon ? fieldValue("receipt").trim() : ""; return { tin: message.id, da_toi: arrived, ...(code ? { ma_tin: code } : {}) }; } }), "team-tin-" + message.id + arrived)));
      row.append(about, btns);
      card.append(row);
    }
    for (const group of waitGroups) {
      const row = element("div", "overview-row"), about = element("div");
      about.append(element("strong", "", group.noi_dung.trim() || "Chỉ có ảnh"), element("div", "agent-note", "Tin chưa rõ là việc gì · " + [projectName(group.du_an), group.kenh, "tin " + group.tin.join(", "), group.anh + " ảnh"].join(" · ")));
      row.append(about, deliveryButton("Xử lý", "", () => decide({ id: null, ...groupSpec(group) }), "team-nhom-" + group.kenh + "/" + group.nhom));
      card.append(row);
    }
    if (data.nhom_con_lai) card.append(element("div", "overview-row agent-note", "Còn " + data.nhom_con_lai + " nhóm. Xử lý xong một nhóm để xem nhóm tiếp theo."));
    return card;
  }

  function overviewSummaryGrid() {
    const grid = element("div", "team-summary");
    const sup = data.bo_chay || { chay: false }, bots = data.bot || [], allTickets = data.ticket || [];
    const activeWork = bots.reduce((sum, b) => sum + (b.dang_lam || 0), 0), waitingWork = bots.reduce((sum, b) => sum + (b.cho || 0), 0);
    const openCount = allTickets.filter(t => !["hoan-thanh", "da-dung"].includes(t.trang_thai)).length;
    const mineCount = allTickets.filter(mine).length, doneCount = allTickets.filter(t => t.trang_thai === "hoan-thanh").length;
    const machines = data.may_tram?.ds || [], readyMachines = machines.filter(m => m.trang_thai === "san-sang").length;
    const c7 = data.chi_phi_7_ngay;
    const costVal = !c7 ? "Chưa có" : !c7.total_turns ? "$0" : c7.unknown_model_turns && !c7.total_cost_usd ? "Chưa rõ giá" : "~" + formatUsd(c7.total_cost_usd);
    const costNote = !c7 || !c7.total_turns ? "Chưa có lượt gọi model" : number(c7.model_turns) + " lượt · " + formatCompactTokens((c7.tokens_in || 0) + (c7.tokens_out || 0)) + " token";
    grid.append(
      kpiTile("Hệ thống", data.chua_khoi_tao ? "Chưa chạy" : sup.chay ? "Đang chạy" : "Đã dừng",
        data.chua_khoi_tao ? "Chưa khởi tạo bộ chạy" : activeWork + " đang làm · " + waitingWork + " chờ",
        "#team-card-system", () => focusCard("team-card-system")),
      kpiTile("Ticket", openCount ? openCount + " đang mở" : "0 đang mở",
        mineCount + " cần bạn · " + doneCount + " xong", "#agent-team/tickets"),
      kpiTile("Chi phí 7 ngày", costVal, costNote, "#agent-team/costs"),
      kpiTile("Máy trạm", machines.length ? readyMachines + "/" + machines.length + " sẵn sàng" : "Chưa có máy",
        data.may_tram?.cong?.chay ? "Cổng máy đang chạy" : "Cổng máy chưa chạy", "#agent-team/machines"),
    );
    return grid;
  }

  async function loadCosts(days = costsDays, bot = costsBot) {
    costsDays = days;
    costsBot = bot;
    const turn = ++costsAsked;
    costs = { days, bot, loading: true, found: costs?.found };
    if (data) draw();
    try {
      const response = await request("/api/agent-team/costs?days=" + encodeURIComponent(days) + "&bot=" + encodeURIComponent(bot));
      if (!response || turn !== costsAsked || !shown) return;
      if (!response.ok) throw new Error();
      const found = await response.json();
      if (turn !== costsAsked || !shown) return;
      costs = { days, bot, found };
    } catch {
      if (turn !== costsAsked || !shown) return;
      costs = { days, bot, failed: true, found: costs?.found };
    }
    if (data) draw();
  }

  function costsTable(headers, rowList) {
    const table = element("table", "delivery-table"), thead = element("thead"), headRow = element("tr"), tbody = element("tbody");
    for (const h of headers) headRow.append(element("th", "", h));
    thead.append(headRow);
    for (const cells of rowList) {
      const tr = element("tr");
      cells.forEach((val, idx) => {
        const td = element("td");
        td.dataset.label = headers[idx];
        if (val instanceof Node) td.append(val);
        else td.textContent = String(val);
        tr.append(td);
      });
      tbody.append(tr);
    }
    table.append(thead, tbody);
    return table;
  }

  function costsNodes() {
    const toolbar = element("div", "costs-toolbar");
    const periodGroup = element("div", "costs-filter-group team-choices");
    periodGroup.setAttribute("role", "group");
    periodGroup.setAttribute("aria-label", "Khoảng thời gian chi phí");
    for (const [days, label] of [[1, "Hôm nay"], [7, "7 ngày"], [30, "30 ngày"], [0, "Tất cả"]]) {
      const btn = deliveryButton(label, "", () => { void loadCosts(days, costsBot); }, "team-cost-days-" + days);
      btn.setAttribute("aria-pressed", String(costsDays === days));
      periodGroup.append(btn);
    }
    const botGroup = element("div", "costs-filter-group team-choices");
    botGroup.setAttribute("role", "group");
    botGroup.setAttribute("aria-label", "Lọc theo bot");
    for (const [bot, label] of [["all", "Tất cả bot"], ["listener", "Listener"], ["ba", "BA"], ["dev", "DEV"], ["qa", "QA"]]) {
      const btn = deliveryButton(label, "", () => { void loadCosts(costsDays, bot); }, "team-cost-bot-" + bot);
      btn.setAttribute("aria-pressed", String(costsBot === bot));
      botGroup.append(btn);
    }
    toolbar.append(periodGroup, botGroup);
    const out = [
      pageHead("Chi phí", "Ước tính chi phí và token theo ngày, bot, model và ticket trong Agent system.", () => { void loadCosts(costsDays, costsBot); }),
      toolbar,
    ];
    if (!costs || (costs.loading && !costs.found)) {
      out.push(deliveryCardBlock("Đang đọc dữ liệu", line("Đang tổng hợp chi phí từ nhật ký sử dụng model…")));
      return out;
    }
    if (costs.failed && !costs.found) {
      out.push(deliveryCardBlock("Chưa đọc được chi phí", line("Không đọc được dữ liệu chi phí. Các mục khác vẫn hoạt động bình thường.")));
      return out;
    }
    const c = costs.found, s = c.summary || {};
    const totalTokens = (s.tokens_in || 0) + (s.tokens_out || 0);
    const topTicket = (c.by_ticket || [])[0];
    const costMain = !s.total_turns ? "$0" : s.unknown_model_turns && !s.total_cost_usd ? "Chưa có giá" : "~" + formatUsd(s.total_cost_usd);
    const costSub = [
      s.api_cost_usd ? "API: ~" + formatUsd(s.api_cost_usd) : "",
      s.oauth_equivalent_usd ? "Quy đổi gói: ~" + formatUsd(s.oauth_equivalent_usd) : "",
      s.unknown_model_turns ? s.unknown_model_turns + " lượt chưa có giá" : "",
    ].filter(Boolean).join(" · ") || (s.total_turns ? "Theo bảng giá model" : "Chưa có lượt nào trong kỳ");
    const kpis = element("div", "team-summary");
    kpis.append(
      kpiTile("Tổng chi phí ước tính", costMain, costSub, "#agent-team/costs"),
      kpiTile("Tổng token", formatCompactTokens(totalTokens),
        "Vào " + formatCompactTokens(s.tokens_in || 0) + " · Ra " + formatCompactTokens(s.tokens_out || 0) + " · Cache " + (s.cache_hit_rate || 0) + "%", "#agent-team/costs"),
      kpiTile("Lượt gọi model", number(s.model_turns || 0),
        s.model_turns ? "TB ~" + formatUsd(s.avg_cost_per_model_turn || 0) + "/lượt" : "Chưa có lượt gọi", "#agent-team/costs"),
      kpiTile("Ticket tốn nhất", topTicket ? topTicket.ticket_ref : "Chưa có",
        topTicket ? "~" + formatUsd(topTicket.cost_usd) + " · " + number(topTicket.turns) + " lượt" : "Chưa có dữ liệu ticket",
        topTicket && /^[1-9]\d*$/.test(topTicket.ticket_key || "") ? "#agent-team/" + topTicket.ticket_key : "#agent-team/tickets"),
    );
    out.push(kpis);
    if (costs.failed) out.push(element("p", "agent-note", "Lần làm mới gần nhất lỗi — đang hiển thị dữ liệu cũ."));
    if (!s.total_turns) {
      out.push(deliveryCardBlock("Chưa có lượt sử dụng trong kỳ", line("Khi các bot chạy và ghi nhận token vào usage.jsonl, bảng chi phí theo bot, model và ticket sẽ hiện tại đây.")));
    } else {
      if (c.by_day?.length) {
        const peak = Math.max(...c.by_day.map(d => d.cost_usd || 0), 0.000001);
        const list = element("ul", "team-trend");
        for (const day of c.by_day) {
          const li = element("li"), bar = element("progress");
          bar.max = 100;
          bar.value = Math.max(2, Math.round((day.cost_usd || 0) / peak * 100));
          bar.setAttribute("aria-label", day.label + ": ~" + formatUsd(day.cost_usd));
          li.append(element("span", "team-trend-day", day.label), bar,
            element("span", "team-trend-val", "~" + formatUsd(day.cost_usd) + " · " + number(day.turns) + " lượt"));
          list.append(li);
        }
        out.push(deliveryCardBlock("Xu hướng chi phí theo ngày", list));
      }
      if (c.by_bot?.length) {
        out.push(deliveryCardBlock("Chi phí theo bot", costsTable(
          ["Bot", "Lượt", "Token vào / ra", "Cache", "Chi phí ước tính"],
          c.by_bot.map(r => [r.bot_label || r.bot, number(r.turns), formatCompactTokens(r.tokens_in) + " / " + formatCompactTokens(r.tokens_out), r.cache_hit_rate + "%", "~" + formatUsd(r.cost_usd)])
        )));
      }
      if (c.by_model?.length) {
        out.push(deliveryCardBlock("Chi phí theo model", costsTable(
          ["Model", "Cách tính", "Lượt", "Token vào / ra", "Chi phí ước tính"],
          c.by_model.map(r => [r.model, r.billing_label || r.platform_label, number(r.turns), formatCompactTokens(r.tokens_in) + " / " + formatCompactTokens(r.tokens_out),
            r.billing_mode === "unknown" ? "Chưa rõ giá" : "~" + formatUsd(r.cost_usd, r.billing_mode)])
        )));
      }
      if (c.by_ticket?.length) {
        out.push(deliveryCardBlock("Ticket tốn nhiều chi phí nhất", costsTable(
          ["Ticket", "Lượt", "Token vào / ra", "Chi phí ước tính"],
          c.by_ticket.map(r => {
            const ref = /^[1-9]\d*$/.test(r.ticket_key || "") ? (() => { const a = element("a", "delivery-link", r.ticket_ref); a.href = "#agent-team/" + r.ticket_key; return a; })() : r.ticket_ref;
            return [ref, number(r.turns), formatCompactTokens(r.tokens_in) + " / " + formatCompactTokens(r.tokens_out), "~" + formatUsd(r.cost_usd)];
          })
        )));
      }
    }
    if (c.notes?.length) out.push(deliveryCardBlock("Ghi chú", bullets(c.notes)));
    return out;
  }

  function overviewProjectsCard() {
    const card = element("section", "card costs-card team-overview-card"), list = data.du_an || [];
    card.append(element("h3", "", "Dự án (" + list.length + ")"));
    if (!list.length) {
      const row = element("div", "overview-row");
      const addLink = element("a", "action-btn", "Thêm dự án");
      addLink.href = "#agent-team/projects";
      row.append(element("div", "agent-note", "Chưa có dự án nào."), addLink);
      card.append(row);
      return card;
    }
    for (const proj of list) {
      const own = (data.ticket || []).filter(t => t.du_an === proj.ma);
      const row = element("div", "overview-row"), info = element("div"), links = element("div", "delivery-actions");
      const sub = [own.filter(mine).length + " cần bạn", own.filter(t => !["hoan-thanh", "da-dung"].includes(t.trang_thai)).length + " đang mở", proj.repo].filter(Boolean).join(" · ");
      info.append(element("strong", "", proj.ten || proj.ma), element("div", "agent-note", sub));
      const boardLink = element("a", "action-btn", "Mở bảng");
      boardLink.href = "#agent-team/tickets";
      const detailLink = element("a", "action-btn", "Chi tiết");
      detailLink.href = "#agent-team/projects";
      links.append(boardLink, detailLink);
      row.append(info, links);
      card.append(row);
    }
    return card;
  }

  function overviewNodes(sec = "all") {
    const pause = (bot, name, on, all) => deliveryButton((on ? "Cho chạy lại" : "Tạm dừng") + (all ? " tất cả" : ""), all && !on ? "delivery-danger" : "", () => decide({ id: null, action: on ? "chay-lai" : "tam-dung", title: (on ? "Cho chạy lại " : "Tạm dừng ") + name, ok: on ? "Cho chạy lại" : "Tạm dừng",
      body: [line(on ? name + " nhận việc trở lại." : name + " không nhận việc mới, không tạo PR, không merge và không gửi tin cho khách. Việc đang làm vẫn được lưu.")], payload: () => ({ bot }) }), "team-pause-" + bot);
    const uninit = () => deliveryCardBlock("Chưa khởi tạo", line("Bộ chạy Agent system chưa chạy lần nào trên máy chủ. Mở mục Tổng quan để xem hướng dẫn cài đặt và tình trạng hệ thống."),
      deliveryButton("Mở Tổng quan", "delivery-primary", () => { location.hash = "#agent-team"; }, "team-go-overview"));
    if (sec === "projects") return [pageHead("Dự án", "Quản lý kho mã, quy tắc sửa tệp và cấu hình triển khai của từng dự án."), data.chua_khoi_tao ? uninit() : projectsNode()];
    if (sec === "machines") return [
      pageHead("Hạ tầng", "Cài đặt máy chủ điều phối và quản lý các máy trạm chạy Agent, cổng máy và tài khoản AI."),
      serverSetupNode(),
      data.chua_khoi_tao ? uninit() : machinesNode(),
    ];
    if (sec === "telegram") return [pageHead("Telegram & Kênh", "Tài khoản Telegram kết nối, nơi nhận báo cáo và các kênh Listener theo dõi."), ...(data.chua_khoi_tao ? [uninit()] : [telegramNode(), channelsNode()])];
    if (sec === "github") return [pageHead("GitHub", "Tài khoản GitHub dùng để đọc mã nguồn, tạo PR và kiểm tra quyền ghi."), data.chua_khoi_tao ? uninit() : githubNode()];
    if (sec === "costs") return costsNodes();
    if (sec === "metrics") return [pageHead("Số liệu", "Thống kê tốc độ xử lý, kết quả từng bot và vấn đề lặp lại theo kỳ."), data.chua_khoi_tao ? uninit() : numbersNode()];
    if (sec === "tickets") return ticketBoardNodes();
    if (sec === "overview") {
      const nodes = [pageHead("Tổng quan"), overviewActionCard(), overviewSummaryGrid(), setupChecklistNode()];
      if (!data.chua_khoi_tao) nodes.push(overviewProjectsCard());
      nodes.push(systemNode());
      if (!data.chua_khoi_tao) {
        nodes.push(deliveryCardBlock("Bot", rows(data.bot, bot => [nameOf(bot.ten, bot.dang_lam + " đang làm · " + bot.cho + " chờ" + (bot.tin_cho_gui ? " · " + bot.tin_cho_gui + " tin chờ gửi" : "")),
          bot.tam_dung && deliveryTag("Tạm dừng", "hold"), data.dung_het ? null : pause(bot.ma, bot.ten, bot.tam_dung)]), pause("tat-ca", "tất cả bot", data.dung_het, true)));
        nodes.push(botNode(pause));
      }
      return nodes;
    }
    const nodes = [element("h2", "", "Tổng quan các bot")];
    nodes.push(setupChecklistNode());
    nodes.push(systemNode());
    if (!data.chua_khoi_tao) {
      nodes.push(deliveryCardBlock("Bot", rows(data.bot, bot => [nameOf(bot.ten, bot.dang_lam + " đang làm · " + bot.cho + " chờ" + (bot.tin_cho_gui ? " · " + bot.tin_cho_gui + " tin chờ gửi" : "")),
        bot.tam_dung && deliveryTag("Tạm dừng", "hold"), data.dung_het ? null : pause(bot.ma, bot.ten, bot.tam_dung)]), pause("tat-ca", "tất cả bot", data.dung_het, true)));
      nodes.push(botNode(pause));
      const destination = m => [projectName(m.du_an), "#" + m.so, m.nguon, "tin gửi " + m.id].join(" · ");
      if (data.khong_ro.length) nodes.push(deliveryCardBlock("Không rõ đã gửi tới khách chưa", line("Mở kênh để xem, rồi chọn."), rows(data.khong_ro, message => [nameOf(message.noi_dung, destination(message)),
        ...[["Đã tới", true], ["Chưa tới, gửi lại", false]].map(([label, arrived]) => deliveryButton(label, "", () => decide({ id: null, action: "tin", title: label, ok: label,
          body: [line(destination(message)), quote(message.noi_dung), ...(arrived && message.nguon ? [dialogField("Mã tin trên kênh, để nhận ra khi khách trả lời (có thể bỏ trống)", textInput("receipt", "", false))] : [])],
          payload: () => { const code = arrived && message.nguon ? fieldValue("receipt").trim() : ""; return { tin: message.id, da_toi: arrived, ...(code ? { ma_tin: code } : {}) }; } }), "team-tin-" + message.id + arrived))])));
      if (data.nhom_cho.length) nodes.push(deliveryCardBlock("Tin chưa rõ là việc gì", line("Mở kênh để xem tin và ảnh, rồi chọn nơi xử lý."), rows(data.nhom_cho, group => [
        nameOf(group.noi_dung.trim() || "Chỉ có ảnh", [projectName(group.du_an), group.kenh, "tin " + group.tin.join(", "), group.anh + " ảnh"].join(" · ")),
        deliveryButton("Xử lý", "", () => decide({ id: null, ...groupSpec(group) }), "team-nhom-" + group.kenh + "/" + group.nhom)]),
        data.nhom_con_lai ? line("Còn " + data.nhom_con_lai + " nhóm. Xử lý xong một nhóm để xem nhóm tiếp theo.") : null));
      nodes.push(machinesNode());
      nodes.push(githubNode());
      nodes.push(telegramNode());
      nodes.push(channelsNode());
      nodes.push(projectsNode());
      nodes.push(numbersNode());
    }
    return nodes;
  }

  // --- machines -----------------------------------------------------------------
  const systems = { windows: "Windows", linux: "Linux", macos: "macOS" };
  const vendors = { codex: "Codex", claude: "Claude", antigravity: "Antigravity", copilot: "Copilot", cursor: "Cursor", opencode: "OpenCode" };
  const machineTones = { "cho-cai": "idle", "cho-duyet": "need", "dang-thu": "run", "thu-loi": "danger", "san-sang": "ok", "dang-go": "hold" };
  /** In steps of a minute, so the page is not drawn again for every beat. */
  function ago(ms) {
    if (!ms) return "chưa liên lạc";
    const past = Math.floor((Date.now() - ms) / 60000);
    return past < 1 ? "vừa liên lạc" : past < 60 ? "liên lạc " + past + " phút trước" : "liên lạc lần cuối " + when(ms);
  }
  function addMachine() {
    const name = textInput("name", "", true), system = element("select"), over = element("label", "agent-note"), box = element("input");
    name.maxLength = 40;
    system.name = "system";
    for (const [value, text] of Object.entries(systems)) system.append(new Option(text, value));
    if (guide) system.value = guide.he;
    box.type = "checkbox";
    box.id = "delivery-field-replace";
    over.append(box, " Thay máy cũ cùng tên (máy đã cài lại)");
    queueMicrotask(() => wrapControl(system));
    let wanted;
    decide({ id: null, action: "may-them", title: "Thêm máy trạm", ok: "Tạo lệnh cài", show: "team-card-machines", body: [line("Lệnh cài dùng một lần, trong 15 phút, cho một máy. Máy mới chưa nhận việc cho đến khi bạn duyệt."), dialogField("Tên máy", name), dialogField("Hệ điều hành", system), over],
      payload: () => (wanted = { ten: fieldValue("name").trim(), he: fieldValue("system"), thay: box.checked }),
      done: reply => { install = { ten: wanted.ten, lenh: reply.install.lenh, old: data }; void openGuide(wanted.he, wanted.ten); } });
  }

  async function openGuide(he, ten) {
    guide = { he, ten };
    draw();
    let next;
    try {
      const response = await request("/api/agent-team/machine-guide/" + he);
      if (!response) return;
      if (!response.ok) throw new Error();
      next = { he, ten, muc: (await response.json()).muc };
    } catch { next = { he, ten, failed: true }; }
    if (guide?.he !== he || !data) return;
    guide = next;
    draw();
  }

  /** The steps of the guide, each with the results of the machine just added, else of the first one with that system that is not working yet. */
  function guideNode() {
    const panel = element("section", "team-guide"), head = element("div", "delivery-actions team-choices"), ds = data.may_tram?.ds || [], waits = item => item.he === guide.he && ["cho-duyet", "thu-loi", "dang-thu"].includes(item.trang_thai);
    const added = ds.find(item => item.ten === guide.ten), machine = added ? [added].find(waits) : ds.find(waits);
    head.append(...Object.entries(systems).map(([he, text]) => { const button = deliveryButton(text, "", () => { void openGuide(he); }, "team-guide-" + he); button.setAttribute("aria-pressed", String(guide.he === he)); return button; }),
      deliveryButton("Đóng hướng dẫn", "", () => { guide = null; draw(); }, "team-guide-close"));
    panel.append(element("h3", "", "Hướng dẫn cài máy " + systems[guide.he]), head);
    if (!guide.muc) { panel.append(line(guide.failed ? "Chưa tải được hướng dẫn. Bấm lại tên hệ điều hành để thử lại." : "Đang tải…")); return panel; }
    panel.append(line(machine ? "Trạng thái từng mục là kết quả tự kiểm của máy " + machine.ten + "." : "Trạng thái từng mục sẽ hiện khi máy mới chạy lệnh cài."));
    const steps = element("ol", "team-steps");
    for (const step of guide.muc) {
      const item = element("li"), title = element("div", "team-line"), found = (machine?.kiem || []).filter(check => step.ma.includes(check.ma));
      title.append(element("strong", "", step.so + ". " + step.ten));
      if (found.length) title.append(found.every(check => check.dat) ? deliveryTag("Đạt", "ok") : found.some(check => check.dat === false) ? deliveryTag("Chưa đạt", found.some(check => check.dat === false && check.bat_buoc) ? "danger" : "hold") : deliveryTag("Tự xem", "idle"));
      item.append(title, ...step.loi.map(line), ...found.filter(check => check.dat !== true).map(check => element("p", "agent-note", check.ten + ": " + check.ghi_chu)));
      for (const { cho, lenh } of step.lenh) item.append(element("p", "agent-note", cho), secretCommand(lenh));
      steps.append(item);
    }
    panel.append(steps);
    return panel;
  }

  function machineRow(item, live) {
    const { ten } = item, buttons = [], name = "team-may-" + ten, act = (action, label, style, body, more = {}) => buttons.push(deliveryButton(label, style, () => decide({ id: null, action, title: label + ": " + ten, ok: label, body: body.map(text => text instanceof Node ? text : line(text)), payload: () => ({ may: ten }), ...more }), name + "-" + action));
    const real = item.that, wrong = (item.kiem || []).filter(check => check.dat === false), work = live?.dang_lam;
    const rest = () => live && act("may-nghi", live.nghi ? "Cho nhận việc" : "Bảo trì", "", [live.nghi ? "Máy được giao việc trở lại." : "Máy làm xong việc đang có rồi không nhận việc mới."], { payload: () => ({ may: ten, nghi: !live.nghi }) });
    if (item.trang_thai === "cho-cai") act("may-huy", "Hủy lệnh cài", "", ["Lệnh cài của máy này không dùng được nữa."]);
    if (["cho-duyet", "thu-loi"].includes(item.trang_thai) && item.du_dieu_kien) act("may-duyet", item.trang_thai === "cho-duyet" ? "Duyệt máy" : "Thử lại", "delivery-primary",
      ["Kiểm tra đây đúng là máy của bạn:", pairs([["Tên thật", real.ten_may], ["Hệ điều hành", (systems[real.he] || real.he) + " · " + real.he_dieu_hanh], ["Tài khoản", real.tai_khoan]]), ...(real.he !== item.he ? ["Hệ điều hành khác với lúc thêm máy (" + systems[item.he] + ")."] : []), "Máy sẽ chạy một việc mẫu trước, dùng một ít hạn mức AI. Đạt thì mới nhận ticket."]);
    if (item.trang_thai === "san-sang") rest();
    if (["cho-duyet", "thu-loi", "san-sang"].includes(item.trang_thai)) act("may-kiem", "Kiểm lại", "", ["Máy tự kiểm lại các điều kiện khi không có việc." + (item.trang_thai === "cho-duyet" ? "" : " Sau đó chạy lại việc mẫu, đạt thì nhận việc tiếp.")]);
    if (item.trang_thai !== "cho-cai") {
      const once = element("label", "agent-note"), box = element("input");
      box.type = "checkbox";
      once.append(box, " Không chờ bước đang làm, chuyển việc ngay");
      act("may-go", item.trang_thai === "dang-go" ? "Gỡ ngay" : "Gỡ máy", "delivery-danger", [work ? "Việc #" + work + " sẽ được chuyển sang máy khác sau khi lưu xong bước đang làm nếu còn lượt chuyển. Nếu hết lượt, bạn quyết cách làm tiếp." : "Máy không có việc nào.", "Máy mất quyền kết nối và tự xóa khóa. Lịch sử được giữ.", ...(work && item.trang_thai !== "dang-go" ? [once] : [])],
        { payload: () => ({ may: ten, ngay: item.trang_thai === "dang-go" || box.checked }) });
    }
    const facts = real ? [systems[real.he] || real.he, real.ten_may, real.dia_con === null ? "" : "trống " + real.dia_con + " GB", real.orca ? "Orca " + real.orca.replace(/^orca\s*/i, "") : "chưa có Orca", real.ai ? real.ai + " đã đăng nhập" : "chưa đăng nhập AI", ago(item.luc)]
      : [systems[item.he], item.lenh_con ? "lệnh cài còn " + Math.ceil(item.lenh_con / 60000) + " phút" : "lệnh cài đã hết hạn, bấm Thêm máy với tên này để tạo lệnh mới"];
    const notes = [work ? "Đang làm " + projectName(live.du_an) + " #" + work + (item.viec?.chi_tiet ? ": " + item.viec.chi_tiet : "") : "", item.thu && !item.thu.dat ? "Việc mẫu không đạt: " + item.thu.ly_do : "", ...wrong.map(check => check.ten + ": " + check.ghi_chu)].filter(Boolean);
    const about = nameOf(ten, facts.filter(Boolean).join(" · "));
    about.append(...notes.map(text => element("div", "agent-note team-said", text)));
    // The sign-ins of the vendors on this machine. Orca takes the one that has used least of those that are on.
    let list = null;
    if (item.tai_khoan?.length && item.trang_thai !== "cho-cai") {
      list = element("ul", "team-accounts");
      for (const one of item.tai_khoan) {
        const key = one.hang + "/" + one.id, off = (item.tat || []).includes(key), entry = element("li"), full = one.dung !== null && one.dung >= 95, label = (off ? "Cho dùng" : "Tắt") + " tài khoản";
        entry.append(element("span", "agent-note", [vendors[one.hang] || one.hang, one.ten, one.goi, one.dung === null ? "chưa rõ hạn mức" : "đã dùng " + Math.round(one.dung) + "%"].filter(Boolean).join(" · ")), ...(off ? [deliveryTag("Đã tắt", "hold")] : full ? [deliveryTag("Hết hạn mức", "danger")] : []),
          deliveryButton(off ? "Cho dùng" : "Tắt", "", () => decide({ id: null, action: "may-tai-khoan", title: label + ": " + ten, ok: off ? "Cho dùng" : "Tắt", body: [line((vendors[one.hang] || one.hang) + " · " + one.ten + (one.goi ? " · " + one.goi : "")), line(off ? "Ticket sau có thể dùng tài khoản này." : "Ticket sau không dùng tài khoản này. Việc đang chạy không bị dừng.")],
            payload: () => ({ may: ten, tai_khoan: key, tat: !off }) }), name + "-tk-" + key));
        list.append(entry);
      }
    }
    const away = item.trang_thai !== "cho-cai" && !item.noi;
    return [about, away ? deliveryTag("Mất kết nối", "danger") : null, live?.nghi ? deliveryTag("Bảo trì", "hold") : null, deliveryTag(item.kiem_lai ? "Chờ kiểm lại" : item.ten_trang_thai, item.kiem_lai ? "hold" : machineTones[item.trang_thai]), ...buttons, list];
  }

  function serverSetupNode() {
    const sup = data.bo_chay || { chay: false }, openInServer = serverGuide?.where === "server";
    const statusText = data.chua_khoi_tao
      ? "Bộ chạy Agent system chưa chạy lần nào trên máy chủ. Bấm Thêm máy chủ để xem hướng dẫn cài đặt."
      : sup.chay
        ? "Bộ chạy máy chủ đang hoạt động" + (sup.nhip ? " · nhịp gần nhất lúc " + when(sup.nhip) : "") + "."
        : "Bộ chạy máy chủ chưa chạy (nhịp đã quá 15 giây hoặc chưa khởi động).";
    const actions = element("div", "delivery-actions team-choices");
    const addBtn = deliveryButton("Thêm máy chủ", "", () => { if (openInServer) { serverGuide = null; draw(); } else void openServerGuide("macos", "server"); }, "team-server-add");
    addBtn.setAttribute("aria-expanded", String(openInServer));
    actions.append(addBtn);
    return cardWithId(
      "team-card-server",
      "Máy chủ",
      actions,
      line(statusText),
      element("p", "agent-note", "Máy chủ điều phối chỉ chạy bộ điều phối và trang Admin trên macOS hoặc Linux, không cần cài Orca hay công cụ AI."),
      openInServer && serverGuideNode(),
    );
  }

  function machinesNode() {
    const tram = data.may_tram || { ds: [], cong: { chay: false } }, live = new Map(data.may.map(machine => [machine.ten, machine])), here = tram.ds.filter(item => item.trang_thai !== "da-go"), known = new Set(tram.ds.map(item => item.ten));
    const actions = element("div", "delivery-actions team-choices"), info = infoButton("Hướng dẫn cài máy mới", () => { if (guide) { guide = null; draw(); } else void openGuide("windows"); }, "team-guide");
    info.setAttribute("aria-expanded", String(Boolean(guide)));
    actions.append(deliveryButton("Thêm máy trạm", "", addMachine, "team-may-add"), info);
    // Used, cancelled or too late. What was on the page before it was added does not know it yet.
    if (install && install.old !== data && !here.some(item => item.ten === install.ten && item.trang_thai === "cho-cai" && item.lenh_con)) install = null;
    const own = data.may.filter(machine => !known.has(machine.ten)); // started by hand next to the queue
    const gone = tram.ds.filter(item => item.trang_thai === "da-go").map(item => item.ten);
    return cardWithId("team-card-machines", "Máy trạm", actions, tram.loi && line(tram.loi), !tram.loi && !tram.cong.chay && line("Cổng máy trên máy chủ chưa chạy, nên chưa thêm được máy ở xa."),
      install && part("Chạy lệnh này trên máy " + install.ten, secretCommand(install.lenh)), guide && guideNode(),
      here.length + own.length ? rows([...here.map(item => machineRow(item, live.get(item.ten))), ...own.map(machine => [nameOf(machine.ten, machine.dang_lam ? "Đang làm " + projectName(machine.du_an) + " #" + machine.dang_lam : "Rảnh"),
        deliveryTag(!machine.noi ? "Mất kết nối" : machine.nghi ? "Bảo trì" : machine.on_dinh ? "Sẵn sàng" : "Vừa kết nối lại", !machine.noi ? "danger" : machine.nghi || !machine.on_dinh ? "hold" : "ok"),
        deliveryButton(machine.nghi ? "Cho nhận việc" : "Bảo trì", "", () => decide({ id: null, action: "may-nghi", title: (machine.nghi ? "Cho nhận việc: " : "Bảo trì: ") + machine.ten, ok: machine.nghi ? "Cho nhận việc" : "Bảo trì",
          body: [line(machine.nghi ? "Máy được giao việc trở lại." : "Máy làm xong việc đang có rồi không nhận việc mới.")], payload: () => ({ may: machine.ten, nghi: !machine.nghi }) }), "team-may-" + machine.ten)])], cells => cells) : line("Chưa có máy nào."),
      gone.length ? element("p", "agent-note", "Đã gỡ: " + gone.join(", ") + ". Số liệu và lịch sử vẫn còn.") : null);
  }

  // --- github -------------------------------------------------------------------
  const GH_CODE = /^[A-Z0-9]{4}-[A-Z0-9]{4}$/;

  const signingIn = () => ["khoi-tao", "cho"].includes(data?.github?.dang_nhap?.trang_thai);
  const stopGitHub = () => decide({ id: null, action: "gh-huy", title: "Hủy kết nối GitHub", ok: "Hủy kết nối", body: [line("Dừng phiên đăng nhập GitHub đang chờ xác nhận.")], done: () => { ghNotice = null; } });

  /** The sign-in as it is now: the same words on the card and in the box that follows it. */
  function loginSteps(login) {
    if (login?.trang_thai === "khoi-tao") return ["Đang tạo mã đăng nhập GitHub…"];
    if (login?.trang_thai === "cho" && GH_CODE.test(login.ma || "")) {
      const left = login.het_han ? Math.max(1, Math.ceil((login.het_han - Date.now()) / 60000)) : 15, openLine = element("p", "");
      openLine.append("Mở ", externalLink(data.github.trang_ma), " và nhập mã trên (còn khoảng " + left + " phút). Trang sẽ tự cập nhật khi xong.");
      return ["Mã đăng nhập GitHub (dùng một lần)", secretCommand(login.ma), openLine];
    }
    if (login?.trang_thai === "xong" && login.ten) return ["Kết nối GitHub gần nhất", line("Đã kết nối @" + login.ten + "." + (login.du_an_ghi?.length ? " Có quyền ghi: " + login.du_an_ghi.map(projectName).join(", ") + "." : ""))];
    if (login?.trang_thai === "loi" || login?.trang_thai === "huy") return ["Kết nối GitHub gần nhất", line(login.loi || "Đã hủy kết nối GitHub.")];
    return null;
  }

  /** The code must be in front of the Owner: the button is also in the setup list, far above the card that has it. */
  function paintStep() {
    if (!stepBox.open) return;
    if (stepOf === "telegram") return paintAccount();
    const login = data?.github?.dang_nhap, key = JSON.stringify([login, login?.het_han && Math.ceil((login.het_han - Date.now()) / 60000)]);
    if (key === stepKey) return;
    stepKey = key;
    $("team-step-body").replaceChildren(part(...(loginSteps(login) || ["Đang chờ máy chủ trả lời…"])));
    $("team-step-cancel").hidden = !signingIn();
  }
  function openStep(of = "github") {
    stepKey = "";
    stepOf = of;
    setText($("team-step-title"), of === "github" ? "Đăng nhập GitHub" : "Kết nối tài khoản Telegram");
    $("team-step-close").classList.toggle("delivery-primary", of === "github"); // the other has its own main button
    if (!stepBox.open) stepBox.showModal();
    $("team-step-title").focus({ preventScroll: true });
    paintStep();
  }

  function connectGitHub() {
    if (signingIn()) return openStep(); // the code that waits, not a second one
    const tokenInput = textInput("gh-token", "", false);
    tokenInput.type = "password";
    tokenInput.autocomplete = "off";
    tokenInput.maxLength = 400;
    let wantsCode = false;
    const alt = element("details");
    alt.append(element("summary", "agent-note", "Hoặc dán khóa giới hạn quyền (fine-grained token)"),
      line("Chỉ dùng khi bạn muốn cấp quyền hẹp cho vài kho mã. Nếu bỏ trống, hệ thống sẽ tạo mã đăng nhập qua trình duyệt."),
      dialogField("Khóa GitHub (fine-grained token)", tokenInput));
    decide({
      id: null,
      action: () => fieldValue("gh-token").trim() ? "gh-khoa" : "gh-bat-dau",
      title: "Kết nối GitHub",
      ok: "Tiếp tục",
      body: [
        line("Đăng nhập bằng trình duyệt sẽ cấp quyền truy cập toàn bộ kho mã của tài khoản GitHub đó."),
        line("Một tài khoản dùng được cho mọi dự án mà tài khoản đó có quyền ghi. Thêm tài khoản mới không thay tài khoản cũ."),
        alt,
      ],
      payload: () => { const khoa = fieldValue("gh-token").trim(); wantsCode = !khoa; return khoa ? { khoa } : {}; },
      clearSecret: () => { tokenInput.value = ""; },
      done: reply => {
        const res = reply?.result;
        if (res?.loai === "pat" && res.ten) {
          ghNotice = { text: "Đã lưu khóa của @" + res.ten + (res.du_an_ghi?.length ? ". Có quyền ghi: " + res.du_an_ghi.map(projectName).join(", ") + "." : ".") + (res.ghi_chu ? " " + res.ghi_chu : "") };
          return;
        }
        if (!wantsCode) return;
        ghNotice = null;
        data.github.dang_nhap = res?.trang_thai ? res : { trang_thai: "khoi-tao" }; // until the next answer of the server
        openStep();
      },
    });
  }

  function githubNode() {
    const gh = data.github || { dang_nhap: null, ds: [], du_an: [] };
    const login = gh.dang_nhap;
    const actions = element("div", "delivery-actions team-choices");
    actions.append(deliveryButton("Kết nối GitHub", "", connectGitHub, "team-gh-connect"));
    const steps = loginSteps(login), loginPanel = steps && part(...steps, signingIn() && deliveryButton("Hủy", "", stopGitHub, "team-gh-huy"));

    let noticeNode = null;
    if (ghNotice) {
      const p = element("p", "agent-note team-said");
      p.append(ghNotice.text);
      if (ghNotice.url) p.append(externalLink(ghNotice.url), ".");
      noticeNode = p;
    }

    const projectList = gh.du_an.length ? rows(gh.du_an, item => {
      const who = item.nguoi ? "Tài khoản: @" + item.nguoi + (item.khac?.length ? " (cũng ghi được: " + item.khac.map(n => "@" + n).join(", ") + ")" : "") : "";
      const checked = item.kiem_luc ? "kiểm tra lúc " + when(item.kiem_luc) : "chưa kiểm tra";
      const about = nameOf(item.ten, [item.repo, who, checked].filter(Boolean).join(" · "));
      if (item.trang_thai === "hong" && item.loi) about.append(element("div", "agent-note team-said", "Hỏng: " + item.loi));
      if (item.ghi_chu) about.append(element("div", "agent-note team-said", item.ghi_chu));
      const tag = item.trang_thai === "ok" ? deliveryTag("Dùng được", "ok")
        : item.trang_thai === "hong" ? deliveryTag("Hỏng", "danger")
        : deliveryTag("Chưa kết nối", "idle");
      return [about, tag];
    }) : line("Chưa có dự án nào.");

    const accounts = gh.ds || [];
    const accountList = accounts.length ? part("Tài khoản đã kết nối", rows(accounts, acc => {
      const kind = acc.loai === "gh" ? "Đăng nhập GitHub" : "Khóa giới hạn quyền";
      const serves = acc.du_an?.length ? "ghi được: " + acc.du_an.map(projectName).join(", ") : "chưa ghi được dự án nào";
      const checked = acc.kiem_luc ? "kiểm tra lúc " + when(acc.kiem_luc) : "chưa kiểm tra";
      const about = nameOf("@" + acc.ten, [kind, serves, checked].join(" · "));
      if (acc.trang_thai === "hong" && acc.loi) about.append(element("div", "agent-note team-said", "Hỏng: " + acc.loi));
      if (acc.ghi_chu) about.append(element("div", "agent-note team-said", acc.ghi_chu));
      const checkBtn = deliveryButton("Kiểm tra", "", () => decide({
        id: null, action: "gh-kiem", title: "Kiểm tra @" + acc.ten, ok: "Kiểm tra",
        body: [line("Kiểm tra quyền đọc và ghi của tài khoản @" + acc.ten + " trên các dự án. Không ghi gì lên GitHub.")],
        payload: () => ({ id: acc.id }),
        done: reply => {
          const r = reply?.result;
          if (!r || r.dang_lam) return;
          ghNotice = { text: r.trang_thai === "ok" ? "Tài khoản @" + r.ten + " dùng được." + (r.ghi_chu ? " " + r.ghi_chu : "") : "Tài khoản @" + r.ten + " hỏng: " + r.loi };
        },
      }), "team-gh-kiem-" + acc.id);
      const removeBtn = deliveryButton("Gỡ", "delivery-danger", () => decide({
        id: null, action: "gh-go", title: "Gỡ tài khoản @" + acc.ten, ok: "Gỡ",
        body: [line("Xóa khóa của @" + acc.ten + " khỏi máy chủ ngay lập tức. Các dự án chỉ dùng tài khoản này sẽ ngừng đẩy mã cho tới khi kết nối lại.")],
        payload: () => ({ id: acc.id }),
        done: reply => {
          const r = reply?.result;
          ghNotice = { text: "Đã xóa khóa của @" + acc.ten + " khỏi máy chủ. Để thu hồi hẳn quyền trên GitHub, mở ", url: r?.thu_hoi_url };
        },
      }), "team-gh-go-" + acc.id);
      return [about, deliveryTag(acc.trang_thai === "ok" ? "Dùng được" : "Hỏng", acc.trang_thai === "ok" ? "ok" : "danger"), checkBtn, removeBtn];
    })) : null;

    return cardWithId("team-card-github", "GitHub", actions, gh.loi && line(gh.loi), loginPanel, noticeNode, projectList,
      gh.du_an.some(item => item.trang_thai !== "ok") && element("p", "agent-note", "Dự án có khóa trong tệp routes vẫn chạy bằng khóa đó, dù ở đây chưa kết nối."), accountList);
  }

  // --- numbers ------------------------------------------------------------------
  // Only on request: they are counted from the whole history of every ticket of the period.
  const span = ({ n, phut }) => n ? (phut < 90 ? phut + " phút" : Math.round(phut / 6) / 10 + " giờ") + " · " + n + " lần" : "Chưa có";
  const share = ({ dat, tong, ty_le }) => tong ? dat + "/" + tong + " (" + ty_le + "%)" : "Chưa có";
  const levels = { de: "dễ", vua: "vừa", kho: "khó", "chua-ro": "chưa rõ độ khó" };
  const few = item => item.du ? null : deliveryTag("Chưa đủ 10 để so sánh", "idle");

  async function count(days) {
    const mine = numbers = { days };
    draw();
    let next;
    try {
      const response = await request("/api/agent-team/kpi/" + days);
      if (!response) return;
      if (!response.ok) throw new Error();
      next = { days, found: (await response.json()).so_lieu };
    } catch { next = { days, failed: true }; }
    if (numbers !== mine || !data) return; // asked again since, or the page was closed
    numbers = next;
    draw();
  }

  function numbersNode() {
    const choices = element("div", "costs-filter-group team-choices"), k = numbers?.found, nodes = [];
    choices.append(...[7, 30, 90].map(days => { const button = deliveryButton(days + " ngày", "", () => { void count(days); }, "team-kpi-" + days); button.setAttribute("aria-pressed", String(numbers?.days === days)); return button; }));
    if (!numbers) nodes.push(line("Chọn khoảng thời gian để đếm từ lịch sử ticket."));
    else if (numbers.failed) nodes.push(line("Chưa đếm được số liệu. Các phần khác vẫn chạy bình thường."));
    else if (!k) nodes.push(line("Đang đếm…"));
    else {
      const [listener, ba, dev, qa] = k.bot;
      const kpis = element("div", "team-summary");
      kpis.append(
        kpiTile("Ticket mới", String(k.ticket.moi), k.ticket.dang_mo + " đang mở · " + k.ticket.dung + " dừng", "#agent-team/tickets"),
        kpiTile("Đã xong", String(k.ticket.xong), "Trong " + numbers.days + " ngày", "#agent-team/tickets"),
        kpiTile("Sửa xong", span(k.toc_do.sua), "Từ lúc bắt đầu", "#agent-team/metrics"),
        kpiTile("Trang thật đúng", share(qa.kiem_trang), "Sau triển khai", "#agent-team/metrics"),
      );
      nodes.push(kpis, part("Ticket và tốc độ, giá trị giữa", pairs([["Ticket", k.ticket.moi + " mới · " + k.ticket.xong + " xong · " + k.ticket.dung + " dừng · " + k.ticket.dang_mo + " đang mở"],
        ["Duyệt đến giao máy", span(k.toc_do.xep_hang)], ["Bắt đầu đến bản sửa", span(k.toc_do.sua)], ["Bản sửa đến PR", span(k.toc_do.giao)],
        ["Token mỗi ticket xong", k.token_moi_ticket === null ? "Chưa có" : k.token_moi_ticket.toLocaleString("vi-VN")]])),
      part("Thời gian chờ bạn, không tính cho máy hay model", pairs([["Duyệt", span(k.owner.duyet)], ["Quyết định", span(k.owner.quyet)], ["Merge", span(k.owner.merge)]])),
      part("Từng model", k.model.length ? rows(k.model, item => [nameOf(item.model, ["đạt ngay lần đầu " + share(item.dat_lan_dau).toLowerCase(), ...item.theo_do_kho.map(one => levels[one.do_kho] + " " + share(one)), "sửa " + span(item.sua).toLowerCase(), item.token.toLocaleString("vi-VN") + " token"].join(" · ")), few(item)]) : line("Chưa có.")),
      part("Từng máy", k.may.length ? rows(k.may, item => [nameOf(item.may, "được giao " + item.giao + " · có bản sửa " + item.ban_sua + " · mất kết nối khi đang làm " + item.mat + " · chuyển sang máy khác " + item.chuyen_di), few(item)]) : line("Chưa có.")),
      part("Từng bot", pairs([["Listener", listener.theo_kenh.map(item => (item.kenh === "owner" ? "bạn giao" : item.kenh) + ": " + item.ticket + " ticket").join(" · ") || "Chưa có"],
        ["BA", ba.lam_ro + " lần làm rõ · " + ba.bi_tra + " lần bị hỏi lại · " + ba.hoi_khach + " lần hỏi khách"], ["DEV", dev.de_xuat + " đề xuất · " + dev.bi_tra + " bị trả lại"],
        ["QA & Release", qa.nghiem_thu + " lần nghiệm thu đạt · " + qa.ci_loi + " lần CI không đạt sau đó · trang thật đúng " + share(qa.kiem_trang).toLowerCase()]])),
      ...(k.lap_lai.length ? [part("Lặp lại ở nhiều ticket. Bạn quyết định có tạo ticket cải tiến không", rows(k.lap_lai, item => [nameOf(item.ten + ": " + item.ticket.length + " ticket", item.ticket.slice(0, 12).map(one => projectName(one.du_an) + " #" + one.so).join(", "))]))] : []),
      element("p", "agent-note", "Chưa đo được: " + k.chua_do.join(", ").toLowerCase() + "."));
    }
    return deliveryCardBlock("Số liệu", choices, ...nodes);
  }

  // --- drawing ------------------------------------------------------------------
  function settlePendingResults(answer) {
    if (!pendingReqs.size || !Array.isArray(answer.ket_qua_yeu_cau)) return;
    for (const [reqId, label] of [...pendingReqs.entries()]) {
      const done = answer.ket_qua_yeu_cau.find(item => item.id === reqId);
      if (!done) continue;
      pendingReqs.delete(reqId);
      sysNotice = done.ok ? label + ": đã hoàn tất." : label + " lỗi: " + (done.message || "không thành công.");
    }
  }

  function draw() {
    const id = chosen(), sec = onlyAgentTeam() ? section() : "all", list = $("team-list");
    main.dataset.section = sec;
    main.dataset.layout = onlyAgentTeam() ? "single" : "split";
    main.classList.toggle("show-ticket", id !== null);
    setText($("team-back"), onlyAgentTeam() ? "← Bảng ticket" : "Danh sách ticket");
    const need = data.ticket.filter(mine).length + data.khong_ro.length + data.nhom_cho.length + (data.nhom_con_lai || 0);
    for (const count of [$("nav-team-count"), $("nav-team-tickets-count")].filter(Boolean)) {
      count.hidden = !need;
      setText(count, String(need));
    }
    if (!shown) return;
    setStatus($("team-status"), data.chua_khoi_tao ? "Bộ chạy chưa chạy lần nào" : data.ticket.length || need ? need ? need + " việc cần bạn quyết định" : "Không có việc nào chờ bạn" : "Chưa có ticket nào");
    const key = JSON.stringify([data.ticket, data.du_an, id]), sorted = [...data.ticket.filter(mine), ...data.ticket.filter(item => !mine(item))]; // what waits for the Owner comes first
    if (key !== listKey) {
      listKey = key;
      reconcileRows(list, sorted, item => String(item.id), (node, item) => {
        const button = element("button"), foot = element("span", "team-line");
        button.type = "button";
        if (item.id === id) button.setAttribute("aria-current", "true");
        foot.append(deliveryTag(item.bot ? "Bot Orca đang quyết" : item.ten_trang_thai, item.bot ? "run" : tones[item.trang_thai] || "run"), element("span", "agent-note", projectName(item.du_an) + " · Ưu tiên " + item.uu_tien));
        button.append(element("strong", "", "#" + item.so + " " + item.tieu_de), foot);
        button.addEventListener("click", () => { location.hash = "#agent-team/" + item.id; });
        const focused = !$("delivery-confirm")?.open && node.contains(document.activeElement);
        node.replaceChildren(button);
        if (focused) button.focus({ preventScroll: true });
      });
    }
    const boChayKey = data.bo_chay && { ...data.bo_chay, nhip: data.bo_chay.nhip ? Math.floor(data.bo_chay.nhip / 60000) : null };
    const view = JSON.stringify(id === null ? { sec, ...data, only: onlyAgentTeam(), csrf_token: "", confirm_seconds: 0, bo_chay: boChayKey, numbers, costs, costsDays, costsBot, install: install?.lenh, guide, serverGuide, ghNotice, tgNotice, reportLink, projNotice, sysNotice,
      may_tram: data.may_tram && { ...data.may_tram, ds: data.may_tram.ds.map(({ luc, lenh_con, viec, ...item }) => ({ ...item, luc: ago(luc), con: Math.ceil((lenh_con ?? 0) / 60000), viec: viec?.chi_tiet })) },
      may: data.may.map(machine => ({ ...machine, luc: 0 })) } : ticket && [sec, ticket.ticket, ticket.da_xem, ticket.tien_do]);
    if (view === bodyKey) return;
    bodyKey = view;
    const dialogOpen = Boolean($("delivery-confirm")?.open);
    const open = new Set([...body.querySelectorAll("details[open][data-key]")].map(node => node.dataset.key));
    const focus = !dialogOpen && body.contains(document.activeElement) ? document.activeElement.dataset.key : "";
    body.replaceChildren(...(id === null ? overviewNodes(sec) : ticket ? ticketNodes() : [line("Không có ticket này.")]));
    for (const node of body.querySelectorAll("details[data-key]")) if (open.has(node.dataset.key)) node.open = true;
    const screenKey = sec + ":" + id;
    if (drawn !== screenKey) body.parentElement.scrollTop = 0;
    drawn = screenKey;
    if (focus) body.querySelector('[data-key="' + CSS.escape(focus) + '"]')?.focus({ preventScroll: true });
  }

  async function load() {
    clearTimeout(timer);
    const turn = ++asked, id = chosen();
    try {
      const response = await request("/api/agent-team");
      if (!response || turn !== asked) return;
      if (!response.ok) throw new Error();
      const answer = await response.json();
      if (turn !== asked) return;
      if ($("team-view-link")) $("team-view-link").hidden = onlyAgentTeam() || !answer.configured;
      if (!answer.configured) { setStatus($("team-status"), "Agent system chưa được cài trên máy này."); return; }
      let one = null;
      if (id !== null && shown && !answer.chua_khoi_tao) {
        const reply = await request("/api/agent-team/tickets/" + id);
        if (!reply || turn !== asked) return;
        if (!reply.ok && reply.status !== 404) throw new Error();
        one = reply.ok ? await reply.json() : null;
        if (turn !== asked) return;
      }
      settlePendingResults(answer);
      data = answer;
      ticket = one;
      if (shown) setConfirm?.(data.confirm_seconds);
      draw();
      if (shown && tgLogin() && tgLogin().phien !== tgLeft && !stepBox.open && !$("delivery-confirm")?.open) openStep("telegram"); // the page was loaded again in the middle
      paintStep();
    } catch {
      if (turn === asked && shown) setStatus($("team-status"), "Chưa đọc được Agent system. Đang thử lại.");
    }
    const fast = shown && (signingIn() || Boolean(tgLogin()) || Boolean(data?.cai_dat?.bao_cao_dang_cho) || pendingReqs.size > 0);
    if (turn === asked && active()) timer = setTimeout(load, fast ? 2000 : shown ? POLL : POLL * 12);
  }

  $("team-step-close").addEventListener("click", leaveStep);
  stepBox.addEventListener("cancel", event => { event.preventDefault(); leaveStep(); });
  $("team-step-cancel").addEventListener("click", () => { if (stepOf === "telegram") return void stopAccount(); stepBox.close(); stopGitHub(); });
  $("team-back").addEventListener("click", () => { location.hash = onlyAgentTeam() ? "#agent-team/tickets" : "#agent-team"; });
  return {
    look: load,
    show() { main.hidden = false; shown = true; if (onlyAgentTeam() && section() === "costs" && (!costs || costs.days !== costsDays || costs.bot !== costsBot)) void loadCosts(costsDays, costsBot); if (data && chosen() === null) draw(); void load(); },
    hide() { main.hidden = true; shown = false; stepBox.close(); },
    close() { asked++; costsAsked++; tgLeft = ""; clearTimeout(timer); stepBox.close(); $("team-step-body").replaceChildren(); main.hidden = true; shown = false; data = ticket = numbers = costs = install = guide = serverGuide = ghNotice = tgNotice = scanNotice = reportLink = projNotice = sysNotice = null; scanningGroups = false; costsDays = 7; costsBot = "all"; pendingReqs = new Map(); listKey = bodyKey = drawn = ""; $("team-list").replaceChildren(); body.replaceChildren(); $("team-view-link").hidden = $("nav-team-count").hidden = true; if ($("nav-team-tickets-count")) $("nav-team-tickets-count").hidden = true; },
  };
};
