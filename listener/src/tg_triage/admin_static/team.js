// The page "Năm bot". app.js hands over the parts it is built from: controls, dialog, stepper, trace and requests.
// It only shows what agent-team/core/owner.mjs says and sends what the Owner decides. No rule of a ticket is repeated here.
window.agentTeam = parts => {
  "use strict";
  const { $, element, setText, setStatus, reconcileRows, request, renderStepper, renderTrace, deliveryButton, deliveryTag, deliveryCardBlock,
    pairs, textArea, textInput, dialogField, fieldValue, wrapControl, openDeliveryDialog, setConfirm, secretCommand, active } = parts;
  const POLL = 5000;
  const main = $("team-dashboard"), body = $("team-body");
  const labels = ["Làm rõ", "Tái hiện", "Đề xuất", "Duyệt", "Sửa", "Kiểm", "Merge", "Kiểm trang", "Xong"];
  const at = { "dang-lam-ro": 0, "cho-khach": 0, "dang-tai-hien": 1, "dang-de-xuat": 2, "cho-duyet": 3, "san-sang": 4, "dang-lam": 4, "dang-chuyen": 4,
    "dang-kiem": 5, "dang-giao": 5, "cho-merge": 6, "da-trien-khai": 7, "hoan-thanh": 9 };
  const tones = { "cho-duyet": "need", "cho-owner": "need", "cho-merge": "need", "cho-khach": "hold", "hoan-thanh": "ok", "da-dung": "idle" };
  const mine = ticket => !ticket.bot && ["cho-duyet", "cho-owner"].includes(ticket.trang_thai) || ticket.trang_thai === "cho-merge" && !ticket.uy_quyen;
  const FULL = 2; // `uy_quyen` of a ticket, as in flow.mjs
  const places = [["dang-lam-ro", "BA làm rõ lại"], ["dang-tai-hien", "QA tái hiện lại"], ["dang-de-xuat", "DEV đề xuất lại"], ["san-sang", "Làm tiếp theo đề xuất đã duyệt"]];
  const alwaysAsk = ["uy-quyen", "uy-quyen-nhanh", "chay-lai", "kenh", "may-them", "may-duyet", "may-go", "gh-bat-dau", "gh-khoa", "gh-go"]; // as in agent_team_admin.py
  const said = { tao: "Tạo ticket", "hoi-khach": "Hỏi người gửi", "khach-tra-loi": "Người gửi trả lời", "bo-sung": "Người gửi bổ sung", "ro-loi": "Đã rõ, cần tái hiện", "ro-viec": "Đã rõ",
    "tai-hien-duoc": "Tái hiện được", "khong-tai-hien": "Không tái hiện được", "de-xuat": "Đề xuất cách sửa", duyet: "Duyệt đề xuất", "tra-lai": "Trả lại đề xuất", "giao-may": "Giao cho máy", "bat-dau": "Bắt đầu sửa", "tra-ba": "Hỏi lại BA", "tra-qa": "Hỏi lại QA", "thieu-bang-chung": "Thiếu ảnh nghiệm thu, QA kiểm lại",
    "tra-ban-sua": "Đã có bản sửa", "mat-may": "Mất kết nối máy", "nghiem-thu-dat": "Nghiệm thu đạt", "khong-dat": "Không đạt, sửa lại", "da-tao-pr": "Đã có PR", "ci-loi": "CI không đạt", "bat-dau-merge": "Bắt đầu merge",
    "da-merge": "Đã merge và triển khai", "merge-loi": "Merge có vấn đề", "kiem-dat": "Trang thật đã đúng", "kiem-khong-dat": "Trang thật chưa đúng", "hoi-owner": "Hỏi Owner", "tra-loi": "Trả lời",
    "uu-tien": "Đổi ưu tiên", "uy-quyen": "Ủy quyền merge", "thu-hoi": "Thu hồi ủy quyền", dung: "Dừng ticket" };
  let data = null, ticket = null, numbers = null, install = null, guide = null, ghNotice = null, listKey = "", bodyKey = "", drawn = null, timer = 0, asked = 0, shown = false;

  const chosen = () => Number(/^#agent-team\/([1-9]\d{0,9})$/.exec(location.hash)?.[1]) || null;
  const when = iso => new Date(iso).toLocaleString("vi-VN", { hour: "2-digit", minute: "2-digit", day: "2-digit", month: "2-digit" });
  const projectName = ma => data.du_an.find(project => project.ma === ma)?.ten || ma;
  const quote = text => element("p", "delivery-quote team-said", text);
  const bullets = lines => { const list = element("ul", "team-bullets"); list.append(...lines.map(line => element("li", "", line))); return list; };

  // --- decisions ----------------------------------------------------------------
  /** `spec`: { title, ok, action, body, payload }. Nothing is sent before the Owner has confirmed. */
  function decide(spec) {
    const id = spec.id ?? null, seen = id === null ? null : ticket.da_xem, askNow = typeof spec.action === "function" ? true : alwaysAsk.includes(spec.action);
    openDeliveryDialog({ payload: () => ({}), ...spec, done: undefined, ticket: askNow ? null : id ?? 0, revision: null, // null always asks for the password
      accepted: reply => { spec.done?.(reply); void load(); return ""; },
      send: async password => {
        const action = typeof spec.action === "function" ? spec.action() : spec.action;
        const response = await request("/api/agent-team/commands", { method: "POST", headers: { "Content-Type": "application/json", "X-CSRF-Token": data.csrf_token },
          body: JSON.stringify({ action, id, seen, data: spec.payload?.() ?? {}, confirm_password: password }) });
        if (response?.status === 409) void load();
        return response;
      } });
  }
  const line = text => element("p", "", text);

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
    const t = ticket.ticket, stopped = ["cho-owner", "da-dung"].includes(t.trang_thai);
    const came = ticket.lich_su.findLast(event => event.den === t.trang_thai && event.tu !== event.den); // what brought it here
    const before = stopped ? came?.tu : t.trang_thai;
    const head = element("div", "team-head"), current = at[before] ?? 0;
    const known = ticket.lich_su.findLast(event => event.su_kien.startsWith("ro-"))?.su_kien === "ro-viec"; // a task: there is no bug to reproduce
    head.append(element("h2", "", "#" + t.so + " " + t.tieu_de), renderStepper(known ? labels.filter((_, step) => step !== 1) : labels, [known && current > 1 ? current - 1 : current, t.trang_thai === "hoan-thanh" ? "done" : stopped ? "failed" : tones[t.trang_thai] ? "wait" : "active"]));
    const buttons = element("div", "delivery-actions");
    buttons.append(...actions(t));
    const question = stopped || t.trang_thai === "cho-khach" ? came?.du_lieu.cau_hoi || came?.du_lieu.ly_do : "";
    const nodes = [head, deliveryCardBlock("Hiện tại", pairs([["Dự án", projectName(t.du_an)], ["Trạng thái", deliveryTag(t.ten_trang_thai, tones[t.trang_thai] || "run")], ["Ưu tiên", t.uu_tien], ["Độ khó", { de: "Dễ", vua: "Vừa", kho: "Khó" }[t.do_kho] || "Chưa rõ"],
      ["Nguồn", t.nguon === "owner" ? "Owner giao" : t.nguon], ...(t.may ? [["Máy", t.may], ["Model", t.model]] : []), ...(t.pr ? [["PR", "#" + t.pr]] : []), ["Ủy quyền", t.uy_quyen === FULL ? "Toàn bộ" : t.uy_quyen ? "Tự merge" : "Chưa"]]),
    question && quote(question), buttons.childElementCount ? buttons : null)];
    if (t.de_xuat) nodes.push(deliveryCardBlock("Đề xuất", element("p", "team-said", t.de_xuat.nguyen_nhan), element("p", "team-said", t.de_xuat.cach_sua), element("p", "agent-note", "Tệp được sửa"), bullets(t.de_xuat.tep),
      ...(t.de_xuat.ke_hoach?.checks?.length ? [element("p", "agent-note", "DEV sẽ kiểm"), bullets(t.de_xuat.ke_hoach.checks)] : [])));
    if (t.tieu_chi) nodes.push(deliveryCardBlock("Tiêu chí nghiệm thu", bullets(t.tieu_chi)));
    nodes.push(deliveryCardBlock("Nội dung người gửi", quote(t.noi_dung)));
    if (ticket.tien_do) {
      const panel = element("div"), work = ticket.tien_do, trace = renderTrace(panel, work, "team");
      panel.append(element("p", "agent-note", [work.model, work.last_detail || work.last_action, work.error].filter(Boolean).join(" · ")), ...(trace ? [trace] : []));
      nodes.push(deliveryCardBlock(work.status === "running" ? "Agent đang làm" : "Lần làm gần nhất", panel));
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
    nodes.push(deliveryCardBlock("Lịch sử", history));
    return nodes;
  }

  // --- all bots -----------------------------------------------------------------
  const rows = (items, make) => { const list = element("ul", "team-rows"); for (const item of items) { const row = element("li"); row.append(...make(item).filter(Boolean)); list.append(row); } return list; };
  const nameOf = (text, note) => { const node = element("div", "team-name"); node.append(element("div", "", text), ...(note ? [element("div", "agent-note", note)] : [])); return node; };

  function channelSpec(channel) {
    const check = (name, label, on) => { const wrap = element("label", "agent-note"), box = element("input"); box.type = "checkbox"; box.id = "delivery-field-" + name; box.checked = on; wrap.append(box, " " + label); return wrap; };
    const id = textInput("channel", channel?.ma, true);
    id.readOnly = Boolean(channel);
    const project = element("select"), known = data.du_an.filter(item => !item.loi);
    project.name = "project";
    for (const item of known) project.append(new Option(item.ten, item.ma));
    if (channel && !known.some(item => item.ma === channel.du_an)) project.prepend(new Option(projectName(channel.du_an), channel.du_an));
    if (channel) project.value = channel.du_an;
    queueMicrotask(() => wrapControl(project));
    return { action: "kenh", title: channel ? "Sửa kênh" : "Gán kênh", ok: "Lưu kênh",
      body: [line("Listener chỉ đọc kênh đã gán. Mỗi kênh chỉ để một hệ thống xử lý."), dialogField("Mã kênh, dạng ket-noi:id", id), dialogField("Dự án", project),
        dialogField("Mã người được gửi yêu cầu, cách nhau bằng dấu phẩy (bỏ trống là mọi người)", textInput("people", channel?.nguoi_gui?.join(", "), false)), check("readonly", "Chỉ đọc, không trả lời trên kênh", channel?.chi_doc ?? false), check("on", "Đang bật", channel?.bat ?? true)],
      payload: () => { const people = fieldValue("people").split(",").map(text => text.trim()).filter(Boolean);
        return { ma: fieldValue("channel").trim(), du_an: fieldValue("project"), nguoi_gui: people.length ? people : null, chi_doc: $("delivery-field-readonly").checked, bat: $("delivery-field-on").checked }; } };
  }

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

  function overviewNodes() {
    const pause = (bot, name, on, all) => deliveryButton((on ? "Cho chạy lại" : "Tạm dừng") + (all ? " tất cả" : ""), all && !on ? "delivery-danger" : "", () => decide({ id: null, action: on ? "chay-lai" : "tam-dung", title: (on ? "Cho chạy lại " : "Tạm dừng ") + name, ok: on ? "Cho chạy lại" : "Tạm dừng",
      body: [line(on ? name + " nhận việc trở lại." : name + " không nhận việc mới, không tạo PR, không merge và không gửi tin cho khách. Việc đang làm vẫn được lưu.")], payload: () => ({ bot }) }), "team-pause-" + bot);
    const nodes = [element("h2", "", "Tổng quan các bot"), deliveryCardBlock("Bot", rows(data.bot, bot => [nameOf(bot.ten, bot.dang_lam + " đang làm · " + bot.cho + " chờ" + (bot.tin_cho_gui ? " · " + bot.tin_cho_gui + " tin chờ gửi" : "")),
      bot.tam_dung && deliveryTag("Tạm dừng", "hold"), data.dung_het ? null : pause(bot.ma, bot.ten, bot.tam_dung)]), pause("tat-ca", "tất cả bot", data.dung_het, true))];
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
    nodes.push(deliveryCardBlock("Kênh của Listener", data.kenh.length ? rows(data.kenh, channel => [nameOf(channel.ma, [projectName(channel.du_an), channel.chi_doc ? "chỉ đọc" : "được trả lời", channel.nguoi_gui ? channel.nguoi_gui.length + " người được gửi" : "mọi người được gửi", channel.tin_cho ? channel.tin_cho + " tin chờ xử lý" : "", channel.loi].filter(Boolean).join(" · ")),
      deliveryTag(channel.loi ? "Lỗi kết nối" : channel.bat ? "Đang bật" : "Đã tắt", channel.loi ? "danger" : channel.bat ? "ok" : "hold"), deliveryButton("Sửa", "", () => decide({ id: null, ...channelSpec(channel) }), "team-kenh-" + channel.ma)]) : line("Chưa gán kênh nào."),
    deliveryButton("Gán kênh", "", () => decide({ id: null, ...channelSpec(null) }), "team-kenh")));
    nodes.push(deliveryCardBlock("Dự án", rows(data.du_an, project => [nameOf(project.ten, project.loi || project.repo), project.loi && deliveryTag("Hồ sơ lỗi", "danger")])));
    nodes.push(numbersNode());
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
    decide({ id: null, action: "may-them", title: "Thêm máy", ok: "Tạo lệnh cài", body: [line("Lệnh cài dùng một lần, trong 15 phút, cho một máy. Máy mới chưa nhận việc cho đến khi bạn duyệt."), dialogField("Tên máy", name), dialogField("Hệ điều hành", system), over],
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

  function machinesNode() {
    const tram = data.may_tram || { ds: [], cong: { chay: false } }, live = new Map(data.may.map(machine => [machine.ten, machine])), here = tram.ds.filter(item => item.trang_thai !== "da-go"), known = new Set(tram.ds.map(item => item.ten));
    const actions = element("div", "delivery-actions team-choices"), info = deliveryButton("i", "team-info", () => { if (guide) { guide = null; draw(); } else void openGuide("windows"); }, "team-guide");
    info.setAttribute("aria-label", "Hướng dẫn cài máy mới");
    info.setAttribute("aria-expanded", String(Boolean(guide)));
    actions.append(deliveryButton("Thêm máy", "", addMachine, "team-may-add"), info);
    // Used, cancelled or too late. What was on the page before it was added does not know it yet.
    if (install && install.old !== data && !here.some(item => item.ten === install.ten && item.trang_thai === "cho-cai" && item.lenh_con)) install = null;
    const own = data.may.filter(machine => !known.has(machine.ten)); // started by hand next to the queue
    const gone = tram.ds.filter(item => item.trang_thai === "da-go").map(item => item.ten);
    return deliveryCardBlock("Máy trạm", actions, tram.loi && line(tram.loi), !tram.loi && !tram.cong.chay && line("Cổng máy trên máy chủ chưa chạy, nên chưa thêm được máy ở xa."),
      install && part("Chạy lệnh này trên máy " + install.ten, secretCommand(install.lenh)), guide && guideNode(),
      here.length + own.length ? rows([...here.map(item => machineRow(item, live.get(item.ten))), ...own.map(machine => [nameOf(machine.ten, machine.dang_lam ? "Đang làm " + projectName(machine.du_an) + " #" + machine.dang_lam : "Rảnh"),
        deliveryTag(!machine.noi ? "Mất kết nối" : machine.nghi ? "Bảo trì" : machine.on_dinh ? "Sẵn sàng" : "Vừa kết nối lại", !machine.noi ? "danger" : machine.nghi || !machine.on_dinh ? "hold" : "ok"),
        deliveryButton(machine.nghi ? "Cho nhận việc" : "Bảo trì", "", () => decide({ id: null, action: "may-nghi", title: (machine.nghi ? "Cho nhận việc: " : "Bảo trì: ") + machine.ten, ok: machine.nghi ? "Cho nhận việc" : "Bảo trì",
          body: [line(machine.nghi ? "Máy được giao việc trở lại." : "Máy làm xong việc đang có rồi không nhận việc mới.")], payload: () => ({ may: machine.ten, nghi: !machine.nghi }) }), "team-may-" + machine.ten)])], cells => cells) : line("Chưa có máy nào."),
      gone.length ? element("p", "agent-note", "Đã gỡ: " + gone.join(", ") + ". Số liệu và lịch sử vẫn còn.") : null);
  }

  // --- github -------------------------------------------------------------------
  const GH_CODE = /^[A-Z0-9]{4}-[A-Z0-9]{4}$/;
  /** The address comes from the server, and only one of GitHub becomes a link. */
  const externalLink = url => {
    const { protocol, host, username } = URL.canParse(url) ? new URL(url) : {};
    if (protocol !== "https:" || host !== "github.com" || username) return element("span", "", "trang cài đặt của GitHub");
    const a = element("a", "", url);
    a.href = url;
    a.target = "_blank";
    a.rel = "noopener noreferrer";
    return a;
  };

  function connectGitHub() {
    const tokenInput = textInput("gh-token", "", false);
    tokenInput.type = "password";
    tokenInput.autocomplete = "off";
    tokenInput.maxLength = 400;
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
      payload: () => { const khoa = fieldValue("gh-token").trim(); return khoa ? { khoa } : {}; },
      done: reply => {
        const res = reply?.result;
        if (res?.loai === "pat" && res.ten) {
          ghNotice = { text: "Đã lưu khóa của @" + res.ten + (res.du_an_ghi?.length ? ". Có quyền ghi: " + res.du_an_ghi.map(projectName).join(", ") + "." : ".") + (res.ghi_chu ? " " + res.ghi_chu : "") };
        } else {
          ghNotice = null;
        }
      },
    });
  }

  function githubNode() {
    const gh = data.github || { dang_nhap: null, ds: [], du_an: [] };
    const login = gh.dang_nhap;
    const actions = element("div", "delivery-actions team-choices");
    actions.append(deliveryButton("Kết nối GitHub", "", connectGitHub, "team-gh-connect"));
    const cancel = () => decide({ id: null, action: "gh-huy", title: "Hủy kết nối GitHub", ok: "Hủy kết nối", body: [line("Dừng phiên đăng nhập GitHub đang chờ xác nhận.")], done: () => { ghNotice = null; } });

    let loginPanel = null;
    if (login?.trang_thai === "khoi-tao") {
      loginPanel = part("Đang tạo mã đăng nhập GitHub…", deliveryButton("Hủy", "", cancel, "team-gh-huy"));
    } else if (login?.trang_thai === "cho" && GH_CODE.test(login.ma || "")) {
      const left = login.het_han ? Math.max(1, Math.ceil((login.het_han - Date.now()) / 60000)) : 15;
      const openLine = element("p", "");
      openLine.append("Mở ", externalLink(gh.trang_ma), " và nhập mã trên (còn khoảng " + left + " phút). Trang sẽ tự cập nhật khi xong.");
      loginPanel = part("Mã đăng nhập GitHub (dùng một lần)", secretCommand(login.ma), openLine, deliveryButton("Hủy", "", cancel, "team-gh-huy"));
    } else if (login?.trang_thai === "xong" && login.ten) {
      const where = login.du_an_ghi?.length ? " Có quyền ghi: " + login.du_an_ghi.map(projectName).join(", ") + "." : "";
      loginPanel = part("Kết nối GitHub gần nhất", line("Đã kết nối @" + login.ten + "." + where));
    } else if (login?.trang_thai === "loi" || login?.trang_thai === "huy") {
      loginPanel = part("Kết nối GitHub gần nhất", line(login.loi || "Đã hủy kết nối GitHub."));
    }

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
          if (!r) return;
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

    return deliveryCardBlock("GitHub", actions, gh.loi && line(gh.loi), loginPanel, noticeNode, projectList,
      gh.du_an.some(item => item.trang_thai !== "ok") && element("p", "agent-note", "Dự án có khóa trong tệp routes vẫn chạy bằng khóa đó, dù ở đây chưa kết nối."), accountList);
  }

  // --- numbers ------------------------------------------------------------------
  // Only on request: they are counted from the whole history of every ticket of the period.
  const span = ({ n, phut }) => n ? (phut < 90 ? phut + " phút" : Math.round(phut / 6) / 10 + " giờ") + " · " + n + " lần" : "Chưa có";
  const share = ({ dat, tong, ty_le }) => tong ? dat + "/" + tong + " (" + ty_le + "%)" : "Chưa có";
  const levels = { de: "dễ", vua: "vừa", kho: "khó", "chua-ro": "chưa rõ độ khó" };
  const few = item => item.du ? null : deliveryTag("Chưa đủ 10 để so sánh", "idle");
  const part = (title, ...nodes) => { const node = element("section"); node.append(element("p", "agent-note", title), ...nodes); return node; };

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
    const choices = element("div", "delivery-actions team-choices"), k = numbers?.found, nodes = [];
    choices.append(...[7, 30, 90].map(days => { const button = deliveryButton(days + " ngày", "", () => { void count(days); }, "team-kpi-" + days); button.setAttribute("aria-pressed", String(numbers?.days === days)); return button; }));
    if (!numbers) nodes.push(line("Chọn khoảng thời gian để đếm từ lịch sử ticket."));
    else if (numbers.failed) nodes.push(line("Chưa đếm được số liệu. Các phần khác vẫn chạy bình thường."));
    else if (!k) nodes.push(line("Đang đếm…"));
    else {
      const [listener, ba, dev, qa] = k.bot;
      nodes.push(part("Ticket và tốc độ, giá trị giữa", pairs([["Ticket", k.ticket.moi + " mới · " + k.ticket.xong + " xong · " + k.ticket.dung + " dừng · " + k.ticket.dang_mo + " đang mở"],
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
  function draw() {
    const id = chosen(), list = $("team-list");
    main.classList.toggle("show-ticket", id !== null || location.hash === "#agent-team" && main.dataset.overview === "1");
    const need = data.ticket.filter(mine).length + data.khong_ro.length + data.nhom_cho.length + (data.nhom_con_lai || 0), count = $("nav-team-count");
    count.hidden = !need;
    setText(count, String(need));
    if (!shown) return;
    setStatus($("team-status"), data.ticket.length || need ? need ? need + " việc cần bạn quyết định" : "Không có việc nào chờ bạn" : "Chưa có ticket nào");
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
        const focused = node.contains(document.activeElement);
        node.replaceChildren(button);
        if (focused) button.focus({ preventScroll: true });
      });
    }
    const view = JSON.stringify(id === null ? { ...data, csrf_token: "", confirm_seconds: 0, numbers, install: install?.lenh, guide, ghNotice, may_tram: data.may_tram && { ...data.may_tram, ds: data.may_tram.ds.map(({ luc, lenh_con, viec, ...item }) => ({ ...item, luc: ago(luc), con: Math.ceil((lenh_con ?? 0) / 60000), viec: viec?.chi_tiet })) }, may: data.may.map(machine => ({ ...machine, luc: 0 })) } : ticket && [ticket.ticket, ticket.da_xem, ticket.tien_do]);
    if (view === bodyKey) return;
    bodyKey = view;
    const open = new Set([...body.querySelectorAll("details[open][data-key]")].map(node => node.dataset.key)), focus = body.contains(document.activeElement) ? document.activeElement.dataset.key : "";
    body.replaceChildren(...(id === null ? overviewNodes() : ticket ? ticketNodes() : [line("Không có ticket này.")]));
    for (const node of body.querySelectorAll("details[data-key]")) if (open.has(node.dataset.key)) node.open = true;
    if (drawn !== id) body.parentElement.scrollTop = 0;
    drawn = id;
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
      $("team-view-link").hidden = !answer.configured;
      if (!answer.configured) { setStatus($("team-status"), "Hệ năm bot chưa được cài trên máy này."); return; }
      let one = null;
      if (id !== null && shown) {
        const reply = await request("/api/agent-team/tickets/" + id);
        if (!reply || turn !== asked) return;
        if (!reply.ok && reply.status !== 404) throw new Error();
        one = reply.ok ? await reply.json() : null;
        if (turn !== asked) return;
      }
      data = answer;
      ticket = one;
      if (shown) setConfirm(data.confirm_seconds);
      draw();
    } catch {
      if (turn === asked && shown) setStatus($("team-status"), "Chưa đọc được hệ năm bot. Đang thử lại.");
    }
    const waitingGh = shown && ["khoi-tao", "cho"].includes(data?.github?.dang_nhap?.trang_thai);
    if (turn === asked && active()) timer = setTimeout(load, waitingGh ? 2000 : shown ? POLL : POLL * 12);
  }

  $("team-overview").addEventListener("click", () => { main.dataset.overview = "1"; if (chosen() === null) draw(); else location.hash = "#agent-team"; });
  $("team-back").addEventListener("click", () => { main.dataset.overview = ""; if (chosen() === null) draw(); else location.hash = "#agent-team"; });
  return {
    look: load,
    show() { main.hidden = false; shown = true; void load(); },
    hide() { main.hidden = true; shown = false; },
    close() { asked++; clearTimeout(timer); main.hidden = true; shown = false; data = ticket = numbers = install = guide = ghNotice = null; listKey = bodyKey = ""; $("team-list").replaceChildren(); body.replaceChildren(); $("team-view-link").hidden = $("nav-team-count").hidden = true; },
  };
};
