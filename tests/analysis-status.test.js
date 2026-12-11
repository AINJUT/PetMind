const assert = require("node:assert/strict");
const fs = require("node:fs");
const test = require("node:test");
const vm = require("node:vm");

test("polling preserves a still-pending analysis after the wait window", async () => {
  const context = {
    window: {}, location: { protocol: "http:", hostname: "localhost" },
    localStorage: { getItem() { return null; } }, Headers, Blob, crypto,
    setTimeout: callback => callback(),
    fetch: async () => ({ ok: true, status: 200, async json() { return { id: "job-1", status: "awaiting_provider" }; } }),
  };
  vm.createContext(context);
  vm.runInContext(fs.readFileSync("api-client.js", "utf8"), context);
  const api = new context.window.PetMindAPI("http://api");
  const analysis = await api.pollAnalysis("job-1");
  assert.equal(analysis.id, "job-1");
  assert.equal(analysis.status, "awaiting_provider");
});

test("pending and failed analyses are not presented as unable results", () => {
  const app = { innerHTML: "" };
  const toast = { textContent: "", classList: { add() {}, remove() {} } };
  const context = {
    document: { querySelector(selector) { return selector === "#app" ? app : toast; }, querySelectorAll() { return []; } },
    PetMindAPI: class { ensureSession() { return new Promise(() => {}); } },
    scrollTo() {}, setTimeout() {},
  };
  vm.createContext(context);
  vm.runInContext(fs.readFileSync("app.js", "utf8") + "\nglobalThis.probe = { recordFrom, table, trend, resultPage, setRecords: value => state.records = value, setResult: value => result = value };", context);
  const pending = context.probe.recordFrom({ id: "job-1", created_at: "2026-09-26T10:00:00Z", status: "awaiting_provider" });
  context.probe.setRecords([pending]);
  assert.match(context.probe.table(), /等待模型服务/);
  assert.doesNotMatch(context.probe.table(), /无法判断/);
  context.probe.setResult(pending);
  assert.doesNotMatch(context.probe.resultPage(), /保存反馈/);

  const failed = context.probe.recordFrom({ id: "job-2", created_at: "2026-09-26T10:00:00Z", status: "failed", failure_code: "provider_unavailable" });
  context.probe.setResult(failed);
  assert.match(context.probe.resultPage(), /处理失败/);
  assert.doesNotMatch(context.probe.resultPage(), /保存反馈/);
});

test("simulated provider results never appear as health conclusions or trend points", () => {
  const app = { innerHTML: "" };
  const toast = { textContent: "", classList: { add() {}, remove() {} } };
  const context = {
    document: { querySelector(selector) { return selector === "#app" ? app : toast; }, querySelectorAll() { return []; } },
    PetMindAPI: class { ensureSession() { return new Promise(() => {}); } },
    scrollTo() {}, setTimeout() {},
  };
  vm.createContext(context);
  vm.runInContext(fs.readFileSync("app.js", "utf8") + "\nglobalThis.probe = { recordFrom, table, trend, home, resultPage, setRecords: value => state.records = value, setResult: value => result = value, setCapabilities: value => state.capabilities = value };", context);
  const demo = context.probe.recordFrom({
    id: "demo-1", created_at: "2026-09-26T10:00:00Z", status: "succeeded",
    risk_level: "high", simulated: true,
    fgs: { ear_score: 2, orbital_score: 2, muzzle_score: 2, whisker_score: 2, head_score: 2 },
  });
  context.probe.setRecords([demo]);
  context.probe.setResult(demo);
  context.probe.setCapabilities({ provider: "contract-demo" });
  assert.match(context.probe.home(), /不会根据照片生成健康结论/);
  assert.match(context.probe.table(), /演示记录/);
  assert.doesNotMatch(context.probe.table(), /高风险/);
  assert.match(context.probe.trend(), /暂无可绘制记录/);
  assert.match(context.probe.resultPage(), /不读取照片/);
  assert.doesNotMatch(context.probe.resultPage(), /疼痛相关表现|高风险|保存反馈/);
});

test("history loads later pages without dropping or duplicating records", async () => {
  const app = { innerHTML: "" };
  const toast = { textContent: "", classList: { add() {}, remove() {} } };
  const context = {
    document: { querySelector(selector) { return selector === "#app" ? app : toast; }, querySelectorAll() { return []; } },
    PetMindAPI: class {
      ensureSession() { return new Promise(() => {}); }
      analyses(catId, cursor) {
        assert.equal(catId, "cat-1");
        assert.equal(cursor, "next-page");
        return Promise.resolve({ items: [
          { id: "first", created_at: "2026-09-26T10:00:00Z", status: "queued" },
          { id: "second", created_at: "2026-09-25T10:00:00Z", status: "queued" },
        ], next_cursor: null });
      }
    },
    scrollTo() {}, setTimeout() {},
  };
  vm.createContext(context);
  vm.runInContext(fs.readFileSync("app.js", "utf8") + "\nglobalThis.probe = { table, loadMore, getState: () => state, setPage: (cat,records,cursor) => { state.cat=cat; state.records=records; state.nextCursor=cursor; } };", context);
  context.probe.setPage({ id: "cat-1", name: "豆包" }, [{ id: "first", status: "queued", date: "2026-09-26T10:00:00Z" }], "next-page");
  assert.match(context.probe.table(true), /加载更多/);
  await context.probe.loadMore();
  assert.deepEqual(Array.from(context.probe.getState().records, row => row.id), ["first", "second"]);
  assert.equal(context.probe.getState().nextCursor, null);
  assert.doesNotMatch(context.probe.table(true), /加载更多/);
});

test("dispatching and provider timeouts explain the task state without health conclusions", () => {
  const app = { innerHTML: "" };
  const context = {
    document: { querySelector(selector) { return selector === "#app" ? app : null; }, querySelectorAll() { return []; } },
    PetMindAPI: class { ensureSession() { return new Promise(() => {}); } },
    scrollTo() {}, setTimeout() {},
  };
  vm.createContext(context);
  vm.runInContext(fs.readFileSync("app.js", "utf8") + "\nglobalThis.probe = { recordFrom, resultPage, setResult: value => result = value };", context);
  context.probe.setResult(context.probe.recordFrom({ id: "job", status: "dispatching", created_at: "2026-10-03T00:00:00Z" }));
  assert.match(context.probe.resultPage(), /提交中/);
  context.probe.setResult(context.probe.recordFrom({ id: "job", status: "failed", failure_code: "provider_timeout", created_at: "2026-10-03T00:00:00Z" }));
  const html = context.probe.resultPage();
  assert.match(html, /超时/);
  assert.match(html, /未产生健康观察结论/);
  assert.doesNotMatch(html, /保存反馈|可信度|低风险|高风险/);
});

test("FGS summary displays contact guidance separately from provider risk and hides demo scores", () => {
  const app = { innerHTML: "" };
  const context = {
    document: { querySelector: () => app, querySelectorAll: () => [] },
    PetMindAPI: class { ensureSession() { return new Promise(() => {}); } },
    scrollTo() {}, setTimeout() {},
  };
  vm.createContext(context);
  vm.runInContext(fs.readFileSync("app.js", "utf8") + "\nglobalThis.probe = {recordFrom, resultPage, setResult: value => result = value};", context);
  const analysis = {
    id: "real", status: "succeeded", risk_level: "low", created_at: "2026-10-03T00:00:00Z",
    fgs: {ear_score: 1, orbital_score: 1, muzzle_score: 1, whisker_score: 1, head_score: 0},
    fgs_summary: {total: 4, max_score: 10, action: "contact_vet", interpretation: "请咨询兽医；不是整体健康评分。"},
  };
  context.probe.setResult(context.probe.recordFrom(analysis));
  assert.match(context.probe.resultPage(), /4 \/ 10/);
  assert.match(context.probe.resultPage(), /建议联系兽医/);
  assert.doesNotMatch(context.probe.resultPage(), /未发现明显疼痛/);
  context.probe.setResult(context.probe.recordFrom({...analysis, simulated: true}));
  assert.doesNotMatch(context.probe.resultPage(), /4 \/ 10|建议联系兽医/);
  context.probe.setResult(context.probe.recordFrom({...analysis, fgs_summary: null}));
  assert.doesNotMatch(context.probe.resultPage(), /4 \/ 10/);
});

test("owner reference shows evidence safely and does not invent confidence or missing scores", () => {
  const context = {
    document: { querySelector: () => ({innerHTML: ""}), querySelectorAll: () => [] },
    PetMindAPI: class { ensureSession() { return new Promise(() => {}); } },
    scrollTo() {}, setTimeout() {},
  };
  vm.createContext(context);
  vm.runInContext(fs.readFileSync("app.js", "utf8") + "\nglobalThis.probe = {recordFrom, resultPage, setResult: value => result = value};", context);
  const base = {id: "reference", status: "succeeded", risk_level: "low", confidence: .99,
    created_at: "2026-10-18T00:00:00Z", explanation: "双眼略收窄<script>alert(1)</script>",
    fgs: {ear_score: 0, orbital_score: 1, muzzle_score: 0, whisker_score: 0, head_score: 0}};
  context.probe.setResult(context.probe.recordFrom(base));
  let html = context.probe.resultPage();
  assert.match(html, /日常观察参考/);
  assert.match(html, /双眼略收窄&lt;script&gt;/);
  assert.doesNotMatch(html, /可信度|99%|<script>|0 \/ 2/);
  assert.match(html, /未生成完整参考总分/);
  assert.match(html, /食欲/);
  context.probe.setResult(context.probe.recordFrom({...base, status: "unable", fgs: null, explanation: null, failure_code: "eyes_not_visible"}));
  html = context.probe.resultPage();
  assert.match(html, /眼睛未清晰露出/);
  assert.match(html, /无法判断/);
  assert.doesNotMatch(html, /0 \/ 2|未见明显/);
});

test("multimodal reference preserves partial evidence and complete zero score", () => {
  const context = {document: {querySelector: () => ({innerHTML:""}), querySelectorAll: () => []},
    PetMindAPI: class {ensureSession(){return new Promise(()=>{});}}, scrollTo(){}, setTimeout(){}};
  vm.createContext(context);
  vm.runInContext(fs.readFileSync("app.js", "utf8") + "\nglobalThis.probe={recordFrom,resultPage,recordLabel,setResult:v=>result=v};", context);
  const observation={image_usable:true,summary:"双眼略收窄",units:Object.fromEntries(["ears","eyes","muzzle","whiskers","head"].map(k=>[k,{score:k==="head"?null:0,evidence:"<img onerror=alert(1)>",unscorable_reason:k==="head"?"肩线看不清":null}])),next_steps:["观察食欲"],limitations:["单张照片"]};
  const record=context.probe.recordFrom({id:"vision",status:"succeeded",created_at:"2026-10-18",observation,observation_summary:{total:null,scorable_count:4,action:"observe"}});
  context.probe.setResult(record);
  let html=context.probe.resultPage();
  assert.match(html,/肩线看不清/);
  assert.match(html,/&lt;img/);
  assert.doesNotMatch(html,/<img onerror|可信度|FGS 参考分：/);
  assert.match(context.probe.recordLabel(record),/部分观察/);
  observation.units.head={score:0,evidence:"头高于肩线",unscorable_reason:null};
  context.probe.setResult(context.probe.recordFrom({id:"vision",status:"succeeded",created_at:"2026-10-18",observation,observation_summary:{total:0,max_score:10,scorable_count:5,action:"observe"}}));
  assert.match(context.probe.resultPage(),/0 \/ 10/);
});

test("multimodal setup and API failures give actionable messages", () => {
  const context = {document: {querySelector: () => ({innerHTML:""}), querySelectorAll: () => []},
    PetMindAPI: class {ensureSession(){return new Promise(()=>{});}}, scrollTo(){}, setTimeout(){}};
  vm.createContext(context);
  vm.runInContext(fs.readFileSync("app.js", "utf8") + "\nglobalThis.probe={recordFrom,resultPage,setResult:v=>result=v};", context);
  for (const [failure, expected] of [["provider_auth_failed",/密钥/],["external_consent_required",/重新上传/],["provider_not_configured",/配置/]]) {
    context.probe.setResult(context.probe.recordFrom({id:"job",status:"failed",failure_code:failure,created_at:"2026-10-18"}));
    assert.match(context.probe.resultPage(), expected);
  }
});


test("four visible units display the server denominator and escaped provenance",()=>{
 const context={document:{querySelector:()=>({innerHTML:""}),querySelectorAll:()=>[]},PetMindAPI:class{ensureSession(){return new Promise(()=>{});}},scrollTo(){},setTimeout(){}};
 vm.createContext(context);
 vm.runInContext(fs.readFileSync("app.js","utf8")+"\nglobalThis.probe={recordFrom,resultPage,setResult:v=>result=v};",context);
 const observation={image_usable:true,summary:"参考",units:Object.fromEntries(["ears","eyes","muzzle","whiskers","head"].map(k=>[k,{score:k==="head"?null:1,evidence:"可见",unscorable_reason:k==="head"?"肩线不可见":null}])),next_steps:["复核"],limitations:["单帧"]};
 context.probe.setResult(context.probe.recordFrom({id:"partial",status:"succeeded",created_at:"2026-11-01",observation,model_version:"deepseek-flash",contract_version:"owner-observation-v4",provider_trace_id:"<script>",observation_summary:{total:4,max_score:8,scorable_count:4,action:"contact_vet"}}));
 const html=context.probe.resultPage();assert.match(html,/4 \/ 8/);assert.match(html,/4 \/ 5/);assert.match(html,/deepseek-flash/);assert.match(html,/&lt;script&gt;/);assert.doesNotMatch(html,/<script>|4 \/ 10/);
});

test("multimodal history hides empty quality denominator and result page pre-fills saved feedback",()=>{
 const context={document:{querySelector:()=>({innerHTML:""}),querySelectorAll:()=>[]},PetMindAPI:class{ensureSession(){return new Promise(()=>{});}},scrollTo(){},setTimeout(){}};
 vm.createContext(context);
 vm.runInContext(fs.readFileSync("app.js","utf8")+"\nglobalThis.probe={recordFrom,table,resultPage,setRecords:v=>state.records=v,setResult:v=>result=v};",context);
 const observation={image_usable:true,summary:"参考",units:Object.fromEntries(["ears","eyes","muzzle","whiskers","head"].map(k=>[k,{score:0,evidence:"可见",unscorable_reason:null}])),next_steps:["观察"],limitations:["单帧"]};
 const record=context.probe.recordFrom({id:"mm-1",status:"succeeded",created_at:"2026-11-01",observation,model_version:"deepseek-flash",observation_summary:{total:0,max_score:10,scorable_count:5,action:"observe"},feedback:{understands_result:true,agreement:"agree",vet_visit:"yes"}});
 context.probe.setRecords([record]);
 assert.doesNotMatch(context.probe.table(),/— \/ 100/);
 context.probe.setResult(record);
 const html=context.probe.resultPage();
 assert.match(html,/已保存反馈/);
 assert.match(html,/<option value="yes" selected>能理解<\/option>/);
 assert.match(html,/<option value="agree" selected>基本符合<\/option>/);
 assert.match(html,/<option value="yes" selected>是<\/option>/);
});
