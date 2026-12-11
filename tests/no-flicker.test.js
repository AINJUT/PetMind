// Regression: the analyzing screen must never flash. Poll ticks for a queued/running analysis
// update the mounted analyzing card in place; #app is never re-rendered (no innerHTML teardown)
// from the first analyzing frame until the result page opens.
const assert = require("node:assert/strict");
const fs = require("node:fs");
const test = require("node:test");
const vm = require("node:vm");
const UI = require("../ui-kit.js");

const settle = () => new Promise(resolve => setImmediate(resolve));

/** A tiny element stub: attributes, text, style and cached child lookups by selector. */
function stubElement(name) {
  const attrs = {}, children = {};
  return {
    name, textContent: "", className: "", style: {}, dataset: {},
    setAttribute(key, value) { attrs[key] = String(value); },
    getAttribute(key) { return key in attrs ? attrs[key] : null; },
    querySelector(selector) { return (children[selector] ||= stubElement(`${name} ${selector}`)); },
  };
}

/** #app whose innerHTML writes are recorded and which exposes a stable analyzing card node. */
function fakeApp() {
  const writes = [];
  let html = "", card = null, cardCat = null;
  const steps = [0, 1, 2, 3].map(index => stubElement(`step-${index}`));
  const app = {
    writes,
    get innerHTML() { return html; },
    set innerHTML(value) {
      html = value; writes.push(value);
      const match = /data-analyzing-cat="([^"]*)"/.exec(value);
      // A fresh write always means a fresh node, exactly like a real innerHTML teardown.
      if (match) { cardCat = match[1]; card = stubElement(`card-${writes.length}`); card.setAttribute("data-analyzing-cat", cardCat); card.querySelectorAll = selector => selector === "[data-analyzing-step]" ? steps : []; }
      else card = null;
    },
    querySelector(selector) { return selector === "[data-analyzing-cat]" ? card : null; },
    get card() { return card; },
    steps,
  };
  return app;
}

function loadApp(statuses) {
  const app = fakeApp();
  const toast = { textContent: "", classList: { add() {}, remove() {}, toggle() {} } };
  const polled = [];
  const context = {
    window: { PetMindUI: UI },
    document: { querySelector: selector => selector === "#app" ? app : selector === "#toast" ? toast : null, querySelectorAll: () => [] },
    PetMindAPI: class {
      constructor() { this.tokens = { user_id: "u1", user_kind: "guest" }; }
      ensureSession() { return Promise.resolve(this.tokens); }
      cats() { return Promise.resolve([{ id: "cat-1", name: "豆包", age_months: 36, sex: "female" }]); }
      consents() { return Promise.resolve({ training_consent: true }); }
      capabilities() { return Promise.resolve({ provider: "local-vision", environment: "production" }); }
      analyses() { return Promise.resolve({ items: [], next_cursor: null }); }
      summary(catId) { return Promise.resolve({ cat_id: catId, total_observations: 0 }); }
      qualityCheck() { return Promise.resolve({ quality_score: 95, quality_checks: {} }); }
      reserveMedia() { return Promise.resolve({ id: "media-1" }); }
      uploadReservedMedia() { return Promise.resolve(); }
      submitAnalysis() { return Promise.resolve({ id: "job-1", status: "queued" }); }
      analysis(id) {
        const status = statuses[Math.min(polled.length, statuses.length - 1)];
        polled.push({ id, status, cardNode: app.card, writes: app.writes.length });
        return Promise.resolve({ id, cat_id: "cat-1", media_id: "media-1", status, created_at: new Date().toISOString(), risk_level: status === "succeeded" ? "low" : null, confidence: 0.9, quality_score: 95, provider: "local-vision" });
      }
    },
    URL: { createObjectURL: () => "blob:cat", revokeObjectURL() {} },
    scrollTo() {}, setTimeout: callback => { Promise.resolve().then(callback); return 0; }, clearTimeout() {},
  };
  vm.createContext(context);
  vm.runInContext(fs.readFileSync("app.js", "utf8") + `
globalThis.probe = { refresh, render, prepare: pmPreparePhoto, submit: pmSubmit, getPage: () => page,
  consent: () => { pmAnalysisConsent = true; }, analyzing: () => pmAnalyzingActive, step: () => pmAnalysisStep };`, context);
  return { app, polled, probe: context.probe };
}

test("consecutive poll ticks while queued/running keep the same analyzing node and never touch #app", async () => {
  const { app, polled, probe } = loadApp(["queued", "queued", "running", "running", "running", "running", "succeeded"]);
  await probe.refresh(); await settle();
  await probe.prepare({ type: "image/jpeg", size: 1000, name: "cat.jpg" });
  probe.consent();
  const before = app.writes.length;
  const run = probe.submit();
  // The first analyzing frame is one render; capture it.
  assert.equal(app.writes.length, before + 1);
  assert.match(app.innerHTML, /data-analyzing-cat="cat-1"/);
  assert.doesNotMatch(app.innerHTML, /pm-enter/, "same-page update never replays the entrance animation");
  const card = app.card;
  await run;

  const pending = polled.filter(tick => ["queued", "running"].includes(tick.status));
  assert.ok(pending.length >= 5, "several poll ticks happened while the job was pending");
  for (const tick of polled) {
    assert.equal(tick.cardNode, card, "every poll tick sees the very same analyzing card node");
    assert.equal(tick.writes, before + 1, "no innerHTML re-render of #app between poll ticks");
  }
  // Steps advanced in place on the stable node.
  assert.equal(app.steps[3].className, "pm-progress-step is-done");
  assert.equal(card.querySelector("[data-analyzing]").getAttribute("data-step"), "4");
  assert.match(card.querySelector("[data-analyzing-story]").textContent, /豆包/);

  // After completion exactly one more write opens the result: no capture-card flash in between.
  const after = app.writes.slice(before + 1);
  assert.equal(after.length, 1, `expected a single result render, got ${after.length}`);
  assert.doesNotMatch(after[0], /pm-capture-card|data-analyzing-cat/);
  assert.match(after[0], /pm-risk-hero|观察结果/);
  assert.equal(probe.getPage(), "result");
  assert.equal(probe.analyzing(), false);
});

test("a background render() during analysis repaints in place instead of re-rendering", async () => {
  const { app, probe } = loadApp(["running"]);
  await probe.refresh(); await settle();
  await probe.prepare({ type: "image/jpeg", size: 1000, name: "cat.jpg" });
  probe.consent();
  probe.submit();
  const writes = app.writes.length, card = app.card;
  probe.render(); probe.render();
  assert.equal(app.writes.length, writes);
  assert.equal(app.card, card);
});

test("analyzing progress never regresses and the journal story is personal", () => {
  let last = -1;
  for (const [step, frac] of [[0, 0.5], [1, 0.2], [1, 0.7], [2, 0], [2, 0.3], [2, 0.6], [3, 0.1], [3, 0.5], [3, 0.9], [4, 0]]) {
    const model = UI.analyzingProgress(step, frac, "奶茶");
    assert.ok(model.pct >= last, `pct ${model.pct} >= ${last}`);
    last = model.pct;
  }
  assert.equal(last, 100);
  assert.deepEqual(UI.ANALYSIS_STEPS.map(s => s.label), ["照片质检", "猫脸定位", "48 点五官描绘", "疼痛细微线索分析"]);
  assert.match(UI.analyzingProgress(0, 0, "奶茶").story, /奶茶/);
  assert.match(UI.analyzingProgress(2, 0, "奶茶").story, /耳尖、眼角、鼻梁和胡须垫/);
  const html = UI.analyzingState({ step: 1, name: "奶茶" });
  assert.match(html, /data-analyzing /);
  assert.equal((html.match(/data-analyzing-step="/g) || []).length, 4);
  assert.match(html, /data-analyzing-bar/);
});

test("post-upload copy is personal: quality gate, care letter and FGS everyday lines", () => {
  assert.match(UI.qualityPassBar({ score: 96, name: "豆包" }), /豆包的小脸清晰端正/);
  assert.match(UI.qualityGate({ score: 70, name: "豆包" }), /这张照片能看清豆包/);
  assert.match(UI.qualityGate({ score: 20, name: "豆包" }), /还看不清豆包的小脸/);
  const stage = UI.catLifeStage(36);
  const low = UI.careNote({ level: "low", name: "豆包", stage, regions: ["whisker"] });
  assert.match(low, /给铲屎官的照护便签/);
  assert.match(low, /正处在优雅壮年期的豆包/);
  assert.match(low, /胡须/);
  const medium = UI.careNote({ level: "medium", name: "豆包", regions: ["ear", "orbital"] });
  assert.match(medium, /耳朵、眼眶透露出一些细微的紧绷/);
  const high = UI.careNote({ level: "high", name: "豆包", regions: ["muzzle"] });
  assert.match(high, /尤其是口鼻/);
  assert.match(high, /不是诊断/);
  assert.match(UI.careNote({ level: "unable", name: "豆包" }), /没能看清豆包的小脸/);
  // Four distinct letters, no em-dash placeholders, no exclamation spam.
  const letters = ["low", "medium", "high", "unable"].map(level => UI.careNote({ level, name: "豆包" }));
  assert.equal(new Set(letters).size, 4);
  for (const letter of letters) assert.doesNotMatch(letter, /—|！！|!!/);
  const card = UI.fgsCard({ key: "ear", score: 1, evidence: "耳廓间距 0.82（关键点几何辅助观察，非临床诊断）" });
  assert.match(card, /像在分神听远处的声音/);
  assert.match(card, /耳廓间距 0\.82/);
  assert.match(card, /pm-fgs-card__ribbon">轻微/);
  const everyday = ["ear", "orbital", "muzzle", "whisker", "head"].map(key => UI.fgsEveryday(key, 0));
  assert.equal(new Set(everyday).size, 5);
});

test("visual layer stays self-contained: no web fonts, CDNs or remote URLs", () => {
  for (const file of ["style.css", "design-tokens.css", "index.html", "ui-kit.js", "app.js", "face-box.js"]) {
    const text = fs.readFileSync(file, "utf8");
    assert.doesNotMatch(text, /fonts\.googleapis|fonts\.gstatic|cdn\.|unpkg|jsdelivr|@font-face/, file);
    assert.doesNotMatch(text.replace(/http:\/\/www\.w3\.org\/[0-9/a-z]+/g, ""), /https?:\/\/(?!localhost|127\.0\.0\.1)[a-z]/i, file);
  }
  const tokens = fs.readFileSync("design-tokens.css", "utf8");
  assert.match(tokens, /--pm-bg: #F7EFE2/);
  assert.match(tokens, /--pm-font-serif: "Songti SC", "STSong"/);
});
