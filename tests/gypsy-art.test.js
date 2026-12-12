// Bohemian caravan edition: all fourteen local 立绘 render on their screens, each page paints its own
// jewel-toned canvas (data-mood), and the simple flow stays untouched.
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
globalThis.probe = { refresh, go, mood: pmMood, today: pmTodayPage, records: pmRecordsPage, me: pmMePage, resultPage: pmResultPage, analyzingCard: pmAnalyzingCard,
  setResult: value => { result = recordFrom(value); } };`, context);
  return { app, probe: context.probe };
}

test("all fourteen bespoke Gypsy 立绘 & tapestry ship locally as optimized progressive JPEGs", () => {
  const keys = Object.keys(UI.GYPSY_ART);
  assert.deepEqual(keys.sort(), ["analyzing", "calm", "capture", "gallery", "grooming", "hammock", "hero", "kitten", "onboard", "records", "senior", "tea", "tiles", "watch"]);
  assert.equal(fs.readdirSync(path.join("assets", "gypsy")).filter(name => name.endsWith(".jpg")).length, 14);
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

test("观察 shows the caravan hero, slip badge, capture companion, hammock nap & tea cat — still exactly one capture action", async () => {
  const { app, probe } = loadApp();
  await probe.refresh(); await settle();
  assert.deepEqual(arts(app.innerHTML), ["grooming", "hero", "capture", "hammock", "tea"]);
  assert.match(app.innerHTML, /pm-caravan-slip has-badge"><span class="pm-gypsy-sticker pm-caravan-slip__badge" data-gypsy-art="grooming"/);
  assert.match(app.innerHTML, /pm-today pm-today--status has-nap"><figure[^>]*data-gypsy-art="hammock"/);
  assert.match(app.innerHTML, /pm-care-tip has-sticker"[^>]*><span class="pm-gypsy-sticker pm-care-tip__sticker" data-gypsy-art="tea"/);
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
  assert.deepEqual(arts(me), ["gallery", "grooming"], "balcony banner + the adult cat's mini life-stage sticker");
  assert.match(me, /我的猫咪画册/);
  assert.match(me, /pm-gallery-card is-current" data-tint="saffron"/);
  assert.match(me, /pm-card pm-stack pm-me-model/);
  assert.match(me, /pm-card pm-stack pm-me-privacy/);
});

test("the caravan folio rail keeps exactly three destinations", () => {
  const rail = UI.rail({ active: "records" });
  assert.match(rail, /pm-rail__crest/);
  assert.deepEqual([...rail.matchAll(/data-go="([^"]+)"/g)].map(m => m[1]), ["today", "records", "me"]);
});

test("the above-the-fold caravan hero decodes synchronously so it is never blank after reload", () => {
  const hero = UI.gypsyArt("hero", { frame: "arch", eager: true });
  assert.match(hero, /decoding="sync" loading="eager" fetchpriority="high"/);
  assert.doesNotMatch(UI.gypsyArt("records", { frame: "wide" }), /decoding="sync"/);
  const sticker = UI.gypsySticker("tea", { className: "x" });
  assert.match(sticker, /<span class="pm-gypsy-sticker x" data-gypsy-art="tea" aria-hidden="true"><img src="assets\/gypsy\/sticker-tea-cat\.jpg" alt=""/);
  assert.equal(UI.gypsySticker("nope"), "");
});

test("人类年龄小惊喜 picks a jewel gradient and a matching cartoon 立绘 by life stage", () => {
  const card = months => UI.humanAgeCard({ ageMonths: months, name: "豆包" });
  const expectations = [[2, "kitten", "turquoise"], [30, "kitten", "turquoise"], [36, "grooming", "saffron"], [83, "grooming", "saffron"], [84, "senior", "plum"], [180, "senior", "plum"]];
  for (const [months, key, mood] of expectations) {
    const html = card(months);
    assert.match(html, new RegExp(`data-age-mood="${mood}" data-age-art="${key}"`), `${months} months`);
    assert.deepEqual(arts(html), [key]);
    assert.match(html, /相当于人类约/);
  }
  const empty = UI.humanAgeCard({ ageMonths: null });
  assert.deepEqual(arts(empty), []);
  assert.doesNotMatch(empty, /data-age-mood/);
  assert.equal(UI.stageArt(null), null);
});

test("each page paints its own multi-color jewel canvas via data-mood / data-page on .pm-app", async () => {
  const { app, probe } = loadApp();
  await probe.refresh(); await settle();
  assert.match(app.innerHTML, /<div class="pm-app" data-page="today" data-mood="saffron">/);
  probe.go("records"); await settle();
  assert.match(app.innerHTML, /<div class="pm-app" data-page="records" data-mood="peacock">/);
  probe.go("me"); await settle();
  assert.match(app.innerHTML, /<div class="pm-app" data-page="me" data-mood="rose">/);
  probe.go("records"); probe.setResult(analysis()); probe.go("result"); await settle();
  assert.equal(probe.mood(), "result-low");
  probe.setResult(analysis({ risk_level: "medium" }));
  assert.equal(probe.mood(), "result-medium");
  probe.setResult(analysis({ status: "unable", risk_level: null, fgs: null, fgs_summary: null, failure_code: "image_blurry" }));
  assert.equal(probe.mood(), "result-high");
});

test("记录 with no observations yet rests on the hammock cat instead of an empty chart", async () => {
  const { probe } = loadApp({ records: [] });
  await probe.refresh(); await settle();
  const records = probe.records();
  assert.deepEqual(arts(records), ["records", "hammock"]);
  assert.match(records, /pm-empty pm-empty--compact pm-empty--painted/);
});

test("the colorful layer keeps the tile band a slender trim and every page canvas distinct", () => {
  const css = fs.readFileSync("style.css", "utf8");
  const tokens = fs.readFileSync("design-tokens.css", "utf8");
  assert.match(tokens, /--pm-tile-band: url\("assets\/gypsy\/tapestry-tile-band\.jpg"\)/);
  assert.match(tokens, /--pm-ink: #1D2A26;/);
  for (const mood of ["saffron", "peacock", "rose", "result-low", "result-medium", "result-high", "twilight"]) {
    assert.match(css, new RegExp(`\\.pm-app\\[data-mood="${mood}"\\] \\{ --pm-mood-a: #[0-9A-F]{6}; --pm-mood-b: #[0-9A-F]{6}; --pm-mood-c: #[0-9A-F]{6}`), mood);
  }
  assert.match(css, /\.pm-kilim-band \{ height: 8px;/);
  for (const tint of ["turquoise", "saffron", "plum", "sage"]) assert.match(css, new RegExp(`pm-gallery-card\\[data-tint="${tint}"\\]`));
  for (const mood of ["turquoise", "saffron", "plum"]) assert.match(css, new RegExp(`pm-age-card\\[data-age-mood="${mood}"\\]`));
});
