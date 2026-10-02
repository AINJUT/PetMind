const assert = require("node:assert/strict");
const fs = require("node:fs");
const test = require("node:test");
const vm = require("node:vm");

test("browser API flow sends audited consent and reaches a terminal result", async () => {
  const calls = [];
  const responses = [
    { id: "media-1", upload: { url: "http://upload", method: "PUT", headers: {} } },
    null,
    { id: "analysis-1" },
    { id: "analysis-1", status: "queued" },
    { id: "analysis-1", status: "unable", failure_code: "image_quality_low" },
  ];
  const context = {
    window: {},
    location: { protocol: "http:", hostname: "localhost" },
    localStorage: { getItem() { return null; }, setItem() {}, removeItem() {} },
    Headers,
    Blob,
    crypto,
    setTimeout: callback => callback(),
    fetch: async (url, options = {}) => {
      calls.push({ url, options });
      const payload = responses.shift();
      return {
        ok: true,
        status: payload === null ? 204 : 200,
        async json() { return payload; },
        async text() { return ""; },
      };
    },
  };
  vm.createContext(context);
  vm.runInContext(fs.readFileSync("api-client.js", "utf8"), context);
  const api = new context.window.PetMindAPI("http://api");
  api.tokens = { access_token: "token" };
  const file = new Blob([Buffer.from("image")], { type: "image/jpeg" });
  Object.defineProperty(file, "name", { value: "cat.jpg" });
  await api.uploadAndAnalyze(file, "cat-1", "unable");
  const reservation = calls.find(call => String(call.url).endsWith("/api/v1/media/reservations"));
  const body = JSON.parse(reservation.options.body);
  assert.equal(body.consent_granted, true);
  assert.equal(body.policy_version, "P0-2026-09");
  assert.equal(body.consent_source, "web");
});

test("editing a cat profile preserves coat color and coat length", () => {
  const context = {
    window: {}, location: { protocol: "http:", hostname: "localhost" },
    localStorage: { getItem() { return null; } }, Headers, Blob,
  };
  vm.createContext(context);
  vm.runInContext(fs.readFileSync("api-client.js", "utf8"), context);
  const api = new context.window.PetMindAPI("http://api");
  const payload = api.normalizeCat({ name: "豆包", coat_color: "橘色", coat_length: "short" });
  assert.equal(payload.coat_color, "橘色");
  assert.equal(payload.coat_length, "short");
});
