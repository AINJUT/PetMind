const assert = require("node:assert/strict");
const fs = require("node:fs");
const test = require("node:test");
const vm = require("node:vm");
const UI = require("../ui-kit.js");

const QUALITY_KEYS = ["face_present", "face_angle", "blur", "brightness", "occlusion", "eyes_visible", "ears_visible", "muzzle_visible"];
const states = html => [...html.matchAll(/class="pm-q-item" data-state="(\w+)"/g)].map(match => match[1]);
const tipItems = html => [...(html.match(/<ul class="pm-quality__tips">([\s\S]*?)<\/ul>/) || ["", ""])[1].matchAll(/<li>(.*?)<\/li>/g)].map(match => match[1]);

function loadApp() {
  const app = { innerHTML: "" };
  const toast = { textContent: "", classList: { add() {}, remove() {} } };
  const context = {
    window: { PetMindUI: UI },
    document: { querySelector(selector) { return selector === "#app" ? app : toast; }, querySelectorAll() { return []; } },
    PetMindAPI: class { ensureSession() { return new Promise(() => {}); } },
    scrollTo() {}, setTimeout() {},
  };
  vm.createContext(context);
  vm.runInContext(fs.readFileSync("app.js", "utf8") + "\nglobalThis.probe = { pmDimensions, pmMePage, pmTraceFooter, pmHistoryList, setRecords: value => { state.records = value; } };", context);
  return context.probe;
}

test("quality gate maps backend boolean false to fail and never shows a green pass on reject", () => {
  const checks = Object.fromEntries(QUALITY_KEYS.map(key => [key, false]));
  const html = UI.qualityGate({ score: 0, checks, guidance: ["图片无法读取，请重新选择一张清晰的猫脸照片。"] });
  assert.deepEqual(states(html), Array(8).fill("fail"));
  assert.doesNotMatch(html, /pm-q-item__state">通过/);
  const tips = tipItems(html);
  assert.ok(tips.length >= 1, "recapture tips must not be empty");
  assert.equal(tips[0], "图片无法读取，请重新选择一张清晰的猫脸照片。");
});

test("quality gate maps true to ok and accepts string status aliases", () => {
  const html = UI.qualityGate({ score: 100, checks: Object.fromEntries(QUALITY_KEYS.map(key => [key, true])) });
  assert.deepEqual(states(html), Array(8).fill("ok"));
  assert.equal(UI.qualityState("failed", "pass"), "fail");
  assert.equal(UI.qualityState("reject", "pass"), "fail");
  assert.equal(UI.qualityState("warning", "pass"), "warn");
  assert.equal(UI.qualityState("pass", "reject"), "ok");
  assert.equal(UI.qualityState(undefined, "reject"), "warn");
  assert.equal(UI.qualityState(null, "pass"), "ok");
});

test("reject without checks or guidance still renders concrete recapture tips", () => {
  const html = UI.qualityGate({ score: 20 });
  assert.ok(!states(html).includes("ok"), "unknown dimensions on reject must not be green");
  const tips = tipItems(html);
  assert.ok(tips.length >= 1);
  assert.ok(tips.every(tip => tip.length >= 6));
});

test("app maps quality_checks by dimension key, not array index", () => {
  const probe = loadApp();
  const dims = probe.pmDimensions({ face_present: false, face_angle: true, blur: false, brightness: true, occlusion: true, eyes_visible: true, ears_visible: true, muzzle_visible: true }, 40);
  assert.deepEqual(Object.keys(dims), QUALITY_KEYS);
  assert.equal(dims.face_present, "fail");
  assert.equal(dims.blur, "fail");
  assert.equal(dims.face_angle, "ok");
});

test("FGS cards replace generic evidence with score-specific anatomical cues", () => {
  const generic = UI.fgsCard({ key: "ear", score: 2, evidence: "该区域未发现明显异常的面部观察特征。" });
  assert.match(generic, /双耳明显扁平外翻/);
  assert.match(UI.fgsCard({ key: "orbital", score: 1, evidence: "演示数据" }), /半眯/);
  assert.match(UI.fgsCard({ key: "head", score: 0 }), /高于肩线/);
  assert.match(UI.fgsCard({ key: "whisker", score: null }), /本项不计分/);
  const specific = UI.fgsCard({ key: "muzzle", score: 1, evidence: "口鼻轮廓较平时略显紧绷。" });
  assert.match(specific, /口鼻轮廓较平时略显紧绷/);
  const texts = ["ear", "orbital", "muzzle", "whisker", "head"].map(key => UI.fgsAnatomy(key, 0));
  assert.equal(new Set(texts).size, 5, "each unit has its own description");
});

test("baseline progress card shows user-facing copy instead of the internal P1 tag", () => {
  const html = UI.baselineProgress({ count: 3, target: 10, catName: "团子" });
  assert.doesNotMatch(html, /\bP[01]\b/);
  assert.match(html, /个性化参考/);
});

test("toast styles hide the element when it is idle or empty", () => {
  const css = fs.readFileSync("style.css", "utf8");
  assert.match(css, /#toast \{[^}]*visibility: hidden;[^}]*pointer-events: none;/);
  assert.match(css, /#toast:empty \{ display: none; \}/);
  assert.match(css, /#toast\.show:not\(:empty\) \{[^}]*visibility: visible;/);
});

test("我的 renders a single guest account card", () => {
  const html = loadApp().pmMePage();
  assert.equal((html.match(/id="auth"/g) || []).length, 1);
  assert.equal((html.match(/升级为邮箱账户/g) || []).length, 1);
  assert.match(html, /游客账户/);
});

test("traceability footer shows short record id and keeps demo identifiers user-facing", () => {
  const probe = loadApp();
  const demo = probe.pmTraceFooter({ id: "188a06d1-b9df-4748", simulated: true, model: "contract-demo-v1", dataset: "synthetic-contract-v1", raw: { model_version: "contract-demo-v1", dataset_version: "synthetic-contract-v1" } });
  assert.match(demo, /188a06d1/);
  assert.match(demo, /非临床结果/);
  assert.doesNotMatch(demo, /contract-demo|synthetic-contract/);
  const real = probe.pmTraceFooter({ id: "abcdef1234", simulated: false, model: "fgs-v2", dataset: "ds-2026", raw: {} });
  assert.match(real, /fgs-v2/);
  assert.match(real, /ds-2026/);
});

test("home recent rows have one open affordance while history keeps inline expansion", () => {
  const probe = loadApp();
  probe.setRecords([{ id: "r1", date: new Date().toISOString(), status: "succeeded", risk: "low", quality: 94, simulated: false, scores: [0, 0, 0, 0, 1] }]);
  const home = probe.pmHistoryList(false, 3);
  assert.doesNotMatch(home, /data-history-toggle/);
  assert.match(home, /data-record="r1"/);
  assert.match(probe.pmHistoryList(true), /data-history-toggle/);
});

test("demo rows never expose per-unit scores in history", () => {
  const probe = loadApp();
  probe.setRecords([{ id: "d1", date: new Date().toISOString(), status: "succeeded", risk: "high", quality: 94, simulated: true, scores: [2, 2, 2, 2, 2] }]);
  const html = probe.pmHistoryList(true);
  assert.match(html, /演示记录/);
  assert.doesNotMatch(html, /pm-mini-score|较高风险/);
});
