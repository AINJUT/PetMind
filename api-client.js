(function () {
  const TOKEN_KEY = "petmind-session-v1";
  const defaultBase = `${location.protocol}//${location.hostname}:8000`;

  class APIError extends Error {
    constructor(message, status, detail) { super(message); this.status = status; this.detail = detail; }
  }

  class PetMindAPI {
    constructor(baseURL = window.PETMIND_API_BASE || defaultBase) {
      this.baseURL = baseURL.replace(/\/$/, "");
      this.tokens = this.readTokens();
      this.refreshPromise = null;
    }
    readTokens() { try { return JSON.parse(localStorage.getItem(TOKEN_KEY)) || null; } catch (_) { return null; } }
    saveTokens(tokens) { this.tokens = tokens; tokens ? localStorage.setItem(TOKEN_KEY, JSON.stringify(tokens)) : localStorage.removeItem(TOKEN_KEY); }
    async ensureSession() {
      if (this.tokens?.access_token) {
        try { await this.request("/api/v1/cats", {}, false); return this.tokens; }
        catch (error) { if (error.status !== 401) throw error; }
      }
      if (this.tokens?.refresh_token) {
        const session = this.tokens;
        try { return await this.refresh(); }
        catch (error) {
          if (error.status !== 401 || this.tokens !== session) throw error;
          this.saveTokens(null);
        }
      }
      const tokens = await this.request("/api/v1/sessions/guest", { method: "POST" }, false);
      this.saveTokens(tokens); return tokens;
    }
    async refresh() {
      if (this.refreshPromise) return this.refreshPromise;
      const session = this.tokens;
      if (!session?.refresh_token) throw new APIError("登录状态已失效", 401);
      this.refreshPromise = (async () => {
        const tokens = await this.request("/api/v1/sessions/refresh", {
          method: "POST", body: JSON.stringify({ refresh_token: session.refresh_token }),
        }, false);
        if (this.tokens !== session) throw new APIError("账户已切换，请重新操作", 409);
        this.saveTokens(tokens);
        return tokens;
      })();
      try { return await this.refreshPromise; }
      finally { this.refreshPromise = null; }
    }
    async request(path, options = {}, retry = true) {
      const headers = new Headers(options.headers || {});
      if (options.body && !(options.body instanceof Blob) && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
      if (this.tokens?.access_token && !headers.has("Authorization")) headers.set("Authorization", `Bearer ${this.tokens.access_token}`);
      const session = this.tokens;
      const response = await fetch(path.startsWith("http") ? path : this.baseURL + path, { ...options, headers });
      if (response.status === 401 && retry && this.tokens?.refresh_token) {
        if (session?.user_id !== this.tokens.user_id) throw new APIError("账户已切换，请重新操作", 409);
        // Another request may already have rotated the token while this one was in flight.
        if (headers.get("Authorization") === `Bearer ${this.tokens.access_token}`) await this.refresh();
        return this.request(path, options, false);
      }
      if (!response.ok) {
        let detail = response.statusText;
        try { detail = (await response.json()).detail || detail; } catch (_) {}
        throw new APIError(typeof detail === "string" ? detail : JSON.stringify(detail), response.status, detail);
      }
      return response.status === 204 ? null : response.json();
    }
    cats() { return this.request("/api/v1/cats"); }
    capabilities() { return this.request("/api/v1/capabilities", {}, false); }
    normalizeCat(body) {
      return { ...body,
        coat_color: body.coat_color || null,
        coat_length: body.coat_length || null,
        neutered: body.neutered === "yes" ? true : body.neutered === "no" ? false : null };
    }
    createCat(body) { return this.request("/api/v1/cats", { method: "POST", body: JSON.stringify(this.normalizeCat(body)) }); }
    updateCat(id, body) { return this.request(`/api/v1/cats/${id}`, { method: "PATCH", body: JSON.stringify(this.normalizeCat(body)) }); }
    deleteCat(id) { return this.request(`/api/v1/cats/${id}`, { method: "DELETE" }); }
    consents() { return this.request("/api/v1/me/consents"); }
    updateConsent(value) { return this.request("/api/v1/me/consents", { method: "PATCH", body: JSON.stringify({ training_consent: value }) }); }
    summary(catId) { return this.request(`/api/v1/cats/${catId}/home-summary`); }
    trend(catId, days) { return this.request(`/api/v1/cats/${catId}/trend?days=${days}`); }
    analyses(catId, cursor = "", state = "") {
      const query = new URLSearchParams({ cat_id: catId, limit: "100" });
      if (cursor) query.set("cursor", cursor); if (state) query.set("status", state);
      return this.request(`/api/v1/analyses?${query}`);
    }
    analysis(id) { return this.request(`/api/v1/analyses/${id}`); }
    feedback(id, body) { const payload = { ...body, note: body.note ?? body.notes ?? null }; delete payload.notes; return this.request(`/api/v1/analyses/${id}/feedback`, { method: "PUT", body: JSON.stringify(payload) }); }
    async deleteAnalysis(item) {
      await this.request(`/api/v1/analyses/${item.id}`, { method: "DELETE" });
      try { await this.request(`/api/v1/media/${item.media_id}`, { method: "DELETE" }); } catch (_) {}
    }
    async uploadMedia(file, catId, externalProcessing = false) {
      const bytes = await file.arrayBuffer();
      const hash = await crypto.subtle.digest("SHA-256", bytes);
      const sha256 = Array.from(new Uint8Array(hash), byte => byte.toString(16).padStart(2, "0")).join("");
      const media = await this.request("/api/v1/media/reservations", { method: "POST", body: JSON.stringify({ cat_id: catId, content_type: file.type || "image/jpeg", byte_size: file.size, sha256, usage_scope: "analysis_only", consent_granted: true, policy_version: externalProcessing ? "vision-external-v1" : "P0-2026-09", consent_source: "web" }) });
      const upload = await fetch(media.upload.url, { method: media.upload.method, headers: new Headers(media.upload.headers || {}), body: file });
      if (!upload.ok) throw new APIError("照片上传失败", upload.status, await upload.text());
      await this.request(`/api/v1/media/${media.id}/complete`, { method: "POST" });
      return media;
    }
    async previewLandmarks(file, catId, box) {
      const media = await this.uploadMedia(file, catId);
      return this.request(`/api/v1/media/${media.id}/landmarks`, { method: "POST", body: JSON.stringify({ box }) });
    }
    async uploadAndAnalyze(file, catId, scenario, externalProcessing = false) {
      const media = await this.uploadMedia(file, catId, externalProcessing);
      const payload = { cat_id: catId, media_id: media.id, client_request_id: crypto.randomUUID() };
      if (scenario) payload.demo_scenario = scenario;
      const analysis = await this.request("/api/v1/analyses", { method: "POST", body: JSON.stringify(payload) });
      return this.pollAnalysis(analysis.id);
    }
    async pollAnalysis(id) {
      let latest;
      for (let index = 0; index < 30; index += 1) {
        latest = await this.analysis(id);
        if (["succeeded", "unable", "failed", "cancelled"].includes(latest.status)) return latest;
        await new Promise(resolve => setTimeout(resolve, 700));
      }
      return latest;
    }
    register(email, password) { return this.auth("/api/v1/auth/register", email, password); }
    login(email, password) { return this.auth("/api/v1/auth/login", email, password); }
    upgrade(email, password) { return this.auth("/api/v1/auth/upgrade", email, password); }
    async auth(path, email, password) { const tokens = await this.request(path, { method: "POST", body: JSON.stringify({ email, password }) }); this.saveTokens(tokens); return tokens; }
    async logout() { try { await this.request("/api/v1/sessions/current", { method: "DELETE" }); } finally { this.saveTokens(null); } }
    async deleteAccount() { await this.request("/api/v1/me", { method: "DELETE", headers: { "X-Confirm-Delete": "DELETE" } }); this.saveTokens(null); }
  }
  window.PetMindAPI = PetMindAPI; window.PetMindAPIError = APIError;
})();
