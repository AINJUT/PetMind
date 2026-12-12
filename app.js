/*!
 * PetMind app shell · 完全体 information architecture.
 *
 * Three destinations, identical on desktop rail and mobile tab bar:
 *   观察 (today)   cat header + today status + ONE capture CTA; capture → inline
 *                  quality check → analyzing → result is a single stepped flow.
 *   记录 (records) history + 7/30/90/全部 trends + individual baseline in one hub.
 *   我的 (me)      cats (the only edit/delete location), account, privacy &
 *                  consent, weekly stats, model & service status, disclaimer.
 *
 * Rendering helpers come from ui-kit.js (window.PetMindUI). All demo / simulation
 * copy is gated behind isDemo(); with a real model nothing demo-related renders.
 */
const $ = s => document.querySelector(s), api = new PetMindAPI();
const UI = (typeof window !== "undefined" && window.PetMindUI) || globalThis.PetMindUI;

/* ------------------------------------------------------------------ state */
const emptyState = () => ({cats:[],cat:null,records:[],nextCursor:null,training:false,summary:null,capabilities:null,pilot:null,eventsSummary:null,loaded:false,loadError:null});
let state = emptyState(), page = "today", resultOrigin = "today", profileNew = false;
let photo = "", photoFile = null, result = null, busy = false, loadingMore = false, catLoadId = 0, forceReanalysis = false, scenario = "low";
let pmQuality = null, pmQualityLoading = false, pmCameraStream = null, pmFlowDone = false;
let pmAnalysisStep = 0, pmAnalysisFrac = 0, pmAnalyzingActive = false, pmCurrentAnalysis = null, pmCaptureTraining = false, pmAnalysisConsent = false, pmOpened = false;
let pmRange = 30, pmTrendData = null, pmHistoryRisk = "", pmHistoryStatus = "";
// Cat profile editor: which cat is being edited, an in-progress draft that survives re-renders, and a double-submit guard.
let profileCatId = null, pmCatDraft = null, pmSavingCat = false;
// Boot lifecycle: a slow-connection hint and a hard timeout so "准备中" can never spin forever.
let pmBootSlow = false, pmRefreshing = null;
const PM_BOOT_SLOW_MS = 6000, PM_CAPS_FIRST_PAINT_MS = 1200, PM_REFRESH_TIMEOUT_MS = 20000, PM_SELECTED_CAT_KEY = "petmind-selected-cat";
const pmCaptureChecks = {cat:false,frontal:false,eyes:false,ears:false,muzzle:false,sharp:false,light:false};

function setPhotoUrl(next) {
  if (photo && photo.startsWith("blob:") && typeof URL !== "undefined" && typeof URL.revokeObjectURL === "function") URL.revokeObjectURL(photo);
  photo = next;
}
function resetCapture() {
  pmStopCamera(); setPhotoUrl(""); photoFile = null; pmQuality = null; pmQualityLoading = false; pmFlowDone = false; forceReanalysis = false;
  Object.keys(pmCaptureChecks).forEach(key => { pmCaptureChecks[key] = false; });
}
function clearPrivateDraft() {
  state = emptyState(); setPhotoUrl(""); photoFile = null; forceReanalysis = false; result = null; busy = false;
  pmQuality = null; pmTrendData = null; pmCurrentAnalysis = null; pmFlowDone = false; pmAnalysisConsent = false; pmCaptureTraining = false; catLoadId++;
}

/* ----------------------------------------------------------- formatting */
const esc = v => String(v ?? "").replace(/[&<>"']/g, c => ({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#39;"}[c]));
const pmDate = value => { try { const text = value ? new Date(value).toLocaleString("zh-CN",{month:"2-digit",day:"2-digit",hour:"2-digit",minute:"2-digit"}) : "时间未知"; return text === "Invalid Date" ? "时间未知" : text; } catch (_) { return "时间未知"; } };
const pmClock = value => { try { const text = new Date(value).toLocaleTimeString("zh-CN",{hour:"2-digit",minute:"2-digit"}); return text === "Invalid Date" ? "时间未知" : text; } catch (_) { return "时间未知"; } };
const pmIcon = (name, size = 20) => UI?.icon ? UI.icon(name,{size}) : "";
let pmToastTimer = null;
function toast(message, kind = "") {
  const node = $("#toast");
  if (!node) return;
  node.textContent = message;
  node.classList?.toggle?.("is-celebrate", kind === "celebrate");
  if (kind === "celebrate" && typeof node.insertAdjacentHTML === "function") {
    const paw = UI?.pawIcon ? UI.pawIcon({size:16}) : "";
    node.insertAdjacentHTML("afterbegin",`<span class="pm-toast-sparkle" aria-hidden="true"><i>${paw}</i><i>${pmIcon("heart",14)}</i><i>${pmIcon("sparkle",14)}</i></span>`);
  }
  node.classList?.add("show");
  if (pmToastTimer && typeof clearTimeout === "function") clearTimeout(pmToastTimer);
  pmToastTimer = setTimeout(() => node.classList?.remove("show"), kind === "celebrate" ? 3600 : 2800);
}
const pmStore = {
  get(key) { try { return typeof localStorage !== "undefined" ? localStorage.getItem(key) : null; } catch (_) { return null; } },
  set(key, value) { try { if (typeof localStorage !== "undefined") value == null ? localStorage.removeItem(key) : localStorage.setItem(key, value); } catch (_) {} },
};
function pmWithTimeout(promise, ms) {
  return new Promise((resolve, reject) => {
    let settled = false;
    const timer = setTimeout(() => { if (settled) return; settled = true; reject(Object.assign(new Error("连接超时"),{status:0,detail:"request_timeout"})); }, ms);
    Promise.resolve(promise).then(value => { if (settled) return; settled = true; if (timer && typeof clearTimeout === "function") clearTimeout(timer); resolve(value); },
      error => { if (settled) return; settled = true; if (timer && typeof clearTimeout === "function") clearTimeout(timer); reject(error); });
  });
}

const riskLabels = {low:"观察信号较少",medium:"有值得关注的信号",high:"观察信号较明显",unable:"无法判断"};
const analysisStatusLabels = {queued:"排队中",dispatching:"提交中",processing:"处理中",awaiting_provider:"等待模型服务",failed:"处理失败",cancelled:"已取消"};
const pilotErrorHints = {local_browse_only:"当前仅浏览模式，暂不能提交新分析。",same_photo_analysis_pending:"同一照片正在分析，请到「记录」查看进度。",pilot_invitation_required:"请先使用邀请注册或激活试用。",pilot_registered_account_required:"请先登录受邀账户。",invalid_or_used_invitation:"邀请码无效、已使用或与邮箱不匹配。",pilot_window_closed:"试用期已结束，历史记录仍可查看。",pilot_paused:"试用暂时暂停，历史记录仍可查看。",pilot_not_configured:"试用尚未开放。",pilot_user_quota_exhausted:"本账户试用次数已用完。",pilot_total_quota_exhausted:"本轮试用总额度已用完。",pilot_pricing_not_verified:"费用依据尚未确认，暂停新评估。",pilot_cost_unknown:"无法确认费用，暂停新评估。",pilot_budget_insufficient:"试用预算不足，暂停新评估。",image_expired:"原图已过期，请重新拍摄。",
  network_unreachable:"可能是网络断开，或电脑上的 PetMind 服务还没启动，确认一下再点重试~",request_timeout:"服务响应有点慢，稍等片刻再点重试就好~"};
const err = e => pilotErrorHints[e?.detail] || ({401:"登录状态已失效",403:"没有操作权限",409:"当前状态不允许此操作",422:"填写内容不完整",429:"操作过于频繁，请稍后再试"}[e?.status] || e?.message || "服务暂时不可用");
const observationFailureHints = {
  face_not_present:"未找到清晰猫脸，请让猫咪面部进入画面。",
  face_angle_invalid:"面部角度较大，请尽量从正面拍摄。",
  image_blurry:"照片模糊，请对焦后重新拍摄。",
  brightness_invalid:"光线不足或过亮，请使用柔和、均匀的光线。",
  evaluation_deadline_exceeded:"本次评估超过2分钟，未取得结果，不扣用户次数。可主动重试。",
  face_occluded:"面部受到遮挡，请完整拍到双耳、眼睛和口鼻。",
  eyes_not_visible:"眼睛未清晰露出，请调整拍摄角度。",
  ears_not_visible:"耳朵未完整入镜，请稍微拉远镜头。",
  muzzle_not_visible:"口鼻未清晰露出，请避免遮挡。",
  out_of_distribution:"当前照片超出模型适用范围，本次无法判断。",
  image_quality_low:"照片质量不足以可靠分析，请在柔和光线下重新拍摄正脸。",
};
const analysisFailureHints = {
  provider_auth_failed:"看图服务鉴权失败，请管理员检查后台 API 密钥和访问权限。",
  provider_not_configured:"看图服务尚未配置，请管理员填写后台模型和密钥。",
  external_consent_required:"本次照片缺少外部 AI 处理授权，请重新上传并确认授权。",
  provider_incomplete:"看图服务返回内容不完整，本次未生成观察结果，请稍后重新发起。",
  provider_refused:"看图服务未能分析这张照片，请换一张清晰的猫咪照片。",
  provider_contract_invalid:"看图服务返回格式不符合要求，本次未生成观察结果。",
  provider_unavailable:"看图服务暂不可用，请稍后再试；持续失败时请管理员检查服务配置与额度。",
  provider_timeout:"模型服务响应超时，本次任务未产生健康观察结论。可稍后重新发起观察。",
  storage_unavailable:"照片读取暂时不可用，请稍后重试。",
  internal_error:"后台处理发生内部异常，本次未生成观察结果，请稍后重试。",
};

/* ---------------------------------------------------------------- mapping */
const catFrom = c => c && ({id:c.id,name:c.name,birth:c.birth_date,birth_date:c.birth_date ?? null,age_months:c.age_months ?? null,breed:c.breed || "",coat:[c.coat_color,c.coat_length].filter(Boolean).join(" · "),coat_color:c.coat_color || "",coat_length:c.coat_length || "unknown",weight:c.weight_kg == null || c.weight_kg === "" || !Number.isFinite(Number(c.weight_kg)) ? "" : String(Number(c.weight_kg)),sex:({male:"男孩子",female:"女孩子",unknown:"未知"}[c.sex] || "未知"),neutered:c.neutered == null || c.neutered === "unknown" ? "未知" : c.neutered === true || c.neutered === "yes" ? "已绝育" : "未绝育",condition:c.chronic_conditions || "",surgery:c.recent_surgery || "",chronic_conditions:c.chronic_conditions ?? null,recent_surgery:c.recent_surgery ?? null,created_at:c.created_at || null,updated_at:c.updated_at || null,raw:c});
/** The cat's age today in whole months: from birth_date, else age_months grown since the profile was last saved. */
function pmCatAgeMonths(cat, now = new Date()) {
  if (!cat) return null;
  const fromBirth = cat.birth_date && UI?.monthsSince ? UI.monthsSince(cat.birth_date, now) : null;
  if (fromBirth != null) return fromBirth;
  const base = cat.age_months == null || cat.age_months === "" ? NaN : Number(cat.age_months);
  if (!Number.isFinite(base) || base < 0) return null;
  const anchor = new Date(cat.updated_at || cat.created_at || "");
  const grown = Number.isNaN(anchor.getTime()) ? 0 : Math.max(0, (now.getFullYear() - anchor.getFullYear()) * 12 + (now.getMonth() - anchor.getMonth()) - (now.getDate() < anchor.getDate() ? 1 : 0));
  return Math.floor(base) + grown;
}
const pmCatCoat = cat => UI?.coatKey ? UI.coatKey(cat?.coat_color, cat?.breed) : (cat?.coat_color || "ginger");
const recordFrom = a => ({raw:a,id:a.id,media_id:a.media_id,date:a.created_at,status:a.status,failure:a.failure_code,
  risk:a.status === "unable" ? "unable" : a.status === "succeeded" ? a.risk_level : null,
  fgsSummary:a.fgs_summary || null,observation:a.observation || null,observationSummary:a.observation_summary || null,explanation:a.explanation || null,
  scores:a.fgs ? [a.fgs.ear_score,a.fgs.orbital_score,a.fgs.muzzle_score,a.fgs.whisker_score,a.fgs.head_score] : null,
  confidence:a.confidence == null ? null : Math.round(a.confidence * 100),quality:a.quality_score == null ? "—" : a.quality_score,
  trace:a.provider_trace_id || null,contract:a.contract_version || null,cacheSource:a.cache_source_id || null,sourceCompleted:a.source_completed_at || null,
  imageExpired:a.image_expired || false,model:a.model_version || "reserved",dataset:a.dataset_version || "reserved",simulated:a.simulated === true,feedback:a.feedback || null});
const pmRecord = recordFrom;

/** The single demo gate: a simulated record, or (without a record) the contract-demo provider. */
function isDemo(record) {
  if (record) return record.simulated === true;
  return state.capabilities?.provider === "contract-demo";
}
const isTerminal = row => ["succeeded","unable"].includes(row?.status);
const recordLabel = r => analysisStatusLabels[r.status] || (isDemo(r) ? "演示记录" : r.observation ? (!r.observation.image_usable || r.observationSummary?.scorable_count === 0 ? "无法判断" : r.observationSummary?.total == null ? "部分观察" : r.observationSummary.action === "contact_vet" ? "建议咨询兽医" : "AI 观察参考") : riskLabels[r.risk]) || "等待结果";
const pmQualityTier = score => UI?.qualityTier ? UI.qualityTier(score) : (Number(score) >= 80 ? "pass" : Number(score) >= 60 ? "caution" : "reject");
const pmRisk = risk => UI?.normalizeRisk ? UI.normalizeRisk(risk) : (["low","medium","high"].includes(risk) ? risk : "unable");
const pmQualityKeys = ["face_present","face_angle","blur","brightness","occlusion","eyes_visible","ears_visible","muzzle_visible"];
// QUALITY_DIMS is an array of {key,label}: map by its .key (Object.keys would yield "0".."7").
function pmDimensions(checks = {}, score = null) {
  const names = Array.isArray(UI?.QUALITY_DIMS) ? UI.QUALITY_DIMS.map(dim => dim.key) : pmQualityKeys;
  const tier = pmQualityTier(score);
  const stateOf = value => UI?.qualityState ? UI.qualityState(value,tier) : value === true ? "ok" : value === false ? "fail" : tier === "pass" ? "ok" : "warn";
  return Object.fromEntries(names.map(key => [key, stateOf((checks || {})[key])]));
}
function pmSafeTrack(eventName, payload = {}) {
  if (typeof api.trackEvent !== "function") return;
  Promise.resolve(api.trackEvent(eventName, payload)).catch(() => {});
}
function pmEventForAnalysis(row) {
  const ids = {cat_id:row.raw?.cat_id || state.cat?.id,analysis_id:row.id};
  if (row.status === "unable") pmSafeTrack("analysis_uncertain", ids);
  if (row.status === "succeeded") {
    pmSafeTrack("analysis_success", ids);
    if (["low","medium","high"].includes(row.risk)) pmSafeTrack("risk_" + row.risk, ids);
  }
}

/* ------------------------------------------------------------ data flow */
async function loadCatData(catId) {
  const loadId = ++catLoadId;
  const [list, summary] = await Promise.all([api.analyses(catId), api.summary(catId)]);
  if (state.cat?.id !== catId || loadId !== catLoadId) return;
  state.records = (list.items || []).map(recordFrom);
  state.nextCursor = list.next_cursor;
  state.summary = summary;
}
async function refresh(options = {createGuest:true}) {
  const generation = catLoadId;
  let account;
  // Only the first-load skeleton gets a "still connecting" hint; it never blocks.
  const slowTimer = !state.loaded ? setTimeout(() => { if (!state.loaded) { pmBootSlow = true; render(); } }, PM_BOOT_SLOW_MS) : null;
  try {
    const applied = await pmWithTimeout((async () => {
      await api.ensureSession(options);
      account = api.tokens?.user_id;
      const pilot = typeof api.pilotStatus === "function" ? Promise.resolve().then(() => api.pilotStatus()).catch(() => null) : Promise.resolve(null);
      // Model capabilities can take seconds on a cold backend (lazy model load). They only
      // decorate the page, so they never hold back first paint: apply them when they land.
      const capsRequest = Promise.resolve().then(() => api.capabilities());
      capsRequest.then(capabilities => {
        if (account !== api.tokens?.user_id) return;
        state.capabilities = capabilities || {};
        if (state.loaded) render();
      }, () => {});
      const capsInTime = Promise.race([capsRequest.catch(() => null), new Promise(resolve => setTimeout(() => resolve(null), PM_CAPS_FIRST_PAINT_MS))]);
      const [cats, consent, , pilotStatus] = await Promise.all([api.cats(), api.consents(), capsInTime, pilot]);
      if (generation !== catLoadId || account !== api.tokens?.user_id) return false;
      const selectedId = state.cat?.id || pmStore.get(PM_SELECTED_CAT_KEY);
      state.cats = (cats || []).map(catFrom);
      state.cat = state.cats.find(cat => cat.id === selectedId) || state.cats[0] || null;
      state.training = Boolean(consent?.training_consent);
      state.pilot = pilotStatus;
      state.loadError = null;
      if (state.cat) await loadCatData(state.cat.id);
      else { state.records = []; state.nextCursor = null; state.summary = null; }
      // A late answer after the timeout already showed the recovery card: recover on screen by itself.
      if (state.loaded && state.loadError) { state.loadError = null; render(); }
      return true;
    })(), PM_REFRESH_TIMEOUT_MS);
    if (!applied || account !== api.tokens?.user_id) return;
    state.loaded = true; state.loadError = null;
    if (!pmOpened) { pmOpened = true; pmSafeTrack("app_open"); }
  } catch (error) {
    if ((generation !== catLoadId && state.loaded) || (account && account !== api.tokens?.user_id)) return;
    state.loaded = true; state.loadError = err(error);
    // With no cat on screen the recovery card already says it; otherwise a gentle toast is enough.
    if (state.cat) toast("暂时没连上服务，内容可能不是最新的~ " + err(error));
  } finally {
    if (slowTimer && typeof clearTimeout === "function") clearTimeout(slowTimer);
    // Whatever happened, the first-load skeleton must resolve into content or the recovery card.
    pmBootSlow = false;
    render();
  }
}
/** Retry from the recovery card: one in-flight reconnect at a time, skeleton while it runs. */
function pmReconnect() {
  if (pmRefreshing) return pmRefreshing;
  state.loadError = null; state.loaded = false; pmBootSlow = false; render();
  pmRefreshing = refresh().finally(() => { pmRefreshing = null; if (!state.loaded) { state.loaded = true; render(); } });
  return pmRefreshing;
}
async function selectCat(catId) {
  const cat = state.cats.find(item => item.id === catId);
  if (!cat || cat.id === state.cat?.id) return;
  state.cat = cat; state.records = []; state.nextCursor = null; state.summary = null; result = null;
  pmStore.set(PM_SELECTED_CAT_KEY, cat.id);
  pmTrendData = null; resetCapture();
  if (page === "result") page = resultOrigin;
  render();
  try { await loadCatData(catId); if (state.cat?.id === catId) { render(); if (page === "records") pmLoadTrends(); } } catch (error) { toast(err(error)); }
}
async function loadMore() {
  if (loadingMore || !state.cat || !state.nextCursor) return;
  loadingMore = true;
  const catId = state.cat.id, cursor = state.nextCursor;
  try {
    const next = await api.analyses(catId, cursor);
    if (state.cat?.id !== catId || state.nextCursor !== cursor) return;
    const seen = new Set(state.records.map(row => row.id));
    state.records = state.records.concat((next.items || []).map(recordFrom).filter(row => !seen.has(row.id)));
    state.nextCursor = next.next_cursor;
    render();
  } catch (error) { toast(err(error)); }
  finally { loadingMore = false; }
}
async function pmLoadTrends() {
  if (!state.cat || typeof api.getTrends !== "function") return;
  // `0` is the API's explicit all-history trend range; it is intentionally
  // distinct from the 90-day view so the "全部" control changes the chart too.
  const catId = state.cat.id, days = pmRange === "all" ? 0 : pmRange;
  try {
    const data = await api.getTrends(catId, days);
    if (state.cat?.id === catId && (pmRange === "all" ? 0 : pmRange) === days) { pmTrendData = data; if (page === "records") render(); }
  } catch (error) { if (page === "records") toast(err(error)); }
}
async function pmLoadSettings() {
  if (typeof api.getEventsSummary !== "function") return;
  try { state.eventsSummary = await api.getEventsSummary(); if (page === "me") render(); } catch (_) {}
}

/* --------------------------------------------------------------- routing */
// Legacy and deep-link names all land on one of the three destinations.
const pmRoutes = {home:"today",today:"today",scan:"today",capture:"today",quality:"today",analyzing:"today",history:"records",trend:"records",records:"records",settings:"me",me:"me",profile:"profile","new-cat":"profile",result:"result"};
function go(target) {
  const next = pmRoutes[target] || "today";
  profileNew = target === "new-cat";
  if (target === "new-cat" || next !== "profile") profileCatId = null;
  if (target === "new-cat" || next !== "profile") pmCatDraft = null;
  if (next === "result" && page !== "result") resultOrigin = ["records","me","profile"].includes(page) ? "records" : "today";
  page = next;
  closeSheet();
  if (target === "scan" || target === "capture") { pmSafeTrack("start_scan", {cat_id:state.cat?.id}); if (pmFlowDone) resetCapture(); }
  if (page === "records") { pmSafeTrack(target === "trend" ? "open_trend" : "open_history", {cat_id:state.cat?.id}); pmLoadTrends(); }
  if (page === "me") pmLoadSettings();
  render();
  if (typeof scrollTo === "function") scrollTo(0,0);
}
const pmActiveNav = () => page === "result" ? resultOrigin : page === "profile" ? "me" : page;

/* ----------------------------------------------------- shared fragments */
const pmEyebrows = {today:"OBSERVATION JOURNAL",records:"HEALTH DIARY · 健康日记",me:"STUDIO CONSOLE · 猫咪画册",profile:"PORTRAIT CARD · 档案",result:"CASE NOTE · 观察手记"};
function pmTop(title, subtitle = "", eyebrow = "") {
  const mark = UI?.logo ? UI.logo({size:28,className:"pm-topbar__mark"}) : "";
  const brow = eyebrow || pmEyebrows[page] || "PETMIND JOURNAL";
  const stamp = UI?.seasonStamp ? `<span class="pm-masthead__stamp">${esc(UI.seasonStamp())}</span>` : "";
  const sprig = UI?.botanicalSprig ? UI.botanicalSprig({className:"pm-masthead__sprig",size:72}) : "";
  return `<header class="pm-topbar"><div class="pm-topbar__brand">${mark}<span class="pm-topbar__title">PetMind</span></div></header><div class="pm-page-head pm-masthead"><div class="pm-masthead__text"><span class="pm-editorial-eyebrow">${esc(brow)}</span><h1>${title}</h1>${subtitle ? `<p>${subtitle}</p>` : ""}${stamp}</div>${sprig}</div>`;
}
function pmEmpty(title, body, cta = "", compact = false, gypsy = "") {
  // A resting 立绘 (e.g. the hammock cat) can replace the line illustration on calm, empty screens.
  const painted = gypsy ? pmArt(gypsy,{frame:"wide",className:"pm-empty__art",lazy:true}) : "";
  const art = painted || (UI?.illustration ? UI.illustration("empty") : "");
  return `<div class="pm-empty${compact ? " pm-empty--compact" : ""}${painted ? " pm-empty--painted" : ""}">${art}<h3>${title}</h3><p>${body}</p>${cta}</div>`;
}
function pmAvatar(cat, size = "lg") {
  return UI?.avatar ? UI.avatar({coat:pmCatCoat(cat),size,name:cat?.name || "猫"}) : `<span class="pm-avatar pm-avatar--${size}">${esc(cat?.name?.slice(0,1) || "猫")}</span>`;
}
// Legacy rows may still hold an avatar key ("ginger") as their colour: never show that raw key to people.
const pmCoatLabel = value => { const found = (UI?.CAT_COATS || []).find(item => item.coat === value); return found ? found.label : value; };
const pmCatMeta = cat => [cat?.breed || "待完善品种", pmCoatLabel(cat?.coat_color), ({short:"短毛",long:"长毛"})[cat?.coat_length]].filter(Boolean).join(" · ");
// Bohemian caravan 立绘: purely decorative companions, never interactive, never data-bound.
const pmArt = (key, opts = {}) => UI?.gypsyArt ? UI.gypsyArt(key, opts) : "";
const pmSticker = (key, opts = {}) => UI?.gypsySticker ? UI.gypsySticker(key, opts) : "";
const pmAgePill = cat => UI?.humanAgePill ? UI.humanAgePill(pmCatAgeMonths(cat)) : "";
function pmPortraitCard() {
  if (!state.cat) return "";
  const note = UI?.dailyNote ? UI.dailyNote() : "";
  const badge = pmSticker("grooming",{className:"pm-caravan-slip__badge"});
  const slip = UI?.caravanSlip ? `<p class="pm-caravan-slip${badge ? " has-badge" : ""}">${badge}<em>今日旅车小签</em><span>${esc(UI.caravanSlip())}</span></p>` : "";
  // Above the fold on every reload: decode synchronously so the arch is never momentarily blank.
  const art = pmArt("hero",{frame:"arch",className:"pm-caravan-hero__art",eager:true});
  return `<section class="pm-portrait-card${art ? " pm-caravan-hero" : ""}" aria-label="今日肖像"><div class="pm-caravan-hero__text"><span class="pm-editorial-eyebrow">DAILY PORTRAIT · 今日肖像</span>${pmCatHeader()}${note ? `<p class="pm-portrait-card__note"><em>今日小记</em>${esc(note)}</p>` : ""}${slip}</div>${art}</section>`;
}
function pmCareTipCard() {
  if (!UI?.careTip) return "";
  const tip = UI.careTip();
  const tea = pmSticker("tea",{className:"pm-care-tip__sticker"});
  return `<section class="pm-card pm-care-tip${tea ? " has-sticker" : ""}" aria-label="今日照护灵感">${tea}<div class="pm-care-tip__copy"><div class="pm-care-tip__head"><span class="pm-editorial-eyebrow">今日照护灵感</span>${UI.botanicalSprig ? UI.botanicalSprig({className:"pm-care-tip__sprig",size:44}) : ""}</div><h3 class="pm-care-tip__title">${esc(tip.title)}</h3><p class="pm-care-tip__text">${esc(tip.text)}</p></div></section>`;
}
function pmCatHeader() {
  if (!state.cat) return "";
  return UI.catHeader({name:state.cat.name,meta:state.cats.length > 1 ? `${pmCatMeta(state.cat)} · 共 ${state.cats.length} 只` : pmCatMeta(state.cat),coat:pmCatCoat(state.cat),extra:pmAgePill(state.cat)});
}
function openSheet() {
  const root = $("#modal-root");
  if (!root) return;
  root.innerHTML = UI.catSheet({cats:state.cats.map(cat => ({id:cat.id,name:cat.name,coat:pmCatCoat(cat),meta:pmCatMeta(cat)})),activeId:state.cat?.id});
  root.querySelectorAll?.("[data-cat]").forEach(button => { button.onclick = () => { closeSheet(); selectCat(button.dataset.cat); }; });
  root.querySelectorAll?.("[data-go]").forEach(button => { button.onclick = () => go(button.dataset.go); });
  const backdrop = root.querySelector?.("[data-sheet-close]");
  if (backdrop) backdrop.onclick = event => { if (event.target === backdrop) closeSheet(); };
}
function closeSheet() { const root = $("#modal-root"); if (root && /pm-sheet/.test(root.innerHTML || "")) root.innerHTML = ""; }
function pmDemoNotice() {
  return isDemo() ? `<div class="pm-notice pm-notice--amber">${pmIcon("info")}<div><strong>流程演示环境</strong>当前服务只验证上传与任务流程，不会根据照片生成健康结论。</div></div>` : "";
}
// Simulated contract-demo records must never read like a clinical risk level.
function pmRecordBadge(row) {
  if (isDemo(row)) return `<span class="pm-pill pm-pill--sample">演示记录</span>`;
  if (!isTerminal(row)) return `<span class="pm-pill pm-pill--outline">${esc(analysisStatusLabels[row.status] || "等待结果")}</span>`;
  if (row.observation && row.raw?.provider === "local-vision" && row.observation.image_usable && ["low","medium","high"].includes(row.risk) && UI?.riskBadge) return UI.riskBadge(row.risk);
  if (row.observation) return `<span class="pm-pill pm-pill--sage">${esc(recordLabel(row))}</span>`;
  return UI?.riskBadge ? UI.riskBadge(pmRisk(row.risk)) : esc(recordLabel(row));
}

/* ------------------------------------------------------- cat profile form */
const pmTodayISO = (now = new Date()) => `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2,"0")}-${String(now.getDate()).padStart(2,"0")}`;
const pmSexValue = value => ({male:"male",female:"female",unknown:"unknown",男孩子:"male",女孩子:"female",未知:"unknown"})[value] || "unknown";
const pmNeuteredValue = value => value === true || value === "yes" || value === "已绝育" ? true : value === false || value === "no" || value === "未绝育" ? false : null;
const pmText = value => { const text = String(value ?? "").trim(); return text ? text : null; };
/** Whole months from the 岁 + 月 inputs, or null when both are blank. NaN marks an invalid entry. */
function pmAgeFromParts(years, months) {
  const y = String(years ?? "").trim(), m = String(months ?? "").trim();
  if (!y && !m) return null;
  const yn = y ? Number(y) : 0, mn = m ? Number(m) : 0;
  if (!Number.isInteger(yn) || !Number.isInteger(mn) || yn < 0 || mn < 0 || mn > 11) return NaN;
  return yn * 12 + mn;
}
/**
 * Pure form → API payload. Never sends "", NaN or out-of-range values to FastAPI.
 * Returns {body, errors}; errors map a form field name to warm, specific copy.
 */
function pmCatPayload(fields = {}, {creating = true, now = new Date()} = {}) {
  const errors = {};
  const name = String(fields.name ?? "").trim();
  if (!name) errors.name = "先给猫咪起个名字吧~";
  else if (name.length > 80) errors.name = "名字最多 80 个字哦";
  const birth = String(fields.birth ?? "").trim();
  const mode = fields.age_mode === "birth" || fields.age_mode === "age" ? fields.age_mode : birth ? "birth" : "age";
  let birth_date = null, age_months = null;
  if (mode === "birth") {
    if (!birth) errors.age = "选一下它的生日，或切换到「按年龄」~";
    else if (!/^\d{4}-\d{2}-\d{2}$/.test(birth) || UI?.monthsSince?.(birth, now) == null) errors.age = birth > pmTodayISO(now) ? "生日不能晚于今天哦" : "这个日期好像不太对，再看一眼吧";
    else birth_date = birth;
  } else {
    const legacy = String(fields.age_months ?? "").trim();
    const total = fields.age_years != null || fields.age_month != null ? pmAgeFromParts(fields.age_years, fields.age_month) : legacy ? (Number.isInteger(Number(legacy)) ? Number(legacy) : NaN) : null;
    if (total == null) errors.age = "告诉我们它大概几岁吧（岁和月填一个就行）";
    else if (!Number.isInteger(total) || total < 0) errors.age = "年龄请填写整数，月份在 0–11 之间";
    else if (total > 360) errors.age = "年龄最多 30 岁哦";
    else age_months = total;
  }
  let weight_kg = null;
  const weightText = String(fields.weight ?? "").trim().replace(",", ".");
  if (weightText) {
    const weight = Number(weightText);
    if (!Number.isFinite(weight) || weight <= 0 || weight > 30) errors.weight = "体重请填写 0.1–30 之间的数字（kg）";
    else weight_kg = Math.round(weight * 100) / 100;
  }
  const breedPick = pmText(fields.breed);
  const breed = breedPick === "其他" ? pmText(fields.breed_custom) : breedPick;
  if (breed && breed.length > 100) errors.breed = "品种名称最多 100 个字";
  const coat_length = ["short","long","unknown"].includes(fields.coat_length) ? fields.coat_length : "unknown";
  const body = {name, sex:pmSexValue(fields.sex), birth_date, age_months, breed, coat_color:pmText(fields.coat_color), coat_length,
    neutered:pmNeuteredValue(fields.neutered), weight_kg, chronic_conditions:pmText(fields.condition), recent_surgery:pmText(fields.surgery)};
  // Creating: omit empty optionals entirely. Editing: send null so a cleared field is really cleared.
  if (creating) Object.keys(body).forEach(key => { if (body[key] == null) delete body[key]; });
  return {body, errors};
}
function pmCatFormValues(cat) {
  if (!cat) return {name:"",sex:"unknown",age_mode:"age",age_years:"",age_month:"",birth:"",breed:"",coat_color:"",coat_length:"unknown",neutered:"unknown",weight:"",condition:"",surgery:""};
  const months = pmCatAgeMonths(cat);
  return {name:cat.name || "",sex:pmSexValue(cat.raw?.sex || cat.sex),age_mode:cat.birth_date ? "birth" : "age",
    age_years:months == null ? "" : String(Math.floor(months / 12)),age_month:months == null ? "" : String(months % 12),birth:cat.birth_date || "",
    breed:cat.breed || "",coat_color:cat.coat_color || "",coat_length:cat.coat_length || "unknown",
    neutered:cat.raw?.neutered === true ? "yes" : cat.raw?.neutered === false ? "no" : "unknown",weight:cat.weight === "" || cat.weight == null ? "" : String(cat.weight),
    condition:cat.chronic_conditions || "",surgery:cat.recent_surgery || ""};
}
function pmFormAgeMonths(values) {
  if (values.age_mode === "birth") return values.birth && UI?.monthsSince ? UI.monthsSince(values.birth) : null;
  const total = pmAgeFromParts(values.age_years, values.age_month);
  return Number.isInteger(total) ? total : null;
}
/** One form for every create/edit path. mode: "quick" (inline on 观察) or "full" (我的 → 添加 / 编辑). */
function pmCatForm({mode = "full", cat = null} = {}) {
  const key = cat?.id || "new";
  const values = pmCatDraft?.key === key ? {...pmCatFormValues(cat), ...pmCatDraft.values} : pmCatFormValues(cat);
  const quick = mode === "quick";
  const ageMonths = pmFormAgeMonths(values);
  const coat = UI?.coatKey ? UI.coatKey(values.coat_color, values.breed === "其他" ? values.breed_custom : values.breed) : "ginger";
  const fieldErr = name => `<span class="pm-field-error" data-error-for="${name}" role="alert"></span>`;
  const seg = (name, current, options) => `<div class="pm-segmented pm-segmented--block pm-choice" role="radiogroup" data-choice="${name}">${options.map(([value,label]) => `<button type="button" role="radio" data-choice-value="${value}" aria-checked="${value === current}" class="${value === current ? "is-active" : ""}">${label}</button>`).join("")}</div><input type="hidden" name="${name}" value="${esc(current)}">`;
  const stepper = (name, value, unit, max, label) => `<div class="pm-stepper" data-stepper="${name}"><button type="button" class="pm-stepper__btn" data-step="-1" aria-label="${label}减一">−</button><input class="pm-input pm-stepper__input pm-num" name="${name}" inputmode="numeric" pattern="[0-9]*" maxlength="2" data-max="${max}" value="${esc(value)}" placeholder="0" aria-label="${label}"><span class="pm-stepper__unit">${unit}</span><button type="button" class="pm-stepper__btn" data-step="1" aria-label="${label}加一">+</button></div>`;
  const hero = `<div class="pm-cat-form__hero"><span class="pm-cat-form__avatar" data-cat-preview data-coat="${esc(coat)}">${UI?.avatar ? UI.avatar({coat,size:"xl",name:values.name || "新伙伴"}) : ""}</span><div class="pm-cat-form__who"><span class="pm-eyebrow">${quick ? "欢迎来到 PetMind" : cat ? "编辑档案" : "新的家庭成员"}</span><strong class="pm-cat-form__name" data-preview-name>${esc(values.name || (cat ? cat.name : "给猫咪起个名字吧"))}</strong><span class="pm-cat-form__sub">${quick ? "只需名字和年龄，十秒后就能开始第一次观察。" : "每次观察，都会收进它的画册。"}</span></div></div>`;
  const nameField = `<label class="pm-field"><span class="pm-label">猫咪名字 <i class=pm-req>*</i></span><input class="pm-input" name="name" maxlength="80" autocomplete="off" enterkeyhint="next" placeholder="例如：奶茶、豆包" value="${esc(values.name)}">${fieldErr("name")}</label>`;
  const breedField = `<div class="pm-field"><span class="pm-label">品种 <i class=pm-opt>点一下就好</i></span>${UI?.breedPicker ? UI.breedPicker({value:values.breed === "其他" ? values.breed_custom || "" : values.breed}) : `<input class="pm-input" name="breed" value="${esc(values.breed)}">`}${fieldErr("breed")}</div>`;
  const ageField = `<div class="pm-field pm-age-field"><div class="pm-row pm-row--between pm-age-field__head"><span class="pm-label">年龄 <i class=pm-req>*</i></span>${seg("age_mode",values.age_mode,[["age","按年龄"],["birth","按生日"]])}</div>
<div class="pm-age-panel" data-age-panel="age"${values.age_mode === "age" ? "" : " hidden"}>${stepper("age_years",values.age_years,"岁",30,"岁数")}${stepper("age_month",values.age_month,"个月",11,"月数")}</div>
<div class="pm-age-panel" data-age-panel="birth"${values.age_mode === "birth" ? "" : " hidden"}><input class="pm-input" name="birth" type="date" max="${pmTodayISO()}" value="${esc(values.birth)}" aria-label="出生日期"></div>${fieldErr("age")}
<div class="pm-age-slot" data-age-slot>${UI?.humanAgeCard ? UI.humanAgeCard({ageMonths,name:values.name}) : ""}</div></div>`;
  const sexField = `<div class="pm-field"><span class="pm-label">性别</span>${seg("sex",values.sex,[["male","男孩子"],["female","女孩子"],["unknown","不确定"]])}</div>`;
  const select = (name, label, current, options) => `<label class="pm-field"><span class="pm-label">${label}</span><select class="pm-select" name="${name}">${options.map(([value,text]) => `<option value="${value}"${value === current ? " selected" : ""}>${text}</option>`).join("")}</select></label>`;
  const text = (name, label, value, placeholder) => `<label class="pm-field"><span class="pm-label">${label} <i class=pm-opt>可选</i></span><input class="pm-input" name="${name}" maxlength="2000" value="${esc(value)}" placeholder="${placeholder}"></label>`;
  const more = `<div class="pm-field pm-span-2"><span class="pm-label">毛色 <i class=pm-opt>头像会跟着变哦</i></span>${UI?.coatPicker ? UI.coatPicker({value:values.coat_color}) : `<input class="pm-input" name="coat_color" value="${esc(values.coat_color)}">`}</div>
<div class="pm-form-grid">${select("coat_length","毛长",values.coat_length,[["unknown","不确定"],["short","短毛"],["long","长毛"]])}${select("neutered","绝育状态",values.neutered,[["unknown","不确定"],["yes","已绝育"],["no","未绝育"]])}
<label class="pm-field"><span class="pm-label">体重 <i class=pm-opt>可选</i></span><span class="pm-input-group"><input class="pm-input pm-num" name="weight" inputmode="decimal" maxlength="6" placeholder="例如：4.5" value="${esc(values.weight)}"><span class="pm-input-group__suffix">kg</span></span>${fieldErr("weight")}</label>
${text("condition","慢性疾病",values.condition,"例如：肾病、关节炎")}${text("surgery","近期手术",values.surgery,"例如：上月绝育手术")}</div>`;
  const actions = `<div class="pm-form-error" data-form-error role="alert"></div><div class="pm-cat-form__actions">${!quick && cat ? `<button type="button" class="pm-btn pm-btn--danger-soft" id="delete-cat">${pmIcon("trash",18)}删除这只猫咪</button>` : ""}<button class="pm-btn pm-btn--primary ${quick ? "pm-btn--block pm-btn--hero" : ""}" type="submit" data-cat-submit>${pmIcon(quick ? "heart" : "check",18)}${quick ? "保存并开始" : cat ? "保存修改" : "欢迎它回家"}</button></div>`;
  return `<form id="profile-form" class="pm-card pm-cat-form pm-cat-form--${quick ? "quick" : "full"}" novalidate data-cat-key="${esc(key)}">${hero}<div class="pm-cat-form__fields">${nameField}${breedField}${ageField}${sexField}${quick ? "" : more}</div>${actions}${quick ? `<p class="pm-hint">${pmIcon("lock",14)} 已为你创建匿名游客账户；毛色、体重等可以稍后在「我的」里补充。</p>` : ""}</form>`;
}
/** Read the live form into a plain object (also used to keep a draft across re-renders). */
function pmReadCatForm(form) {
  let values = {};
  try { values = Object.fromEntries(new FormData(form)); } catch (_) { values = {}; }
  return values;
}
function pmSnapshotCatForm() {
  const form = $("#profile-form");
  if (!form || !form.dataset?.catKey || typeof form.querySelector !== "function") return;
  pmCatDraft = {key:form.dataset.catKey, values:pmReadCatForm(form)};
}
/** Live interactions: chips, steppers, age ↔ birthday sync, avatar preview and the human-age card. */
function bindCatForm(form) {
  if (!form || typeof form.querySelector !== "function") return;
  const q = selector => form.querySelector(selector), qa = selector => Array.from(form.querySelectorAll(selector) || []);
  const field = name => form.elements?.[name] || q(`[name="${name}"]`);
  let lastCard = "", lastCoat = q("[data-cat-preview]")?.dataset?.coat || "";
  const update = () => {
    const values = pmReadCatForm(form);
    const name = String(values.name || "").trim();
    const preview = q("[data-preview-name]");
    if (preview) preview.textContent = name || preview.dataset.fallback || "给猫咪起个名字吧";
    const months = pmFormAgeMonths(values);
    const cardKey = `${months}|${name}`;
    const slot = q("[data-age-slot]");
    if (slot && cardKey !== lastCard) { lastCard = cardKey; slot.innerHTML = UI.humanAgeCard({ageMonths:months,name}); }
    const breed = values.breed === "其他" ? values.breed_custom : values.breed;
    const coat = UI.coatKey(values.coat_color, breed);
    const avatar = q("[data-cat-preview]");
    if (avatar && coat !== lastCoat) { lastCoat = coat; avatar.dataset.coat = coat; avatar.innerHTML = UI.avatar({coat,size:"xl",name:name || "新伙伴"}); avatar.classList.remove("is-pop"); void avatar.offsetWidth; avatar.classList.add("is-pop"); }
    pmCatDraft = {key:form.dataset.catKey, values};
  };
  const clearError = name => { const slot = q(`[data-error-for="${name}"]`); if (slot) slot.textContent = ""; const formError = q("[data-form-error]"); if (formError) formError.textContent = ""; };
  lastCard = `${pmFormAgeMonths(pmReadCatForm(form))}|${String(pmReadCatForm(form).name || "").trim()}`;
  form.addEventListener("input", event => {
    const target = event.target;
    if (target?.name === "name") clearError("name");
    if (["age_years","age_month","birth"].includes(target?.name)) clearError("age");
    if (target?.name === "weight") clearError("weight");
    if (target?.name === "birth" && target.value && UI.monthsSince) {
      const months = UI.monthsSince(target.value);
      if (months != null) { field("age_years").value = String(Math.floor(months / 12)); field("age_month").value = String(months % 12); }
    }
    if (target?.classList?.contains("pm-stepper__input")) target.value = target.value.replace(/[^0-9]/g,"").slice(0,2);
    update();
  });
  qa("[data-choice]").forEach(group => group.addEventListener("click", event => {
    const button = event.target.closest?.("[data-choice-value]");
    if (!button) return;
    const name = group.dataset.choice, value = button.dataset.choiceValue;
    group.querySelectorAll("[data-choice-value]").forEach(item => { const on = item === button; item.classList.toggle("is-active",on); item.setAttribute("aria-checked",String(on)); });
    field(name).value = value;
    if (name === "age_mode") {
      qa("[data-age-panel]").forEach(panel => { panel.hidden = panel.dataset.agePanel !== value; });
      clearError("age");
      if (value === "birth") field("birth")?.focus?.();
    }
    update();
  }));
  qa("[data-stepper]").forEach(stepper => stepper.addEventListener("click", event => {
    const button = event.target.closest?.("[data-step]");
    if (!button) return;
    const input = stepper.querySelector("input"), max = Number(input.dataset.max || 30);
    const next = Math.min(max, Math.max(0, (Number(input.value) || 0) + Number(button.dataset.step)));
    input.value = String(next); clearError("age"); update();
  }));
  const breedPicker = q("[data-breed-picker]");
  if (breedPicker) breedPicker.addEventListener("click", event => {
    const chip = event.target.closest?.("[data-breed]");
    if (!chip) return;
    const value = chip.dataset.breed, custom = breedPicker.querySelector(".pm-breed-custom");
    const wasOn = chip.classList.contains("is-selected");
    breedPicker.querySelectorAll("[data-breed]").forEach(item => { const on = item === chip && !wasOn; item.classList.toggle("is-selected",on); item.setAttribute("aria-pressed",String(on)); });
    field("breed").value = wasOn ? "" : value;
    if (custom) { custom.hidden = wasOn || value !== "其他"; if (!custom.hidden) custom.focus?.(); }
    update();
  });
  form.querySelectorAll("[data-coat-pick]").forEach(chip => chip.addEventListener("click", () => {
    const wasOn = chip.classList.contains("is-selected");
    form.querySelectorAll("[data-coat-pick]").forEach(item => { const on = item === chip && !wasOn; item.classList.toggle("is-selected",on); item.setAttribute("aria-pressed",String(on)); });
    field("coat_color").value = wasOn ? "" : chip.dataset.coatPick;
    update();
  }));
}

/* ------------------------------------------------------------ 观察 today */
function pmQuickCreate() {
  const art = pmArt("onboard",{frame:"arch"});
  const intro = art ? `<aside class="pm-onboard-art">${art}<p class="pm-onboard-art__line"><em>旅车新成员</em>每只猫咪都有属于自己的小星图。先告诉我们它的名字和年龄，就能开始第一次观察。</p></aside>` : "";
  return `<div class="pm-onboard-wrap${intro ? " pm-onboard-wrap--gypsy" : ""}">${intro}${pmCatForm({mode:"quick"})}</div>`;
}
function pmTodayStatus() {
  const summary = state.summary || {};
  const latest = summary.latest_analysis || null;
  const quality = latest?.quality_score;
  let eyebrow = "今日观察", headline = "今天还没有进行健康观察。", line = "拍一张清晰的正脸照，大约 1 分钟即可完成。";
  if (summary.observed_today && isDemo(latest || {})) { eyebrow = "今日观察 · 流程演示"; headline = "最近一次为演示记录"; line = "演示数据不生成疼痛风险结论。"; }
  else if (summary.observed_today) { eyebrow = "今日疼痛风险"; headline = UI?.riskBadge ? UI.riskBadge(pmRisk(summary.today_risk_level || latest?.risk_level),{large:true}) : ""; line = `最近分析时间：${pmDate(summary.latest_observation_at)}`; }
  const fact = (label, value, unit = "") => `<div class="pm-fact"><span class="pm-fact__label">${label}</span><strong class="pm-fact__value pm-num">${value}${unit ? `<em>${unit}</em>` : ""}</strong></div>`;
  // Unobserved today: the hammock cat naps across the top of the card, a gentle nudge rather than an alarm.
  const nap = summary.observed_today ? "" : pmArt("hammock",{frame:"wide",className:"pm-today__nap"});
  return `<section class="pm-today pm-today--status${nap ? " has-nap" : ""}">${nap}<span class="pm-eyebrow">${eyebrow}</span><div class="pm-today__headline">${headline}</div><p class="pm-today__line">${line}</p><div class="pm-today__facts">${fact("累计观察",summary.total_observations || 0,"次")}${fact("近 7 日",summary.observed_days_last_7 || 0,"天")}${fact("最近照片质量",quality == null ? "暂无" : esc(quality),quality == null ? "" : "/100")}</div></section>`;
}
function pmConsentBlock() {
  const external = Boolean(state.capabilities?.face_analysis?.observation?.external_processing);
  return `<label class="pm-consent"><input id="consent" type="checkbox" ${pmAnalysisConsent ? "checked" : ""}><span><span class="pm-consent__title">${external ? "同意交由配置的 AI 看图服务处理" : "仅用于完成此次分析"} <i class=pm-req>*</i></span><span class="pm-consent__desc">单次观察授权，不会自动用于训练。</span></span></label>` +
    (state.training ? `<p class="pm-hint">${pmIcon("check",14)} 已在「我的」中开启「允许用于改善 AI」，可随时关闭。</p>` :
      `<label class="pm-consent"><input id="training-opt-in" type="checkbox" ${pmCaptureTraining ? "checked" : ""}><span><span class="pm-consent__title">允许匿名用于改善 AI <i class=pm-opt>可选</i></span><span class="pm-consent__desc">默认关闭；可随时在「我的」中撤回。</span></span></label>`);
}
function pmServiceNotes() {
  const notes = [];
  if (state.capabilities?.browse_only) notes.push(`<div class="pm-notice pm-notice--slate">${pmIcon("info")}<div>当前服务为仅浏览模式，暂不能提交新分析；档案与记录可正常查看。</div></div>`);
  if (state.pilot?.enabled) notes.push(`<p class="pm-hint">受邀试用剩余 ${esc(state.pilot.remaining)} 次（含在途预留）。${state.pilot.open ? "合理拒判计次，技术失败不扣次。" : "暂不能发起新评估，历史记录仍可查看。"}</p>`);
  if (forceReanalysis) notes.push(`<p class="pm-hint">本次为主动重新分析。取得有效结果或合理拒判会占用一次额度。</p>`);
  return notes.join("");
}
// Once the quality gate has answered, the viewfinder banner must agree with it (never "ready" on a rejected photo).
function pmFinderChecks() {
  if (!pmQuality || pmQualityLoading || pmQualityTier(pmQuality.quality_score) !== "reject") return pmCaptureChecks;
  const q = pmQuality.quality_checks || pmQuality.checks || {};
  const map = {cat:"face_present",frontal:"face_angle",eyes:"eyes_visible",ears:"ears_visible",muzzle:"muzzle_visible",sharp:"blur",light:"brightness"};
  const checks = Object.fromEntries(Object.entries(map).map(([key,dim]) => [key,q[dim] !== false]));
  if (Object.values(checks).every(Boolean)) checks.cat = false;
  return checks;
}
const pmCannotSubmit = () => busy || Boolean(state.capabilities?.browse_only) || Boolean(state.pilot?.enabled && !state.pilot.open) || Boolean(state.capabilities?.face_analysis?.observation?.enabled && !state.capabilities.face_analysis.observation.configured);
function pmCapture() {
  if (!state.cat) return pmQuickCreate();
  const inFlow = !pmFlowDone && (photo || pmCameraStream);
  const finderChecks = inFlow ? pmFinderChecks() : {};
  const media = pmCameraStream ? `<video id="camera-preview" autoplay muted playsinline></video>` : inFlow && photo ? `<img src="${esc(photo)}" alt="待分析的猫咪照片">` : "";
  const finder = UI.captureViewfinder({checks:finderChecks,photo:media,hint:"正脸 · 双眼双耳口鼻入框",readyText:"照片已就绪"});
  const head = `<div class="pm-card__head"><div><h2 class="pm-card__title">为 ${esc(state.cat.name)} 做一次观察</h2><p class="pm-card__sub">质量检查通过后，系统自动定位猫脸与 48 个面部关键点，再完成 FGS 五项评估。</p></div></div>`;
  const input = `<input id="photo" type="file" accept="image/jpeg,image/png,image/webp" hidden>`;
  let body;
  if (pmCameraStream) {
    body = `<div class="pm-shutter-row"><button class="pm-shutter is-ready" id="take-camera-photo" data-capture-cta aria-label="拍照"><span></span></button></div><div class="pm-row pm-row--center"><button type="button" class="pm-link" id="stop-camera">关闭取景，改为选择照片</button></div>`;
  } else if (!inFlow) {
    body = `<label class="pm-btn pm-btn--primary pm-btn--hero pm-btn--block" for="photo" data-capture-cta>${pmIcon("camera",22)}拍照观察</label>${input}<div class="pm-row pm-row--center pm-row--wrap"><span class="pm-hint">支持拍照或从相册选择 · JPG / PNG / WEBP · 最大 8MB</span></div><p class="pm-capture-tip">${UI?.pawIcon ? UI.pawIcon({size:14}) : ""}不用强迫它看镜头，趁它放松发呆或晒太阳时轻拍就好</p><div class="pm-row pm-row--center"><button type="button" class="pm-link" id="start-camera">使用实时取景</button></div>${pmCaptureCompanion()}`;
  } else if (pmQualityLoading || !pmQuality) {
    body = `<div class="pm-quality-loading" role="status"><span class="pm-spinner" aria-hidden="true"></span>正在检查照片质量…</div>`;
  } else {
    const score = pmQuality.quality_score, tier = pmQualityTier(score);
    const gate = tier === "pass" && UI.qualityPassBar ? UI.qualityPassBar({score,name:state.cat.name}) : UI.qualityGate({score,name:state.cat.name,dimensions:pmDimensions(pmQuality.quality_checks || pmQuality.checks,score),guidance:[...(pmQuality.guidance || []),...(pmQuality.reasons || []),...(pmQuality.tips || [])]});
    const warning = tier === "caution" ? `<div class="pm-notice pm-notice--amber">${pmIcon("alert")}<div>${esc(state.cat.name)} 的这张照片可以用，只是不够完美，结果的可信度会低一些。可以继续分析，也可以等它放松时再拍一张更清晰的正脸。</div></div>` : "";
    const disabled = pmCannotSubmit() ? "disabled" : "";
    const actions = tier === "reject"
      ? `<label class="pm-btn pm-btn--primary pm-btn--block" for="photo" data-capture-cta>${pmIcon("camera",20)}重新拍摄</label>${input}`
      : `<button class="pm-btn pm-btn--primary pm-btn--hero pm-btn--block" id="analyze" ${disabled}>${pmIcon("sparkle",20)}${tier === "caution" ? "仍然开始 AI 分析" : "开始 AI 分析"}</button><div class="pm-row pm-row--center"><label class="pm-link" for="photo" id="quality-retry">换一张照片</label>${input}</div>`;
    body = `${gate}${warning}${tier === "reject" ? "" : pmConsentBlock()}${pmServiceNotes()}${actions}`;
  }
  const caption = `<div class="pm-film-caption" aria-hidden="true"><span>FGS · 48-POINT STUDIO</span><span class="pm-num">No. ${String((state.summary?.total_observations || 0) + 1).padStart(2,"0")}</span></div>`;
  return `<section class="pm-card pm-capture-card" id="capture-card">${head}<div class="pm-kilim-band" aria-hidden="true"></div><div class="pm-capture-card__body"><div class="pm-capture-card__finder"><div class="pm-studio-frame"><i class="pm-reticle pm-reticle--tl"></i><i class="pm-reticle pm-reticle--tr"></i><i class="pm-reticle pm-reticle--bl"></i><i class="pm-reticle pm-reticle--br"></i>${finder}</div>${caption}</div><div class="pm-stack pm-capture-card__panel">${body}${inFlow ? "" : pmServiceNotes()}</div></div></section>`;
}
// A small illustrated companion beside the single capture CTA: a model pose, not a second action.
function pmCaptureCompanion() {
  const art = pmArt("capture",{frame:"bare",className:"pm-capture-companion__art"});
  return art ? `<div class="pm-capture-companion">${art}<p><em>月光花环小模特</em>像它这样端坐、正对镜头，双耳、双眼和口鼻都在画面里，就是一张好照片。</p></div>` : "";
}
function pmAnalyzingCard() {
  const media = photo ? `<img src="${esc(photo)}" alt="正在处理的猫咪照片">` : "";
  const name = state.cat?.name || "猫咪";
  const art = pmArt("analyzing",{frame:"bare"});
  const ritual = art ? `<div class="pm-analyzing-art" aria-hidden="true"><span class="pm-analyzing-art__stars"></span><span class="pm-analyzing-art__glow"></span>${art}<span class="pm-analyzing-art__caption">月相拱门 · 静候片刻</span></div>` : "";
  return `<section class="pm-card pm-analyzing-card${ritual ? " has-ritual" : ""}" data-analyzing-cat="${esc(state.cat?.id || "")}">${ritual}${UI.analyzingState({step:pmAnalysisStep,frac:pmAnalysisFrac,name,coat:pmCatCoat(state.cat),photo:media,title:`正在细细读懂 ${name} 的表情`,subtitle:"可以离开此页，任务会在后台继续，完成后可在「记录」查看。"})}</section>`;
}
/**
 * Live analyzing updates WITHOUT re-rendering #app: only the step classes, story line,
 * stage label and bar width change, so the scanning halo keeps animating with zero flicker.
 * Returns false when no matching analyzing card is mounted (the caller then renders once).
 */
function pmPaintAnalyzing() {
  if (page !== "today" || !pmAnalyzingActive || !UI?.analyzingProgress) return false;
  const app = $("#app");
  const card = app && typeof app.querySelector === "function" ? app.querySelector("[data-analyzing-cat]") : null;
  if (!card || card.getAttribute?.("data-analyzing-cat") !== String(state.cat?.id || "")) return false;
  const root = card.querySelector("[data-analyzing]");
  if (!root) return false;
  const model = UI.analyzingProgress(pmAnalysisStep, pmAnalysisFrac, state.cat?.name);
  const setText = (selector, text) => { const node = card.querySelector(selector); if (node && node.textContent !== text) node.textContent = text; };
  root.setAttribute("data-step", String(model.step));
  root.setAttribute("aria-busy", String(!model.done));
  setText("[data-analyzing-story]", model.story);
  setText("[data-analyzing-stage]", model.stage);
  setText("[data-analyzing-pct]", `${model.pct}%`);
  const bar = card.querySelector("[data-analyzing-bar]");
  if (bar) { bar.setAttribute("aria-valuenow", String(model.pct)); const fill = bar.querySelector("span"); if (fill?.style) fill.style.width = `${model.pct}%`; }
  Array.from(card.querySelectorAll("[data-analyzing-step]") || []).forEach((item, index) => {
    const next = model.steps[index]; if (!next) return;
    const cls = `pm-progress-step ${next.state}`.trim();
    if (item.className !== cls) item.className = cls;
    const meta = item.querySelector("[data-analyzing-meta]");
    if (meta && meta.textContent !== next.meta) meta.textContent = next.meta;
  });
  return true;
}
/** Advance the analyzing journal; paints in place and renders only if the card is not mounted yet. */
function pmSetAnalysisStep(step, frac = 0) {
  pmAnalysisStep = step; pmAnalysisFrac = frac;
  if (page === "today" && !pmPaintAnalyzing()) render();
}
function pmRecentTeaser() {
  if (!state.records.length) return "";
  const values = (state.summary?.recent_7d_points || []).map(point => Number(point.pain_score ?? point.value)).filter(Number.isFinite);
  const spark = values.length && UI?.sparkline ? `<div class="pm-spark">${UI.sparkline(values,{width:260,height:64,label:"近 7 日观察趋势"})}</div>` : "";
  return `<section class="pm-card"><div class="pm-card__head"><div><h2 class="pm-card__title">最近观察</h2><p class="pm-card__sub">连续观察比单次结果更有参考价值</p></div><button class="pm-link" data-go="records">记录与趋势${pmIcon("chevronRight",16)}</button></div>${spark}${pmHistoryList(false,1)}</section>`;
}
function pmGreeting() {
  const hour = new Date().getHours();
  return UI?.dayGreeting ? UI.dayGreeting(hour, state.cat?.name) : {title:"你好",line:"每一点变化，都值得被看见。"};
}
function pmBootCard() {
  const avatar = UI?.avatar ? `<span class="pm-boot__avatar">${UI.avatar({coat:"ginger",size:"xl",name:"PetMind"})}</span>` : "";
  const slow = pmBootSlow ? `<p class="pm-hint">连接比平时慢一点点，再等几秒，或者直接点重试~</p><button class="pm-btn pm-btn--secondary pm-btn--sm" id="retry-connect">${pmIcon("refresh",16)}重新连接</button>` : `<p class="pm-hint">正在为你准备观察空间…</p>`;
  return `<section class="pm-card pm-boot" aria-busy="true" role="status">${avatar}<div class="pm-boot__dots" aria-hidden="true"><i></i><i></i><i></i></div>${slow}</section>`;
}
function pmRecoveryCard() {
  return `<section class="pm-card pm-recover" role="alert"><span class="pm-recover__avatar">${UI?.avatar ? UI.avatar({coat:"grey",size:"xl",name:"PetMind"}) : ""}</span><h2 class="pm-card__title">暂时没连上本地健康服务，点一下重试就好~</h2><p class="pm-card__sub">${esc(state.loadError || "")}</p><p class="pm-hint">你的猫咪档案和记录都安全地保存在服务里，连上后会自动回来。</p><button class="pm-btn pm-btn--primary pm-btn--block" id="retry-connect">${pmIcon("refresh",18)}重新连接</button></section>`;
}
function pmTodayPage() {
  const greet = pmGreeting();
  const head = pmTop(esc(greet.title), esc(greet.line), `OBSERVATION JOURNAL · NO. ${String((state.summary?.total_observations || 0) + 1).padStart(2,"0")}`);
  if (!state.cat && !state.loaded) return head + pmDemoNotice() + pmBootCard();
  if (!state.cat && state.loadError) return head + pmRecoveryCard();
  const main = pmAnalyzingActive ? pmAnalyzingCard() : pmCapture();
  return head + `<div class="pm-stack pm-stack--lg">${pmDemoNotice()}${pmPortraitCard()}${state.cat ? `<div class="pm-today-grid"><div class="pm-today-grid__main">${main}</div><div class="pm-stack pm-today-grid__side">${pmTodayStatus()}${pmCareTipCard()}${pmRecentTeaser()}</div></div>` : main}</div>`;
}

/* -------------------------------------------------------- 记录 records */
function pmDayLabel(value) {
  const day = new Date(value);
  if (Number.isNaN(day.getTime())) return "日期未知";
  const now = new Date(), yesterday = new Date(now); yesterday.setDate(now.getDate() - 1);
  const base = day.toLocaleDateString("zh-CN",{month:"long",day:"numeric",weekday:"short"});
  return day.toDateString() === now.toDateString() ? `今天 · ${base}` : day.toDateString() === yesterday.toDateString() ? `昨天 · ${base}` : base;
}
function pmInRange(row) {
  if (pmRange === "all") return true;
  const time = new Date(row.date).getTime();
  return !Number.isFinite(time) || time >= Date.now() - pmRange * 86400000;
}
function pmHistoryList(showMore = false, limit = 0) {
  const filtered = state.records.filter(row => (!showMore || pmInRange(row)) && (!pmHistoryRisk || row.risk === pmHistoryRisk) && (!pmHistoryStatus || row.status === pmHistoryStatus));
  const rows = limit ? filtered.slice(0,limit) : filtered;
  const more = showMore && state.nextCursor ? `<button class="pm-btn pm-btn--secondary pm-btn--block" id="load-more">加载更多</button>` : "";
  if (!rows.length) {
    const filteredOut = state.records.length > 0;
    const widen = filteredOut && pmRange !== "all" ? `<button class="pm-btn pm-btn--secondary pm-btn--sm" data-range="all">查看全部时间</button>` : "";
    return pmEmpty(filteredOut ? "这个范围内没有记录" : "还没有观察记录",filteredOut ? "可以切换时间范围或筛选条件，查看更多历史观察。" : "在「观察」完成第一次健康观察后，记录会按日期显示在这里。",widen,!showMore) + more;
  }
  const unitNames = ["耳朵","眼眶","口鼻","胡须","头部"];
  let lastDay = "";
  return `<div class="pm-history-list">${rows.map(row => {
    const day = pmDayLabel(row.date), dayHead = limit || day === lastDay ? "" : `<h3 class="pm-history-day">${esc(day)}</h3>`;
    lastDay = day;
    const scores = !isDemo(row) && row.scores ? row.scores.map((score,index) => `<span class="pm-mini-score"><b>${score ?? "未评"}</b>${unitNames[index]}</span>`).join("") : "";
    const note = row.explanation ? `<p class="pm-history-item__note">${esc(row.explanation)}</p>` : "";
    const feedback = row.feedback ? `<span class="pm-pill pm-pill--sage">${pmIcon("check",14)}已反馈</span>` : "";
    const quality = row.quality === "—" || isDemo(row) ? "" : `<span>质量 ${esc(row.quality)}</span>`;
    return `${dayHead}<article class="pm-history-item"><div class="pm-history-item__head"><button class="pm-history-item__row" data-record="${esc(row.id)}"><span class="pm-history-item__thumb">${pmAvatar(state.cat,"sm")}</span><span class="pm-history-item__body"><span class="pm-history-item__time">${esc(limit ? pmDate(row.date) : pmClock(row.date))}</span><span class="pm-history-item__meta">${pmRecordBadge(row)}${quality}${feedback}</span></span><span class="pm-history-item__go">${pmIcon("chevronRight",18) || "›"}</span></button>${limit || (!scores && !note) ? "" : `<button type="button" class="pm-history-item__toggle" data-history-toggle aria-expanded="false" aria-label="展开记录详情">${pmIcon("chevronDown",18) || "⌄"}</button>`}</div>${limit || (!scores && !note) ? "" : `<div class="pm-history-item__detail"><div><div class="pm-history-item__inner">${scores ? `<div class="pm-mini-scores">${scores}</div>` : ""}${note}</div></div></div>`}</article>`;
  }).join("")}</div>${more}`;
}
function pmTrendEmptyReason(days) {
  const real = state.records.some(row => !isDemo(row) && row.status === "succeeded");
  const demo = state.records.some(row => isDemo(row));
  const label = days === "all" ? "全部时间" : `近 ${days} 日`;
  if (real) return {title:`${label}暂无可绘制记录`,body:"可切换到更长的时间范围，或在相近光线下继续定期观察。"};
  if (demo) return {title:"演示记录不计入趋势",body:"演示结果不会进入疼痛风险趋势与个体基线，以免被误读为真实健康变化。"};
  return {title:"还没有可绘制的观察",body:"完成第一次健康观察后，这里会显示连续变化曲线与个体基线。"};
}
// Phones render the SVG near 1:1 so axis and zone labels stay legible instead of being scaled down from 760px.
const pmCompactChart = () => typeof innerWidth === "number" && innerWidth < 600;
function pmTrendSection() {
  const real = state.records.some(row => !isDemo(row) && row.status === "succeeded");
  const data = real ? pmTrendData : null;
  const points = (data?.points || []).map(item => ({label:pmDate(item.observed_at).slice(0,5),value:item.pain_score == null ? null : Number(item.pain_score),risk:item.risk_level}));
  const baseline = data?.baseline;
  const plotted = points.filter(point => Number.isFinite(point.value));
  const empty = !real || (data && !plotted.length) ? pmTrendEmptyReason(pmRange) : null;
  const chart = empty ? pmEmpty(empty.title,empty.body,"",true,"hammock") : data ? UI.trendChart({points,width:pmCompactChart() ? 340 : 760,height:pmCompactChart() ? 220 : 260,baseline:baseline?.ready ? {mean:baseline.mean_pain_score,high:Number(baseline.mean_pain_score) + Number(baseline.deviation_delta || 0)} : null,catName:state.cat?.name}) : `<div class="pm-skeleton pm-skeleton--text"></div><div class="pm-skeleton pm-skeleton--text"></div>`;
  const baselineUI = !empty && baseline ? baseline.ready ? UI.baselineDeviation({catName:state.cat?.name,baselineMean:baseline.mean_pain_score,baselineHigh:Number(baseline.mean_pain_score || 0) + Number(baseline.deviation_delta || 0),today:baseline.latest_pain_score}) : UI.baselineProgress({count:baseline.valid_low_risk_count,target:10,catName:state.cat?.name}) : "";
  return `<section class="pm-card pm-records-trend"><div class="pm-card__head"><div><h2 class="pm-card__title">疼痛风险趋势</h2><p class="pm-card__sub">${pmRange === "all" ? "图表与下方列表均包含全部历史记录。" : "仅纳入真实、成功且质量合格的观察。"}</p></div></div><div id="trend-chart" class="pm-trend${empty ? " pm-trend--empty" : ""}">${chart}</div>${empty ? "" : UI.trendLegend ? UI.trendLegend({baseline:baseline?.ready}) : ""}${baselineUI ? `<div class="pm-records-baseline">${baselineUI}</div>` : ""}</section>`;
}
function pmRecordsInsights() {
  const real = state.records.filter(row => !isDemo(row));
  const days = new Set(real.map(row => { const d = new Date(row.date); return Number.isNaN(d.getTime()) ? null : d.toDateString(); }).filter(Boolean)).size;
  const valid = real.filter(row => row.status === "succeeded").length;
  const latest = real.find(row => isTerminal(row));
  const status = latest ? recordLabel(latest) : "暂无";
  const pill = (label, value, unit = "") => `<div class="pm-insight"><span class="pm-insight__label">${label}</span><strong class="pm-insight__value"><span class="pm-num">${value}</span>${unit ? `<em>${unit}</em>` : ""}</strong></div>`;
  return `<div class="pm-insights" aria-label="记录概览">${pill("记录天数",days,"天")}${pill("本期状态",esc(status))}${pill("有效观察",valid,"次")}</div>`;
}
/** Illustrated moon-phase journal banner that carries the 7/30/90/全部 selector. */
function pmJournalBanner(selector) {
  const art = pmArt("records",{frame:"wide"});
  if (!art) return selector;
  return `<section class="pm-journal-banner" aria-label="月相健康日记">${art}<div class="pm-journal-banner__body"><span class="pm-editorial-eyebrow">MOON-PHASE JOURNAL · 月相日记</span><p class="pm-journal-banner__line">每一页都记着 ${esc(state.cat?.name || "它")} 的平常模样。选一个时间范围，慢慢翻看。</p>${selector}</div></section>`;
}
function pmRecordsPage() {
  if (!state.cat) return pmTop("记录","健康观察记录与连续趋势。") + pmEmpty("还没有猫咪档案","先在「观察」中给猫咪起个名字，就可以开始记录。",`<button class="pm-btn pm-btn--primary pm-btn--sm" data-go="today">去观察</button>`);
  const ranges = [[7,"7日"],[30,"30日"],[90,"90日"],["all","全部"]];
  const chip = (attr, value, label, current) => `<button type="button" class="pm-chip ${value === current ? "is-selected" : ""}" ${attr}="${value}" aria-pressed="${value === current}">${label}</button>`;
  const risks = [["","全部结果"],["low","低风险"],["medium","中等风险"],["high","较高风险"],["unable","无法判断"]];
  const statuses = [["","全部状态"],["succeeded","已完成"],["processing","处理中"],["failed","失败"]];
  return pmTop("记录",`${esc(state.cat.name)} 的每次观察，都按时间收在这里。`) +
    `<div class="pm-stack pm-stack--lg">${pmCatHeader()}${pmJournalBanner(`<div class="pm-segmented pm-segmented--block" role="tablist" aria-label="时间范围">${ranges.map(([value,label]) => `<button role="tab" data-range="${value}" aria-selected="${pmRange === value}">${label}</button>`).join("")}</div>`)}${pmRecordsInsights()}${pmTrendSection()}<section class="pm-card pm-diary"><div class="pm-card__head"><div><span class="pm-editorial-eyebrow">DIARY ENTRIES</span><h2 class="pm-card__title">观察记录</h2></div></div><div class="pm-filters" aria-label="筛选"><div class="pm-chip-group">${risks.map(([v,l]) => chip("data-filter-risk",v,l,pmHistoryRisk)).join("")}</div><div class="pm-chip-group">${statuses.map(([v,l]) => chip("data-filter-status",v,l,pmHistoryStatus)).join("")}</div></div>${pmHistoryList(true)}</section></div>`;
}

/* --------------------------------------------------------- result view */
function pmLocalization(row) {
  const raw = row.raw || {};
  return row.observation?.localization || raw.automatic_localization || raw.localization || null;
}
const pmUnitKeys = [["ear","ears","耳朵位置"],["orbital","eyes","眼眶收紧"],["muzzle","muzzle","口鼻紧张"],["whisker","whiskers","胡须变化"],["head","head","头部位置"]];
function pmVisualCues(row) {
  const raw = row.raw || {};
  const cues = raw.visual_cues || row.observation?.visual_cues || null;
  if (!cues) return [];
  const list = Array.isArray(cues) ? cues : Object.entries(cues).map(([key,value]) => typeof value === "object" && value ? {key,...value} : {key,evidence:String(value)});
  return list.filter(Boolean).map(cue => ({label:cue.label || cue.name || ({ear:"耳朵",orbital:"眼眶",eyes:"眼眶",muzzle:"口鼻",whisker:"胡须",whiskers:"胡须",head:"头部"})[cue.unit || cue.key] || cue.unit || cue.key || "视觉线索",score:Number.isInteger(cue.score) ? cue.score : null,evidence:cue.evidence || cue.description || cue.text || ""}));
}
function pmOverlayCard(row) {
  const loc = pmLocalization(row);
  if (!loc) return "";
  const count = Array.isArray(loc.points) ? loc.points.length : 0;
  return `<section class="pm-card pm-overlay-card"><div class="pm-card__head"><div><h2 class="pm-card__title">自动识别与定位</h2><p class="pm-card__sub">${esc(loc.note || (count ? `已自动定位 ${count} 个面部关键点` : "已自动定位猫脸"))}</p></div><span class="pm-pill pm-pill--sage">${pmIcon("scan",14)}${count ? `${count} 点` : "猫脸框"}</span></div><figure class="pm-polaroid"><div class="pm-overlay"><canvas id="auto-face-canvas" aria-label="自动检测猫脸和关键点结果"></canvas></div><figcaption class="pm-polaroid__caption"><span>SSD 定位 · 48 点面部素描</span><span class="pm-num">${esc(pmDate(row.date))}</span></figcaption></figure><p id="localization-image-status" class="pm-hint">定位由模型自动生成，只读展示，仅供观察参考。</p></section>`;
}
// Server marker codes are stable; their headline gets the app's own calm, observant voice.
const pmMarkerTitles = {no_visible_signs:"这次没看到明显的不适表现",some_signs:"有几处细微变化，值得多留意",marked_signs:"有比较明显的相关表现，建议多加留意",information_insufficient:"这次能看清的不多，先不下结论"};
function pmVerdict(row) {
  if (row.observation) {
    const report = row.observation, summary = row.observationSummary;
    const complete = report.image_usable && summary?.total != null && summary?.scorable_count >= 4 && summary?.max_score === 2 * summary.scorable_count;
    const needsVet = complete && summary.action === "contact_vet";
    const local = row.raw?.provider === "local-vision";
    return {kind:"multimodal",local,complete,needsVet,tag:local ? "本地模型观察参考" : "AI 日常观察参考",
      title:pmMarkerTitles[summary?.marker_code] || (summary?.marker_text ? esc(summary.marker_text) : null) || (needsVet ? "建议联系兽医" : !report.image_usable ? "这张照片无法用于观察" : "本次照片中的可见表现"),
      lead:esc(report.summary || ""),
      sub:local ? "由本地训练的视觉模型在本机生成，未经临床验证；不是诊断。" : "由 AI 看图服务生成，未经临床验证；不代表疼痛概率。",
      score:complete ? `<div class="pm-score-line"><strong>AI 估计 FGS 参考分：${esc(summary.total)} / ${esc(summary.max_score)}</strong><p>${needsVet ? "达到联系兽医的参考阈值，请结合猫咪状态咨询兽医。" : "参考分较低不等于没有疼痛，请留意食欲和活动变化。"}</p></div>` : `<div class="pm-score-line"><strong>能看清的项目还不够，这次先不给总分。</strong></div>`,
      scorable:`看清了 ${esc(summary?.scorable_count ?? 0)} / 5 项；看不清的项目不按 0 分计。`,
      items:pmUnitKeys.map(([key,unit,label]) => { const u = report.units?.[unit]; return {key,label,score:report.image_usable && Number.isInteger(u?.score) ? u.score : null,evidence:u?.unscorable_reason ? `原因：${u.unscorable_reason}` : (u?.evidence || "未提供观察依据")}; }),
      next:(report.next_steps || []), limits:(report.limitations || [])};
  }
  const complete = row.status === "succeeded" && row.fgsSummary && row.scores?.length === 5 && row.scores.every(n => Number.isInteger(n) && n >= 0 && n <= 2);
  const summary = complete ? row.fgsSummary : null;
  const needsVet = summary?.action === "contact_vet";
  const hint = observationFailureHints[row.failure] || "请在猫咪清醒、自然状态下，拍清双耳、眼睛、口鼻、胡须和肩部。";
  const fgsRaw = row.raw?.fgs || {};
  return {kind:"fgs",complete:Boolean(summary),needsVet,tag:"日常观察参考",
    title:row.status === "unable" ? "本次无法判断，未生成参考结论" : !summary ? "这次照片还不足以形成完整参考" : needsVet ? "建议联系兽医" : "本次参考分较低，继续留意日常变化",
    lead:row.status === "unable" ? esc(hint) : "",
    sub:"用于日常留意变化；参考分不代表整体健康程度，也不是诊断。",
    score:summary ? `<div class="pm-score-line"><strong>FGS 参考分：${esc(summary.total)} / ${esc(summary.max_score)}</strong><p>${esc(summary.interpretation || "")}</p></div>` : `<div class="pm-score-line"><strong>未生成完整参考总分</strong><p>${esc(hint)}</p></div>`,
    scorable:"",
    items:pmUnitKeys.map(([key,,label],index) => ({key,label,score:summary ? row.scores[index] : null,evidence:summary ? (fgsRaw[key]?.evidence || "") : ""})),
    next:[needsVet ? "将照片、近期变化和观察记录提供给兽医，咨询是否需要进一步评估。" : "结合平时状态，留意食欲、活动、躲藏和互动是否发生变化；持续异常时联系兽医。","在相近光线和角度下再次拍摄，便于对照历史照片。低参考分不能单独排除疼痛。"],
    limits:[]};
}
// PRD traceability: which model/dataset produced this record, and its short id.
function pmTraceFooter(row) {
  const demo = isDemo(row);
  const model = row.raw?.model_version || (row.model !== "reserved" ? row.model : null);
  const dataset = row.raw?.dataset_version || (row.dataset !== "reserved" ? row.dataset : null);
  // Simulated records keep internal pipeline identifiers out of user-facing copy.
  const items = [["模型版本",demo ? "流程演示模型" : model],["数据集版本",demo ? "合成演示数据" : dataset],["协议",demo ? null : row.contract],["请求",demo ? null : row.trace],["记录编号",row.id ? String(row.id).slice(0,8) : null]].filter(([,value]) => value);
  if (!items.length) return "";
  return `<footer class="pm-trace" aria-label="模型与分析追溯信息">${pmIcon("doc",16)}${items.map(([label,value]) => `<span><em>${label}</em><code>${esc(value)}</code></span>`).join("")}${demo ? `<span class="pm-pill pm-pill--sample">演示数据 · 非临床结果</span>` : ""}</footer>`;
}
function pmFeedbackCard(row) {
  const fb = row.feedback || {};
  const understanding = fb.understands_result === true ? "yes" : fb.understands_result === false ? "no" : "";
  const agreement = fb.agreement === "uncertain" ? "unsure" : fb.agreement || "unsure";
  const visit = !fb.vet_visit || fb.vet_visit === "undisclosed" ? "skip" : fb.vet_visit;
  const select = (id, label, current, options) => `<label class="pm-field"><span class="pm-label">${label}</span><select class="pm-select" id="${id}">${options.map(([value,text]) => `<option value="${value}"${value === current ? " selected" : ""}>${text}</option>`).join("")}</select></label>`;
  return `<section class="pm-card pm-feedback pm-stack"><div><h2 class="pm-card__title">这个结果符合你的观察吗？</h2><p class="pm-card__sub">${row.feedback ? "已保存反馈，可按需修改后重新保存。" : "你的反馈帮助我们持续校准，完全自愿。"}</p></div><div class="pm-form-grid">${select("understanding","你能理解评分标记及其依据吗？",understanding,[["","暂不反馈"],["yes","能理解"],["no","不能理解"]])}${select("agreement","结果是否符合你的观察？",agreement,[["unsure","不确定"],["agree","基本符合"],["disagree","不符合"]])}${select("visit","之后是否前往医院？",visit,[["skip","暂不填写"],["no","没有"],["yes","是"]])}</div><label class="pm-field"><span class="pm-label">补充说明 <i class=pm-opt>可选</i></span><textarea class="pm-textarea" id="feedback-note" rows="2" maxlength="1000">${esc(fb.note || "")}</textarea></label><button class="pm-btn pm-btn--primary" id="save-feedback">保存反馈</button></section>`;
}
function pmResultPage() {
  if (!result) return "";
  if (isDemo(result) && isTerminal(result)) {
    return pmTop("流程演示结果",pmDate(result.date)) + `<div class="pm-stack pm-stack--lg"><section class="pm-card pm-stack"><div class="pm-notice pm-notice--amber">${pmIcon("info")}<div><strong>本次仅验证上传与任务流程</strong>合约模拟服务不读取照片，也不产生疼痛判断或健康评分。</div></div>${pmTraceFooter(result)}<div class="pm-row pm-row--wrap"><button class="pm-btn pm-btn--secondary" data-go="records">返回记录</button><button class="pm-btn pm-btn--danger-soft" id="delete-record">删除演示记录</button></div></section></div>`;
  }
  if (!isTerminal(result)) {
    const message = result.status === "failed" ? analysisFailureHints[result.failure] || "任务发生技术错误，本次未产生健康观察结论。" : result.status === "cancelled" ? "任务已取消，本次未产生健康观察结论。" : "任务已保存，可稍后刷新查看进度。";
    return pmTop("观察任务",pmDate(result.date)) + `<section class="pm-card pm-stack"><span class="pm-pill pm-pill--outline">${esc(recordLabel(result))}</span><h2 class="pm-result-title">${esc(recordLabel(result))}</h2><p class="pm-text-secondary">${esc(message)}</p><div class="pm-row pm-row--wrap"><button class="pm-btn pm-btn--primary" id="refresh-analysis">${pmIcon("refresh",18)}刷新状态</button>${result.status === "failed" && result.media_id ? `<button class="pm-btn pm-btn--secondary" id="retry-analysis">主动重试</button>` : ""}<button class="pm-btn pm-btn--danger-soft" id="delete-record">删除记录</button></div><p class="pm-hint">任务编号：${esc(result.id)}</p></section>`;
  }
  const v = pmVerdict(result);
  const level = pmRisk(result.risk);
  // Local-vision results carry a calibrated risk level + confidence, so they get the same hero as FGS results.
  const showHero = level !== "unable" && ((v.kind === "fgs" && v.complete) || (v.local && result.observation?.image_usable && result.status === "succeeded"));
  const painScore = result.raw?.pain_score == null ? null : Number(result.raw.pain_score);
  const thumb = pmFlowDone && photo && pmCurrentAnalysis === result.id ? `<img src="${esc(photo)}" alt="">` : "";
  const hero = showHero ? UI.riskHero({level,confidence:result.confidence,qualityScore:result.quality === "—" ? null : result.quality,time:pmDate(result.date),catName:state.cat?.name,photo:thumb,text:v.needsVet ? "达到联系兽医的参考阈值，请结合猫咪整体状态咨询兽医。" : v.local ? "根据这张照片里的面部表情给出的日常参考，记得结合它平时的胃口和精神一起看。" : "结合五项面部表现得出的日常观察参考，请结合猫咪整体状态理解。",note:Number.isFinite(painScore) ? (v.local ? `疼痛信号 ${Math.round(painScore * 100)}%` : `风险分 ${painScore.toFixed(2)}`) : null}) : "";
  // Cues that repeat the five-unit panel evidence verbatim add length without information.
  const shown = new Set(v.items.map(item => String(item.evidence || "").trim()).filter(Boolean));
  const cues = pmVisualCues(result).filter(cue => !shown.has(String(cue.evidence || "").trim()));
  const cueCard = cues.length ? `<section class="pm-card"><div class="pm-card__head"><div><h2 class="pm-card__title">关键点几何线索</h2><p class="pm-card__sub">由 48 点定位推算的视觉线索，仅作观察辅助，不是兽医临床判断。</p></div></div><ul class="pm-cue-list">${cues.map(cue => `<li><strong>${esc(cue.label)}</strong>${cue.score == null ? "" : `<span class="pm-pill pm-pill--outline pm-num">${esc(cue.score)}</span>`}<span>${esc(cue.evidence)}</span></li>`).join("")}</ul></section>` : "";
  const notes = [result.cacheSource ? `复用此前结果，未再次调用或扣次。原观察时间：${esc(pmDate(result.sourceCompleted))}` : "", result.imageExpired ? "原图已过期，当前仅保留文字观察记录。" : ""].filter(Boolean).map(text => `<p class="pm-hint">${text}</p>`).join("");
  const list = (title, items) => items.length ? `<div class="pm-result-list"><strong>${title}</strong>${items.map(text => `<p>${esc(text)}</p>`).join("")}</div>` : "";
  const canRetry = result.media_id && !result.imageExpired && (result.observation || result.status === "unable");
  const overlay = pmOverlayCard(result);
  const regions = v.items.filter(item => Number.isInteger(item.score) && item.score >= 1).sort((a, b) => b.score - a.score).map(item => item.key);
  const stage = UI?.catLifeStage ? UI.catLifeStage(pmCatAgeMonths(state.cat)) : null;
  const letterLevel = result.status === "unable" ? "unable" : level;
  const note = (showHero || result.status === "unable") && UI?.careNote ? UI.careNote({level:letterLevel,name:state.cat?.name,stage,regions,needsVet:v.needsVet}) : "";
  // Calm sunlit velvet cat for a low-risk page; the gentle guardian for medium / high / unable.
  const letterArt = note ? pmArt(letterLevel === "low" ? "calm" : "watch",{frame:"wide",className:"pm-care-letter__art"}) : "";
  const letter = note ? `<div class="pm-care-letter${letterArt ? " has-art" : ""}" data-letter-art="${letterLevel === "low" ? "calm" : "watch"}">${letterArt}${note}</div>` : "";
  return pmTop("观察结果",pmDate(result.date)) + `<div class="pm-stack pm-stack--lg"><div class="pm-result-top${overlay ? " has-overlay" : ""}"><div class="pm-stack pm-stack--lg">${hero}
<section class="pm-card pm-result-head pm-stack"><div class="pm-row pm-row--wrap"><span class="pm-pill ${v.needsVet ? "pm-pill--cream" : "pm-pill--sage"}">${v.tag}</span>${result.status === "unable" ? (UI.riskBadge ? UI.riskBadge("unable") : "") : ""}</div><h2 class="pm-result-title">${v.title}</h2>${v.lead ? `<p>${v.lead}</p>` : ""}<p class="pm-hint">${v.sub}</p>${notes}${v.score}${v.scorable ? `<p class="pm-hint">${v.scorable}</p>` : ""}</section>${letter}</div>${overlay}</div>
<section class="pm-card pm-fgs-section"><div class="pm-card__head"><div><span class="pm-editorial-eyebrow">FELINE GRIMACE SCALE · 5 UNITS</span><h2 class="pm-card__title">五项面部观察</h2><p class="pm-card__sub">每个部位的可见表现与依据；无法评分的项目不计零分。</p></div></div>${UI.fgsPanel(v.items,{disclaimer:false})}</section>
${cueCard}
<section class="pm-card pm-stack"><h2 class="pm-card__title">观察依据与建议</h2><div class="pm-result-list"><strong>观察依据</strong><p>${esc(result.explanation || "分析服务未提供具体可见表现，本次不补写观察依据。")}</p></div>${list("下一步建议",v.next)}${list("本次观察的限制",v.limits)}${pmTraceFooter(result)}</section>
${pmFeedbackCard(result)}${UI.disclaimer ? UI.disclaimer() : ""}
<div class="pm-row pm-row--wrap"><button class="pm-btn pm-btn--primary" data-go="capture">${pmIcon("camera",18)}再拍一次</button>${result.status === "succeeded" ? `<button class="pm-btn pm-btn--secondary" id="export-observation">导出模型观察</button>` : ""}${canRetry ? `<button class="pm-btn pm-btn--secondary" id="retry-analysis">重新分析</button>` : ""}<button class="pm-btn pm-btn--danger-soft" id="delete-record">删除记录</button></div></div>`;
}

/* ---------------------------------------------------------------- 我的 me */
const pmProviderLabels = {"local-vision":"本地训练视觉模型","multimodal":"AI 多模态看图服务","contract-demo":"流程演示（不读取照片）","reserved":"尚未接入分析模型"};
const pmDeviceLabel = device => ({cuda:"NVIDIA GPU（CUDA）",cpu:"CPU",mps:"Apple GPU（MPS）"})[String(device || "").toLowerCase()] || device || "";
function pmModelStatus() {
  const caps = state.capabilities || {};
  const fa = caps.face_analysis || {};
  const provider = caps.provider || fa.provider || null;
  const flag = value => value === true ? `<span class="pm-pill pm-pill--sage">${pmIcon("check",14)}已加载</span>` : value === false ? `<span class="pm-pill pm-pill--cream">未加载</span>` : `<span class="pm-text-muted">读取中</span>`;
  const ready = caps.browse_only ? false : provider === "local-vision" ? caps.detector_loaded !== false && caps.pain_model_loaded !== false : provider === "multimodal" ? fa.observation?.configured !== false : provider === "contract-demo" ? true : null;
  const summary = caps.summary || (caps.browse_only ? "仅浏览模式：可查看档案与记录，暂不能发起新分析。" : provider === "local-vision" ? "本地模型负责质量检查、猫脸定位、48 点关键点与 FGS 五项评估。" : provider === "multimodal" ? "AI 看图服务负责观察参考，关键点由本地模型自动定位。" : provider === "contract-demo" ? "仅验证上传与任务流程，不生成健康结论。" : state.capabilities ? "分析服务尚未接入，档案与记录可正常使用。" : "正在读取服务状态…");
  const row = (label, value) => `<div class="pm-kv"><span>${label}</span><span>${value}</span></div>`;
  return `<section class="pm-card pm-stack pm-me-model" aria-label="模型与服务状态"><div class="pm-card__head"><div><h2 class="pm-card__title">模型与服务状态</h2><p class="pm-card__sub">${esc(summary)}</p></div>${ready === true ? `<span class="pm-pill pm-pill--sage">运行中</span>` : ready === false ? `<span class="pm-pill pm-pill--cream">受限</span>` : ""}</div><div class="pm-kv-list">${row("分析模型",esc(pmProviderLabels[provider] || provider || "读取中"))}${row("模型版本",`<code>${esc(caps.model_version || fa.model_version || fa.contract || "读取中")}</code>`)}${caps.pain_model_tier ? row("疼痛模型层级",`<code>pain-${esc(caps.pain_model_tier)}</code>`) : ""}${row("运行设备",esc(pmDeviceLabel(caps.device) || (provider === "multimodal" ? "云端服务" : "读取中")))}${row("猫脸检测器",flag(caps.detector_loaded))}${row("疼痛评估模型",flag(caps.pain_model_loaded))}${row("医疗边界","仅健康观察，不是诊断")}</div></section>`;
}
function pmMePage() {
  const registered = api.tokens?.user_kind === "registered";
  const weekly = state.eventsSummary?.weekly_valid_health_observations;
  const cats = state.cats.map(cat => {
    const current = cat.id === state.cat?.id;
    const stage = UI?.catLifeStage ? UI.catLifeStage(pmCatAgeMonths(cat)) : null;
    // Each portrait gets a quiet jewel tint + mini life-stage sticker (sage when the age is unknown).
    const look = UI?.stageArt ? UI.stageArt(pmCatAgeMonths(cat)) : null;
    const sticker = look ? pmSticker(look.key,{className:"pm-gallery-card__sticker",lazy:true}) : "";
    return `<li class="pm-gallery-card${current ? " is-current" : ""}" data-tint="${look ? look.mood : "sage"}"><span class="pm-gallery-card__frame">${pmAvatar(cat,"xl")}${sticker}</span><span class="pm-gallery-card__body"><span class="pm-gallery-card__name">${esc(cat.name)}${current ? ` <span class="pm-pill pm-pill--sage">当前</span>` : ""}</span><span class="pm-gallery-card__meta">${esc(pmCatMeta(cat))}</span><span class="pm-gallery-card__tags">${pmAgePill(cat)}${stage ? `<span class="pm-stage-tag" data-tone="${esc(stage.tone)}">${esc(stage.title)}</span>` : ""}</span></span><span class="pm-gallery-card__actions">${current ? "" : `<button type="button" class="pm-btn pm-btn--tonal pm-btn--sm" data-switch-cat="${esc(cat.id)}">${pmIcon("check",16)}切换</button>`}<button type="button" class="pm-btn pm-btn--secondary pm-btn--sm" data-edit-cat="${esc(cat.id)}">${pmIcon("edit",16)}编辑</button></span></li>`;
  }).join("");
  const pilot = state.pilot?.enabled && !state.pilot.invited ? `<section class="pm-card pm-stack"><h2 class="pm-card__title">试用邀请</h2><div class="pm-row pm-row--wrap"><input class="pm-input pm-grow" id="pilot-code" autocomplete="off" placeholder="输入邀请码"><button class="pm-btn pm-btn--secondary" id="claim-pilot">激活邀请</button></div></section>` : "";
  return pmTop("我的","猫咪档案、账户、隐私与服务状态都在这里。") + `<div class="pm-stack pm-stack--lg">
<section aria-label="猫咪档案" class="pm-gallery-section">${pmArt("gallery",{frame:"wide",className:"pm-gallery-banner"})}<div class="pm-gallery-head"><span class="pm-editorial-eyebrow">PORTRAIT GALLERY · 摩洛哥阳台</span><h2 class="pm-section-label">我的猫咪画册</h2></div>${cats ? `<ul class="pm-gallery">${cats}</ul>` : `<p class="pm-hint">还没有猫咪档案，添加第一只，一起温柔守护它吧。</p>`}<button type="button" class="pm-btn pm-btn--tonal pm-btn--block pm-me-add" data-go="new-cat">${pmIcon("plus",18)}添加猫咪</button></section>
<section class="pm-card pm-account" aria-label="账户状态"><div class="pm-account__who"><span class="pm-account__avatar">${pmIcon("user",22)}</span><div class="pm-account__text"><span class="pm-pill ${registered ? "pm-pill--sage" : "pm-pill--outline"}">${registered ? "邮箱账户" : "游客账户"}</span><h2 class="pm-card__title">${registered ? esc(api.tokens?.email) : "升级为邮箱账户"}</h2><p class="pm-card__sub">${registered ? "已登录，可在其他设备登录查看同一份记录。" : "注册后会保留当前猫咪档案与观察记录，并可在其他设备登录。"}</p></div></div>${registered ? `<button class="pm-btn pm-btn--secondary" id="logout">${pmIcon("logout",18)}退出登录</button>` : `<button class="pm-btn pm-btn--primary" id="auth">注册或登录</button>`}</section>${pilot}
<div class="pm-grid pm-grid--2 pm-me-grid"><section class="pm-card pm-me-weekly"><h2 class="pm-card__title">本周有效健康观察</h2><strong class="pm-num pm-big-num">${weekly ?? 0}</strong><p class="pm-hint">仅统计真实、成功且质量合格的观察。</p></section>${pmModelStatus()}</div>
<section class="pm-card pm-stack pm-me-privacy" aria-label="隐私与授权"><h2 class="pm-card__title">隐私与授权</h2><div class="pm-row pm-row--between"><div><strong>允许用于改善 AI</strong><p class="pm-card__sub">与单次分析授权完全独立，默认关闭，可随时关闭。</p></div><button class="pm-switch" id="training" role="switch" aria-checked="${state.training}" aria-label="允许用于改善 AI"><span></span></button></div><p class="pm-text-secondary">照片仅按你的单次授权完成分析。单条记录可在结果页删除；猫咪档案可在编辑页删除；也可以一次删除全部个人数据。</p><div class="pm-row pm-row--wrap"><button class="pm-btn pm-btn--danger" id="clear">${pmIcon("trash",18)}删除全部个人数据</button></div></section>
${UI.disclaimer ? UI.disclaimer() : ""}</div>`;
}
const pmProfileCat = () => profileNew ? null : state.cats.find(cat => cat.id === profileCatId) || state.cat || null;
function pmProfile() {
  const cat = pmProfileCat();
  return pmTop(cat ? `编辑 ${esc(cat.name)} 的档案` : "新增猫咪档案", cat ? "改好后点保存，变化会立刻同步到观察和记录。" : "填几项基本信息，就能一起温柔守护它。") +
    `<div class="pm-stack"><button type="button" class="pm-link pm-back" data-go="me">${pmIcon("chevronLeft",16)}返回我的</button>${pmCatForm({mode:"full",cat})}</div>`;
}

/* ---------------------------------------------------------------- shell */
/**
 * Each screen paints its own soft jewel-toned canvas: 观察 saffron/turquoise/terracotta, 记录 peacock journal,
 * 我的 rose-plum courtyard, 结果 follows the risk, 分析中 a celestial twilight. Presentational only.
 */
function pmMood() {
  if (page === "records") return "peacock";
  if (page === "me" || page === "profile") return "rose";
  if (page === "result" && result) {
    if (!isTerminal(result) || isDemo(result)) return "saffron";
    const level = result.status === "unable" ? "unable" : pmRisk(result.risk);
    return level === "low" ? "result-low" : level === "medium" ? "result-medium" : "result-high";
  }
  return pmAnalyzingActive && state.cat ? "twilight" : "saffron";
}
let pmRenderedPage = null;
function render() {
  // While an analysis runs on 观察, never tear down #app: any render request (poll ticks, a
  // background refresh) only repaints the mounted analyzing card in place. This is the flicker fix.
  if (page === "today" && pmRenderedPage === "today" && pmAnalyzingActive && pmPaintAnalyzing()) return;
  // Keep an in-progress cat form only when re-rendering the same page (navigation always starts clean).
  const samePage = page === pmRenderedPage;
  if (samePage) pmSnapshotCatForm();
  pmRenderedPage = page;
  const content = page === "records" ? pmRecordsPage() : page === "me" ? pmMePage() : page === "profile" ? pmProfile() : page === "result" ? pmResultPage() || pmTodayPage() : pmTodayPage();
  const active = pmActiveNav();
  // The page entrance animation plays on navigation only; same-page updates never replay it.
  const shell = `<div class="pm-app" data-page="${page}" data-mood="${pmMood()}">${UI.rail({active})}<main class="pm-main"><div class="pm-content${samePage ? "" : " pm-enter"}" data-page="${page}">${content}</div></main>${UI.tabBar({active})}</div>`;
  const app = $("#app");
  if (app) app.innerHTML = shell;
  bind();
}
function pmConfirm(title, body, callback, finalDelete = false) {
  const root = $("#modal-root");
  if (!root) return;
  root.innerHTML = `<div class="pm-modal-backdrop"><section class="pm-modal" role="dialog" aria-modal="true"><div class="pm-modal__grip"></div><div class="pm-modal__icon">${pmIcon("alert",26)}</div><h2 class="pm-modal__title">${esc(title)}</h2><p class="pm-modal__body">${esc(body)}</p>${finalDelete ? `<label class="pm-field"><span class="pm-label">请输入 DELETE 以确认</span><input class="pm-input" id="delete-confirm-value" autocomplete="off"></label>` : ""}<div class="pm-modal__actions"><button class="pm-btn pm-btn--secondary" id="cancel">取消</button><button class="pm-btn pm-btn--danger" id="confirm">确认删除</button></div></section></div>`;
  $("#cancel").onclick = () => { root.innerHTML = ""; };
  $("#confirm").onclick = async () => {
    if (finalDelete && $("#delete-confirm-value")?.value !== "DELETE") { toast("请输入 DELETE 以确认"); return; }
    try { await callback(); root.innerHTML = ""; } catch (error) { toast(err(error)); }
  };
}

/* --------------------------------------------------------- capture flow */
function pmStopCamera() { if (pmCameraStream?.getTracks) pmCameraStream.getTracks().forEach(track => track.stop()); pmCameraStream = null; }
async function pmPreparePhoto(file, source = "upload") {
  if (!file) return;
  if (!/^image\/(jpeg|png|webp)$/.test(file.type || "")) { toast("请选择 JPG、PNG 或 WEBP 图片"); return; }
  if (file.size > 8 * 1024 * 1024) { toast("照片不能超过 8MB"); return; }
  pmStopCamera(); pmFlowDone = false; photoFile = file; forceReanalysis = false;
  setPhotoUrl(typeof URL !== "undefined" && URL.createObjectURL ? URL.createObjectURL(file) : "");
  Object.keys(pmCaptureChecks).forEach(key => { pmCaptureChecks[key] = true; });
  pmSafeTrack("take_photo",{cat_id:state.cat?.id,metadata:{source}});
  await pmRunQuality(file);
}
async function pmRunQuality(file) {
  pmQuality = null; pmQualityLoading = true; page = "today"; render();
  try {
    const checked = await api.qualityCheck(file);
    if (photoFile !== file) return;
    pmQuality = checked; pmQualityLoading = false;
    const tier = pmQualityTier(pmQuality.quality_score);
    pmSafeTrack(tier === "reject" ? "quality_fail" : "quality_pass", {cat_id:state.cat?.id,metadata:{quality_score:pmQuality.quality_score,tier}});
    render();
  } catch (error) {
    if (photoFile !== file) return;
    pmQualityLoading = false; resetCapture(); render(); toast("这张照片暂时没检查成功，换一张或稍后再试就好~ " + err(error));
  }
}
async function pmOpenCamera() {
  try {
    if (!navigator.mediaDevices?.getUserMedia) throw new Error("此浏览器不支持实时取景");
    pmCameraStream = await navigator.mediaDevices.getUserMedia({video:{facingMode:"environment"},audio:false});
    render();
    const video = $("#camera-preview");
    if (video) video.srcObject = pmCameraStream;
  } catch (error) { toast("无法打开相机，可直接选择照片。" + (error.message || "")); }
}
async function pmTakePhoto() {
  const video = $("#camera-preview");
  if (!video?.videoWidth) { toast("相机画面尚未准备好"); return; }
  const canvas = document.createElement("canvas");
  canvas.width = video.videoWidth; canvas.height = video.videoHeight;
  canvas.getContext("2d").drawImage(video,0,0);
  const blob = await new Promise(resolve => canvas.toBlob(resolve,"image/jpeg",0.92));
  if (!blob) { toast("拍照失败，请重试"); return; }
  await pmPreparePhoto(new File([blob],"petmind-camera.jpg",{type:"image/jpeg"}),"camera");
}
async function pmPollVisible(analysisId) {
  let latest = null;
  for (let attempt = 0; attempt < 80; attempt += 1) {
    latest = await api.analysis(analysisId);
    if (["succeeded","unable","failed","cancelled"].includes(latest.status)) return latest;
    // Queued/running: 48-point tracing first, then the pain-cue analysis; the bar creeps in place.
    if (attempt < 2) pmSetAnalysisStep(2, 0.3 + attempt * 0.3);
    else pmSetAnalysisStep(3, Math.min(0.9, (attempt - 1) / (attempt + 4)));
    await new Promise(resolve => setTimeout(resolve,attempt < 8 ? 700 : attempt < 28 ? 1200 : 2000));
  }
  return latest;
}
async function pmSubmit() {
  if (!photoFile) { toast("请先选择照片"); return; }
  if (!pmAnalysisConsent) { toast("请确认本次分析授权"); return; }
  if (pmQualityTier(pmQuality?.quality_score) === "reject") { toast("照片质量不足，请重新拍摄"); return; }
  const account = api.tokens?.user_id, catId = state.cat?.id, file = photoFile;
  busy = true; pmAnalyzingActive = true; pmAnalysisStep = 0; pmAnalysisFrac = 0.5; pmCurrentAnalysis = null; page = "today"; render();
  try {
    if (pmCaptureTraining && !state.training) { await api.updateConsent(true); state.training = true; }
    const external = Boolean(state.capabilities?.face_analysis?.observation?.external_processing);
    const media = await api.reserveMedia(file,catId,external,pmCaptureTraining || state.training);
    pmSetAnalysisStep(1, 0.2);
    await api.uploadReservedMedia(media,file);
    pmSetAnalysisStep(1, 0.7);
    const demoScenario = isDemo() && state.capabilities?.environment === "development" ? scenario : null;
    const queued = await api.submitAnalysis({catId,mediaId:media.id,scenario:demoScenario,forceReanalysis});
    pmCurrentAnalysis = queued.id; pmSafeTrack("analysis_start",{cat_id:catId,analysis_id:queued.id});
    pmSetAnalysisStep(2, 0);
    const completed = isTerminal(queued) || ["failed","cancelled"].includes(queued.status) ? queued : await pmPollVisible(queued.id);
    if (api.tokens?.user_id !== account || state.cat?.id !== catId || photoFile !== file) { busy = false; pmAnalyzingActive = false; return; }
    result = recordFrom(completed); pmEventForAnalysis(result);
    busy = false; forceReanalysis = false; pmFlowDone = true; pmAnalysisConsent = false;
    const stayed = page === "today";
    // Stay on the (now complete) analyzing card while data refreshes: no capture-card flash in between.
    if (stayed) pmSetAnalysisStep(UI?.ANALYSIS_STEPS?.length || 4, 0); else pmAnalyzingActive = false;
    try { await refresh(); } finally { pmAnalyzingActive = false; }
    if (api.tokens?.user_id === account && state.cat?.id === catId && stayed && page === "today") { resultOrigin = "today"; page = "result"; render(); if (typeof scrollTo === "function") scrollTo(0,0); }
    else { if (page === "today") render(); toast("观察已完成，可在「记录」中查看结果。"); }
  } catch (error) {
    busy = false; pmAnalyzingActive = false;
    if (api.tokens?.user_id === account && state.cat?.id === catId) { render(); toast(err(error)); }
  }
}
async function bindAutomaticLocalization() {
  const canvas = $("#auto-face-canvas"), record = result, userId = api.tokens?.user_id;
  const loc = record ? pmLocalization(record) : null;
  if (page !== "result" || !canvas || !canvas.getContext || !loc || !record.media_id || typeof api.mediaImage !== "function" || typeof PetMindFaceBox === "undefined") return;
  let url;
  try {
    const blob = await api.mediaImage(record.media_id);
    if (!canvas.isConnected || result?.id !== record.id || api.tokens?.user_id !== userId) return;
    url = URL.createObjectURL(blob);
    await PetMindFaceBox.show(canvas,url,loc);
  } catch (_) {
    if (canvas.isConnected) { const label = $("#localization-image-status"); if (label) label.textContent = "照片暂时无法加载，定位记录及观察结果已保留。"; }
  } finally { if (url) URL.revokeObjectURL(url); }
}

/* ------------------------------------------------------ account & data */
const pmCatFieldLabels = {name:"名字",birth_date:"出生日期",age_months:"年龄",weight_kg:"体重",breed:"品种",coat_color:"毛色",chronic_conditions:"慢性疾病",recent_surgery:"近期手术",sex:"性别"};
/** Turn a FastAPI 422 detail array into one warm, specific sentence. */
function pmCatApiError(error) {
  const detail = Array.isArray(error?.detail) ? error.detail : null;
  if (error?.status === 422 && detail?.length) {
    const first = detail[0] || {}, field = (first.loc || []).slice(-1)[0];
    if (field === "weight_kg") return "体重需要在 0.1–30 kg 之间哦";
    if (field === "birth_date" || /future/.test(first.msg || "")) return "生日不能晚于今天哦";
    if (field === "age_months") return "年龄最多 30 岁哦";
    if (pmCatFieldLabels[field]) return `「${pmCatFieldLabels[field]}」好像不太对，再检查一下吧`;
    if (/birth_date or age_months/.test(first.msg || "")) return "告诉我们它大概几岁吧";
  }
  if (error?.status === 422 && /birth_date or age_months/.test(String(error?.detail || ""))) return "告诉我们它大概几岁吧";
  return err(error);
}
function pmShowCatErrors(form, errors, message) {
  const slots = typeof form?.querySelectorAll === "function" ? form.querySelectorAll("[data-error-for]") : [];
  slots.forEach?.(slot => { slot.textContent = errors[slot.dataset.errorFor] || ""; });
  const formError = typeof form?.querySelector === "function" ? form.querySelector("[data-form-error]") : null;
  if (formError) formError.textContent = message || "";
  const first = Object.keys(errors)[0];
  if (first && typeof form?.querySelector === "function") {
    const target = form.querySelector(first === "age" ? "[data-age-panel]:not([hidden]) input" : `[name="${first}"]`);
    target?.focus?.(); target?.scrollIntoView?.({block:"center",behavior:"smooth"});
  }
}
async function pmSaveProfile(event) {
  event?.preventDefault?.();
  if (pmSavingCat) return;
  const form = event?.currentTarget && typeof event.currentTarget.querySelector === "function" ? event.currentTarget : event?.target || $("#profile-form");
  const editing = page === "profile" ? pmProfileCat() : null;
  const creating = !editing;
  const {body, errors} = pmCatPayload(pmReadCatForm(form), {creating});
  if (Object.keys(errors).length) {
    pmShowCatErrors(form, errors, "还差一点点，补全标出的地方就好~");
    toast(Object.values(errors)[0]);
    return;
  }
  pmShowCatErrors(form, {}, "");
  const submit = typeof form?.querySelector === "function" ? form.querySelector("[data-cat-submit]") : null;
  pmSavingCat = true;
  if (submit) { submit.disabled = true; submit.classList?.add("is-loading"); submit.setAttribute?.("aria-busy","true"); }
  try {
    const saved = creating ? await api.createCat(body) : await api.updateCat(editing.id, body);
    const cat = catFrom({...body, ...saved});
    const index = state.cats.findIndex(item => item.id === cat.id);
    if (index >= 0) state.cats[index] = cat; else state.cats.push(cat);
    pmCatDraft = null; profileNew = false; state.loaded = true; state.loadError = null;
    if (form?.dataset?.catKey) delete form.dataset.catKey; // a saved form is never restored as a draft
    if (creating || state.cat?.id === cat.id) {
      const switched = state.cat?.id !== cat.id;
      state.cat = cat; pmStore.set(PM_SELECTED_CAT_KEY, cat.id);
      if (switched) { state.records = []; state.nextCursor = null; state.summary = null; pmTrendData = null; result = null; resetCapture(); }
    }
    if (creating) pmSafeTrack("create_cat",{cat_id:cat.id}); // the events API only accepts its fixed funnel names
    go(creating ? "today" : "me");
    toast(creating ? `欢迎 ${cat.name} 来到 PetMind！以后一起温柔守护它` : `${cat.name} 的档案已更新`, creating ? "celebrate" : "");
    if (state.cat?.id === cat.id) {
      try { await loadCatData(cat.id); if (state.cat?.id === cat.id) render(); } catch (_) {}
    }
  } catch (error) {
    const message = pmCatApiError(error);
    if (form?.isConnected !== false) pmShowCatErrors(form, {}, `没能保存：${message}`);
    toast(`没能保存：${message}`);
  } finally {
    pmSavingCat = false;
    if (submit?.isConnected) { submit.disabled = false; submit.classList?.remove("is-loading"); submit.removeAttribute?.("aria-busy"); }
  }
}
function pmAuthModal() {
  const root = $("#modal-root");
  if (!root) return;
  const guest = api.tokens?.user_kind !== "registered";
  root.innerHTML = `<div class="pm-modal-backdrop"><form class="pm-modal pm-stack" id="pm-auth-form" role="dialog" aria-modal="true"><div class="pm-modal__grip"></div><h2 class="pm-modal__title">${guest ? "升级为邮箱账户" : "登录或注册"}</h2><p class="pm-modal__body">${guest ? "注册后会保留当前游客账户中的全部猫咪档案与观察记录。" : "使用邮箱登录，在其他设备查看同一份记录。"}</p><label class="pm-field"><span class="pm-label">邮箱</span><input class="pm-input" name="email" type="email" required autocomplete="email"></label><label class="pm-field"><span class="pm-label">密码（至少 8 位）</span><input class="pm-input" name="password" type="password" minlength="8" required autocomplete="current-password"></label><label class="pm-field"><span class="pm-label">试用邀请码 <i class=pm-opt>受邀注册时填写</i></span><input class="pm-input" name="invite_code" autocomplete="off"></label><div class="pm-modal__actions"><button type="button" class="pm-btn pm-btn--primary" id="register">${guest ? "注册并保留数据" : "注册新账户"}</button><button class="pm-btn pm-btn--secondary" type="submit">已有账户，登录</button></div><button type="button" class="pm-btn pm-btn--ghost" id="close-auth">取消</button></form></div>`;
  $("#close-auth").onclick = () => { root.innerHTML = ""; };
  $("#pm-auth-form").onsubmit = event => pmAuthAction(event,"login");
  $("#register").onclick = () => pmAuthAction({preventDefault(){},currentTarget:$("#pm-auth-form")},guest ? "upgrade" : "register");
}
async function pmAuthAction(event, mode) {
  event.preventDefault();
  const data = Object.fromEntries(new FormData(event.currentTarget));
  try {
    await api[mode](data.email,data.password,data.invite_code || undefined);
    clearPrivateDraft();
    const root = $("#modal-root"); if (root) root.innerHTML = "";
    await refresh(); go("today"); toast(mode === "login" ? "登录成功" : "账户创建成功");
  } catch (error) { toast(err(error)); }
}
function pmDeleteResult(row) {
  pmConfirm("删除观察记录？","记录、反馈和关联照片将被删除。",async () => {
    await api.deleteAnalysis(row); result = null; await refresh(); go("records");
  });
}
async function pmSaveFeedback() {
  const understanding = $("#understanding")?.value;
  try {
    const saved = await api.feedback(result.id,{agreement:$("#agreement")?.value || "unsure",vet_visit:$("#visit")?.value || "skip",understands_result:!understanding ? null : understanding === "yes",note:$("#feedback-note")?.value || null});
    result.feedback = saved || result.feedback;
    const agreement = $("#agreement")?.value;
    if (agreement === "agree") pmSafeTrack("result_feedback_agree",{cat_id:state.cat?.id,analysis_id:result.id});
    if (agreement === "disagree") pmSafeTrack("result_feedback_disagree",{cat_id:state.cat?.id,analysis_id:result.id});
    await refresh(); toast("反馈已保存");
  } catch (error) { toast(err(error)); }
}
async function exportModelObservation() {
  const id = result?.id, catId = state.cat?.id, accountId = api.tokens?.user_id, session = api.tokens;
  const sameAccount = () => accountId ? api.tokens?.user_id === accountId : api.tokens === session;
  const current = () => sameAccount() && result?.id === id && state.cat?.id === catId && page === "result";
  try {
    const data = await api.exportObservation(id);
    if (!current()) return;
    $("#modal-root").innerHTML = `<div class="pm-modal-backdrop"><section class="pm-modal pm-stack" role="dialog" aria-modal="true"><h2 class="pm-modal__title">导出模型观察</h2><p class="pm-modal__body">保留图片标识与模型来源，不包含人工训练标签。可复制 JSON 或下载备份。</p><textarea id="model-export-json" class="pm-textarea" readonly rows="12"></textarea><div class="pm-modal__actions"><button class="pm-btn pm-btn--secondary" id="close-export">关闭</button><button class="pm-btn pm-btn--primary" id="download-export">下载 JSON</button></div></section></div>`;
    const content = JSON.stringify(data,null,2);
    $("#model-export-json").value = content;
    $("#close-export").onclick = () => { $("#modal-root").innerHTML = ""; };
    $("#download-export").onclick = () => {
      if (!current()) { $("#modal-root").innerHTML = ""; return; }
      const url = URL.createObjectURL(new Blob([content],{type:"application/json"}));
      const link = document.createElement("a"); link.href = url; link.download = `petmind-observation-${id}.json`; link.click();
      URL.revokeObjectURL(url);
    };
  } catch (error) { if (current()) toast(err(error)); }
}

/* ------------------------------------------------------------- binding */
function bind() {
  bindAutomaticLocalization();
  const on = (selector, event, handler) => { const element = $(selector); if (element) element[event] = handler; };
  document.querySelectorAll("[data-go]").forEach(button => { button.onclick = () => go(button.dataset.go); });
  document.querySelectorAll("[data-cat-sheet]").forEach(button => { button.onclick = openSheet; });
  document.querySelectorAll("[data-switch-cat]").forEach(button => { button.onclick = () => { selectCat(button.dataset.switchCat); toast("已切换到 " + (state.cats.find(cat => cat.id === button.dataset.switchCat)?.name || "这只猫咪")); }; });
  document.querySelectorAll("[data-edit-cat]").forEach(button => { button.onclick = () => { profileCatId = button.dataset.editCat; pmCatDraft = null; profileNew = false; go("profile"); }; });
  document.querySelectorAll("[data-record]").forEach(button => { button.onclick = () => { result = state.records.find(row => row.id === button.dataset.record); go("result"); }; });
  document.querySelectorAll("[data-history-toggle]").forEach(button => { button.onclick = () => { const item = button.closest?.(".pm-history-item"); if (!item) return; const open = !item.classList.contains("is-open"); item.classList.toggle("is-open",open); button.setAttribute("aria-expanded",String(open)); }; });
  document.querySelectorAll("[data-range]").forEach(button => { button.onclick = () => { const value = button.dataset.range; pmRange = value === "all" ? "all" : Number(value); pmTrendData = null; pmLoadTrends(); render(); }; });
  document.querySelectorAll("[data-filter-risk]").forEach(button => { button.onclick = () => { pmHistoryRisk = button.dataset.filterRisk; render(); }; });
  document.querySelectorAll("[data-filter-status]").forEach(button => { button.onclick = () => { pmHistoryStatus = button.dataset.filterStatus; render(); }; });
  on("#retry-connect","onclick",pmReconnect);
  on("#auth","onclick",pmAuthModal);
  on("#profile-form","onsubmit",pmSaveProfile);
  bindCatForm($("#profile-form"));
  on("#load-more","onclick",loadMore);
  on("#photo","onchange",event => pmPreparePhoto(event.target.files?.[0]));
  on("#consent","onchange",event => { pmAnalysisConsent = event.target.checked; });
  on("#training-opt-in","onchange",event => { pmCaptureTraining = event.target.checked; });
  on("#start-camera","onclick",pmOpenCamera);
  on("#stop-camera","onclick",() => { pmStopCamera(); render(); });
  on("#take-camera-photo","onclick",pmTakePhoto);
  on("#analyze","onclick",pmSubmit);
  on("#save-feedback","onclick",pmSaveFeedback);
  on("#export-observation","onclick",exportModelObservation);
  on("#refresh-analysis","onclick",async () => {
    const actor = api.tokens?.user_id, record = result;
    try { const received = await api.analysis(record.id); if (actor !== api.tokens?.user_id || result !== record) return; result = recordFrom(received); if (isTerminal(result)) pmEventForAnalysis(result); render(); } catch (error) { toast(err(error)); }
  });
  on("#retry-analysis","onclick",async () => {
    const record = result, account = api.tokens?.user_id;
    try {
      const blob = await api.mediaImage(record.media_id);
      if (result !== record || api.tokens?.user_id !== account) return;
      const file = new File([blob],"retry-photo.jpg",{type:blob.type || "image/jpeg"});
      pmFlowDone = false; photoFile = file; setPhotoUrl(URL.createObjectURL(file)); page = "today";
      await pmRunQuality(file);
      if (photoFile === file) { forceReanalysis = true; render(); }
    } catch (error) { toast("无法读取原图，请重新选择照片。" + err(error)); }
  });
  on("#delete-record","onclick",() => pmDeleteResult(result));
  on("#delete-cat","onclick",() => { const target = pmProfileCat(); if (!target) return; pmConfirm(`删除 ${target.name} 的档案？`,"这只猫咪的档案和全部关联记录将被删除，且无法恢复。",async () => {
    await api.deleteCat(target.id); state.cats = state.cats.filter(cat => cat.id !== target.id); pmCatDraft = null; profileCatId = null;
    if (state.cat?.id === target.id) { state.cat = null; pmStore.set(PM_SELECTED_CAT_KEY, null); }
    await refresh(); go("me");
  }); });
  on("#training","onclick",async event => {
    const control = event.currentTarget, next = control.getAttribute("aria-checked") !== "true";
    try { await api.updateConsent(next); state.training = next; control.setAttribute("aria-checked",String(next)); toast("训练授权偏好已保存"); } catch (error) { toast(err(error)); }
  });
  on("#claim-pilot","onclick",async () => { try { await api.claimPilot($("#pilot-code").value); await refresh(); toast("邀请已激活"); } catch (error) { toast(err(error)); } });
  on("#logout","onclick",async () => { await api.logout(); clearPrivateDraft(); page = "today"; await refresh(); });
  on("#clear","onclick",() => pmConfirm("删除全部个人数据？","这会永久删除账户、猫咪档案、照片和观察记录。",async () => { await api.deleteAccount(); clearPrivateDraft(); page = "today"; await refresh(); },true));
}

render();
refresh({createGuest:true});
