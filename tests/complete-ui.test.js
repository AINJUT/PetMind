// 完全体 IA guarantees: three destinations, one capture action, real-model-first result.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const test = require("node:test");
const vm = require("node:vm");
const UI = require("../ui-kit.js");

const navKeys = html => [...html.matchAll(/data-go="([^"]+)"/g)].map(match => match[1]);
const navLabels = html => [...html.matchAll(/<button class="pm-(?:tab|rail__item)[^"]*"[^>]*>[\s\S]*?<span>([^<]+)<\/span><\/button>/g)].map(match => match[1]);
const count = (html, pattern) => (html.match(pattern) || []).length;
// app.js boots its own refresh(); let both settle before asserting.
const settle = () => new Promise(resolve => setImmediate(resolve));

const realCaps = { provider: "local-vision", environment: "production", model_version: "catflw-crop-v4", device: "cpu", detector_loaded: true, pain_model_loaded: true, summary: "本地训练模型已就绪" };
const localization = { status: "landmarks_ready", note: "自动定位 48 点", image_width: 640, image_height: 480, box: [100, 80, 500, 420], boxes: [[100, 80, 500, 420]], points: Array(48).fill([0.5, 0.5]) };
const realAnalysis = {
  id: "real-1", media_id: "media-1", cat_id: "cat-1", status: "succeeded", simulated: false, created_at: new Date().toISOString(),
  risk_level: "low", confidence: 0.9, pain_score: 0.12, quality_score: 93, model_version: "catflw-crop-v4", dataset_version: "catflw-v3",
  fgs: { ear_score: 0, orbital_score: 0, muzzle_score: 0, whisker_score: 1, head_score: 0 },
  fgs_summary: { total: 1, max_score: 10, action: "observe", interpretation: "参考分较低，继续留意日常变化。" },
  automatic_localization: localization,
};

function loadApp({ caps = realCaps, records = [realAnalysis], cats = [{ id: "cat-1", name: "豆包", birth_date: "2023-01-01", sex: "female" }] } = {}) {
  const app = { innerHTML: "" };
  const trendCalls = [];
  const context = {
    window: { PetMindUI: UI },
    document: { querySelector: selector => selector === "#app" ? app : null, querySelectorAll: () => [] },
    PetMindAPI: class {
      constructor() { this.tokens = { user_id: "u1", user_kind: "guest" }; }
      ensureSession() { return Promise.resolve(this.tokens); }
      cats() { return Promise.resolve(cats); }
      consents() { return Promise.resolve({ training_consent: false }); }
      capabilities() { return Promise.resolve(caps); }
      analyses() { return Promise.resolve({ items: records, next_cursor: null }); }
      summary(catId) { return Promise.resolve({ cat_id: catId, total_observations: records.length, observed_days_last_7: 1 }); }
      getTrends(catId, days) { trendCalls.push(days); return Promise.resolve({ cat_id: catId, days, points: [{ observed_at: realAnalysis.created_at, pain_score: 0.12, risk_level: "low" }], baseline: { ready: false, valid_low_risk_count: 1, status: "collecting" } }); }
    },
    scrollTo() {}, setTimeout() {}, getTrendCalls: () => trendCalls,
  };
  vm.createContext(context);
  vm.runInContext(fs.readFileSync("app.js", "utf8") + `
globalThis.probe = { refresh, go, render, isDemo, recordFrom, today: pmTodayPage, records: pmRecordsPage, me: pmMePage, profile: pmProfile, resultPage: pmResultPage,
  getPage: () => page, getState: () => state, setResult: value => { result = recordFrom(value); }, setRange: value => { pmRange = value; }, loadTrends: pmLoadTrends, trendCalls: () => globalThis.getTrendCalls() };`, context);
  return { app, probe: context.probe };
}

test("desktop rail and mobile tab bar share exactly the same 3 destinations", () => {
  const rail = UI.rail({ active: "today" }), tabs = UI.tabBar({ active: "today" });
  assert.deepEqual(navKeys(rail), ["today", "records", "me"]);
  assert.deepEqual(navKeys(tabs), ["today", "records", "me"]);
  assert.deepEqual(navLabels(rail), ["观察", "记录", "我的"]);
  assert.deepEqual(navLabels(tabs), ["观察", "记录", "我的"]);
  assert.deepEqual(UI.NAV.map(item => item.key), ["today", "records", "me"]);
  assert.doesNotMatch(rail + tabs, /pm-rail__cta|pm-tab--primary|开始观察|data-go="capture"/);
});

test("the 观察 viewport has exactly one primary capture action and one cat entry", async () => {
  const { app, probe } = loadApp();
  await probe.refresh(); await settle();
  assert.equal(probe.getPage(), "today");
  const html = app.innerHTML;
  assert.equal(count(html, /data-capture-cta/g), 1);
  assert.equal(count(html, /拍照观察/g), 1);
  assert.equal(count(html, /data-cat-sheet/g), 1);
  assert.doesNotMatch(html, /pm-cat-switcher|pm-cat-chip|data-go="new-cat"|开始观察/);
  assert.equal(count(html, /data-go="records"/g), 3, "rail + tab bar + one recent teaser link");
});

test("first launch silently starts a guest session and offers inline quick create", async () => {
  const { app, probe } = loadApp({ cats: [], records: [] });
  await probe.refresh(); await settle();
  assert.equal(probe.getPage(), "today");
  assert.match(app.innerHTML, /给猫咪起个名字/);
  assert.doesNotMatch(app.innerHTML, /游客体验|邮箱登录 \/ 注册|id="guest"/);
  const src = fs.readFileSync("app.js", "utf8");
  assert.match(src, /refresh\(\{createGuest:true\}\);\s*$/);
});

test("legacy routes collapse into the three destinations", async () => {
  const { probe } = loadApp();
  await probe.refresh(); await settle();
  for (const [route, expected] of [["home", "today"], ["scan", "today"], ["capture", "today"], ["history", "records"], ["trend", "records"], ["settings", "me"], ["me", "me"], ["profile", "profile"], ["new-cat", "profile"]]) {
    probe.go(route);
    assert.equal(probe.getPage(), expected, route);
  }
});

test("记录 unifies range, trend, baseline and the record list in one hub", async () => {
  const { probe } = loadApp();
  await probe.refresh(); await settle();
  probe.go("records");
  await new Promise(resolve => setImmediate(resolve));
  const html = probe.records();
  for (const label of ["7日", "30日", "90日", "全部"]) assert.match(html, new RegExp(`>${label}</button>`));
  assert.match(html, /id="trend-chart"/);
  assert.match(html, /个性化参考|基线/);
  assert.match(html, /pm-history-list/);
  assert.match(html, /data-filter-risk/);
  assert.equal(count(html, /<h1>/g), 1);
});

test("the 全部 trend range requests explicit all-history data instead of reusing 90 days", async () => {
  const { probe } = loadApp();
  await probe.refresh(); await settle();
  probe.setRange("all");
  await probe.loadTrends();
  assert.equal(probe.trendCalls().at(-1), 0);
  assert.match(probe.records(), /图表与下方列表均包含全部历史记录/);
});

test("the real model result is first-class: overlay, calibrated risk, five units, disclaimer", async () => {
  const { probe } = loadApp();
  await probe.refresh(); await settle();
  probe.setResult(realAnalysis);
  probe.go("result");
  const html = probe.resultPage();
  assert.match(html, /<canvas id="auto-face-canvas"/);
  assert.match(html, /pm-risk-hero/);
  assert.equal(count(html, /class="pm-fgs-card"/g), 5);
  assert.match(html, /医疗免责声明/);
  assert.match(html, /catflw-crop-v4/);
});

test("with the local-vision provider no demo or simulation copy appears anywhere", async () => {
  const { app, probe } = loadApp();
  await probe.refresh(); await settle();
  assert.equal(probe.isDemo(), false);
  const pages = [app.innerHTML];
  probe.go("records"); pages.push(app.innerHTML);
  probe.go("me"); pages.push(app.innerHTML);
  probe.setResult(realAnalysis); probe.go("result"); pages.push(app.innerHTML);
  for (const html of pages) assert.doesNotMatch(html, /流程演示|演示记录|演示数据|演示模式|contract-demo/);
});

test("the contract-demo provider is the only thing that turns demo copy on", async () => {
  const demoRecord = { ...realAnalysis, id: "demo-1", simulated: true, model_version: "contract-demo-v1" };
  const { app, probe } = loadApp({ caps: { provider: "contract-demo", environment: "development" }, records: [demoRecord] });
  await probe.refresh(); await settle();
  assert.equal(probe.isDemo(), true);
  assert.match(app.innerHTML, /流程演示环境/);
  probe.setResult(demoRecord); probe.go("result");
  assert.match(app.innerHTML, /流程演示结果/);
  assert.doesNotMatch(app.innerHTML, /auto-face-canvas|contract-demo-v1/);
});

test("我的 unifies cats, account, privacy and real model status; delete-cat lives only in the editor", async () => {
  const { probe } = loadApp();
  await probe.refresh(); await settle();
  probe.go("me");
  const me = probe.me();
  assert.match(me, /data-edit-cat="cat-1"/);
  assert.match(me, /添加猫咪/);
  assert.match(me, /升级为邮箱账户/);
  assert.match(me, /id="training"/);
  assert.match(me, /id="clear"/);
  assert.match(me, /模型与服务状态/);
  assert.match(me, /本地训练视觉模型/);
  assert.match(me, /catflw-crop-v4/);
  assert.match(me, /本地训练模型已就绪/);
  assert.match(me, /医疗免责声明/);
  assert.doesNotMatch(me, /id="delete-cat"/);
  probe.go("profile");
  assert.match(probe.profile(), /id="delete-cat"/);
});

test("model status degrades gracefully when the backend omits model details", async () => {
  const { probe } = loadApp({ caps: { provider: "multimodal", environment: "production", face_analysis: { observation: { configured: true } } } });
  await probe.refresh(); await settle();
  const me = probe.me();
  assert.match(me, /AI 多模态看图服务/);
  assert.doesNotMatch(me, /undefined|null/);
});
