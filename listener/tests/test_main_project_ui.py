"""Offline Chromium flow for the two independent main-project forms."""
import os
import unittest

from tests import test_admin_static as ui

HTTP = ui.CODEX_HTTP + ui.STAGES_HTTP + r"""
const mainFetch = window.fetch;
window.confirm = () => true;
const slug = "personalprojectjob/telegram-agent", moved = "dev-team/telegram-agent";
const original = {groups:[-1], titles:{"-1":"Hỗ trợ sản phẩm"}, decide:[-1], repo:slug, id:1411467012, public:false};
const target = { ...original, groups:[-1,-4], titles:{ ...original.titles, "-4":"Báo lỗi ứng dụng" }};
Object.assign(stageList, { legacy_repo:slug, legacy_titles:{ ...original.titles, "-9":"Điều phối" }, legacy_ops_chat_id:-9,
  main:{ revision:null, can_decide:true, rollback:true }});
let asked = [], written = [], phase = 0;
window.fetch = async (path, options = {}) => {
  const reply = (value, status=200) => new Response(JSON.stringify(value), {status});
  if (path === "/api/projects") return reply({complete:true,projects:[
    {project_id:"legacy",project_name:"telegram-agent",repo:slug,stages:["gd1","gd2"]}]});
  if (path === "/api/secrets/projects/scan") return reply({groups:[
    {id:-1,title:original.titles[-1]}, {id:-4,title:target.titles[-4]}, {id:-2,title:"Microbig-DEV"}, {id:-9,title:"Ops"}]});
  if (path === "/api/secrets/projects/main-preview") {
    const body=JSON.parse(options.body);
    asked.push(body);
    if (body.repo==="other/project") return reply({different:true,checked:{repo:body.repo,public:true,id:7},current_id:original.id});
    if (body.groups && !body.groups.includes(-1)) return reply({blockers:[{kind:"Hồ sơ",ref:"case-8",chat:-1}]});
    return reply({kind:body.kind, before:original, after:body.kind==="repo"?{...original,repo:moved,public:true}:target,
      ref:"b".repeat(32), blockers:[]});
  }
  if (path === "/api/secrets/projects/main-save") {
    const body=JSON.parse(options.body);
    written.push({...body,csrf:options.headers["X-CSRF-Token"]});
    if (window.lostConfirmation) throw new TypeError("network");
    return reply({job:publicJob({...body,name:"main-project.json",action:"set"},"queued")},202);
  }
  if (path.startsWith("/api/secrets/jobs/")) {
    const job={...written.at(-1),name:"main-project.json",action:"set"};
    if (!phase++) return reply({job:publicJob(job,"health")});
    return reply({job:publicJob(job,"done","ok_restarted")});
  }
  return mainFetch(path,options);
};
"""

OPEN = r"""
    const panel = () => $("project-details-legacy");
    const button = text => [...panel().querySelectorAll("button")].find(b => b.textContent===text && b.getClientRects().length);
    await until(() => panel()?.parentElement.querySelector(".project-toggle"),"panel");
    panel().parentElement.querySelector(".project-toggle").click();
    await until(()=>button("Đổi nhóm Telegram"),"main controls");
"""
GROUPS = r"""
    button("Đổi nhóm Telegram").click();
    const check = id => panel().querySelector('.main-groups input[value="'+id+'"]');
    await until(()=>check(-4),"scan");
    expect(check(-2).disabled && !check(-9) && check(-1).checked, "reserved groups");
    check(-4).click();
    const grant = panel().querySelector(".main-choice input");
    expect(!grant.checked && grant.getClientRects().length, "lower right");
    panel().querySelector(".main-groups").scrollIntoView({block:"center"});
"""
PREVIEW = r"""
    button("Xem thay đổi").click();
    await until(()=>$("main-confirm").open,"confirm");
    expect(asked[0].groups.length===2 && !asked[0].decide.length && !("repo" in asked[0]),"group-only payload");
    expect($("main-changes").textContent.includes("không được quyết định") && $("main-public").hidden,"preview");
"""
REPO = r"""
    button("Đổi kho GitHub").click();
    const repo = panel().querySelector("input[placeholder='owner/repo']");
    repo.value=moved;
    button("Kiểm tra").click();
    await until(()=>$("main-confirm").open,"public");
    expect($("main-accept").required && !$("main-accept").checked && !("groups" in asked.at(-1)),"repo only");
"""
SAVE = r"""
    $("main-password").value="offline";
    $("main-submit").click();
    expect(!written.length,"no public consent");
    $("main-accept").click();
    $("main-submit").click();
    await until(()=>written.length,"save");
    await until(()=>phase && $("project-status").textContent.includes("đọc các nhóm"),"health");
    expect(written.length===1 && written[0].public && written[0].csrf==="a".repeat(64)
      && written[0].confirm_password==="offline" && !$("main-password").value, "guarded save");
    await until(()=>$("project-status").textContent.includes("đọc được"),"done");
"""
CHECK = r"""
    expect(!written.length,"no premature save");
    if ($("main-confirm").open) expect($("main-confirm").scrollWidth <= $("main-confirm").clientWidth, "dialog width");
"""


@unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"), "requires the offline Chromium runner")
class MainPage(unittest.TestCase):
    read = ui.AdminStaticTests.read
    headless_title = ui.AdminStaticTests.headless_title
    assert_settings_flow = ui.AdminStaticTests.assert_settings_flow

    def test_preview_cancel_and_public_consent(self):
        self.assert_settings_flow(HTTP, OPEN + GROUPS + PREVIEW + CHECK + r"""
            $("main-cancel").click();
            await until(()=>!$("main-confirm").open, "cancel");
        """ + REPO + SAVE, "secrets/projects")

    def test_undo_uses_a_new_preview_and_no_unsaved_fields(self):
        self.assert_settings_flow(HTTP, OPEN + r"""
            button("Quay về lựa chọn trước").click();
            await until(()=>$("main-confirm").open, "undo");
            const undo = asked.at(-1);
            expect(undo.kind==="rollback" && !("repo" in undo) && !("groups" in undo), "independent undo");
            expect($("main-password").required && !$("main-password").value && !written.length, "guarded undo");
        """, "secrets/projects")

    def test_lost_ack_polls_job_without_resubmitting(self):
        self.assert_settings_flow(HTTP + "window.lostConfirmation = true;", OPEN + REPO + SAVE, "secrets/projects")

    def test_removal_lists_open_work(self):
        self.assert_settings_flow(HTTP, OPEN + GROUPS + r"""
            check(-1).click();
            button("Xem thay đổi").click();
            await until(()=>panel().innerText.includes("case-8"),"work");
            const list = panel().querySelector(".main-work");
            expect(list.innerText.includes("Hỗ trợ sản phẩm (-1)") && list.innerText.includes("hoàn tất"), "reason");
            expect(!$("main-confirm").open && !written.length, "blocked");
            check(-1).click();
            expect(!panel().querySelector(".main-work"), "old blockers cleared");
        """, "secrets/projects")

    def test_different_id_never_has_a_save_button(self):
        self.assert_settings_flow(HTTP, OPEN + r"""
            button("Đổi kho GitHub").click();
            panel().querySelector("input[placeholder='owner/repo']").value="other/project";
            button("Kiểm tra").click();
            await until(()=>$("project-status").textContent.includes("trùng số ticket"),"different id");
            expect(!$("main-confirm").open && !written.length,"no unsafe switch");
        """, "secrets/projects")
