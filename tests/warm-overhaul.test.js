// Warm overhaul guarantees: human-age delight, curated breeds, clean cat payloads,
// joyful + persistent cat creation, and a boot that can never hang on "准备中".
const assert = require("node:assert/strict");
const fs = require("node:fs");
const test = require("node:test");
const vm = require("node:vm");
const UI = require("../ui-kit.js");

const settle = () => new Promise(resolve => setImmediate(resolve));

/* ------------------------------------------------------------ human age */
test("catHumanAge follows the AAHA/AAFP feline life-stage chart", () => {
  const expected = { 1: 1, 2: 3, 3: 4, 4: 6, 5: 8, 6: 10, 9: 13, 12: 15, 18: 20, 24: 24, 36: 28, 60: 36, 84: 44, 144: 64 };
  for (const [months, human] of Object.entries(expected)) assert.equal(UI.catHumanAge(Number(months)), human, `${months} months`);
  assert.equal(UI.catHumanAge(7), 11); // interpolated between 6m≈10 and 9m≈13
  for (const bad of [null, undefined, "", -1, NaN, "abc"]) assert.equal(UI.catHumanAge(bad), null);
});

test("six life stages each get a personalised, warm comment", () => {
  const cases = [[3, "奶猫期", /奶糖 还是奶呼呼的幼儿园小团子/], [8, "幼猫成长期", /初中生/], [24, "活力青年期", /大学生/],
    [60, "优雅壮年期", /职场精英猫/], [96, "温柔熟龄期", /熟龄时光/], [144, "珍贵老年期", /相当于人类 64 岁的温柔岁月/]];
  for (const [months, title, comment] of cases) {
    const info = UI.catAgeInsight(months, "奶糖");
    assert.equal(info.stage.title, title);
    assert.match(info.comment, comment);
    assert.doesNotMatch(info.comment, /\{name\}|\{humanAge\}/);
  }
  assert.match(UI.catAgeInsight(2, "  ").comment, /^小家伙/);
  assert.equal(UI.formatCatAge(30), "2 岁 6 个月");
  assert.equal(UI.formatCatAge(5), "5 个月");
  assert.equal(UI.formatCatAge(36), "3 岁");
});

test("the human-age card and pill render the surprise, and escape the name", () => {
  const card = UI.humanAgeCard({ ageMonths: 36, name: "<奶茶>" });
  assert.match(card, /相当于人类约 <em class="pm-num">28<\/em> 岁/);
  assert.match(card, /优雅壮年期/);
  assert.match(card, /&lt;奶茶&gt;/);
  assert.doesNotMatch(card, /<奶茶>/);
  assert.match(UI.humanAgeCard({}), /is-empty/);
  assert.match(UI.humanAgePill(36), /3 岁 · 人类约 28 岁/);
  assert.equal(UI.humanAgePill(null), "");
});

test("monthsSince handles birthdays, invalid dates and the future", () => {
  const now = new Date(2026, 11, 11);
  assert.equal(UI.monthsSince("2023-12-11", now), 36);
  assert.equal(UI.monthsSince("2023-12-12", now), 35);
  assert.equal(UI.monthsSince("2027-01-01", now), null);
  assert.equal(UI.monthsSince("2023-02-30", now), null);
  assert.equal(UI.monthsSince("", now), null);
});

/* ------------------------------------------------------- breeds & coats */
test("breed picker offers the curated chips plus a 其他 custom input", () => {
  const html = UI.breedPicker({ value: "" });
  const chips = [...html.matchAll(/data-breed="([^"]+)"/g)].map(m => m[1]);
  assert.deepEqual(chips, ["英国短毛猫", "美国短毛猫", "布偶猫", "橘猫", "狸花猫", "三花猫", "奶牛猫", "金渐层", "银渐层", "暹罗猫", "缅因猫", "加菲猫", "无毛猫", "苏格兰折耳猫", "德文卷毛猫", "中华田园猫", "其他"]);
  assert.match(html, /class="pm-input pm-breed-custom"[^>]*hidden/);
  const picked = UI.breedPicker({ value: "布偶猫" });
  assert.match(picked, /is-selected" data-breed="布偶猫" aria-pressed="true"/);
  assert.match(picked, /name="breed" value="布偶猫"/);
  const custom = UI.breedPicker({ value: "孟加拉豹猫" });
  assert.match(custom, /is-selected" data-breed="其他" aria-pressed="true"/);
  assert.match(custom, /name="breed_custom"[^>]*value="孟加拉豹猫"/);
  assert.doesNotMatch(custom, /pm-breed-custom"[^>]*hidden/);
  assert.match(custom, /name="breed" value="其他"/);
});

test("breed and coat colour pre-match the illustrated avatar", () => {
  assert.equal(UI.coatKey("", "橘猫"), "ginger");
  assert.equal(UI.coatKey("", "布偶猫"), "cream");
  assert.equal(UI.coatKey("", "奶牛猫"), "tuxedo");
  assert.equal(UI.coatKey("", "三花猫"), "calico");
  assert.equal(UI.coatKey("纯黑", "橘猫"), "black"); // explicit coat wins over breed
  assert.equal(UI.coatKey("grey", ""), "grey"); // legacy stored keys keep working
  assert.equal(UI.coatKey("", ""), "ginger");
  for (const { coat } of UI.CAT_BREEDS.filter(b => b.coat)) assert.match(UI.avatar({ coat }), /<svg/);
  assert.match(UI.catPortrait({ coat: "calico" }), /#E09A5B/);
});

/* ------------------------------------------------------------ app harness */
function loadApp({ cats = [], ensureSession, createCat, updateCat, capabilities, timers = "noop", storage } = {}) {
  const app = { innerHTML: "" };
  const toast = { textContent: "", classes: new Set(), classList: { add(c) { toast.classes.add(c); }, remove(c) { toast.classes.delete(c); }, toggle(c, on) { on ? toast.classes.add(c) : toast.classes.delete(c); } } };
  const calls = { create: [], update: [] };
  const store = storage || new Map();
  const context = {
    window: { PetMindUI: UI },
    document: { querySelector: s => (s === "#app" ? app : s === "#toast" ? toast : null), querySelectorAll: () => [] },
    localStorage: { getItem: k => (store.has(k) ? store.get(k) : null), setItem: (k, v) => store.set(k, String(v)), removeItem: k => store.delete(k) },
    PetMindAPI: class {
      constructor() { this.tokens = { user_id: "u1", user_kind: "guest" }; }
      ensureSession() { return ensureSession ? ensureSession() : Promise.resolve(this.tokens); }
      cats() { return Promise.resolve(cats.slice()); }
      consents() { return Promise.resolve({ training_consent: false }); }
      capabilities() { return capabilities ? capabilities() : Promise.resolve({ provider: "local-vision" }); }
      analyses() { return Promise.resolve({ items: [], next_cursor: null }); }
      summary(catId) { return Promise.resolve({ cat_id: catId, total_observations: 0 }); }
      createCat(body) { calls.create.push(body); if (createCat) return createCat(body); const saved = { ...body, id: "new-" + cats.length, created_at: new Date().toISOString() }; cats.push(saved); return Promise.resolve(saved); }
      updateCat(id, body) { calls.update.push([id, body]); if (updateCat) return updateCat(id, body); const cat = cats.find(c => c.id === id); Object.assign(cat, body); return Promise.resolve({ ...cat }); }
    },
    FormData: class { constructor(form) { this.entries = Object.entries(form?.fields || {}); } [Symbol.iterator]() { return this.entries[Symbol.iterator](); } },
    scrollTo() {},
    setTimeout: typeof timers === "function" ? timers : timers === "fast" ? (fn, ms) => { if (ms >= 1000) setImmediate(fn); return 1; } : () => 0,
    clearTimeout() {},
  };
  vm.createContext(context);
  vm.runInContext(fs.readFileSync("app.js", "utf8") + `
globalThis.probe = { refresh, go, render, pmCatPayload, pmSaveProfile, pmReconnect, pmCatAgeMonths, catFrom, today: pmTodayPage, me: pmMePage, profile: pmProfile,
  getState: () => state, getPage: () => page, setProfileCat: id => { profileCatId = id; } };`, context);
  return { app, toast, calls, store, probe: context.probe };
}
const form = fields => ({ fields });

test("cat payloads never send empty strings, NaN or fractional ages to FastAPI", () => {
  const { probe } = loadApp();
  const now = new Date(2026, 11, 11);
  const created = probe.pmCatPayload({ name: "  奶茶 ", sex: "female", age_mode: "age", age_years: "3", age_month: "", birth: "", breed: "布偶猫", breed_custom: "", coat_color: "", coat_length: "unknown", neutered: "unknown", weight: "", condition: " ", surgery: "" }, { creating: true, now });
  assert.deepEqual(JSON.parse(JSON.stringify(created.errors)), {});
  assert.deepEqual(JSON.parse(JSON.stringify(created.body)), { name: "奶茶", sex: "female", age_months: 36, breed: "布偶猫", coat_length: "unknown" });
  for (const value of Object.values(created.body)) { assert.notEqual(value, ""); assert.ok(!Number.isNaN(value)); }

  const custom = probe.pmCatPayload({ name: "豹豹", age_mode: "age", age_years: "", age_month: "5", breed: "其他", breed_custom: "孟加拉豹猫", weight: "4,5" }, { now });
  assert.equal(custom.body.age_months, 5);
  assert.equal(custom.body.breed, "孟加拉豹猫");
  assert.equal(custom.body.weight_kg, 4.5);

  const edited = probe.pmCatPayload({ name: "奶茶", age_mode: "birth", birth: "2023-12-01", weight: "", breed: "", coat_color: "" }, { creating: false, now });
  assert.equal(edited.body.birth_date, "2023-12-01");
  assert.equal(edited.body.age_months, null);
  assert.equal(edited.body.weight_kg, null); // editing clears with null, never ""
  assert.equal(edited.body.breed, null);

  assert.match(probe.pmCatPayload({ name: "", age_years: "1" }, { now }).errors.name, /名字/);
  assert.match(probe.pmCatPayload({ name: "a", age_mode: "age", age_years: "", age_month: "" }, { now }).errors.age, /几岁/);
  assert.match(probe.pmCatPayload({ name: "a", age_mode: "age", age_years: "1", age_month: "13" }, { now }).errors.age, /0–11/);
  assert.match(probe.pmCatPayload({ name: "a", age_mode: "birth", birth: "2027-01-01" }, { now }).errors.age, /晚于今天/);
  assert.match(probe.pmCatPayload({ name: "a", age_years: "1", weight: "abc" }, { now }).errors.weight, /体重/);
  assert.match(probe.pmCatPayload({ name: "a", age_years: "1", weight: "45" }, { now }).errors.weight, /体重/);
  assert.equal(probe.pmCatPayload({ name: "a", age_years: "0", age_month: "0" }, { now }).body.age_months, 0); // a newborn is valid
});

test("the inline quick-create card shows the breed picker and human-age surprise", async () => {
  const { app, probe } = loadApp();
  await probe.refresh(); await settle();
  assert.match(app.innerHTML, /给猫咪起个名字/);
  assert.match(app.innerHTML, /data-breed="布偶猫"/);
  assert.match(app.innerHTML, /name="age_years"/);
  assert.match(app.innerHTML, /name="age_month"/);
  assert.match(app.innerHTML, /type="date"/);
  assert.match(app.innerHTML, /人类年龄小惊喜/);
  assert.match(app.innerHTML, /type="submit"/);
  assert.doesNotMatch(app.innerHTML, /正在为你准备/);
});

test("creating a cat updates state at once, selects it, celebrates and remembers it", async () => {
  const { app, toast, calls, store, probe } = loadApp();
  await probe.refresh();
  await probe.pmSaveProfile({ preventDefault() {}, target: form({ name: "奶茶", age_mode: "age", age_years: "3", age_month: "", breed: "布偶猫", sex: "female", weight: "" }) });
  assert.equal(calls.create.length, 1);
  assert.equal(calls.create[0].age_months, 36);
  assert.ok(!("weight_kg" in calls.create[0]));
  const state = probe.getState();
  assert.equal(state.cat.name, "奶茶");
  assert.equal(state.cats.length, 1);
  assert.equal(probe.getPage(), "today");
  assert.equal(toast.textContent, "欢迎 奶茶 来到 PetMind！以后一起温柔守护它");
  assert.ok(toast.classes.has("is-celebrate"));
  assert.equal(store.get("petmind-selected-cat"), state.cat.id);
  assert.match(app.innerHTML, /3 岁 · 人类约 28 岁/);
  assert.match(app.innerHTML, /拍照观察/);
});

test("a second cat from 我的, then editing the first, keeps both and selection survives reload", async () => {
  const cats = [{ id: "c1", name: "奶茶", age_months: 36, sex: "female", breed: "布偶猫", created_at: new Date().toISOString() }];
  const storage = new Map();
  const { app, calls, probe } = loadApp({ cats, storage });
  await probe.refresh();
  probe.go("me");
  probe.go("new-cat");
  assert.match(probe.profile(), /新增猫咪档案/);
  assert.match(probe.profile(), /data-coat-pick="橘色"/);
  await probe.pmSaveProfile({ preventDefault() {}, target: form({ name: "大橘", age_mode: "age", age_years: "12", age_month: "0", breed: "橘猫", coat_color: "", weight: "6.2" }) });
  assert.equal(calls.create[0].weight_kg, 6.2);
  assert.deepEqual(probe.getState().cats.map(c => c.name), ["奶茶", "大橘"]);
  assert.equal(probe.getState().cat.name, "大橘");
  assert.match(UI.humanAgeCard({ ageMonths: 144, name: "大橘" }), /人类约 <em class="pm-num">64<\/em> 岁/);

  probe.go("me");
  probe.setProfileCat("c1");
  probe.go("profile");
  assert.match(probe.profile(), /编辑 奶茶 的档案/);
  assert.match(probe.profile(), /id="delete-cat"/);
  await probe.pmSaveProfile({ preventDefault() {}, target: form({ name: "奶茶", age_mode: "age", age_years: "3", age_month: "0", breed: "布偶猫", weight: "4.8" }) });
  assert.equal(calls.update[0][0], "c1");
  assert.equal(calls.update[0][1].weight_kg, 4.8);
  assert.equal(probe.getPage(), "me");
  assert.equal(probe.getState().cats.find(c => c.id === "c1").weight, "4.8");
  assert.equal(probe.catFrom({ id: "d", name: "d", weight_kg: "4.80" }).weight, "4.8"); // FastAPI Decimal strings display cleanly
  assert.equal(probe.getState().cat.name, "大橘"); // editing does not hijack the current cat
  assert.match(app.innerHTML, /人类约 28 岁/);

  // "Reload": a fresh app with the same storage comes back to the last chosen cat.
  const again = loadApp({ cats, storage });
  await again.probe.refresh();
  assert.equal(again.probe.getState().cat.name, "大橘");
});

test("an API rejection shows a specific message and leaves the form usable", async () => {
  const { toast, probe } = loadApp({ createCat: () => Promise.reject(Object.assign(new Error("x"), { status: 422, detail: [{ loc: ["body", "weight_kg"], msg: "too big" }] })) });
  await probe.refresh();
  await probe.pmSaveProfile({ preventDefault() {}, target: form({ name: "奶茶", age_years: "3" }) });
  assert.match(toast.textContent, /没能保存：体重需要在 0.1–30 kg 之间/);
  assert.equal(probe.getState().cats.length, 0);
  // the guard is released: a second try goes through
  await probe.pmSaveProfile({ preventDefault() {}, target: form({ name: "奶茶", age_years: "3" }) });
});

test("validation blocks blank names before any request", async () => {
  const { toast, calls, probe } = loadApp();
  await probe.refresh();
  await probe.pmSaveProfile({ preventDefault() {}, target: form({ name: "  ", age_years: "3" }) });
  assert.equal(calls.create.length, 0);
  assert.match(toast.textContent, /起个名字/);
});

test("age grows from the saved anchor, and birthdays win over stored months", () => {
  const { probe } = loadApp();
  const now = new Date(2026, 11, 11);
  assert.equal(probe.pmCatAgeMonths(probe.catFrom({ id: "a", name: "a", age_months: 36, updated_at: "2025-12-11T00:00:00Z" }), now), 48);
  assert.equal(probe.pmCatAgeMonths(probe.catFrom({ id: "b", name: "b", age_months: 5, birth_date: "2023-12-11" }), now), 36);
  assert.equal(probe.pmCatAgeMonths(probe.catFrom({ id: "c", name: "c" }), now), null);
});

/* ------------------------------------------------------------------- boot */
test("a hung backend never leaves 观察 stuck on 准备中: timeout → warm recovery → retry works", async () => {
  let hang = true;
  const { app, probe } = loadApp({ timers: "fast", ensureSession: () => (hang ? new Promise(() => {}) : Promise.resolve()) });
  const running = probe.refresh();
  assert.match(app.innerHTML, /正在为你准备观察空间/);
  await running;
  assert.doesNotMatch(app.innerHTML, /正在为你准备观察空间/);
  assert.match(app.innerHTML, /暂时没连上本地健康服务，点一下重试就好~/);
  assert.match(app.innerHTML, /id="retry-connect"/);
  assert.doesNotMatch(app.innerHTML, /无法连接服务/);
  hang = false;
  await probe.pmReconnect();
  assert.doesNotMatch(app.innerHTML, /暂时没连上/);
  assert.match(app.innerHTML, /给猫咪起个名字/);
});

test("a cold, slow capabilities call never holds back first paint, and lands quietly later", async () => {
  let releaseCaps;
  const caps = new Promise(resolve => { releaseCaps = resolve; });
  // Only the short first-paint grace timer elapses; the 20s refresh timeout never does.
  const { app, probe } = loadApp({ timers: (fn, ms) => { if (ms < 5000) setImmediate(fn); return 1; }, capabilities: () => caps });
  await probe.refresh();
  assert.equal(probe.getState().loaded, true);
  assert.equal(probe.getState().loadError, null);
  assert.match(app.innerHTML, /给猫咪起个名字/);
  assert.doesNotMatch(app.innerHTML, /正在为你准备观察空间|暂时没连上/);
  assert.equal(probe.getState().capabilities, null);
  releaseCaps({ provider: "local-vision", browse_only: true });
  await settle(); await settle();
  assert.equal(probe.getState().capabilities.browse_only, true);
});

test("a failed capabilities call does not turn the whole app into the recovery card", async () => {
  const { app, probe } = loadApp({ timers: "fast", capabilities: () => Promise.reject(new Error("boom")) });
  await probe.refresh();
  assert.equal(probe.getState().loadError, null);
  assert.match(app.innerHTML, /给猫咪起个名字/);
});

test("an unreachable backend shows the recovery card with friendly copy", async () => {
  const { app, probe } = loadApp({ ensureSession: () => Promise.reject(Object.assign(new TypeError("fetch failed"), { status: 0, detail: "network_unreachable" })) });
  await probe.refresh();
  assert.match(app.innerHTML, /暂时没连上本地健康服务/);
  assert.match(app.innerHTML, /网络断开，或电脑上的 PetMind 服务还没启动/);
  assert.equal(probe.getState().loaded, true);
});

test("the 观察 header greets by time of day with the cat's name", () => {
  assert.equal(UI.dayGreeting(7, "奶茶").title, "早安");
  assert.equal(UI.dayGreeting(10, "奶茶").title, "上午好");
  assert.match(UI.dayGreeting(10, "奶茶").line, /今天也和奶茶一起，留心它藏起来的小情绪/);
  assert.equal(UI.dayGreeting(14).title, "午后暖阳");
  assert.equal(UI.dayGreeting(18).title, "傍晚好");
  assert.equal(UI.dayGreeting(23).title, "夜深了");
  assert.equal(UI.dayGreeting(2).title, "夜深了");
});
