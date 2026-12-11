const assert = require("node:assert/strict");
const fs = require("node:fs");
const test = require("node:test");
const vm = require("node:vm");
const UI = require("../ui-kit.js");

test("switching cats loads only the selected cat's records and summary", async () => {
  const calls = [];
  const cats = [
    { id: "cat-1", name: "豆包", birth_date: "2023-01-01", sex: "male" },
    { id: "cat-2", name: "橘子", birth_date: "2024-01-01", sex: "female" },
  ];
  const app = { innerHTML: "" };
  const toast = { textContent: "", classList: { add() {}, remove() {} } };
  const context = {
    window: { PetMindUI: UI },
    document: { querySelector(selector) { return selector === "#app" ? app : toast; }, querySelectorAll() { return []; } },
    PetMindAPI: class {
      ensureSession() { return Promise.resolve(); }
      cats() { return Promise.resolve(cats); }
      consents() { return Promise.resolve({ training_consent: false }); }
      capabilities() { return Promise.resolve({ provider: "contract-demo" }); }
      analyses(catId) { calls.push(catId); return Promise.resolve({ items: [{ id: "record-" + catId, created_at: "2026-10-02T10:00:00Z", status: "queued" }], next_cursor: null }); }
      summary(catId) { return Promise.resolve({ cat_id: catId, total_observations: 1 }); }
      createCat(body) { const saved = { id: "cat-3", name: body.name, birth_date: body.birth_date, sex: body.sex }; cats.push(saved); return Promise.resolve(saved); }
    },
    FormData: class { [Symbol.iterator]() { return [
      ["name", "花花"], ["birth", "2025-01-01"], ["sex", "未知"], ["coat_length", "unknown"], ["neutered", "未知"],
    ][Symbol.iterator](); } },
    scrollTo() {}, setTimeout() {},
  };
  vm.createContext(context);
  vm.runInContext(fs.readFileSync("app.js", "utf8") + "\nglobalThis.probe = { refresh, selectCat, home: pmTodayPage, profile: pmProfile, go, getState: () => state };", context);
  await context.probe.refresh();
  assert.equal(context.probe.getState().cats.length, 2);
  assert.match(context.probe.home(), /data-cat-sheet/);
  assert.doesNotMatch(context.probe.home(), /pm-cat-switcher|cat-select/);
  await context.probe.selectCat("cat-2");
  assert.equal(context.probe.getState().cat.id, "cat-2");
  assert.equal(context.probe.getState().records[0].id, "record-cat-2");
  assert.equal(context.probe.getState().summary.cat_id, "cat-2");
  assert.equal(calls.at(-1), "cat-2");
  context.probe.go("new-cat");
  assert.match(context.probe.profile(), /新增猫咪档案/);
  assert.doesNotMatch(context.probe.profile(), /value="橘子"|id="delete-cat"/);
  await toast.onsubmit({ preventDefault() {}, target: {} });
  assert.equal(context.probe.getState().cat.id, "cat-3");
  assert.equal(context.probe.getState().records[0].id, "record-cat-3");
  context.probe.go("profile");
  assert.match(context.probe.profile(), /value="花花"/);
  assert.match(context.probe.profile(), /id="delete-cat"/);
});

test("an empty account creates its first cat inline on 观察 and lands ready to capture", async () => {
  const cats = [];
  const app = { innerHTML: "" };
  const toast = { textContent: "", classList: { add() {}, remove() {} } };
  const form = {};
  const context = {
    window: { PetMindUI: UI },
    document: {
      querySelector(selector) { return selector === "#app" ? app : selector === "#profile-form" ? form : selector === "#toast" ? toast : null; },
      querySelectorAll() { return []; },
    },
    PetMindAPI: class {
      ensureSession() { return Promise.resolve(); }
      cats() { return Promise.resolve(cats); }
      consents() { return Promise.resolve({ training_consent: false }); }
      capabilities() { return Promise.resolve({ provider: "contract-demo" }); }
      analyses() { return Promise.resolve({ items: [], next_cursor: null }); }
      summary(catId) { return Promise.resolve({ cat_id: catId, total_observations: 0 }); }
      createCat(body) { const saved = { ...body, id: "first-cat" }; cats.push(saved); return Promise.resolve(saved); }
      updateCat() { throw new Error("No existing cat to update"); }
    },
    FormData: class { [Symbol.iterator]() { return [["name", "豆包"], ["birth", "2024-01-01"], ["sex", "未知"], ["coat_length", "unknown"], ["neutered", "未知"]][Symbol.iterator](); } },
    scrollTo() {}, setTimeout() {},
  };
  vm.createContext(context);
  vm.runInContext(fs.readFileSync("app.js", "utf8") + "\nglobalThis.probe = { refresh, go, getState: () => state };", context);
  await context.probe.refresh();
  assert.match(app.innerHTML, /给猫咪起个名字/);
  assert.match(app.innerHTML, /id="profile-form"/);
  await form.onsubmit({ preventDefault() {}, target: {} });
  assert.equal(context.probe.getState().cat?.id, "first-cat");
  assert.match(app.innerHTML, /豆包/);
  assert.match(app.innerHTML, /拍照观察/);
  assert.equal(toast.textContent, "欢迎 豆包 来到 PetMind！以后一起温柔守护它");
});

test("returning to a cat ignores an older request for the same cat", async () => {
  const requests = [];
  const app = { innerHTML: "" };
  const context = {
    window: { PetMindUI: UI },
    document: { querySelector(selector) { return selector === "#app" ? app : null; }, querySelectorAll() { return []; } },
    PetMindAPI: class {
      ensureSession() { return new Promise(() => {}); }
      analyses(catId) { return new Promise(resolve => requests.push({ catId, resolve })); }
      summary(catId) { return Promise.resolve({ cat_id: catId }); }
    },
    scrollTo() {}, setTimeout() {},
  };
  vm.createContext(context);
  vm.runInContext(fs.readFileSync("app.js", "utf8") + "\nglobalThis.probe = { loadCatData, selectCat, getState: () => state };", context);
  const state = context.probe.getState();
  state.cats = [{ id: "cat-1", name: "豆包" }, { id: "cat-2", name: "橘子" }];
  state.cat = state.cats[0];
  const oldLoad = context.probe.loadCatData("cat-1");
  const switchAway = context.probe.selectCat("cat-2");
  const switchBack = context.probe.selectCat("cat-1");
  const rows = id => ({ items: [{ id, status: "queued", created_at: "2026-10-03T00:00:00Z" }], next_cursor: null });
  requests[2].resolve(rows("newest-cat-1"));
  await switchBack;
  requests[1].resolve(rows("cat-2-record"));
  await switchAway;
  requests[0].resolve(rows("outdated-cat-1"));
  await oldLoad;
  assert.equal(state.cat.id, "cat-1");
  assert.equal(state.records[0].id, "newest-cat-1");
});
