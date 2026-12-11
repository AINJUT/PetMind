/*!
 * PetMind UI Kit v1.0 · "Warm Healing Medical" presentational helpers.
 *
 * Pure functions that return HTML / SVG strings. No DOM access, no network,
 * no app state: safe to call from app.js templates, the design preview, or
 * Node (for tests / asset generation).
 *
 *   Browser (classic script):  <script src="ui-kit.js"></script> → window.PetMindUI
 *   Browser (ES module):       import "./ui-kit.js"; const UI = window.PetMindUI;
 *   Node / CommonJS:           const UI = require("./ui-kit.js");
 *
 * Styling comes from style.css (pm-* classes) + design-tokens.css.
 * See docs/design-system-v1.md for the full contract.
 */
(function (root, factory) {
  var api = factory();
  if (typeof module === "object" && module.exports) module.exports = api;
  if (root) root.PetMindUI = api;
})(typeof window !== "undefined" ? window : typeof globalThis !== "undefined" ? globalThis : this, function () {
  "use strict";

  /* ------------------------------------------------------------------ utils */
  var uid = 0;
  function nextId(prefix) { uid += 1; return "pm-" + (prefix || "id") + "-" + uid; }

  function escapeHtml(value) {
    return String(value == null ? "" : value)
      .replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }
  function clamp(n, min, max) { return Math.min(max, Math.max(min, n)); }
  function round(n, d) { var p = Math.pow(10, d == null ? 1 : d); return Math.round(n * p) / p; }
  function attrs(map) {
    return Object.keys(map).filter(function (k) { return map[k] != null && map[k] !== false; })
      .map(function (k) { return map[k] === true ? k : k + '="' + escapeHtml(map[k]) + '"'; }).join(" ");
  }

  /* -------------------------------------------------------------- constants */
  var DISCLAIMER_TEXT = "本产品通过人工智能分析猫咪面部特征，为健康观察提供辅助信息。分析结果不能替代专业兽医检查、诊断或治疗。如果猫咪持续出现疼痛、食欲下降、活动减少、异常排泄、呼吸异常等情况，请及时咨询兽医。";

  var RISK = {
    low: { key: "low", label: "低风险", short: "低", text: "未发现明显疼痛相关迹象。", order: 1 },
    medium: { key: "medium", label: "中等风险", short: "中等", text: "检测到部分疼痛相关面部表现，建议继续观察。", order: 2 },
    high: { key: "high", label: "较高风险", short: "较高", text: "检测到较明显疼痛相关表现。", order: 3 },
    unable: { key: "unable", label: "无法判断", short: "无法判断", text: "当前照片不足以进行可靠分析。", order: 0 }
  };
  function riskMeta(level) { return RISK[normalizeRisk(level)]; }
  function normalizeRisk(level) {
    var l = String(level || "").toLowerCase();
    if (l === "low" || l === "medium" || l === "high") return l;
    if (l === "moderate") return "medium";
    return "unable";
  }

  var CAPTURE_CHECKS = [
    { key: "cat", label: "猫脸入镜" },
    { key: "frontal", label: "正脸" },
    { key: "eyes", label: "双眼" },
    { key: "ears", label: "双耳" },
    { key: "muzzle", label: "口鼻" },
    { key: "sharp", label: "清晰" },
    { key: "light", label: "光照" }
  ];

  var QUALITY_DIMS = [
    { key: "face_present", label: "猫脸存在", en: "Face Present", tip: "请确保画面中只有一只猫，并让猫脸占据引导框。" },
    { key: "face_angle", label: "正脸角度", en: "Face Angle", tip: "请等待猫咪正对镜头，避免侧脸或抬头。" },
    { key: "blur", label: "清晰度", en: "Blur", tip: "请稳住手机，等猫咪安静时再拍摄。" },
    { key: "brightness", label: "光照亮度", en: "Brightness", tip: "请移到光线柔和充足的地方，避免逆光。" },
    { key: "occlusion", label: "无遮挡", en: "Occlusion", tip: "请移开手、玩具等遮挡物。" },
    { key: "eyes_visible", label: "双眼可见", en: "Eyes Visible", tip: "请让两只眼睛都清晰出现在画面中。" },
    { key: "ears_visible", label: "双耳可见", en: "Ears Visible", tip: "请确保两只耳朵完整入镜。" },
    { key: "muzzle_visible", label: "口鼻可见", en: "Muzzle Visible", tip: "请让鼻子与嘴部完整入镜。" }
  ];
  var QUALITY_STATE_TEXT = { ok: "通过", warn: "需注意", fail: "未通过" };
  var QUALITY_FALLBACK_TIP = "请确保猫咪完整正脸入镜，避免严重逆光、模糊或遮挡后重新拍摄。";
  /**
   * Normalise one quality dimension to "ok" | "warn" | "fail".
   * Booleans come straight from the backend; anything without explicit pass proof is
   * never shown as a green pass unless the overall tier itself passed.
   */
  function qualityState(value, tierKey) {
    if (value === true) return "ok";
    if (value === false) return "fail";
    var v = String(value == null ? "" : value).toLowerCase();
    if (v === "ok" || v === "pass" || v === "passed" || v === "true") return "ok";
    if (v === "fail" || v === "failed" || v === "reject" || v === "rejected" || v === "false") return "fail";
    if (v === "warn" || v === "warning" || v === "caution") return "warn";
    return tierKey === "pass" ? "ok" : "warn";
  }

  var FGS_UNITS = [
    { key: "ear", label: "耳朵位置", en: "Ear position" },
    { key: "orbital", label: "眼眶收缩", en: "Orbital tightening" },
    { key: "muzzle", label: "口鼻紧张", en: "Muzzle tension" },
    { key: "whisker", label: "胡须变化", en: "Whisker change" },
    { key: "head", label: "头部位置", en: "Head position" }
  ];
  var FGS_STATE_TEXT = { 0: "未发现明显异常", 1: "轻度异常", 2: "明显异常", unable: "无法判断" };
  /* Feline Grimace Scale anatomical cues per action unit and score (0 / 1 / 2). */
  var FGS_ANATOMY = {
    ear: { 0: "双耳自然直立、耳廓朝前，未见外展或压低。", 1: "双耳轻度外展、略微压低，耳廓开始转向两侧。", 2: "双耳明显扁平外翻、向两侧压低，耳尖彼此远离。" },
    orbital: { 0: "双眼自然睁开，眼周肌肉放松。", 1: "眼睑轻度收紧，呈半眯状态。", 2: "明显眯眼，眼睑紧闭或呈细缝状。" },
    muzzle: { 0: "口鼻部放松，呈自然圆润的轮廓。", 1: "口鼻部轻度紧绷，轮廓开始变平。", 2: "口鼻部明显紧张，轮廓被拉长呈椭圆形。" },
    whisker: { 0: "胡须自然松弛，呈弧形向两侧垂落。", 1: "胡须轻度伸直，略向前倾。", 2: "胡须明显僵直，向前方聚拢。" },
    head: { 0: "头部自然抬起，位置高于肩线。", 1: "头部轻度低垂，与肩线大致平齐。", 2: "头部明显低垂，位置低于肩线或向下收拢。" }
  };
  var FGS_UNABLE_TEXT = "该部位未能清晰入镜，本项不计分，缺失不按 0 分处理。";
  var GENERIC_EVIDENCE = /^(演示数据|该区域未发现明显异常的面部观察特征。?|该区域观察到(轻度|明显)?变化[^。]*。?|无|暂无)$/;
  /** Score-specific anatomical description, used when the provider evidence is generic or absent. */
  function fgsAnatomy(key, score) {
    var s = normalizeScore(score);
    if (s === "unable") return FGS_UNABLE_TEXT;
    return (FGS_ANATOMY[key] || FGS_ANATOMY.ear)[s];
  }
  function isGenericEvidence(text) {
    var t = String(text == null ? "" : text).trim();
    return !t || GENERIC_EVIDENCE.test(t);
  }

  var ANALYSIS_STEPS = [
    { key: "quality", label: "照片质量检测" },
    { key: "face", label: "猫脸定位" },
    { key: "landmarks", label: "48 点面部关键点" },
    { key: "fgs", label: "FGS 五项评估" }
  ];

  /* ------------------------------------------------------------------ icons */
  var ICONS = {
    home: '<path d="M3.5 10.4 12 3.5l8.5 6.9V19a1.5 1.5 0 0 1-1.5 1.5h-4.2v-5.6H9.2v5.6H5A1.5 1.5 0 0 1 3.5 19z"/>',
    cat: '<path d="M4.5 4.5 8.2 8h7.6l3.7-3.5v8.8a7.5 7.5 0 0 1-15 0z"/><path d="M9.2 12.6v.8M14.8 12.6v.8"/><path d="m11 15.6 1 .9 1-.9"/>',
    camera: '<path d="M3.5 8.6A2.1 2.1 0 0 1 5.6 6.5h1.9l1.4-2.2h6.2l1.4 2.2h1.9a2.1 2.1 0 0 1 2.1 2.1v9.3a2.1 2.1 0 0 1-2.1 2.1H5.6a2.1 2.1 0 0 1-2.1-2.1z"/><circle cx="12" cy="13" r="3.6"/>',
    scan: '<path d="M4 8.5V5.5A1.5 1.5 0 0 1 5.5 4h3M15.5 4h3A1.5 1.5 0 0 1 20 5.5v3M20 15.5v3a1.5 1.5 0 0 1-1.5 1.5h-3M8.5 20h-3A1.5 1.5 0 0 1 4 18.5v-3"/><path d="M8 9.2 9.6 11h4.8L16 9.2v4.3a4 4 0 0 1-8 0z"/>',
    history: '<path d="M3.8 12a8.2 8.2 0 1 0 2.5-5.9L3.8 8.4"/><path d="M3.8 4v4.4h4.4"/><path d="M12 7.6V12l3 1.9"/>',
    trend: '<path d="m3.5 16.5 5.5-5.5 4 4 7.5-7.5"/><path d="M15 7.5h5.5V13"/>',
    user: '<circle cx="12" cy="8" r="3.8"/><path d="M4.5 20.5a7.5 7.5 0 0 1 15 0"/>',
    settings: '<path d="M4 7h9.5M18 7h2M4 17h3.5M12 17h8"/><circle cx="15.8" cy="7" r="2.2"/><circle cx="9.8" cy="17" r="2.2"/>',
    image: '<rect x="3.5" y="4.5" width="17" height="15" rx="2"/><path d="m3.5 16 4.8-4.8 4 4 2.7-2.7 5.5 5.5"/><circle cx="15.5" cy="9" r="1.5"/>',
    check: '<path d="m5 12.5 4.5 4.5L19 7.5"/>',
    x: '<path d="M6.5 6.5l11 11M17.5 6.5l-11 11"/>',
    alert: '<path d="M10.3 4.6 2.9 17.4A2 2 0 0 0 4.6 20.4h14.8a2 2 0 0 0 1.7-3L13.7 4.6a2 2 0 0 0-3.4 0z"/><path d="M12 9.5v4.2M12 17v.01"/>',
    info: '<circle cx="12" cy="12" r="8.5"/><path d="M12 11v5M12 7.8v.01"/>',
    shield: '<path d="M12 3.2 19.5 6v5.8c0 4.4-3.2 8-7.5 9-4.3-1-7.5-4.6-7.5-9V6z"/><path d="m8.7 12 2.3 2.3 4.3-4.6"/>',
    lock: '<rect x="5" y="10.5" width="14" height="10" rx="2.2"/><path d="M8 10.5V8a4 4 0 0 1 8 0v2.5"/><path d="M12 14.5v2"/>',
    trash: '<path d="M4.5 7h15M10 11v6M14 11v6"/><path d="m6.5 7 .9 12a1.6 1.6 0 0 0 1.6 1.5h6a1.6 1.6 0 0 0 1.6-1.5l.9-12"/><path d="M9.5 7V4.8a.8.8 0 0 1 .8-.8h3.4a.8.8 0 0 1 .8.8V7"/>',
    chevronRight: '<path d="m9.5 6 6 6-6 6"/>',
    chevronLeft: '<path d="m14.5 6-6 6 6 6"/>',
    chevronDown: '<path d="m6 9.5 6 6 6-6"/>',
    plus: '<path d="M12 5v14M5 12h14"/>',
    chevronRight: '<path d="m9 6 6 6-6 6"/>',
    chevronDown: '<path d="m6 9 6 6 6-6"/>',
    sparkle: '<path d="M12 3.5 13.7 8.3 18.5 10l-4.8 1.7L12 16.5l-1.7-4.8L5.5 10l4.8-1.7z"/><path d="m18.5 15 .6 1.7 1.7.6-1.7.6-.6 1.7-.6-1.7-1.7-.6 1.7-.6z"/>',
    heart: '<path d="M12 19.8s-7.3-4.3-7.3-10A4.1 4.1 0 0 1 12 7.2a4.1 4.1 0 0 1 7.3 2.6c0 5.7-7.3 10-7.3 10z"/>',
    eye: '<path d="M2.8 12S6.2 6 12 6s9.2 6 9.2 6-3.4 6-9.2 6-9.2-6-9.2-6z"/><circle cx="12" cy="12" r="2.8"/>',
    sun: '<circle cx="12" cy="12" r="3.8"/><path d="M12 2.8v2M12 19.2v2M2.8 12h2M19.2 12h2M5.5 5.5l1.4 1.4M17.1 17.1l1.4 1.4M5.5 18.5l1.4-1.4M17.1 6.9l1.4-1.4"/>',
    refresh: '<path d="M19.5 10.5A7.6 7.6 0 0 0 6 7.3L4.2 9"/><path d="M4.2 4.5V9h4.5"/><path d="M4.5 13.5A7.6 7.6 0 0 0 18 16.7l1.8-1.7"/><path d="M19.8 19.5V15h-4.5"/>',
    calendar: '<rect x="4" y="5.5" width="16" height="15" rx="2"/><path d="M4 10h16M8.5 3.5v4M15.5 3.5v4"/>',
    filter: '<path d="M4 5.5h16l-6.2 7.3v5.6l-3.6 1.8v-7.4z"/>',
    flash: '<path d="M13.2 3 5 13.6h6.3L10.6 21 19 10.4h-6.3z"/>',
    stethoscope: '<path d="M6.5 3.5H5v5a4.5 4.5 0 0 0 9 0v-5h-1.5"/><path d="M9.5 13v2.5a4.8 4.8 0 0 0 9.6 0v-2"/><circle cx="19.1" cy="11.3" r="2"/>',
    logout: '<path d="M14.5 4h3.8A1.7 1.7 0 0 1 20 5.7v12.6a1.7 1.7 0 0 1-1.7 1.7h-3.8"/><path d="m9.5 8-4 4 4 4M5.8 12h10"/>',
    edit: '<path d="M4.5 19.5h3.8L19 8.8 15.2 5 4.5 15.7z"/><path d="m13.5 6.7 3.8 3.8"/>',
    leaf: '<path d="M5 19c0-8 5.2-13.2 14-14-.8 8.8-6 14-14 14z"/><path d="M5 19 13 11"/>',
    doc: '<path d="M6.5 3.5h7.5l4 4v12a1 1 0 0 1-1 1H6.5a1 1 0 0 1-1-1v-15a1 1 0 0 1 1-1z"/><path d="M13.5 3.5v4.5h4.5M8.8 12.5h6.4M8.8 16h6.4"/>',
    database: '<ellipse cx="12" cy="6" rx="7.5" ry="2.8"/><path d="M4.5 6v12c0 1.5 3.4 2.8 7.5 2.8s7.5-1.3 7.5-2.8V6"/><path d="M4.5 12c0 1.5 3.4 2.8 7.5 2.8s7.5-1.3 7.5-2.8"/>',
    wechat: '<path d="M9.5 5C5.9 5 3 7.4 3 10.3c0 1.7 1 3.2 2.5 4.2L5 16.5l2.4-1.2c.7.2 1.4.3 2.1.3"/><path d="M14.8 9.6c3.4 0 6.2 2.2 6.2 5 0 1.5-.8 2.9-2.1 3.8l.4 1.9-2.2-1.1c-.7.2-1.5.3-2.3.3-3.4 0-6.2-2.2-6.2-4.9s2.8-5 6.2-5z"/>',
    phone: '<rect x="6.5" y="3" width="11" height="18" rx="2.4"/><path d="M10.5 17.8h3"/>',
    sliders: '<path d="M4 7h9.5M18 7h2M4 17h3.5M12 17h8"/><circle cx="15.8" cy="7" r="2.2"/><circle cx="9.8" cy="17" r="2.2"/>',
    flip: '<path d="M4 9.5A8 8 0 0 1 18.8 7"/><path d="M19.5 3.5V7.5h-4"/><path d="M20 14.5A8 8 0 0 1 5.2 17"/><path d="M4.5 20.5v-4h4"/>'
  };

  function icon(name, opts) {
    opts = opts || {};
    var body = ICONS[name] || ICONS.info;
    var size = opts.size || 24;
    return '<svg class="' + escapeHtml(opts.className || "pm-icon") + '" width="' + size + '" height="' + size +
      '" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="' + (opts.strokeWidth || 1.7) +
      '" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">' + body + "</svg>";
  }

  /* FGS action-unit glyphs: 40×40 fine-line, accent strokes use currentColor */
  var FGS_ICONS = {
    ear: '<path d="M8.5 31c0-7.6 5.1-12.6 11.5-12.6S31.5 23.4 31.5 31"/><path d="M10.2 22.2 8.6 8.4l8.3 7.1"/><path d="M29.8 22.2 35 11.6l-9.6 3.9" stroke-width="2"/><path d="M33.6 5.6c2.6 1.1 4.2 3.3 4.5 6.1" opacity=".75"/><path d="m36.6 11.3 1.6.5.7-1.6" opacity=".75"/><path d="M15.6 25.6v.01M24.4 25.6v.01" stroke-width="2.4"/>',
    orbital: '<path d="M5 21.2c4.6-4 9.6-6 15-6s10.4 2 15 6c-4.6 2.6-9.6 3.8-15 3.8S9.6 23.8 5 21.2z" stroke-width="2"/><path d="M17.6 19.6c.8 2.4 4 2.4 4.8 0"/><path d="M20 4.5v5.2M17.2 7l2.8 2.8L22.8 7" opacity=".75"/><path d="M20 35.5v-5.2M17.2 33l2.8-2.8 2.8 2.8" opacity=".75"/>',
    muzzle: '<path d="M8.5 23c0-6.5 5.2-11 11.5-11s11.5 4.5 11.5 11-5.2 9.4-11.5 9.4S8.5 29.5 8.5 23z" stroke-dasharray="2.4 2.6" opacity=".8"/><path d="M16.6 15.4h6.8L20 19.2z"/><path d="M20 19.2v3.2c-1 2.4-4.4 2.9-6.4 1M20 22.4c1 2.4 4.4 2.9 6.4 1" stroke-width="2"/><path d="M2.8 23h3.6M33.6 23h3.6" opacity=".75"/>',
    whisker: '<path d="M18 13.2h4l-2 2.4z"/><path d="M20 15.6v2.2c-.8 1.6-3 1.9-4.3.8M20 17.8c.8 1.6 3 1.9 4.3.8"/><path d="M14.5 17.6 2.8 12.6M14.2 20.4l-12 .2M14.8 23.2 3.6 29.2" stroke-width="2"/><path d="m25.5 17.6 11.7-5M25.8 20.4l12 .2M25.2 23.2l11.2 6" stroke-width="2"/>',
    head: '<path d="M4 23.5h32" stroke-dasharray="2.4 2.6" opacity=".7"/><path d="m12.8 21.6-1.3-9.6 6 4.5h5l6-4.5-1.3 9.6"/><path d="M12.8 21.6c0 5 3.3 8.2 7.2 8.2s7.2-3.2 7.2-8.2" stroke-width="2"/><path d="M16.8 23v.01M23.2 23v.01" stroke-width="2.4"/><path d="M33.2 27.2v7.2M30.8 32l2.4 2.4 2.4-2.4" opacity=".75"/>'
  };

  function fgsIcon(key, opts) {
    opts = opts || {};
    var size = opts.size || 40;
    return '<svg class="' + escapeHtml(opts.className || "pm-fgs-icon") + '" width="' + size + '" height="' + size +
      '" viewBox="0 0 40 40" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">' +
      (FGS_ICONS[key] || FGS_ICONS.ear) + "</svg>";
  }

  /* ------------------------------------------------------------ brand mark */
  function logo(opts) {
    opts = opts || {};
    var id = nextId("logo");
    var size = opts.size || 36;
    return '<svg class="' + escapeHtml(opts.className || "pm-brand__mark") + '" width="' + size + '" height="' + size + '" viewBox="0 0 40 40" aria-hidden="true">' +
      '<defs><linearGradient id="' + id + '" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#6A978A"/><stop offset="1" stop-color="#3B6257"/></linearGradient></defs>' +
      '<rect width="40" height="40" rx="12" fill="url(#' + id + ')"/>' +
      '<path d="M10.5 26.4V12.2l5.4 4.6h8.2l5.4-4.6v14.2c0 4-4.3 6.8-9.5 6.8s-9.5-2.8-9.5-6.8z" fill="none" stroke="#FAF8F4" stroke-width="2" stroke-linejoin="round"/>' +
      '<path d="M17.2 24.6c.9 1.2 1.8 1.8 2.8 1.8s1.9-.6 2.8-1.8" fill="none" stroke="#FAF8F4" stroke-width="1.8" stroke-linecap="round"/>' +
      '<circle cx="16" cy="21.2" r="1.3" fill="#FAF8F4"/><circle cx="24" cy="21.2" r="1.3" fill="#FAF8F4"/>' +
      '<circle cx="31.5" cy="8.5" r="3" fill="#E7B48F"/></svg>';
  }

  function brand(opts) {
    opts = opts || {};
    return '<div class="pm-brand">' + logo({ size: opts.size || 36 }) +
      '<div><div class="pm-brand__name">PetMind</div><span class="pm-brand__tag">' + escapeHtml(opts.tagline || "猫咪健康观察") + "</span></div></div>";
  }

  /* --------------------------------------------------------- cat portraits */
  var COATS = {
    ginger: { fur: "#E8B47F", shade: "#D59858", stripe: "#C27B41", muzzle: "#F8EADB", ear: "#EDB8AA", iris: "#C9B451", bgA: "#F6E9D8", bgB: "#E3EDE7" },
    grey: { fur: "#AEB7BD", shade: "#959FA6", stripe: null, muzzle: "#D9DEE1", ear: "#D9B4AE", iris: "#D9A441", bgA: "#E8EEF0", bgB: "#F4ECE2" },
    cream: { fur: "#F1E4D1", shade: "#DCC7A9", stripe: "#9C8470", muzzle: "#FBF5EC", ear: "#9C8470", iris: "#7FA6C9", bgA: "#EEF3EF", bgB: "#F7EBDD" },
    tuxedo: { fur: "#3E4441", shade: "#2E3331", stripe: null, muzzle: "#F7F5F0", ear: "#C99A93", iris: "#B9C25A", bgA: "#EFE8DE", bgB: "#E3ECE8" }
  };

  var CAT_LANDMARKS = (function () {
    var pts = [];
    // ears (5 each)
    [[58, 100], [60, 72], [64, 42], [85, 54], [104, 70]].forEach(function (p) { pts.push(p); pts.push([240 - p[0], p[1]]); });
    // face contour (14)
    [-10, 10, 30, 50, 70, 90, 110, 130, 150, 170, 190, 210, 330, 350].forEach(function (a) {
      var r = a * Math.PI / 180; pts.push([round(120 + 74 * Math.cos(r), 1), round(126 + 60 * Math.sin(r), 1)]);
    });
    // eyes (6 each)
    [[92, 122], [148, 122]].forEach(function (c) {
      [[-13, 0], [-6, -8], [6, -8], [13, 0], [6, 7], [-6, 7]].forEach(function (d) { pts.push([c[0] + d[0], c[1] + d[1]]); });
    });
    // nose + mouth (8)
    [[112, 139], [128, 139], [120, 147], [120, 154], [108, 156], [132, 156], [100, 150], [140, 150]].forEach(function (p) { pts.push(p); });
    // whisker pads (4)
    [[98, 160], [142, 160], [105, 166], [135, 166]].forEach(function (p) { pts.push(p); });
    return pts;
  })();

  /**
   * Illustrated front-facing cat portrait (design-preview stand-in for a photo).
   * opts: { coat: ginger|grey|cream|tuxedo, expression: calm|squint, crop: photo|avatar|face|capture, extra: svg string, title }
   */
  function catPortrait(opts) {
    opts = opts || {};
    var c = COATS[opts.coat] || COATS.ginger;
    var id = nextId("cat");
    var crop = opts.crop || "photo";
    // "capture" aligns eyes/ears/muzzle with catFaceGuideSvg() inside a 3:4 .pm-capture viewfinder
    var vb = crop === "avatar" ? "36 30 168 168" : crop === "face" ? "20 20 200 200" : crop === "capture" ? "-11.3 -56.5 262.5 350" : "0 0 240 240";
    var squint = opts.expression === "squint";
    var eye = function (cx, cy) {
      if (squint) {
        return '<path d="M' + (cx - 14) + " " + (cy + 2) + " Q" + cx + " " + (cy - 5) + " " + (cx + 14) + " " + (cy + 2) + " Q" + cx + " " + (cy + 5) + " " + (cx - 14) + " " + (cy + 2) + 'Z" fill="#2A2522"/>' +
          '<path d="M' + (cx - 15) + " " + (cy - 4) + " Q" + cx + " " + (cy - 10) + " " + (cx + 15) + " " + (cy - 4) + '" fill="none" stroke="' + c.shade + '" stroke-width="2.4" stroke-linecap="round"/>';
      }
      return '<ellipse cx="' + cx + '" cy="' + cy + '" rx="13" ry="10.5" fill="' + c.iris + '"/>' +
        '<ellipse cx="' + cx + '" cy="' + cy + '" rx="3.6" ry="8.6" fill="#231F1C"/>' +
        '<ellipse cx="' + cx + '" cy="' + cy + '" rx="13" ry="10.5" fill="none" stroke="#2A2522" stroke-width="1.6"/>' +
        '<circle cx="' + (cx + 4) + '" cy="' + (cy - 4) + '" r="2.4" fill="#FFFDF8"/>';
    };
    var stripes = c.stripe ? '<g stroke="' + c.stripe + '" stroke-width="3.2" stroke-linecap="round" fill="none" opacity=".8">' +
      '<path d="M112 72q2 10-1 19"/><path d="M120 66v24"/><path d="M128 72q-2 10 1 19"/>' +
      '<path d="M48 120q9 2 16 0"/><path d="M50 132q8 1 14-2"/><path d="M192 120q-9 2-16 0"/><path d="M190 132q-8 1-14-2"/></g>' : "";
    var tuxedoBlaze = opts.coat === "tuxedo" ? '<path d="M120 92c-8 14-22 30-22 48 0 18 10 30 22 30s22-12 22-30c0-18-14-34-22-48z" fill="' + c.muzzle + '"/>' : "";
    var svg = '<svg viewBox="' + vb + '" xmlns="http://www.w3.org/2000/svg" role="img" aria-label="' + escapeHtml(opts.title || "猫咪示例照片（设计预览插画）") + '" preserveAspectRatio="xMidYMid slice">' +
      "<defs>" +
      '<linearGradient id="' + id + 'bg" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="' + c.bgA + '"/><stop offset="1" stop-color="' + c.bgB + '"/></linearGradient>' +
      '<radialGradient id="' + id + 'fur" cx=".5" cy=".35" r=".75"><stop offset="0" stop-color="' + c.fur + '"/><stop offset="1" stop-color="' + c.shade + '"/></radialGradient>' +
      '<radialGradient id="' + id + 'glow" cx=".3" cy=".2" r=".6"><stop offset="0" stop-color="#FFFFFF" stop-opacity=".7"/><stop offset="1" stop-color="#FFFFFF" stop-opacity="0"/></radialGradient>' +
      "</defs>" +
      '<rect x="-60" y="-80" width="360" height="400" fill="url(#' + id + 'bg)"/>' +
      '<circle cx="40" cy="36" r="70" fill="url(#' + id + 'glow)"/>' +
      '<ellipse cx="120" cy="262" rx="104" ry="72" fill="url(#' + id + 'fur)"/>' +
      '<path d="M58 104 62 42q3-7 10-3l34 31z" fill="url(#' + id + 'fur)"/><path d="M182 104 178 42q-3-7-10-3l-34 31z" fill="url(#' + id + 'fur)"/>' +
      '<path d="M68 90 71 54l25 21z" fill="' + c.ear + '" opacity=".85"/><path d="M172 90l-3-36-25 21z" fill="' + c.ear + '" opacity=".85"/>' +
      '<path d="M120 64c42 0 74 26 77 62 3 36-30 62-77 62s-80-26-77-62c3-36 35-62 77-62z" fill="url(#' + id + 'fur)"/>' +
      tuxedoBlaze + stripes +
      '<ellipse cx="107" cy="153" rx="17" ry="13" fill="' + c.muzzle + '"/><ellipse cx="133" cy="153" rx="17" ry="13" fill="' + c.muzzle + '"/>' +
      '<ellipse cx="120" cy="168" rx="12" ry="7" fill="' + c.muzzle + '"/>' +
      eye(92, 122) + eye(148, 122) +
      '<path d="M112 139q8-3 16 0l-7 8q-1 1.4-2 0z" fill="#D98C83"/>' +
      '<path d="M120 147v6M120 153q-6 7-12 3M120 153q6 7 12 3" fill="none" stroke="#4A3B35" stroke-width="1.8" stroke-linecap="round"/>' +
      '<g stroke="#FFFDF8" stroke-width="1.3" stroke-linecap="round" opacity=".9"><path d="M98 152 50 143M98 157l-50 1M99 161 54 174"/><path d="m142 152 48-9M142 157l50 1M141 161l45 13"/></g>' +
      '<ellipse cx="78" cy="142" rx="8" ry="4" fill="#F0A79B" opacity=".22"/><ellipse cx="162" cy="142" rx="8" ry="4" fill="#F0A79B" opacity=".22"/>' +
      (opts.extra || "") + "</svg>";
    return svg;
  }

  function catPhotoDataUri(opts) {
    return "data:image/svg+xml;charset=utf-8," + encodeURIComponent(catPortrait(opts).replace("<svg ", '<svg width="480" height="480" '));
  }

  function avatar(opts) {
    opts = opts || {};
    var size = opts.size ? " pm-avatar--" + opts.size : "";
    return '<span class="pm-avatar' + size + '">' + catPortrait({ coat: opts.coat, crop: "avatar", title: opts.name ? opts.name + " 的头像" : undefined }) + "</span>";
  }

  /* ---------------------------------------------------- illustrations */
  function illustration(name) {
    var id = nextId("ill");
    if (name === "empty") {
      return '<svg viewBox="0 0 160 110" fill="none" aria-hidden="true">' +
        '<ellipse cx="80" cy="96" rx="58" ry="7" fill="#F2EFE9"/>' +
        '<path d="M34 88c-6-26 14-46 44-46 26 0 46 14 46 34 0 8-4 13-12 13H44c-5 0-9-1-10-1z" fill="#FAF1E8" stroke="#C98B63" stroke-width="2" stroke-linejoin="round"/>' +
        '<path d="M40 64 38 44l13 11M70 46l7-14 6 14" stroke="#C98B63" stroke-width="2" stroke-linejoin="round" stroke-linecap="round" fill="#FAF1E8"/>' +
        '<path d="M50 70q5 3 10 0M66 68q5 3 10 0" stroke="#596661" stroke-width="1.8" stroke-linecap="round"/>' +
        '<path d="M124 76c12 2 18 10 10 16-6 4-18 0-22-3" stroke="#C98B63" stroke-width="2" stroke-linecap="round"/>' +
        '<path d="M118 24h10l-10 10h10M134 12h7l-7 7h7" stroke="#87928E" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>';
    }
    // launch hero: portrait inside a breathing circle with a soft vitals line
    return '<svg viewBox="0 0 320 300" aria-hidden="true">' +
      '<defs><clipPath id="' + id + 'c"><circle cx="160" cy="150" r="104"/></clipPath>' +
      '<linearGradient id="' + id + 'l" x1="0" x2="1"><stop offset="0" stop-color="#4E7A6E" stop-opacity="0"/><stop offset=".5" stop-color="#4E7A6E"/><stop offset="1" stop-color="#4E7A6E" stop-opacity="0"/></linearGradient></defs>' +
      '<circle cx="160" cy="150" r="136" fill="#EBF3F0"/><circle cx="160" cy="150" r="120" fill="none" stroke="#DCEAE4" stroke-width="1.5" stroke-dasharray="3 6"/>' +
      '<g clip-path="url(#' + id + 'c)"><g transform="translate(56 46) scale(.8667)">' + catPortrait({ coat: "ginger", crop: "photo" }).replace(/^<svg[^>]*>/, "").replace(/<\/svg>$/, "") + "</g></g>" +
      '<circle cx="160" cy="150" r="104" fill="none" stroke="#FFFFFF" stroke-width="5"/>' +
      '<path d="M6 236h80l12-22 14 40 14-30 10 12h178" fill="none" stroke="url(#' + id + 'l)" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/>' +
      '<g transform="translate(250 40)"><path d="M0 26C0 10 10 0 26 0 25 16 16 26 0 26z" fill="#C98B63" opacity=".9"/><path d="M0 26 14 12" stroke="#FAF1E8" stroke-width="1.6" stroke-linecap="round"/></g>' +
      '<g transform="translate(36 60)"><circle r="16" fill="#FFFFFF"/><path d="M-6 0l4 4 8-8" stroke="#3A7A63" stroke-width="2.2" fill="none" stroke-linecap="round" stroke-linejoin="round"/></g>' +
      '<circle cx="278" cy="214" r="6" fill="#E7B48F"/><circle cx="54" cy="196" r="4" fill="#4E7A6E" opacity=".5"/></svg>';
  }

  /* ---------------------------------------------------------- risk pieces */
  function riskBadge(level, opts) {
    opts = opts || {};
    var m = riskMeta(level);
    return '<span class="pm-risk-badge' + (opts.large ? " pm-risk-badge--lg" : "") + '" data-risk="' + m.key + '">' + escapeHtml(opts.text || m.label) + "</span>";
  }

  function confidenceRing(pct, opts) {
    opts = opts || {};
    var v = pct == null ? null : clamp(Number(pct), 0, 100);
    var r = 26, len = 2 * Math.PI * r;
    var off = v == null ? len : len * (1 - v / 100);
    return '<svg class="pm-confidence__ring" viewBox="0 0 64 64" role="img" aria-label="AI 可信度 ' + (v == null ? "—" : Math.round(v) + "%") + '">' +
      '<circle cx="32" cy="32" r="' + r + '" fill="none" stroke="var(--pm-surface-sunken)" stroke-width="6"/>' +
      '<circle cx="32" cy="32" r="' + r + '" fill="none" stroke="' + (opts.color || "var(--pm-primary)") + '" stroke-width="6" stroke-linecap="round" transform="rotate(-90 32 32)" stroke-dasharray="' + round(len, 2) + '" stroke-dashoffset="' + round(off, 2) + '" style="--pm-dash:' + round(len, 2) + ';animation:pm-draw 1s var(--pm-ease) both"/>' +
      '<text class="pm-confidence__value" x="32" y="37" text-anchor="middle">' + (v == null ? "—" : Math.round(v) + "%") + "</text></svg>";
  }

  /**
   * Result hero card (PRD §18–19).
   * opts: { level, confidence (0–100), qualityScore, time, catName, photo (svg/html), note }
   */
  function riskHero(opts) {
    opts = opts || {};
    var m = riskMeta(opts.level);
    var scale = ["low", "medium", "high"].map(function (k, i) {
      return '<span class="' + (m.order > 0 && i < m.order ? "is-on" : "") + '"></span>';
    }).join("") + "<span" + (m.key === "unable" ? ' class="is-on"' : "") + "></span>";
    return '<section class="pm-risk-hero" data-risk="' + m.key + '" aria-label="当前疼痛风险">' +
      '<div class="pm-risk-hero__top"><div class="pm-grow">' +
      '<div class="pm-risk-hero__label">' + escapeHtml(opts.catName ? opts.catName + " · 当前疼痛风险" : "当前疼痛风险") + "</div>" +
      '<div class="pm-risk-hero__level"><span class="pm-risk-hero__glyph" aria-hidden="true"></span>' + escapeHtml(m.short) + "</div>" +
      '<p class="pm-risk-hero__text">' + escapeHtml(opts.text || m.text) + "</p></div>" +
      (opts.photo ? '<div class="pm-risk-hero__thumb">' + opts.photo + "</div>" : "") + "</div>" +
      '<div class="pm-risk-scale" aria-hidden="true">' + scale + "</div>" +
      '<div class="pm-risk-hero__meta">' +
      (opts.confidence != null ? "<span>AI 可信度 <b>" + Math.round(opts.confidence) + "%</b></span>" : "") +
      (opts.qualityScore != null ? "<span>照片质量 <b>" + Math.round(opts.qualityScore) + "</b>/100</span>" : "") +
      (opts.time ? "<span>分析时间 <b>" + escapeHtml(opts.time) + "</b></span>" : "") +
      (opts.note ? "<span>" + escapeHtml(opts.note) + "</span>" : "") +
      "</div></section>";
  }

  function disclaimer(opts) {
    opts = opts || {};
    return '<aside class="pm-disclaimer" role="note">' + icon("stethoscope") +
      "<div><strong>" + escapeHtml(opts.title || "医疗免责声明") + "</strong>" + escapeHtml(DISCLAIMER_TEXT) + "</div></aside>";
  }

  /* ------------------------------------------------------- FGS (§17–18) */
  function normalizeScore(score) {
    if (score === 0 || score === 1 || score === 2) return score;
    var n = Number(score);
    if (score !== null && score !== "" && (n === 0 || n === 1 || n === 2)) return n;
    return "unable";
  }

  function scoreDots(score) {
    var s = normalizeScore(score);
    if (s === "unable") return '<span class="pm-score-dots pm-score-dots--unable" aria-label="无法判断"><i></i><i></i><span class="pm-score-dots__num">—</span></span>';
    return '<span class="pm-score-dots" aria-label="评分 ' + s + ' / 2"><i class="' + (s >= 1 ? "is-on" : "") + '"></i><i class="' + (s >= 2 ? "is-on" : "") + '"></i><span class="pm-score-dots__num">' + s + "/2</span></span>";
  }

  /** item: { key: ear|orbital|muzzle|whisker|head, score: 0|1|2|null|"unable", evidence } */
  function fgsCard(item) {
    item = item || {};
    var unit = FGS_UNITS.filter(function (u) { return u.key === item.key; })[0] || FGS_UNITS[0];
    var s = normalizeScore(item.score);
    return '<article class="pm-fgs-card" data-score="' + s + '">' +
      '<div class="pm-fgs-card__icon">' + fgsIcon(unit.key) + "</div>" +
      "<div><div class=\"pm-fgs-card__head\"><h4 class=\"pm-fgs-card__name\">" + escapeHtml(item.label || unit.label) + '</h4><span class="pm-fgs-card__en">' + escapeHtml(unit.en) + "</span></div>" +
      '<div class="pm-fgs-card__state">' + scoreDots(s) + "<span>" + escapeHtml(FGS_STATE_TEXT[s]) + "</span></div></div>" +
      '<p class="pm-fgs-card__evidence">' + escapeHtml(isGenericEvidence(item.evidence) ? fgsAnatomy(unit.key, s) : item.evidence) + "</p>" +
      "</article>";
  }

  function fgsPanel(items, opts) {
    opts = opts || {};
    var byKey = {};
    (items || []).forEach(function (it) { byKey[it.key] = it; });
    var cards = FGS_UNITS.map(function (u) { return fgsCard(byKey[u.key] || { key: u.key, score: null }); }).join("");
    return '<div class="pm-fgs-grid">' + cards + "</div>" + (opts.disclaimer === false ? "" : '<div style="margin-top:var(--pm-space-4)">' + disclaimer() + "</div>");
  }

  /* -------------------------------------------------- capture (§13) */
  function catFaceGuideSvg() {
    var corner = function (x, y, dx, dy) { return '<path class="pm-guide-corner" d="M' + x + " " + (y + dy * 22) + "V" + y + "H" + (x + dx * 22) + '"/>'; };
    var marker = function (x, y, r) {
      return '<circle class="pm-guide-marker" cx="' + x + '" cy="' + y + '" r="' + r + '"/><circle class="pm-guide-marker-dot" cx="' + x + '" cy="' + y + '" r="1.8"/>';
    };
    return '<svg viewBox="0 0 240 304" preserveAspectRatio="xMidYMid meet" aria-hidden="true">' +
      corner(4, 4, 1, 1) + corner(236, 4, -1, 1) + corner(4, 300, 1, -1) + corner(236, 300, -1, -1) +
      '<g class="pm-capture__breath">' +
      '<path class="pm-guide-line" d="M40 156 52 50q3-9 11-4l37 50q20-5 40 0l37-50q8-5 11 4l12 106c14 46-22 96-80 98-58-2-94-52-80-98z"/>' +
      '<path class="pm-guide-marker" d="M70 172h100" stroke-dasharray="3 5" opacity=".6"/>' +
      marker(60, 62, 7) + marker(180, 62, 7) + marker(88, 172, 11) + marker(152, 172, 11) + marker(120, 210, 9) +
      "</g></svg>";
  }

  /** checks: { cat, frontal, eyes, ears, muzzle, sharp, light } → true | false | "warn" */
  function captureChecklist(checks) {
    checks = checks || {};
    return '<div class="pm-checklist" role="list" aria-label="实时拍摄提示">' + CAPTURE_CHECKS.map(function (c) {
      var v = checks[c.key];
      var cls = v === true ? " is-ok" : v === "warn" ? " is-warn" : "";
      var ic = v === true ? icon("check") : v === "warn" ? icon("alert") : '<svg width="14" height="14" viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="6" fill="none" stroke="currentColor" stroke-width="2" stroke-dasharray="3 3"/></svg>';
      return '<span class="pm-check-pill' + cls + '" role="listitem">' + ic + escapeHtml(c.label) + "</span>";
    }).join("") + "</div>";
  }

  function isCaptureReady(checks) {
    checks = checks || {};
    return CAPTURE_CHECKS.every(function (c) { return checks[c.key] === true; });
  }

  /**
   * Live viewfinder with silhouette guide.
   * opts: { checks, photo (svg/img html, optional), hint, readyText }
   */
  function captureViewfinder(opts) {
    opts = opts || {};
    var ready = isCaptureReady(opts.checks);
    var pending = CAPTURE_CHECKS.filter(function (c) { return (opts.checks || {})[c.key] !== true; }).map(function (c) { return c.label; });
    var banner = ready ? icon("check") + escapeHtml(opts.readyText || "可以拍摄") :
      icon("scan") + escapeHtml(pending.length === CAPTURE_CHECKS.length ? "请将猫脸对准轮廓框" : "请调整：" + pending.slice(0, 2).join("、"));
    return '<div class="pm-capture' + (ready ? " is-ready" : "") + '">' +
      (opts.photo ? '<div class="pm-capture__photo">' + opts.photo + "</div>" : "") +
      '<div class="pm-capture__vignette"></div>' +
      '<div class="pm-capture__guide">' + catFaceGuideSvg() + "</div>" +
      '<div class="pm-capture__top"><span class="pm-capture__hint">' + escapeHtml(opts.hint || "正脸 · 双眼双耳口鼻入框") + "</span></div>" +
      '<div class="pm-capture__banner" role="status" aria-live="polite">' + banner + "</div></div>";
  }

  function catFaceGuide(opts) {
    opts = opts || {};
    return '<div class="pm-stack">' + captureViewfinder(opts) + captureChecklist(opts.checks) + "</div>";
  }

  /* ----------------------------------------------- quality gate (§14) */
  function qualityTier(score) {
    var s = Number(score);
    if (!isFinite(s)) return "reject";
    return s >= 80 ? "pass" : s >= 60 ? "caution" : "reject";
  }
  var TIER = {
    pass: { color: "var(--pm-q-pass)", verdict: "照片质量良好", desc: "清晰、正面、五官完整，可直接进入 AI 分析。", notice: "sage", risk: "low" },
    caution: { color: "var(--pm-q-caution)", verdict: "可以分析，但可信度可能下降", desc: "部分拍摄条件不够理想，分析结果的可信度可能降低。建议重新拍摄以获得更可靠的结果。", notice: "amber", risk: "medium" },
    reject: { color: "var(--pm-q-reject)", verdict: "当前照片不足以进行可靠分析", desc: "请重新拍摄清晰、正面、光线充足的猫脸照片。", notice: "slate", risk: "unable" }
  };

  function qualityGauge(score, opts) {
    opts = opts || {};
    var s = clamp(Number(score) || 0, 0, 100);
    var tier = TIER[qualityTier(score)];
    var cx = 110, cy = 108, r = 86, start = 150, sweep = 240;
    var pt = function (deg) { var a = deg * Math.PI / 180; return [round(cx + r * Math.cos(a), 2), round(cy + r * Math.sin(a), 2)]; };
    var a0 = pt(start), a1 = pt(start + sweep);
    var d = "M" + a0[0] + " " + a0[1] + " A" + r + " " + r + " 0 1 1 " + a1[0] + " " + a1[1];
    var len = round(r * sweep * Math.PI / 180, 2);
    var off = round(len * (1 - s / 100), 2);
    var tick = function (v) {
      var deg = start + sweep * v / 100, a = deg * Math.PI / 180;
      var i = [round(cx + (r - 11) * Math.cos(a), 2), round(cy + (r - 11) * Math.sin(a), 2)];
      var o = [round(cx + (r + 11) * Math.cos(a), 2), round(cy + (r + 11) * Math.sin(a), 2)];
      var t = [round(cx + (r + 22) * Math.cos(a), 2), round(cy + (r + 22) * Math.sin(a), 2)];
      return '<line class="pm-gauge__tick" x1="' + i[0] + '" y1="' + i[1] + '" x2="' + o[0] + '" y2="' + o[1] + '"/>' +
        '<text class="pm-gauge__unit" x="' + t[0] + '" y="' + (t[1] + 4) + '" text-anchor="middle">' + v + "</text>";
    };
    return '<svg class="pm-gauge" viewBox="-6 -8 232 200" role="img" aria-label="照片质量分 ' + Math.round(s) + ' / 100">' +
      '<path class="pm-gauge__track" d="' + d + '" stroke-width="14"/>' +
      '<path class="pm-gauge__value" d="' + d + '" stroke-width="14" style="stroke:' + tier.color + ";--pm-dash:" + len + '" stroke-dasharray="' + len + '" stroke-dashoffset="' + off + '"/>' +
      tick(60) + tick(80) +
      '<text class="pm-gauge__label" x="110" y="76" text-anchor="middle">' + escapeHtml(opts.label || "质量分") + "</text>" +
      '<text class="pm-gauge__score" x="110" y="126" text-anchor="middle">' + Math.round(s) + "</text>" +
      '<text class="pm-gauge__unit" x="110" y="148" text-anchor="middle">/ 100</text>' +
      '<text class="pm-gauge__unit" x="' + a0[0] + '" y="' + (a0[1] + 26) + '" text-anchor="middle">0</text>' +
      '<text class="pm-gauge__unit" x="' + a1[0] + '" y="' + (a1[1] + 26) + '" text-anchor="middle">100</text>' +
      "</svg>";
  }

  /**
   * Quality Gate result card.
   * opts: { score, dimensions: { face_present: "ok"|"warn"|"fail", ... } }
   */
  function qualityGate(opts) {
    opts = opts || {};
    var tierKey = qualityTier(opts.score);
    var tier = TIER[tierKey];
    var raw = opts.dimensions || opts.checks || {};
    var dims = {};
    QUALITY_DIMS.forEach(function (d) { dims[d.key] = qualityState(raw[d.key], tierKey); });
    var grid = QUALITY_DIMS.map(function (d) {
      var st = dims[d.key];
      var ic = st === "ok" ? icon("check") : st === "warn" ? icon("alert") : icon("x");
      return '<div class="pm-q-item" data-state="' + st + '"><span class="pm-q-item__icon">' + ic + "</span><span><span class=\"pm-q-item__name\">" + escapeHtml(d.label) +
        '</span><span class="pm-q-item__state">' + QUALITY_STATE_TEXT[st] + "</span></span></div>";
    }).join("");
    var seen = {}, tipText = [];
    var addTip = function (t) { t = String(t == null ? "" : t).trim(); if (t.length >= 6 && !seen[t]) { seen[t] = true; tipText.push(t); } };
    (opts.guidance || opts.tips || opts.reasons || []).forEach(addTip);
    QUALITY_DIMS.forEach(function (d) { if (dims[d.key] === "fail") addTip(d.tip); });
    if (!tipText.length) QUALITY_DIMS.forEach(function (d) { if (dims[d.key] === "warn") addTip(d.tip); });
    if (!tipText.length && tierKey !== "pass") addTip(QUALITY_FALLBACK_TIP);
    var tips = tipText.slice(0, 4).map(function (t) { return "<li>" + escapeHtml(t) + "</li>"; });
    var guidance = tierKey === "pass" ? "" :
      '<div class="pm-notice pm-notice--' + tier.notice + '">' + icon(tierKey === "reject" ? "camera" : "info") +
      "<div><strong>" + (tierKey === "reject" ? "重新拍摄小贴士" : "想要更可靠的结果？") + "</strong>" +
      '<ul class="pm-quality__tips">' + tips.join("") + "</ul>" + "</div></div>";
    return '<section class="pm-quality" data-tier="' + tierKey + '">' +
      '<div class="pm-quality__top">' + qualityGauge(opts.score) +
      riskBadge(tier.risk, { text: tierKey === "pass" ? "通过 · 直接分析" : tierKey === "caution" ? "谨慎 · 允许分析" : "无法判断 · 需重拍" }) +
      '<h2 class="pm-quality__verdict">' + escapeHtml(tier.verdict) + '</h2><p class="pm-quality__desc">' + escapeHtml(tier.desc) + "</p></div>" +
      '<div class="pm-quality-grid">' + grid + "</div>" + guidance + "</section>";
  }

  /* ------------------------------------------- analyzing (§43 #6) */
  /** opts: { step: 0..4 (index of active step; 4 = all done), coat, photo, seconds } */
  function analyzingState(opts) {
    opts = opts || {};
    var step = clamp(opts.step == null ? 1 : opts.step, 0, ANALYSIS_STEPS.length);
    var showPoints = step >= 2;
    var points = showPoints ? '<g class="pm-analyzing__points">' + CAT_LANDMARKS.map(function (p, i) {
      return '<circle cx="' + p[0] + '" cy="' + p[1] + '" r="2.6" style="animation-delay:' + (i * 28) + 'ms"/>';
    }).join("") + "</g>" : "";
    var photo = opts.photo || catPortrait({ coat: opts.coat || "ginger", crop: "face", extra: points });
    var steps = ANALYSIS_STEPS.map(function (s, i) {
      var cls = i < step ? "is-done" : i === step ? "is-active" : "";
      var dot = i < step ? icon("check") : i === step ? "" : String(i + 1);
      var meta = i < step ? "完成" : i === step ? "进行中" : "";
      return '<li class="pm-progress-step ' + cls + '"><span class="pm-progress-step__dot">' + dot + "</span>" + escapeHtml(s.label) +
        '<span class="pm-progress-step__meta">' + meta + "</span></li>";
    }).join("");
    var pct = Math.round(step / ANALYSIS_STEPS.length * 100);
    return '<section class="pm-analyzing" aria-busy="' + (step < ANALYSIS_STEPS.length) + '">' +
      '<div class="pm-analyzing__stage"><span class="pm-analyzing__halo"></span><span class="pm-analyzing__halo2"></span><span class="pm-analyzing__ring"></span>' +
      '<div class="pm-analyzing__photo">' + photo + '<span class="pm-analyzing__beam"></span></div></div>' +
      '<div class="pm-stack pm-stack--sm"><h2 class="pm-analyzing__title">' + escapeHtml(opts.title || "正在温柔地观察它的表情…") + "</h2>" +
      '<p class="pm-analyzing__sub">' + escapeHtml(opts.subtitle || "通常需要 5–15 秒，请保持页面开启") + "</p></div>" +
      '<div class="pm-bar" style="width:100%;max-width:380px" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="' + pct + '"><span style="width:' + pct + '%"></span></div>' +
      '<ol class="pm-progress-steps">' + steps + "</ol></section>";
  }

  /* ------------------------------------------- trend chart (§22–23) */
  function smoothPath(pts, minY, maxY) {
    if (!pts.length) return "";
    var cy = function (v) { return minY == null ? v : clamp(v, minY, maxY); };
    if (pts.length === 1) return "M" + pts[0][0] + " " + pts[0][1];
    var d = "M" + pts[0][0] + " " + pts[0][1];
    for (var i = 0; i < pts.length - 1; i++) {
      var p0 = pts[i - 1] || pts[i], p1 = pts[i], p2 = pts[i + 1], p3 = pts[i + 2] || p2;
      var t = 0.14;
      var c1 = [p1[0] + (p2[0] - p0[0]) * t, cy(p1[1] + (p2[1] - p0[1]) * t)];
      var c2 = [p2[0] - (p3[0] - p1[0]) * t, cy(p2[1] - (p3[1] - p1[1]) * t)];
      d += " C" + round(c1[0], 1) + " " + round(c1[1], 1) + " " + round(c2[0], 1) + " " + round(c2[1], 1) + " " + round(p2[0], 1) + " " + round(p2[1], 1);
    }
    return d;
  }

  var RISK_COLOR = { low: "var(--pm-risk-low)", medium: "var(--pm-risk-medium)", high: "var(--pm-risk-high)", unable: "var(--pm-risk-unable)" };
  var DEFAULT_ZONES = [
    { to: 0.33, risk: "low", label: "低" },
    { to: 0.66, risk: "medium", label: "中" },
    { to: 1, risk: "high", label: "较高" }
  ];

  /**
   * Health trend chart.
   * opts: {
   *   points: [{ label: "12/05", value: 0..1 | null, risk }],  // null value = unable-to-determine record
   *   width = 640, height = 240,
   *   baseline: { mean, low, high } | null,     // individual baseline (ready=true)
   *   zones: [{ to, risk, label }]              // display-only bands; feed from calibrated backend thresholds
   *   catName
   * }
   */
  function trendChart(opts) {
    opts = opts || {};
    var W = Math.max(280, opts.width || 640), H = opts.height || 240;
    var compact = W < 460;
    var pad = { l: compact ? 30 : 38, r: compact ? 34 : 46, t: 18, b: 30 };
    var iw = W - pad.l - pad.r, ih = H - pad.t - pad.b;
    var pts = opts.points || [];
    var zones = opts.zones || DEFAULT_ZONES;
    var id = nextId("trend");
    var x = function (i) { return pad.l + (pts.length <= 1 ? iw / 2 : iw * i / (pts.length - 1)); };
    var y = function (v) { return pad.t + ih * (1 - clamp(v, 0, 1)); };
    var out = ['<svg class="pm-trend" viewBox="0 0 ' + W + " " + H + '" width="' + W + '" height="' + H + '" role="img" aria-label="' + escapeHtml((opts.catName || "") + " 疼痛风险趋势图") + '" style="height:auto;max-width:100%">'];
    out.push('<defs><linearGradient id="' + id + 'a" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#4E7A6E" stop-opacity=".2"/><stop offset="1" stop-color="#4E7A6E" stop-opacity="0"/></linearGradient></defs>');
    // risk zones
    var prev = 0;
    zones.forEach(function (z) {
      var top = y(z.to), bottom = y(prev);
      out.push('<rect x="' + pad.l + '" y="' + top + '" width="' + iw + '" height="' + round(bottom - top, 2) + '" fill="' + RISK_COLOR[z.risk] + '" opacity=".055"/>');
      out.push('<text class="pm-trend__zone-label" x="' + (W - pad.r + 8) + '" y="' + round((top + bottom) / 2 + 4, 1) + '" fill="' + RISK_COLOR[z.risk] + '">' + escapeHtml(z.label) + "</text>");
      prev = z.to;
    });
    // grid + y labels
    [0, 0.5, 1].forEach(function (v) {
      out.push('<line class="pm-trend__grid" x1="' + pad.l + '" x2="' + (W - pad.r) + '" y1="' + y(v) + '" y2="' + y(v) + '"/>');
      out.push('<text class="pm-trend__axis" x="' + (pad.l - 8) + '" y="' + (y(v) + 4) + '" text-anchor="end">' + v.toFixed(1) + "</text>");
    });
    // baseline band
    var b = opts.baseline;
    if (b && b.mean != null) {
      var bl = b.low != null ? b.low : Math.max(0, b.mean - 0.06), bh = b.high != null ? b.high : b.mean + 0.06;
      out.push('<rect class="pm-trend__baseline" x="' + pad.l + '" y="' + y(bh) + '" width="' + iw + '" height="' + round(y(bl) - y(bh), 2) + '" rx="4"/>');
      out.push('<line class="pm-trend__baseline-line" x1="' + pad.l + '" x2="' + (W - pad.r) + '" y1="' + y(b.mean) + '" y2="' + y(b.mean) + '"/>');
      out.push('<text class="pm-trend__axis" x="' + (pad.l + 6) + '" y="' + (y(bh) - 6) + '" fill="var(--pm-primary)" style="fill:var(--pm-primary)">个体基线 ' + Number(b.mean).toFixed(2) + "</text>");
    }
    // series (break line on null)
    var segs = [], cur = [];
    pts.forEach(function (p, i) {
      if (p.value == null) { if (cur.length) segs.push(cur); cur = []; } else cur.push([round(x(i), 1), round(y(p.value), 1)]);
    });
    if (cur.length) segs.push(cur);
    var lo = pad.t, hi2 = pad.t + ih;
    segs.forEach(function (s) {
      if (s.length > 1) out.push('<path class="pm-trend__area" d="' + smoothPath(s, lo, hi2) + " L" + s[s.length - 1][0] + " " + (pad.t + ih) + " L" + s[0][0] + " " + (pad.t + ih) + 'Z" fill="url(#' + id + 'a)"/>');
      out.push('<path class="pm-trend__line" d="' + smoothPath(s, lo, hi2) + '"/>');
    });
    // x labels
    var every = Math.max(1, Math.ceil(pts.length / (compact ? 4 : 7)));
    pts.forEach(function (p, i) {
      if (i % every === 0 || i === pts.length - 1) {
        if (i !== pts.length - 1 && pts.length - 1 - i < every * 0.6) return;
        out.push('<text class="pm-trend__axis" x="' + round(x(i), 1) + '" y="' + (H - 8) + '" text-anchor="middle">' + escapeHtml(p.label || "") + "</text>");
      }
    });
    // dots
    var lastIdx = -1;
    pts.forEach(function (p, i) { if (p.value != null) lastIdx = i; });
    pts.forEach(function (p, i) {
      var cx = round(x(i), 1);
      if (p.value == null) {
        out.push('<circle cx="' + cx + '" cy="' + (pad.t + ih - 6) + '" r="4" fill="var(--pm-surface)" stroke="var(--pm-risk-unable)" stroke-width="1.5" stroke-dasharray="2 2"><title>' + escapeHtml((p.label || "") + " 无法判断") + "</title></circle>");
        return;
      }
      var risk = normalizeRisk(p.risk || (p.value < 0.33 ? "low" : p.value < 0.66 ? "medium" : "high"));
      var isLast = i === lastIdx;
      if (isLast) out.push('<circle cx="' + cx + '" cy="' + y(p.value) + '" r="11" fill="' + RISK_COLOR[risk] + '" opacity=".14"/>');
      if (!compact || isLast || pts.length <= 14) {
        out.push('<circle class="pm-trend__dot" cx="' + cx + '" cy="' + y(p.value) + '" r="' + (isLast ? 5.5 : pts.length > 30 ? 2.6 : 4) + '" fill="' + RISK_COLOR[risk] + '"><title>' + escapeHtml((p.label || "") + " · " + Number(p.value).toFixed(2) + " · " + RISK[risk].label) + "</title></circle>");
      }
    });
    // deviation callout
    if (b && b.mean != null && lastIdx >= 0) {
      var lv = pts[lastIdx].value, hi = b.high != null ? b.high : b.mean + 0.06;
      if (lv > hi) {
        var lx = round(x(lastIdx), 1), ly = y(lv);
        out.push('<line x1="' + lx + '" x2="' + lx + '" y1="' + (ly + 8) + '" y2="' + y(b.mean) + '" stroke="var(--pm-risk-medium)" stroke-width="1.5" stroke-dasharray="3 3"/>');
        var tx = Math.min(lx - 10, W - pad.r - 4);
        out.push('<text class="pm-trend__callout" x="' + tx + '" y="' + (ly - 14) + '" text-anchor="end" fill="var(--pm-risk-medium)" style="fill:var(--pm-risk-medium)">高于基线 +' + (lv - b.mean).toFixed(2) + "</text>");
      }
    }
    out.push("</svg>");
    return out.join("");
  }

  function trendLegend(opts) {
    opts = opts || {};
    return '<div class="pm-trend-legend"><span><i></i>疼痛风险分</span>' +
      (opts.baseline ? '<span><i class="is-band"></i>个体基线区间</span><span><i class="is-dashed"></i>基线均值</span>' : "") +
      '<span><svg width="10" height="10" viewBox="0 0 10 10"><circle cx="5" cy="5" r="3.5" fill="none" stroke="#5C6975" stroke-dasharray="2 2"/></svg>无法判断</span></div>';
  }

  /** Compact sparkline for the home card. values: number[] (0..1, null allowed). */
  function sparkline(values, opts) {
    opts = opts || {};
    var W = opts.width || 280, H = opts.height || 64, p = 6;
    var vals = values || [];
    var id = nextId("spark");
    var pts = [];
    vals.forEach(function (v, i) { if (v != null) pts.push([round(p + (W - 2 * p) * i / Math.max(1, vals.length - 1), 1), round(p + (H - 2 * p) * (1 - clamp(v, 0, 1)), 1)]); });
    if (!pts.length) return '<svg class="pm-spark" viewBox="0 0 ' + W + " " + H + '" aria-hidden="true"></svg>';
    var last = pts[pts.length - 1];
    var lastV = vals.filter(function (v) { return v != null; }).slice(-1)[0];
    var lastRisk = lastV < 0.33 ? "low" : lastV < 0.66 ? "medium" : "high";
    return '<svg class="pm-spark" viewBox="0 0 ' + W + " " + H + '" preserveAspectRatio="none" role="img" aria-label="' + escapeHtml(opts.label || "近 7 日趋势缩略图") + '">' +
      '<defs><linearGradient id="' + id + '" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#4E7A6E" stop-opacity=".22"/><stop offset="1" stop-color="#4E7A6E" stop-opacity="0"/></linearGradient></defs>' +
      (pts.length > 1 ? '<path d="' + smoothPath(pts, p, H - p) + " L" + last[0] + " " + H + " L" + pts[0][0] + " " + H + 'Z" fill="url(#' + id + ')"/>' : "") +
      '<path d="' + smoothPath(pts, p, H - p) + '" fill="none" stroke="var(--pm-primary)" stroke-width="2" stroke-linecap="round" vector-effect="non-scaling-stroke"/>' +
      '<circle cx="' + last[0] + '" cy="' + last[1] + '" r="4" fill="' + RISK_COLOR[lastRisk] + '" stroke="#fff" stroke-width="2" vector-effect="non-scaling-stroke"/></svg>';
  }

  /** Baseline collecting state (PRD §23). opts: { count, target = 10, catName } */
  function baselineProgress(opts) {
    opts = opts || {};
    var target = opts.target || 10, count = clamp(opts.count || 0, 0, target);
    var dots = "";
    for (var i = 0; i < target; i++) dots += '<i class="' + (i < count ? "is-on" : "") + '"></i>';
    return '<section class="pm-baseline-progress" aria-label="个体基线收集进度">' +
      '<div class="pm-row pm-row--between"><span class="pm-eyebrow" style="color:var(--pm-accent-hover)">正在建立个体基线</span><span class="pm-pill pm-pill--cream">' + icon("leaf") + "个性化参考</span></div>" +
      '<div class="pm-baseline-progress__count">' + count + "<small> / " + target + " 次</small></div>" +
      '<div class="pm-baseline-dots" aria-hidden="true">' + dots + "</div>" +
      '<p class="pm-text-sm pm-text-secondary" style="margin:0">已积累 ' + count + "/" + target + " 次高质量低风险记录。再完成 " + (target - count) + " 次，" +
      escapeHtml(opts.catName || "它") + " 的趋势将对比自己的正常状态，而不只是通用标准。</p></section>";
  }

  /** Deviation notice. opts: { catName, baselineMean, today } */
  function baselineDeviation(opts) {
    opts = opts || {};
    var name = escapeHtml(opts.catName || "它");
    var high = opts.today > (opts.baselineHigh != null ? opts.baselineHigh : opts.baselineMean + 0.06);
    return '<div class="pm-deviation' + (high ? "" : " pm-deviation--calm") + '" role="status">' + icon(high ? "alert" : "check") +
      "<div><strong>" + (high ? "今天的面部状态明显高于" + name + "近期正常水平。" : "今天的面部状态与" + name + "近期正常水平接近。") + "</strong>" +
      '<div class="pm-text-xs pm-text-secondary pm-num" style="margin-top:4px">历史正常平均 Pain Score：' + Number(opts.baselineMean).toFixed(2) + " · 今天：" + Number(opts.today).toFixed(2) + "</div></div></div>";
  }

  /* -------------------------------------------------------- nav shell */
  /* One IA for every breakpoint: exactly three destinations, no capture CTA in
     the chrome. The single "拍照观察" action lives inside the 观察 page. */
  var NAV = [
    { key: "today", label: "观察", icon: "eye" },
    { key: "records", label: "记录", icon: "trend" },
    { key: "me", label: "我的", icon: "user" }
  ];

  function navButton(n, active, attr, cls) {
    var on = n.key === active;
    return '<button class="' + cls + (on ? " is-active" : "") + '" ' + attr + '="' + n.key + '"' + (on ? ' aria-current="page"' : "") + ">" +
      icon(n.icon) + "<span>" + escapeHtml(n.label) + "</span></button>";
  }

  /** Mobile frosted bar with the same 3 destinations as the rail. opts: { active, attr = "data-go" } */
  function tabBar(opts) {
    opts = opts || {};
    var attr = opts.attr || "data-go";
    return '<nav class="pm-tabbar" aria-label="主导航">' + NAV.map(function (n) { return navButton(n, opts.active, attr, "pm-tab"); }).join("") + "</nav>";
  }

  /** Desktop left rail. opts: { active, attr, footer } */
  function rail(opts) {
    opts = opts || {};
    var attr = opts.attr || "data-go";
    return '<aside class="pm-rail" aria-label="主导航">' + brand() +
      '<nav class="pm-rail__nav">' + NAV.map(function (n) { return navButton(n, opts.active, attr, "pm-rail__item"); }).join("") + "</nav>" +
      '<div class="pm-rail__foot">' + (opts.footer || '<div class="pm-rail__note">PetMind 提供健康观察辅助信息，不能替代兽医诊断。</div>') + "</div></aside>";
  }

  /* ------------------------------------------------ cat context (header + sheet) */
  /** Compact current-cat header; the only cat switcher entry. opts: { name, meta, coat, attr } */
  function catHeader(opts) {
    opts = opts || {};
    return '<button type="button" class="pm-cat-header" ' + (opts.attr || "data-cat-sheet") + ' aria-haspopup="dialog" aria-label="切换猫咪，当前：' + escapeHtml(opts.name || "") + '">' +
      avatar({ coat: opts.coat || "ginger", size: "md", name: opts.name }) +
      '<span class="pm-cat-header__text"><span class="pm-cat-header__name">' + escapeHtml(opts.name || "你的猫咪") + "</span>" +
      (opts.meta ? '<span class="pm-cat-header__meta">' + escapeHtml(opts.meta) + "</span>" : "") + "</span>" +
      '<span class="pm-cat-header__chev">' + icon("chevronDown", { size: 18 }) + "</span></button>";
  }

  /** Bottom sheet listing cats. opts: { cats: [{id,name,coat,meta}], activeId } */
  function catSheet(opts) {
    opts = opts || {};
    var rows = (opts.cats || []).map(function (c) {
      var on = c.id === opts.activeId;
      return '<button type="button" class="pm-sheet-row' + (on ? " is-active" : "") + '" data-cat="' + escapeHtml(c.id) + '"' + (on ? ' aria-current="true"' : "") + ">" +
        avatar({ coat: c.coat || "ginger", size: "sm", name: c.name }) +
        '<span class="pm-grow"><span class="pm-sheet-row__name">' + escapeHtml(c.name) + "</span>" + (c.meta ? '<span class="pm-sheet-row__meta">' + escapeHtml(c.meta) + "</span>" : "") + "</span>" +
        (on ? '<span class="pm-sheet-row__check">' + icon("check", { size: 18 }) + "</span>" : "") + "</button>";
    }).join("");
    return '<div class="pm-modal-backdrop" data-sheet-close><section class="pm-modal pm-sheet" role="dialog" aria-modal="true" aria-label="切换猫咪"><div class="pm-modal__grip"></div>' +
      '<h2 class="pm-modal__title">切换猫咪</h2><div class="pm-sheet-list">' + rows + "</div>" +
      '<button type="button" class="pm-btn pm-btn--tonal pm-btn--block" data-go="new-cat">' + icon("plus") + "添加猫咪</button></section></div>";
  }

  /** Compact green bar shown instead of the full gate when the photo passes. opts: { score } */
  function qualityPassBar(opts) {
    opts = opts || {};
    var s = opts.score == null || isNaN(Number(opts.score)) ? "—" : Math.round(Number(opts.score));
    return '<div class="pm-quality-pass" role="status">' + '<span class="pm-quality-pass__icon">' + icon("check", { size: 18 }) + "</span>" +
      '<span class="pm-grow"><strong>照片质量通过</strong><span>8 项检查均合格，可以直接开始 AI 分析。</span></span>' +
      '<span class="pm-quality-pass__score pm-num">' + s + "<em>/100</em></span></div>";
  }

  return {
    version: "1.0.0",
    // data
    RISK: RISK, FGS_UNITS: FGS_UNITS, QUALITY_DIMS: QUALITY_DIMS, CAPTURE_CHECKS: CAPTURE_CHECKS,
    ANALYSIS_STEPS: ANALYSIS_STEPS, DISCLAIMER_TEXT: DISCLAIMER_TEXT, CAT_LANDMARKS: CAT_LANDMARKS,
    // utils
    escapeHtml: escapeHtml, attrs: attrs, riskMeta: riskMeta, normalizeRisk: normalizeRisk, qualityTier: qualityTier, qualityState: qualityState, isCaptureReady: isCaptureReady,
    fgsAnatomy: fgsAnatomy, isGenericEvidence: isGenericEvidence, FGS_ANATOMY: FGS_ANATOMY,
    // primitives
    icon: icon, fgsIcon: fgsIcon, logo: logo, brand: brand, avatar: avatar, catPortrait: catPortrait, catPhotoDataUri: catPhotoDataUri, illustration: illustration,
    // components
    riskBadge: riskBadge, riskHero: riskHero, confidenceRing: confidenceRing, disclaimer: disclaimer,
    scoreDots: scoreDots, fgsCard: fgsCard, fgsPanel: fgsPanel,
    catFaceGuideSvg: catFaceGuideSvg, captureViewfinder: captureViewfinder, captureChecklist: captureChecklist, catFaceGuide: catFaceGuide,
    qualityGauge: qualityGauge, qualityGate: qualityGate,
    analyzingState: analyzingState,
    trendChart: trendChart, trendLegend: trendLegend, sparkline: sparkline, baselineProgress: baselineProgress, baselineDeviation: baselineDeviation,
    NAV: NAV, tabBar: tabBar, rail: rail, catHeader: catHeader, catSheet: catSheet, qualityPassBar: qualityPassBar
  };
});
