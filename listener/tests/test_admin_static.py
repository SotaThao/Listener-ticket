import os
import re
import subprocess
import tempfile
import unittest
from html.parser import HTMLParser
from pathlib import Path

from tg_triage import admin


STATIC_DIR = Path(__file__).resolve().parents[1] / "src" / "tg_triage" / "admin_static"


class Markup(HTMLParser):
    def __init__(self, source):
        super().__init__()
        self.elements = []
        self.text = []
        self.inline_content = []
        self.raw_element = None
        self.feed(source)
        self.close()

    def handle_starttag(self, tag, attrs):
        self.elements.append((tag, dict(attrs)))
        if tag in {"script", "style"}:
            self.raw_element = tag

    def handle_endtag(self, tag):
        if tag == self.raw_element:
            self.raw_element = None

    def handle_data(self, data):
        if self.raw_element and data.strip():
            self.inline_content.append(self.raw_element)
        elif data.strip():
            self.text.append(data.strip())


# The dialog's own password field plus one input and one textarea, built the way app.js builds them.
DELIVERY_FIELD_FLOW = r"""
(() => {
  const dialog = document.getElementById("delivery-confirm");
  for (const tag of ["input", "textarea"]) {
    const node = document.createElement(tag);
    node.className = "field";
    document.getElementById("delivery-confirm-body").append(node);
  }
  dialog.showModal();
  const rgb = c => c.match(/[\d.]+/g).slice(0, 3).map(v => c.startsWith("color(") ? v * 255 : +v);
  const lum = c => rgb(c).map(v => (v /= 255) <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4)
    .reduce((sum, v, i) => sum + v * [0.2126, 0.7152, 0.0722][i], 0);
  const behind = lum(getComputedStyle(dialog).backgroundColor);
  const fields = [...dialog.querySelectorAll("input, textarea")].filter(node => node.getClientRects().length);
  const edges = fields.map(node => {
    const edge = lum(getComputedStyle(node).borderTopColor);
    return (Math.max(edge, behind) + 0.05) / (Math.min(edge, behind) + 0.05);
  });
  document.title = fields.length === 3 && edges.every(value => value >= 3)
    ? "DELIVERY_FIELD_PASS" : "DELIVERY_FIELD_FAIL " + edges.map(value => value.toFixed(2)).join(",");
})();
"""


# What the GĐ2 Agent wrote on a real ticket, plus markup that must stay text.
RESULT_FLOW = r"""
(() => {
  const text = "- **Trang:** `/san-pham/micro-bac` và 11 trang. Đích là `/ky-thuat#huong-dan`.\n"
    + "- **Kết luận ngắn:** Đổi thành **SẢN PHẨM CỦA CHÚNG TÔI**, giữ <img src=x onerror=alert(1)>.\nDòng thường";
  const box = resultSummary(text);
  document.body.replaceChildren(box, ...richLines(["Sửa `a.tsx`", "Chạy **build**"], true));
  const all = selector => [...document.querySelectorAll(selector)].map(node => node.textContent).join("|");
  const ok = all(".gd2-result dt") === "Kết luận|Trang" && all(".gd2-result strong") === "SẢN PHẨM CỦA CHÚNG TÔI"
    && all(".gd2-result code") === "/san-pham/micro-bac|/ky-thuat#huong-dan" && all("ol.rich-list > li") === "Sửa a.tsx|Chạy build"
    && !document.querySelector("img") && all("dd").includes("<img src=x") && !/[*`]/.test(box.textContent)
    && box.lastChild.textContent === "Dòng thường" && document.documentElement.scrollWidth <= innerWidth;
  document.title = ok ? "RESULT_PASS" : "RESULT_FAIL " + box.textContent;
})();
"""


# The page of the five bots: what waits for the Owner, one decision, a refusal in the server's own words, and no page without that system.
TEAM_HTTP = r"""
const sent = [], stamp = "2026-12-26T01:00:00Z", groups = [{ du_an: "demo", kenh: "tg:1", nhom: "8", tin: ["8", "9"], anh: 2, noi_dung: "\n",
  chi_tiet: [{ ma: "8", anh: 1, noi_dung: "" }, { ma: "9", anh: 1, noi_dung: "" }] }];
const lost = ["tg:1/5", "tg:2/22"].map((nguon, i) => ({ id: 4 + i, ticket: 1, so: 7, du_an: "demo", noi_dung: "Ảnh nào?", nguon }));
const placed = [];
const place = more => ({ he: "linux", trang_thai: "san-sang", ten_trang_thai: "Sẵn sàng", thu: null, viec: null, luc: Date.now(), kiem_lai: false, lenh_con: null, noi: true, du_dieu_kien: true, kiem: [{ ma: "dia", ten: "Ổ đĩa", dat: true, bat_buoc: true, ghi_chu: "" }, { ma: "ai", ten: "Đăng nhập AI", dat: true, bat_buoc: true, ghi_chu: "" }],
  that: { ten_may: "<b>pc</b>", he: "linux", he_dieu_hanh: "Linux 6", tai_khoan: "agent", dia_con: 50, orca: "1.4", ai: "Codex" }, ...more });
const tram = { cong: { dia_chi: "http://x", chay: true }, ds: [place({ ten: "Bàn 1", viec: { chi_tiet: "chạy test" }, tat: ["codex/b2"], tai_khoan: [{ hang: "codex", id: "a1", ten: "<i>ab</i>***@gm***", goi: "Team", dung: 96.4, moi: 1, chon: true }, { hang: "codex", id: "b2", ten: "cd***@gm***", goi: "Plus", dung: null, moi: null, chon: false }] }), place({ ten: "Bàn 2", trang_thai: "cho-duyet", ten_trang_thai: "Chờ duyệt", that: { ...place({}).that, he: "windows" } }),
  place({ ten: "Bàn 3", trang_thai: "thu-loi", ten_trang_thai: "Chưa đạt", du_dieu_kien: false, kiem: [{ ma: "dia", ten: "Ổ đĩa", dat: false, bat_buoc: true, ghi_chu: "Còn 2 GB" }] }), place({ ten: "Bàn cũ", trang_thai: "da-go", ten_trang_thai: "Đã gỡ" })] };
const gh = { dang_nhap: null, trang_ma: "https://github.com/login/device", ds: [{ id: "gh-alice", loai: "gh", ten: "alice", trang_thai: "ok", loi: null, ghi_chu: null, kiem_luc: 1798000000000, du_an: ["demo"] }],
  du_an: [{ ma: "demo", ten: "Dự án thử", repo: "To-Chuc/demo", nguoi: "alice", id_nguoi: "gh-alice", khac: ["bob"], trang_thai: "ok", ten_trang_thai: "Dùng được", loi: null, ghi_chu: null, kiem_luc: 1798000000000 },
    { ma: "kho", ten: "kho", repo: "To-Chuc/kho", nguoi: null, id_nguoi: null, khac: [], trang_thai: "chua", ten_trang_thai: "Chưa kết nối", loi: null, ghi_chu: null, kiem_luc: null }] };
const one = { id: 1, da_xem: 3, du_an: "demo", so: 7, tieu_de: "Ảnh <b>méo</b>", trang_thai: "cho-duyet", ten_trang_thai: "Chờ duyệt", uu_tien: 2, may: null, pr: null, nguoi_giu: null, uy_quyen: 0, khach: true };
const other = { ...one, id: 2, da_xem: 2, so: 6, tieu_de: "Đổi màu", trang_thai: "cho-khach", ten_trang_thai: "Chờ khách" };
const delegated = { ...one, id: 3, so: 5, tieu_de: "Việc giao bot", uy_quyen: true, toan_bo: true, bot: true };
const order = "Giữ khung " + "x".repeat(4500) + "\nChỉ trong bản thử nội bộ.";
const event = (id, vai, su_kien, tu, den, du_lieu = {}) => ({ id, luc: stamp, vai, ten_vai: vai, su_kien, tu, den, luot: 1, du_lieu });
const past = [event(1, "listener", "tao", null, "dang-lam-ro"), event(2, "ba", "ro-viec", "dang-lam-ro", "dang-de-xuat"), event(3, "dev", "de-xuat", "dang-de-xuat", "cho-duyet")];
window.fetch = async (path, options = {}) => {
  const reply = (status, data) => new Response(JSON.stringify(data), { status }), common = { configured: MODE !== "none", csrf_token: "b".repeat(64), confirm_seconds: 0 };
  if (path === "/api/me") return reply(200, {});
  if (path === "/api/agent-team") return reply(200, MODE === "none" ? { configured: false } : { ...common, ok: true, dung_het: false, tam_dung: [], bot_orca: { tam_dung: false, luc: 1798000000000 }, ticket: [other, one, delegated], kenh: [], khong_ro: lost, nhom_cho: groups, nhom_con_lai: 5, du_an: [{ ma: "demo", ten: "Dự án thử", repo: "To-Chuc/demo" }, { ma: "kho", ten: "kho", loi: "thiếu repo" }],
    may_tram: tram, github: gh, may: [{ ten: "Bàn 1", luc: 1, nghi: false, noi: true, on_dinh: true, dang_lam: 7, du_an: "demo" }, { ten: "Máy A", luc: 1, nghi: false, noi: false, on_dinh: false, dang_lam: null }], bot: [{ ma: "dev", ten: "DEV", cho: 0, dang_lam: 1, tin_cho_gui: 0, tam_dung: false }] });
  if (path === "/api/agent-team/tickets/1") return reply(200, { ...common, ok: true, lich_su: past, da_xem: past.at(-1).id, tin: 0, tien_do: null, ticket: { ...one, noi_dung: "Ảnh bị méo", nguon: "owner", do_kho: "de", duyet: 0,
    tieu_chi: ["Đúng tỷ lệ"], de_xuat: { nguyen_nhan: "a", cach_sua: "b", tep: ["src/a.tsx"], ke_hoach: { checks: ["TC-1: Đo khung ảnh"] } }, model: null, commit_merge: null } });
  if (path === "/api/agent-team/tickets/2") return reply(200, { ...common, ok: true, da_xem: 2, ticket: { ...other, nguon: "tg:1/8", noi_dung: "Đổi màu", tieu_chi: null },
    lich_su: [past[0], event(2, "ba", "hoi-khach", "dang-lam-ro", "cho-khach", { cau_hoi: "Màu nào?" })] });
  if (path === "/api/agent-team/machine-guide/macos") return reply(500, {});
  if (path.startsWith("/api/agent-team/machine-guide/")) return reply(200, { ...common, ok: true, he: path.split("/").at(-1), muc: [{ so: 1, ten: "Chuẩn bị máy", ma: ["dia"], loi: ["Cần trống 10 GB."], lenh: [{ cho: "Tắt chế độ ngủ", lenh: "lệnh <i>1</i> " + "x".repeat(200) }] },
    { so: 6, ten: "Tài khoản AI", ma: ["ai"], loi: ["Đăng nhập Codex."], lenh: [] }, { so: 7, ten: "Kết nối", ma: [], loi: ["Chạy lệnh cài."], lenh: [] }] });
  if (path === "/api/agent-team/kpi/30") return reply(500, {});
  if (path === "/api/agent-team/kpi/7") return reply(200, { ...common, ok: true, ngay: 7, so_lieu: { ticket: { moi: 4, xong: 2, dung: 0, dang_mo: 2 }, toc_do: { xep_hang: { n: 2, phut: 12.5 }, sua: { n: 2, phut: 120 }, giao: { n: 0, phut: null } },
    owner: { duyet: { n: 1, phut: 30 }, quyet: { n: 0, phut: null }, merge: { n: 0, phut: null } }, token_moi_ticket: 12345, model: [{ model: "<i>m</i>", giao: 2, token: 5000, dat_lan_dau: { dat: 1, tong: 2, ty_le: 50 }, sua: { n: 2, phut: 120 }, du: false, theo_do_kho: [{ do_kho: "de", dat: 1, tong: 2, ty_le: 50 }] }],
    may: [{ may: "Máy A", giao: 12, ban_sua: 11, mat: 1, chuyen_di: 1, du: true }], bot: [{ bot: "listener", theo_kenh: [{ kenh: "tg:1", ticket: 4 }] }, { bot: "ba", lam_ro: 4, bi_tra: 1, hoi_khach: 0 }, { bot: "dev", de_xuat: 4, bi_tra: 1 }, { bot: "qa", nghiem_thu: 2, ci_loi: 0, kiem_trang: { dat: 2, tong: 2, ty_le: 100 } }],
    lap_lai: [{ ten: "CI không đạt", ticket: [{ id: 1, du_an: "demo", so: 7 }, { id: 2, du_an: "demo", so: 6 }, { id: 3, du_an: "demo", so: 5 }] }], chua_do: ["Tin bị Listener bỏ sót"] } });
  if (path === "/api/agent-team/commands") {
    const command = JSON.parse(options.body);
    if (command.action === "uy-quyen-nhanh" && other.da_xem === 2) {
      placed.push(command);
      Object.assign(other, { da_xem: 8, uu_tien: 1 });
      return reply(409, { error: "refused", message: "Có ticket vừa thay đổi. Chưa cấp quyền cho ticket nào." });
    }
    if (["nhom", "tin", "uy-quyen-nhanh"].includes(command.action)) { placed.push(command); return reply(202, { accepted: true }); }
    if (command.action.startsWith("may-")) {
      placed.push(command);
      if (command.action === "may-them") { tram.ds.push(place({ ten: command.data.ten, he: command.data.he, trang_thai: "cho-cai", ten_trang_thai: "Chờ cài", that: null, kiem: null, luc: null, noi: false, lenh_con: 899000, du_dieu_kien: false })); return reply(202, { accepted: true, install: { lenh: "curl LENH-CAI", phut: 15 } }); }
      return reply(202, { accepted: true });
    }
    if (command.action.startsWith("gh-")) {
      placed.push(command);
      if (command.action === "gh-bat-dau") { gh.dang_nhap = { id: "0123456789abcdef", trang_thai: "cho", ma: "AB12-CD34", url: "https://evil.example", het_han: Date.now() + 899000 }; return reply(202, { accepted: true, result: gh.dang_nhap }); }
      if (command.action === "gh-huy") { gh.dang_nhap = { id: "0123456789abcdef", trang_thai: "huy", ma: null, url: null, loi: "Đã hủy kết nối GitHub." }; return reply(202, { accepted: true, result: gh.dang_nhap }); }
      if (command.action === "gh-khoa") { const note = "Khóa giới hạn quyền (fine-grained): chưa xác nhận được quyền ghi."; gh.ds.push({ id: "pat-bob-00112233", loai: "pat", ten: "bob", trang_thai: "ok", loi: null, ghi_chu: note, kiem_luc: 1798000000000, du_an: ["kho"] }); gh.du_an[1] = { ...gh.du_an[1], nguoi: "bob", id_nguoi: "pat-bob-00112233", trang_thai: "ok", ten_trang_thai: "Dùng được", ghi_chu: note, kiem_luc: 1798000000000 }; return reply(202, { accepted: true, result: { id: "pat-bob-00112233", loai: "pat", ten: "bob", du_an_ghi: ["kho"], ghi_chu: note } }); }
      if (command.action === "gh-kiem") { gh.du_an[0] = { ...gh.du_an[0], trang_thai: "hong", ten_trang_thai: "Hỏng: Khóa hết hạn", loi: "Khóa hết hạn" }; return reply(202, { accepted: true, result: { id: command.data.id, ten: "alice", trang_thai: "hong", loi: "Khóa hết hạn" } }); }
      if (command.action === "gh-go") { gh.ds = gh.ds.filter(item => item.id !== command.data.id); return reply(202, { accepted: true, result: { id: command.data.id, ten: "alice", loai: "gh", thu_hoi_url: "https://github.com/settings/applications" } }); }
      return reply(202, { accepted: true });
    }
    sent.push(command);
    if (sent.length === 1) return reply(409, { error: "refused", message: "Ticket vừa thay đổi." });
    Object.assign(one, { trang_thai: "san-sang", ten_trang_thai: "Sẵn sàng" });
    past.push(event(4, "owner", "duyet", "cho-duyet", "san-sang"),
      event(5, "bot-orca", "giao-may", "san-sang", "dang-lam"),
      event(6, "bot-orca", "mat-may", "dang-lam", "dang-chuyen", { con_noi: true, ly_do: "Máy chậm" }),
      event(7, "bot-orca", "giao-may", "dang-chuyen", "dang-lam", { lenh: order }),
      event(8, "dev", "hoi-owner", "dang-lam", "cho-owner", { cau_hoi: "Làm tiếp?" }),
      event(9, "owner", "tra-loi", "cho-owner", "san-sang"));
    return reply(202, { accepted: true });
  }
  return reply(404, {});
};
"""
TEAM_FLOW = r"""
(async () => {
  const until = async (check, what) => {
    for (let i = 0; i < 200; i++) { const value = check(); if (value) return value; await new Promise(r => setTimeout(r, 25)); }
    throw new Error("timeout " + what);
  };
  const expect = (value, what) => { if (!value) throw new Error(what); };
  const $ = id => document.getElementById(id), seen = node => Boolean(node?.getClientRects().length);
  const go = hash => { location.hash = hash; dispatchEvent(new HashChangeEvent("hashchange")); };
  const press = key => document.querySelector('#team-body [data-key="' + key + '"]').click();
  const confirm = async () => { $("delivery-confirm-password").value = "secret"; $("delivery-confirm-form").requestSubmit(); };
  addEventListener("close", event => { if (event.isTrusted) event.stopImmediatePropagation(); }, true); // it would come seconds late
  try {
    if (MODE === "none") {
      await until(() => $("team-status").textContent.includes("chưa được cài"), "answer");
      expect($("team-view-link").hidden, "no link without the five bots");
      document.title = "TEAM_PASS";
      return;
    }
    await until(() => !$("team-view-link").hidden, "five bots are configured");
    go("#agent-team");
    await until(() => $("team-list").children.length === 3, "list");
    expect($("team-list").textContent.indexOf("#7") < $("team-list").textContent.indexOf("#6"), "what waits for the Owner comes first");
    await until(() => seen($("team-body")) && $("team-body").textContent.includes("Mất kết nối"), "overview");
    expect($("nav-team-count").textContent === "9" && $("team-status").textContent.includes("9 việc"), "one ticket, two receipts and all six groups");
    expect($("team-body").textContent.includes("5 nhóm"), "remaining groups");
    expect($("team-list").textContent.includes("Dự án thử · Ưu tiên 2") && $("team-body").textContent.includes("Hồ sơ lỗi"), "the project of a ticket, and a profile that is wrong");
    const body = () => $("team-body").textContent, command = async (key, change, expected, what) => {
      press(key);
      await until(() => $("delivery-confirm").open, what);
      change();
      await confirm();
      await until(() => !$("delivery-confirm").open, what + " sent");
      $("delivery-confirm").dispatchEvent(new Event("close"));
      const got = placed.shift();
      expect(got.id === null && got.confirm_password === "secret" && JSON.stringify([got.action, got.data]) === JSON.stringify(expected), what + ": " + JSON.stringify(got));
    };
    for (const text of ["Đang làm Dự án thử #7: chạy test", "<b>pc</b>", "Ổ đĩa: Còn 2 GB", "Đã gỡ: Bàn cũ"]) expect(body().includes(text), "machines: " + text);
    expect(!document.querySelector('[data-key="team-may-Bàn 3-may-duyet"]') && document.querySelector('[data-key="team-may-Bàn 2-may-duyet"]'), "only a machine that passed its checks can be approved");
    expect(document.querySelector('[data-key="team-guide"]').getAttribute("aria-label") === "Hướng dẫn cài máy mới", "the button i has a name");
    // The ticket the bot of Orca is deciding is not counted as waiting for the Owner; the count above says so.
    expect(body().includes("Được quyết thay bạn ở #5"), "what the bot may decide");
    expect(body().includes("Codex · <i>ab</i>***@gm*** · Team · đã dùng 96%") && body().includes("chưa rõ hạn mức") && !document.querySelector(".team-accounts i"), "accounts are text");
    await command("team-may-Bàn 1-tk-codex/a1", () => {}, ["may-tai-khoan", { may: "Bàn 1", tai_khoan: "codex/a1", tat: true }], "an account off");
    await command("team-may-Bàn 1-tk-codex/b2", () => {}, ["may-tai-khoan", { may: "Bàn 1", tai_khoan: "codex/b2", tat: false }], "an account on");
    press("team-uy-quyen-nhanh");
    for (const box of $("delivery-confirm-body").querySelectorAll("input[type=checkbox]")) box.click();
    await confirm();
    await until(() => $("delivery-confirm-error").textContent.includes("Chưa cấp quyền cho ticket nào"), "stale batch refusal");
    expect(JSON.stringify(placed.shift().data.ds) === JSON.stringify([{ id: 2, da_xem: 2 }, { id: 1, da_xem: 3 }]), "displayed versions");
    await until(() => $("team-list").textContent.includes("Ưu tiên 1"), "list reloaded after conflict");
    $("delivery-cancel").click();
    $("delivery-confirm").dispatchEvent(new Event("close"));
    await command("team-uy-quyen-nhanh", () => {
      const boxes = [...$("delivery-confirm-body").querySelectorAll("input[type=checkbox]")];
      expect(boxes.map(box => box.value).join() === "2,1" && !boxes[0].checkValidity(), "only the open ones without it, and none is chosen");
      expect($("delivery-confirm-body").textContent.includes("duyệt đề xuất, chọn máy") && $("delivery-confirm").scrollWidth <= $("delivery-confirm").clientWidth, "what it means, and it fits");
      for (const rule of ["10 phút", "máy cũ", "đã được duyệt lúc bạn cấp quyền", "lập lại đề xuất"]) expect($("delivery-confirm-body").textContent.includes(rule), "delegation: " + rule);
      boxes[0].click();
    }, ["uy-quyen-nhanh", { ds: [{ id: 2, da_xem: 8 }] }], "the quick way");
    press("team-guide");
    await until(() => body().includes("Tắt chế độ ngủ"), "guide");
    press("team-guide-linux");
    await until(() => document.querySelector(".team-steps li .delivery-tag, .team-steps li [class*=tag]"), "the results of the machine that is being added");
    expect(document.querySelector(".team-guide").textContent.includes("của máy Bàn 2") && document.querySelector(".team-steps").textContent.includes("Đạt"), "the first machine with that system that waits");
    expect(document.querySelector(".team-steps code").textContent.startsWith("lệnh <i>1</i>") && !document.querySelector(".team-steps i"), "a command is text");
    expect(document.documentElement.scrollWidth <= innerWidth, "the guide fits on the screen");
    press("team-guide-macos");
    await until(() => body().includes("Chưa tải được hướng dẫn"), "a guide that fails");
    await command("team-may-Bàn 2-may-duyet", () => expect($("delivery-confirm-body").textContent.includes("Hệ điều hành khác") && $("delivery-confirm-body").textContent.includes("<b>pc</b>"), "what the machine really is"), ["may-duyet", { may: "Bàn 2" }], "approve");
    await command("team-may-Bàn 1-may-go", () => { expect($("delivery-confirm-body").textContent.includes("Việc #7") && $("delivery-confirm-body").textContent.includes("Nếu hết lượt, bạn quyết"), "the work it has and the move limit"); $("delivery-confirm-body").querySelector("input[type=checkbox]").checked = true; }, ["may-go", { may: "Bàn 1", ngay: true }], "remove");
    await command("team-may-add", () => { $("delivery-field-name").value = " Bàn 4 "; $("delivery-field-system").value = "linux"; }, ["may-them", { ten: "Bàn 4", he: "linux", thay: false }], "add");
    await until(() => body().includes("Chạy lệnh này trên máy Bàn 4") && body().includes("curl LENH-CAI") && body().includes("lệnh cài còn 15 phút"), "the command");
    await until(() => body().includes("Trạng thái từng mục sẽ hiện khi máy mới chạy lệnh cài"), "not the results of another machine");
    expect(body().split("curl LENH-CAI").length === 2, "the command is there once");
    tram.ds.at(-1).lenh_con = 0;
    dispatchEvent(new HashChangeEvent("hashchange"));
    await until(() => !body().includes("curl LENH-CAI"), "a command that is over is not shown any more");
    for (const text of ["To-Chuc/demo", "Tài khoản: @alice (cũng ghi được: @bob)", "Chưa kết nối"]) expect(body().includes(text), "github card: " + text);
    await command("team-gh-connect", () => expect($("delivery-confirm-body").textContent.includes("toàn bộ kho mã của tài khoản GitHub đó"), "full-access warning"), ["gh-bat-dau", {}], "github device login");
    const step = $("team-step");
    expect(step.open && step.textContent.includes("AB12-CD34") && step.querySelector("a").href === "https://github.com/login/device", "the code comes up by itself");
    expect(step.scrollWidth <= step.clientWidth, "the box of the code fits");
    await until(() => body().includes("AB12-CD34") && body().includes("https://github.com/login/device"), "github device code");
    $("team-step-close").click();
    press("team-gh-connect");
    expect(step.open && !$("delivery-confirm").open, "a sign-in that waits shows its code again and asks for no second one");
    $("team-step-close").click();
    expect(!body().includes("evil.example"), "device link is always fixed");
    gh.trang_ma = "https://github.com.evil.example/login"; dispatchEvent(new HashChangeEvent("hashchange"));
    await until(() => body().includes("Mở trang cài đặt của GitHub"), "an address outside GitHub is no link");
    expect(![...document.querySelectorAll("#team-body a")].some(a => a.href.includes("evil.example")), "no foreign link");
    gh.trang_ma = "https://github.com/login/device";
    expect(document.documentElement.scrollWidth <= innerWidth, "github device panel fits");
    await command("team-gh-huy", () => {}, ["gh-huy", {}], "cancel github login");
    await until(() => body().includes("Đã hủy kết nối GitHub."), "github cancelled");
    await command("team-gh-connect", () => {}, ["gh-bat-dau", {}], "sign in again");
    gh.dang_nhap = { id: "0123456789abcdef", trang_thai: "xong", ma: null, ten: "alice", du_an_ghi: ["demo"] };
    await until(() => step.textContent.includes("Đã kết nối @alice"), "the box says when it is done");
    expect($("team-step-cancel").hidden && !step.textContent.includes("AB12-CD34"), "nothing left to cancel");
    $("team-step-close").click();
    await command("team-gh-connect", () => { $("delivery-confirm-body").querySelector("details").open = true; $("delivery-field-gh-token").value = "github_pat_DemoFineGrained123456"; }, ["gh-khoa", { khoa: "github_pat_DemoFineGrained123456" }], "github fine-grained token");
    await until(() => body().includes("@bob") && body().includes("chưa xác nhận được quyền ghi"), "fine-grained account shown");
    expect(!body().includes("github_pat_DemoFineGrained123456"), "pasted key never appears on page");
    await command("team-gh-kiem-gh-alice", () => {}, ["gh-kiem", { id: "gh-alice" }], "check github account");
    await until(() => body().includes("Hỏng: Khóa hết hạn"), "broken github state shown");
    await command("team-gh-go-gh-alice", () => {}, ["gh-go", { id: "gh-alice" }], "remove github account");
    await until(() => body().includes("Đã xóa khóa của @alice khỏi máy chủ") && body().includes("https://github.com/settings/applications"), "revoke link after remove");
    expect(document.documentElement.scrollWidth <= innerWidth, "github card fits on screen");
    press("team-kpi-7");
    await until(() => $("team-body").textContent.includes("12.345"), "the numbers");
    const said = $("team-body").textContent;
    for (const text of ["12.5 phút · 2 lần", "2 giờ", "<i>m</i>", "đạt ngay lần đầu 1/2 (50%)", "CI không đạt: 3 ticket", "Dự án thử #7", "tin bị listener bỏ sót"]) expect(said.includes(text), "numbers: " + text);
    expect(said.split("Chưa đủ 10").length === 2, "only the model has too few tickets to compare");
    expect(said.includes("1 bị trả lại") && !said.includes("bị bạn trả lại"), "DEV totals include returns by the bot");
    expect(document.documentElement.scrollWidth <= innerWidth, "the numbers fit on the screen");
    press("team-kpi-30");
    await until(() => $("team-body").textContent.includes("Chưa đếm được"), "a failure stays in its card");
    expect($("team-body").textContent.includes("Mất kết nối"), "the other cards are still there");
    press("team-kenh");
    expect([...$("delivery-field-project").options].map(option => option.value).join() === "demo", "only a project we know can be chosen");
    $("delivery-cancel").click();
    $("delivery-confirm").dispatchEvent(new Event("close"));
    const placing = async (key, fill, what, wanted) => {
      press(key);
      fill();
      await confirm();
      const got = await until(() => placed.shift(), what);
      expect(JSON.stringify(got.data) === JSON.stringify(wanted), what + " " + JSON.stringify(got));
      await until(() => !$("delivery-confirm").open, what + " closed");
      $("delivery-confirm").dispatchEvent(new Event("close"));
    };
    expect($("team-body").textContent.includes("Chỉ có ảnh") && $("team-body").textContent.includes("tin 8, 9 · 2 ảnh"), "pictures without words are shown with their codes");
    const choices = () => [...$("delivery-confirm-body").querySelectorAll('input[type="checkbox"]')];
    await placing("team-nhom-tg:1/8", () => { $("delivery-field-title").value = "Ảnh mờ"; }, "a new ticket", { kenh: "tg:1", nhom: "8", tin: ["8", "9"], tieu_de: "Ảnh mờ" });
    await placing("team-nhom-tg:1/8", () => {
      const select = $("delivery-field-target");
      expect([...select.options].map(option => option.value).join() === ",2,1,3,bo-qua", "the open tickets of the project and skip");
      choices()[1].click();
      select.value = "1";
      select.dispatchEvent(new Event("change", { bubbles: true }));
      expect(!seen($("delivery-field-title")), "no title for a ticket that is there");
    }, "a ticket that is open", { kenh: "tg:1", nhom: "8", tin: ["8"], ticket: 1 });
    await placing("team-nhom-tg:1/8", () => {
      const select = $("delivery-field-target"), [first, last] = choices();
      expect($("delivery-confirm").scrollWidth <= $("delivery-confirm").clientWidth, "message choices fit the dialog");
      select.value = "bo-qua";
      select.dispatchEvent(new Event("change", { bubbles: true }));
      expect(first.labels[0].textContent.includes("8") && last.labels[0].textContent.includes("9"), "one labelled choice per message");
      first.click(); last.click();
      expect(!first.checkValidity(), "cannot skip without a selection");
      last.click();
      expect(first.checkValidity(), "any selection is enough");
      expect(!seen($("delivery-field-title")), "skip needs no title");
    }, "skip selected message", { kenh: "tg:1", nhom: "8", tin: ["9"], bo_qua: true });
    Object.assign(groups[0], { du_an: "kho", du_an_cu: "demo" }); // the channel was given to another project after the message came
    dispatchEvent(new HashChangeEvent("hashchange"));
    await until(() => $("team-body").textContent.includes("kho · tg:1"), "the group under the new project");
    await placing("team-nhom-tg:1/8", () => {
      const select = $("delivery-field-target");
      expect($("delivery-confirm-body").textContent.includes("Lúc nhận tin, kênh thuộc Dự án thử. Ticket mới sẽ vào kho."), "both projects are named");
      expect([...select.options].map(option => option.text).join("|").includes("Dự án thử #7"), "tickets of the project at that time can still be chosen");
      select.value = "1";
      select.dispatchEvent(new Event("change", { bubbles: true }));
    }, "a ticket of the project at that time", { kenh: "tg:1", nhom: "8", tin: ["8", "9"], ticket: 1 });
    const checkMessage = (node, source) => expect(["#7", "Ảnh nào?", source].every(text => node.textContent.includes(text)), "missing context " + source);
    for (const m of lost) checkMessage(document.querySelector('[data-key="team-tin-' + m.id + 'true"]').closest("li"), m.nguon);
    await placing("team-tin-4true", () => { checkMessage($("delivery-confirm-body"), "tg:1/5"); $("delivery-field-receipt").value = "91"; }, "the code of a message that arrived", { tin: 4, da_toi: true, ma_tin: "91" });
    await placing("team-tin-5false", () => checkMessage($("delivery-confirm-body"), "tg:2/22"), "retry on just one channel", { tin: 5, da_toi: false });
    go("#agent-team/2");
    await until(() => document.querySelector('[data-key="team-tra-loi"]'), "waiting for a customer");
    press("team-tra-loi");
    expect([...$("delivery-field-to").options].map(o => o.value).join() === "dang-lam-ro", "only BA before there are criteria");
    $("delivery-cancel").click();
    $("delivery-confirm").dispatchEvent(new Event("close"));
    $("team-list").querySelector("button").click();
    dispatchEvent(new HashChangeEvent("hashchange"));
    await until(() => $("team-body").querySelector("h2")?.textContent === "#7 Ảnh <b>méo</b>", "the title is text, not markup");
    expect($("team-body").textContent.includes("DEV sẽ kiểm") && $("team-body").textContent.includes("TC-1: Đo khung ảnh"), "how DEV will check each criterion is shown before the approval");
    expect($("team-body").querySelectorAll(".gd2-step").length === 8, "a task has no step to reproduce a bug");
    expect(document.documentElement.scrollWidth <= innerWidth, "nothing is wider than the page");
    press("team-duyet");
    expect($("delivery-confirm-body").textContent.includes("src/a.tsx"), "the files are named before the approval");
    await confirm();
    await until(() => $("delivery-confirm-error").textContent === "Ticket vừa thay đổi.", "the refusal in its own words");
    $("delivery-cancel").click();
    $("delivery-confirm").dispatchEvent(new Event("close"));
    press("team-duyet");
    await confirm();
    await until(() => $("team-body").textContent.includes("Sẵn sàng"), "approved");
    expect(JSON.stringify(sent[1]) === JSON.stringify({ action: "duyet", id: 1, seen: 3, data: {}, confirm_password: "secret" }), "what was sent " + JSON.stringify(sent[1]));
    expect(!document.querySelector('#team-body [data-key="team-duyet"]'), "it cannot be approved twice");
    expect(body().includes("Chủ động chuyển máy") && !body().includes("Mất kết nối máy"), "a requested move is not an outage");
    expect(body().includes(order) && document.documentElement.scrollWidth <= innerWidth, "the whole Owner order stays readable");
    document.title = "TEAM_PASS";
  } catch (error) { document.title = "TEAM_FAIL " + error.message; }
})();
"""
TEAM_SETUP_HTTP = r"""
const sent = [], stamp = "2026-12-27T08:00:00Z";
const sup = { chay: MODE !== "fresh", nhip: MODE === "fresh" ? null : Date.now(), bat_dau: Date.now() - 60000, cong_may: false, co_models: MODE === "complete", routes_du_an: [],
  bot: MODE === "fresh" ? {} : { listener: { trang_thai: "dang-chay", tu: Date.now() - 60000, so_lan_chay_lai: 0, loi_gan_nhat: null }, ba: { trang_thai: "dang-chay", tu: Date.now() - 60000, so_lan_chay_lai: 1, loi_gan_nhat: "Hết hạn mức" } } };
const caiDat = {
  ket_noi: MODE === "complete" ? [{ ten: "tg-chinh", loai: "telegram-bot", bot_id: 1, ten_bot: "nam_bot", quyen_doc_nhom: true, kiem_luc: Date.now(), loi: null }] : [],
  bao_cao: MODE === "complete" ? { ket_noi: "tg-chinh", den: "888", gio: 18, ten_den: "Owner" } : null,
  bao_cao_dang_cho: null, nhat_ky: {}, bot_orca: null, loi: null, trang_api_telegram: "https://my.telegram.org/apps",
  dang_nhap_telegram: MODE === "reload" ? { phien: "c".repeat(32), ten: "tai-khoan", buoc: "mat-khau", so_cuoi: "33", het_han: Date.now() + 300000, loi: "Mật khẩu hai lớp không đúng." } : null,
};
const refuse = message => ({ error: "refused", message });
const kenh = MODE === "complete" ? [{ ma: "tg-chinh:-1001", du_an: "demo", chi_doc: false, bat: true, nguoi_gui: null, tin_cho: 0, loi: null }] : [];
const kenhThay = MODE === "setup" ? [{ ma: "tg-chinh:-1009", ten: "Nhóm Khách", loai: "nhom", nguoi_thay: [{ ma: "4201", ten: "Anh A" }, { ma: "4202", ten: "Chị B" }], lan_cuoi: Date.now() }] : [];
const duAn = [{ ma: "demo", ten: "Dự án mẫu", repo: "To-Chuc/demo", trong_home: false, kem_ma_nguon: true, da_xem: "h1", nhat_ky: "",
  ho_so: { ten: "Dự án mẫu", repo: "To-Chuc/demo", ma_repo: 101, trang_that: "https://demo.example/", tep: { duoc_sua: "src/.+" }, cai_dat: null, chuan_bi: [], kiem_tra: [{ ten: "test", lenh: ["npm", "test"] }],
    phat_hanh: { workflow_id: 1, workflow: ".github/workflows/ci.yml", job: "Deploy", buoc_dua_len: "Ship", buoc_kiem: "Check", phien_ban: "https://demo.example/v.txt" } },
  mo_ta: "Mô tả mẫu." }];
const gh = { dang_nhap: null, trang_ma: "https://github.com/login/device",
  ds: MODE === "complete" ? [{ id: "gh-alice", loai: "gh", ten: "alice", trang_thai: "ok", loi: null, ghi_chu: null, kiem_luc: Date.now(), du_an: ["demo"] }] : [],
  du_an: [{ ma: "demo", ten: "Dự án mẫu", repo: "To-Chuc/demo", nguoi: MODE === "complete" ? "alice" : null, id_nguoi: MODE === "complete" ? "gh-alice" : null, khac: [], trang_thai: MODE === "complete" ? "ok" : "chua", ten_trang_thai: MODE === "complete" ? "Dùng được" : "Chưa kết nối", loi: null, ghi_chu: null, kiem_luc: null }] };
const may = MODE === "complete" ? [{ ten: "Máy 1", luc: Date.now(), nghi: false, noi: true, on_dinh: true, dang_lam: null }] : [];
window.fetch = async (path, options = {}) => {
  const reply = (status, data) => new Response(JSON.stringify(data), { status });
  const common = { configured: true, ok: true, csrf_token: "b".repeat(64), confirm_seconds: 0 };
  if (path === "/api/me") return reply(200, {});
  if (path.startsWith("/api/agent-team/server-guide/")) {
    const he = path.split("/").pop();
    return reply(200, { ok: true, he, muc: [{ so: 1, ten: he === "macos" ? "Chuẩn bị tài khoản & tắt ngủ máy" : "Chuẩn bị máy chủ Linux & công cụ nền", loi: ["Không cần cài Orca hay công cụ AI trên máy chủ."], lenh: [{ cho: "Chạy bộ cài", lenh: he === "macos" ? "bash deploy/agent-team/install-agent-team-macos.sh install" : "sudo bash deploy/agent-team/install-agent-team.sh install" }] }] });
  }
  if (path === "/api/agent-team") return reply(200, {
    ...common,
    chua_khoi_tao: MODE === "fresh",
    thong_bao: MODE === "fresh" ? "Bộ chạy Agent system chưa chạy lần nào trên máy chủ." : null,
    bo_chay: sup, cai_dat: caiDat, ket_qua_yeu_cau: [],
    dung_het: false, tam_dung: [], bot_orca: { tam_dung: false, luc: null },
    ticket: [], may, may_tram: { cong: { dia_chi: null, chay: false }, ds: [] },
    github: gh, kenh, kenh_thay: kenhThay, khong_ro: [], nhom_cho: [], nhom_con_lai: 0, du_an: duAn,
    bot: [{ ma: "listener", ten: "Listener", cho: 0, dang_lam: 0, tin_cho_gui: 0, tam_dung: false }],
  });
  if (path === "/api/agent-team/commands") {
    const cmd = JSON.parse(options.body);
    sent.push(cmd);
    if (cmd.action === "he-chay-lai") return reply(202, { accepted: true, result: { bot: cmd.data.bot, da_chay_lai: true } });
    if (cmd.action === "ket-noi-them") {
      caiDat.ket_noi = [{ ten: cmd.data.ten, loai: "telegram-bot", bot_id: 9, ten_bot: "shop_bot", quyen_doc_nhom: false, kiem_luc: Date.now(), loi: null }];
      return reply(202, { accepted: true, result: { ten: cmd.data.ten, ten_bot: "shop_bot", quyen_doc_nhom: false, canh_bao_privacy: true, huong_dan_privacy: "Gửi /setprivacy ở @BotFather." } });
    }
    if (cmd.action === "tk-them") {
      caiDat.dang_nhap_telegram = { phien: "a".repeat(32), ten: cmd.data.ten, buoc: "ma", so_cuoi: "33", het_han: Date.now() + 600000, loi: null };
      return reply(202, { accepted: true, result: { ...caiDat.dang_nhap_telegram, loi: undefined } });
    }
    if (cmd.action === "tk-ma" && cmd.data.ma === "00000") { caiDat.dang_nhap_telegram.loi = "Mã đăng nhập không đúng."; return reply(409, refuse("Mã đăng nhập không đúng.")); }
    if (cmd.action === "tk-ma" && cmd.data.ma === "11111") { caiDat.dang_nhap_telegram = null; return reply(409, refuse("Mã đăng nhập đã hết hạn.")); }
    if (cmd.action === "tk-ma") { caiDat.dang_nhap_telegram.buoc = "mat-khau"; caiDat.dang_nhap_telegram.loi = null; return reply(202, { accepted: true, result: { ...caiDat.dang_nhap_telegram } }); }
    if (cmd.action === "tk-mat-khau") {
      const ten = caiDat.dang_nhap_telegram.ten;
      caiDat.dang_nhap_telegram = null;
      caiDat.ket_noi = [{ ten, loai: "telegram-user", bot_id: 7, ten_bot: "chu_shop", ten_hien: "Chủ Shop", so_cuoi: "33", quyen_doc_nhom: null, kiem_luc: Date.now(), loi: null, cho_den: null }];
      return reply(202, { accepted: true, result: { ten, buoc: "xong", ten_bot: "chu_shop", ten_hien: "Chủ Shop" } });
    }
    if (cmd.action === "tk-huy") { caiDat.dang_nhap_telegram = null; return reply(202, { accepted: true, result: { da_huy: true } }); }
    if (cmd.action === "bao-cao-chon" && MODE === "account") return reply(202, { accepted: true, result: { ket_noi: cmd.data.ket_noi, ma: "OneTimeCode1234567890", het_han: Date.now() + 900000, phut: 15,
      url: caiDat.ket_noi[0].ten_bot ? "https://t.me/chu_shop?text=OneTimeCode1234567890" : null } });
    if (cmd.action === "ket-noi-go") { caiDat.ket_noi = []; return reply(202, { accepted: true, result: { ten: cmd.data.ten, da_go: true, da_dang_xuat: false, huong_dan: "Mở ứng dụng Telegram, vào Thiết bị rồi gỡ." } }); }
    if (cmd.action === "kenh-quet") {
      kenhThay.splice(0, kenhThay.length, { ma: "tai-khoan:-100999", ten: "Nhóm Thử Microbig", loai: "nhom", nguoi_thay: [], lan_cuoi: Date.now() });
      return reply(202, { accepted: true, result: { nhom: [{ ma: "tai-khoan:-100999", ten: "Nhóm Thử Microbig", ket_noi: "tai-khoan", da_gan: false }], loi: [] } });
    }
    if (cmd.action === "bao-cao-chon") return reply(202, { accepted: true, result: { ket_noi: "tg-chinh", url: "https://t.me/shop_bot?start=OneTimeCode1234567890", het_han: Date.now() + 900000, phut: 15 } });
    if (cmd.action === "du-an-doc") return reply(202, { accepted: true, result: { ma_repo: 5050, repo: cmd.data.repo, ten: "Cửa hàng", trang_that: "https://shop.example/", workflows: [{ id: 77, name: "Deploy", path: ".github/workflows/deploy.yml", jobs: [{ name: "Build", steps: ["Deploy Pages", "Verify Site"] }] }] } });
    if (cmd.action === "du-an-luu") {
      duAn.push({ ma: cmd.data.ma, ten: cmd.data.ho_so.ten, repo: cmd.data.ho_so.repo, trong_home: true, kem_ma_nguon: false, da_xem: "h2", nhat_ky: cmd.data.nhat_ky || "", ho_so: cmd.data.ho_so, mo_ta: cmd.data.mo_ta });
      return reply(202, { accepted: true, result: { ma: cmd.data.ma, da_xem: "h2" } });
    }
    if (cmd.action === "kenh") { kenh.push({ ...cmd.data, tin_cho: 0, loi: null }); return reply(202, { accepted: true }); }
    return reply(202, { accepted: true });
  }
  return reply(404, {});
};
"""
TEAM_SETUP_FLOW = r"""
(async () => {
  const until = async (check, what) => {
    for (let i = 0; i < 200; i++) { const v = check(); if (v) return v; await new Promise(r => setTimeout(r, 25)); }
    throw new Error("timeout " + what);
  };
  const expect = (v, what) => { if (!v) throw new Error(what); };
  const $ = id => document.getElementById(id);
  const go = hash => { location.hash = hash; dispatchEvent(new HashChangeEvent("hashchange")); };
  const press = key => document.querySelector('#team-body [data-key="' + key + '"]').click();
  const confirm = () => { $("delivery-confirm-password").value = "secret"; $("delivery-confirm-form").requestSubmit(); };
  addEventListener("close", e => { if (e.isTrusted) e.stopImmediatePropagation(); }, true);
  try {
    await until(() => !$("team-view-link").hidden, "configured");
    go("#agent-team");
    await until(() => $("team-card-setup"), "setup card");
    if (MODE === "fresh") {
      expect($("team-status").textContent.includes("chưa chạy lần nào"), "fresh status");
      expect($("team-body").textContent.includes("Bộ chạy Agent system chưa chạy lần nào"), "fresh message");
      expect(!$("team-body").textContent.includes("Chưa đọc được"), "no generic error on empty home");
      expect(document.documentElement.scrollWidth <= innerWidth, "fresh fits");
      document.title = "SETUP_PASS";
      return;
    }
    if (MODE === "complete") {
      const details = document.querySelector('[data-key="team-setup-done"]');
      expect(details && !details.open && details.textContent.includes("Đã đủ (8/8)"), "setup collapses to one line when complete");
      expect(document.documentElement.scrollWidth <= innerWidth, "complete fits");
      document.title = "SETUP_PASS";
      return;
    }
    expect(!/null|undefined|NaN/.test($("team-body").textContent), "no empty value is shown as text");
    // MODE === "setup": checklist open with required vs optional distinction
    expect($("team-card-setup").textContent.includes("Bắt buộc") && $("team-card-setup").textContent.includes("Nên có"), "required vs optional tags");
    expect(document.documentElement.scrollWidth <= innerWidth, "setup fits at " + innerWidth);

    // Server setup guide opens inline inside #team-card-system and switches macOS <-> Linux
    press("team-server-guide");
    await until(() => $("team-card-system").textContent.includes("install-agent-team-macos.sh"), "macOS server guide shown");
    press("team-server-guide-linux");
    await until(() => $("team-card-system").textContent.includes("install-agent-team.sh"), "Linux server guide shown");
    press("team-server-guide-close");
    await until(() => !$("team-card-system").querySelector(".team-guide"), "server guide closed");

    // System restart dialog explains safe restart from latest step
    press("team-sys-restart-ba");
    await until(() => $("delivery-confirm").open, "restart dialog");
    expect($("delivery-confirm-body").textContent.includes("bước gần nhất"), "restart dialog wording");
    confirm();
    await until(() => !$("delivery-confirm").open, "restart sent");
    $("delivery-confirm").dispatchEvent(new Event("close"));
    expect(sent.at(-1).action === "he-chay-lai" && sent.at(-1).data.bot === "ba", "restart payload");

    expect($("team-card-setup").textContent.includes("Chưa kết nối tài khoản Telegram."), "the account comes first in the setup list");
    // Telegram token input: password, autocomplete=off, cleared immediately on submit
    press("team-tg-add");
    await until(() => $("delivery-confirm").open, "tg dialog");
    const tokInput = $("delivery-field-tg-token");
    expect(tokInput.type === "password" && tokInput.autocomplete === "off", "token input attributes");
    $("delivery-field-tg-name").value = "tg-chinh";
    tokInput.value = "999999:AATempSecretTokenShouldBeCleared";
    confirm();
    expect(tokInput.value === "", "token input cleared immediately on submit");
    await until(() => !$("delivery-confirm").open, "tg saved");
    $("delivery-confirm").dispatchEvent(new Event("close"));
    await until(() => $("team-body").textContent.includes("/setprivacy"), "privacy guide shown");
    expect(!$("team-body").textContent.includes("AATempSecretTokenShouldBeCleared"), "token never shown on page");

    // Choose report destination -> shows server-provided t.me link
    press("team-report-choose");
    await until(() => $("delivery-confirm").open, "report dialog");
    confirm();
    await until(() => !$("delivery-confirm").open, "report link created");
    $("delivery-confirm").dispatchEvent(new Event("close"));
    await until(() => $("team-body").textContent.includes("https://t.me/shop_bot?start=OneTimeCode1234567890"), "t.me link shown");

    // Unassigned group -> Assign button prefills channel ID and lets user pick sender IDs without typing
    press("team-assign-tg-chinh:-1009");
    await until(() => $("delivery-confirm").open, "assign dialog");
    expect($("delivery-field-channel").value === "tg-chinh:-1009", "channel prefilled");
    const senderBoxes = [...$("delivery-confirm-body").querySelectorAll('.team-messages input[type="checkbox"]')];
    expect(senderBoxes.length === 2, "two seen senders offered");
    senderBoxes[0].click();
    expect($("delivery-field-people").value === "4201", "sender id filled by checkbox");
    confirm();
    await until(() => !$("delivery-confirm").open, "channel saved");
    $("delivery-confirm").dispatchEvent(new Event("close"));

    // Add Project -> Read from GitHub + background reload while dialog is open must NOT lose typed text
    press("team-proj-add");
    await until(() => $("delivery-confirm").open, "project dialog");
    const field = name => $("delivery-field-proj-" + name), tech = document.querySelector("#delivery-confirm .team-tech");
    expect(field("duocsua").value === "src/.+" && field("kiemtra").value === "test: npm test", "rules come from the model project");
    expect(["marepo", "wfid", "wfpath", "wfjob", "wfdeploy", "wfcheck", "wfver"].every(name => field(name).value === ""), "identity never comes from the model project");
    $("delivery-field-proj-ma").value = "cua-hang";
    $("delivery-field-proj-repo").value = "To-Chuc/cua-hang";
    $("delivery-field-proj-mota").value = "Ghi chú đang gõ không được mất";
    $("delivery-confirm-password").value = "secret";
    document.querySelector('[data-key="team-proj-read"]').click();
    await until(() => $("delivery-field-proj-marepo").value === "5050", "repo read filled ma_repo");
    // Trigger background page reload while dialog is open!
    dispatchEvent(new HashChangeEvent("hashchange"));
    await new Promise(r => setTimeout(r, 80));
    expect($("delivery-confirm").open && $("delivery-field-proj-mota").value === "Ghi chú đang gõ không được mất", "open dialog preserves typed text across reload");
    confirm();
    await new Promise(r => setTimeout(r, 60));
    expect(tech.open && $("delivery-confirm").open && sent.at(-1).action === "du-an-doc", "a missing field in the closed part is shown, nothing is sent");
    const pick = tech.querySelector('[name="proj-wf-pick"]');
    pick.value = "77";
    pick.dispatchEvent(new Event("change", { bubbles: true }));
    expect(field("wfid").value === "77" && field("wfjob").value !== "" && field("wfdeploy").value === "", "the steps are for the Owner to choose");
    const steps = [...$("team-proj-steps").options].map(option => option.value);
    expect(steps.length === 2, "steps offered: " + steps.join());
    field("wfdeploy").value = steps[0];
    field("wfcheck").value = steps[1];
    field("wfver").value = "https://shop.example/version.txt";
    confirm();
    await until(() => !$("delivery-confirm").open, "project saved");
    $("delivery-confirm").dispatchEvent(new Event("close"));
    await until(() => $("team-body").textContent.includes("Cửa hàng"), "project shown");
    const saved = sent.findLast(cmd => cmd.action === "du-an-luu").data.ho_so;
    expect(saved.ma_repo === 5050 && saved.phat_hanh.workflow_id === 77 && saved.tep.duoc_sua === "src/.+", "project payload");
    press("team-proj-edit-cua-hang");
    await until(() => $("delivery-confirm").open, "edit dialog");
    expect(field("marepo").value === "5050" && field("wfid").value === "77", "its own profile is shown again");
    field("repo").value = "To-Chuc/khac";
    field("repo").dispatchEvent(new Event("input", { bubbles: true }));
    expect(field("marepo").value === "", "another repo needs its own number");
    $("delivery-cancel").click();
    $("delivery-confirm").dispatchEvent(new Event("close"));
    expect(document.documentElement.scrollWidth <= innerWidth, "final setup fits at " + innerWidth);
    document.title = "SETUP_PASS";
  } catch (error) { document.title = "SETUP_FAIL " + error.message; }
})();
"""
TEAM_ACCOUNT_FLOW = r"""
(async () => {
  const until = async (check, what) => {
    for (let i = 0; i < 200; i++) { const v = check(); if (v) return v; await new Promise(r => setTimeout(r, 25)); }
    throw new Error("timeout " + what);
  };
  const expect = (v, what) => { if (!v) throw new Error(what); };
  const $ = id => document.getElementById(id), card = () => $("team-card-telegram").textContent, box = () => $("team-step");
  const press = key => document.querySelector('#team-body [data-key="' + key + '"]').click();
  const confirm = () => { $("delivery-confirm-password").value = "secret"; $("delivery-confirm-form").requestSubmit(); };
  const closed = async what => { await until(() => !$("delivery-confirm").open, what); $("delivery-confirm").dispatchEvent(new Event("close")); };
  const fits = what => { for (const node of [document.documentElement, ...document.querySelectorAll("dialog[open]")]) expect(node.scrollWidth <= Math.max(node.clientWidth, 1), what + " fits at " + innerWidth); };
  const step = async (value, what) => {
    const input = await until(() => $("delivery-field-tk-step"), what);
    expect(input.type === "password" && input.autocomplete === "off", what + " is hidden");
    input.value = value;
    input.form.requestSubmit();
    expect(input.value === "", what + " is cleared at once");
  };
  const secrets = ["0123456789abcdef0123456789abcdef", "+84900112233", "00000", "11111", "58231", "mat khau 2 lop"];
  addEventListener("close", e => { if (e.isTrusted) e.stopImmediatePropagation(); }, true);
  try {
    await until(() => !$("team-view-link").hidden, "configured");
    location.hash = "#agent-team";
    dispatchEvent(new HashChangeEvent("hashchange"));
    await until(() => $("team-card-telegram"), "telegram card");
    if (MODE === "reload") {
      await until(() => box().open, "the step that waits is opened again");
      expect(box().textContent.includes("mật khẩu hai lớp") && $("team-step-error").textContent.includes("không đúng") && $("team-step-left").textContent.includes("5 phút"), "the same step with its last error");
      fits("the step after a reload");
      box().dispatchEvent(new Event("cancel", { cancelable: true })); // Escape
      expect(!box().open, "closed");
      dispatchEvent(new HashChangeEvent("hashchange"));
      await new Promise(r => setTimeout(r, 150));
      expect(!box().open, "what the Owner closed stays closed");
      press("team-tk-add");
      expect(box().open, "and opens again by its button");
      $("team-step-cancel").click();
      await until(() => card().includes("Đã hủy đăng nhập Telegram."), "cancelled");
      expect(!box().open && sent.at(-1).action === "tk-huy" && sent.at(-1).data.phien === "c".repeat(32) && !("confirm_password" in sent.at(-1)), "cancel payload");
      document.title = "ACCOUNT_PASS";
      return;
    }
    const first = async () => {
      press("team-tk-add");
      await until(() => $("delivery-confirm").open, "account dialog");
      for (const name of ["tk-hash", "tk-phone"]) expect($("delivery-field-" + name).type === "password" && $("delivery-field-" + name).autocomplete === "off", name + " is hidden");
      $("delivery-field-tk-name").value = "tai-khoan";
      $("delivery-field-tk-id").value = "1234567";
      $("delivery-field-tk-hash").value = secrets[0];
      $("delivery-field-tk-phone").value = secrets[1];
      fits("the account dialog");
      confirm();
      expect($("delivery-field-tk-hash").value === "" && $("delivery-field-tk-phone").value === "", "secrets are cleared at once");
      await closed("the code is on its way");
      await until(() => box().open, "the step dialog");
    };
    const buttons = [...document.querySelectorAll("#team-card-telegram .delivery-actions button")].map(node => node.textContent);
    expect(buttons[0] === "Kết nối tài khoản Telegram" && buttons[1] === "Dùng bot thay thế", "the account first, the bot second");
    expect(getComputedStyle(document.querySelector('#team-card-telegram [data-key="team-tk-add"]')).backgroundImage !== "none", "primary telegram button keeps its gradient fill");
    press("team-tk-add");
    const about = $("delivery-confirm-body"), dlg = $("delivery-confirm");
    expect(["thiết bị đăng nhập mới", "chỉ lưu tin của nhóm bạn đã gán", "hạn chế tài khoản gửi tự động"].every(text => about.textContent.includes(text)), "three things are said before");
    expect(about.textContent.includes("Chưa có api_id và api_hash? Bấm nút i để xem từng bước."), "hint above api_id");
    const idInfo = about.querySelector('[data-key="team-tk-id-info"]'), hashInfo = about.querySelector('[data-key="team-tk-hash-info"]'), apiGuide = $("team-tk-api-guide");
    expect(idInfo && hashInfo && apiGuide, "both i buttons and shared guide exist");
    for (const btn of [idInfo, hashInfo]) {
      expect(btn.type === "button" && !btn.closest("label") && btn.getAttribute("aria-label") === "Cách lấy api_id và api_hash" && btn.getAttribute("aria-expanded") === "false" && btn.getAttribute("aria-controls") === "team-tk-api-guide", "i button attributes");
      if (innerWidth <= 767) expect(btn.offsetWidth >= 44 && btn.offsetHeight >= 44, "i button 44px on phone: " + btn.offsetWidth + "x" + btn.offsetHeight);
    }
    expect(apiGuide.hidden && !apiGuide.getClientRects().length, "guide closed by default");
    $("delivery-field-tk-name").value = "dang-nhap";
    $("delivery-field-tk-id").value = "7654321";
    $("delivery-field-tk-hash").value = "fedcba9876543210";
    idInfo.click();
    expect(!apiGuide.hidden && apiGuide.getClientRects().length > 0 && idInfo.closest(".team-field-head").nextElementSibling === apiGuide, "guide opens below api_id");
    expect(idInfo.getAttribute("aria-expanded") === "true" && hashInfo.getAttribute("aria-expanded") === "false", "expanded state on api_id");
    expect(apiGuide.querySelectorAll("ol > li").length === 5, "five steps");
    expect(apiGuide.querySelector("a")?.href === "https://my.telegram.org/apps" && apiGuide.querySelector("a").target === "_blank", "where the key comes from");
    for (const text of ["trình duyệt bất kỳ", "Next", "API development tools", "Create new application", "App title", "Short name", "Platform", "Desktop", "Create application", "App api_id", "App api_hash", "chỉ có một api_id", "không cho thu hồi"]) expect(apiGuide.textContent.includes(text), "guide text: " + text);
    fits("account dialog with api_id guide");
    dlg.scrollTop = dlg.scrollHeight;
    expect(dlg.scrollHeight <= dlg.clientHeight || dlg.scrollTop > 0, "dialog scrolls with guide open");
    hashInfo.click();
    expect(!apiGuide.hidden && hashInfo.closest(".team-field-head").nextElementSibling === apiGuide, "shared guide moves below api_hash");
    expect(idInfo.getAttribute("aria-expanded") === "false" && hashInfo.getAttribute("aria-expanded") === "true", "expanded state moves to api_hash");
    fits("account dialog with api_hash guide");
    apiGuide.querySelector("a").focus();
    document.activeElement.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true }));
    expect(dlg.open && apiGuide.hidden && hashInfo.getAttribute("aria-expanded") === "false" && document.activeElement === hashInfo, "Esc closes only guide and restores focus");
    idInfo.click();
    expect(!dlg.dispatchEvent(new Event("cancel", { cancelable: true })) && dlg.open && apiGuide.hidden && document.activeElement === idInfo, "dialog cancel closes only guide when open");
    idInfo.click();
    apiGuide.querySelector('[data-key="team-tk-api-guide-close"]').click();
    expect(apiGuide.hidden && idInfo.getAttribute("aria-expanded") === "false" && document.activeElement === idInfo, "close button restores focus");
    idInfo.click();
    idInfo.click();
    expect(apiGuide.hidden && document.activeElement === idInfo, "second click closes guide");
    expect($("delivery-field-tk-name").value === "dang-nhap" && $("delivery-field-tk-id").value === "7654321" && $("delivery-field-tk-hash").value === "fedcba9876543210", "typed values preserved");
    $("delivery-cancel").click();
    $("delivery-confirm").dispatchEvent(new Event("close"));

    await first();
    expect(sent.at(-1).action === "tk-them" && sent.at(-1).confirm_password === "secret" && sent.at(-1).data.so === secrets[1], "first step payload");
    expect(box().textContent.includes("33") && document.activeElement === $("delivery-field-tk-step"), "ready to type the code");
    fits("the code step");
    await step("00000", "code");
    await until(() => $("team-step-error").textContent === "Mã đăng nhập không đúng.", "the refusal in its own words");
    await step("11111", "code");
    await until(() => box().textContent.includes("Mã đăng nhập đã hết hạn."), "over");
    expect(!$("delivery-field-tk-step") && $("team-step-cancel").hidden, "nothing more to type");
    $("team-step-close").click();
    await first();
    await step("58231", "code");
    await until(() => box().textContent.includes("Mật khẩu hai lớp"), "second step");
    expect(!("confirm_password" in sent.at(-1)) && sent.at(-1).data.phien === "a".repeat(32), "bound to the first step, without the password");
    fits("the password step");
    await step("mat khau 2 lop", "password");
    await until(() => !box().open && card().includes("Đã kết nối tài khoản tai-khoan (@chu_shop)"), "connected");
    expect(["Tài khoản thật", "@chu_shop", "Chủ Shop", "2 số cuối 33", "Hoạt động"].every(text => card().includes(text)) && !card().includes("Privacy"), "what the card says");
    expect(secrets.every(text => ![$("team-dashboard"), box(), $("delivery-confirm")].some(node => node.outerHTML.includes(text)) && [...document.querySelectorAll("input")].every(node => node.value !== text)), "no secret is left on the page");

    press("team-report-choose");
    confirm();
    await closed("code made");
    await until(() => card().includes("OneTimeCode1234567890"), "code shown");
    expect(document.querySelector('#team-card-telegram a')?.href.startsWith("https://t.me/chu_shop?text=") && card().includes("gửi đúng mã này cho @chu_shop"), "code and link");

    // Scan live Telegram groups right inside the "Gán kênh" dialog and pick one to fill Mã kênh.
    press("team-kenh");
    await until(() => $("delivery-confirm").open, "channel dialog");
    const scanInDialog = $("delivery-confirm-body").querySelector('[data-key="team-kenh-scan"]');
    expect(Boolean(scanInDialog), "scan button inside channel dialog");
    scanInDialog.click();
    const pickedRadio = await until(() => $("delivery-confirm-body").querySelector('input[name="team-scanned-group"][value="tai-khoan:-100999"]'), "scanned group radio");
    expect(sent.findLast(c => c.action === "kenh-quet") && !("confirm_password" in sent.findLast(c => c.action === "kenh-quet")), "scan needs no password");
    pickedRadio.click();
    expect($("delivery-field-channel").value === "tai-khoan:-100999", "picking scanned group fills channel code");
    fits("channel dialog with scanned groups");
    $("delivery-cancel").click();
    $("delivery-confirm").dispatchEvent(new Event("close"));
    Object.assign(caiDat.ket_noi[0], { ten_bot: null, loi: "Telegram yêu cầu chờ.", cho_den: Date.now() + 600000 });
    dispatchEvent(new HashChangeEvent("hashchange"));
    await until(() => card().includes("Đang chờ Telegram") && card().includes("yêu cầu chờ đến"), "how long to wait");
    press("team-report-choose");
    confirm();
    await closed("code made again");
    await until(() => !document.querySelector("#team-card-telegram a") && card().includes("OneTimeCode1234567890") && card().includes("cho Chủ Shop"), "only the code without a username");
    fits("the card");
    press("team-tk-again-tai-khoan");
    expect($("team-tk-api-guide")?.hidden && $("delivery-field-tk-name").readOnly, "re-login also starts with guide closed");
    $("delivery-cancel").click();
    $("delivery-confirm").dispatchEvent(new Event("close"));
    press("team-tg-remove-tai-khoan");
    expect($("delivery-confirm-body").textContent.includes("Đăng xuất tài khoản khỏi Telegram"), "what removing does");
    confirm();
    await closed("removed");
    await until(() => card().includes("vào Thiết bị rồi gỡ"), "what is left for the Owner");
    document.title = "ACCOUNT_PASS";
  } catch (error) { document.title = "ACCOUNT_FAIL " + error.message; }
})();
"""
TEAM_ONLY_HTTP = r"""
const requested = [];
window.fetch = async (path) => {
  requested.push(path);
  const reply = (status, data) => new Response(JSON.stringify(data), { status });
  const common = { configured: true, ok: true, csrf_token: "b".repeat(64), confirm_seconds: 0 };
  if (path === "/api/me") return reply(200, { ok: true, server_time: 1800000000, poll_ms: 1000, agent_team_only: true });
  if (path.startsWith("/api/agent-team/server-guide/")) {
    const he = path.split("/").pop();
    return reply(200, { ok: true, he, muc: [{ so: 1, ten: he === "macos" ? "Chuẩn bị tài khoản & tắt ngủ máy" : "Chuẩn bị máy chủ Linux & công cụ nền", loi: ["Không cần cài Orca hay công cụ AI trên máy chủ."], lenh: [{ cho: "Chạy bộ cài", lenh: he === "macos" ? "bash deploy/agent-team/install-agent-team-macos.sh install" : "sudo bash deploy/agent-team/install-agent-team.sh install" }] }] });
  }
  if (path === "/api/agent-team") return reply(200, {
    ...common,
    chua_khoi_tao: false,
    bo_chay: { chay: true, nhip: Date.now(), bat_dau: Date.now() - 60000, cong_may: false, co_models: false, routes_du_an: [],
      bot: { listener: { trang_thai: "dang-chay", tu: Date.now(), so_lan_chay_lai: 0, loi_gan_nhat: null, cho_den: null } } },
    cai_dat: { ket_noi: [], bao_cao: null, bao_cao_dang_cho: null, nhat_ky: {}, bot_orca: null, loi: null },
    ket_qua_yeu_cau: [],
    dung_het: false, tam_dung: [], bot_orca: { tam_dung: false, luc: null },
    ticket: [], may: [], may_tram: { cong: { dia_chi: null, chay: false }, ds: [] },
    github: { dang_nhap: null, trang_ma: "https://github.com/login/device", ds: [], du_an: [] },
    kenh: [], kenh_thay: [], khong_ro: [], nhom_cho: [], nhom_con_lai: 0, du_an: [],
    chi_phi_7_ngay: { days: 7, bot: "all", total_cost_usd: 0.42, total_turns: 4, model_turns: 4, unknown_model_turns: 0,
      avg_cost_per_model_turn: 0.105, api_cost_usd: 0.42, oauth_equivalent_usd: 0, tokens_in: 42000, cache_hit_tokens: 8000, tokens_out: 6000, cache_hit_rate: 19.0 },
    bot: [{ ma: "listener", ten: "Listener", cho: 0, dang_lam: 0, tin_cho_gui: 0, tam_dung: false }],
  });
  if (path.startsWith("/api/agent-team/costs")) return reply(200, {
    configured: true,
    summary: { days: 7, bot: "all", total_cost_usd: 0.42, total_turns: 4, model_turns: 4, unknown_model_turns: 0,
      avg_cost_per_model_turn: 0.105, api_cost_usd: 0.42, oauth_equivalent_usd: 0, tokens_in: 42000, cache_hit_tokens: 8000, tokens_out: 6000, cache_hit_rate: 19.0 },
    by_bot: [{ bot: "ba", bot_label: "BA", turns: 2, tokens_in: 20000, tokens_out: 3000, cache_hit_rate: 20.0, cost_usd: 0.22 }],
    by_model: [{ provider: "openai", model: "gpt-4o-mini", platform_label: "OpenAI", billing_mode: "api", billing_label: "API trả theo lượt", turns: 4, tokens_in: 42000, tokens_out: 6000, cost_usd: 0.42 }],
    by_ticket: [{ ticket_key: "1", ticket_ref: "SotaThao/microbig#140", turns: 4, tokens_in: 42000, tokens_out: 6000, cost_usd: 0.42 }],
    notes: ["Chi phí được ước tính theo bảng giá."],
  });
  return reply(404, { error: "not_found" });
};
"""
TEAM_ONLY_FLOW = r"""
(async () => {
  const until = async (check, what) => {
    for (let i = 0; i < 200; i++) { const v = check(); if (v) return v; await new Promise(r => setTimeout(r, 25)); }
    throw new Error("timeout " + what);
  };
  const expect = (v, what) => { if (!v) throw new Error(what); };
  const $ = id => document.getElementById(id);
  const go = hash => { location.hash = hash; dispatchEvent(new HashChangeEvent("hashchange")); };
  try {
    await until(() => !$("team-dashboard").hidden && $("team-card-setup"), "auto opens agent-team");
    expect(location.hash === "#agent-team", "redirects old hash to #agent-team: " + location.hash);
    const visibleLinks = [...document.querySelectorAll("#view-nav a")].filter(a => !a.hidden && !a.closest("[hidden]"));
    expect(visibleLinks.map(a => a.id).join(",") === "team-overview-link,team-tickets-link,team-costs-link,team-metrics-link,team-projects-link,team-machines-link,team-telegram-link,team-github-link",
      "logical Agent system menu items: " + visibleLinks.map(a => a.id).join(","));
    expect(!$("team-title") && !$("team-overview"), "redundant Agent system title and overview button removed");
    expect($("team-dashboard").dataset.layout === "single", "overview uses single-column layout");
    expect($("topbar-title").textContent === "Tổng quan", "overview topbar title");
    expect($("project-switcher").hidden, "project switcher hidden");
    expect(document.querySelector(".sidebar-bot-pill").hidden, "legacy bot pill hidden");
    const toggle = $("theme-toggle"), icons = () => ["theme-sun", "theme-moon"]
      .filter(id => getComputedStyle($(id)).display !== "none").join();
    expect(toggle.closest(".app-topbar") && toggle.getClientRects().length, "theme toggle visible in topbar");
    expect(innerWidth - toggle.getBoundingClientRect().right < 40, "theme toggle at topbar right edge");
    expect(icons() === "theme-sun", "default light icon: " + icons());
    toggle.click();
    expect(document.documentElement.dataset.theme === "dark" && icons() === "theme-moon", "dark theme toggle works");
    toggle.click();
    expect(document.documentElement.dataset.theme === "light" && icons() === "theme-sun", "light theme toggle works");
    expect($("logout").getAttribute("aria-label") === "Đăng xuất", "logout icon button has aria-label");
    const setupText = $("team-card-setup").textContent;
    expect(!document.querySelector('[data-key="team-setup-models"]'), "no AI & Provider button in only mode");
    expect(!setupText.includes("Mở AI & Provider"), "no link text to old AI & Provider page");
    expect(setupText.includes("Admin của hệ cũ"), "explains model is picked in old Admin");
    expect(document.querySelectorAll(".team-summary .cost-kpi").length === 4, "overview renders 4 KPI tiles");
    expect(document.querySelector(".team-overview-card"), "overview renders action queue card");
    for (const [hash, linkId, title, layout, expectSel] of [
      ["#agent-team/tickets", "team-tickets-link", "Ticket", "single", ".team-board .board-column"],
      ["#agent-team/costs", "team-costs-link", "Chi phí", "single", ".delivery-table"],
      ["#agent-team/metrics", "team-metrics-link", "Số liệu", "single", ".team-choices"],
      ["#agent-team/projects", "team-projects-link", "Dự án", "single", "#team-card-projects"],
      ["#agent-team/machines", "team-machines-link", "Hạ tầng", "single", "#team-card-machines"],
      ["#agent-team/telegram", "team-telegram-link", "Telegram & Kênh", "single", "#team-card-telegram"],
      ["#agent-team/github", "team-github-link", "GitHub", "single", "#team-card-github"],
      ["#agent-team", "team-overview-link", "Tổng quan", "single", "#team-card-setup"],
    ]) {
      go(hash);
      await until(() => $(linkId).getAttribute("aria-current") === "true" && $("topbar-title").textContent === title
        && $("team-dashboard").dataset.layout === layout && (!expectSel || document.querySelector(expectSel)), "switch to " + hash);
      expect(document.documentElement.scrollWidth <= innerWidth, "fits " + hash + " at " + innerWidth);
    }
    go("#agent-team/machines");
    await until(() => $("team-card-server") && $("team-card-machines"), "server and worker cards");
    expect(document.querySelector('[data-key="team-may-add"]').textContent === "Thêm máy trạm", "worker add button label");
    expect(document.querySelector('[data-key="team-server-add"]').textContent === "Thêm máy chủ", "server add button label");
    document.querySelector('[data-key="team-server-add"]').click();
    await until(() => $("team-card-server").textContent.includes("install-agent-team-macos.sh"), "macOS server guide in server card");
    expect(document.documentElement.scrollWidth <= innerWidth, "fits expanded machines page at " + innerWidth);
    document.querySelector('[data-key="team-server-guide-linux"]').click();
    await until(() => $("team-card-server").textContent.includes("install-agent-team.sh"), "Linux server guide in server card");
    document.querySelector('[data-key="team-server-guide-close"]').click();
    await until(() => !$("team-card-server").querySelector(".team-guide"), "server guide closed in server card");
    expect(document.documentElement.scrollWidth <= innerWidth, "fits collapsed machines page at " + innerWidth);
    for (const oldHash of ["#batches", "#runs", "#costs", "#secrets/models", "#agent-reports"]) {
      go(oldHash);
      await new Promise(r => setTimeout(r, 40));
      expect(!$("team-dashboard").hidden && location.hash === "#agent-team", "old hash stays on agent-team: " + oldHash);
    }
    const forbidden = requested.filter(p => p !== "/api/me" && p !== "/api/agent-team" && !p.startsWith("/api/agent-team/"));
    expect(forbidden.length === 0, "must not call legacy APIs: " + forbidden.join(", "));
    expect(document.documentElement.scrollWidth <= innerWidth, "fits at " + innerWidth);
    document.title = "ONLY_PASS";
  } catch (error) { document.title = "ONLY_FAIL " + error.message; }
})();
"""
# One ticket on which GĐ2 asks the Owner. Everything the page reads is made up here.
ANSWER_HTTP = r"""
const sent = [];
const rev = "a".repeat(64);
const report = { number: 47, state: "gd2-unclear", title: "Chốt hình trưng bày", seen: 1798094000, native: true, progress: [], gd2_state: "published",
  revision: rev, actions: [], answerable: true, csrf_token: "b".repeat(64), main: "c".repeat(40), gd2_sha: "c".repeat(40), tools: [], attempts: 1,
  plan: { summary: "Cần chốt mẫu trước khi Design gửi 27 ảnh.", findings: [], proposed: ["Giữ khung 4:3."], checks: ["Đủ 27 mã."],
    questions: ["Duyệt mẫu hiện tại cho cả 27 sản phẩm?", "Ảnh tách nền hay ảnh ghép sẵn?"], options: ["Duyệt mẫu cho cả 27 sản phẩm"], ui: false, screen: "" } };
const ticket = { number: 47, state: "tracking", title: report.title, paused: false, reason: null, revision: 1, step: 2, updated_at: "2026-12-24T06:58:23Z",
  actions: ["stop_ticket"], blocked: [], pr: [], ops: [], fixes: [], last_command: null,
  agent: null, alerts: [], auto: { merge: false, send: true }, content_changed: false, draft: null, history: [], linked_tickets: [], live: null, permitted: false,
  proofs: {}, receipt: null, release: null, report: { changed: [], main: null, patch_sha: null, revision: rev, state: "gd2-unclear" },
  source: { chat_id: -1, message_id: 121, text: "Chốt hình", topic_id: null, code: null, source_sha: null }, patch: null };
window.fetch = async (path, options = {}) => {
  const reply = (status, data) => new Response(JSON.stringify(data), { status });
  if (path === "/api/me") return reply(200, {});
  if (path === "/api/agent-reports") return reply(200, { configured: true, items: [report] });
  if (path === "/api/agent-reports/47") return reply(200, report);
  if (path === "/api/agent-reports/47/progress") return reply(200, { number: 47, state: report.state, gd3: null, gd2: { status: "queued", stage: "codex", intent: "task",
    provider: "codex", model: "m", last_action: "quota", last_detail: "Hết hạn mức Codex, dùng lại được từ 21:05 ngày 24/12.", verdict: "", result_summary: "", error: "",
    started_at: 1798094000, updated_at: 1798094100, finished_at: 1798094100, turn: 0, tool_calls_count: 0, thinking_count: 0, evidence_count: 0,
    usage: { tokens_in: 0, tokens_out: 0 }, trace_steps: [] } });
  if (path === "/api/agent-reports/47/decision") {
    sent.push(JSON.parse(options.body));
    if (sent.length === 1) return reply(401, { error: "reauth_failed" });
    Object.assign(report, { state: "refreshing", decided_at: 1798095000 });
    for (const key of ["actions", "answerable", "csrf_token", "revision"]) delete report[key];
    return reply(202, { accepted: true });
  }
  if (path === "/api/delivery") return reply(200, { configured: true, stale: false, csrf_token: "b".repeat(64), overview: { schema: 1, actions: [], alerts: [],
    capabilities: {}, gates: {}, policy: { enabled: true, stopped: false, auto_merge: false, auto_send: true, ops_alert: false, revision: 1 }, revocable: {},
    heartbeat_at: 1798095000, tickets: [ticket] } });
  if (path === "/api/delivery/tickets/47") return reply(200, ticket);
  return reply(404, {});
};
"""
# GĐ2 gave up, waits for quota or found nothing to change: the next step still says what the Owner can do.
ASK_FLOW = r"""
(async () => {
  const until = async (check, what) => {
    for (let i = 0; i < 200; i++) { const value = check(); if (value) return value; await new Promise(r => setTimeout(r, 25)); }
    throw new Error("timeout " + what);
  };
  const byText = text => [...document.querySelectorAll("button")].find(b => b.textContent === text && b.getClientRects().length);
  try {
    if (MODE === "idle") Object.assign(report, { idle: true });
    else { Object.assign(report, { state: "waiting-gd2", gd2_state: MODE }); delete report.plan; }
    if (MODE === "quota") { Object.assign(report, { answerable: false, progress: ["gd2"] }); delete report.csrf_token; }
    location.hash = "#agent-reports"; dispatchEvent(new HashChangeEvent("hashchange"));
    (await until(() => byText("Xử lý ticket"), "area")).click();
    if (MODE === "quota") {
      const card = await until(() => document.querySelector(".delivery-next"), "card"), list = document.getElementById("agent-list");
      if (card.dataset.who !== "sys" || card.querySelector("h3").textContent !== "Chờ hạn mức" || !card.textContent.includes("bạn chưa cần làm gì")
        || !card.textContent.includes("Dừng ticket này") || !list.textContent.includes("Chờ hạn mức")) throw new Error(card.textContent);
      const panel = await until(() => document.querySelector(".gd2-panel .gd2-feedback-banner"), "banner");
      if (panel.dataset.tone !== "warn" || panel.textContent !== "Lý do chờHết hạn mức Codex, dùng lại được từ 21:05 ngày 24/12.") throw new Error(panel.textContent);
      if (document.querySelector(".gd2-pill").textContent !== "GĐ2 · Đang chờ" || byText("Trả lời GĐ2")) throw new Error("pill");
      document.title = "ASK_PASS";
      return;
    }
    await until(() => byText("Trả lời GĐ2"), "jump");
    const next = document.querySelector(".delivery-next"), title = MODE === "idle" ? "Chưa cần sửa mã" : "GĐ2 đã dừng";
    if (next.querySelector("h3").textContent !== title || !next.textContent.includes("Dừng ticket này")) throw new Error(next.textContent);
    if (next.dataset.who !== "me" || !document.getElementById("agent-list").textContent.includes(title)) throw new Error("list");
    if (MODE !== "idle" && !byText("Phân tích lại theo các chỉ dẫn trước của tôi.")) throw new Error("retry");
    document.title = "ASK_PASS";
  } catch (error) { document.title = "ASK_FAIL " + error.message; }
})();
"""
# The tickets of the board, one or two for each column, on top of the ticket that waits for an answer (#47).
BOARD_HTTP = r"""
const now = Date.now() / 1000, iso = hours => new Date((now - hours * 3600) * 1000).toISOString();
const gd3 = (number, title, state, step, hours, more = {}) => ({ ...ticket, number, title, state, step, updated_at: iso(hours), actions: [], ...more });
const gd1 = (number, title, state, hours, more = {}) => ({ number, title, state, seen: now - hours * 3600, native: true, progress: [],
  tools: [], attempts: 1, revision: rev, actions: [], ...more });
const tickets = [ticket, gd3(61, "Nút gửi bị che trên iPhone", "reply_wait", 7, 30), gd3(62, "Báo cáo ngày thiếu cột giảm giá", "merging", 4, 1),
  gd3(63, "Đổi màu nút đặt bàn", "replied", 7, 50), gd3(64, "Chọn máy POS khi bán gift card", "tracking", 2, 2),
  gd3(68, "Bản vá chưa có báo cáo", "patch_pending", 3, 0.5)];
const reports = [report, gd1(64, "Chọn máy POS khi bán gift card", "awaiting-approval", 3, { plan: { ...report.plan, questions: [] } }), gd1(65, "Tổng tiền không khớp trong bảng lương của thợ", "running", 0.2),
  gd1(66, "Ticket đã đóng trên GitHub", "closed", 90), gd1(67, "Danh mục cần chọn theo từng sản phẩm", "execution-failed", 5)];
const boardFetch = window.fetch, asked = [], batchRows = () => {
  const row = (batch_id, hours, preview, results, tickets, status = "finished", chat_id = -1005964032909) => ({ batch_id, chat_id, chat_label: chat_id === -7 ? "NailHub Dev" : "Microbig-DEV",
    started_at: now - hours * 3600, status, message_count: 2, sender: "Khách A", preview, results, tickets });
  return [row("run-1", 0.01, "Đang gõ tin mới", { queued: 2 }, [], "collecting"), row("a-2", 0.02, "Giá gift card nên gắn với từng danh mục, không gõ tay", { issue: 2 }, [64]),
    row("a-3", 26, "Không mở được trang lịch hẹn", { error: 1, chat: 1 }, []), row("a-4", 27, "Cảm ơn cả nhóm", { chat: 2 }, [], "finished", -7),
    row("a-5", 200, "Chưa rõ màn hình nào bị lỗi", { needs_human: 2 }, [])];
};
window.fetch = async (path, options = {}) => {
  const reply = (status, data) => new Response(status === 204 ? null : JSON.stringify(data), { status });
  asked.push((options.method || "GET") + " " + path);
  if (path === "/api/agent-reports") return reply(200, { configured: true, chat_id: -1005964032909, items: reports });
  if (path === "/api/batches") return reply(200, { batches: batchRows() });
  if (path === "/api/logout") return reply(204);
  if (path === "/api/delivery") {
    const data = await (await boardFetch(path, options)).json();
    data.overview.tickets = tickets;
    return reply(200, data);
  }
  const one = /^\/api\/(agent-reports|delivery\/tickets)\/(\d+)$/.exec(path);
  if (one && one[2] !== "47") {
    const found = (one[1] === "agent-reports" ? reports : tickets).find(item => item.number === Number(one[2]));
    return found ? reply(200, found) : reply(404, {});
  }
  return boardFetch(path, options);
};
"""
# The board of tickets: who holds each one, a card opens its step, and Back returns to the card.
BOARD_FLOW = r"""
(async () => {
  const until = async (check, what) => {
    for (let i = 0; i < 200; i++) { const value = check(); if (value) return value; await new Promise(r => setTimeout(r, 25)); }
    throw new Error("timeout " + what);
  };
  const expect = (value, what) => { if (!value) throw new Error(what); };
  const $ = id => document.getElementById(id), seen = node => Boolean(node?.getClientRects().length);
  const column = place => document.querySelector(`.board-column[data-place="${place}"]`);
  const numbers = place => [...column(place).querySelectorAll(".board-card b")].map(node => node.textContent).join();
  const card = number => document.querySelector(`[data-key="card-${number}"]`);
  const go = hash => { location.hash = hash; dispatchEvent(new HashChangeEvent("hashchange")); };
  const fits = what => {
    expect(document.documentElement.scrollWidth <= innerWidth, what + " width " + document.documentElement.scrollWidth);
    const small = innerWidth < 768 ? [...document.querySelectorAll("main:not([hidden]) :is(button, input, select)")]
      .filter(node => seen(node) && node.getBoundingClientRect().height < 43.5) : [];
    expect(!small.length, what + " touch target " + small.map(node => node.id || node.className));
  };
  try {
    // The menu says it before that page is opened.
    await until(() => $("nav-agent-count").textContent === "5", "menu count " + $("nav-agent-count").textContent);
    expect($("agent-view-link").getAttribute("aria-label") === "Báo cáo Agent, 5 ticket cần bạn", "menu name");
    go("#agent-reports");
    await until(() => card(47), "board");
    expect(numbers("mine").split(",").slice(-3).join() === "#61,#64,#68" && numbers("mine").includes("#47") && numbers("mine").includes("#67"), "mine " + numbers("mine"));
    expect(numbers("work") === "#65" && numbers("ship") === "#62" && numbers("done") === "#63,#66", ["work", "ship", "done"].map(numbers).join(" / "));
    expect(card(64).textContent.includes("Đọc đề xuất rồi duyệt") && card(64).textContent.includes("chờ 2 giờ") && card(64).textContent.includes("Bước 2/7"), card(64).textContent);
    expect(card(62).textContent.includes("1 giờ trước") && !card(62).querySelector(".board-hint"), card(62).textContent);
    const tops = new Set([...document.querySelectorAll(".board-column")].map(node => Math.round(node.getBoundingClientRect().top)));
    expect(tops.size === (innerWidth < 768 ? 4 : innerWidth < 1200 ? 2 : 1), "columns in " + tops.size + " rows");
    fits("board");
    // A card opens its ticket in the area of its step, with an address of its own.
    card(61).click();
    await until(() => seen($("delivery-detail")) && $("delivery-detail").textContent.includes("Nút gửi bị che"), "ticket 61");
    expect(location.hash === "#agent-reports/61" && $("delivery-tab-reply").getAttribute("aria-selected") === "true", location.hash);
    expect(seen($("agent-back")) && $("agent-back").textContent === "‹ Bảng ticket", "way back");
    fits("ticket");
    $("agent-back").click();
    await until(() => card(61), "board again");
    expect(document.activeElement === card(61) && location.hash === "#agent-reports", "focus returns to the card, " + location.hash);
    // The Back button of the browser does the same.
    card(65).click();
    await until(() => location.hash === "#agent-reports/65" && $("agent-body").textContent.includes("Tổng tiền"), "ticket 65");
    history.back();
    await until(() => card(65), "back");
    // A ticket without a report is itself, not the first report of the list.
    go("#agent-reports/68");
    await until(() => $("agent-body").textContent === "Ticket này chưa có báo cáo Agent." && $("delivery-card").textContent.includes("#68"), "ticket 68");
    expect(location.hash === "#agent-reports/68" && $("delivery-card").textContent.includes("Xem thay đổi rồi duyệt bản vá"), location.hash);
    // An address opens the ticket at once; one that is not there says so on the board.
    go("#agent-reports/62");
    await until(() => seen($("delivery-detail")) && $("delivery-detail").textContent.includes("thiếu cột giảm giá"), "address");
    go("#agent-reports/999");
    await until(() => card(47) && $("delivery-view").textContent.includes("Không tìm thấy ticket #999"), "unknown ticket");
    expect(location.hash === "#agent-reports", "address of the board");
    // Another project chosen: the tickets stay, and the page says whose they are.
    expect(!seen($("agent-scope")), "no notice for all projects");
    $("project-switcher-btn").click();
    [...document.querySelectorAll("#project-switcher-list [data-project-id]")].find(b => b.textContent.includes("NailHub")).click();
    await until(() => seen($("agent-scope")), "scope notice");
    expect(card(47) && $("agent-scope").textContent.includes("Trang này chỉ có ticket của Microbig-DEV."), $("agent-scope").textContent);
    fits("scope");
    $("agent-scope-clear").click();
    expect(!seen($("agent-scope")), "notice gone");
    $("logout").click();
    await until(() => seen($("login-form")), "login");
    expect(asked.includes("POST /api/logout") && $("nav-agent-count").hidden && !seen($("logout")), "logged out");
    document.title = "BOARD_PASS";
  } catch (error) { document.title = "BOARD_FAIL " + error.message; }
})();
"""
# Every project on one page: the runs, batches and costs of all of them, one filter, and numbers that repeat between projects.
OVERVIEW_HTTP = r"""
const shop = 1498903305, base = 709_538 * 1e9, overviewFetch = window.fetch, called = [];
let missing = [];
class OverviewSource extends EventTarget { constructor() { super(); window.liveSource = this;
  setTimeout(() => this.dispatchEvent(new MessageEvent("hello", { data: JSON.stringify({ server_time: now }) })), 5); } close() {} }
OverviewSource.CLOSED = 2; window.EventSource = OverviewSource;
const inShop = { project: shop, project_name: "Microbig" };
const oneRun = (id, minutes, more = {}) => ({ run_id: id, latest_run_id: id, round_count: 1, message_count: 2, image_count: 0, chat_id: -7, chat_label: "Nexora QA",
  created_at: now - minutes * 60, updated_at: now - minutes * 60, final_state: "READY", phase: "assistant_decide", activity_label: "GĐ1 · Phân loại (Trợ lý)",
  provider: "codex", model: "gpt-6.3-astra", model_calls: 2, tool_calls: 0, latency_ms: 4200, tokens_in: 900, tokens_out: 80,
  cost_estimate: { cost_usd: 0.0104, billing_mode: "oauth_equivalent", billing_label: "Quy đổi API" }, ...more });
const shopRun = (number, minutes, more = {}) => oneRun(base + number, minutes, { ...inShop, chat_id: -1005964032909, chat_label: "Microbig-DEV", ...more });
const allRuns = [oneRun(812, 3), shopRun(41, 6, { ticket_ref: "https://github.com/PersonalProjectJob/microbig/issues/90" }), oneRun(811, 9, { final_state: "HOLD" }), shopRun(40, 15)];
const allBatches = [["m-1", 0.1, "Khách báo không in được bill"], ["n-1", 0.4, "Đổi giờ mở cửa ngày lễ"], ["m-2", 30, "Ảnh menu bị lệch trên iPhone"]].map(([batch_id, hours, preview]) => ({
  batch_id, chat_id: -7, chat_label: "Nexora QA", ...(batch_id[0] === "m" ? { ...inShop, chat_id: -1005964032909, chat_label: "Microbig-DEV" } : {}),
  started_at: now - hours * 3600, status: "finished", message_count: 2, sender: "Khách A", preview, results: { issue: 2 }, tickets: [90] }));
const usage = (turns, input, usd, more = {}) => ({ turns, model_turns: turns, zero_token_turns: 0, tokens_in: input, cache_hit_tokens: input / 2, tokens_out: input / 20,
  reasoning_tokens: 0, cost_usd: usd, api_cost_usd: 0, oauth_equivalent_usd: usd, cache_hit_rate: 50, avg_cost_usd: usd / turns, ...more });
const costsOf = (project, stage) => {
  const rows = [["legacy", "gd1", 320, 4.2e6, 9.8], ["legacy", "gd2", 21, 9.1e6, 22.4], [String(shop), "gd1", 64, 8e5, 1.9], [String(shop), "gd2", 9, 5.2e6, 13.1],
    [String(shop), "gd3", 7, 8.4e6, 19.6]].filter(row => (!project || row[0] === project) && (stage === "all" || row[1] === stage));
  const sum = (some, at) => some.reduce((total, row) => total + row[at], 0), of = some => usage(sum(some, 2), sum(some, 3), sum(some, 4));
  const names = { gd1: "GĐ1 · Phân loại & Tiếp nhận", gd2: "GĐ2 · Tái hiện QA", gd3: "GĐ3 · Sửa mã & kiểm tra" };
  const group = at => [...new Set(rows.map(row => row[at]))].map(key => [key, rows.filter(row => row[at] === key)]);
  const total = of(rows), who = id => id === "legacy" ? { project: null, project_name: "Dự án hiện tại" } : inShop;
  const ticket = (id, label, costs) => ({ ...who(id), ticket_key: id + label, ticket_label: label, ticket_url: "https://github.com/own/repo/issues/" + label.slice(1), latest_ts: now - 900,
    latest_run_id: id === "legacy" ? 812 : base + 41, total_turns: 3, total_tokens_in: 2.1e6, total_cache_hit_tokens: 1e6, total_tokens_out: 4e4,
    total_cost_usd: costs.reduce((a, b) => a + b), ...Object.fromEntries(costs.flatMap((usd, i) => [["gd" + (i + 1) + "_turns", usd ? 1 : 0], ["gd" + (i + 1) + "_cost_usd", usd]])) });
  const tickets = [ticket(String(shop), "#90", [0.03, 1.42, 2.88]), ticket("legacy", "#90", [0.05, 0.97, 0])].filter(row => !project || String(row.project ?? "legacy") === project);
  return { missing, summary: { ...total, stage, total_cost_usd: total.cost_usd, total_turns: total.turns, unknown_model_turns: 0, avg_cost_per_model_turn: total.avg_cost_usd },
    by_stage: group(1).map(([key, some]) => ({ ...of(some), stage: key, stage_label: names[key] })),
    by_project: group(0).map(([key, some]) => ({ ...of(some), ...who(key), repo: key === "legacy" ? "own/nexora" : "PersonalProjectJob/microbig",
      ...Object.fromEntries(["gd1", "gd2", "gd3"].map(name => [name + "_cost_usd", sum(some.filter(row => row[1] === name), 4)])) })),
    by_activity: group(1).map(([key, some]) => ({ ...of(some), activity_key: key, activity_label: names[key], stage: key })), by_ticket: tickets,
    ticket_totals: { ticket_count: tickets.length, total_cost_usd: 5.35, avg_cost_per_ticket: 2.67 }, by_model: [],
    recent_turns: [{ ...inShop, id: "gd3:1", run_id: null, ts: now - 900, stage: "gd3", activity_label: "GĐ3 · Sửa mã", provider: "codex", model: "gpt-6.3-astra", model_calls: 1,
      latency_ms: 900000, final_state: "FAILED", ticket_ref: "PersonalProjectJob/microbig#90", tokens_in: 9e5, cache_hit_tokens: 6e5, tokens_out: 2e4, cost_usd: 2.88,
      billing_mode: "oauth_equivalent", billing_label: "Quy đổi API" }] };
};
window.fetch = async (path, options = {}) => {
  const reply = (status, data) => new Response(JSON.stringify(data), { status }), url = new URL(path, "http://admin.test"), query = url.searchParams;
  called.push(path);
  const chosen = row => !query.get("project") || String(row.project ?? "legacy") === query.get("project");
  const note = missing.length ? { missing } : {}, there = row => !missing.includes(row.project_name) && chosen(row);
  if (url.pathname === "/api/runs") return reply(200, { runs: allRuns.filter(there), next_before: null, ...note });
  const one = /^\/api\/runs\/(\d+)$/.exec(url.pathname);
  if (one) return reply(200, { run: allRuns.find(run => run.run_id === Number(one[1])), inputs: [], steps: [] });
  if (url.pathname === "/api/batches") return reply(200, { batches: allBatches.filter(there), ...note });
  if (url.pathname.startsWith("/api/batches/")) return reply(200, { batch: allBatches.find(row => row.batch_id === url.pathname.split("/").pop()), messages: [],
    cost_summary: { runs_count: 2, gd1_runs: 2, gd1_cost_usd: 0.03, gd1_tokens_in: 900, gd1_tokens_out: 80, gd2_tickets: ["#90"], gd2_cost_usd: 1.42, gd2_tokens_in: 6e5, gd2_tokens_out: 9e3,
      gd3_tickets: ["#90"], gd3_cost_usd: 2.88, gd3_tokens_in: 9e5, gd3_tokens_out: 2e4, total_cost_usd: 4.33, total_tokens_in: 1500900, total_tokens_out: 29080, cache_hit_rate: 52, tokens_in: 1500900, tokens_out: 29080 } });
  if (url.pathname === "/api/costs") return reply(200, costsOf(query.get("project"), query.get("stage")));
  return overviewFetch(path, options);
};
"""
OVERVIEW_FLOW = r"""
(async () => {
  const until = async (check, what) => {
    for (let i = 0; i < 200; i++) { const value = check(); if (value) return value; await new Promise(r => setTimeout(r, 25)); }
    throw new Error("timeout " + what);
  };
  const expect = (value, what) => { if (!value) throw new Error(what); };
  const $ = id => document.getElementById(id), seen = node => Boolean(node?.getClientRects().length);
  const go = hash => { location.hash = hash; dispatchEvent(new HashChangeEvent("hashchange")); };
  const runs = () => [...document.querySelectorAll("#runs-list button")].map(node => node.querySelector(".title").textContent + " " + node.querySelector(".proj-tag").textContent).join("|");
  const batches = () => [...document.querySelectorAll("#batches-list .batch-item")].map(node => node.title.slice(7)).join();
  const costs = () => [...$("costs-stage-rows").rows].map(row => row.cells[0].textContent.slice(0, 3)).join();
  const choose = name => { $("project-switcher-btn").click();
    [...document.querySelectorAll("#project-switcher-list [data-project-id]")].find(node => node.textContent.includes(name)).click(); };
  try {
    await until(() => batches() === "m-1,n-1,m-2", "batches of both projects " + batches());
    expect([...document.querySelectorAll("#batches-list .proj-tag")].map(node => node.textContent).join() === "Microbig,Dự án hiện tại,Microbig", "names on the batches");
    await until(() => $("batch-kpis").textContent.includes("GĐ1 + GĐ2 + GĐ3 (#90)"), "three stages of a batch");
    choose("Microbig");
    await until(() => batches() === "m-1,m-2", "one project " + batches());
    // The same choice holds on the next page, and the server does the filtering there.
    go("#runs");
    await until(() => runs() === "#41 · Microbig-DEV Microbig|#40 · Microbig-DEV Microbig", "runs of one project " + runs());
    expect(called.some(path => path.startsWith("/api/runs?") && path.includes("project=" + shop)), "asked for the project");
    choose("Tất cả");
    await until(() => runs().split("|").map(text => text.split(" ")[0]).join() === "#812,#41,#811,#40", "by time, not by number " + runs());
    const live = shopRun(42, 0, { created_at: now + 1, updated_at: now + 1 });
    allRuns.unshift(live);
    liveSource.dispatchEvent(new MessageEvent("run.created", { data: JSON.stringify(live) }));
    await until(() => runs().startsWith("#42 · Microbig-DEV Microbig|#812"), "a new run of the project " + runs());
    document.querySelectorAll("#runs-list button")[2].click();
    await until(() => $("run-title").textContent === "Lượt #41" && location.hash === "#run-" + (base + 41), "short number, whole address " + location.hash);
    // Costs: three stages, a table of the projects, and a project chosen from it.
    go("#costs");
    await until(() => costs() === "GĐ1,GĐ2,GĐ3", "stages " + costs());
    expect(seen($("costs-project-card")) && $("costs-project-rows").rows.length === 2, "table of the projects");
    expect($("costs-ticket-rows").textContent.includes("#90 Microbig") && $("costs-ticket-rows").rows[0].cells.length === 6, $("costs-ticket-rows").textContent);
    expect($("costs-turns-rows").textContent.includes("GĐ3 · Sửa mã Microbig"), $("costs-turns-rows").textContent);
    expect(document.documentElement.scrollWidth <= innerWidth, "width " + document.documentElement.scrollWidth);
    const small = innerWidth < 768 ? [...document.querySelectorAll("#costs-dashboard :is(button, input, select)")].filter(node => seen(node) && node.getBoundingClientRect().height < 43.5) : [];
    expect(!small.length, "touch target " + small.map(node => node.textContent));
    document.querySelector('[data-cost-stage="gd3"]').click();
    await until(() => costs() === "GĐ3", "only GĐ3 " + costs());
    document.querySelector('[data-cost-stage="all"]').click();
    await until(() => costs() === "GĐ1,GĐ2,GĐ3", "all stages again");
    [...$("costs-project-rows").querySelectorAll("button")].find(node => node.textContent === "Dự án hiện tại").click();
    await until(() => costs() === "GĐ1,GĐ2" && $("costs-status").textContent.includes("Dự án hiện tại"), "one project " + $("costs-status").textContent);
    expect($("costs-project-card").hidden && seen($("project-scope-pill")), "the filter shows on top");
    $("project-scope-clear").click();
    await until(() => costs() === "GĐ1,GĐ2,GĐ3", "every project again");
    // A database that is busy: its rows stay and the page says what is missing.
    missing = ["Microbig"];
    $("costs-refresh").click();
    await until(() => $("costs-status").textContent.includes("Chưa đọc được dữ liệu của Microbig."), "missing in the costs");
    go("#batches");
    await until(() => $("batches-status").textContent.includes("Chưa đọc được dữ liệu của Microbig."), "missing in the batches");
    expect(batches() === "m-1,n-1,m-2", "rows kept " + batches());
    document.title = "OVERVIEW_PASS";
  } catch (error) { document.title = "OVERVIEW_FAIL " + error.message; }
})();
"""
# Dragging a card: what a drop does is said beforehand, nothing happens without the password, and the line of the Agent can be sorted.
DRAG_HTTP = r"""
reports.push(gd1(69, "Đổi giờ mở cửa", "waiting-gd2", 4, { gd2_state: "pending", line: { stage: "gd2", running: false } }),
  gd1(70, "Ảnh bìa bị mờ", "waiting-gd2", 3, { gd2_state: "pending", line: { stage: "gd2", running: false } }),
  gd1(71, "Thêm nút gọi", "waiting-gd2", 2, { gd2_state: "pending", line: { stage: "gd2", running: false } }));
reports.find(item => item.number === 65).line = { stage: "gd2", running: true };
Object.assign(reports.find(item => item.number === 64), { actions: ["approve", "reject"], answerable: true, csrf_token: "b".repeat(64) });
tickets.push({ ...tickets.find(item => item.number === 62), number: 72, title: "Chờ bạn merge", state: "merge_wait", actions: ["merge", "stop_ticket"], updated_at: iso(3),
  pr: [{ number: 12, url: "#", state: "open", head_sha: "d".repeat(40), base_sha: "e".repeat(40), merge_sha: null, tickets: [{ number: 72, revision: 1 }], differs: [] }] });
let order = [], refuse = 0; const posted = [], dragFetch = window.fetch;
window.fetch = async (path, options = {}) => {
  const reply = (status, data) => new Response(JSON.stringify(data), { status });
  if (options.method === "POST" && path !== "/api/logout") posted.push([path, JSON.parse(options.body)]);
  if (path === "/api/agent-reports/order") {
    if (refuse) return reply(refuse, { error: "order_changed" });
    order = JSON.parse(options.body).order;
    return reply(200, { order });
  }
  if (path === "/api/agent-reports/64/decision") {
    if (posted.at(-1)[1].confirm_password !== "right") return reply(401, { error: "reauth_failed" });
    Object.assign(reports.find(item => item.number === 64), { state: "queued", actions: [], answerable: false, line: { stage: "gd3", running: false } });
    return reply(202, { accepted: true });
  }
  const response = await dragFetch(path, options);
  return path === "/api/agent-reports" ? reply(200, { ...await response.json(), order, csrf_token: "b".repeat(64) }) : response;
};
"""
DRAG_FLOW = r"""
(async () => {
  // Virtual time draws no frames: animations are finished by hand, and a dialog says itself that it was closed.
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const until = async (check, what) => {
    for (let i = 0; i < 160; i++) { const value = check(); if (value) return value; await sleep(25); }
    throw new Error("timeout " + (typeof what === "function" ? what() : what));
  };
  const expect = (value, what) => { if (!value) throw new Error(what); };
  const $ = id => document.getElementById(id), card = number => document.querySelector(`#delivery-view [data-key="card-${number}"]`);
  const column = place => document.querySelector(`.board-column[data-place="${place}"]`);
  const line = () => [...document.querySelectorAll(".board-line")].map(list => [...list.querySelectorAll(".board-card b")].map(b => b.textContent).join()).join(" / ");
  const middle = node => { const box = node.getBoundingClientRect(); return [box.left + box.width / 2, box.top + Math.min(box.height / 2, 60)]; };
  const kind = innerWidth < 768 ? "touch" : "mouse";
  const fire = (type, node, [x, y], more = {}) => node.dispatchEvent(new PointerEvent(type, { bubbles: true, cancelable: true, clientX: x, clientY: y, pointerId: 5,
    pointerType: kind, isPrimary: true, button: 0, ...more }));
  const lift = async number => {
    card(number).scrollIntoView({ block: "center" });
    const at = middle(card(number));
    fire("pointerdown", card(number), at);
    if (kind === "touch") await sleep(350);
    else fire("pointermove", document.body, [at[0] + 9, at[1] + 2]);
    expect(document.querySelector(".board-ghost") && document.querySelector(".is-dragging"), "lifted " + number);
    document.getAnimations().forEach(one => one.finish());
    return at;
  };
  const target = place => document.querySelector(".board-dock") ? [...document.querySelectorAll(".board-dock > .board-drop")].find(node =>
    node.textContent.includes(column(place).querySelector("h3").firstChild.textContent.trim()) || node.dataset.state === "no") : column(place).querySelector(".board-drop");
  const drop = at => { fire("pointermove", document.body, at); fire("pointerup", document.body, at); };
  const clean = what => expect(!document.querySelector(".board-ghost, .board-dock, .board-drop, .is-dragging, [data-lifted], [data-dim]"), "left behind after " + what);
  const dialog = $("delivery-confirm"), cancel = () => { $("delivery-cancel").click(); dialog.dispatchEvent(new Event("close")); };
  addEventListener("close", event => { if (event.isTrusted) event.stopImmediatePropagation(); }, true); // it would come seconds late
  try {
    location.hash = "#agent-reports"; dispatchEvent(new HashChangeEvent("hashchange"));
    await until(() => card(64) && line(), "board");
    expect(line() === "#69,#70,#71" && column("work").textContent.includes("Việc kế tiếp"), "line " + line());
    // The columns say what a drop does.
    await lift(64);
    expect(target("work").textContent.includes("Duyệt, cho Agent sửa") && target("done").textContent.includes("Từ chối đề xuất"), "words");
    expect("dim" in column("ship").dataset && !column("ship").querySelector(".board-drop"), "no step to that column");
    expect(Boolean(document.querySelector(".board-dock")) === innerWidth < 1200, "bar at the bottom");
    if (innerWidth < 1200) expect(document.querySelector(".board-dock").getBoundingClientRect().bottom <= innerHeight + 1, "bar in view");
    // Escape, a drop elsewhere and a short touch change nothing.
    dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
    clean("escape");
    await lift(64); drop([2, 2]); clean("outside");
    await sleep(300);
    expect(!dialog.open && !posted.length && column("mine").contains(card(64)) && location.hash === "#agent-reports", "nothing happened");
    // A drop asks, with the proposal at hand; Cancel puts the card back.
    await lift(64); let to = middle(target("work"));
    fire("pointermove", document.body, to);
    expect("over" in target("work").dataset, "target marked");
    drop(to); clean("drop");
    await until(() => dialog.open, "dialog");
    expect(column("work").contains(card(64)) && card(64).textContent.includes("Chờ bạn xác nhận"), "card waits in its new column");
    expect($("delivery-confirm-title").textContent === "Duyệt đề xuất · #64" && dialog.textContent.includes("Giữ khung 4:3.") && dialog.textContent.includes("Agent sẽ làm"), dialog.textContent);
    expect(dialog.getBoundingClientRect().width <= innerWidth && !posted.length, "nothing sent yet");
    cancel();
    await until(() => !dialog.open && column("mine").contains(card(64)), () => "back " + [dialog.open, card(64)?.textContent, document.activeElement.outerHTML.slice(0, 80), $("delivery-view").textContent.slice(0, 200)]);
    await until(() => document.activeElement === card(64), "focus back");
    // The right password carries it out.
    await lift(64); drop(middle(target("work")));
    await until(() => dialog.open, "dialog again");
    const send = async password => { $("delivery-confirm-password").value = password; $("delivery-ok").click(); await sleep(150); if (!dialog.open) dialog.dispatchEvent(new Event("close")); };
    await send("wrong");
    expect(dialog.open && dialog.textContent.includes("Mật khẩu Admin không đúng"), "wrong password");
    await send("right");
    await until(() => !dialog.open && line() === "#69,#70,#71 / #64", () => "approved " + [line(), dialog.open, card(64)?.textContent, JSON.stringify(posted), dialog.textContent.slice(-120)]);
    const [path, body] = posted.at(-1);
    expect(path === "/api/agent-reports/64/decision" && body.action === "approve" && body.revision === rev && !("note" in body), JSON.stringify(body));
    expect($("delivery-view").textContent.includes("Đã duyệt #64"), "said so");
    // A command of GĐ3 takes the same way; what is not possible now says why.
    await lift(72); drop(middle(target("ship")));
    await until(() => dialog.open, "merge dialog");
    expect($("delivery-confirm-title").textContent === "Merge vào main · #72" && dialog.textContent.includes("Squash vào main"), dialog.textContent);
    cancel();
    await until(() => !dialog.open, "closed");
    // The line of the Agent: up by hand, back with Undo, by keyboard in the menu.
    posted.length = 0;
    await lift(71);
    const first = middle(card(69));
    fire("pointermove", document.body, [first[0], first[1]]); await sleep(200);
    drop([middle(card(69))[0], card(69).getBoundingClientRect().top - 30]);
    await until(() => line() === "#71,#69,#70 / #64", () => "sorted " + line()); clean("sorting");
    expect(JSON.stringify(posted[0]) === JSON.stringify(["/api/agent-reports/order", { order: [71, 69, 70, 64], seen: [] }]), JSON.stringify(posted));
    expect($("delivery-view").textContent.includes("#71 là việc kế tiếp của Agent."), "toast");
    await sleep(20);
    [...document.querySelectorAll("#delivery-view button")].find(b => b.textContent === "Hoàn tác").click();
    await until(() => line() === "#69,#70,#71 / #64" && posted.length === 2, () => "undone " + line() + JSON.stringify(posted) + $("delivery-view").textContent.slice(0, 90));
    expect(JSON.stringify(posted[1][1]) === JSON.stringify({ order: [], seen: [71, 69, 70, 64] }), JSON.stringify(posted[1]));
    const menu = number => document.querySelector(`[data-key="more-${number}"]`);
    menu(70).click();
    const entry = [...menu(70).nextElementSibling.children].find(b => b.textContent === "Lên một bậc");
    expect(document.activeElement.closest(".row-menu") && entry && !entry.disabled, "menu");
    entry.click();
    await until(() => line() === "#70,#69,#71 / #64", () => "menu sorts " + line());
    expect(document.activeElement === menu(70), "focus stays with the card");
    // Another page was faster: the board shows the order of the server again.
    refuse = 409; order = [71];
    menu(71).click(); [...menu(71).nextElementSibling.children].find(b => b.textContent === "Lên một bậc").click();
    await until(() => $("delivery-view").textContent.includes("Hàng chờ vừa đổi ở nơi khác") && line() === "#71,#69,#70 / #64", () => "refused " + line());
    // The step is in the menu too.
    menu(72).click(); [...menu(72).nextElementSibling.children].find(b => b.textContent === "Merge vào main").click();
    await until(() => dialog.open, "dialog from the menu");
    cancel();
    await until(() => !dialog.open, "closed again");
    if (kind === "touch") {
      const at = middle(card(69));
      fire("pointerdown", card(69), at); fire("pointermove", document.body, [at[0], at[1] - 30]); await sleep(400);
      expect(!document.querySelector(".board-ghost"), "a finger that moves at once scrolls");
      fire("pointerup", document.body, at);
    }
    // A plain press still opens the ticket.
    fire("pointerdown", card(69), middle(card(69))); fire("pointerup", document.body, middle(card(69))); await sleep(20); card(69).click();
    await until(() => location.hash === "#agent-reports/69", "opens");
    document.title = "DRAG_PASS";
  } catch (error) { document.title = "DRAG_FAIL " + error.message; }
})();
"""
# One password carries the steps of many tickets for a while; the switches ask every time.
CONFIRM_HTTP = r"""
Object.assign(reports.find(item => item.number === 64), { answerable: false });
reports.push(gd1(73, "Sửa giờ mở cửa", "awaiting-approval", 2, { plan: { ...report.plan, questions: [] }, actions: ["approve", "reject"], csrf_token: "b".repeat(64) }));
let left = 0; const asks = [], keptFetch = window.fetch;
window.fetch = async (path, options = {}) => {
  const reply = (status, data) => new Response(status === 204 ? null : JSON.stringify(data), { status });
  if (path === "/api/agent-reports/confirm-end") { left = 0; return reply(204); }
  if (options.method === "POST" && /\/(decision|commands)$/.test(path)) {
    const body = JSON.parse(options.body), number = Number(/(\d+)\/decision/.exec(path)?.[1]);
    asks.push([number || body.ticket, body.action, body.confirm_password]);
    if ("confirm_password" in body) {
      if (body.confirm_password !== "right") return reply(401, { error: "reauth_failed" });
      left = 1800;
    } else if (!left) return reply(401, { error: "reauth_required" });
    if (number) Object.assign(reports.find(item => item.number === number), { state: body.action === "approve" ? "queued" : "refreshing", actions: [], answerable: false });
    return reply(202, { accepted: true, revocation: null, inflight: [] });
  }
  const response = await keptFetch(path, options);
  return path === "/api/agent-reports" ? reply(200, { ...await response.json(), confirm_seconds: left, off: ["gd3"] }) : response;
};
"""
CONFIRM_FLOW = r"""
(async () => {
  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const until = async (check, what) => {
    for (let i = 0; i < 160; i++) { const value = check(); if (value) return value; await sleep(25); }
    throw new Error("timeout " + (typeof what === "function" ? what() : what));
  };
  const expect = (value, what) => { if (!value) throw new Error(what); };
  const $ = id => document.getElementById(id), seen = node => Boolean(node?.getClientRects().length);
  const dialog = $("delivery-confirm"), field = $("delivery-confirm-password"), lock = $("confirm-lock"), told = () => JSON.stringify(asks);
  const byText = text => [...document.querySelectorAll("#agent-dashboard button")].find(b => b.textContent === text && seen(b));
  const go = hash => { location.hash = hash; dispatchEvent(new HashChangeEvent("hashchange")); };
  const menu = (number, text) => {
    const button = document.querySelector(`[data-key="more-${number}"]`); button.click();
    [...button.nextElementSibling.children].find(b => b.textContent === text).click();
  };
  const ok = async password => { if (password) field.value = password; $("delivery-ok").click(); await sleep(150); if (!dialog.open) dialog.dispatchEvent(new Event("close")); };
  const cancel = () => { $("delivery-cancel").click(); dialog.dispatchEvent(new Event("close")); };
  addEventListener("close", event => { if (event.isTrusted) event.stopImmediatePropagation(); }, true);
  try {
    go("#agent-reports");
    await until(() => document.querySelector('[data-key="more-64"]'), "board");
    expect(!seen(lock), "nothing to lock yet");
    await until(() => $("delivery-phase").textContent === "GĐ3: không nhận việc mới", () => "stage off " + $("delivery-phase").textContent);
    expect(seen($("stages-off")) && $("stages-off").textContent.startsWith("GĐ3 · Sửa lỗi đang tắt cho Microbig"), $("stages-off").textContent);
    menu(64, "Duyệt, cho Agent sửa"); await until(() => dialog.open, "first dialog");
    expect(seen(field) && dialog.textContent.includes("Nhập một lần, dùng cho mọi ticket trong 30 phút."), dialog.textContent);
    await ok(); expect(dialog.open && !asks.length, "a password is needed");
    await ok("right");
    await until(() => !dialog.open && seen(lock), () => "approved " + told());
    expect(/^Khóa duyệt · \d\d:\d\d$/.test(lock.textContent), lock.textContent);
    expect(document.documentElement.scrollWidth <= innerWidth && (innerWidth >= 768 || lock.getBoundingClientRect().height >= 43.5), "the button fits");
    // Another ticket, another stage: still a dialog, no password.
    menu(72, "Merge vào main"); await until(() => dialog.open, "merge dialog");
    expect(!seen(field) && /Không cần nhập lại mật khẩu đến \d\d:\d\d\./.test($("delivery-confirm-kept").textContent) && document.activeElement !== $("delivery-ok"), "kept " + dialog.textContent);
    expect(asks.length === 1, "opening it sends nothing");
    await ok(); await until(() => !dialog.open, () => "merged " + told());
    // On the page of a ticket the decision opens the same dialog, never at one press.
    go("#agent-reports/73");
    (await until(() => byText("Duyệt và thực thi"), "ticket 73")).click();
    await until(() => dialog.open, "dialog on the ticket");
    expect(!seen($("agent-confirm")) && seen($("agent-confirm-kept")) && asks.length === 2 && $("delivery-confirm-title").textContent === "Duyệt đề xuất · #73", told());
    await ok(); await until(() => !byText("Duyệt và thực thi") && $("delivery-card").textContent.includes("Đã duyệt #73"), () => "said so " + $("delivery-card").textContent);
    go("#agent-reports/47");
    await until(() => $("agent-answer"), "ticket 47");
    byText("Duyệt mẫu cho cả 27 sản phẩm").click(); byText("Gửi cho GĐ2").click();
    await until(() => !$("agent-answer"), () => "answered " + told());
    expect(told() === '[[64,"approve","right"],[72,"merge",null],[73,"approve",null],[47,"answer",null]]', told());
    // A switch reaches every ticket.
    if (innerWidth < 768) { $("delivery-area").value = "config"; $("delivery-area").dispatchEvent(new Event("change", { bubbles: true })); }
    else $("delivery-tab-config").click();
    (await until(() => document.querySelector('[data-key^="switch-"]:not(:disabled)'), "switches")).click();
    await until(() => dialog.open, "switch dialog");
    expect(seen(field) && dialog.textContent.includes("luôn hỏi mật khẩu"), "a switch asks " + dialog.textContent);
    cancel();
    // The time ran out on the server: the same dialog asks, nothing is lost.
    if (innerWidth < 768) { $("delivery-area").value = "overview"; $("delivery-area").dispatchEvent(new Event("change", { bubbles: true })); } else $("delivery-tab-overview").click();
    await until(() => document.querySelector('[data-key="more-73"], [data-key="card-73"]') && seen(lock), "board again");
    $("delivery-stop").click(); await until(() => dialog.open, "stop dialog");
    expect(!seen(field), "stopping is quick");
    left = 0; await ok();
    expect(dialog.open && seen(field) && document.activeElement === field && dialog.textContent.includes("Đã hết thời gian dùng lại mật khẩu"), "asks again " + dialog.textContent);
    await ok("right"); await until(() => !dialog.open && seen(lock), () => "stopped " + told());
    // Leaving the desk.
    lock.click(); await until(() => !seen(lock), "locked");
    expect($("delivery-view").textContent.includes("Đã khóa. Lần duyệt sau sẽ hỏi mật khẩu."), "said it is locked");
    $("delivery-stop").click(); await until(() => dialog.open, "stop dialog again");
    expect(seen(field) && !field.value, "asks after the lock");
    document.title = "CONFIRM_PASS";
  } catch (error) { document.title = "CONFIRM_FAIL " + error.message; }
})();
"""
# The list of batches: what was said, what came of it, by day, with search and filters.
BATCHES_FLOW = r"""
(async () => {
  const until = async (check, what) => {
    for (let i = 0; i < 200; i++) { const value = check(); if (value) return value; await new Promise(r => setTimeout(r, 25)); }
    throw new Error("timeout " + what);
  };
  const expect = (value, what) => { if (!value) throw new Error(what); };
  const $ = id => document.getElementById(id), rows = () => [...$("batches-list").querySelectorAll(".batch-item")];
  const chip = key => document.querySelector(`[data-batch-filter="${key}"]`);
  const type = text => { $("batch-search").value = text; $("batch-search").dispatchEvent(new Event("input", { bubbles: true })); };
  const tags = () => rows().map(row => row.querySelector(".delivery-tag").textContent).join();
  try {
    await until(() => rows().length === 5, "rows " + rows().length);
    const days = [...document.querySelectorAll(".batch-day")].map(node => node.textContent);
    expect(days[0] === "Đang xử lý" && days.length >= 4 && new Set(days).size === days.length, "days " + days);
    expect(tags() === "Đang gom,Đã tạo #64,Lỗi xử lý,Bỏ qua,Cần người xử lý", tags());
    expect(rows()[1].textContent.includes("Khách A · Giá gift card") && /\d\d:\d\d/.test(rows()[1].querySelector("time").textContent), rows()[1].textContent);
    expect(chip("look").textContent === "Cần xem (2)" && chip("").getAttribute("aria-pressed") === "true", chip("look").textContent);
    chip("look").click();
    expect(tags() === "Lỗi xử lý,Cần người xử lý" && chip("look").getAttribute("aria-pressed") === "true", tags());
    chip("ticket").click();
    expect(tags() === "Đã tạo #64", tags());
    chip("").click();
    type("lich hen"); expect(rows().length === 1 && tags() === "Lỗi xử lý", "search without marks " + tags());
    type("#64"); expect(tags() === "Đã tạo #64", "search by ticket " + tags());
    type("khong co gi"); expect(!rows().length && $("batches-none").textContent === "Không có batch nào khớp.", "nothing found");
    type(""); expect(rows().length === 5 && !$("batches-none").textContent, "all again");
    expect(document.documentElement.scrollWidth <= innerWidth, "width");
    if (innerWidth < 768) {
      for (const node of [$("batch-search"), chip("look"), rows()[0]]) {
        expect(node.getBoundingClientRect().height >= 43.5, "a phone starts with the list, touch target " + node.className + node.getBoundingClientRect().height);
      }
      rows()[1].click();
      expect(!$("batches-list").getClientRects().length && $("batch-detail").getClientRects().length, "a press opens the batch");
    }
    document.title = "BATCHES_PASS";
  } catch (error) { document.title = "BATCHES_FAIL " + error.message; }
})();
"""
# What the Owner sees and does in a model picker. Every flow that contains PICKER gets this.
PICKER = r"""
  const $ = id => document.getElementById(id), rows = id => [...$(id + "-list").querySelectorAll("[role=option]")];
  const read = node => [...node.querySelectorAll("strong, small, .model-name")].map(part => part.textContent).join(" | "), shown = id => read($(id));
  const all = id => { $(id).click(); $(id + "-pop").querySelector(".model-vendor").click(); };
  const shut = id => [...$(id + "-pop").querySelectorAll("button")].at(-1).click();
  const offered = id => { all(id); fits(id); const text = rows(id).map(read).join(" / "); shut(id); return text; };
  const pick = (id, name) => { all(id); rows(id).find(row => row.querySelector(".model-name").textContent === name).click(); };
  const slide = (id, step) => { const input = $(id + "-effort"); input.value = step; input.dispatchEvent(new Event("input", { bubbles: true })); };
  const fits = id => {
    for (const move of document.getAnimations()) try { move.finish(); } catch { /* one that never ends */ }
    const box = $(id + "-pop").getBoundingClientRect(), top = document.elementFromPoint(box.left + box.width / 2, box.bottom - 12);
    expect(document.documentElement.scrollWidth <= innerWidth && box.left >= 0 && box.right <= innerWidth && box.width >= 280, id + " width " + box.left + " to " + box.right);
    expect($(id + "-pop").contains(top), id + " is covered by " + (top?.className || top?.tagName));
    const small = [...$(id + "-pop").querySelectorAll("button, input, [role=option]")].filter(n => n.getClientRects().length && n.getBoundingClientRect().height < 43.5);
    expect(!small.length, id + " touch target " + small.map(n => n.className));
  };
  const bar = () => $("models-bar").hidden ? "" : $("models-bar-text").textContent;
  const confirm = password => { $("models-password").value = password; $("models-confirm-ok").click(); };
  const save = password => { $("models-save").click(); confirm(password); };
"""
# The models of Microbig: Codex without a prefix, every other vendor by name. The server gets the ids unchanged.
MODELS_HTTP = r"""
const sent = [];
const one = (model, effort) => ({ model, effort });
const state = { configured: true, options: { "gpt-6.3-astra": ["low", "high"], "claude:claude-opus-5-6": ["low", "high"] }, catalog: "c".repeat(64), revision: "r".repeat(64),
  selected: { analysis: one("gpt-6.3-astra", "high"), execution: one("qwen:qwen4-coder", "medium") }, previous: null, check: null, shared: false, csrf_token: "b".repeat(64) };
window.fetch = async (path, options = {}) => {
  const reply = (status, data) => new Response(JSON.stringify(data), { status });
  if (path === "/api/me") return reply(200, {});
  if (path !== "/api/agent-reports/models") return reply(404, {});
  if (options.method !== "POST") return reply(200, state);
  if (JSON.parse(options.body).confirm_password === "sai") return reply(401, { error: "reauth_failed" });
  sent.push(JSON.parse(options.body));
  Object.assign(state, { previous: state.selected, selected: sent[0].selected, shared: true, revision: "s".repeat(64),
    check: { state: "failed", selected: sent[0].selected, at: 1798095000, problem: "login", model: "claude:claude-opus-5-6" } });
  return reply(202, { accepted: true });
};
"""
MODELS_FLOW = r"""
(async () => {
  const until = async (check, what) => {
    for (let i = 0; i < 200; i++) { const value = check(); if (value) return value; await new Promise(r => setTimeout(r, 25)); }
    throw new Error("timeout " + what);
  };
  const expect = (value, what) => { if (!value) throw new Error(what); };
PICKER
  try {
    await until(() => shown("mb-analysis") === "gpt-6.3-astra | Codex · high", "models");
    expect(shown("mb-execution") === "qwen4-coder (không khả dụng) | Qwen · medium", shown("mb-execution"));
    expect(offered("mb-analysis") === "gpt-6.3-astra | Codex / claude-opus-5-6 | Claude", offered("mb-analysis"));
    expect(offered("mb-execution") === "qwen4-coder (không khả dụng) | Qwen / gpt-6.3-astra | Codex / claude-opus-5-6 | Claude", offered("mb-execution"));
    const spare = "mb-analysis-fallback", last = "mb-execution-fallback";
    expect(shown(spare) === "Không có, chờ hạn mức" && offered(spare) === "Không có, chờ hạn mức / gpt-6.3-astra | Codex / claude-opus-5-6 | Claude", offered(spare));
    expect($("mb-warning").textContent.includes("Chưa dùng chung") && !$("mb-adopt").hidden && $("mb-adopt").disabled, "one save makes it common");
    expect(!bar() && $("mb-check").disabled, "a quiet board has nothing to save, and a model that is gone cannot be tried");
    $("mb-execution").click();
    expect([...$("mb-execution-pop").querySelectorAll(".model-vendor")].map(b => b.title || b.textContent).join() === "Tất cả,Qwen,Codex,Claude", "one button per vendor");
    rows("mb-execution")[0].click();
    expect(shown("mb-execution").startsWith("qwen4-coder") && !bar(), "a model that is gone cannot be chosen");
    const search = $("mb-execution-pop").querySelector("input");
    const key = (node, name) => node.dispatchEvent(new KeyboardEvent("keydown", { key: name, bubbles: true, cancelable: true }));
    search.value = "OPUS cláude"; search.dispatchEvent(new Event("input", { bubbles: true }));
    expect(rows("mb-execution").map(read).join() === "claude-opus-5-6 | Claude", "search goes through every vendor");
    fits("mb-execution"); key(search, "Enter");
    expect(shown("mb-execution") === "claude-opus-5-6 | Claude · low" && !$("mb-execution-pop").hidden, shown("mb-execution"));
    key(search, "Escape");
    expect($("mb-execution-pop").hidden && document.activeElement === $("mb-execution"), "closed with the keyboard");
    pick("mb-analysis", "claude-opus-5-6");
    expect($("mb-analysis-pop").querySelector("output").textContent === "high", "the effort stays when the new model has it");
    document.body.dispatchEvent(new PointerEvent("pointerdown", { bubbles: true }));
    expect($("mb-analysis-pop").hidden, "closed by a press elsewhere");
    expect(bar() === "2 thay đổi chưa lưu" && $("mb-execution").closest(".model-slot").innerText.includes("Đang dùng: Qwen · qwen4-coder · medium"), bar());
    pick(spare, "claude-opus-5-6"); shut(spare);
    expect($("models-save").disabled && bar().includes("GĐ2: dự phòng cần model của hãng khác"), "one quota for both " + bar());
    pick(spare, "gpt-6.3-astra"); slide(spare, 1); shut(spare);
    save("sai"); await until(() => $("models-confirm-error").textContent === "Sai mật khẩu Admin.", "wrong password");
    expect($("models-confirm-list").innerText.includes("Cấu hình cũ → Dùng chung dòng này"), "says what else changes");
    expect($("models-confirm").open && !$("models-password").value && shown("mb-analysis") === "claude-opus-5-6 | Claude · high" && sent.length === 0, "nothing is lost");
    confirm("x"); await until(() => bar() === "Đã lưu xong Phân tích và sửa lỗi.", "saved " + bar());
    expect(!$("models-confirm").open && $("models-save").hidden, "nothing left to save");
    const told = $("mb-result").textContent;
    expect(told === "Chạy thử chưa thành công: Claude · claude-opus-5-6 đăng nhập hoặc khóa không được nhận, hãy kết nối lại.", told);
    expect(sent.map(body => body.action).join() === "save,check" && sent[1].revision === state.revision, "tried after it is saved");
    expect(JSON.stringify(sent[0].selected) === JSON.stringify({ analysis: one("claude:claude-opus-5-6", "high"), execution: one("claude:claude-opus-5-6", "low"),
      analysis_fallback: one("gpt-6.3-astra", "high"), execution_fallback: null }), JSON.stringify(sent[0].selected));
    expect($("mb-adopt").hidden && !$("mb-warning").textContent.includes("Chưa dùng chung") && shown(last) === "Không có dự phòng", "common now");
    expect(document.documentElement.scrollWidth <= innerWidth, "width");
    document.title = "MODELS_PASS";
  } catch (error) { document.title = "MODELS_FAIL " + error.message; }
})();
"""
# Each project of the menu shows its three stages. A switch asks for the password and moves only when the server took it.
STAGES_HTTP = r"""
const stagePosts = [];
let stageProjects = { legacy: { gd2: true }, 7: { gd2: true, gd3: false } };
const stageList = { revision: "r", legacy_repo: "vlink/nexora", legacy_groups: [-1], wildcard: false, live_allowed: true, projects: [
  { id: 7, repo: "o/microbig", name: "Microbig", groups: [-2], titles: { "-2": "Microbig-DEV" }, mode: "live", running: true, custom: true, ops_chat_id: null, ops_title: "" },
  { id: 8, repo: "o/moi", name: "Dự án mới", groups: [-3], titles: { "-3": "Moi" }, mode: "shadow", running: true, custom: false, ops_chat_id: null, ops_title: "" }] };
const stageFetch = window.fetch;
window.fetch = async (path, options = {}) => {
  const reply = (status, data) => new Response(JSON.stringify(data), { status });
  if (path === "/api/secrets/projects/list") return reply(200, stageList);
  if (path !== "/api/agent-reports/stages") return stageFetch(path, options);
  if (options.method !== "POST") return reply(200, { configured: true, projects: stageProjects, csrf_token: "b".repeat(64) });
  const { confirm_password: password, ...body } = JSON.parse(options.body);
  stagePosts.push({ ...body, csrf: options.headers["X-CSRF-Token"] });
  if (password !== "x") return reply(401, { error: "reauth_failed" });
  stageProjects = { ...stageProjects, [body.project]: { ...stageProjects[body.project], [body.stage]: body.on } };
  return reply(200, { projects: stageProjects });
};
"""
STAGES_FLOW = r"""
(async () => {
  const $ = id => document.getElementById(id);
  const until = async (check, what) => {
    for (let i = 0; i < 200; i++) { const value = check(); if (value) return value; await new Promise(r => setTimeout(r, 25)); }
    throw new Error("timeout " + what);
  };
  const expect = (value, what) => { if (!value) throw new Error(what); };
  const line = id => document.querySelector(`.project-stages[data-project="${id}"]`);
  const read = id => [...line(id).children].map(item => item.innerText.replace(/\s+/g, " ").trim()).join(" / ");
  const send = password => { $("stages-password").value = password; $("stages-confirm-ok").click(); };
  try {
    await until(() => $("stage-7-gd2"), "switches");
    expect(read("legacy") === "GĐ1 · Đọc tin Đang chạy / GĐ2 · Phân tích Đang bật / GĐ3 · Sửa lỗi Chưa có cho dự án này", read("legacy"));
    expect(read(7) === "GĐ1 · Đọc tin Ghi ticket thật / GĐ2 · Phân tích Đang bật / GĐ3 · Sửa lỗi Đang tắt", read(7));
    expect(read(8) === "GĐ1 · Đọc tin Thử nghiệm / GĐ2 · Phân tích Chưa có cho dự án này / GĐ3 · Sửa lỗi Chưa có cho dự án này", read(8));
    expect($("stage-7-gd2").checked && !$("stage-7-gd3").checked && $("stage-7-gd2").getAttribute("aria-label") === "GĐ2 · Phân tích cho Microbig", "says which one");
    for (const input of document.querySelectorAll(".stage-switch")) expect(input.getBoundingClientRect().height >= 43.5, "touch target");
    $("stage-7-gd2").click();
    expect($("stages-confirm").open && $("stage-7-gd2").checked && document.activeElement === $("stages-password"), "asks first");
    expect($("stages-confirm-title").textContent === "Tắt GĐ2 · Phân tích cho Microbig" && $("stages-confirm-note").textContent.includes("vẫn làm xong"), $("stages-confirm-title").textContent);
    $("stages-confirm-ok").click(); expect(!stagePosts.length, "not without a password");
    send("sai"); await until(() => $("stages-confirm-error").textContent === "Sai mật khẩu Admin.", "refused");
    expect($("stages-confirm").open && !$("stages-password").value && $("stage-7-gd2").checked, "nothing moved");
    send("x"); await until(() => !$("stages-confirm").open && !$("stage-7-gd2").checked, "off");
    expect(JSON.stringify(stagePosts.at(-1)) === JSON.stringify({ project: "7", stage: "gd2", on: false, csrf: "b".repeat(64) }), JSON.stringify(stagePosts.at(-1)));
    expect(document.activeElement === $("stage-7-gd2") && $("project-status").textContent === "Đã tắt GĐ2 · Phân tích cho Microbig.", $("project-status").textContent);
    expect($("stage-legacy-gd2").checked, "the other project goes on");
    $("stage-7-gd3").click(); expect($("stages-confirm-ok").textContent === "Bật", "on"); $("stages-confirm-cancel").click();
    expect(!$("stages-confirm").open && !$("stage-7-gd3").checked && stagePosts.length === 2, "cancel");
    expect(document.documentElement.scrollWidth <= innerWidth, "width");
    document.title = "STAGES_PASS";
  } catch (error) { document.title = "STAGES_FAIL " + error.message; }
})();
"""
# Codex ran out of quota: the Owner may name any connected provider, for messages and for pictures on their own.
LIMITS_HTTP = r"""
sessionStorage.clear();
const lmName = "assistant-limits", lmFlash = { connection: "deepseek", model: "deepseek-flash", effort: null };
wfStates[lmName] = { pair: { primary: lmFlash, fallback: null }, ref: "3".repeat(64), staged: false,
  allowed: { primary: ["deepseek", "app_server", "vendor"], fallback: PICTURES ? ["deepseek", "app_server", "vendor"] : [] } };
wfHoldCheck = false;
const lmModels = { configured: true, catalog: "c".repeat(64), revision: "r".repeat(64), previous: null, check: null, csrf_token: "b".repeat(64),
  options: { "gpt-6.3-astra": ["low", "high"], "antigravity:gemini-4-neon": ["low", "medium", "high"], "claude:claude-opus-5-6": ["low", "high"] },
  selected: { analysis: { model: "gpt-6.3-astra", effort: "high" }, execution: { model: "gpt-6.3-astra", effort: "high" } } };
const lmFetch = window.fetch;
window.fetch = async (path, options = {}) => path === "/api/agent-reports/models" ? new Response(JSON.stringify(lmModels)) : lmFetch(path, options);
"""
LIMITS_FLOW = r"""
(async () => {
  const until = async (check, what) => {
    for (let i = 0; i < 200; i++) { const value = check(); if (value) return value; await new Promise(r => setTimeout(r, 25)); }
    throw new Error("timeout " + what);
  };
  const expect = (value, what) => { if (!value) throw new Error(what); };
PICKER
  const text = "assistant-limits-primary", picture = "assistant-limits-fallback", result = () => $(lmName + "-result").textContent.replace("Dự phòng: ", "");
  const told = () => JSON.parse(wfPosts.at(-1).body.value);
  try {
    await until(() => $(text) && !$(text).disabled && shown(text) === "DeepSeek Flash | DeepSeek · khóa của bot", "card");
    await until(() => $("mb-analysis") && shown("mb-analysis").startsWith("gpt"), "models");
    if (!PICTURES) {
      expect($(picture).disabled && shown(picture) === "Chờ model chính" && $(picture).closest(".model-slot").innerText.includes("Cấu hình máy chủ chưa cho phép"), "says why");
      $(picture).click(); expect($(picture + "-pop").hidden, "stays closed");
      document.title = "LIMITS_PASS"; return;
    }
    expect(offered(text) === "Chờ model chính / DeepSeek Flash | DeepSeek · khóa của bot / gpt-6.3-astra | Codex / gemini-4-neon | Antigravity / claude-opus-5-6 | Claude", offered(text));
    expect(offered(picture).startsWith("Chờ model chính / DeepSeek Flash Vision | DeepSeek"), offered(picture));
    pick(picture, "gpt-6.3-astra"); shut(picture);
    expect($("models-save").disabled && bar().includes("cần model của hãng khác"), "Codex cannot help Codex " + bar());
    pick(picture, "gemini-4-neon"); expect(shown(picture) === "gemini-4-neon | Antigravity · low", shown(picture));
    slide(picture, 2); expect(shown(picture) === "gemini-4-neon | Antigravity · high", shown(picture)); shut(picture);
    expect(document.activeElement === $(picture), "focus returns");
    pick(text, "claude-opus-5-6"); shut(text);
    $("assistant-models-check").click();
    await until(() => result() === "Chạy thử thành công. Chưa lưu.", "checked");
    expect($("assistant-models-result").textContent === "Model chính: Chạy thử thành công." && document.querySelector("#models-units .model-unit").contains($(text)), "one row, one button for both");
    const chosen = { primary: { connection: "vendor", model: "claude:claude-opus-5-6", effort: "low" }, fallback: { connection: "vendor", model: "antigravity:gemini-4-neon", effort: "high" } };
    expect(JSON.stringify(told()) === JSON.stringify(chosen) && !("confirm_password" in wfPosts.at(-1).body), JSON.stringify(told()));
    expect(bar() === "2 thay đổi chưa lưu", "a check saves nothing");
    wfFailure = "picture_not_seen"; $("assistant-models-check").click();
    await until(() => result().includes("không nhìn thấy ảnh mẫu"), "picture"); wfFailure = null;
    save("x");
    await until(() => result() === "Đã lưu. Áp dụng từ lượt kế tiếp.", "saved");
    await until(() => bar() === "Đã lưu xong Dự phòng khi đọc tin.", bar());
    pick(text, "Chờ model chính"); expect($(text + "-pop").hidden && shown(text) === "Chờ model chính", "waiting is a choice");
    save("x");
    await until(() => told().primary === null, "one slot waits"); expect(JSON.stringify(told().fallback) === JSON.stringify(chosen.fallback), "the other slot stays");
    expect(document.documentElement.scrollWidth <= innerWidth, "width");
    document.title = "LIMITS_PASS";
  } catch (error) { document.title = "LIMITS_FAIL " + error.message; }
})();
"""
# One pool: Codex and every provider connected on the page, DeepSeek too, can be chosen in every slot of every job.
SPARE_HTTP = r"""
wfStates[wfAssistant].pair = { primary: wfInitial, fallback: lmFlash };
wfConnections.deepseek.models = ["deepseek-flash"];
Object.assign(modelExperiment.status, { fallback_model: null, fallback_effort: null, previous_fallback_model: null, previous_fallback_effort: null, custom_supported: true, selected_custom: false, previous_custom: false });
"""
SPARE_FLOW = r"""
(async () => {
  const until = async (check, what) => {
    for (let i = 0; i < 200; i++) { const value = check(); if (value) return value; await new Promise(r => setTimeout(r, 25)); }
    throw new Error("timeout " + what);
  };
  const expect = (value, what) => { if (!value) throw new Error(what); };
PICKER
  const repro = "codex-model-fallback", vendors = " / gemini-4-neon | Antigravity / claude-opus-5-6 | Claude", own = "gpt-fixture | Codex / gpt-catalog | Codex";
  const result = name => $(name + "-result").textContent, sent = () => modelExperiment.posts.at(-1).body.value;
  try {
    await until(() => $(repro) && !$(repro).disabled && shown("mb-analysis").startsWith("gpt"), "board");
    expect(!$("assistant-models-fallback") && !bar(), "GĐ2 has its own row");
    const main = "assistant-models-primary", codeMain = "codex-model-primary", astra = " / gpt-6.3-astra | Codex";
    expect(offered(main) === own + astra + vendors, offered(main));
    expect(offered(repro) === ["Không có dự phòng", defaultModel + " | Codex", otherModel + " | Codex"].join(" / ") + astra + vendors, offered(repro));
    expect(offered(codeMain) === [defaultModel + " | Codex", otherModel + " | Codex"].join(" / ") + astra + vendors, offered(codeMain));
    pick(main, "gpt-6.3-astra"); shut(main); $("assistant-models-check").click(); wfHoldCheck = false;
    const second = () => JSON.stringify(JSON.parse(wfPosts.findLast(post => post.name === wfAssistant).body.value).fallback);
    await until(() => result(lmName).includes("Chạy thử thành công"), "check");
    expect(second() === JSON.stringify(lmFlash), "GĐ2 still uses what was saved here");
    lmModels.shared = true; location.hash = "#costs"; await until(() => $("secrets-dashboard").hidden, "away"); location.hash = "#secrets/models";
    await until(() => !$("secrets-dashboard").hidden && $("mb-adopt").hidden, "common"); $("assistant-models-check").click();
    await until(() => second() === "null", "GĐ2 has models of its own"); await until(() => !$("models-discard").hidden, "done");
    $("models-discard").click();

    pick(repro, "claude-opus-5-6"); shut(repro);
    expect(shown(repro) === "claude-opus-5-6 | Claude · low", shown(repro));
    modelExperiment.complete = true; modelExperiment.check = "auth"; $("codex-model-check").click();
    await until(() => result("codex-model").includes("chạy thử") || result("codex-model").includes("xác thực"), "refused");
    modelExperiment.check = null; $("codex-model-check").click();
    await until(() => result("codex-model").includes("dùng được. Chưa lưu."), result("codex-model"));
    expect(result("codex-model").includes("dự phòng Claude · claude-opus-5-6 · low") && sent() === defaultModel + " | claude:claude-opus-5-6 low", sent());
    save(sentinelPassword);
    await until(() => bar().startsWith("Đã lưu xong"), bar());
    $("secrets-refresh-btn").click(); await new Promise(r => setTimeout(r, 200));
    expect(shown(repro) === "claude-opus-5-6 | Claude · low" && !bar().includes("chưa lưu"), "saved " + shown(repro));

    // Removed on the server: the choice is named as gone, and another one repairs it.
    delete lmModels.options["antigravity:gemini-4-neon"]; delete lmModels.options["claude:claude-opus-5-6"];
    location.hash = "#costs"; await until(() => $("secrets-dashboard").hidden, "left"); location.hash = "#secrets/models";
    await until(() => shown(repro).includes("không khả dụng"), "gone " + shown(repro));
    pick(repro, "Không có dự phòng");
    expect(!$("models-save").disabled && document.documentElement.scrollWidth <= innerWidth, "repair");
    save(sentinelPassword); await until(() => bar().startsWith("Đã lưu xong"), "repaired " + bar());

    // DeepSeek is connected with the bot's key: the same entry in every slot, as a first model too.
    Object.assign(lmModels.options, { "deepseek:deepseek-flash": ["low", "high"], "antigravity:gemini-4-neon": ["low", "medium", "high"] });
    location.hash = "#costs"; await until(() => $("secrets-dashboard").hidden, "left again"); location.hash = "#secrets/models";
    await until(() => $("mb-analysis").getClientRects().length && offered("mb-analysis").includes("deepseek-flash"), "read again");
    for (const id of [main, lmName + "-primary", lmName + "-fallback", codeMain, repro, "mb-analysis", "mb-analysis-fallback", "mb-execution", "mb-execution-fallback"])
      for (const name of ["gpt-6.3-astra | Codex", "deepseek-flash | DeepSeek", "gemini-4-neon | Antigravity"])
        expect(offered(id).split(" / ").filter(row => row === name).length === 1, id + " has no " + name + ": " + offered(id));
    expect(!offered(lmName + "-fallback").includes("khóa của bot") && offered(lmName + "-primary").includes("khóa của bot"), "the bot's own connection stays only where it is saved");
    pick(main, "deepseek-flash"); slide(main, 1); shut(main);
    pick(lmName + "-primary", "gpt-6.3-astra"); shut(lmName + "-primary");
    pick(codeMain, "gemini-4-neon"); shut(codeMain); pick(repro, "gpt-6.3-astra"); shut(repro);
    expect(bar() === "4 thay đổi chưa lưu" && !$("models-save").disabled, "Codex can help another provider " + bar());
    save(sentinelPassword); await until(() => bar().startsWith("Đã lưu xong"), bar());
    const told = name => JSON.parse(wfPosts.findLast(post => post.name === name).body.value).primary;
    expect(JSON.stringify(told(wfAssistant)) === JSON.stringify({ connection: "vendor", model: "deepseek:deepseek-flash", effort: "high" }), JSON.stringify(told(wfAssistant)));
    expect(JSON.stringify(told(lmName)) === JSON.stringify({ connection: "app_server", model: "gpt-6.3-astra", effort: "low" }), JSON.stringify(told(lmName)));
    expect(sent() === "antigravity:gemini-4-neon medium | gpt-6.3-astra", sent());
    pick(main, "gpt-fixture"); shut(main);
    expect($("models-save").disabled && bar().includes("cần model của hãng khác"), "going back to Codex asks for another helper " + bar());
    $("models-discard").click();
    document.title = "SPARE_PASS";
  } catch (error) { document.title = "SPARE_FAIL " + error.message; }
})();
"""
# Codex accounts, the other providers and the models that use them are one page.
AI_PAGE_HTTP = r"""
const pvAccounts = { managed: true, ref: "e".repeat(64), active: "work", accounts: [
  { alias: "work", account: "a***@example.com", plan: "plus", check: "verified", verified_at: stamp,
    quota: { state: "ok", windows: [{ minutes: 10080, used: 100, resets: 1798340400 }, { minutes: 300, used: 0, resets: 1798250400 }] } },
  { alias: "du-phong", account: "b***@example.com", plan: "team", check: "auth", verified_at: null, quota: { state: "login", windows: [] } },
  { alias: "kho", account: "c***@example.com", plan: "team", check: "verified", verified_at: stamp,
    quota: { state: "ok", windows: [{ minutes: 10080, used: 42, resets: 1798340400 }, { minutes: 300, used: 83, resets: 1798250400 }] } },
  { alias: "moi", account: "d***@example.com", plan: "plus", check: "verified", verified_at: stamp, quota: { state: "login", windows: [] } }] };
const pvVendors = { configured: true, csrf_token: "b".repeat(64), job: null, providers: [["openrouter", "OpenRouter"], ["openai", "OpenAI"]], vendors: [
  { name: "antigravity", label: "Antigravity", ways: ["link"], connected: true, models: 6, prefixes: [], hint: null },
  { name: "deepseek", label: "DeepSeek", ways: ["bot", "key"], connected: false, models: 0, prefixes: [""], hint: null },
  { name: "claude", label: "Claude", ways: ["link"], connected: true, models: 3, prefixes: [], hint: null }, { name: "moonshotai", label: "Moonshot AI", ways: ["key"], connected: true, models: 4, prefixes: [""], hint: null }] };
const pvLimit = (group, minutes, used) => ({ group, label: "", minutes, used, resets: 1798340400, left: null });
const pvQuota = { antigravity: { state: "ok", money: null, windows: [pvLimit("Gemini", 10080, 14), pvLimit("Gemini", 300, 0), pvLimit("Claude and GPT", 10080, 88), pvLimit("Claude and GPT", 300, 30)] },
  claude: { state: "unknown", windows: [], money: null }, moonshotai: { state: "ok", windows: [], money: { kind: "balance", amount: "12.50", currency: "USD" } } };
const pvPosts = [], pvAsked = [], pvFetch = window.fetch, pvRead = { codex: 1798200000, vendors: 1798200060 };
window.fetch = async (path, options = {}) => {
  if (path === "/api/agent-reports/vendors") return new Response(JSON.stringify(pvVendors));
  if (path === "/api/secrets/codex-auth/profile") { pvPosts.push(JSON.parse(options.body)); return new Response(JSON.stringify({ error: "accounts_changed" }), { status: 409 }); }
  if (path === "/api/quota") {
    pvAsked.push([options.method, options.headers["X-CSRF-Token"]]);
    if (pvAsked.length === 1) return new Response("{}", { status: 503 });
    pvRead.vendors = 1798201000; setTimeout(() => { pvRead.codex = 1798201020; pvQuota.moonshotai.money.amount = "9.10"; }, 2500);
    return new Response(JSON.stringify({ asked: 1798200990.5 }), { status: 202 });
  }
  const response = await pvFetch(path, options);
  return path === "/api/secrets" ? new Response(JSON.stringify({ ...await response.json(), codex_accounts: pvAccounts, vendor_quota: pvQuota, quota_read: pvRead })) : response;
};
"""
AI_PAGE_FLOW = r"""
(async () => {
  const until = async (check, what) => {
    for (let i = 0; i < 200; i++) { const value = check(); if (value) return value; await new Promise(r => setTimeout(r, 25)); }
    throw new Error("timeout " + what);
  };
  const expect = (value, what) => { if (!value) throw new Error(what); };
  const $ = id => document.getElementById(id), seen = id => $(id).getClientRects().length > 0, top = id => $(id).getBoundingClientRect().top;
  const bar = document.querySelector(".app-topbar"), reads = id => { const y = top(id), low = bar.getBoundingClientRect().bottom; return y >= low - 1 && y < innerHeight - 60; };
  const accounts = "secret-card-codex-accounts", vendors = "secret-card-vendors";
  try {
    await until(() => $(accounts).contains(document.activeElement) || document.activeElement === $(accounts), "the old address opens the accounts");
    await until(() => reads("profiles-title"), "their title can be read " + top("profiles-title"));
    expect($("secrets-dashboard").dataset.resourceTab === "models" && $("secrets-title").textContent === "AI & Provider", "one page");
    expect($("res-models-link").getAttribute("aria-current") === "true" && !document.querySelector('nav [href="#secrets/accounts"]'), "one entry in the menu");
    expect(seen("models-board") && seen(accounts) && top("models-board") < top(vendors) && $(vendors).contains($(accounts)), "the models, then one list");
    await until(() => document.querySelector('[data-vendor="deepseek"]'), "providers");
    expect([...document.querySelectorAll("#vendors-list > li > .provider-who > strong")].map(n => n.textContent).join() === "Codex,Antigravity,DeepSeek,Claude,Moonshot AI,Nhà cung cấp khác", "a row for each provider");
    const row = alias => document.querySelector(`#profiles-rows [data-alias="${alias}"]`), shown = root => [...root.querySelectorAll("button")].filter(b => b.getClientRects().length).map(b => b.textContent).join();
    expect([...document.querySelectorAll("#vendors-list > li > .provider-who > .model-icon")].filter(n => n.firstElementChild || n.textContent).length === 6, "every provider has its mark");
    expect($("profiles-current").textContent === "Đang dùng: work" && !seen("profiles-current") && $("profiles-count").textContent === "4 tài khoản" && row("work").querySelector("strong").textContent === "a***@example.com", "accounts");
    expect(shown(row("work")) === "⋯" && shown(row("du-phong")) === "Đăng nhập lại,⋯" && shown(row("kho")) === "Chuyển sang,⋯", "the next step of each account");
    const quota = root => [...root.querySelectorAll(".quota-line, .quota small")].filter(n => n.getClientRects().length).map(n => n.textContent.replace(/ lúc .*/, "")).join("|");
    expect(quota(row("work")) === "Tuầnđã dùng 100%|Làm mới|5 giờđã dùng 0%" && row("work").querySelector("progress").value === 100, "limits " + quota(row("work")));
    expect(quota(row("kho")) === "Tuầnđã dùng 42%|5 giờđã dùng 83%|Làm mới" && [...row("kho").querySelectorAll(".quota-line")].map(n => n.dataset.tone).join() === ",warn", "little left " + quota(row("kho")));
    expect(!quota(row("du-phong")) && quota(row("moi")) === "Bấm Kiểm tra để đọc mức đã dùng" && !quota(document.querySelector("#profiles-quota").parentElement), "no numbers");
    const other = name => quota(document.querySelector(`li[data-vendor="${name}"]`));
    expect(other("antigravity") === "Gemini|Tuầnđã dùng 14%|5 giờđã dùng 0%|Claude and GPT|Tuầnđã dùng 88%|Làm mới|5 giờđã dùng 30%", "a group of models has its own limits " + other("antigravity"));
    expect(other("moonshotai") === "Số dư 12.50 USD" && other("claude") === "Hãng này chưa có cách đọc mức đã dùng" && !other("deepseek"), "money, or nothing to read");
    const said = () => $("quota-read").textContent, ask = $("quota-refresh"), first = said();
    expect(seen("quota-ask") && first.startsWith("Quota đọc lúc ") && $("quota-read").getAttribute("aria-live") === "off", "the time of the last reading " + first);
    ask.focus(); ask.click(); await until(() => said() === "Chưa gửi được yêu cầu. Vui lòng thử lại." && !ask.hasAttribute("aria-disabled"), "refused " + said());
    ask.click(); ask.click(); expect(said() === "Đang đọc quota…" && ask.getAttribute("aria-disabled") === "true" && document.activeElement === ask, "waiting");
    await until(() => pvRead.codex > 1798201000 || said() !== "Đang đọc quota…", "reading"); expect(said() === "Đang đọc quota…", "both readers have to answer");
    await until(() => !ask.hasAttribute("aria-disabled"), "read"); expect(said().startsWith("Quota đọc lúc ") && said() !== first && other("moonshotai") === "Số dư 9.10 USD", "new numbers " + said());
    expect(pvAsked.length === 2 && pvAsked.every(([method, token]) => method === "POST" && token === "a".repeat(64)), "one request for each press");
    $("models-more").click(); expect(document.activeElement === $(vendors), "to the list"); await until(() => reads("vendors-title"), "vendors title " + top("vendors-title"));
    $("profiles-toggle").click(); expect(!row("work").getClientRects().length && seen("profiles-current") && quota($("profiles-quota").parentElement).startsWith("Tuầnđã dùng 100%") && $("profiles-toggle").getAttribute("aria-expanded") === "false", "closed"); $("profiles-toggle").click();
    const more = row("kho").querySelector(".icon-btn"), key = name => document.activeElement.dispatchEvent(new KeyboardEvent("keydown", { key: name, bubbles: true }));
    more.click(); expect(shown(row("kho")) === "Chuyển sang,⋯,Kiểm tra,Đăng nhập lại,Gỡ" && document.activeElement.dataset.operation === "check", "menu " + shown(row("kho")));
    const box = document.activeElement.parentElement.getBoundingClientRect(); expect(box.left >= 0 && box.right <= innerWidth, "menu inside the page " + box.left + " " + box.right);
    key("Escape"); expect(shown(row("kho")) === "Chuyển sang,⋯" && document.activeElement === more, "Escape"); more.click(); $("profiles-toggle").focus(); expect(shown(row("kho")) === "Chuyển sang,⋯", "leaving closes it");
    more.click(); document.activeElement.click(); expect(row("kho").contains($("profiles-form")) && $("profiles-action").textContent === "Kiểm tra · kho" && document.activeElement === $("profiles-password"), "in the row of its account");
    key("Escape"); expect(!seen("profiles-form") && document.activeElement === more, "back to the menu");
    $("vendors-provider").value = "openai"; $("vendors-provider").dispatchEvent(new Event("change", { bubbles: true })); $("vendors-add").click();
    expect($("vendors-other").contains($("vendors-form")) && seen("vendors-form"), "OpenAI by key is not the row of Codex"); $("vendors-close").click();
    row("du-phong").querySelector('[data-operation="login"]').click(); expect(row("du-phong").contains($("profiles-form")) && document.activeElement === $("profiles-password"), "sign in again");
    $("profiles-password").value = "x"; $("profiles-submit").click();
    await until(() => pvPosts.length === 1, "sent"); expect(pvPosts[0].operation === "login" && pvPosts[0].alias === "du-phong", "what is sent");
    await until(() => $("profiles-message").textContent.startsWith("Danh sách đã thay đổi"), "answer " + $("profiles-message").textContent);
    expect(row("du-phong").contains($("profiles-message")), "the answer is in the same row");
    expect(document.documentElement.scrollWidth <= innerWidth, "width " + document.documentElement.scrollWidth);
    for (const tab of ["keys", "projects"]) { location.hash = "#secrets/" + tab; await until(() => $("secrets-dashboard").dataset.resourceTab === tab, tab); expect(!seen(accounts), "only on its page"); }
    location.hash = "#secrets/accounts"; await until(() => seen(accounts) && document.activeElement === $(accounts), "from another page");
    document.title = "AI_PAGE_PASS";
  } catch (error) { document.title = "AI_PAGE_FAIL " + error.message; }
})();
"""
# Connecting a vendor the way Orca connects an account: open the link, paste the code, done. Any other provider: a key.
VENDORS_HTTP = r"""
const sent = [], link = "https://claude.ai/oauth/authorize?I" + "a".repeat(200);
const vendor = (name, label, ways, connected = false) => ({ name, label, ways, connected, models: connected ? 3 : 0, prefixes: ways.includes("key") ? ["sk-ant-oat", "sk-ant-api"] : [], hint: null });
const state = { configured: true, csrf_token: "b".repeat(64), job: null, vendors: [vendor("antigravity", "Antigravity", ["link"]), vendor("claude", "Claude", ["link", "key"]), { ...vendor("deepseek", "DeepSeek", ["bot", "key"]), prefixes: [""] }],
  providers: [["openrouter", "OpenRouter"], ["xai", "SpaceXSI"], ...Array.from({ length: 30 }, (_, n) => ["hang-" + n, "Hãng " + n])] };
const job = (phase, fields) => Object.assign(state, { job: { id: "1", vendor: "claude", label: "Claude", turn: 0, account: null, phase, ...fields } });
window.fetch = async (path, options = {}) => {
  const reply = (status, data) => new Response(JSON.stringify(data), { status });
  if (path === "/api/me") return reply(200, {});
  if (path !== "/api/agent-reports/vendors") return reply(404, {});
  if (options.method !== "POST") return reply(200, state);
  const body = JSON.parse(options.body);
  sent.push(body);
  if (body.confirm_password === "sai") return reply(401, { error: "reauth_failed" });
  if (body.action === "cancel") job("cancelled");
  else if (body.action === "answer") job("done", { turn: 1, account: "o***@example.com", message: "Đã kết nối Claude." });
  else if (body.action === "remove") job("failed", { id: "2", message: "Agent Microbig đang dùng model của Claude." });
  else if (body.way === "link") job("waiting", { url: link, code: null, seconds: 590 });
  else job("starting", { vendor: body.vendor, label: "SpaceXSI", percent: 43 });
  if (body.action === "answer") state.vendors = [state.vendors[0], vendor("claude", "Claude", ["link", "key"], true), state.vendors[2]];
  return reply(202, state);
};
"""
VENDORS_FLOW = r"""
(async () => {
  const until = async (check, what) => {
    for (let i = 0; i < 200; i++) { const value = check(); if (value) return value; await new Promise(r => setTimeout(r, 25)); }
    throw new Error("timeout " + what);
  };
  const expect = (value, what) => { if (!value) throw new Error(what); };
  const $ = id => document.getElementById(id), row = name => document.querySelector(`[data-vendor="${name}"]`), seen = id => $(id).getClientRects().length > 0;
  const press = (name, text) => [...row(name).querySelectorAll("button")].find(b => b.textContent === text).click();
  const narrow = what => expect(document.documentElement.scrollWidth <= innerWidth, what + " " + document.documentElement.scrollWidth);
  const confirm = password => { $("vendors-password").value = password; $("vendors-submit").click(); };
  try {
    await until(() => row("claude"), "rows"); narrow("rows");
    expect(!seen("vendors-tools") && !seen("secret-card-codex-accounts"), "nothing is open, and the list does not wait for Codex");
    press("deepseek", "Kết nối");
    expect($("vendors-ways").innerText.includes("Dùng khóa DeepSeek của bot") && $("vendors-ways").querySelector("[value=bot]").checked && !seen("vendors-key-field"), "the key of the bot needs no typing");
    confirm("x"); await until(() => sent.length === 1, "bot"); expect(JSON.stringify(sent.shift()) === '{"action":"connect","vendor":"deepseek","confirm_password":"x","way":"bot","key":""}', "bot way");
    job("done", { vendor: "deepseek", label: "DeepSeek", message: "Đã kết nối DeepSeek." }); await until(() => $("vendors-message").textContent === "Đã kết nối DeepSeek.", "bot done");
    press("claude", "Kết nối");
    expect(row("claude").contains($("vendors-form")) && !seen("vendors-key-field") && document.activeElement === $("vendors-password"), "in its own row");
    confirm("sai"); await until(() => $("vendors-message").textContent === "Mật khẩu Admin chưa đúng.", "password"); expect(seen("vendors-form"), "still open");
    confirm("x"); await until(() => seen("vendors-link"), "link"); narrow("link");
    expect(!seen("vendors-form") && $("vendors-open").href === link && $("vendors-url").textContent === link && $("vendors-open").rel === "noopener noreferrer", "link");
    expect($("vendors-progress").textContent === "Đang chờ bạn đăng nhập Claude. Còn 10 phút." && document.activeElement === $("vendors-open"), $("vendors-progress").textContent);
    expect([...document.querySelectorAll("#vendors-list button[data-operation], #vendors-add")].every(b => b.disabled) && !row("claude").querySelector("[data-operation]"), "one at a time");
    $("vendors-cancel").click(); await until(() => $("vendors-message").textContent === "Đã hủy. Chưa có gì thay đổi.", "cancelled"); expect(!$("vendors-open").href, "no old link");
    press("claude", "Kết nối"); confirm("x"); await until(() => seen("vendors-answer"), "again");
    $("vendors-code").value = "ma#1"; $("vendors-continue").click();
    await until(() => $("vendors-message").textContent === "Tài khoản o***@example.com. Đã kết nối Claude.", "done");
    expect(row("claude").contains($("vendors-message")) && row("claude").querySelector(".badge").textContent === "Đã kết nối" && row("claude").querySelector("small").textContent === "3 model", "row"); narrow("done");
    press("claude", "Kết nối lại"); $("vendors-ways").querySelector("[value=key]").click();
    expect(seen("vendors-key-field") && $("vendors-key-hint").textContent === "Khóa bắt đầu bằng sk-ant-oat hoặc sk-ant-api.", "key"); narrow("key");
    $("vendors-close").click(); expect(!seen("vendors-tools") && document.activeElement.getAttribute("aria-label") === "Thao tác khác với Claude", "closed");
    press("claude", "Gỡ"); confirm("x"); await until(() => $("vendors-message").textContent === "Agent Microbig đang dùng model của Claude.", "refused at once");
    expect(seen("vendors-message") && !seen("vendors-form"), "the answer is not behind the form");
    const list = $("vendors-provider"), groups = [...list.querySelectorAll("optgroup")];
    expect($("vendors-add").disabled && groups.map(g => g.children.length).join() === "20,12" && list.options[2].text === "SpaceXSI (xai)", "providers");
    list.value = "xai"; list.dispatchEvent(new Event("change", { bubbles: true })); $("vendors-add").click();
    expect($("vendors-other").contains($("vendors-form")) && !seen("vendors-ways") && document.activeElement === $("vendors-key"), "a key is all");
    $("vendors-key").value = "khoa-bi-mat"; confirm("x"); await until(() => seen("vendors-job"), "job");
    expect($("vendors-progress").textContent === "Máy chủ đang tải chương trình của SpaceXSI… 43%" && !$("vendors-key").value && list.value === "xai", "download"); narrow("job");
    const told = sent.map(({ confirm_password, ...body }) => JSON.stringify(body));
    expect(told.join() === ['{"action":"connect","vendor":"claude","way":"link","key":""}', '{"action":"connect","vendor":"claude","way":"link","key":""}', '{"action":"cancel","job":"1"}',
      '{"action":"connect","vendor":"claude","way":"link","key":""}', '{"action":"answer","job":"1","turn":0,"text":"ma#1"}', '{"action":"remove","vendor":"claude"}', '{"action":"connect","vendor":"xai","way":"key","key":"khoa-bi-mat"}'].join(), told.join());
    document.title = "VENDORS_PASS";
  } catch (error) { document.title = "VENDORS_FAIL " + error.message; }
})();
"""
ANSWER_FLOW = r"""
(async () => {
  const until = async (check, what) => {
    for (let i = 0; i < 200; i++) { const value = check(); if (value) return value; await new Promise(r => setTimeout(r, 25)); }
    throw new Error("timeout " + what);
  };
  const expect = (value, what) => { if (!value) throw new Error(what); };
  const byText = text => [...document.querySelectorAll("button")].find(b => b.textContent === text && b.getClientRects().length);
  try {
    location.hash = "#agent-reports"; dispatchEvent(new HashChangeEvent("hashchange"));
    if (innerWidth < 768) (await until(() => document.querySelector('[data-key="card-47"]'), "card")).click();
    else (await until(() => byText("Xử lý ticket"), "area")).click();
    const jump = await until(() => byText("Trả lời GĐ2"), "jump");
    const answer = () => document.getElementById("agent-answer");
    jump.click();
    expect(document.activeElement === answer(), "focus");
    const box = answer().closest("section");
    expect(box.textContent.includes("Trả lời GĐ2 #47") && !byText("Duyệt và thực thi"), "title");
    expect(document.querySelectorAll("ul.rich-list > li").length === 2 && ![...document.querySelectorAll("h3")].some(h => h.textContent === "Tệp liên quan"), "questions");
    byText("Gửi cho GĐ2").click();
    expect(sent.length === 0 && box.textContent.includes("Hãy ghi câu trả lời"), "empty");
    const next = document.querySelector(".delivery-next");
    expect(next.textContent.includes("Trả lời GĐ2") && next.textContent.includes("Dừng ticket này") && !next.querySelector("details"), "next step");
    expect(box.querySelectorAll(".agent-picks button").length === 3, "ready answers");
    byText("Duyệt mẫu cho cả 27 sản phẩm").click(); byText("Duyệt mẫu cho cả 27 sản phẩm").click();
    expect(answer().value === "Duyệt mẫu cho cả 27 sản phẩm" && document.activeElement === answer(), "picked");
    document.getElementById("agent-confirm").value = "sai"; byText("Gửi cho GĐ2").click();
    await until(() => box.textContent.includes("Mật khẩu Admin không đúng"), "refused");
    expect(answer().value === "Duyệt mẫu cho cả 27 sản phẩm", "kept");
    expect(document.documentElement.scrollWidth <= innerWidth, "width");
    if (new URLSearchParams(location.search).has("still")) { document.title = "STILL"; return; }
    document.getElementById("agent-confirm").value = "đúng"; byText("Gửi cho GĐ2").click();
    await until(() => !answer(), "closed");
    expect(sent[1].action === "answer" && sent[1].note === "Duyệt mẫu cho cả 27 sản phẩm" && sent[1].revision === "a".repeat(64), "body");
    document.title = "ANSWER_PASS";
  } catch (error) { document.title = "ANSWER_FAIL " + error.message; }
})();
"""


class AdminStaticTests(unittest.TestCase):
    def read(self, name):
        return (STATIC_DIR / name).read_text(encoding="utf-8")

    def test_files_exist_in_listener_package(self):
        for name in ("index.html", "app.css", "app.js", "team.js"):
            with self.subTest(name=name):
                self.assertTrue((STATIC_DIR / name).is_file())
                self.assertTrue(self.read(name).strip())

    def test_html_uses_only_external_same_origin_script_and_style(self):
        markup = Markup(self.read("index.html"))
        self.assertEqual(markup.inline_content, [])
        self.assertEqual(
            [attrs.get("src") for tag, attrs in markup.elements if tag == "script"],
            ["/static/team.js", "/static/app.js"],
        )
        self.assertEqual(
            [attrs.get("href") for tag, attrs in markup.elements
             if tag == "link" and attrs.get("rel") == "stylesheet"],
            ["/static/app.css"],
        )
        for tag, attrs in markup.elements:
            with self.subTest(tag=tag, attrs=attrs):
                self.assertNotIn("style", attrs)
                self.assertNotIn(tag, {"style"})
                self.assertFalse(any(attr.startswith("on") for attr in attrs))

    def test_javascript_avoids_parser_and_execution_sinks(self):
        for name in ("app.js", "team.js"):
            with self.subTest(name=name):
                self.assertNotRegex(
                    self.read(name),
                    r"\b(?:innerHTML|outerHTML|insertAdjacentHTML|eval)\b"
                    r"|\bdocument\s*\.\s*write(?:ln)?\b|\bnew\s+Function\b",
                )

    def test_assets_have_no_external_references(self):
        for name in ("index.html", "app.css", "app.js", "team.js"):
            with self.subTest(name=name):
                self.assertNotRegex(self.read(name), re.compile(r"https?://", re.IGNORECASE))

    def test_codex_auth_busy_text_is_in_both_the_error_table_and_the_history_labels(self):
        script = self.read("app.js")
        text = "Bot đang có phiên Codex App Server chạy — thử lại sau ít phút. Chưa thay đổi gì."
        for name in ("codexErrors", "secretHistoryLabels"):
            with self.subTest(table=name):
                table = re.search(r"const " + name + r" = \{(.*?)\n  \};", script, re.S)
                self.assertIsNotNone(table)
                self.assertIn('code_repro_busy: "' + text + '"', table.group(1))

    def test_superseded_run_uses_neutral_badge_and_action_label(self):
        script = self.read("app.js")
        self.assertIn('["SUPERSEDED", "CHAT"]', script)
        self.assertIn('["SUPERSEDED", "Đã thay thế"]', script)

    def test_code_repro_run_labels_and_listener_step(self):
        script = self.read("app.js")
        self.assertIn('["CODE_REPRO", "CHAT"]', script)
        self.assertIn('["CODE_REPRO", "Tái hiện trên code (chỉ đọc)"]', script)
        self.assertIn('step.link === "listener"', script)
        self.assertIn('run.phase === "code_repro"', script)
        self.assertIn("Kết luận Code Repro", script)
        self.assertIn('"Listener"', script)

    def test_code_repro_strings_match_the_trace_writer(self):
        # app.js keeps these as literals (no import across the JS/Python border); this ties them to the owner.
        from tg_triage import classification_log
        phase = getattr(classification_log, "PHASE_CODE_REPRO", None)
        if phase is None:
            self.skipTest("classification_log.PHASE_CODE_REPRO is not merged into this tree yet")
        self.assertEqual(phase, "code_repro")
        self.assertIn('run.phase === "' + phase + '"', self.read("app.js"))

    def test_required_controls_and_labels(self):
        markup = Markup(self.read("index.html"))
        ids = {attrs["id"]: (tag, attrs) for tag, attrs in markup.elements if "id" in attrs}
        self.assertEqual(len(ids), sum("id" in attrs for _, attrs in markup.elements))
        for ident, expected in {
            "login-form": "form", "password": "input", "run-inputs": "div",
            "run-steps": "div", "run-proposal": "div", "run-decision": "div",
            "back-button": "button", "pause-button": "button", "follow-button": "button",
            "runs-list": "ol", "load-more": "button",
            "batch-dashboard": "main", "batches-list": "ol", "batch-messages": "ol",
            "batch-trace": "section", "batch-scope": "select", "batch-rounds": "div",
            "batch-trace-jump": "button", "choose-batch": "button", "run-view-link": "a",
        }.items():
            with self.subTest(ident=ident):
                self.assertEqual(ids[ident][0], expected)
        self.assertEqual(ids["password"][1]["type"], "password")
        self.assertIn(("label", {"for": "password"}), markup.elements)
        self.assertIn(("label", {"for": "batch-scope"}), markup.elements)
        self.assertEqual(ids["batch-trace"][1]["aria-labelledby"], "batch-trace-title")
        self.assertEqual(ids["run-view-link"][1]["href"], "#runs")
        self.assertEqual(ids["pause-button"][1]["aria-label"], "Tạm dừng cập nhật realtime")
        for label in (
            "Mật khẩu", "Đầu vào", "Thinking & công cụ", "Đầu ra của trợ lý",
            "Code quyết định", "Danh sách", "Theo lượt mới nhất", "Tải thêm",
        ):
            with self.subTest(label=label):
                self.assertIn(label, markup.text)

    def test_secret_form_markup_has_no_plaintext_named_input_or_inline_script(self):
        markup = Markup(self.read("index.html"))
        ids = {attrs["id"]: (tag, attrs) for tag, attrs in markup.elements if "id" in attrs}
        for ident in ("secret-value", "secret-confirm", "models-password"):
            with self.subTest(field=ident):
                tag, attrs = ids[ident]
                self.assertEqual(tag, "input")
                self.assertEqual(attrs.get("type"), "password")
                self.assertEqual(attrs.get("autocomplete"), "off")
                self.assertNotIn("value", attrs)
                self.assertNotIn("name", attrs)
                self.assertTrue(any(tag == "label" and attrs.get("for") == ident
                                    for tag, attrs in markup.elements))
        self.assertIn("hidden", ids["secret-restart-option"][1])
        self.assertEqual(ids["secret-progress"][0], "ol")
        self.assertEqual(ids["secret-result"][1]["aria-live"], "polite")
        self.assertEqual(ids["secret-history-table"][0], "table")

    def headless_title(self, viewport, mock, flow, fragment="secrets"):
        """Run the shipped HTML/CSS/JS in Chromium with a fake fetch and return the title the flow sets."""
        executable = Path(os.environ["TG_TRIAGE_TEST_HEADLESS"])
        self.assertTrue(executable.is_file(), "TG_TRIAGE_TEST_HEADLESS must point to an installed executable")
        markup = self.read("index.html").replace(
            '<link rel="stylesheet" href="/static/app.css">', "<style>" + self.read("app.css") + "</style>"
        ).replace('<script defer src="/static/app.js"></script>', "").replace('<script defer src="/static/team.js"></script>', "")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            fixture = root / "fixture.html"
            fixture.write_text(markup.replace("</body>", "".join(
                "<script>" + script + "</script>" for script in (mock, self.read("team.js"), self.read("app.js"), flow)
            ) + "</body>"), encoding="utf-8")
            result = subprocess.run([
                str(executable), "--headless", "--disable-background-networking",
                "--disable-component-update", "--disable-sync", "--no-first-run",
                "--no-default-browser-check", "--no-proxy-server",
                "--host-resolver-rules=MAP * ~NOTFOUND", "--disable-gpu",
                # The offline fixture has a fake fetch. Keep Chromium's normal
                # process model because single-process mode crashes on Windows.
                "--disable-software-rasterizer", "--no-sandbox",
                "--user-data-dir=" + str(root / "profile"),
                f"--window-size={viewport},900", "--virtual-time-budget=22000", "--dump-dom",
                fixture.as_uri() + "?viewport=" + str(viewport) + "#" + fragment,
            ], capture_output=True, encoding="utf-8", errors="replace", timeout=30)
        title = re.search(r"<title>([^<]*)</title>", result.stdout)
        self.assertEqual(result.returncode, 0, result.stderr[-1500:])
        self.assertIsNotNone(title, "Chromium did not produce a document")
        return title[1]

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_delivery_confirm_field_borders_reach_three_to_one_in_browser(self):
        for viewport in (390, 1440):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, MOCK_HTTP, DELIVERY_FIELD_FLOW), "DELIVERY_FIELD_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_the_owner_decides_on_the_page_of_the_five_bots_in_browser(self):
        for viewport, mode in ((390, "on"), (1440, "on"), (1440, "none")):
            with self.subTest(viewport=viewport, mode=mode):
                self.assertEqual(self.headless_title(viewport, f'const MODE = "{mode}";' + TEAM_HTTP, TEAM_FLOW, "agent-team" if mode == "none" else "batches"), "TEAM_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_admin_setup_cards_dialogs_and_360px_in_browser(self):
        for viewport, mode in ((360, "setup"), (1440, "setup"), (360, "fresh"), (360, "complete")):
            with self.subTest(viewport=viewport, mode=mode):
                self.assertEqual(self.headless_title(viewport, f'const MODE = "{mode}";' + TEAM_SETUP_HTTP, TEAM_SETUP_FLOW, "batches"), "SETUP_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_a_real_telegram_account_is_connected_on_the_page_in_browser(self):
        for viewport, mode in ((360, "account"), (1440, "account"), (360, "reload")):
            with self.subTest(viewport=viewport, mode=mode):
                self.assertEqual(self.headless_title(viewport, f'const MODE = "{mode}";' + TEAM_SETUP_HTTP, TEAM_ACCOUNT_FLOW, "batches"), "ACCOUNT_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_agent_team_only_mode_in_browser(self):
        for viewport in (360, 1440):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, TEAM_ONLY_HTTP, TEAM_ONLY_FLOW, "batches"), "ONLY_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_every_project_is_on_the_overview_pages_in_browser(self):
        for viewport in (390, 1440):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, ANSWER_HTTP + BOARD_HTTP + OVERVIEW_HTTP, OVERVIEW_FLOW, "batches"), "OVERVIEW_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_the_owner_answers_gd2_on_the_ticket_in_browser(self):
        for viewport in (390, 1440):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, ANSWER_HTTP, ANSWER_FLOW), "ANSWER_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_a_stopped_waiting_or_idle_gd2_names_the_next_step_in_browser(self):
        for mode in ("idle", "failed", "quota"):
            with self.subTest(mode=mode):
                self.assertEqual(self.headless_title(1440, ANSWER_HTTP, f'const MODE = "{mode}";' + ASK_FLOW), "ASK_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_the_board_shows_who_holds_each_ticket_in_browser(self):
        for viewport in (390, 1024, 1440):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, ANSWER_HTTP + BOARD_HTTP, BOARD_FLOW, "batches"), "BOARD_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_a_card_is_dragged_to_its_next_step_or_up_the_line_in_browser(self):
        for viewport in (390, 1024, 1440):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, ANSWER_HTTP + BOARD_HTTP + DRAG_HTTP, DRAG_FLOW, "batches"), "DRAG_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_one_password_carries_the_steps_of_many_tickets_in_browser(self):
        for viewport in (390, 1440):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, ANSWER_HTTP + BOARD_HTTP + DRAG_HTTP + CONFIRM_HTTP, CONFIRM_FLOW, "batches"), "CONFIRM_PASS")

    def test_the_page_names_the_time_the_server_keeps(self):
        self.assertIn(f"trong {admin.CONFIRM_SECONDS // 60} phút.", self.read("app.js"))

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_the_batch_list_says_what_came_of_each_batch_in_browser(self):
        for viewport in (390, 1440):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, ANSWER_HTTP + BOARD_HTTP, BATCHES_FLOW, "batches"), "BATCHES_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_other_vendors_can_be_chosen_by_name_in_browser(self):
        for viewport in (390, 1440):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, MODELS_HTTP, MODELS_FLOW.replace("PICKER", PICKER)), "MODELS_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_the_fallback_offers_every_connected_provider_in_browser(self):
        for viewport, pictures in ((390, True), (1440, True), (1440, False)):
            with self.subTest(viewport=viewport, pictures=pictures):
                mock = (CODEX_HTTP + CODEX_MODEL_HTTP + "const wfLegacyFound = false, PICTURES = " + str(pictures).lower() + ";"
                        + WORKFLOW_HTTP + LIMITS_HTTP)
                self.assertEqual(self.headless_title(viewport, mock, LIMITS_FLOW.replace("PICKER", PICKER)), "LIMITS_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_connected_providers_can_stand_in_for_codex_in_browser(self):
        mock = (CODEX_HTTP + CODEX_MODEL_HTTP + "const wfLegacyFound = false, PICTURES = true;" + WORKFLOW_HTTP + LIMITS_HTTP + SPARE_HTTP)
        for viewport in (390, 1440):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, mock, SPARE_FLOW.replace("PICKER", PICKER)), "SPARE_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_codex_accounts_and_the_other_providers_share_the_page_of_the_models_in_browser(self):
        mock = (CODEX_HTTP + CODEX_MODEL_HTTP + "const wfLegacyFound = false, PICTURES = true;" + WORKFLOW_HTTP + LIMITS_HTTP + AI_PAGE_HTTP)
        for viewport in (390, 1440):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, mock, AI_PAGE_FLOW, "secrets/accounts"), "AI_PAGE_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_each_project_has_a_switch_for_its_stages_in_browser(self):
        for viewport in (390, 1440):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, CODEX_HTTP + STAGES_HTTP, STAGES_FLOW, "secrets/projects"), "STAGES_PASS")

    def test_provider_marks_are_drawn_from_the_page_itself(self):
        page = self.read("index.html")
        marks = re.search(r'<template id="vendor-icons">(.*?)</template>', page, re.S)[1]
        names = re.findall(r'<svg data-vendor="([a-z]+)"', marks)
        self.assertEqual(len(names), len(set(names)))
        self.assertLessEqual({"openai", "claude", "antigravity", "deepseek", "openrouter"}, set(names))

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_a_vendor_is_connected_by_link_or_key_in_browser(self):
        for viewport in (390, 1440):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, VENDORS_HTTP, VENDORS_FLOW), "VENDORS_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_agent_markdown_is_drawn_as_labelled_rows_in_browser(self):
        script = self.read("app.js")
        parts = [re.search(r"^  function " + name + r"\(.*?^  }$", script, re.S | re.M)[0]
                 for name in ("element", "appendInlineMarkdown", "richText", "richLines", "resultSummary")]
        for viewport in (390, 1440):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, MOCK_HTTP, "\n".join(parts) + RESULT_FLOW), "RESULT_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_x3_secret_panel_real_dom_events_and_breakpoints(self):
        for viewport in (390, 900):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, MOCK_HTTP, UI_FLOW), "SECRET_UI_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_s4_codex_auth_panel_real_dom_events_and_breakpoints(self):
        for viewport in (390, 1200):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, CODEX_HTTP + CODEX_MODEL_HTTP,
                                                     CODEX_FLOW + CODEX_MODEL_FLOW.replace("PICKER", PICKER)), "CODEX_UI_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_workflow_model_pair_check_and_save_in_browser(self):
        for viewport in (390, 1200):
            for legacy_job_found in (True, False):
                with self.subTest(viewport=viewport, legacy_job_found=legacy_job_found):
                    fixture = "const wfLegacyFound = " + str(legacy_job_found).lower() + ";"
                    mock = CODEX_HTTP + CODEX_MODEL_HTTP + fixture + WORKFLOW_HTTP
                    self.assertEqual(self.headless_title(viewport, mock, WORKFLOW_FLOW.replace("PICKER", PICKER)), "WORKFLOW_UI_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_code_repro_steps_real_dom_at_phone_and_desktop(self):
        for viewport in (390, 1200):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, CODE_REPRO_HTTP, CODE_REPRO_FLOW, "run-7"),
                                 "CODE_REPRO_UI_PASS")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_provider_is_shown_before_the_model_in_the_existing_block(self):
        for viewport in (390, 1200):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, PROVIDER_HTTP, PROVIDER_FLOW, "run-9"),
                                 "PROVIDER_UI_PASS")

    def test_provider_is_part_of_the_existing_metadata_line_and_adds_no_markup(self):
        script = self.read("app.js")
        self.assertIn('join(step.provider, step.model || "Chưa ghi tên model"', script)
        self.assertNotIn("innerHTML", script[script.index("function renderSteps"):script.index("function renderProposal")])

    def test_s4_codex_auth_panel_markup(self):
        markup = Markup(self.read("index.html"))
        ids = {attrs["id"]: (tag, attrs) for tag, attrs in markup.elements if "id" in attrs}
        for ident, tag in {"secret-expiry-field": "div", "secret-verify-option": "label",
                           "secret-rollback": "button"}.items():
            with self.subTest(ident=ident):
                self.assertEqual(ids[ident][0], tag)
        # Rollback is a plain button: it must never submit the paste form or carry a credential.
        self.assertEqual(ids["secret-rollback"][1].get("type"), "button")
        self.assertIn("hidden", ids["secret-rollback"][1])
        self.assertIn("Quay về bản trước", markup.text)
        # The paste field for auth.json is the existing masked input, not a textarea.
        self.assertEqual((ids["secret-value"][1].get("type"), ids["secret-value"][1].get("autocomplete")),
                         ("password", "off"))
        self.assertFalse(any(tag == "textarea" for tag, _ in markup.elements))
        css = self.read("app.css")
        self.assertIn(".action-btn.secret-primary {", css)
        self.assertNotRegex(css, r"(?m)^\.secret-primary \{")

    def test_v2_shell_resource_navigation_and_project_switcher_markup(self):
        markup = Markup(self.read("index.html"))
        ids = {attrs["id"]: (tag, attrs) for tag, attrs in markup.elements if "id" in attrs}
        for ident, tag in {
            "app-sidebar": "aside",
            "sidebar-backdrop": "div",
            "sidebar-toggle": "button",
            "theme-toggle": "button",
            "login-theme-toggle": "button",
            "project-switcher": "div",
            "project-switcher-btn": "button",
            "project-switcher-pop": "div",
            "project-switcher-search": "input",
            "project-switcher-list": "div",
            "res-projects-link": "a",
            "res-models-link": "a",
            "res-keys-link": "a",
            "res-history-link": "a",
            "costs-view-link": "a",
            "costs-dashboard": "main",
            "secrets-refresh-btn": "button",
        }.items():
            with self.subTest(ident=ident):
                self.assertEqual(ids[ident][0], tag)
        # Icon-only buttons: the name is in the label, and a failed sign-out has its own line.
        self.assertEqual(ids["logout"][1].get("aria-label"), "Đăng xuất")
        self.assertTrue(ids["theme-toggle"][1].get("aria-label"))
        self.assertIn("logout-error", ids)
        self.assertEqual(ids["res-projects-link"][1].get("href"), "#secrets/projects")
        self.assertNotIn("res-accounts-link", ids)  # the Codex accounts are on the page of the models
        self.assertEqual(ids["res-models-link"][1].get("href"), "#secrets/models")
        self.assertEqual(ids["res-keys-link"][1].get("href"), "#secrets/keys")
        self.assertEqual(ids["res-history-link"][1].get("href"), "#secrets/history")

    @unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"),
                         "set TG_TRIAGE_TEST_HEADLESS to a preinstalled Chromium/headless shell for offline UI")
    def test_v2_theme_resource_tabs_and_responsive_shell_in_browser(self):
        for viewport in (390, 780, 1200):
            with self.subTest(viewport=viewport):
                self.assertEqual(self.headless_title(viewport, MOCK_HTTP, V2_SHELL_FLOW, "secrets"), "V2_SHELL_PASS")


# Real shipped JS/CSS run in Chromium with local HTTP and clipboard fixtures.
MOCK_HTTP = r"""
const sentinelKey = "BROWSER_SENTINEL_NEW_KEY_17";
const sentinelPassword = "BROWSER_SENTINEL_CONFIRM_21";
const stamp = "2026-11-27T05:00:00Z";
const experiment = { state: "stopped", step: "wrong", posts: [], polls: 0, recorded: false,
  helper: true, previous: "b".repeat(32), next: "saved_next_start" };

function publicJob(post, phase, code) {
  return { id: post.id, name: "gh-token", phase, actor: "admin-ui.123456789abc", action: post.action,
    stored: phase === "stopping", check: "write_unconfirmed", started_at: stamp, finished_at: phase === "done" ? stamp : null,
    result: code ? { code, unit_pid: code === "ok_restarted" ? 745 : null, effective: "next_start" } : null };
}

window.fetch = async (path, options = {}) => {
  const reply = (status, data) => new Response(JSON.stringify(data), { status });
  if (path === "/api/me") return reply(200, {});
  if (path === "/api/secrets") {
    const active = experiment.state === "running";
    return reply(200, {
      secrets: [{ name: "gh-token", description: "GitHub", status: "Sắp hết hạn", state: "expiring",
        expiry_state: "expiring", updated_at: stamp, required: true, command: "unused" },
        { name: "admin-password", description: "Mật khẩu Admin", status: "OK", state: "ok",
          command: "sudo tg-triage secrets set admin-password --restart" }],
      telegram_session: { status: "OK", state: "ok", command: "sudo -u tglistener tg-triage login" },
      csrf_token: "a".repeat(64), helper: { available: experiment.helper, write_ready: experiment.helper },
      bot: { state: experiment.state, pid: active ? 90 : null, instance: active ? "c".repeat(32) : null },
      previous: experiment.helper ? { "gh-token": { available: true, ref: experiment.previous, updated_at: stamp } } : {},
      model: null, active_job: null
    });
  }
  if (path === "/api/secrets/history") {
    return reply(200, { entries: experiment.recorded ? [{
      ts: stamp, action: "set", name: "gh-token", actor: "admin-ui.123456789abc", source: "ui", result: experiment.next
    }] : [] });
  }
  if (path.startsWith("/api/secrets/jobs/")) {
    experiment.polls++;
    if (experiment.step === "missing") return reply(404, { error: "job_not_found" });
    const post = experiment.posts.at(-1);
    if (path.endsWith(post.id)) {
      experiment.recorded = true;
      return reply(200, { job: publicJob(post, "done", experiment.next) });
    }
    throw new Error("polled wrong job");
  }
  if (path === "/api/secrets/gh-token" || path === "/api/secrets/gh-token/rollback") {
    const parsed = JSON.parse(options.body);
    const post = { id: options.headers["Idempotency-Key"], action: path.endsWith("/rollback") ? "rollback" : "set",
      restart: parsed.restart, bot_ref: parsed.bot_ref, prev_ref: parsed.prev_ref, verify: parsed.verify,
      authOK: options.headers["X-CSRF-Token"] === "a".repeat(64) && parsed.confirm_password === sentinelPassword,
      valueOK: parsed.value === sentinelKey };
    experiment.posts.push(post);
    if (experiment.step === "wrong") return reply(401, { error: "reauth_failed" });
    if (experiment.step === "missing") return reply(503, { error: "submission_unknown" });
    if (experiment.step === "pending") return reply(202, { job: publicJob(post, "stopping", null) });
    if (experiment.step === "busy") return reply(429, { error: "rate_limited", retry_after: 60 });
    if (experiment.step === "offline") return reply(503, { error: "helper_unavailable" });
    if (experiment.step === "audit") return reply(503, { error: experiment.next });
    return reply(200, { job: publicJob(post, "done", experiment.next) });
  }
  throw new Error("unexpected endpoint");
};
"""

UI_FLOW = r"""
const byId = id => document.getElementById(id);
function must(ok, why) { if (!ok) throw new Error(why); }
const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
async function until(expect, why) {
  for (let index = 0; index < 150; index++) {
    if (expect()) return;
    await wait(30);
  }
  throw new Error(why);
}
function clickAction(action) {
  const button = document.querySelector('[data-secret-action="' + action + '"]');
  must(button && !button.disabled, "action unavailable " + action);
  button.click();
}
function fillAndSubmit(action = "set") {
  if (action === "set") byId("secret-value").value = sentinelKey;
  byId("secret-confirm").value = sentinelPassword;
  byId("secret-form").requestSubmit();
  must(!byId("secret-value").value && !byId("secret-confirm").value, "credentials in inputs after submit");
  must(!document.body.innerText.includes(sentinelKey) && !document.body.innerText.includes(sentinelPassword), "visible secret");
}
function state(state) {
  const result = byId("secret-result");
  return !result.hidden && result.dataset.state === state;
}

(async () => {
  const viewport = Number(new URLSearchParams(location.search).get("viewport"));
  await until(() => document.querySelector('[data-secret-action="set"]'), "initial render");
  must(!byId("expiry-banner").hidden, "expiry banner missing");
  must(!document.querySelector('[data-secret-name="admin-password"]'), "password has Web actions");
  clickAction("set");
  await until(() => !byId("secret-panel").hidden, "editor not visible");
  const panel = byId("secret-panel");
  must(panel.getBoundingClientRect().width > 0 && panel.getBoundingClientRect().height > 0, "editor zero size");
  must(getComputedStyle(panel).position === "static" && panel.parentElement.id === "secret-card-gh-token",
    "key editor should open inside its card");
  must(byId("secret-value").getBoundingClientRect().height >= 44, "key target too small");
  must(byId("secret-restart-option").hidden && !byId("secret-restart").checked, "stopped bot offered restart");
  must(byId("secret-bot-warning").innerText.includes("sau khi có GO"), "missing stopped bot instructions");
  must(byId("secret-verify").checked && document.activeElement === byId("secret-value"), "default verify or focus");
  byId("secret-value").dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
  must(panel.hidden && document.activeElement?.dataset.secretAction === "set", "Escape did not restore focus");
  clickAction("set");
  await until(() => !panel.hidden, "reopen editor");
  fillAndSubmit();
  await until(() => !byId("secret-confirm-error").hidden, "reauth inline missing");
  must(byId("login-view").hidden && byId("secret-confirm").getAttribute("aria-invalid") === "true", "reauth logged out");
  must(experiment.posts[0].authOK && experiment.posts[0].valueOK &&
    !experiment.posts[0].restart && experiment.posts[0].bot_ref === null, "invalid stopped request");

  byId("secret-close").click();
  experiment.state = "running";
  clickAction("set");
  await until(() => !byId("secret-panel").hidden, "reopen for running bot");
  must(!byId("secret-restart-option").hidden && byId("secret-restart").checked, "restart default missing");
  experiment.step = "missing";
  fillAndSubmit();
  await until(() => state("helper") && !byId("secret-fields").disabled, "lost ACK lookup absent");
  const uncertainId = experiment.posts.at(-1).id;
  must(experiment.polls === 1 && !byId("secret-recovery-command").children.length, "unsafe lost ACK fallback");
  experiment.step = "pending";
  experiment.next = "ok_restarted";
  fillAndSubmit();
  await until(() => byId("secret-progress").innerText.includes("Dừng bot"), "progress absent");
  must(byId("secret-fields").disabled && byId("secret-close").disabled, "pending close or duplicate enabled");
  must(experiment.posts.at(-1).id === uncertainId, "retry generated a different job ID");
  await until(() => state("success"), "missing success");
  must(byId("secret-result").innerText.includes("PID 745"), "incorrect restarted outcome");
  must(byId("secret-result").innerText.includes("Chưa xác nhận được quyền ghi"), "verify warning missing");
  await until(() => !byId("secret-history-table").hidden, "history not refreshed");
  must(getComputedStyle(byId("secret-history-table")).display === (viewport < 768 ? "block" : "table"),
    "history breakpoint");
  byId("secret-close").click();
  must(document.activeElement?.dataset.secretAction === "set", "focus not restored");

  experiment.state = "running";
  for (const [code, expected] of [
    ["saved_next_start", "success"], ["restart_failed_rolled_back", "rolled-back"],
    ["rollback_failed", "rollback-failed"], ["restart_interrupted", "restart-interrupted"],
    ["rollback_restart_failed", "restart-interrupted"],
    ["rate_limited", "busy"], ["helper_unavailable", "helper"],
    ["audit_migration_required", "helper"], ["audit_legacy_changed", "helper"],
    ["audit_legacy_unsafe", "helper"], ["audit_legacy_reappeared", "helper"]
  ]) {
    clickAction("set");
    await until(() => !byId("secret-panel").hidden, "reopen editor");
    must(!byId("secret-restart-option").hidden && byId("secret-restart").checked, "running bot not defaulted");
    experiment.step = code.startsWith("audit_") ? "audit"
      : code === "helper_unavailable" ? "offline" : code === "rate_limited" ? "busy" : "done";
    experiment.next = code;
    if (code === "saved_next_start") byId("secret-restart").checked = false;
    fillAndSubmit();
    await until(() => state(expected), "missing state " + expected);
    if (code === "helper_unavailable") {
      const commands = byId("secret-recovery-command").innerText;
      must(commands.includes("sudo tg-triage secrets set gh-token") && !commands.includes("--restart"), "unsafe CLI fallback");
    }
    if (code === "audit_migration_required") {
      must(byId("secret-result").innerText.includes("migrate-audit"), "missing explicit audit setup hint");
      must(byId("secret-recovery-command").querySelector("code").textContent === "sudo tg-triage secrets migrate-audit",
        "missing explicit audit setup command");
    }
    if (code === "audit_legacy_changed") {
      must(byId("secret-result").innerText.includes("đối soát"), "missing legacy drift hint");
      must(!byId("secret-recovery-command").children.length, "offered automatic legacy reconciliation");
    }
    if (code === "audit_legacy_unsafe") {
      must(byId("secret-result").innerText.includes("không an toàn"), "unsafe legacy was shown as append-only drift");
      must(!byId("secret-recovery-command").children.length, "offered audit mutation on unsafe namespace");
    }
    if (code === "audit_legacy_reappeared") {
      must(byId("secret-result").innerText.includes("lại xuất hiện"), "missing retired-reappearance reason");
    }
    if (code === "restart_interrupted") {
      const guidance = byId("secret-result").innerText;
      must(guidance.includes("Bot đang chạy có thể vẫn dùng key MỚI"), "missing running-key ambiguity");
      must(guidance.includes("kiểm tra bot thủ công") && guidance.includes("đã có GO"), "missing manual or GO guidance");
      must(byId("secret-recovery-command").querySelector("code").textContent === "sudo tg-triage secrets status",
        "interrupted restart must suggest inspection before starting");
    }
    if (code === "rollback_restart_failed") {
      must(byId("secret-recovery-command").querySelector("code").textContent === "sudo systemctl start tg-triage",
        "confirmed old-key rollback should retain its conditional start guidance");
    }
    if (code === "saved_next_start") {
      must(!experiment.posts.at(-1).restart && byId("secret-result").innerText.includes("lần khởi động tới"),
        "incorrect save-only outcome");
    }
    byId("secret-close").click();
  }
  clickAction("rollback");
  await until(() => !byId("secret-panel").hidden, "rollback confirm absent");
  must(byId("secret-set-fields").hidden && byId("secret-previous").innerText.includes("2026"), "previous date not confirmed");
  experiment.step = "done";
  experiment.next = "ok_restarted";
  fillAndSubmit("rollback");
  await until(() => state("success"), "rollback success absent");
  must(experiment.posts.at(-1).prev_ref === experiment.previous && !experiment.posts.at(-1).valueOK, "bad rollback body");
  byId("secret-close").click();
  experiment.helper = false;
  clickAction("set");
  await until(() => byId("secret-card-gh-token").querySelector(".secret-command button"), "fallback missing");
  const fallback = byId("secret-card-gh-token").querySelector(".secret-command");
  const command = "sudo tg-triage secrets set gh-token";
  must(fallback.querySelector("code").textContent === command, "unsafe helper-down command");
  // Stub only the host clipboard APIs. Their permission prompts can outlive
  // Chromium's virtual clock, unlike the actual DOM event and selection.
  const clipboardWrites = [], legacyCopies = [];
  let denyClipboard = false;
  Object.defineProperty(navigator, "clipboard", { value: {
    async writeText(text) {
      clipboardWrites.push(text);
      if (denyClipboard) throw new DOMException("Fixture denied clipboard", "NotAllowedError");
    }
  } });
  document.execCommand = method => {
    const buffer = document.querySelector("textarea.secret-copy-buffer");
    legacyCopies.push({ method, selection: buffer?.value.slice(buffer.selectionStart, buffer.selectionEnd) });
    return false;
  };
  const copyButton = fallback.querySelector("button");
  const copyStatus = byId("copy-status");
  copyButton.click();
  await until(() => copyStatus.textContent === "Đã sao chép lệnh.", "clipboard copy unconfirmed");
  must(clipboardWrites.length === 1 && clipboardWrites[0] === command && !legacyCopies.length &&
    copyButton.textContent === "Đã chép", "clipboard got wrong command");
  denyClipboard = true;
  copyButton.click();
  await until(() => copyStatus.textContent === "Đã chọn lệnh để sao chép thủ công.", "manual copy unconfirmed");
  must(clipboardWrites.length === 2 && clipboardWrites[1] === command && legacyCopies.length === 1 &&
    legacyCopies[0].method === "copy" && legacyCopies[0].selection === command, "legacy copy got wrong selection");
  must(window.getSelection().toString() === command && document.activeElement === copyButton &&
    !document.querySelector("textarea.secret-copy-buffer") && copyButton.textContent === "Chép thủ công",
    "manual copy did not restore focus and select the exact command");
  document.title = "SECRET_UI_PASS";
})().catch(error => { document.title = "SECRET_UI_FAIL " + error.message; });
"""


# S4: the codex-auth account card and its shared panel, real shipped JS/CSS with a fake fetch.
CODEX_HTTP = r"""
const sentinelAuth = "BROWSER_SENTINEL_AUTH_JSON_29";
const sentinelPassword = "BROWSER_SENTINEL_CONFIRM_33";
const stamp = "2026-12-07T12:00:00Z";
const experiment = { configured: false, previous: false, posts: [], recorded: false, step: "done", helper: true, refless: false };

function codexBlock() {
  return experiment.configured
    ? { configured: true, account: "a***@example.com", plan: "plus", verified_at: stamp,
        previous_available: experiment.previous }
    : { configured: false, account: null, plan: null, verified_at: null, previous_available: false };
}

function publicJob(post, phase, code, check) {
  return { id: post.id, name: post.name, phase, actor: "admin-ui.123456789abc", action: post.action,
    stored: true, check: check || "verified", started_at: stamp, finished_at: phase === "done" ? stamp : null,
    result: code ? { code, unit_pid: null, effective: "next_start" } : null };
}

window.fetch = async (path, options = {}) => {
  const reply = (status, data) => new Response(JSON.stringify(data), { status });
  if (path === "/api/me") return reply(200, {});
  if (path === "/api/secrets") {
    return reply(200, {
      secrets: [{ name: "gh-token", description: "GitHub", status: "OK", state: "ok", expiry_state: "ok",
        updated_at: stamp, required: true, command: "unused" },
        { name: "codex-auth", description: "Tài khoản Codex (App Server)", expiry_state: "ok",
          status: experiment.configured ? "OK" : "Thiếu", state: experiment.configured ? "ok" : "missing",
          updated_at: experiment.configured ? stamp : null, required: true, command: null }],
      telegram_session: { status: "OK", state: "ok", command: "sudo -u tglistener tg-triage login" },
      csrf_token: "a".repeat(64), helper: { available: experiment.helper, write_ready: experiment.helper },
      bot: { state: "running", pid: 90, instance: "c".repeat(32) },
      previous: { "gh-token": { available: true, ref: "d".repeat(32), updated_at: stamp },
        "codex-auth": { available: experiment.previous, ref: experiment.previous && !experiment.refless ? "b".repeat(32) : null,
          updated_at: stamp } },
      codex: experiment.helper ? codexBlock() : null, model: null, active_job: null
    });
  }
  if (path === "/api/secrets/history") {
    return reply(200, { entries: experiment.recorded ? [{
      ts: stamp, action: "set", name: "codex-auth", actor: "admin-ui.123456789abc", source: "ui",
      result: "saved_next_start" }] : [] });
  }
  const route = /^\/api\/secrets\/([a-z.-]+?)(\/rollback)?$/.exec(path);
  if (route) {
    const parsed = JSON.parse(options.body);
    const post = { id: options.headers["Idempotency-Key"], name: route[1], path, action: route[2] ? "rollback" : "set",
      body: parsed, csrf: options.headers["X-CSRF-Token"] };
    experiment.posts.push(post);
    if (experiment.step === "bad_format") return reply(400, { error: "bad_format" });
    if (experiment.step.startsWith("verify_")) {
      return reply(200, { job: publicJob(post, "done", "verify_failed", experiment.step.slice("verify_".length)) });
    }
    if (experiment.step === "previous_invalid") return reply(200, { job: publicJob(post, "done", "previous_invalid") });
    if (experiment.step === "previous_network") return reply(200, { job: publicJob(post, "done", "previous_invalid", "network") });
    if (experiment.step === "recovery_required") return reply(200, { job: publicJob(post, "done", "recovery_required") });
    if (experiment.step === "write_failed") return reply(200, { job: publicJob(post, "done", "write_failed_rolled_back") });
    if (experiment.step === "interrupted") return reply(200, { job: publicJob(post, "done", "interrupted_no_change") });
    if (experiment.step === "helper_down") return reply(503, { error: "helper_unavailable" });
    if (experiment.step === "no_previous") {
      experiment.previous = false;
      return reply(409, { error: "no_previous" });
    }
    experiment.configured = true;
    experiment.previous = post.action === "set" || experiment.previous;
    experiment.recorded = true;
    return reply(200, { job: publicJob(post, "done", "saved_next_start") });
  }
  throw new Error("unexpected endpoint " + path);
};
"""

CODEX_FLOW = r"""
const byId = id => document.getElementById(id);
function must(ok, why) { if (!ok) throw new Error(why); }
const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
async function until(expect, why) {
  for (let index = 0; index < 150; index++) {
    if (expect()) return;
    await wait(30);
  }
  throw new Error(why);
}
const codexButton = () => document.querySelector('[data-secret-name="codex-auth"]');
const shown = id => !byId(id).hidden;
const visible = text => document.body.innerText.includes(text);
const resultText = () => byId("secret-result").innerText;
async function openCodex() {
  await until(() => codexButton() && !codexButton().disabled, "codex button unavailable");
  codexButton().click();
  await until(() => !byId("secret-panel").hidden, "codex panel not visible");
}
async function closePanel() {
  byId("secret-close").click();
  await until(() => byId("secret-panel").hidden, "panel did not close");
}
function fill(value, password = sentinelPassword) {
  byId("secret-value").value = value;
  byId("secret-confirm").value = password;
}
function cleared() {
  must(!byId("secret-value").value && !byId("secret-confirm").value, "credentials left in the inputs");
  must(!visible(sentinelAuth) && !visible(sentinelPassword), "credential visible on the page");
}

(async () => {
  const viewport = Number(new URLSearchParams(location.search).get("viewport"));
  await until(() => codexButton(), "codex card missing");
  const card = byId("secret-card-codex-auth");
  must(card.innerText.includes("Tài khoản Codex (App Server)") && card.innerText.includes("codex-auth"), "card heading");
  must(card.innerText.includes("Chưa cấu hình tài khoản Codex. Bot chưa dùng được App Server."), "empty account line");
  must(codexButton().textContent === "Cấu hình tài khoản", "configure label");
  must(getComputedStyle(codexButton()).backgroundColor !== getComputedStyle(document.querySelector('[data-secret-name="gh-token"]')).backgroundColor,
    "primary button fill overridden by .action-btn");

  await openCodex();
  const panel = byId("secret-panel");
  must(getComputedStyle(panel).position === "static" && panel.parentElement === card, "account editor should be inline");
  must(byId("secret-panel-title").textContent === "Đổi tài khoản Codex (App Server)", "panel title");
  must(document.querySelector('label[for="secret-value"]').textContent === "Nội dung auth.json", "value label");
  const field = byId("secret-value");
  must(field.type === "password" && field.getAttribute("autocomplete") === "off" && field.maxLength === 60000,
    "auth.json field is not a masked input below the 64 KiB body limit");
  must(document.activeElement === field && field.getBoundingClientRect().height >= 44, "focus or target size");
  must(byId("secret-value-hint").querySelector("code")?.textContent === "codex login", "codex login hint");
  must(byId("secret-expiry-field").hidden && byId("secret-verify-option").hidden, "key-only fields shown");
  must(byId("secret-restart-option").hidden && !byId("secret-restart").checked, "restart offered for the account");
  must(byId("secret-bot-warning").innerText.includes("Không restart bot — kết nối App Server kế tiếp dùng tài khoản mới."),
    "no-restart note");
  must(byId("secret-submit").textContent === "Lưu tài khoản" && byId("secret-submit").disabled === false, "submit");
  must(shown("secret-rollback") && byId("secret-rollback").disabled, "rollback must be disabled without a previous account");
  must(card.querySelector("#secret-codex-account").hidden, "empty account should not show the account rows");

  // Rollback has nothing to go back to: clicking the disabled button sends nothing.
  byId("secret-confirm").value = sentinelPassword;
  byId("secret-rollback").click();
  await wait(100);
  must(experiment.posts.length === 0, "rollback sent while disabled");

  // Failure paths keep the panel open with the credential field emptied.
  experiment.step = "bad_format";
  fill(sentinelAuth);
  byId("secret-form").requestSubmit();
  cleared();
  await until(() => !byId("secret-key-error").hidden, "bad_format inline error");
  must(byId("secret-key-error").innerText.includes("không đúng định dạng"), "bad_format copy");
  must(byId("secret-value").getAttribute("aria-invalid") === "true" && !byId("secret-form").hidden, "retry not possible");
  // Every fixed verify check has its own copy, shown inline, and keeps the form for a retry.
  const verifyCopy = { auth: "OpenAI không chấp nhận tài khoản này.", network: "Không kiểm tra được tài khoản với OpenAI",
    timeout: "Kiểm tra tài khoản quá thời gian.", unsupported: "Tài khoản này chưa dùng được với App Server",
    cli_missing: "Máy chủ chưa có công cụ Codex" };
  for (const [check, copy] of Object.entries(verifyCopy)) {
    experiment.step = "verify_" + check;
    fill(sentinelAuth);
    byId("secret-form").requestSubmit();
    cleared();
    await until(() => byId("secret-key-error").innerText.includes(copy), "verify_failed copy for " + check);
    must(byId("secret-key-error").innerText.includes("Đã giữ tài khoản cũ.") && !byId("secret-form").hidden &&
      !byId("secret-recovery-command").children.length, "verify_failed state for " + check);
    must(!byId("secret-key-error").innerText.includes("sudo"), "verify_failed offers a CLI command for " + check);
  }
  experiment.step = "write_failed";
  fill(sentinelAuth);
  byId("secret-form").requestSubmit();
  cleared();
  await until(() => !byId("secret-result").hidden && resultText().includes("Không lưu được tài khoản. Đã giữ tài khoản đang dùng."),
    "write_failed_rolled_back copy");
  must(byId("secret-result").dataset.state === "input" && !byId("secret-form").hidden, "write_failed retry not possible");

  // No `tg-triage secrets set|rollback codex-auth` exists: helper trouble never offers a command to copy.
  const noCli = () => !byId("secret-recovery-command").children.length && !document.body.innerText.includes("sudo tg-triage");
  experiment.step = "helper_down";
  fill(sentinelAuth);
  byId("secret-form").requestSubmit();
  cleared();
  await until(() => byId("secret-result").dataset.state === "helper" && !byId("secret-result").hidden, "helper_unavailable state");
  must(resultText() === "Helper chưa sẵn sàng — thử lại sau, không có lệnh CLI cho tài khoản Codex." && noCli(),
    "helper_unavailable copy or command: " + resultText());
  await closePanel();
  await openCodex();
  experiment.step = "interrupted";
  fill(sentinelAuth);
  byId("secret-form").requestSubmit();
  cleared();
  await until(() => byId("secret-result").dataset.state === "helper" && !byId("secret-result").hidden, "interrupted state");
  must(resultText().startsWith("Thao tác bị ngắt, chưa đổi gì.") && noCli(), "interrupted_no_change copy or command: " + resultText());
  await closePanel();
  await openCodex();

  // The client measures the serialized body in UTF-8 bytes: 40000 characters of "é" fit the field but not the body.
  experiment.step = "done";
  const sentBefore = experiment.posts.length;
  fill("é".repeat(40000));
  byId("secret-form").requestSubmit();
  await until(() => !byId("secret-key-error").hidden, "oversize error");
  must(byId("secret-key-error").innerText.startsWith("Nội dung quá lớn") && experiment.posts.length === sentBefore &&
    byId("secret-value").getAttribute("aria-invalid") === "true" && !byId("secret-form").hidden, "oversize body was sent");
  byId("secret-value").value = "";

  // Success: exact copy, no restart, nothing sensitive in the request beyond the pasted value.
  experiment.step = "done";
  fill(sentinelAuth);
  byId("secret-form").requestSubmit();
  cleared();
  await until(() => !byId("secret-result").hidden && byId("secret-result").dataset.state === "success", "success state");
  must(resultText() === "Đã đổi tài khoản Codex (App Server). Lưu xong, áp dụng ở kết nối kế tiếp.", "success copy: " + resultText());
  const post = experiment.posts.at(-1);
  must(post.path === "/api/secrets/codex-auth" && post.action === "set" && post.csrf === "a".repeat(64), "wrong route or csrf");
  must(post.body.value === sentinelAuth && post.body.confirm_password === sentinelPassword, "request body lost the input");
  must(post.body.restart === false && post.body.bot_ref === null && post.body.expires_at === null &&
    post.body.model_ref === null && post.body.verify === true, "request shape");
  must(byId("secret-form").hidden && !byId("secret-close").disabled && byId("secret-close").textContent === "Đóng", "terminal state");
  const account = () => [...byId("secret-codex-account").children].map(node => node.textContent);
  await until(() => account().includes("a***@example.com"), "account rows not refreshed");
  must(account().slice(0, 5).join("|") === "Tài khoản|a***@example.com|Gói|Plus|Verify lúc"
    && /\d\d\/\d\d\/2026 \d\d:\d\d/.test(account()[5]) && account().slice(6).join("|") === "Bản trước|Có",
    "account metadata rows");
  await until(() => !byId("secret-history-table").hidden, "history not refreshed");
  must(byId("secret-history-rows").innerText.includes("Đã lưu, áp dụng ở kết nối kế tiếp"), "history label");
  must(byId("secret-history-rows").innerText.includes("codex-auth"), "history key");
  await closePanel();
  must(document.activeElement === codexButton() && codexButton().textContent === "Đổi tài khoản", "focus or label after close");

  // The helper block says there is a previous account but its entry has no ref: rollback stays disabled.
  experiment.refless = true;
  await openCodex();
  must(byId("secret-rollback").disabled, "rollback enabled without a previous ref");
  await closePanel();
  experiment.refless = false;

  // A previous account now exists: rollback is enabled and calls the rollback route with the previous ref only.
  await openCodex();
  must(!byId("secret-rollback").disabled, "rollback still disabled with a previous account");
  must(account().at(-1) === "Có", "previous marker");
  byId("secret-value").value = sentinelAuth;
  byId("secret-confirm").value = "";
  const before = experiment.posts.length;
  byId("secret-rollback").click();
  await wait(100);
  must(experiment.posts.length === before, "rollback sent without the admin password");
  byId("secret-confirm").value = sentinelPassword;
  // `no_previous` after a stale panel: the account line and the panel must agree there is nothing to go back to.
  experiment.step = "no_previous";
  byId("secret-rollback").click();
  cleared();
  await until(() => resultText().includes("Chưa có bản trước để quay về."), "no_previous copy");
  await until(() => byId("secret-rollback").disabled, "rollback still enabled after no_previous");
  must(!byId("secret-previous").innerText.includes("Bản trước được thay lúc") && byId("secret-previous").hidden,
    "panel still claims a previous account: " + byId("secret-previous").innerText);
  must(account().at(-1) === "Chưa có", "account row after no_previous");
  await closePanel();
  experiment.previous = true;
  await openCodex();
  byId("secret-confirm").value = sentinelPassword;
  experiment.step = "previous_invalid";
  byId("secret-rollback").click();
  cleared();
  await until(() => !byId("secret-result").hidden && byId("secret-result").dataset.state === "input", "previous_invalid state");
  must(resultText().includes("Bản trước không còn dùng được") && !byId("secret-form").hidden, "previous_invalid copy");
  experiment.step = "previous_network";
  byId("secret-confirm").value = sentinelPassword;
  byId("secret-rollback").click();
  cleared();
  await until(() => resultText().includes("Chưa kiểm tra được bản trước"), "previous_invalid network copy");
  must(!resultText().includes("codex login"), "temporary rollback failure asks for a new login");
  experiment.step = "done";
  byId("secret-confirm").value = sentinelPassword;
  byId("secret-rollback").click();
  cleared();
  await until(() => byId("secret-result").dataset.state === "success" && !byId("secret-result").hidden, "rollback success");
  const rollback = experiment.posts.at(-1);
  must(rollback.path === "/api/secrets/codex-auth/rollback" && rollback.action === "rollback", "rollback route");
  must(rollback.body.prev_ref === "b".repeat(32) && rollback.body.restart === false && rollback.body.bot_ref === null &&
    !("value" in rollback.body), "rollback body");
  must(resultText() === "Đã quay về tài khoản Codex trước đó. Lưu xong, áp dụng ở kết nối kế tiếp.", "rollback copy: " + resultText());
  await closePanel();

  await openCodex();
  experiment.step = "recovery_required";
  fill(sentinelAuth);
  byId("secret-form").requestSubmit();
  cleared();
  await until(() => resultText().includes("Tài khoản Codex có thể đã đổi"), "Codex recovery copy");
  must(byId("secret-form").hidden && !byId("secret-recovery-command").children.length,
    "Codex recovery offers a retry or a generic command");
  await closePanel();

  // The shared panel returns to its key layout for other secrets.
  document.querySelector('[data-secret-name="gh-token"][data-secret-action="set"]').click();
  await until(() => !byId("secret-panel").hidden, "gh-token panel");
  must(byId("secret-panel-title").textContent === "Thay gh-token" && byId("secret-submit").textContent === "Lưu key", "key title");
  must(document.querySelector('label[for="secret-value"]').textContent === "Key mới" && byId("secret-value").maxLength === 4096,
    "key field not restored");
  must(!byId("secret-expiry-field").hidden && !byId("secret-verify-option").hidden && byId("secret-rollback").hidden,
    "key-only layout not restored");
  must(byId("secret-value-hint").textContent === "Dán key, không có khoảng trắng.", "key hint not restored");
  // The codex-auth row has `command: null` (no CLI fallback) and its state comes from the helper's
  // `codex` block. With the helper down the card stays honest and offers no command to copy.
  byId("secret-close").click();
  await until(() => byId("secret-panel").hidden, "gh-token panel did not close");
  experiment.helper = false;
  document.querySelector('[data-secret-name="gh-token"][data-secret-action="set"]').click();
  await until(() => byId("secret-card-codex-auth").innerText.includes("Chưa đọc được trạng thái tài khoản Codex."),
    "helper-down codex line");
  const downCard = byId("secret-card-codex-auth");
  must(downCard.innerText.includes("Đổi tài khoản cần dịch vụ ghi key chạy trên server.") &&
    !downCard.querySelector(".secret-command") && !downCard.querySelector("[data-secret-action]"),
    "helper-down codex card offers an action or a command");
  await testCodexModel();
  document.title = "CODEX_UI_PASS";
})().catch(error => { document.title = "CODEX_UI_FAIL " + error.message; });
"""


CODEX_MODEL_HTTP = r"""
const defaultModel = "gpt-6.2-sol";
const otherModel = "gpt-6.2-astra";
const previousModelRef = "e".repeat(32);
const modelStamp = "2026-12-07T08:24:00+07:00";
const modelExperiment = { enabled: false, complete: false, check: null, appServerBusy: false, posts: [], polls: 0, job: null,
  status: { transport: "app_server", default: defaultModel, allowed: [defaultModel, otherModel],
    effective: defaultModel, selected: null, selected_state: "none", previous: null, updated_at: null,
    efforts: ["low", "medium", "high"], default_effort: "low", effective_effort: "low",
    selected_effort: null, previous_effort: null } };
const fetchAccounts = window.fetch;
const originalModelTimeout = window.setTimeout.bind(window);
let refreshModelStatus;
window.setTimeout = (callback, delay, ...args) => {
  if (delay === 60000 && callback.name === "refreshSecrets") refreshModelStatus = callback;
  return originalModelTimeout(callback, delay, ...args);
};
window.fetch = async (path, options = {}) => {
  const reply = (status, data) => new Response(JSON.stringify(data), { status });
  if (modelExperiment.enabled && path === "/api/secrets") {
    const payload = await (await fetchAccounts(path, options)).json();
    payload.codex_model = modelExperiment.status;
    payload.previous["codex-model"] = { available: Boolean(modelExperiment.status.previous),
      ref: modelExperiment.status.previous ? previousModelRef : null, updated_at: modelExperiment.status.updated_at };
    payload.active_job = modelExperiment.job;
    return reply(200, payload);
  }
  if (["/api/secrets/codex-model", "/api/secrets/codex-model/rollback", "/api/secrets/codex-model/check"].includes(path)) {
    const action = path.split("/")[4] || "set";
    const body = JSON.parse(options.body);
    const post = { id: options.headers["Idempotency-Key"], csrf: options.headers["X-CSRF-Token"],
      name: "codex-model", action, path, body };
    modelExperiment.posts.push(post);
    if (action !== "check" && body.confirm_password !== sentinelPassword) return reply(401, { error: "reauth_failed" });
    if (modelExperiment.locked) return reply(429, { error: "locked", retry_after: 60 });
    if (modelExperiment.lost) throw new Error("lost request");
    if (action === "set" && modelExperiment.appServerBusy) return reply(409, { error: "code_repro_busy" });
    modelExperiment.job = { ...publicJob(post, "verifying", null, "pending"), stored: false };
    return reply(202, { job: modelExperiment.job });
  }
  if (modelExperiment.job && path === "/api/secrets/jobs/" + modelExperiment.job.id) {
    modelExperiment.polls++;
    if (!modelExperiment.complete) return reply(200, { job: modelExperiment.job });
    const post = modelExperiment.posts.at(-1);
    const status = modelExperiment.status;
    const check = modelExperiment.check;
    modelExperiment.job = null;
    const checking = post.action === "check";
    if (!check && !checking) {
      const [selection, fallback] = post.action === "rollback"
        ? [[status.previous, status.previous_effort].filter(Boolean).join(" "),
          [status.previous_fallback_model, status.previous_fallback_effort].filter(Boolean).join(" ")]
        : post.body.value.replace(/^custom\//, "").split(" | ");
      const [target, effort] = selection.split(" ");
      if (Object.hasOwn(status, "fallback_model")) {
        const [backup, backupEffort] = (fallback || "").split(" ");
        status.previous_fallback_model = status.fallback_model;
        status.previous_fallback_effort = status.fallback_effort;
        status.fallback_model = !backup || backup === "~" ? null : backup;
        status.fallback_effort = backupEffort || null;
      }
      Object.assign(status, { effective: target, selected: target, selected_state: "ok", selected_effort: effort || null,
        effective_effort: effort || status.default_effort, previous_effort: status.selected_effort,
        previous: status.effective, previous_custom: status.selected_custom === true,
        selected_custom: post.action === "rollback" ? status.previous_custom === true
          : post.body.value.startsWith("custom/"), updated_at: modelStamp });
    }
    const code = check ? "verify_failed" : checking ? "model_verified" : "saved_next_start";
    return reply(200, { job: { ...publicJob(post, "done", code, check || "verified"),
      stored: !check && !checking } });
  }
  if (path.startsWith("/api/secrets/jobs/")) return reply(404, { error: "job_not_found" });
  return fetchAccounts(path, options);
};
"""


WORKFLOW_HTTP = r"""
modelExperiment.enabled = true;
experiment.configured = true;
experiment.helper = true;
const wfAssistant = "assistant-models", wfRepro = "code-repro-models";
const wfInitial = { connection: "app_server", model: "gpt-fixture", effort: null };
const wfConnections = { app_server: { models: ["gpt-fixture", "gpt-catalog"], efforts: ["low", "medium", "high"] },
  deepseek: { models: ["deepseek-fixture"], efforts: [] }, router: { models: ["cx/catalog"], efforts: [] } };
const wfStates = Object.fromEntries([wfAssistant, wfRepro].map(name => [name, {
  pair: { primary: wfInitial, fallback: null }, ref: "3".repeat(64), connections: wfConnections, staged: false
}]));
wfStates[wfRepro] = {
  ...wfStates[wfRepro], staged: true,
  pair: { primary: { ...wfInitial, model: "staged-repro-fixture" }, fallback: null }
};
const wfLegacy = { id: "00000000-0000-4000-8000-000000000001", name: wfRepro, action: "set" };
sessionStorage.setItem("listener-admin.secret-job", wfLegacy.id);
sessionStorage.setItem("listener-admin.codex-choice-job",
  JSON.stringify({ ...wfLegacy, ref: wfStates[wfRepro].ref, digest: null }));
let wfLegacyPolls = 0;
const wfLegacyPending = { ...publicJob(wfLegacy, "verifying", null, "pending"), stored: false };
const wfPosts = [];
let wfJob;
let wfFailure = null;
let wfHoldCheck = true;
let wfPreviousRef = null;
const wfOriginalFetch = window.fetch;
window.fetch = async (path, options = {}) => {
  const reply = (status, data) => new Response(JSON.stringify(data), { status });
  if (path === "/api/secrets") {
    const payload = await (await wfOriginalFetch(path, options)).json();
    return reply(200, { ...payload, workflow_models: wfStates,
      active_job: wfLegacyFound && wfLegacyPolls < 2 ? wfLegacyPending : null,
      previous: { ...payload.previous, [wfAssistant]: { available: Boolean(wfPreviousRef), ref: wfPreviousRef } } });
  }
  if (path === "/api/secrets/jobs/" + wfLegacy.id) {
    if (!wfLegacyFound) return reply(404, { error: "job_not_found" });
    if (++wfLegacyPolls < 2) return reply(200, { job: wfLegacyPending });
    return reply(200, { job: { ...publicJob(wfLegacy, "done", "model_staged", "verified"), stored: true } });
  }
  const route = /^\/api\/secrets\/(assistant-models|assistant-limits|code-repro-models)(?:\/(check|rollback))?$/.exec(path);
  if (route) {
    const [, name, action = "set"] = route;
    const post = { name, action, id: options.headers["Idempotency-Key"], body: JSON.parse(options.body) };
    wfPosts.push(post);
    wfJob = { ...publicJob(post, "verifying", null, "pending"), stored: false };
    return reply(202, { job: wfJob });
  }
  if (wfJob && path === "/api/secrets/jobs/" + wfJob.id) {
    const post = wfPosts.at(-1);
    const checking = post.action === "check";
    if (checking && wfHoldCheck) return reply(200, { job: wfJob });
    const success = !wfFailure && !checking;
    if (success && post.action === "rollback") {
      if (post.body.prev_ref !== wfPreviousRef) throw new Error("stale rollback ref");
      Object.assign(wfStates[post.name], { pair: { primary: wfInitial, fallback: null }, ref: "5".repeat(64) });
    } else if (success) {
      Object.assign(wfStates[post.name], { pair: JSON.parse(post.body.value), ref: "4".repeat(64), staged: true });
      wfPreviousRef = "6".repeat(64);
    }
    const result = wfFailure ? "verify_failed" : checking ? "model_verified" : "model_staged";
    wfJob = null;
    const failed_probe = wfFailure ? { slot: "fallback", connection: "deepseek" } : null;
    return reply(200, { job: { ...publicJob(post, "done", result, wfFailure), stored: success, failed_probe } });
  }
  return wfOriginalFetch(path, options);
};
"""


WORKFLOW_FLOW = r"""
(async () => {
  const until = async (check, what) => {
    for (let i = 0; i < 200; i++) { const value = check(); if (value) return value; await new Promise(r => setTimeout(r, 30)); }
    throw new Error("timeout " + what);
  };
  const expect = (value, what) => { if (!value) throw new Error(what); };
PICKER
  const main = "assistant-models-primary", repro = "codex-model-primary";
  const result = name => $(name + "-result").textContent.replace("Model chính: ", ""), told = at => JSON.parse(wfPosts.at(at).body.value);
  const typeIn = (id, text, label) => {
    all(id); const search = $(id + "-pop").querySelector("input");
    search.value = text; search.dispatchEvent(new Event("input", { bubbles: true }));
    const row = rows(id).find(item => read(item) === label); expect(row, "typed id " + rows(id).map(read).join(" / ")); row.click();
  };
  try {
    await until(() => $(main) && !$(main).disabled && shown(repro).startsWith(defaultModel), "board");
    expect(document.querySelectorAll("#models-units .model-unit").length === 3 && !document.getElementById("code-repro-models-title"),
      "one row per job, and none for the staged Code Repro");
    const kept = wfLegacyFound ? "Đã chạy thử và lưu cấu hình dự kiến" : "Xem các thao tác đã lưu trong Lịch sử";
    await until(() => $("secret-resume").textContent.includes(kept), "legacy Code Repro job result");
    expect(!sessionStorage.getItem("listener-admin.secret-job") && !$(repro).disabled && wfPosts.length === 0, "legacy job blocked the board or was sent again");
    expect(shown(main) === "gpt-fixture | Codex · Mặc định", shown(main));
    expect(offered(main) === "gpt-fixture | Codex / gpt-catalog | Codex", offered(main));

    // An id typed by hand goes to the connection that can take it.
    const alias = "gpt-Exact.Custom";
    typeIn(main, alias, "Dùng ID “" + alias + "” | Codex"); shut(main);
    expect(bar() === "1 thay đổi chưa lưu", bar());
    $("assistant-models-check").click();
    await until(() => wfPosts.length === 1, "pending check");
    const stored = sessionStorage.getItem("listener-admin.codex-choice-job"), retry = JSON.parse(stored);
    expect(retry.id === wfPosts[0].id && retry.name === wfAssistant && retry.action === "check"
      && (crypto.subtle ? /^[a-f0-9]{64}$/.test(retry.digest) : retry.digest === null), "check retry metadata");
    expect(!stored.includes(alias) && !Object.hasOwn(retry, "target"), "a draft was persisted");
    expect($("models-save").hidden && bar() === "Đang chạy thử Đọc tin và viết ticket…", bar());
    wfHoldCheck = false;
    await until(() => result(wfAssistant) === "Chạy thử thành công. Chưa lưu.", "check result");
    expect(told(0).primary.connection === "app_server" && told(0).primary.model === alias && told(0).primary.effort === null
      && told(0).fallback === null && Object.keys(wfPosts[0].body).length === 2 && !Object.hasOwn(wfPosts[0].body, "confirm_password"), "check payload");
    expect(wfStates[wfAssistant].pair.primary.model === wfInitial.model, "check persisted");

    // Two jobs, one password. The first is refused by its test: it keeps its choice, the second is saved.
    pick(repro, otherModel); shut(repro);
    wfFailure = "auth";
    $("models-save").click();
    expect($("models-confirm").open && $("models-confirm-list").children.length === 2
      && $("models-confirm-list").innerText.includes("Codex · " + defaultModel + " · Mặc định (low) → Codex · " + otherModel + " · Mặc định (low)"), $("models-confirm-list").innerText);
    modelExperiment.complete = true;
    confirm(sentinelPassword);
    await until(() => bar() === "Đã lưu 1 nhóm. 1 nhóm chưa lưu được. Xem lý do ở từng nhóm.", bar());
    expect(!$("models-confirm").open && !$("models-password").value, "the password is gone with the dialog");
    expect(result(wfAssistant).includes("Model dự phòng · DeepSeek") && result(wfAssistant).includes("từ chối xác thực"), result(wfAssistant));
    expect(shown(main).startsWith(alias) && !$("models-save").hidden && !$("models-save").disabled, "the refused choice is still there to save");
    expect(modelExperiment.posts.length === 1 && modelExperiment.status.effective === otherModel, "the other job was saved");
    wfFailure = null;

    // Unsaved choices survive a refresh and a visit to another page. The key form names itself when it is in the way.
    $("secrets-refresh-btn").click(); location.hash = "#costs";
    await until(() => $("secrets-dashboard").hidden, "left"); location.hash = "#secrets/models";
    await until(() => !$("secrets-dashboard").hidden && bar() === "1 thay đổi chưa lưu", "back " + bar());
    expect(shown(main).startsWith(alias), "the draft stays");
    location.hash = "#secrets/keys";
    const key = await until(() => document.querySelector('[data-secret-name="gh-token"][data-secret-action="set"]:enabled'), "key button");
    key.click(); await until(() => bar().includes("Form thay key đang mở ở Key & Secrets"), bar());
    expect($("models-save").disabled && !$(main).disabled, "choosing goes on, saving waits");
    $("secret-close").click(); await until(() => bar() === "1 thay đổi chưa lưu", bar());

    save(sentinelPassword);
    await until(() => result(wfAssistant).includes("Assistant vẫn dùng model như trước"), "saved, but not in use yet: " + result(wfAssistant));
    expect(wfStates[wfAssistant].pair.primary.model === alias, "saved pair");

    // Going back asks first, and sends the version that was on the screen.
    pick(main, "gpt-catalog"); shut(main);
    $("assistant-models-rollback").click();
    expect($("models-confirm").open && $("models-confirm-title").textContent.startsWith("Quay về lần lưu trước"), "asks");
    $("models-confirm-cancel").click(); const before = wfPosts.length;
    expect(!$("models-confirm").open && shown(main).startsWith("gpt-catalog") && wfPosts.length === before, "cancel keeps the draft");
    $("assistant-models-rollback").click(); confirm(sentinelPassword);
    await until(() => result(wfAssistant) === "Đã quay về lựa chọn trước.", "rollback " + result(wfAssistant));
    expect(wfPosts.at(-1).action === "rollback" && wfPosts.at(-1).body.prev_ref === wfPreviousRef && !Object.hasOwn(wfPosts.at(-1).body, "value"), "rollback payload");
    expect(shown(main) === "gpt-fixture | Codex · Mặc định", shown(main));
    pick(main, "gpt-catalog"); shut(main); $("models-discard").click();
    expect(!bar() && shown(main).startsWith("gpt-fixture"), "discard");
    expect(document.documentElement.scrollWidth <= document.documentElement.clientWidth, "horizontal overflow");
    document.title = "WORKFLOW_UI_PASS";
  } catch (error) { document.title = "FAIL: " + error.message; }
})();
"""


CODEX_MODEL_FLOW = r"""
async function testCodexModel() {
  const expect = must;
PICKER
  const main = "codex-model-primary", spare = "codex-model-fallback", model = modelExperiment, status = model.status;
  const result = () => $("codex-model-result").textContent, warning = () => $("codex-model-warning").textContent;
  const sent = () => model.posts.at(-1);
  async function refresh() {
    byId("batch-view-link").click();
    await until(() => byId("secrets-dashboard").hidden, "left Secrets view");
    byId("secrets-view-link").click();
    await until(() => !byId("secrets-dashboard").hidden, "returned to Secrets view");
    await wait(60);
  }
  const type = (id, text) => { all(id); const input = $(id + "-pop").querySelector("input"); input.value = text; input.dispatchEvent(new Event("input", { bubbles: true })); return rows(id).map(read); };
  const saved = async what => { await until(() => bar() === "Đã lưu xong Tìm bước tái hiện lỗi.", what + ": " + bar() + " / " + result()); };
  model.enabled = experiment.configured = experiment.helper = true;
  await refresh();
  must(shown(main) === defaultModel + " | Codex · Mặc định (low)" && !bar() && $("codex-model-rollback").hidden, "unchanged default " + shown(main));
  must($(spare).disabled && $(spare).closest(".model-slot").innerText.includes("chưa hỗ trợ dự phòng"), "the old helper does not support a fallback");

  // The level alone is a change. Refusals keep the dialog or the choice.
  $(main).click(); slide(main, 3); shut(main);
  must(shown(main) === defaultModel + " | Codex · high" && bar() === "1 thay đổi chưa lưu", bar());
  $("models-save").click(); $("models-confirm-ok").click();
  must(!model.posts.length, "sent without a password");
  confirm("wrong");
  await until(() => $("models-confirm-error").textContent === "Sai mật khẩu Admin.", "reauth response");
  model.locked = true; confirm(sentinelPassword);
  await until(() => $("models-confirm-error").textContent.startsWith("Xác thực tạm khóa. Thử lại sau"), "lockout response");
  must($("models-confirm").open && document.activeElement === $("models-password") && !$("models-password").value, "stays open for another try");
  model.locked = false; model.appServerBusy = true; confirm(sentinelPassword);
  await until(() => result().includes("Bot đang xử lý ca Code Repro"), "active app server refusal");
  must(!$("models-confirm").open && !model.polls && shown(main).endsWith("high"), "busy refusal started a job or lost the choice");
  model.appServerBusy = false; model.lost = true; save(sentinelPassword);
  await until(() => result().includes("Chưa tìm thấy thao tác"), "lost ack");
  const lost = sent();
  model.lost = false; save(sentinelPassword);
  must(sent().id === lost.id && sent().body.value === lost.body.value, "the same change goes out under the same id");
  await until(() => model.polls > 0 && $(main).disabled && !$("models-confirm").open, "busy");
  model.check = "model_refused"; model.complete = true;
  await until(() => result().includes("Tài khoản không dùng được model hoặc mức suy luận"), "model refusal");
  must(status.effective_effort === "low" && shown(main).endsWith("high") && !$("models-save").hidden, "failure changed the pair or lost the choice");
  model.check = null; pick(main, otherModel); shut(main); save(sentinelPassword);
  must(sent().id !== lost.id && sent().body.value === otherModel + " high" && sent().csrf === "a".repeat(64), "another change has its own id");
  await saved("saved pair");
  must(result().includes("Đã lưu " + otherModel + " · high") && shown(main) === otherModel + " | Codex · high", result());

  status.previous_effort = "medium"; await refresh();
  $("codex-model-rollback").click();
  must($("models-confirm-list").innerText.includes(defaultModel + " · medium"), "rollback names what comes back");
  confirm(sentinelPassword);
  must(sent().action === "rollback" && sent().body.prev_ref === previousModelRef && !Object.hasOwn(sent().body, "value"), "rollback payload");
  await until(() => shown(main) === defaultModel + " | Codex · medium", "rollback pair");

  // A saved choice the server no longer takes is named, and any choice repairs it.
  Object.assign(status, { selected_state: "not_allowed", selected: "retired-model", selected_effort: null, previous: "retired-model", previous_effort: null, effective_effort: "low" });
  await refresh();
  must(warning().includes("đang dùng mặc định " + defaultModel) && $("codex-model-rollback").hidden && !bar(), "model removed from allowlist " + warning());
  pick(main, defaultModel); shut(main); save(sentinelPassword); await saved("repaired");
  must(!warning() && sent().body.value === defaultModel, "repair " + sent().body.value);

  // Ids typed by hand.
  must(!type(main, "model.preview").length, "an old helper takes no typed id"); shut(main);
  Object.assign(status, { custom_supported: true, previous_custom: false }); await refresh();
  must(!type(main, "invalid/id").length, "invalid id"); shut(main);
  must(type(main, "model.preview ").join() === "Dùng ID “model.preview” | Codex", rows(main).map(read).join());
  must(document.documentElement.scrollWidth <= document.documentElement.clientWidth, "open model menu overflow");
  const input = $(main + "-pop").querySelector("input");
  input.setSelectionRange(3, 6, "backward"); await refreshModelStatus();
  must(input.selectionStart === 3 && input.selectionEnd === 6 && !$(main + "-pop").hidden, "a status refresh moved the caret or closed the menu");
  rows(main)[0].click(); slide(main, 2); shut(main);
  must(shown(main) === "model.preview | Codex · medium", shown(main));
  await refreshModelStatus(); must(shown(main) === "model.preview | Codex · medium" && bar() === "1 thay đổi chưa lưu", "refresh lost a typed id");
  $("codex-model-check").click();
  await until(() => result().includes("model.preview · medium") && result().includes("Chưa lưu"), "custom success");
  must(sent().action === "check" && sent().body.value === "custom/model.preview medium" && !Object.hasOwn(sent().body, "confirm_password"), "check payload");
  await until(() => !$("models-save").hidden, "check over"); save(sentinelPassword); await saved("save custom");
  await refresh(); must(shown(main) === "model.preview | Codex · medium" && !bar(), "a saved typed id is not missing: " + shown(main));
  type(main, "x".repeat(128)); must(document.documentElement.scrollWidth <= document.documentElement.clientWidth, "long id overflow"); shut(main);

  // The fallback.
  Object.assign(status, { allowed: [defaultModel, otherModel], fallback_model: null, previous_fallback_model: null }); await refresh();
  must(!$(spare).disabled && shown(spare) === "Không có dự phòng", "fallback");
  type(spare, "model.preview"); rows(spare)[0].click(); shut(spare);
  must($("models-save").disabled && bar().includes("dự phòng phải khác model chính"), "a duplicate fallback may not be saved");
  pick(spare, otherModel); slide(spare, 3); shut(spare); save(sentinelPassword); await saved("fallback save");
  must(sent().body.value === "custom/model.preview medium | " + otherModel + " high" && shown(spare) === otherModel + " | Codex · high", sent().body.value);
  pick(spare, "Không có dự phòng"); save(sentinelPassword);
  await until(() => status.fallback_model === null, "clear fallback");
  must(sent().body.value === "custom/model.preview medium | ~", "clear fallback explicitly");
  await saved("cleared");

  status.transport = "router"; await refresh();
  must($(main).disabled && $("codex-model-check").disabled && warning().includes("Bot đang dùng router"), "router");
  model.enabled = false; experiment.helper = false; await refresh();
  must($(main).disabled && warning(), "helper unavailable");
  must(document.documentElement.scrollWidth <= document.documentElement.clientWidth, "horizontal overflow");
}
"""


# Code Repro round in "Thinking & công cụ": step 0 is the host's own read (link=listener), then model and tool steps.
CODE_REPRO_HTTP = r"""
const base = 1796644800;
const stamp = base + 40;
const summary = (id, phase, state) => ({
  run_id: id, latest_run_id: id, created_at: base, updated_at: stamp, phase, mode: "live", chat_id: -100123,
  chat_label: "Nexora Support", provider: "codex", model: "gpt-6.1-sol", model_calls: 2, latency_ms: 21500,
  final_state: state, decision_rule: null, template: null, ticket_ref: "", error_class: null, fallback_reason: null,
  attempt_no: 1, message_count: 1, image_count: 0, tool_calls: 3, ticket_url: null, in_progress: false,
  round_count: 1, decided_by: phase === "code_repro" ? "Code" : "Trợ lý"
});
const detailFor = (id, phase, state, steps) => ({
  run: { ...summary(id, phase, state), tokens_in: 30894, tokens_out: 410, reasoning_tokens: null, cache_hit_tokens: null,
    finish_reason: "stop", retry_at: null, circuit_state: null, batch_fingerprint: null, topic_id: null,
    id_space: "topic_ref", message_refs: [3], proposal: null, outcomes: null },
  inputs: [], steps
});
const modelStep = (seq, at, extra) => ({ kind: "model", seq, started_at: at, link: "router", model: "gpt-6.1-sol",
  latency_ms: 6600, timeout_s: 55, finish_reason: "tool_calls", prompt_tokens: 30894, completion_tokens: 210,
  reasoning_tokens: null, reasoning_text: null, content_text: null, error_class: null, schema_error_kind: null,
  tool_calls: [], ...extra });
const toolStep = (seq, at, tool, args, error, result) => ({ kind: "tool", seq, started_at: at, tool, args,
  result, result_bytes: 212, latency_ms: 40, error });
const repro = detailFor(7, "code_repro", "CODE_REPRO", [
  modelStep(0, base + 1, { link: "listener", model: "Bước 1 · Listener", latency_ms: 800, timeout_s: null,
    finish_reason: null, prompt_tokens: null, completion_tokens: null,
    tool_calls: [{ id: "seed-1", name: "find_modules", arguments: '{"platform":"both","query_chars":13}' }] }),
  toolStep(1, base + 2, "find_modules", { query_chars: 13, platform: "both" }, null,
    { phase: "listener", modules: ["fe_webapp/pos-gift-card"] }),
  modelStep(1, base + 3, { tool_calls: [
    { id: "call_1", name: "list_dir", arguments: '{"cursor":null,"path":"src/pages","target":"fe_webapp"}' },
    { id: "call_2", name: "search_code",
      arguments: '{"query":"Gift card balance [email đã ẩn] [số đã ẩn]","query_chars":45,"target":"be"}' }
  ] }),
  toolStep(2, base + 10, "list_dir", { target: "fe_webapp", path: "src/pages", cursor: null }, "bad_args:null_value",
    { phase: "model", error: "bad_args", detail: "null_value", hint: "Bỏ tham số cursor nếu không dùng." }),
  modelStep(2, base + 11, { finish_reason: "stop", prompt_tokens: 31100, completion_tokens: 200,
    content_text: "{\"outcome\":\"need_info\"}" })
]);
repro.run.effort = "high";
const other = detailFor(8, "assistant_decide", "READY", [modelStep(1, base + 3, {})]);

class FakeSource {
  static CLOSED = 2;
  constructor() { this.readyState = 1; }
  addEventListener() {}
  close() { this.readyState = 2; }
}
window.EventSource = FakeSource;
window.fetch = async path => {
  const reply = (status, data) => new Response(JSON.stringify(data), { status });
  if (path === "/api/me") return reply(200, {});
  if (path.startsWith("/api/runs?")) return reply(200, { runs: [summary(8, "assistant_decide", "READY"),
    summary(7, "code_repro", "CODE_REPRO")], next_before: null });
  if (path === "/api/runs/7") return reply(200, repro);
  if (path === "/api/runs/8") return reply(200, other);
  return reply(503, { error: "unavailable" });
};
"""

CODE_REPRO_FLOW = r"""
function must(ok, why) { if (!ok) throw new Error(why); }
const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
async function until(expect, why) {
  for (let index = 0; index < 150; index++) {
    if (expect()) return;
    await wait(30);
  }
  throw new Error(why);
}
const steps = () => [...document.querySelectorAll("#run-steps .step")];
const text = node => node.textContent.replace(/\s+/g, " ").trim();

(async () => {
  const viewport = Number(new URLSearchParams(location.search).get("viewport"));
  await until(() => steps().length === 5, "steps not rendered: " + steps().length);
  const [seed, seedTool, ask, bad, last] = steps();
  must(seed.classList.contains("think") && text(seed.querySelector(".kind")) === "Listener", "step 0 not labelled Listener");
  must(text(seed).split("Bước 1").length === 2 && text(seed).includes("0,8 s"), "listener metadata");
  must(!/token|giới hạn|suy luận/.test(text(seed.querySelector(".sub"))), "listener step shows token or time limit");
  const seedRequest = [...seed.querySelectorAll("details")].find(node => text(node.firstChild).startsWith("Yêu cầu gọi công cụ"));
  must(seedRequest, "listener calls hidden");
  const seedArgs = JSON.parse(JSON.parse(seedRequest.querySelector("pre").textContent)[0].arguments);
  must(seedArgs.query_chars === 13 && !("query" in seedArgs), "module lookup should only show query length");
  must(seedTool.classList.contains("tool") && text(seedTool.querySelector(".lbl")) === "find_modules", "listener tool step");
  must(text(ask.querySelector(".kind")) === "Thinking" && text(ask.querySelector(".lbl")) === "Lần gọi 1", "model step label");
  must(text(ask.querySelector(".sub")).includes("30.894 → 210 token") && text(ask.querySelector(".sub")).includes("giới hạn 55 s"),
    "model step lost token or limit");
  must(text(ask.querySelector(".sub")).includes("Mức suy luận high"), "trace effort missing");
  const request = [...ask.querySelectorAll("details")].find(node => text(node.firstChild).startsWith("Yêu cầu gọi công cụ"));
  must(request, "tool request missing");
  request.querySelector("summary").click();
  const requestText = request.querySelector("pre").textContent;
  const [listCall, searchCall] = JSON.parse(requestText);
  must(listCall.name === "list_dir" && JSON.parse(listCall.arguments).cursor === null, "list_dir request");
  must(request.open && searchCall.name === "search_code" &&
    requestText.includes("Gift card balance [email đã ẩn] [số đã ẩn]") &&
    JSON.parse(searchCall.arguments).query_chars === 45, "scrubbed search query missing");
  must(text(bad.querySelector(".lbl")) === "list_dir" && text(bad.querySelector(".sub")).includes("bad_args:null_value"),
    "tool error code:detail missing");
  must(bad.querySelector("pre").textContent.includes('"path": "src/pages"'), "tool args missing");
  must(text(last.querySelector(".lbl")) === "Lần gọi 2", "last model label");

  must(text(document.querySelector("#run-badge .badge")) === "CODE_REPRO"
    && document.querySelector("#run-badge .badge").classList.contains("CHAT"), "badge");
  must(text(document.querySelector("#run-decision")).includes("Tái hiện trên code (chỉ đọc)"), "action label");
  const heading = document.querySelector("#run-decision").closest("article").querySelector("h3");
  must(text(heading) === "4Kết luận Code Repro", "decision heading: " + text(heading));
  const proposal = text(document.querySelector("#run-proposal"));
  must(proposal.includes("Lần gọi cuối 2") && !proposal.includes("Lần gọi cuối 0"), "proposal context: " + proposal);
  must(proposal.includes("Đầu ra thô của lần gọi 2"), "final output not offered: " + proposal);
  must(document.documentElement.scrollWidth <= viewport, "horizontal overflow at " + viewport);

  location.hash = "#run-8";
  await until(() => text(document.querySelector("#run-title")).includes("8") && steps().length === 1, "legacy run not shown");
  const legacy = document.querySelector("#run-decision").closest("article").querySelector("h3");
  must(text(legacy) === "4Code quyết định", "other phases lost their heading: " + text(legacy));
  must(text(steps()[0].querySelector(".kind")) === "Thinking", "non-listener step relabelled");
  location.hash = "#run-7";
  await until(() => steps().length === 5, "back to code repro run");
  document.title = "CODE_REPRO_UI_PASS";
})().catch(error => { document.title = "CODE_REPRO_UI_FAIL " + error.message; });
"""



# One run that went through two links: App Server, then DeepSeek; a row with no provider; a hostile provider text.
PROVIDER_HTTP = r"""
const base = 1796644800;
const summary = { run_id: 9, latest_run_id: 9, created_at: base, updated_at: base + 40, phase: "assistant_decide",
  mode: "live", chat_id: -100123, chat_label: "Nexora Support", provider: "deepseek", model: "deepseek-chat",
  model_calls: 4, latency_ms: 9000, final_state: "READY", decision_rule: null, template: null, ticket_ref: "",
  error_class: null, fallback_reason: "transient", attempt_no: 1, message_count: 1, image_count: 0, tool_calls: 0,
  ticket_url: null, in_progress: false, round_count: 1, decided_by: "Trợ lý" };
const step = (seq, provider, model, extra) => ({ kind: "model", seq, started_at: base + seq, link: "x", provider, model,
  latency_ms: 1200, timeout_s: 60, finish_reason: "stop", prompt_tokens: 10, completion_tokens: 2,
  reasoning_tokens: null, reasoning_text: null, content_text: null, error_class: null, schema_error_kind: null,
  tool_calls: null, ...extra });
const detail = { run: { ...summary, tokens_in: 40, tokens_out: 8, reasoning_tokens: null, cache_hit_tokens: null,
    finish_reason: "stop", retry_at: null, circuit_state: null, batch_fingerprint: null, topic_id: null,
    id_space: "message", message_refs: [1], proposal: null, outcomes: null },
  inputs: [], steps: [
    step(1, "app_server", "gpt-x", { error_class: "transient" }),
    step(2, "deepseek", "deepseek-chat", {}),
    step(3, null, "old-model", {}),
    step(4, "<img src=x onerror=window.__pwn=1>", "m4", {}),
    step(5, undefined, undefined, {}) ] };
class FakeSource {
  static CLOSED = 2;
  constructor() { this.readyState = 1; }
  addEventListener() {}
  close() { this.readyState = 2; }
}
window.EventSource = FakeSource;
window.fetch = async path => {
  const reply = (status, data) => new Response(JSON.stringify(data), { status });
  if (path === "/api/me") return reply(200, {});
  if (path.startsWith("/api/runs?")) return reply(200, { runs: [summary], next_before: null });
  if (path === "/api/runs/9") return reply(200, detail);
  return reply(503, { error: "unavailable" });
};
"""

PROVIDER_FLOW = r"""
function must(ok, why) { if (!ok) throw new Error(why); }
const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
async function until(expect, why) {
  for (let index = 0; index < 150; index++) {
    if (expect()) return;
    await wait(30);
  }
  throw new Error(why);
}
const steps = () => [...document.querySelectorAll("#run-steps .step")];
const sub = node => node.querySelector(".sub").textContent.replace(/\s+/g, " ").trim();

(async () => {
  const viewport = Number(new URLSearchParams(location.search).get("viewport"));
  await until(() => steps().length === 5, "steps not rendered: " + steps().length);
  const [first, second, third, fourth, fifth] = steps();
  must(sub(first).startsWith("app_server · gpt-x · "), "provider not before the model: " + sub(first));
  must(sub(first).includes("transient"), "existing fields lost: " + sub(first));
  must(sub(second).startsWith("deepseek · deepseek-chat · "), "second link: " + sub(second));
  must(sub(third).startsWith("old-model · "), "a row without provider must show the model alone: " + sub(third));
  must(!/null|undefined/.test(sub(third) + sub(fifth)), "missing fields leaked: " + sub(third) + " | " + sub(fifth));
  must(sub(fifth).startsWith("Chưa ghi tên model"), "no provider, no model: " + sub(fifth));
  must(sub(fourth).startsWith("<img src=x onerror=window.__pwn=1> · m4"), "provider text must stay text: " + sub(fourth));
  must(!document.querySelector("#run-steps img") && window.__pwn === undefined, "provider text was interpreted as markup");
  must(document.documentElement.scrollWidth <= viewport, "horizontal overflow at " + viewport);
  document.title = "PROVIDER_UI_PASS";
})().catch(error => { document.title = "PROVIDER_UI_FAIL " + error.message; });
"""


V2_SHELL_FLOW = r"""
const byId = id => document.getElementById(id);
function must(ok, why) { if (!ok) throw new Error(why); }
const wait = ms => new Promise(resolve => setTimeout(resolve, ms));
async function until(expect, why) {
  for (let index = 0; index < 150; index++) {
    if (expect()) return;
    await wait(30);
  }
  throw new Error(why);
}

(async () => {
  const viewport = Number(new URLSearchParams(location.search).get("viewport"));
  await until(() => document.querySelector('[data-secret-action="set"]'), "v2 initial render");
  // Light default -> toggle to Dark -> back to Light
  must((document.documentElement.dataset.theme || "light") === "light", "default theme must be light");
  const toggle = byId("theme-toggle"), icons = () => ["theme-sun", "theme-moon"]
    .filter(id => getComputedStyle(byId(id)).display !== "none").join();
  must(toggle.closest(".app-topbar") && toggle.getClientRects().length, "theme button not visible in the top bar");
  must(innerWidth - toggle.getBoundingClientRect().right < 40, "theme button not at the right edge");
  must(icons() === "theme-sun" && toggle.title === "Chuyển sang giao diện tối", "light icon: " + icons());
  toggle.click();
  must(document.documentElement.dataset.theme === "dark", "theme toggle did not switch to dark");
  must(icons() === "theme-moon" && toggle.getAttribute("aria-label") === "Chuyển sang giao diện sáng", "dark icon: " + icons());
  toggle.click();
  must(document.documentElement.dataset.theme === "light", "theme toggle did not switch back to light");
  // The bot's state is short in the sidebar; the process number is in the hint and on the page of the keys.
  must(/^Bot (đang|chưa)/.test(byId("sidebar-bot-state").textContent) && !byId("sidebar-bot-state").textContent.includes("PID"),
    "sidebar bot state: " + byId("sidebar-bot-state").textContent);

  // Resource sub-view routing (#secrets/keys, #secrets/history, #secrets/models, #secrets)
  for (const [linkId, expectedTab] of [
    ["res-keys-link", "keys"],
    ["res-history-link", "history"],
    ["res-models-link", "models"],
    ["secrets-view-link", "all"]
  ]) {
    byId(linkId).click();
    await until(() => byId("secrets-dashboard").dataset.resourceTab === expectedTab, "tab not switched to " + expectedTab);
    must(document.documentElement.scrollWidth <= viewport, "horizontal overflow on " + expectedTab + " at " + viewport);
  }

  // Responsive sidebar toggle (drawer on < 1200, collapse on >= 1200)
  byId("sidebar-toggle").click();
  if (viewport < 1200) {
    must(document.body.classList.contains("sidebar-open"), "narrow drawer did not open");
    byId("sidebar-backdrop").click();
    must(!document.body.classList.contains("sidebar-open"), "narrow drawer did not close on backdrop");
  } else {
    must(document.body.classList.contains("sidebar-collapsed"), "desktop sidebar did not collapse");
    byId("sidebar-toggle").click();
    must(!document.body.classList.contains("sidebar-collapsed"), "desktop sidebar did not expand");
  }

  // Mobile 390px: Refresh button stays on same top row as page title
  if (viewport <= 480) {
    const t = byId("secrets-title").getBoundingClientRect();
    const r = byId("secrets-refresh-btn").getBoundingClientRect();
    must(Math.abs(t.top - r.top) < 16 && r.left >= t.right - 2, "refresh button not aligned with title row on phone");
  }

  must(document.documentElement.scrollWidth <= viewport, "final horizontal overflow at " + viewport);
  document.title = "V2_SHELL_PASS";
})().catch(error => { document.title = "V2_SHELL_FAIL " + error.message; });
"""


if __name__ == "__main__":
    unittest.main()
