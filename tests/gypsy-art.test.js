// Bohemian caravan edition: all eight local 立绘 render on their screens without touching the simple flow.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");
const UI = require("../ui-kit.js");

const count = (html, pattern) => (html.match(pattern) || []).length;
const arts = html => [...html.matchAll(/data-gypsy-art="([^"]+)"/g)].map(match => match[1]);
const settle = () => new Promise(resolve => setImmediate(resolve));

const caps = { provider: "local-vision", model_version: "pain-v3", pain_model_tier: "v3", device: "cuda", detector_loaded: true, pain_model_loaded: true };
const localization = { status: "landmarks_ready", note: "自动定位 48 点", image_width: 640, image_height: 480, box: [100, 80, 500, 420], points: Array(48).fill([0.5, 0.5]) };
const analysis = (over = {}) => ({
  id: "a-1", media_id: "m-1", cat_id: "cat-1", status: "succeeded", simulated: false, created_at: new Date().toISOString(),
  risk_level: "low", confidence: 0.9, pain_score: 0.1, quality_score: 92, model_version: "pain-v3", dataset_version: "v3",
  fgs: { ear_score: 0, orbital_score: 0, muzzle_score: 0, whisker_score: 0, head_score: 0 },
  fgs_summary: { total: 0, max_score: 10, action: "observe", interpretation: "参考分较低。" },
  automatic_localization: localization, ...over,
});

function loadApp({ cats = [{ id: "cat-1", name: "豆包", birth_date: "2023-01-01", sex: "female" }], records = [analysis()] } = {}) {
  const app = { innerHTML: "" };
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
      summary(catId) { return Promise.resolve({ cat_id: catId, total_observations: records.length }); }
      getTrends(catId, days) { return Promise.resolve({ cat_id: catId, days, points: [], baseline: { ready: false, valid_low_risk_count: 1 } }); }
    },
    scrollTo() {}, setTimeout() {},
  };
  vm.createContext(context);
  vm.runInContext(fs.readFileSync("app.js", "utf8") + `
globalThis.probe = { refresh, today: pmTodayPage, records: pmRecordsPage, me: pmMePage, resultPage: pmResultPage, analyzingCard: pmAnalyzingCard,
  setResult: value => { result = recordFrom(value); } };`, context);
  return { app, probe: context.probe };
}

test("all eight bespoke Gypsy 立绘 ship locally as optimized progressive JPEGs", () => {
  const keys = Object.keys(UI.GYPSY_ART);
  assert.deepEqual(keys.sort(), ["analyzing", "calm", "capture", "gallery", "hero", "onboard", "records", "watch"]);
  for (const key of keys) {
    const art = UI.GYPSY_ART[key];
    const file = path.join("assets", "gypsy", art.file);
    const bytes = fs.readFileSync(file);
    assert.equal(bytes[0], 0xFF, file); assert.equal(bytes[1], 0xD8, file);
    assert.ok(bytes.includes(Buffer.from([0xFF, 0xC2])), `${file} is progressive`);
    assert.ok(art.w <= 960 && art.h > 0, file);
    assert.ok(bytes.length < 260 * 1024, `${file} stays light`);
    assert.equal(UI.gypsyArtSrc(key), `assets/gypsy/${art.file}`);
    assert.ok(art.alt.length > 6, "every illustration has meaningful alt text");
  }
});

test("gypsyArt markup reserves space, stays local and never carries app hooks", () => {
  const html = UI.gypsyArt("hero", { frame: "arch" });
  assert.match(html, /<img src="assets\/gypsy\/hero-caravan-cat\.jpg"/);
  assert.match(html, /width="960" height="720"/);
  assert.match(html, /pm-gypsy-art--arch/);
  assert.doesNotMatch(html, /https?:|data-go|data-capture-cta|data-cat/);
  assert.equal(UI.gypsyArt("nope"), "");
  assert.ok(UI.CARAVAN_SLIPS.includes(UI.caravanSlip(3)));
});

test("onboarding pairs the basket kitten arch with the quick-create form", async () => {
  const { app, probe } = loadApp({ cats: [], records: [] });
  await probe.refresh(); await settle();
  assert.deepEqual(arts(app.innerHTML), ["onboard"]);
  assert.match(app.innerHTML, /pm-onboard-wrap--gypsy/);
  assert.match(app.innerHTML, /人类年龄小惊喜/);
});

test("观察 shows the caravan hero + capture companion and still exactly one capture action", async () => {
  const { app, probe } = loadApp();
  await probe.refresh(); await settle();
  assert.deepEqual(arts(app.innerHTML), ["hero", "capture"]);
  assert.match(app.innerHTML, /今日旅车小签/);
  assert.equal(count(app.innerHTML, /data-capture-cta/g), 1);
  assert.equal(count(app.innerHTML, /拍照观察/g), 1);
  assert.equal(count(app.innerHTML, /data-cat-sheet/g), 1);
  assert.match(app.innerHTML, /pm-kilim-band/);
});

test("the analyzing ritual art sits outside the live-painted root, so polling never rebuilds it", async () => {
  const { probe } = loadApp();
  await probe.refresh(); await settle();
  const card = probe.analyzingCard();
  assert.deepEqual(arts(card), ["analyzing"]);
  assert.ok(card.indexOf('data-gypsy-art="analyzing"') < card.indexOf("data-analyzing "), "art precedes the [data-analyzing] root");
  assert.match(card, /pm-analyzing-art__stars/);
});

test("result care letter shows the calm cat for low risk and the guardian cat otherwise", async () => {
  const { probe } = loadApp();
  await probe.refresh(); await settle();
  probe.setResult(analysis());
  let html = probe.resultPage();
  assert.deepEqual(arts(html), ["calm"]);
  assert.match(html, /data-letter-art="calm"[\s\S]*给铲屎官的照护便签/);
  assert.match(html, /auto-face-canvas/);
  probe.setResult(analysis({ risk_level: "high", fgs: { ear_score: 2, orbital_score: 2, muzzle_score: 1, whisker_score: 1, head_score: 1 }, fgs_summary: { total: 7, max_score: 10, action: "contact_vet", interpretation: "" } }));
  assert.deepEqual(arts(probe.resultPage()), ["watch"]);
  probe.setResult(analysis({ status: "unable", risk_level: null, fgs: null, fgs_summary: null, failure_code: "image_blurry" }));
  assert.deepEqual(arts(probe.resultPage()), ["watch"]);
});

test("记录 banner carries the 7/30/90/全部 selector and 我的 opens with the balcony gallery", async () => {
  const { probe } = loadApp();
  await probe.refresh(); await settle();
  const records = probe.records();
  assert.deepEqual(arts(records), ["records"]);
  assert.match(records, /pm-journal-banner[\s\S]*data-range="7"[\s\S]*data-range="all"/);
  const me = probe.me();
  assert.deepEqual(arts(me), ["gallery"]);
  assert.match(me, /我的猫咪画册/);
});

test("the caravan folio rail keeps exactly three destinations", () => {
  const rail = UI.rail({ active: "records" });
  assert.match(rail, /pm-rail__crest/);
  assert.deepEqual([...rail.matchAll(/data-go="([^"]+)"/g)].map(m => m[1]), ["today", "records", "me"]);
});
