(function () {
  const TOKEN_KEY = "petmind-session-v1";
  const defaultBase = `${location.protocol}//${location.hostname}:8000`;
  const REQUEST_TIMEOUT_MS = 15_000;
  const LONG_REQUEST_TIMEOUT_MS = 90_000;

  class APIError extends Error {
    constructor(message, status, detail) { super(message); this.status = status; this.detail = detail; }
  }

  class PetMindAPI {
    constructor(baseURL = (window.PETMIND_API_BASE === undefined || window.PETMIND_API_BASE === null)
      ? defaultBase
      : window.PETMIND_API_BASE) {
      // An empty base is intentional: the web server proxies the API on this
      // page's origin. It must never fall back to an unreachable loopback URL.
      this.baseURL = String(baseURL).replace(/\/+$/, "");
      this.tokens = this.readTokens();
      this.refreshPromise = null;
    }
    readTokens() { try { return JSON.parse(localStorage.getItem(TOKEN_KEY)) || null; } catch (_) { return null; } }
    saveTokens(tokens) { this.tokens = tokens; tokens ? localStorage.setItem(TOKEN_KEY, JSON.stringify(tokens)) : localStorage.removeItem(TOKEN_KEY); }
    async ensureSession({ createGuest = true } = {}) {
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
      if (!createGuest) return null;
      return this.guest();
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
    requestURL(path) {
      if (/^https?:\/\//i.test(path)) return path;
      return this.baseURL + (path.startsWith("/") ? path : `/${path}`);
    }
    timeoutFor(path, explicitTimeout) {
      if (explicitTimeout != null) return explicitTimeout;
      return /\/api\/v1\/(?:analyses(?:\/|$)|media\/(?:quality-check|reservations|[^/]+\/landmarks))/i.test(path)
        ? LONG_REQUEST_TIMEOUT_MS
        : REQUEST_TIMEOUT_MS;
    }
    async fetchWithTimeout(url, options = {}, timeoutMs = LONG_REQUEST_TIMEOUT_MS) {
      const controller = typeof AbortController === "function" ? new AbortController() : null;
      const callerSignal = options.signal;
      let timedOut = false;
      const relayAbort = () => controller?.abort();
      if (callerSignal && controller) {
        if (callerSignal.aborted) controller.abort();
        else callerSignal.addEventListener("abort", relayAbort, { once: true });
      }
      const timer = controller ? setTimeout(() => { timedOut = true; controller.abort(); }, timeoutMs) : null;
      try {
        return await fetch(url, controller ? { ...options, signal: controller.signal } : options);
      } catch (error) {
        if (timedOut && error?.name === "AbortError") throw new APIError("请求超时，请检查网络后重试。", 408, "timeout");
        if (error?.name === "TypeError") throw new APIError("无法连接观察服务，请检查服务启动及网络状态。本次未自动重试；连接中断不代表模型服务未收到请求，请先查看历史记录。", 0, "network_unreachable");
        throw error;
      } finally {
        if (timer !== null) clearTimeout(timer);
        if (callerSignal && controller) callerSignal.removeEventListener("abort", relayAbort);
      }
    }
    async request(path, options = {}, retry = true) {
      const { responseType, timeoutMs, signal: callerSignal, ...fetchOptions } = options;
      const headers = new Headers(options.headers || {});
      if (options.body && !(options.body instanceof Blob) && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
      if (this.tokens?.access_token && !headers.has("Authorization")) headers.set("Authorization", `Bearer ${this.tokens.access_token}`);
      const session = this.tokens;
      const controller = typeof AbortController === "function" ? new AbortController() : null;
      let timedOut = false;
      const relayAbort = () => controller?.abort();
      if (callerSignal && controller) {
        if (callerSignal.aborted) controller.abort();
        else callerSignal.addEventListener("abort", relayAbort, { once: true });
      }
      const timer = controller ? setTimeout(() => { timedOut = true; controller.abort(); }, this.timeoutFor(path, timeoutMs)) : null;
      try {
        const requestOptions = controller ? { ...fetchOptions, headers, signal: controller.signal } : { ...fetchOptions, headers };
        const response = await fetch(this.requestURL(path), requestOptions);
        if (response.status === 401 && retry && this.tokens?.refresh_token) {
          if (session?.user_id !== this.tokens.user_id) throw new APIError("Account changed; please retry.", 409);
          // Another request may already have rotated the token while this one was in flight.
          if (headers.get("Authorization") === `Bearer ${this.tokens.access_token}`) await this.refresh();
          return this.request(path, options, false);
        }
        if (!response.ok) {
          let detail = response.statusText;
          try { detail = (await response.json()).detail || detail; } catch (_) {}
          throw new APIError(typeof detail === "string" ? detail : JSON.stringify(detail), response.status, detail);
        }
        return response.status === 204 ? null : responseType === "blob" ? response.blob() : response.json();
      } catch (error) {
        if (error instanceof APIError) throw error;
        if (timedOut && error?.name === "AbortError") throw new APIError("请求超时，请检查网络后重试。", 408, "timeout");
        if (error?.name === "TypeError") throw new APIError("无法连接观察服务，请检查服务启动及网络状态。本次未自动重试；连接中断不代表模型服务未收到请求，请先查看历史记录。", 0, "network_unreachable");
        throw error;
      } finally {
        if (timer !== null) clearTimeout(timer);
        if (callerSignal && controller) callerSignal.removeEventListener("abort", relayAbort);
      }
    }
    cats() { return this.request("/api/v1/cats"); }
    async guest() {
      const tokens = await this.request("/api/v1/sessions/guest", { method: "POST" }, false);
      this.saveTokens(tokens);
      return tokens;
    }
    getCat(id) { return this.request(`/api/v1/cats/${id}`); }
    capabilities() { return this.request("/api/v1/capabilities", {}, false); }
    normalizeCat(body) {
      const normalized = { ...body };
      if (Object.prototype.hasOwnProperty.call(body, "sex")) {
        const sex = typeof body.sex === "string" ? body.sex.trim() : body.sex;
        normalized.sex = ({ "男": "male", "男孩": "male", "男孩子": "male", "公": "male", male: "male",
          "女": "female", "女孩": "female", "女孩子": "female", "母": "female", female: "female",
          "未知": "unknown", unknown: "unknown" })[sex] ?? (sex || "unknown");
      }
      if (Object.prototype.hasOwnProperty.call(body, "coat_color")) normalized.coat_color = body.coat_color || null;
      if (Object.prototype.hasOwnProperty.call(body, "coat_length")) normalized.coat_length = body.coat_length || null;
      if (Object.prototype.hasOwnProperty.call(body, "neutered")) {
        normalized.neutered = ["yes", "true", "已绝育", "是"].includes(body.neutered) ? true
          : ["no", "false", "未绝育", "否"].includes(body.neutered) ? false
            : ["", "unknown", "未知"].includes(body.neutered) ? null : body.neutered;
      }
      return normalized;
    }
    createCat(body) { return this.request("/api/v1/cats", { method: "POST", body: JSON.stringify(this.normalizeCat(body)) }); }
    updateCat(id, body) { return this.request(`/api/v1/cats/${id}`, { method: "PATCH", body: JSON.stringify(this.normalizeCat(body)) }); }
    deleteCat(id) { return this.request(`/api/v1/cats/${id}`, { method: "DELETE" }); }
    consents() { return this.request("/api/v1/me/consents"); }
    updateConsent(value) { return this.request("/api/v1/me/consents", { method: "PATCH", body: JSON.stringify({ training_consent: value }) }); }
    summary(catId) { return this.request(`/api/v1/cats/${catId}/home-summary`); }
    homeSummary() { return this.request("/api/v1/home-summary"); }
    getTrends(catId, days = 30) { return this.request(`/api/v1/cats/${catId}/trends?days=${days}`); }
    trend(catId, days) { return this.getTrends(catId, days); }
    analyses(catId, cursor = "", state = "") {
      const query = new URLSearchParams({ cat_id: catId, limit: "100" });
      if (cursor) query.set("cursor", cursor); if (state) query.set("status", state);
      return this.request(`/api/v1/analyses?${query}`);
    }
    mediaImage(id) { return this.request(`/api/v1/media/${id}/image`, {responseType: "blob"}); }
    exportObservation(id) { return this.request(`/api/v1/analyses/${id}/export`); }
    analysis(id) { return this.request(`/api/v1/analyses/${id}`); }
    feedback(id, body) {
      const payload = { ...body, note: body.note ?? body.notes ?? null, vet_visit: body.vet_visit ?? "skip" };
      delete payload.notes;
      return this.request(`/api/v1/analyses/${id}/feedback`, { method: "PUT", body: JSON.stringify(payload) });
    }
    qualityCheck(input) {
      if (typeof input === "string") {
        return this.request("/api/v1/media/quality-check", { method: "POST", body: JSON.stringify({ media_id: input }) });
      }
      if (input instanceof Blob) {
        return this.request("/api/v1/media/quality-check", {
          method: "POST", headers: { "Content-Type": input.type || "image/jpeg" }, body: input,
        });
      }
      throw new TypeError("qualityCheck expects a media ID or image Blob/File");
    }
    trackEvent(event_name, { cat_id = null, analysis_id = null, metadata = null } = {}) {
      return this.request("/api/v1/events", { method: "POST", body: JSON.stringify({ event_name, cat_id, analysis_id, metadata }) });
    }
    getEventsSummary() { return this.request("/api/v1/events/summary"); }
    async deleteAnalysis(item) {
      await this.request(`/api/v1/analyses/${item.id}`, { method: "DELETE" });
      // The backend transaction queues both the original and training copies.
    }
    reserveMedia(file, catId, externalProcessing = false, trainingAllowed = false) {
      return this.createReservation(file, catId, externalProcessing, trainingAllowed);
    }
    async createReservation(file, catId, externalProcessing = false, trainingAllowed = false) {
      const bytes = await file.arrayBuffer();
      const hash = await crypto.subtle.digest("SHA-256", bytes);
      const sha256 = Array.from(new Uint8Array(hash), byte => byte.toString(16).padStart(2, "0")).join("");
      return this.request("/api/v1/media/reservations", { method: "POST", body: JSON.stringify({
        cat_id: catId, content_type: file.type || "image/jpeg", byte_size: file.size, sha256,
        usage_scope: trainingAllowed ? "training_opt_in" : "analysis_only",
        training_policy_version: trainingAllowed ? "pilot-training-v1" : undefined,
        consent_granted: true,
        policy_version: externalProcessing ? "vision-external-v1" : "P0-2026-09",
        consent_source: "web",
      }) });
    }
    async uploadReservedMedia(media, file) {
      const upload = await this.fetchWithTimeout(media.upload.url, {
        method: media.upload.method, headers: new Headers(media.upload.headers || {}), body: file,
      });
      if (!upload.ok) throw new APIError("照片上传失败", upload.status, await upload.text());
      return this.request("/api/v1/media/" + media.id + "/complete", { method: "POST" });
    }
    submitAnalysis({ catId, mediaId, scenario, forceReanalysis = false }) {
      const payload = { cat_id: catId, media_id: mediaId, client_request_id: crypto.randomUUID() };
      if (forceReanalysis) payload.force_reanalysis = true;
      if (scenario) payload.demo_scenario = scenario;
      return this.request("/api/v1/analyses", { method: "POST", body: JSON.stringify(payload) });
    }
    deleteMedia(id) { return this.request(`/api/v1/media/${id}`, { method: "DELETE" }); }
    async uploadMedia(file, catId, externalProcessing = false, trainingAllowed = false) {
      const bytes = await file.arrayBuffer();
      const hash = await crypto.subtle.digest("SHA-256", bytes);
      const sha256 = Array.from(new Uint8Array(hash), byte => byte.toString(16).padStart(2, "0")).join("");
      const media = await this.request("/api/v1/media/reservations", { method: "POST", body: JSON.stringify({ cat_id: catId, content_type: file.type || "image/jpeg", byte_size: file.size, sha256, usage_scope: trainingAllowed?"training_opt_in":"analysis_only", training_policy_version:trainingAllowed?"pilot-training-v1":undefined, consent_granted: true, policy_version: externalProcessing ? "vision-external-v1" : "P0-2026-09", consent_source: "web" }) });
      const upload = await this.fetchWithTimeout(media.upload.url, { method: media.upload.method, headers: new Headers(media.upload.headers || {}), body: file });
      if (!upload.ok) throw new APIError("照片上传失败", upload.status, await upload.text());
      await this.request(`/api/v1/media/${media.id}/complete`, { method: "POST" });
      return media;
    }
    async previewLandmarks(file, catId, box) {
      const media = await this.uploadMedia(file, catId);
      return this.request(`/api/v1/media/${media.id}/landmarks`, { method: "POST", body: JSON.stringify({ box }) });
    }
    async uploadAndAnalyze(file, catId, scenario, externalProcessing = false, trainingAllowed = false, forceReanalysis = false) {
      const media = await this.uploadMedia(file, catId, externalProcessing, trainingAllowed);
      const payload = { cat_id: catId, media_id: media.id, client_request_id: crypto.randomUUID() };
      if(forceReanalysis)payload.force_reanalysis=true;
      if (scenario) payload.demo_scenario = scenario;
      const analysis = await this.request("/api/v1/analyses", { method: "POST", body: JSON.stringify(payload) });
      return this.pollAnalysis(analysis.id);
    }
    async pollAnalysis(id, maxAttempts = 80) {
      let latest;
      for (let index = 0; index < maxAttempts; index += 1) {
        latest = await this.analysis(id);
        if (["succeeded", "unable", "failed", "cancelled"].includes(latest.status)) return latest;
        const delay = index < 10 ? 700 : index < 30 ? 1200 : 2000;
        await new Promise(resolve => setTimeout(resolve, delay));
      }
      return latest;
    }
    pilotStatus() { return this.request("/api/v1/pilot"); }
    claimPilot(code) { return this.request("/api/v1/pilot/claim",{method:"POST",body:JSON.stringify({code})}); }
    register(email, password, invite_code) { return this.auth("/api/v1/auth/register", email, password, invite_code); }
    login(email, password) { return this.auth("/api/v1/auth/login", email, password); }
    upgrade(email, password, invite_code) { return this.auth("/api/v1/auth/upgrade", email, password, invite_code); }
    async auth(path, email, password, invite_code) { const tokens = await this.request(path, { method: "POST", body: JSON.stringify({ email, password, invite_code }) }); this.saveTokens(tokens); return tokens; }
    async logout() { try { await this.request("/api/v1/sessions/current", { method: "DELETE" }); } finally { this.saveTokens(null); } }
    async deleteAccount() { await this.request("/api/v1/me", { method: "DELETE", headers: { "X-Confirm-Delete": "DELETE" } }); this.saveTokens(null); }
  }
  window.PetMindAPI = PetMindAPI; window.PetMindAPIError = APIError;
})();
