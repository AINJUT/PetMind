// Review Round 2B: defects found in live 390x844 / 1440x900 screenshots against the real local-vision pain-v3 stack.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const test = require("node:test");
const vm = require("node:vm");
const UI = require("../ui-kit.js");

const settle = () => new Promise(resolve => setImmediate(resolve));
const v3Caps = { provider: "local-vision", simulated: false, environment: "development", model_version: "pain-v3-dinov2_s_reg4-effnetv2_s-ensemble", device: "cuda", detector_loaded: true, landmark_loaded: true, pain_model_loaded: true, pain_model_tier: "v3", summary: "本地实时视觉模型就绪（v3 · CUDA）", face_analysis: { observation: { enabled: true, configured: true, external_processing: false } } };
const evidence = { ears: "双耳轮廓基本直立自然", eyes: "双眼眼睑开度自然", muzzle: "口鼻区域呈轻度紧张", whiskers: "胡须垫区域未见明显异常", head: "头部姿态相对平稳" };
const localAnalysis = {
  id: "lv-1", media_id: "media-1", cat_id: "cat-1", provider: "local-vision", status: "succeeded", simulated: false, created_at: new Date().toISOString(),
  risk_level: "high", confidence: 0.96, pain_score: 0.7426, quality_score: 98, model_version: v3Caps.model_version, dataset_version: "cat-pain-coco-v1-family-grouped",
  explanation: "本地视觉模型分析完成。",
  observation: { image_usable: true, summary: "本地视觉模型分析完成（较高疼痛风险提示）。", units: Object.fromEntries(Object.entries(evidence).map(([key, text], index) => [key, { score: index === 2 ? 2 : 1, evidence: text }])), next_steps: [], limitations: [] },
  observation_summary: { total: 6, max_score: 10, scorable_count: 5, action: "contact_vet" },
  visual_cues: [{ unit: "ear", score: 1, evidence: evidence.ears }, { unit: "muzzle", score: 2, evidence: evidence.muzzle }, { unit: "head", score: 0, evidence: "额外的几何线索" }],
};

function loadApp({ caps = v3Caps, records = [localAnalysis], innerWidth = 1440, summary = null } = {}) {
  const app = { innerHTML: "" };
  const context = {
    window: { PetMindUI: UI }, innerWidth,
    document: { querySelector: selector => selector === "#app" ? app : null, querySelectorAll: () => [] },
    PetMindAPI: class {
      constructor() { this.tokens = { user_id: "u1", user_kind: "guest" }; }
      ensureSession() { return Promise.resolve(this.tokens); }
      cats() { return Promise.resolve([{ id: "cat-1", name: "豆包", age_months: 36, sex: "unknown" }]); }
      consents() { return Promise.resolve({ training_consent: false }); }
      capabilities() { return Promise.resolve(caps); }
      analyses() { return Promise.resolve({ items: records, next_cursor: null }); }
      summary(catId) { return Promise.resolve(summary || { cat_id: catId, total_observations: records.length, observed_days_last_7: records.length ? 1 : 0 }); }
      getTrends(catId, days) { return Promise.resolve({ cat_id: catId, days, points: [{ observed_at: localAnalysis.created_at, pain_score: 0.74, risk_level: "high" }], baseline: { ready: false, valid_low_risk_count: 0 } }); }
    },
    scrollTo() {}, setTimeout() {},
  };
  vm.createContext(context);
  vm.runInContext(fs.readFileSync("app.js", "utf8") + `
globalThis.probe = { refresh, go, today: pmTodayPage, records: pmRecordsPage, me: pmMePage, resultPage: pmResultPage, capture: pmCapture,
  setResult: value => { result = recordFrom(value); }, setTrend: value => { pmTrendData = value; },
  setFlow: (next) => { photo = next.photo ?? photo; photoFile = next.photoFile ?? photoFile; pmQuality = next.quality ?? pmQuality; pmQualityLoading = false; pmFlowDone = next.done ?? pmFlowDone; Object.keys(pmCaptureChecks).forEach(key => { pmCaptureChecks[key] = next.checks ?? pmCaptureChecks[key]; }); } };`, context);
  return { app, probe: context.probe };
}

test("live model status card shows pain-v3 tier and readable CUDA device without placeholder dashes", async () => {
  const { probe } = loadApp();
  await probe.refresh(); await settle();
  const html = probe.me();
  assert.match(html, /<code>pain-v3<\/code>/);
  assert.match(html, /NVIDIA GPU（CUDA）/);
  assert.match(html, /pain-v3-dinov2_s_reg4-effnetv2_s-ensemble/);
  assert.doesNotMatch(html, /—/);
  const { probe: empty } = loadApp({ caps: {} });
  await empty.refresh(); await settle();
  assert.doesNotMatch(empty.me(), /—/, "missing capability fields read as 读取中, not dashes");
});

test("today status never renders an em-dash placeholder before the first observation", async () => {
  const { probe } = loadApp({ records: [] });
  await probe.refresh(); await settle();
  const html = probe.today();
  assert.match(html, /最近照片质量<\/span><strong class="pm-fact__value pm-num">暂无/);
  assert.doesNotMatch(html, /—/);
});

test("rejected quality gate never shows a green ready banner in the viewfinder", async () => {
  const { probe } = loadApp({ records: [] });
  await probe.refresh(); await settle();
  probe.setFlow({ photo: "blob:solid", photoFile: {}, done: false, checks: true, quality: { quality_score: 12, quality_checks: { face_present: false, face_angle: false, blur: false, brightness: true } } });
  const html = probe.capture();
  assert.doesNotMatch(html, /照片已就绪/);
  assert.doesNotMatch(html, /pm-capture is-ready/);
  assert.match(html, /请调整：猫脸入镜、正脸/);
  probe.setFlow({ quality: { quality_score: 98, quality_checks: {} } });
  assert.match(probe.capture(), /照片已就绪/, "a passing photo keeps the ready banner");
});

test("idle viewfinder after a finished analysis asks to frame the cat instead of claiming a ready photo", async () => {
  const { probe } = loadApp();
  await probe.refresh(); await settle();
  probe.setFlow({ photo: "blob:done", done: true, checks: true });
  const html = probe.capture();
  assert.equal((html.match(/data-capture-cta/g) || []).length, 1);
  assert.doesNotMatch(html, /照片已就绪/);
  assert.match(html, /请将猫脸对准轮廓框/);
});

test("local-vision results get the calibrated risk hero, local provenance copy and no duplicated cue evidence", async () => {
  const { probe } = loadApp();
  await probe.refresh(); await settle();
  probe.setResult(localAnalysis); probe.go("result");
  const html = probe.resultPage();
  assert.match(html, /class="pm-risk-hero" data-risk="high"/);
  assert.match(html, /AI 可信度 <b>96%<\/b>/);
  assert.match(html, /疼痛信号 <b>74%<\/b>/);
  assert.match(html, /本地模型观察参考/);
  assert.doesNotMatch(html, /AI 看图服务生成/);
  assert.match(html, /额外的几何线索/, "non-duplicated cues still render");
  assert.equal((html.match(new RegExp(evidence.ears, "g")) || []).length, 1, "panel evidence is not repeated in the cue card");
  assert.doesNotMatch(html, /流程演示|演示记录|contract-demo|—/);
});

test("records use risk badges for local-vision rows and a compact legible chart on phones", async () => {
  const { probe } = loadApp({ innerWidth: 390 });
  await probe.refresh(); await settle();
  probe.setTrend({ points: [{ observed_at: localAnalysis.created_at, pain_score: 0.74, risk_level: "high" }], baseline: { ready: false, valid_low_risk_count: 0 } });
  const html = probe.records();
  assert.match(html, /pm-risk-badge" data-risk="high"/);
  assert.match(html, /viewBox="0 0 340 220"/);
  const { probe: wide } = loadApp({ innerWidth: 1440 });
  await wide.refresh(); await settle();
  wide.setTrend({ points: [{ observed_at: localAnalysis.created_at, pain_score: 0.74, risk_level: "high" }], baseline: null });
  assert.match(wide.records(), /viewBox="0 0 760 260"/);
});

test("capture-panel quality grid stays two columns so dimension labels never stack vertically", () => {
  const css = fs.readFileSync("style.css", "utf8");
  assert.match(css, /\.pm-capture-card__panel \.pm-quality-grid \{ grid-template-columns: repeat\(2, minmax\(0, 1fr\)\); \}/);
  assert.match(css, /\.pm-kv > span:first-child \{[^}]*white-space: nowrap/);
  assert.match(css, /\.pm-filters \.pm-chip-group \{ flex-wrap: wrap;/);
});

test('risk hero notes set their figure in bold like the other meta figures, and stay escaped', () => {
  const UI = require('../ui-kit.js');
  const html = UI.riskHero({ level: 'low', note: '疼痛信号 <i>1%' });
  assert.match(html, /疼痛信号 <b>&lt;i&gt;1%<\/b>/);
  assert.match(UI.riskHero({ level: 'low', note: '单段' }), /<span>单段<\/span>/);
});
