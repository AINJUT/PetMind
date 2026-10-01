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
  vm.runInContext(fs.readFileSync("app.js", "utf8") + "\nglobalThis.probe = { recordFrom, table, resultPage, setRecords: value => state.records = value, setResult: value => result = value };", context);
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
