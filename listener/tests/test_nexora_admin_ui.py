"""Chromium exercises the shipped board against the two independent Admin feeds."""
import os
import unittest

from tests import test_admin_static as ui

HTTP = ui.TICKET_HTTP + r"""
const previous = window.fetch, nx = { ...mainProject, repo:"vlink-group/vlink-nexora", owner_decisions:true,
  stages:["gd1","gd2","gd3"], release_repos:{be:"vlink-group/vlink-nexora",fe:"vlink-group/vlink-nexora-fe"},
  release_sites:{staging:"https://staging-web.nexoratouch.com",master:"https://nexoratouch.com"} };
const nxReport = (n, title, state, more={}) => gd1(n, title, state, 1, {...mainProject, csrf_token:rev, can_cancel:true, ...more});
const nxReports = [nxReport(47, "Giữ bộ lọc sau khi tải lại", "awaiting-approval", { actions:["approve","reject"],
  bases:{fe:"d".repeat(40)}, chat_id:-1001, models:{analysis:{model:"gpt-5.4",effort:"high"},
  execution:{model:"gpt-5.4",effort:"high"}}, plan:{...report.plan, questions:[], summary:"Bộ lọc trở về mặc định.",
  findings:[{repo:"fe",path:"src/view.ts",observation:"Chưa đọc lại lựa chọn."}], proposed:["Khôi phục lựa chọn."], checks:["Tải lại trang."]} }),
  ...[69,70].map(n=>nxReport(n, n===69?"Lọc lịch theo ngày":"In lại hóa đơn", "waiting-gd2", {line:{stage:"gd2",running:false}}))];
const pr = (repo,target,state,extra={}) => {
  const pr = target==="master"?43:42;
  return {repo,target,state,pr,url:"https://github.com/"+nx.release_repos[repo]+"/pull/"+pr, head_sha:"a".repeat(40),
    base_sha:"b".repeat(40),tree_sha:"c".repeat(40),actions:state==="merge_wait"?["approve_external"]:[],can_merge:false,
    reason:state==="merge_wait"?"Chưa có quyền gộp bằng Listener.":"",carried:repo==="be"?12:9,
    ...(state==="verified"?{merge_sha:"d".repeat(40),run_id:490,attempt:1,
       proofs:{run:{id:490,attempt:1},build_job:{id:91},deploy_job:{id:92},served:repo==="be"?"rollout":"page_time"}}:{}), ...extra};
};
const release = (number,title,state,prs,extra={}) => ({...mainProject,number,title,state,prs,revision:4,
  actions:prs.flatMap(cell=>cell.actions),gates:{github_write:true,merge_staging:false,merge_master:false,telegram_send:false},
  live:{},updated_at:now-180, ...extra});
const passed = {verdict:"fixed",release_id:"e".repeat(64),note:"Đã giữ đúng lựa chọn."};
const nxTickets = [release(47,nxReports[0].title,"tracking",[],{actions:["execute"]}),
  release(72,"Giữ lựa chọn khi tải lại", "merge_wait",[pr("fe","staging","merge_wait"), pr("fe","master","draft")]),
  release(73,"Cập nhật giờ hẹn trên lịch", "merge_wait",["be","fe"].flatMap(repo=>[pr(repo,"staging","verified"),
    pr(repo,"master",repo==="be"?"merge_wait":"draft")]),{live:{staging:passed}}),
  release(74,"Chọn chi nhánh khi đặt lịch","external_wait",[pr("be","staging","external_wait"),pr("be","master","draft")]),
  release(75,"Hiển thị giá sau giảm","deploy_wait",[pr("fe","staging","deploy_wait",{merge_sha:"d".repeat(40)}),pr("fe","master","draft")]),
  release(76,"Đồng bộ số chỗ còn lại","deploy_unverified",[pr("be","staging","verified"),pr("be","master","draft")],
    {live:{staging:{...passed,verdict:"still",note:"Số chỗ vẫn chưa đổi."}}}),
  release(77,"Ghi nhớ bộ lọc ngày","replied",[pr("fe","staging","verified"),pr("fe","master","verified")],
    {live:{staging:passed,master:passed},receipt:{status:"sent",message_id:860},reply:{text:"Lỗi đã được sửa."}})];
for(const t of nxTickets.slice(1)){
  const repos=[...new Set(t.prs.map(cell=>cell.repo))];
  const parts=repos.map(r=>[r,r==="fe"?"src/calendar.ts":"Api/Calendar.cs"]);
  const patch=(r,path)=>({changed:[path],patch:"--- a/"+path+"\n+++ b/"+path+"\n@@ -4 +4 @@\n-return initial;\n+return selected;",
    checks:[{name:r==="be"?"build":"typecheck",ok:true,seconds:10}]});
  nxReports.push(nxReport(t.number,t.title,"review-ready",{chat_id:-1001,
    issue_url:"https://github.com/"+nx.repo+"/issues/"+t.number,
    plan:{summary:t.title,proposed:["Giữ đúng dữ liệu khi tải lại."],checks:["Mở lại và đối chiếu."],questions:[],
      findings:parts.map(([repo,path])=>({repo,path,observation:"Đang lấy giá trị mặc định."}))},
    progress:["gd2","gd3"],agent:{cause:"Giá trị mặc định ghi đè lựa chọn.",change:"Đã đọc lại lựa chọn.",steps:[],images:[],checks:[]},
    bases:Object.fromEntries(repos.map(r=>[r,"b".repeat(40)])),patches:Object.fromEntries(parts.map(([r,p])=>[r,patch(r,p)]))}));
}
const nxGates={github_write:true,telegram_send:false}, nxPolicy={enabled:true,stopped:false,revision:3,auto_send:false};
let nxOrder=[], waitReport=false, finishRead, nxError=false;
window.fetch=async(path,opt={})=>{
  const json=(data,status=200)=>new Response(JSON.stringify(data),{status});
  const url=new URL(path,"http://test"), base=url.pathname, n=Number(base.split("/").at(-1));
  if(path==="/api/projects")return json({complete:true,projects:[nx,{...shop,stages:nx.stages,owner_decisions:true}]});
  if(opt.method==="POST" && JSON.parse(opt.body||"{}").project==="legacy"){
    const body=JSON.parse(opt.body);posted.push([base,body]);
    if(base.endsWith("/order")){nxOrder=body.order;return json({order:nxOrder})}
    return json({accepted:true},202);
  }
  if(url.searchParams.get("project")!=="legacy")return previous(path,opt);
  traffic.push(path);
  if(base==="/api/agent-reports")return nxError?json({},503):json({...mainProject,items:nxReports,order:nxOrder,csrf_token:rev});
  if(base==="/api/delivery")return json({...mainProject,configured:true,stale:false,csrf_token:rev,overview:{tickets:nxTickets,
    policy:nxPolicy,heartbeat_at:now,gates:nxGates,
    actions:["set_policy","emergency_stop"]}});
  if(base==="/api/delivery/history")return json({rows:[{ticket:73,action:"approve_external",at:now-120,actor:"Admin"}]});
  if(base.endsWith("/progress")){
    const number=Number(base.split("/").at(-2));
    const data={status:"done",trace_steps:[],provider:"codex",model:"gpt-6.3-astra",stage:"done",updated_at:now-150};
    return json({...mainProject,number,state:"review-ready",gd2:{...data,status:"published"},
      gd3:{...data,intent:"fix",verdict:"Đã kiểm trên bản sao riêng."}});
  }
  if(waitReport && base.endsWith("/agent-reports/47"))await new Promise(r=>{finishRead=r});
  const item=(base.startsWith("/api/delivery/")?nxTickets:nxReports).find(t=>t.number===n);
  return item?json(item):json({},404);
};
"""


PROJECTS = ui.CODEX_HTTP + ui.STAGES_HTTP + r"""
const projectFetch = window.fetch, micro = "1498903305";
Object.assign(stageList, {legacy_titles: {"-1":"Nexora-DEV", "-9":"Ops chung"}, legacy_ops_chat_id:-9});
stageList.projects[0].id = Number(micro);
stageProjects = { legacy:{gd2:true,gd3:true}, [micro]:{gd2:true,gd3:true} };
const catalog = [
  {project_id:"legacy",project_name:"Nexora",stages:["gd1","gd2","gd3"],owner_decisions:true,release_repos:{fe:"own/nexora-fe"}},
  {project_id:micro,project_name:"Microbig",stages:["gd1","gd2","gd3"],owner_decisions:true},
  {project_id:"8",project_name:"Dự án mới",stages:["gd1"],owner_decisions:false}
];
const states = {
  legacy:{tickets:[{project_id:"legacy",number:47,title:"Lưu bộ lọc",state:"live_hold",reason:"Cần kiểm tra bộ lọc"}],
    policy:{enabled:true,stopped:false},gates:{telegram_send:false}},
  [micro]:{tickets:[{number:47,title:"Sửa lịch hẹn",state:"merge_queued"}],alerts:[{ticket:47,kind:"slow_run"}],
    policy:{enabled:true,stopped:false,ops_alert:true,auto_merge:true,auto_send:false}}
};
let readMode = "ok";
window.fetch = async (path, options) => {
  const json = (data, status=200) => new Response(JSON.stringify(data), {status});
  if (path === "/api/projects") return json({complete:true,projects:catalog});
  if (path === "/api/gd2/progress?board=1") return json({main:"Nexora",report_project:Number(micro),projects:catalog,items:[]});
  const url = new URL(path,"http://test"), id = url.searchParams.get("project") || micro;
  if (url.pathname === "/api/agent-reports") return json({project_id:id,items:[]});
  if (url.pathname === "/api/delivery") {
    if (id === micro && readMode === "failed") return json({},503);
    return json({configured:true,project_id:id,stale:id === micro && readMode === "old",
      overview:id === micro && readMode === "missing" ? null : states[id]});
  }
  return projectFetch(path, options);
};
"""


@unittest.skipUnless(os.environ.get("TG_TRIAGE_TEST_HEADLESS"), "offline Chromium")
class Board(unittest.TestCase):
    read = ui.AdminStaticTests.read
    headless_title = ui.AdminStaticTests.headless_title

    def check(self, steps, width=1440):
        flow = ui.TICKET_FLOW.replace("CHECK_TICKET", steps).replace(
            'expect(!posted.length, "read-only flow sent a command");', 'expect(posted.every(([,b])=>b.project==="legacy"),"cross-project command");')
        self.assertEqual(self.headless_title(width, HTTP, flow, "agent-reports"), "TICKET_PASS")

    def test_project_keys_and_late_detail(self):
        self.check(r"""
        await until(()=>card("legacy-47")?.textContent.includes("Giữ bộ lọc"),"own report");
        expect(!/Cảnh báo Admin|Chế độ cho ticket mới|Giao hàng ·/.test($("delivery-view").textContent),"board panels");
        expect(card("1498903305-47").textContent.includes("Chốt hình"),"other report");
        waitReport=true;card("legacy-47").click();await until(()=>finishRead,"request");
        pick("1498903305");go("1498903305/47");finishRead();
        await until(()=>$("delivery-card").textContent.includes("Chốt hình"),"late response");
        expect(!$("agent-body").textContent.includes("Giữ bộ lọc"),"mixed detail");
        """)

    def test_overlap_requires_the_project_repo_and_path_and_warns_on_staged_approval(self):
        for width in (390, 1641):
            with self.subTest(width=width):
                self.check(r"""
                await until(()=>card("legacy-47"),"reports");
                const files = (repo, source="patch") => ({source,paths:[{repo,path:"src/calendar/view.ts"}]});
                const set = (n, value) => { nxReports.find(t=>t.number===n).files=value; };
                set(47,files("fe","plan")); set(72,files("fe")); set(73,files("be")); set(77,files("fe"));
                review.files=files("fe","plan");
                refresh();
                await until(()=>find('[data-key="board-impact"]'),"impact");
                expect(find('[data-key="board-impact"]').textContent==="Có ảnh hưởng (2)","only two");
                expect(card("legacy-47").parentElement.textContent.includes("Trùng 1 tệp với #72")
                  && !card("legacy-73").parentElement.textContent.includes("Trùng")
                  && !card("1498903305-64").parentElement.textContent.includes("Trùng"),"scoped");
                pick("legacy"); await until(()=>!card("1498903305-64"),"staged only");
                expect(!/Cảnh báo Admin|Chế độ cho ticket mới|Giao hàng ·/.test($("delivery-view").textContent),"no staged mode on the board");
                card("legacy-72").click();await until(()=>find('#ticket-decision [data-key="approve_external-staging-fe"]'),"approval");
                const pair=find(".ticket-impact .impact-row");
                expect(pair.textContent.includes("FE · src/calendar/view.ts") && pair.querySelector("a").hash==="#agent-reports/legacy/47","repo and ticket");
                find('#ticket-decision [data-key="approve_external-staging-fe"]').click();
                expect($("delivery-confirm").querySelector(".impact").textContent.includes("Nên hoàn tất #72 trước."),"advisory");
                $("delivery-ok").click();await until(()=>posted.length,"approval");
                expect(posted.length===1 && posted[0][1].action==="approve_external" && posted[0][1].payload.repo==="fe","same command");
                """,width)

    def test_first_locations_are_tentative_and_each_stronger_source_replaces_them(self):
        mock = HTTP + r"""
const file = (source, path) => ({source,paths:[{repo:"fe",path}]});
const reportFor = n => nxReports.find(t=>t.number===n);
const view = "src/calendar/view.ts", day = "src/events/day.ts";
reportFor(47).files=file("plan",view);
reportFor(69).files=file("repro",view);
reportFor(72).files=file("patch",day);
"""
        flow = ui.TICKET_FLOW.replace("CHECK_TICKET", r"""
        const item = n => card("legacy-"+n)?.parentElement;
        const link = () => find(".board-links g path");
        const area = () => find(".ticket-impact .impact");
        await until(()=>link(),"tentative");
        expect(link().dataset.source==="repro" && getComputedStyle(link()).strokeDasharray!=="none","dashed");
        expect(item(47).textContent.includes("Có thể trùng 1 tệp với #69") &&
          item(69).textContent.includes("Có thể trùng 1 tệp với #47") && !item(70).querySelector(".board-impact"),"possible peer");
        find('[data-key="more-legacy-47"]').click();
        find('.board-menu[open] [data-operation="approve"]').click();
        await until(()=>$("delivery-confirm").open,"review");
        const warning=find("#delivery-confirm .impact");
        expect(warning?.textContent.includes("Có thể trùng tệp") && warning.textContent.includes("Dự kiến")
          && !warning.textContent.includes("Trùng tệp") && !$("delivery-ok").disabled,"tentative warning");
        $("delivery-cancel").click(); await until(()=>!$("delivery-confirm").open,"closed");
        card("legacy-69").click();
        await until(()=>area()?.textContent.includes("Dự kiến"),"tentative detail");
        go("legacy/70"); await until(()=>area()?.textContent.includes("Chưa xác định. Có sau khi GĐ2 phân tích xong."),"no early data");
        go("1498903305/69"); await until(()=>area()?.textContent.includes("Chưa xác định. Có sau khi GĐ2 phân tích xong.")
          && find('#agent-list [aria-current="true"]')?.dataset.key==="1498903305-69","Microbig before analysis");
        reportFor(69).files=file("plan",day); reportFor(69).state="awaiting-approval"; reportFor(69).line=null;
        go("legacy/69"); await until(()=>area()?.textContent.includes("Theo đề xuất"),"proposal");
        expect(area().textContent.includes("#72") && !area().textContent.includes("#47") && !area().textContent.includes(view),"old guess removed");
        $("agent-back").click(); await until(()=>link()?.dataset.source==="plan","solid plan");
        expect(getComputedStyle(link()).strokeDasharray==="none" && !item(47).querySelector(".board-impact"),"no stale match");
        reportFor(69).files=file("patch",day); refresh();
        await until(()=>link()?.dataset.source==="patch","solid patch");
        expect(getComputedStyle(link()).strokeDasharray==="none" && item(72).textContent.includes("Trùng 1 tệp với #69"),"confirmed files");
        card("legacy-69").click(); await until(()=>area()?.textContent.includes("Theo bản vá"),"patch detail");
""")
        self.assertEqual(self.headless_title(1641, mock, flow, "agent-reports", 893, frames=True), "TICKET_PASS")

    def test_selection_locks_to_one_project_until_empty(self):
        self.check(r"""
        await until(()=>card("legacy-69") && card("1498903305-69"),"both queues");
        const nxCard=()=>card("legacy-69"), other=()=>card("1498903305-69");
        find('[data-key="board-select"]').click();
        expect(!nxCard().disabled && !other().disabled,"both projects available");
        nxCard().click();
        expect(other().disabled && !card("legacy-70").disabled,"only Nexora available");
        other().click();
        expect(nxCard().getAttribute("aria-pressed")==="true" && !other().matches('[aria-pressed="true"]'),"mixed selection");
        nxCard().click();
        expect(!other().disabled && !find('[data-key="board-actions"]'),"empty selection");
        other().click();
        expect(nxCard().disabled && other().getAttribute("aria-pressed")==="true","only Microbig available");
        expect(!posted.length,"selection wrote a command");
        """, 390)

    def test_nexora_group_commands_use_their_own_feed(self):
        self.check(r"""
        await until(()=>card("legacy-73"),"release cards");
        for(const t of nxTickets.slice(1,3)) t.actions.push("recheck");
        const headers=[], fetchBefore=window.fetch;
        window.fetch=(path,opt={})=>{
          if(opt.method==="POST") headers.push(opt.headers["X-CSRF-Token"]);
          return fetchBefore(path,opt);
        };
        refresh();
        await until(()=>find('[data-key="more-legacy-73"]')?.nextElementSibling.textContent.includes("Thử lại"),"Nexora actions");
        find('[data-key="board-select"]').click();
        card("legacy-72").click();card("legacy-73").click();
        find('[data-key="board-actions"]').click();
        const menu=find(".board-menu[open]");
        expect(!menu.querySelector('[data-operation="review_release"],[data-operation="merge"],[data-operation="approve_external"]'),"individual PR only");
        menu.querySelector('[data-operation="recheck"]').click();
        const dialog=$("delivery-confirm");
        await until(()=>dialog.open,"group preview");
        expect(dialog.querySelectorAll(".board-review").length===2 && $("delivery-confirm-title").textContent==="Thử lại · 2 thẻ","group wording");
        expect([72,73].every(n=>traffic.includes("/api/delivery/tickets/"+n+"?project=legacy")) && !posted.length,"project previews");
        $("delivery-ok").click();
        await until(()=>posted.length===2 && !dialog.open,"group sent");
        expect(posted.every(([path,b],i)=>path==="/api/delivery/commands" && b.action==="recheck" &&
          b.ticket===72+i && b.project==="legacy" && b.revision===4 && headers[i]===rev),"wrong command or token");
        expect(card("legacy-72").textContent.includes("Đang ghi lệnh") &&
          !card("1498903305-72").textContent.includes("Đang ghi lệnh"),"pending crossed projects");
        """)

    def test_nexora_ticket_has_one_current_step_and_decision_across_tabs(self):
        for width in (390, 1366):
            with self.subTest(width=width):
                self.check(r"""
        (await until(()=>card("legacy-73"),"ticket")).click();
        await until(()=>$("ticket-state")?.textContent==="Chờ duyệt gộp PR","master");
        for(const tab of ["ticket","pr","reply"]){
          $("delivery-tab-"+tab).click();
          const title=find("#delivery-card h2"),bar=find("#ticket-steps .gd2-stepper");
          expect(title.getAttribute("aria-describedby")==="ticket-state" && title.nextElementSibling.href===nxReports.find(r=>r.number===73).issue_url,"header");
          expect(!find("#delivery-card .delivery-tag") && find("#delivery-card p").textContent==="Nexora","quiet project");
          expect(bar.children.length===7 && bar.dataset.current==="5" && bar.querySelectorAll(".filled").length===4,"PR phase");
          expect($("ticket-decision").querySelectorAll(".delivery-primary").length===1 && !find(".ticket-content .delivery-primary"),"one primary");
          expect(find('details[data-key="technical"]').textContent.includes("master @"),"technical context");
          bar.querySelector("[aria-current]").click();
          expect(document.activeElement===$("ticket-decision"),"owner step");
        }
        """, width)

    def test_nexora_group_reviews_each_draft_even_when_the_board_omits_messages(self):
        self.check(r"""
        await until(()=>card("legacy-77"),"board");
        nxGates.telegram_send=true;
        const details=new Map(), before=window.fetch;
        for(const n of [76,77]){
          const t=nxTickets.find(row=>row.number===n);
          Object.assign(t,{state:"reply_wait",actions:["approve_send"],live:{staging:passed,master:passed},
            prs:[pr("fe","staging","verified"),pr("fe","master","verified")],receipt:null,reply:undefined,title:"Phản hồi "+n});
          t.gates.telegram_send=true;
          details.set("/api/delivery/tickets/"+n+"?project=legacy",{...t,
            source:{chat_id:-1001,message_id:1000+n,source_sha:rev},
            reply:{draft_revision:n,text:"Đã sửa lỗi "+n,draft_sha:rev,source_sha:rev}});
        }
        window.fetch=async(path,opt)=>details.has(path)?new Response(JSON.stringify(details.get(path))):before(path,opt);
        refresh();await until(()=>card("legacy-77").textContent.includes("Phản hồi 77"),"new summaries");
        find('[data-key="board-select"]').click();
        card("legacy-76").click();card("legacy-77").click();
        find('[data-key="board-actions"]').click();
        find('.board-menu[open] [data-operation="approve_send"]').click();
        const dialog=$("delivery-confirm");
        await until(()=>dialog.open,"draft review");
        expect([76,77].every(n=>dialog.textContent.includes("Đã sửa lỗi "+n)) && !posted.length,"preview each reply");
        $("delivery-ok").click();
        await until(()=>!dialog.open || $("delivery-confirm-error").textContent,"reply result");
        expect(posted.length===2 && posted.every(([,b],i)=>b.action==="approve_send" &&
          b.ticket===76+i && b.payload.draft_revision===b.ticket),"draft binding "+$("delivery-confirm-error").textContent);
        """)

    def test_nexora_group_order_and_undo_leave_microbig_alone(self):
        self.check(r"""
        await until(()=>card("legacy-69"),"queues");
        nxReports.push(nxReport(71,"Giữ ngày đã chọn","waiting-gd2",{line:{stage:"gd2",running:false}}));
        nxOrder=[71,69,70];refresh();
        const line=id=>[...card(id+"-69").closest(".board-line").querySelectorAll(".board-card b")].map(b=>b.textContent).join();
        await until(()=>card("legacy-71") && line("legacy")==="#71,#69,#70","Nexora line");
        const other=line("1498903305");
        find('[data-key="board-select"]').click();
        card("legacy-70").click();card("legacy-71").click();
        find('[data-key="board-actions"]').click();
        find('.board-menu[open] [data-operation="first"]').click();
        const undo=await until(()=>find('[data-key="board-undo"]'),"saved");
        expect(line("legacy")==="#71,#70,#69" && line("1498903305")===other,"queue order");
        expect(posted.length===1 && posted[0][0]==="/api/agent-reports/order" &&
          posted[0][1].seen.join()==="71,69,70" && posted[0][1].order.join()==="71,70,69","one ordered block");
        undo.click();
        await until(()=>posted.length===2 && line("legacy")==="#71,#69,#70","restored");
        expect(posted[1][1].seen.join()==="71,70,69" && posted[1][1].order.join()==="71,69,70" &&
          line("1498903305")===other,"undo changed another queue");
        """)

    def test_drag_order_and_confirm_have_a_project(self):
        prefix = ui.DRAG_FLOW.split("    expect(line()")[0].replace("card-1498903305-", "card-legacy-").replace("card(64)", "card(47)")
        flow = prefix + r"""
        await lift(47);drop(middle(target("confirm")));await until(()=>dialog.open,"approval");
        expect(dialog.textContent.includes("src/view.ts") && dialog.textContent.includes("staging"),"scope");
        $("delivery-ok").click();await until(()=>posted.length,"decision");
        expect(posted[0][1].project==="legacy" && posted[0][1].delivery===true,"wrong project");
        await until(()=>!dialog.open,"saved");dialog.dispatchEvent(new Event("close"));
        const menu=document.querySelector('[data-key="more-legacy-70"]');menu.click();
        const up=[...menu.nextElementSibling.children].find(b=>b.textContent==="Lên một bậc");
        up.focus();up.click();await until(()=>posted.length===2,"keyboard order");
        expect(posted[1][1].project==="legacy" && posted[1][1].order.join()==="70,69","wrong queue");
        document.title="OK";
        }catch(e){document.title="FAIL "+e.message}
        })();
        """
        for width in (390,1440):
            with self.subTest(width=width):
                self.assertEqual(self.headless_title(width,HTTP,flow,"agent-reports"),"OK")

    def test_release_actions_have_one_destination_and_session_only(self):
        for width in (390,1440):
            with self.subTest(width=width):
                self.check(r"""
                await until(()=>card("legacy-73"),"both repos");card("legacy-73").click();
                await until(()=>find(".release-panel"),"release panel");
                expect(document.querySelectorAll(".release-cell").length===4,"one cell per PR");
                expect(find(".release-panel").textContent.includes("PR không chạy CI"),"CI");
                find('#ticket-decision [data-key^="approve_external-"], #ticket-decision [data-key^="merge-"]').click();
                expect(!visible($("delivery-confirm-password")) && $("delivery-confirm").textContent.includes("khách hàng"),"live site warning");
                $("delivery-ok").click();
                await until(()=>posted.length,"approval");
                const body=posted[0][1], p=body.payload;
                expect(!("confirm_password" in body) && body.project==="legacy" && body.action==="approve_external" && p.repo==="be"
                  && p.target==="master" && p.pr===43 && p.staging_release_id===passed.release_id,"binding");
                """,width)

    def test_staging_and_missing_facts(self):
        self.check(r"""
        await until(()=>card("legacy-72"),"one repo");card("legacy-72").click();
        const panel=await until(()=>find(".release-panel"),"staging");
        expect(panel.textContent.includes("Mang theo 9 thay đổi đã có trên master"),"carry");
        $("ticket-decision").querySelector(".delivery-primary").click();
        expect(!visible($("delivery-confirm-password")) && $("delivery-confirm").textContent.includes("Mang theo 9"),"confirm");
        $("delivery-cancel").click();
        go("legacy/75");await until(()=>find(".release-panel")?.textContent.includes("Chưa thấy lần dựng"),"missing run");
        expect(!find('#ticket-decision [data-key^="approve_external-"], #ticket-decision [data-key^="merge-"]'),"missing facts");
        go("legacy/76");await until(()=>find(".release-panel")?.textContent.includes("Số chỗ vẫn chưa đổi."),"failed live");
        go("legacy/77");await until(()=>$("ticket-reply")?.textContent.includes("860"),"receipt");
        expect(!posted.length,"unexpected write");
        """)

    def test_team_merge_before_the_approval_is_confirmed_not_offered(self):
        self.check(r"""
        await until(()=>card("legacy-72"),"one repo");
        const t=nxTickets[1], c=t.prs[0];
        t.state=c.state="merge_unknown";c.actions=t.actions=["approve_external"];c.reason="Nhóm đã gộp khi chưa duyệt, cần bạn xác nhận";
        refresh();await until(()=>card("legacy-72").textContent.includes("cần bạn xác nhận"),"board");
        card("legacy-72").click();
        const ok=await until(()=>find('#ticket-decision [data-key^="approve_external-"], #ticket-decision [data-key^="merge-"]'),"confirm merge");
        expect(ok.textContent==="Xác nhận lần gộp này" && !find(".release-panel").textContent.includes("Cho nhóm gộp"),"label");
        ok.click();c.base_sha="9".repeat(40);
        $("delivery-ok").click();await until(()=>posted.length,"sent");
        expect(posted[0][1].action==="approve_external" && posted[0][1].payload.repo==="fe","binding");
        """)

    def test_owner_checks_the_site_when_the_agent_cannot(self):
        for width in (390, 1440):
            with self.subTest(width=width):
                self.check(r"""
                await until(()=>card("legacy-77"),"master check");
                const t=nxTickets.at(-1);
                Object.assign(t,{state:"live_hold",receipt:null,reason:"Agent không tự kiểm được",actions:["recheck","confirm_live"]});
                t.live={staging:passed,master:{...passed,verdict:"unsure",note:"Hết phiên đăng nhập."}};
                refresh();await until(()=>card("legacy-77").textContent.includes("Tự xác nhận"),"needs the Owner");
                card("legacy-77").click();
                const ok=await until(()=>find('[data-key="action-confirm_live"]'),"confirm");
                expect(document.querySelectorAll('[data-key="action-confirm_live"]').length===1,"one button");
                expect(find('[data-key="action-recheck"]').textContent==="Thử lại","retry");
                ok.click();
                const text=$("delivery-confirm").textContent;
                expect(text.includes("Hết phiên đăng nhập.") && text.includes("Mở lại và đối chiếu."),"what to check");
                expect($("delivery-confirm").querySelector("a").href==="https://nexoratouch.com/","site");
                expect(!visible($("delivery-confirm-password")) && $("delivery-confirm").textContent.includes("khách hàng"),"live site warning");
                $("delivery-ok").click();
                await until(()=>posted.length,"sent");
                const p=posted[0][1].payload;
                expect(!("confirm_password" in posted[0][1]) && posted[0][1].action==="confirm_live" && p.env==="master" && p.release_id===passed.release_id,"binding");
                """, width)

    def test_stopped_ticket_with_pull_requests_is_handed_over_again(self):
        self.check(r"""
        await until(()=>card("legacy-72"),"one repo");
        Object.assign(nxTickets[1],{state:"tracking",reason:"Đã dừng, cần giao lại",actions:["execute","stop_ticket"],permitted:false,
          report:{revision:"9".repeat(64),decision:rev}});
        const item=nxReports.find(r=>r.number===72);item.approved_revision=rev;item.agent.reproduced=false;
        refresh();await until(()=>card("legacy-72").textContent.includes("cần giao lại"),"board");
        card("legacy-72").click();
        const again=await until(()=>find('[data-key="action-execute"]'),"hand over");
        expect(again.textContent==="Giao lại việc" && !again.disabled,"label");
        await until(()=>$("agent-body").textContent.includes("Chưa tái hiện được tại máy"),"not reproduced");
        again.click();await until(()=>$("delivery-confirm").open,"dialog");
        $("delivery-ok").click();await until(()=>posted.length,"sent");
        expect(posted[0][1].action==="execute" && posted[0][1].payload.report_revision===rev,"binding");
        """)

    def test_ticket_paused_before_the_agent_took_it_can_go_on(self):
        self.check(r"""
        await until(()=>card("legacy-47"),"own report");
        const agent=nxReports[0],ticket=nxTickets[0];
        Object.assign(agent,{state:"queued",actions:[],approved_revision:rev});
        Object.assign(ticket,{paused:true,permitted:false,actions:["resume_ticket"]});refresh();
        await until(()=>find('[data-key="more-legacy-47"]')?.nextElementSibling.querySelector('[data-operation="resume_ticket"]'),"resume on the board");
        expect(!find('[data-key="more-legacy-47"]').nextElementSibling.querySelector('[data-operation="execute"]'),"paused work handed over");
        card("legacy-47").click();
        await until(()=>$("ticket-decision")?.querySelector('[data-key="action-resume_ticket"]'),"resume in the ticket");
        expect($("agent-body").textContent.includes("Đã tạm dừng") && !$("ticket-decision")?.querySelector('[data-key="action-execute"]'),"paused panel");
        """)

    def test_failed_repair_offers_another_analysis(self):
        self.check(r"""
        await until(()=>card("legacy-47"),"own report");
        const agent=nxReports[0],ticket=nxTickets[0];
        Object.assign(agent,{state:"execution-failed",actions:["refresh"],answerable:true});
        Object.assign(ticket,{permitted:false,actions:["stop_ticket"]});refresh();
        await until(()=>find('[data-key="more-legacy-47"]')?.nextElementSibling.querySelector('[data-operation="refresh"]'),"refresh on the board");
        expect(find('[data-key="more-legacy-47"]').nextElementSibling.querySelector('[data-operation="answer"]'),"answer on the board");
        """)

    def test_incomplete_proofs_bad_links_and_receipts_close_the_step(self):
        self.check(r"""
        await until(()=>card("legacy-72"),"one repo");
        nxTickets[1].prs[0].url="https://github.com/"+nx.release_repos.be+"/pull/42";
        card("legacy-72").click();
        const panel=await until(()=>find(".release-panel"),"bad url");
        expect(!panel.querySelector(".release-cell .delivery-primary") && !panel.querySelector(".release-cell").querySelector("a"),"wrong repo");
        nxTickets[2].prs[0].proofs={};go("legacy/73");
        await until(()=>find(".release-panel")?.textContent.includes("Thiếu bằng chứng"),"missing evidence");
        expect(!find(".release-cell").textContent.includes("Đã chạy đúng bản"),"green without proof");
        expect(!find('#ticket-decision [data-key^="approve_external-"], #ticket-decision [data-key^="merge-"]'),"merge with missing build");
        nxTickets.at(-1).receipt.status="unknown";go("legacy/77");
        await until(()=>$("agent-body").textContent.includes("Thiếu biên nhận"),"missing receipt");
        expect(!$("agent-body").textContent.includes("Đã trả lời"),"no receipt");
        expect(!posted.length,"unexpected write");
        """)

    def test_ticket_loads_both_progress_and_each_repository_patch(self):
        self.check(r"""
        await until(()=>card("legacy-73"),"both");card("legacy-73").click();
        await until(()=>$("agent-body").textContent.includes("Đã kiểm trên bản sao riêng."),"load progress");
        expect(traffic.includes("/api/agent-reports/73/progress?project=legacy"),"project progress");
        expect(!$("agent-body").textContent.includes("PR & CI"),"no CI on PR");
        const links=[...$("agent-body").querySelectorAll("a")].map(node=>node.getAttribute("href"));
        for(const repo of ["be","fe"])expect(links.includes("/api/agent-reports/73/changes.patch?project=legacy&repo="+repo),"patch "+repo);
        """,390)

    def test_draft_and_send_bind_to_the_selected_ticket(self):
        setup = r"""
        await until(()=>card("legacy-77"),"replied");
        const t=nxTickets.at(-1);
        t.receipt=null;t.actions=["edit_draft","approve_send"];t.state="reply_wait";
        nxGates.telegram_send=t.gates.telegram_send=true;refresh();t.reply={revision:2,draft_revision:2,text:"Đã sửa bộ lọc.",draft_sha:rev,source_sha:rev};
        t.source={chat_id:-1001,message_id:855,source_sha:rev};
        card("legacy-77").click();await until(()=>find(".release-panel"),"reply panel");
        """
        self.check(setup + r"""
        find('[data-key="action-edit_draft"]').click();
        const field=await until(()=>$("delivery-field-draft"),"draft");
        expect(field.value===t.reply.text,"wrong draft");
        field.value="Đã giữ bộ lọc.";$("delivery-ok").click();await until(()=>posted.length,"save");
        const body=posted[0][1];
        expect(body.ticket===77 && body.payload.draft_revision===2 && body.payload.text===field.value,"wrong edit");
        """)
        self.check(setup + r"""
        find('[data-key="action-approve_send"]').click();
        await until(()=>$("delivery-confirm").textContent.includes("855"),"destination");
        $("delivery-ok").click();await until(()=>posted.length,"reply");
        const body=posted[0][1];
        expect(body.ticket===77 && body.payload.draft_revision===2 && body.payload.source_sha===rev,"wrong reply");
        """,390)

    def test_no_send_without_release_or_open_gate(self):
        self.check(r"""
        await until(()=>card("legacy-77"),"replied");
        const t=nxTickets.at(-1);
        t.receipt=null;t.actions=["approve_send"];t.state="reply_wait";t.live.master.verdict="unsure";
        card("legacy-77").click();await until(()=>find(".release-panel"),"panel");
        expect(!find('[data-key="action-approve_send"]:enabled'),"unverified reply");
        expect(!posted.length,"unexpected write");
        """)

    def test_retry_opens_the_same_approved_scope_before_any_execute(self):
        self.check(r"""
        await until(()=>card("legacy-47"),"proposal");
        const item=nxReports[0], ticket=nxTickets[0];
        Object.assign(ticket,{report:{revision:rev},permitted:false});
        Object.assign(item,{actions:[],state:"queued",approved_revision:rev});
        refresh();await until(()=>card("legacy-47")?.textContent.includes("Chưa giao việc"),"approval waiting");
        card("legacy-47").click();
        const retry=await until(()=>find('[data-key="action-execute"]'),"retry action");
        expect(!posted.length,"automatic retry");
        retry.click();await until(()=>$("delivery-confirm").open,"reconfirm");
        const text=$("delivery-confirm").textContent;
        expect(text.includes("src/view.ts") && text.includes("staging") && text.includes("master"),"unseen scope");
        $("delivery-ok").click();await until(()=>posted.length,"approved retry");
        expect(posted[0][1].action==="execute" && posted[0][1].payload.report_revision===rev,"wrong binding");
        """,390)

    def test_cancel_waits_for_github_and_only_the_worker_can_confirm_it(self):
        self.check(r"""
        await until(()=>card("legacy-47"),"proposal");
        const item=nxReports[0], ticket=nxTickets[0];
        Object.assign(item,{state:"cancelling",actions:[],can_cancel:false});
        Object.assign(ticket,{state:"hold",actions:[],reason:"Cần nhóm đóng phiếu"});
        refresh();await until(()=>card("legacy-47")?.textContent.includes("Đang hủy"),"request only");
        card("legacy-47").click();
        await until(()=>$("agent-body").textContent.includes("Cần nhóm đóng phiếu"),"manual close");
        expect(!$("agent-body").textContent.includes("Đã hủy"),"too early");
        ticket.state="cancelled";ticket.reason="Đã hủy";refresh();
        await until(()=>$("ticket-state")?.textContent==="Đã hủy","confirmed");
        ticket.reason="Đã hủy xử lý. PR BE #5 đã gộp, nhóm cần xử lý.";refresh();
        await until(()=>$("agent-body").textContent.includes("PR BE #5 đã gộp"),"merged before the cancel");
        expect(!posted.length,"unexpected write");
        """)

    def test_switch_from_a_ticket_stays_with_the_same_project(self):
        self.check(r"""
        await until(()=>card("legacy-72"),"one repo");
        nxPolicy.enabled=false;
        card("legacy-72").click();await until(()=>find(".release-panel"),"ticket");
        $("delivery-tab-config").click();
        await until(()=>traffic.includes("/api/delivery/history?project=legacy"),"scoped history");
        const input=find('[data-key="switch-enabled"]');
        expect(input && !input.checked && !input.disabled,"switch closed");
        expect(!find('[data-key="switch-auto_merge"], [data-key="switch-ops_alert"]'),"unavailable options");
        expect($("delivery-view").textContent.includes("Nexora") && $("delivery-view").textContent.includes("Cho nhóm gộp"),"history");
        input.click();
        expect(visible($("delivery-confirm-password")) && $("delivery-confirm").textContent.includes("Nexora"),"new password");
        $("delivery-confirm-password").value="right";$("delivery-ok").click();
        await until(()=>posted.length,"policy");
        expect(posted[0][1].action==="set_policy" && posted[0][1].payload.value===true,"wrong policy");
        """)

    def test_emergency_stop_is_addressed_to_the_selected_project(self):
        self.check(r"""
        await until(()=>card("legacy-74"),"board");pick("legacy");
        await until(()=>$("board-project").value==="legacy" && visible($("delivery-stop")),"stop");
        $("delivery-stop").click();
        expect($("delivery-confirm").textContent.includes("Nexora") && !visible($("delivery-confirm-password")),"scope");
        $("delivery-ok").click();await until(()=>posted.length,"emergency stop");
        expect(posted[0][1].action==="emergency_stop" && posted[0][1].ticket===null,"wrong scope");
        """,390)

    def test_project_details_focus_drafts_and_field_alignment(self):
        ui.AdminStaticTests.assert_settings_flow(self, PROJECTS, r"""
        const panel = id => $("project-details-" + id);
        const button = id => panel(id).parentElement.querySelector(".project-toggle");
        const alert = id => panel(id).parentElement.querySelector(".project-alerts");
        await until(() => panel(micro) && alert(micro).textContent === "1 cảnh báo", "warning");
        for (const id of ["legacy", micro, "8"]) {
          expect(panel(id).hidden && button(id).textContent === "Chi tiết" &&
            button(id).getAttribute("aria-controls") === panel(id).id, "closed " + id);
        }
        const tag = alert(micro).firstElementChild, status = alert(micro).previousElementSibling;
        const a = tag.getBoundingClientRect(), b = status.getBoundingClientRect();
        expect(a.top === b.top && a.height === b.height && getComputedStyle(tag).fontSize === getComputedStyle(status).fontSize
          && alert(micro).offsetHeight >= 44, "matching badges and tap target");
        button("legacy").click();
        expect(document.activeElement.textContent === "Chi tiết Nexora" && !panel("legacy").querySelector("form,input")
          && panel("legacy").innerText.includes("cùng một kho GitHub"), "main project");
        expect(panel("legacy").innerText.includes("Nexora-DEV (-1)") && panel("legacy").innerText.includes("Ops chung (-9)"), "main groups");
        panel("legacy").querySelector("button").click();
        expect(document.activeElement === button("legacy") && panel("legacy").hidden, "return focus");
        alert(micro).click();
        expect(document.activeElement.textContent === "Cảnh báo Admin" && button(micro).ariaExpanded === "true", "warning focus");
        const rect = id => $(id).getBoundingClientRect();
        for (const [field, action] of [["project-password","project-save"],["project-password","project-cancel"],
          ["project-credential","project-check"]]) {
          const a = rect(field), b = rect(action);
          expect(a.height === 44 && b.height === 44 && (innerWidth < 768
            ? a.left === b.left && a.right === b.right && b.top >= a.bottom
            : a.top === b.top && a.bottom === b.bottom), action + " alignment");
        }
        $("project-name").value = "Đang sửa";
        $("project-name").dispatchEvent(new Event("input",{bubbles:true}));
        const before = panel(micro);
        $("secrets-refresh-btn").click();
        await until(() => panel(micro) !== before, "refresh");
        let asked = 0;
        window.confirm = () => ++asked === 2;
        button("8").click();
        expect(asked === 1 && !panel(micro).hidden && $("project-name").value === "Đang sửa", "keep draft");
        button("8").click();
        expect(asked === 2 && panel(micro).hidden && !panel("8").hidden && panel("8").innerText.includes("Xem bản nháp"), "discard");
        location.hash = "#secrets/projects/legacy/warnings";
        await until(() => panel("legacy").contains(document.activeElement) && document.activeElement.textContent === "Cảnh báo Admin", "warning link");
        """, "secrets/projects")

    def test_alerts_and_modes_stay_with_their_project_even_when_a_read_fails(self):
        ui.AdminStaticTests.assert_settings_flow(self, PROJECTS, r"""
        const row = id => document.querySelector('.project-stages[data-project="'+id+'"]')?.parentNode;
        const panel = id => row(id)?.querySelector(".project-delivery");
        const text = id => panel(id)?.textContent || "";
        const refresh = () => $("project-refresh").click();
        await until(() => $("stage-legacy-gd3") && text(micro).includes("Cảnh báo Admin") && text("legacy").includes("Gộp PR"),"settings");
        for (const id of ["legacy",micro]) {
          expect(text(id).includes("Chế độ cho ticket mới") && panel(id).querySelector("a").hash === "#agent-reports/"+id+"/47", "project link "+id);
          expect(!/Đang bật|Đang tắt/.test(text(id)) && !panel(id).querySelector("input"), "one stage switch");
        }
        expect(!panel("8") && row("8").textContent.includes("GĐ3 · Chưa có cho dự án này") && !$("stage-8-gd3"), "no delivery");
        expect(text(micro).includes("Sửa lịch hẹn") && text(micro).includes("35 phút") && text(micro).includes("nhóm Ops")
          && text(micro).includes("Merge") && text(micro).includes("Phản hồi") && text(micro).includes("Xếp hàng tự làm1 ticket")
          && !text(micro).includes("Lưu bộ lọc"), text(micro));
        expect(text("legacy").includes("Lưu bộ lọc") && text("legacy").includes("Chưa mở quyền gửi Telegram")
          && !/Sửa lịch hẹn|nhóm Ops|35 phút/.test(text("legacy")), text("legacy"));
        states[micro].alerts = []; states[micro].policy.ops_alert = false; refresh();
        await until(()=>text(micro).includes("Không có cảnh báo."),"empty");
        expect(!text(micro).includes("nhóm Ops"), "no Ops note");
        const last = text(micro);
        for (const mode of ["failed","old","missing","ok"]) {
          readMode = mode; const before = row(micro); refresh();
          await until(()=>before !== row(micro) && panel(micro)?.classList.contains("read-stale") === (mode !== "ok"),"delivery "+mode);
          expect(text(micro) === last && text("legacy").includes("Lưu bộ lọc") && !panel("legacy").classList.contains("read-stale"),"read boundaries");
          if (mode !== "ok") expect($("secrets-updated").querySelectorAll("button").length===1, "one retry");
        }
        states[micro].alerts = null; refresh();
        await until(()=>panel(micro)?.hasAttribute("data-alerts-missing") && text(micro)===last,"invalid alerts");
        states[micro].alerts = [{ticket:103,kind:"slow_run"}]; refresh();
        await until(()=>panel(micro)?.querySelector("a")?.hash === "#agent-reports/"+micro+"/103","link outside the list");
        ""","secrets/projects")

    def test_project_settings_offer_only_installed_stages(self):
        mock = ui.CODEX_HTTP + ui.STAGES_HTTP + r"""
        stageProjects.legacy.gd3=false;
        const current=window.fetch;
        window.fetch=(path,options)=>path!=="/api/projects"?current(path,options):Promise.resolve(new Response(JSON.stringify({
          complete:true,projects:[{project_id:"legacy",project_name:"Nexora",stages:["gd1","gd2","gd3"],owner_decisions:true},
          {project_id:"7",project_name:"Microbig",stages:["gd1","gd2","gd3"],owner_decisions:true}]})));
        """
        ui.AdminStaticTests.assert_settings_flow(self, mock, r"""
        await until(()=>$("stage-legacy-gd3"),"stage");
        expect(!$("stage-legacy-gd3").checked,"not opt in");
        $("stage-legacy-gd3").click();
        expect($("stages-confirm-title").textContent.includes("Nexora"),"stage project");
        $("stages-confirm-ok").click();expect(!stagePosts.length,"password needed");
        $("stages-password").value="x";$("stages-confirm-ok").click();
        await until(()=>$("stage-legacy-gd3").checked,"on");
        expect(stagePosts[0].project==="legacy" && stagePosts[0].stage==="gd3" && !$("stage-7-gd3").checked,"wrong switch");
        ""","secrets/projects")

    def test_each_approval_needs_both_drafts_and_the_exact_permission(self):
        self.check(r"""
        await until(()=>card("legacy-72"),"one repo");
        const t=nxTickets[1], c=t.prs[0], second=t.prs.pop();
        card("legacy-72").click();
        const panel=await until(()=>find(".release-panel"),"one missing PR");
        expect(!panel.querySelector(".delivery-primary") && panel.textContent.includes("Chưa có PR"),"missing draft");
        t.prs.push(second);c.actions.push("merge");t.actions.push("merge");c.can_merge=true;t.gates.merge_staging=true;
        refresh();await until(()=>find('#ticket-decision [data-key^="approve_external-"], #ticket-decision [data-key^="merge-"]'),"team approval");
        expect(!find('[data-key="merge-staging-fe"]'),"operator gate closed");
        nxGates.merge_staging=true;refresh();
        const merge=await until(()=>find('[data-key="merge-staging-fe"]'),"Listener approval");merge.click();
        expect($("delivery-confirm").textContent.includes("Gộp bằng Listener"),"separate action");
        $("delivery-ok").click();await until(()=>posted.length,"merge");
        expect(posted[0][1].action==="merge" && posted[0][1].payload.staging_release_id===null,"wrong path");
        """)

    def test_partial_and_bad_view_have_no_fallback_approval(self):
        self.check(r"""
        await until(()=>card("legacy-73"),"two repos");
        const t=nxTickets[2];t.prs[2].merge_sha=null;t.prs[2].state="draft";t.prs[2].proofs={};
        card("legacy-73").click();
        const panel=await until(()=>find(".release-panel"),"partial");
        expect(panel.textContent.includes("Đã gộp một phần") && !panel.querySelector(".delivery-primary"),"partial release");
        nxTickets[1].prs=null;go("legacy/72");
        await until(()=>$("agent-body").textContent.includes("Thiếu dữ liệu PR"),"missing PRs");
        expect(!find('#ticket-decision [data-key^="approve_external-"], #ticket-decision [data-key^="merge-"]'),"bad view");
        """)

    def test_missing_evidence_or_closed_gate_disables_approval(self):
        self.check(r"""
        await until(()=>card("legacy-73"),"both repos");
        nxTickets[2].prs[1].actions.push("merge");nxTickets[2].live={};
        card("legacy-73").click();
        await until(()=>find(".release-panel"),"panel");
        expect(!find('#ticket-decision [data-key^="approve_external-"], #ticket-decision [data-key^="merge-"]'),"missing staging proof");
        expect(find(".release-panel").textContent.includes("bản thử"),"reason");
        expect(!posted.length,"no writes");
        """)
