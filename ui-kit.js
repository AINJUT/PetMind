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
  /* Plain everyday wording of the same cue, so owners recognise it on the sofa, not only in a chart. */
  var FGS_EVERYDAY = {
    ear: { 0: "耳朵像两片竖起的小帆，安静地朝向前方。", 1: "耳朵稍稍向两侧打开，像在分神听远处的声音。", 2: "耳朵向两侧压低、贴平，整个人都在用力。" },
    orbital: { 0: "眼睛圆润放松，眼周没有用力。", 1: "眼睛半眯着，像午后有些犯困。", 2: "眼睛眯成一道细缝，眼周明显绷着劲。" },
    muzzle: { 0: "口鼻圆润柔软，嘴角自然放松。", 1: "口鼻轮廓变得略平，像轻轻抿着嘴。", 2: "口鼻被拉长绷紧，脸颊显得僵硬。" },
    whisker: { 0: "胡须柔软地向两侧弯垂。", 1: "胡须稍稍变直，微微向前探。", 2: "胡须僵直地朝前方聚拢。" },
    head: { 0: "头抬得比肩膀高，姿态舒展。", 1: "头和肩膀差不多齐平，有些提不起精神。", 2: "头垂到肩线以下，身体向内收拢。" }
  };
  var FGS_RIBBON = { 0: "放松", 1: "轻微", 2: "明显", unable: "未拍清" };
  function fgsEveryday(key, score) {
    var s = normalizeScore(score);
    if (s === "unable") return "这个部位这次没有拍清楚，本项先留白。";
    return (FGS_EVERYDAY[key] || FGS_EVERYDAY.ear)[s];
  }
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
    { key: "quality", label: "照片质检", story: "先替{name}看看这张照片：光线柔不柔、焦点稳不稳、小脸是不是正对着你。" },
    { key: "face", label: "猫脸定位", story: "在画面里轻轻找到{name}的小脸，从额头的绒毛一直框到圆圆的下巴。" },
    { key: "landmarks", label: "48 点五官描绘", story: "沿着耳尖、眼角、鼻梁和胡须垫，一笔一笔描下 48 个小小的五官坐标。" },
    { key: "fgs", label: "疼痛细微线索分析", story: "对照耳朵、眼眶、口鼻、胡须与头部姿态的细微变化，为{name}写下今天的照护小记。" }
  ];
  var ANALYSIS_DONE_STORY = "{name}的今日小记已经写好，马上为你翻开这一页。";
  function stepStory(step, name) {
    var who = String(name == null ? "" : name).trim() || "猫咪";
    var s = step >= ANALYSIS_STEPS.length ? ANALYSIS_DONE_STORY : ANALYSIS_STEPS[clamp(step, 0, ANALYSIS_STEPS.length - 1)].story;
    return s.replace(/\{name\}/g, who);
  }
  /**
   * Pure in-place progress model for the analyzing card, shared by the first render and
   * the live poll updates so both always agree. frac (0..1) creeps the bar inside a step.
   */
  function analyzingProgress(step, frac, name) {
    var total = ANALYSIS_STEPS.length;
    var s = clamp(step == null ? 0 : Math.floor(step), 0, total);
    var f = s >= total ? 0 : clamp(Number(frac) || 0, 0, 0.92);
    return {
      step: s, done: s >= total, pct: Math.round((s + f) / total * 100), story: stepStory(s, name),
      stage: s >= total ? "已完成 · 正在翻开结果" : "第 " + (s + 1) + " / " + total + " 步 · " + ANALYSIS_STEPS[s].label,
      steps: ANALYSIS_STEPS.map(function (it, i) { return { label: it.label, state: i < s ? "is-done" : i === s ? "is-active" : "", meta: i < s ? "完成" : i === s ? "进行中" : "" }; })
    };
  }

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
    tuxedo: { fur: "#3E4441", shade: "#2E3331", stripe: null, muzzle: "#F7F5F0", ear: "#C99A93", iris: "#B9C25A", bgA: "#EFE8DE", bgB: "#E3ECE8" },
    tabby: { fur: "#B39A7C", shade: "#8E7558", stripe: "#5E4B3A", muzzle: "#F1E6D6", ear: "#D9AFA4", iris: "#A9B65A", bgA: "#F1E9DC", bgB: "#E4EDE8" },
    calico: { fur: "#FBF6EE", shade: "#E9DFD0", stripe: null, muzzle: "#FFFDF8", ear: "#EDB8AA", iris: "#C9A84A", bgA: "#F7ECE0", bgB: "#E6EFEA", patches: ["#E09A5B", "#4A423D"] },
    golden: { fur: "#E9C98E", shade: "#C99F5E", stripe: null, muzzle: "#FBF1DE", ear: "#E7B3A2", iris: "#5E9C74", bgA: "#F8EEDA", bgB: "#E7EEE6" },
    silver: { fur: "#DCE1E4", shade: "#B4BCC2", stripe: "#8E979D", muzzle: "#F6F7F8", ear: "#E4B9B2", iris: "#6FA77B", bgA: "#EBF0F2", bgB: "#F4EEE6" },
    pointed: { fur: "#F2E8DA", shade: "#D9C8B2", stripe: null, muzzle: "#6B5546", ear: "#6B5546", iris: "#6E9FD6", bgA: "#EDF1F4", bgB: "#F6ECDF", mask: "#7A6253" },
    black: { fur: "#3A3735", shade: "#262422", stripe: null, muzzle: "#4A4644", ear: "#8C6E6A", iris: "#D9B43F", bgA: "#F1E9DD", bgB: "#E2EAE6" },
    white: { fur: "#FFFDF9", shade: "#ECE6DC", stripe: null, muzzle: "#FFFFFF", ear: "#F2BDB4", iris: "#7FB3D9", bgA: "#EAF1EE", bgB: "#F6ECE0" },
    hairless: { fur: "#EBC7B6", shade: "#D7A895", stripe: null, muzzle: "#F2D6C9", ear: "#E3A796", iris: "#8DB87A", bgA: "#F6ECE4", bgB: "#E6EEEA" }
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
    var patches = c.patches ? '<path d="M64 78c18-12 40-10 50 2-4 16-22 26-40 24-10-6-14-16-10-26z" fill="' + c.patches[0] + '" opacity=".92"/>' +
      '<path d="M150 72c16-4 32 4 38 18 2 12-6 22-18 22-14-2-22-12-24-24z" fill="' + c.patches[1] + '" opacity=".9"/>' : "";
    var mask = c.mask ? '<ellipse cx="120" cy="146" rx="34" ry="30" fill="' + c.mask + '" opacity=".55"/>' : "";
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
      patches + mask + tuxedoBlaze + stripes +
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
  /** "疼痛信号 1%" → label + bold value, matching the other hero meta figures. */
  function noteHtml(note) {
    const m = /^(.*\S)\s+(\S+)$/.exec(String(note));
    return m ? escapeHtml(m[1]) + " <b>" + escapeHtml(m[2]) + "</b>" : escapeHtml(note);
  }
  function riskHero(opts) {
    opts = opts || {};
    var m = riskMeta(opts.level);
    var scale = ["low", "medium", "high"].map(function (k, i) {
      return '<span class="' + (m.order > 0 && i < m.order ? "is-on" : "") + '"></span>';
    }).join("") + "<span" + (m.key === "unable" ? ' class="is-on"' : "") + "></span>";
    return '<section class="pm-risk-hero" data-risk="' + m.key + '" aria-label="当前疼痛风险">' +
      '<span class="pm-risk-hero__wash" aria-hidden="true"></span><div class="pm-risk-hero__top"><div class="pm-grow">' +
      '<div class="pm-risk-hero__label">' + escapeHtml(opts.catName ? opts.catName + " · 当前疼痛风险" : "当前疼痛风险") + "</div>" +
      '<div class="pm-risk-hero__level"><span class="pm-risk-hero__glyph" aria-hidden="true"></span>' + escapeHtml(m.short) + "</div>" +
      '<p class="pm-risk-hero__text">' + escapeHtml(opts.text || m.text) + "</p></div>" +
      (opts.photo ? '<div class="pm-risk-hero__thumb">' + opts.photo + "</div>" : opts.confidence != null ? '<div class="pm-risk-hero__ring">' + confidenceRing(opts.confidence, { color: RISK_COLOR[m.key] }) + "<span>AI 可信度</span></div>" : "") + "</div>" +
      '<div class="pm-risk-scale" aria-hidden="true">' + scale + "</div>" +
      '<div class="pm-risk-hero__meta">' +
      (opts.confidence != null ? "<span>AI 可信度 <b>" + Math.round(opts.confidence) + "%</b></span>" : "") +
      (opts.qualityScore != null ? "<span>照片质量 <b>" + Math.round(opts.qualityScore) + "</b>/100</span>" : "") +
      (opts.time ? "<span>分析时间 <b>" + escapeHtml(opts.time) + "</b></span>" : "") +
      (opts.note ? "<span>" + noteHtml(opts.note) + "</span>" : "") +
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
    return '<article class="pm-fgs-card" data-score="' + s + '" data-unit="' + unit.key + '">' +
      '<span class="pm-fgs-card__ribbon">' + escapeHtml(FGS_RIBBON[s]) + "</span>" +
      '<div class="pm-fgs-card__icon">' + fgsIcon(unit.key) + "</div>" +
      "<div><div class=\"pm-fgs-card__head\"><h4 class=\"pm-fgs-card__name\">" + escapeHtml(item.label || unit.label) + '</h4><span class="pm-fgs-card__en">' + escapeHtml(unit.en) + "</span></div>" +
      '<div class="pm-fgs-card__state">' + scoreDots(s) + "<span>" + escapeHtml(FGS_STATE_TEXT[s]) + "</span></div></div>" +
      '<p class="pm-fgs-card__daily">' + escapeHtml(fgsEveryday(unit.key, s)) + "</p>" +
      '<p class="pm-fgs-card__evidence"><span class="pm-fgs-card__evidence-tag">几何观察</span>' + escapeHtml(isGenericEvidence(item.evidence) ? fgsAnatomy(unit.key, s) : item.evidence) + "</p>" +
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
    pass: { color: "var(--pm-q-pass)", verdict: "照片质量良好", desc: "{name}的小脸清晰、端正，五官都在画面里，可以直接开始分析。", notice: "sage", risk: "low" },
    caution: { color: "var(--pm-q-caution)", verdict: "可以分析，但可信度可能下降", desc: "这张照片能看清{name}，只是有一两处拍摄条件不够理想，结果的可信度会低一些。想更稳妥，可以等它放松时再拍一张。", notice: "amber", risk: "medium" },
    reject: { color: "var(--pm-q-reject)", verdict: "当前照片不足以进行可靠分析", desc: "这一张还看不清{name}的小脸。换到柔和的光线里，等它正对你时再拍一张就好。", notice: "slate", risk: "unable" }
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
      '<h2 class="pm-quality__verdict">' + escapeHtml(tier.verdict) + '</h2><p class="pm-quality__desc">' + escapeHtml(tier.desc.replace(/\{name\}/g, String(opts.name == null ? "" : opts.name).trim() || "猫咪")) + "</p></div>" +
      '<div class="pm-quality-grid">' + grid + "</div>" + guidance + "</section>";
  }

  /* ------------------------------------------- analyzing (§43 #6) */
  /** opts: { step: 0..4 (index of active step; 4 = all done), coat, photo, seconds } */
  function analyzingState(opts) {
    opts = opts || {};
    var model = analyzingProgress(opts.step == null ? 1 : opts.step, opts.frac, opts.name);
    // The illustrated portrait always carries its 48 points; CSS reveals them from step 2 on,
    // so a live step change never has to rebuild the portrait (no flicker).
    var points = '<g class="pm-analyzing__points">' + CAT_LANDMARKS.map(function (p, i) {
      return '<circle cx="' + p[0] + '" cy="' + p[1] + '" r="2.6" style="animation-delay:' + (i * 28) + 'ms"/>';
    }).join("") + "</g>";
    var photo = opts.photo || catPortrait({ coat: opts.coat || "ginger", crop: "face", extra: points });
    var steps = model.steps.map(function (s, i) {
      return '<li class="pm-progress-step ' + s.state + '" data-analyzing-step="' + i + '"><span class="pm-progress-step__dot"><span class="pm-progress-step__check">' + icon("check") + '</span><span class="pm-progress-step__num">' + (i + 1) + "</span></span>" +
        '<span class="pm-progress-step__label">' + escapeHtml(s.label) + '</span><span class="pm-progress-step__meta" data-analyzing-meta>' + s.meta + "</span></li>";
    }).join("");
    return '<section class="pm-analyzing" data-analyzing data-step="' + model.step + '" aria-busy="' + !model.done + '">' +
      '<div class="pm-analyzing__stage"><span class="pm-analyzing__aura" aria-hidden="true"></span><span class="pm-analyzing__halo"></span><span class="pm-analyzing__halo2"></span><span class="pm-analyzing__ring"></span>' +
      '<div class="pm-analyzing__photo">' + photo + '<span class="pm-analyzing__beam"></span></div>' + botanicalSprig({ className: "pm-analyzing__sprig" }) + "</div>" +
      '<div class="pm-stack pm-stack--sm pm-analyzing__copy"><span class="pm-editorial-eyebrow">FGS STUDIO NOTES · LIVE</span><h2 class="pm-analyzing__title">' + escapeHtml(opts.title || "正在温柔地观察它的表情…") + "</h2>" +
      '<p class="pm-analyzing__sub" data-analyzing-story aria-live="polite">' + escapeHtml(model.story) + "</p></div>" +
      '<div class="pm-analyzing__meter"><div class="pm-row pm-row--between pm-analyzing__meter-head"><span data-analyzing-stage>' + escapeHtml(model.stage) + '</span><span class="pm-num" data-analyzing-pct>' + model.pct + "%</span></div>" +
      '<div class="pm-bar" role="progressbar" aria-valuemin="0" aria-valuemax="100" aria-valuenow="' + model.pct + '" data-analyzing-bar><span style="width:' + model.pct + '%"></span></div></div>' +
      '<ol class="pm-progress-steps">' + steps + "</ol>" +
      (opts.subtitle ? '<p class="pm-analyzing__foot">' + escapeHtml(opts.subtitle) + "</p>" : "") + "</section>";
  }

  /* --------------------------------------------- editorial art pieces */
  /** Delicate botanical sprig line drawing (decorative). opts: { className, size } */
  function botanicalSprig(opts) {
    opts = opts || {};
    return '<svg class="pm-sprig ' + escapeHtml(opts.className || "") + '" width="' + (opts.size || 64) + '" height="' + (opts.size || 64) + '" viewBox="0 0 64 64" fill="none" aria-hidden="true" focusable="false">' +
      '<path d="M14 56C22 42 30 30 46 10" stroke="currentColor" stroke-width="1.2" stroke-linecap="round"/>' +
      '<path d="M22 44c-7-1-11-6-11-12 6 1 10 5 11 12z" fill="currentColor" opacity=".18" stroke="currentColor" stroke-width="1"/>' +
      '<path d="M27 36c1-7 6-11 12-11-1 6-5 10-12 11z" fill="currentColor" opacity=".18" stroke="currentColor" stroke-width="1"/>' +
      '<path d="M31 30c-6-3-8-9-6-14 5 3 7 8 6 14z" fill="currentColor" opacity=".18" stroke="currentColor" stroke-width="1"/>' +
      '<path d="M38 21c3-6 8-8 13-6-3 5-8 7-13 6z" fill="currentColor" opacity=".18" stroke="currentColor" stroke-width="1"/>' +
      '<circle cx="46.5" cy="9.5" r="2.2" fill="var(--pm-gold, #C8A26A)"/><circle cx="17" cy="51" r="1.4" fill="currentColor" opacity=".5"/></svg>';
  }

  /* ------------------------------------- Bohemian caravan · 吉普赛立绘 */
  /**
   * The fourteen hand-painted Gypsy cat illustrations & tapestry, served locally from assets/gypsy/.
   * w/h are the optimized pixel sizes so the browser reserves space (no layout shift).
   */
  var GYPSY_ART = {
    hero: { file: "hero-caravan-cat.jpg", w: 960, h: 720, alt: "系着流苏围巾的虎斑猫端坐在织纹软垫上，身旁挂着一盏摩洛哥灯" },
    onboard: { file: "onboard-oracle-cat.jpg", w: 960, h: 960, alt: "铺着流苏织毯的藤篮里，蓝眼睛小猫探出头来，头顶是新月与星星" },
    capture: { file: "capture-frame-cat.jpg", w: 960, h: 960, alt: "金色月相花环中，银虎斑猫端坐着正对画面" },
    analyzing: { file: "analyzing-celestial-cat.jpg", w: 960, h: 960, alt: "月相拱门下，蓝灰色猫咪闭着眼安静端坐" },
    calm: { file: "result-calm-cat.jpg", w: 960, h: 720, alt: "阳光里，橘猫蜷在刺绣软垫上安睡，身旁是蕨草和一杯茶" },
    watch: { file: "result-watch-cat.jpg", w: 960, h: 720, alt: "新月下，灰白猫咪裹着流苏织毯安静休息" },
    records: { file: "records-journal-cat.jpg", w: 960, h: 540, alt: "三花猫趴在打开的手记旁，身边是星盘和摩洛哥花砖" },
    gallery: { file: "me-gallery-cat.jpg", w: 960, h: 540, alt: "摩洛哥阳台上，布偶猫和橘猫各自卧在织纹软垫上" },
    tea: { file: "sticker-tea-cat.jpg", w: 960, h: 960, alt: "穿孔雀绿小马甲的胖橘猫捧着摩洛哥黄铜茶杯，眯眼微笑" },
    kitten: { file: "sticker-kitten-play.jpg", w: 960, h: 960, alt: "睁着圆眼睛的小奶猫扑向一团带流苏的毛线球" },
    senior: { file: "sticker-senior-sage.jpg", w: 960, h: 960, alt: "戴黄铜圆眼镜、披梅紫披肩的长毛老猫慈祥地笑着" },
    grooming: { file: "sticker-grooming-cat.jpg", w: 960, h: 960, alt: "戴野花花冠的三花猫坐在摩洛哥地毯上开心地笑" },
    hammock: { file: "empty-hammock-cat.jpg", w: 960, h: 540, alt: "橄榄树间的彩色编织吊床里，橘色虎斑猫蜷着安睡" },
    tiles: { file: "tapestry-tile-band.jpg", w: 960, h: 540, alt: "摩洛哥花砖与基里姆织纹拼成的彩色装饰带" }
  };
  var GYPSY_BASE = "assets/gypsy/";
  function gypsyArtSrc(key) { var a = GYPSY_ART[key]; return a ? GYPSY_BASE + a.file : ""; }

  /** Crescent moon flanked by two stars: the antique-brass crest used on arches and dividers. */
  function gypsyCrest(opts) {
    opts = opts || {};
    var w = opts.size || 64;
    return '<svg class="pm-gypsy-crest ' + escapeHtml(opts.className || "") + '" width="' + w + '" height="' + Math.round(w * 0.375) + '" viewBox="0 0 64 24" fill="none" aria-hidden="true" focusable="false">' +
      '<path d="M32 3.2a8.8 8.8 0 1 0 6.4 15.1 7.2 7.2 0 1 1-6.4-15.1z" fill="currentColor"/>' +
      '<path d="M12 12l1.3-3 1.3 3 3 1.3-3 1.3-1.3 3-1.3-3-3-1.3z" fill="currentColor" opacity=".85"/>' +
      '<path d="M52 12l1.3-3 1.3 3 3 1.3-3 1.3-1.3 3-1.3-3-3-1.3z" fill="currentColor" opacity=".85"/>' +
      '<circle cx="3" cy="13.3" r="1.1" fill="currentColor" opacity=".6"/><circle cx="61" cy="13.3" r="1.1" fill="currentColor" opacity=".6"/></svg>';
  }

  /** Star-and-moon hairline divider. opts: { className, label } */
  function gypsyDivider(opts) {
    opts = opts || {};
    return '<div class="pm-gypsy-divider ' + escapeHtml(opts.className || "") + '" aria-hidden="true"><i></i>' + gypsyCrest({ size: 52 }) +
      (opts.label ? "<span>" + escapeHtml(opts.label) + "</span>" + gypsyCrest({ size: 52 }) : "") + "<i></i></div>";
  }

  /**
   * One framed 立绘. opts: { frame: "arch" | "wide" | "medallion" | "oval", className, caption, eager }
   * Purely decorative alongside real content, so it never carries data-* hooks the app binds to.
   */
  function gypsyArt(key, opts) {
    opts = opts || {};
    var a = GYPSY_ART[key];
    if (!a) return "";
    var frame = opts.frame || "arch";
    return '<figure class="pm-gypsy-art pm-gypsy-art--' + escapeHtml(frame) + " " + escapeHtml(opts.className || "") + '" data-gypsy-art="' + escapeHtml(key) + '">' +
      '<span class="pm-gypsy-art__frame"><img src="' + GYPSY_BASE + a.file + '" alt="' + escapeHtml(a.alt) + '" width="' + a.w + '" height="' + a.h + '" ' + (opts.eager ? 'decoding="sync" loading="eager" fetchpriority="high"' : 'decoding="async"' + (opts.lazy ? ' loading="lazy"' : "")) + ">" +
      '<i class="pm-gypsy-art__corner pm-gypsy-art__corner--tl"></i><i class="pm-gypsy-art__corner pm-gypsy-art__corner--tr"></i><i class="pm-gypsy-art__corner pm-gypsy-art__corner--bl"></i><i class="pm-gypsy-art__corner pm-gypsy-art__corner--br"></i></span>' +
      (frame === "arch" || frame === "medallion" ? '<span class="pm-gypsy-art__crest">' + gypsyCrest({ size: 56 }) + "</span>" : "") +
      (opts.caption ? '<figcaption class="pm-gypsy-art__caption">' + escapeHtml(opts.caption) + "</figcaption>" : "") + "</figure>";
  }

  /**
   * A small round cartoon sticker (no gilded frame): a quiet companion beside text, never a focal piece.
   * opts: { className, size } — size only reserves the box; CSS decides the rendered size.
   */
  function gypsySticker(key, opts) {
    opts = opts || {};
    var a = GYPSY_ART[key];
    if (!a) return "";
    return '<span class="pm-gypsy-sticker ' + escapeHtml(opts.className || "") + '" data-gypsy-art="' + escapeHtml(key) + '" aria-hidden="true">' +
      '<img src="' + GYPSY_BASE + a.file + '" alt="" width="' + a.w + '" height="' + a.h + '" decoding="async"' + (opts.lazy ? ' loading="lazy"' : "") + "></span>";
  }

  /**
   * Life-stage jewel story for cat cards: kitten/young (< 3y) turquoise-apricot + playful kitten,
   * adult (3–6y) saffron-terracotta + flower-crown calico, mature/senior (7y+) plum-gold + spectacled sage.
   */
  function stageArt(ageMonths) {
    var m = Number(ageMonths);
    if (ageMonths === null || ageMonths === undefined || ageMonths === "" || !isFinite(m) || m < 0) return null;
    if (m < 36) return { key: "kitten", mood: "turquoise", label: "小探险家" };
    if (m < 84) return { key: "grooming", mood: "saffron", label: "花冠旅伴" };
    return { key: "senior", mood: "plum", label: "智慧长老" };
  }

  /** "今日旅车小签": a restrained daily fortune-style care line, picked by day. */
  var CARAVAN_SLIPS = [
    "宜：在窗边留一块晒得到太阳的软垫。",
    "宜：慢慢眨眼，等它回你一个眨眼。",
    "宜：添一碗新鲜的水，放在安静的角落。",
    "宜：梳毛五分钟，顺便摸摸它哪里不舒服。",
    "宜：记下它今天的胃口，比什么都诚实。",
    "宜：在它打盹时轻轻拍一张正脸照。",
    "宜：陪它玩一会儿逗猫棒，然后让它赢。"
  ];
  function caravanSlip(dayIndex) {
    var d = Number(dayIndex);
    if (!isFinite(d)) { var now = new Date(); d = Math.floor((now - new Date(now.getFullYear(), 0, 0)) / 86400000); }
    return CARAVAN_SLIPS[((Math.floor(d) % CARAVAN_SLIPS.length) + CARAVAN_SLIPS.length) % CARAVAN_SLIPS.length];
  }

  var WEEKDAYS = ["星期日", "星期一", "星期二", "星期三", "星期四", "星期五", "星期六"];
  /** "12月11日 · 星期五 · 温柔守护日记" */
  function seasonStamp(now) {
    now = now || new Date();
    return (now.getMonth() + 1) + "月" + now.getDate() + "日 · " + WEEKDAYS[now.getDay()] + " · 温柔守护日记";
  }

  /** Rotating, loving daily care inspirations (picked by day of year). */
  var CARE_TIPS = [
    { title: "补水小心机", text: "把水碗放在离食盆远一点、安静的角落，多放一两个，猫咪会更愿意慢慢喝水。", icon: "drop" },
    { title: "阳光午睡", text: "留一块有阳光的软垫给它。舒服的猫咪会把爪子收在身下，眼睛眯成一条安心的缝。", icon: "sun" },
    { title: "耳朵的小语言", text: "放松时双耳自然朝前；如果耳朵经常向两侧压平，记下时间和场景，会是很有用的线索。", icon: "ear" },
    { title: "胡须的温度", text: "胡须柔软地向两侧垂落，通常是它心情不错。胡须紧绷前聚时，给它一点安静的空间。", icon: "leaf" },
    { title: "慢慢眨眼", text: "隔着一点距离对它慢慢眨眼，在猫咪的语言里，这表示“我很放松”。它回眨的时候，就是在回应你。", icon: "eye" },
    { title: "饭碗旁的观察", text: "食欲是最诚实的晴雨表。连续两天吃得比平时少，比任何一张照片都值得你打电话问问兽医。", icon: "heart" },
    { title: "梳毛时光", text: "每天几分钟的梳毛，是摸摸它身体有没有不舒服的地方的好机会，也是最温柔的陪伴。", icon: "sparkle" }
  ];
  function careTip(dayIndex) {
    var d = Number(dayIndex);
    if (!isFinite(d)) { var now = new Date(); d = Math.floor((now - new Date(now.getFullYear(), 0, 0)) / 86400000); }
    return CARE_TIPS[((Math.floor(d) % CARE_TIPS.length) + CARE_TIPS.length) % CARE_TIPS.length];
  }
  var DAILY_NOTES = [
    "猫咪不会说话，但它的耳朵和眼神会悄悄告诉你很多。",
    "最好的观察，是在它最放松的时候，安静地看一眼。",
    "每一张正脸照，都是它今天留给你的一行字。",
    "连续的温柔记录，比任何一次单独的结果都更懂它。",
    "它慢慢眨眼的时候，就是在说：我很安心。"
  ];
  function dailyNote(dayIndex) {
    var d = Number(dayIndex);
    if (!isFinite(d)) d = new Date().getDate();
    return DAILY_NOTES[((Math.floor(d) % DAILY_NOTES.length) + DAILY_NOTES.length) % DAILY_NOTES.length];
  }

  var REGION_WORDS = { ear: "耳朵", orbital: "眼眶", muzzle: "口鼻", whisker: "胡须", head: "头部姿态" };
  /**
   * Letter-styled care note to the guardian, tailored to the risk level, the cat's name,
   * its life stage and the facial regions that actually carried signals. Never diagnostic.
   * opts: { level, name, stage (LIFE_STAGES entry or title), regions: ["ear", ...], needsVet }
   */
  function careNote(opts) {
    opts = opts || {};
    var level = normalizeRisk(opts.level);
    var who = String(opts.name == null ? "" : opts.name).trim() || "小家伙";
    var stageTitle = opts.stage && opts.stage.title ? opts.stage.title : String(opts.stage || "");
    var regions = (opts.regions || []).map(function (k) { return REGION_WORDS[k] || k; }).filter(Boolean);
    var regionText = regions.length ? regions.slice(0, 3).join("、") : "";
    var stageLine = stageTitle ? "正处在" + stageTitle + "的" + who : who;
    var body;
    if (level === "low") {
      body = [stageLine + "今天的小脸看起来很松弛：耳朵、眼睛和胡须都在它舒服的位置上。",
        regionText ? "只有" + regionText + "有轻微的变化，记下来就好，不必紧张。" : "这是安心的一页，值得记下来。",
        "继续在相近的光线里为它拍几张，慢慢就能拼出属于" + who + "自己的“平常模样”。"];
    } else if (level === "medium") {
      body = ["今天的" + who + "，" + (regionText ? regionText + "透露出一些细微的紧绷" : "脸上有一些细微的紧绷") + "。",
        "这不一定意味着不舒服，可能只是光线、角度或一时的情绪。今晚留意一下它的食欲、喝水、上厕所和愿不愿意跳高。",
        "明天同一时间再为它拍一张，连续对照会比单次结果更有参考价值。"];
    } else if (level === "high") {
      body = [who + "今天的面部信号比较明显" + (regionText ? "，尤其是" + regionText : "") + "。请先别慌，这是一份提醒，不是诊断。",
        "如果它同时出现食欲下降、躲起来、活动变少或排泄异常，建议尽快联系兽医，带上这页记录和照片会很有帮助。",
        "接下来几天，给它一个安静温暖的角落，也请记得照顾好你自己。"];
    } else {
      body = ["这一次，我们没能看清" + who + "的小脸，所以不想替它乱下结论。",
        "等它放松地趴着、正对你的时候，在柔和的自然光下再拍一张：双耳、双眼和口鼻都入镜就好。",
        "看不清不是坏消息，只是这一页先留白。"];
    }
    if (opts.needsVet && level !== "high") body.splice(1, 0, "本次参考分已达到联系兽医的参考阈值，建议结合它的整体状态咨询兽医。");
    return '<aside class="pm-care-note" data-risk="' + level + '" aria-label="给铲屎官的照护便签">' +
      '<div class="pm-care-note__head"><span class="pm-editorial-eyebrow">CARE LETTER · 照护便签</span>' + botanicalSprig({ className: "pm-care-note__sprig", size: 40 }) + "</div>" +
      '<h3 class="pm-care-note__title">给铲屎官的照护便签</h3>' +
      '<p class="pm-care-note__salute">亲爱的铲屎官：</p>' +
      body.map(function (t) { return "<p>" + escapeHtml(t) + "</p>"; }).join("") +
      '<p class="pm-care-note__sign">PetMind 观察手记 · 仅供日常观察参考，不是诊断</p></aside>';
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
    for (var i = 0; i < target; i++) dots += '<i class="' + (i < count ? "is-on" : "") + '">' + pawIcon({ size: 14 }) + "</i>";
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
    return '<aside class="pm-rail" aria-label="主导航"><div class="pm-rail__crest">' + brand({ tagline: "猫咪旅车 · 健康手记" }) + gypsyDivider({ className: "pm-rail__rule" }) + "</div>" +
      '<nav class="pm-rail__nav">' + NAV.map(function (n) { return navButton(n, opts.active, attr, "pm-rail__item"); }).join("") + "</nav>" +
      '<div class="pm-rail__foot"><span class="pm-rail__moon" aria-hidden="true">' + gypsyCrest({ size: 72 }) + "</span>" + (opts.footer || '<div class="pm-rail__note">PetMind 提供健康观察辅助信息，不能替代兽医诊断。</div>') + "</div></aside>";
  }

  /* ------------------------------------------------ cat context (header + sheet) */
  /** Compact current-cat header; the only cat switcher entry. opts: { name, meta, coat, attr, extra (trusted HTML, e.g. humanAgePill) } */
  function catHeader(opts) {
    opts = opts || {};
    return '<button type="button" class="pm-cat-header" ' + (opts.attr || "data-cat-sheet") + ' aria-haspopup="dialog" aria-label="切换猫咪，当前：' + escapeHtml(opts.name || "") + '">' +
      avatar({ coat: opts.coat || "ginger", size: "md", name: opts.name }) +
      '<span class="pm-cat-header__text"><span class="pm-cat-header__name">' + escapeHtml(opts.name || "你的猫咪") + "</span>" +
      (opts.meta ? '<span class="pm-cat-header__meta">' + escapeHtml(opts.meta) + "</span>" : "") +
      (opts.extra ? '<span class="pm-cat-header__extra">' + opts.extra + "</span>" : "") + "</span>" +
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

  /* ------------------------------------------- cat profile · human-age delight */
  /**
   * Cat age → human-equivalent years (AAHA/AAFP feline life-stage chart).
   *   0–12 m : kitten scale 1m≈1, 2m≈3, 3m≈4, 4m≈6, 5m≈8, 6m≈10, 9m≈13, 12m≈15 (linear between anchors)
   *   12–24 m: 15 → 24 linearly
   *   > 24 m : 24 + (years − 2) × 4
   * Returns a whole number of human years, or null for missing / invalid input.
   */
  var KITTEN_SCALE = [[0, 0], [1, 1], [2, 3], [3, 4], [4, 6], [5, 8], [6, 10], [9, 13], [12, 15]];
  function catHumanAge(ageMonths) {
    if (ageMonths === null || ageMonths === undefined || ageMonths === "") return null;
    var m = Number(ageMonths);
    if (!isFinite(m) || m < 0) return null;
    var h;
    if (m <= 12) {
      for (var i = 1; i < KITTEN_SCALE.length; i++) {
        var a = KITTEN_SCALE[i - 1], b = KITTEN_SCALE[i];
        if (m <= b[0]) { h = a[1] + (m - a[0]) * (b[1] - a[1]) / (b[0] - a[0]); break; }
      }
    } else if (m <= 24) h = 15 + (m - 12) * 9 / 12;
    else h = 24 + (m / 12 - 2) * 4;
    return Math.max(m > 0 ? 1 : 0, Math.round(h));
  }

  var LIFE_STAGES = [
    { key: "baby", max: 6, title: "奶猫期", badge: "奶呼呼", tone: "peach",
      comment: "{name} 还是奶呼呼的幼儿园小团子，对世界充满好奇，每次呼噜都在向你撒娇呀。" },
    { key: "kitten", max: 12, title: "幼猫成长期", badge: "小机灵鬼", tone: "sun",
      comment: "相当于人类初中生，{name} 正是爱探险、爱黏人、精力旺盛的小机灵鬼~" },
    { key: "junior", max: 36, title: "活力青年期", badge: "青春正好", tone: "leaf",
      comment: "活力满满的大学生年纪！{name} 跑酷、巡逻、霸占键盘，都是青春正当时的证明。" },
    { key: "prime", max: 84, title: "优雅壮年期", badge: "沉稳可靠", tone: "sage",
      comment: "稳重体面的职场精英猫，{name} 外表偶尔高冷，心里其实把你当成全世界最靠谱的依靠。" },
    { key: "mature", max: 132, title: "温柔熟龄期", badge: "从容温柔", tone: "amber",
      comment: "{name} 步入从容温和的熟龄时光，更偏爱安静晒太阳和陪在你身边，定期记录日常变化会很安心哦。" },
    { key: "senior", max: Infinity, title: "珍贵老年期", badge: "老宝贝", tone: "rose",
      comment: "{name} 已经陪你走过相当于人类 {humanAge} 岁的温柔岁月，是值得捧在手心的老宝贝，平时多留意关节、食欲和舒适度吧。" }
  ];
  function catLifeStage(ageMonths) {
    var m = Number(ageMonths);
    if (ageMonths === null || ageMonths === undefined || ageMonths === "" || !isFinite(m) || m < 0) return null;
    for (var i = 0; i < LIFE_STAGES.length; i++) if (m < LIFE_STAGES[i].max) return LIFE_STAGES[i];
    return LIFE_STAGES[LIFE_STAGES.length - 1];
  }
  /** "3 岁" · "2 岁 6 个月" · "5 个月" · "不满 1 个月" */
  function formatCatAge(ageMonths) {
    var m = Math.floor(Number(ageMonths));
    if (ageMonths === null || ageMonths === undefined || ageMonths === "" || !isFinite(m) || m < 0) return "";
    if (m === 0) return "不满 1 个月";
    var y = Math.floor(m / 12), r = m % 12;
    if (!y) return r + " 个月";
    return r ? y + " 岁 " + r + " 个月" : y + " 岁";
  }
  /** Full insight: { ageMonths, ageText, humanAge, stage, comment }. Names fall back to 小家伙. */
  function catAgeInsight(ageMonths, name) {
    var stage = catLifeStage(ageMonths);
    var humanAge = catHumanAge(ageMonths);
    if (!stage || humanAge == null) return null;
    var who = String(name == null ? "" : name).trim() || "小家伙";
    return {
      ageMonths: Math.floor(Number(ageMonths)), ageText: formatCatAge(ageMonths), humanAge: humanAge,
      stage: stage, comment: stage.comment.replace(/\{name\}/g, who).replace(/\{humanAge\}/g, String(humanAge))
    };
  }
  /** Whole months between an ISO date (YYYY-MM-DD) and `now`; null if invalid or in the future. */
  function monthsSince(isoDate, now) {
    var match = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(isoDate || ""));
    if (!match) return null;
    var y = +match[1], mo = +match[2] - 1, d = +match[3];
    var born = new Date(y, mo, d);
    if (born.getFullYear() !== y || born.getMonth() !== mo || born.getDate() !== d) return null;
    now = now || new Date();
    if (born.getTime() > now.getTime()) return null;
    var months = (now.getFullYear() - y) * 12 + (now.getMonth() - mo) - (now.getDate() < d ? 1 : 0);
    return Math.max(0, months);
  }

  var STAGE_ICONS = {
    baby: '<path d="M12 20c-4.2 0-7-2.6-7-6.2 0-2.3 1.2-4 3-5l-.6-4.3 3.2 2.6h2.8l3.2-2.6-.6 4.3c1.8 1 3 2.7 3 5 0 3.6-2.8 6.2-7 6.2z"/><path d="M9.8 13.2v.01M14.2 13.2v.01M11 16.2c.6.5 1.4.5 2 0"/>',
    paw: '<ellipse cx="12" cy="15.6" rx="4.2" ry="3.6"/><circle cx="6.6" cy="10.6" r="1.9"/><circle cx="17.4" cy="10.6" r="1.9"/><circle cx="9.6" cy="6.6" r="1.9"/><circle cx="14.4" cy="6.6" r="1.9"/>'
  };
  function pawIcon(opts) {
    opts = opts || {};
    var size = opts.size || 18;
    return '<svg class="' + escapeHtml(opts.className || "pm-icon") + '" width="' + size + '" height="' + size + '" viewBox="0 0 24 24" fill="currentColor" aria-hidden="true" focusable="false">' + STAGE_ICONS.paw + "</svg>";
  }

  /**
   * Warm "人类年龄小惊喜" card. opts: { ageMonths, name, empty }.
   * Without a usable age it renders a gentle placeholder so the slot never jumps.
   */
  function humanAgeCard(opts) {
    opts = opts || {};
    var info = catAgeInsight(opts.ageMonths, opts.name);
    if (!info) {
      return '<div class="pm-age-card is-empty" data-age-card aria-live="polite">' +
        '<span class="pm-age-card__badge">' + pawIcon({ size: 20 }) + "</span>" +
        '<div class="pm-age-card__body"><span class="pm-age-card__eyebrow">人类年龄小惊喜</span>' +
        '<p class="pm-age-card__comment">' + escapeHtml(opts.empty || "填一下年龄或生日，看看它相当于人类几岁吧~") + "</p></div></div>";
    }
    var art = stageArt(info.ageMonths);
    return '<div class="pm-age-card' + (art ? " has-sticker" : "") + '" data-age-card data-stage="' + info.stage.key + '" data-tone="' + info.stage.tone + '"' + (art ? ' data-age-mood="' + art.mood + '" data-age-art="' + art.key + '"' : "") + ' aria-live="polite">' +
      (art ? gypsySticker(art.key, { className: "pm-age-card__sticker" }) : '<span class="pm-age-card__badge">' + (info.stage.key === "baby" ? icon("heart", { size: 20 }) : pawIcon({ size: 20 })) + "</span>") +
      '<div class="pm-age-card__body">' +
      '<span class="pm-age-card__eyebrow">人类年龄小惊喜 · ' + escapeHtml(info.ageText) + "</span>" +
      '<strong class="pm-age-card__headline">相当于人类约 <em class="pm-num">' + info.humanAge + "</em> 岁</strong>" +
      '<span class="pm-age-card__stage"><span class="pm-pill pm-age-card__pill">' + escapeHtml(info.stage.title) + "</span>" +
      '<span class="pm-age-card__tag">' + escapeHtml(info.stage.badge) + "</span></span>" +
      '<p class="pm-age-card__comment">“' + escapeHtml(info.comment) + "”</p></div></div>";
  }
  /** Compact daily pill: "3 岁 · 人类约 28 岁". */
  function humanAgePill(ageMonths) {
    var info = catAgeInsight(ageMonths, "");
    if (!info) return "";
    return '<span class="pm-age-pill" data-stage="' + info.stage.key + '">' + pawIcon({ size: 12 }) +
      escapeHtml(info.ageText) + " · 人类约 " + info.humanAge + " 岁</span>";
  }

  /* Curated breeds → default illustrated coat. */
  var CAT_BREEDS = [
    { label: "英国短毛猫", coat: "grey" }, { label: "美国短毛猫", coat: "silver" }, { label: "布偶猫", coat: "cream" },
    { label: "橘猫", coat: "ginger" }, { label: "狸花猫", coat: "tabby" }, { label: "三花猫", coat: "calico" },
    { label: "奶牛猫", coat: "tuxedo" }, { label: "金渐层", coat: "golden" }, { label: "银渐层", coat: "silver" },
    { label: "暹罗猫", coat: "pointed" }, { label: "缅因猫", coat: "tabby" }, { label: "加菲猫", coat: "ginger" },
    { label: "无毛猫", coat: "hairless" }, { label: "苏格兰折耳猫", coat: "grey" }, { label: "德文卷毛猫", coat: "cream" },
    { label: "中华田园猫", coat: "tabby" }, { label: "其他", coat: null }
  ];
  var CAT_COATS = [
    { label: "橘色", coat: "ginger" }, { label: "狸花", coat: "tabby" }, { label: "蓝灰", coat: "grey" },
    { label: "银色", coat: "silver" }, { label: "金色", coat: "golden" }, { label: "奶油重点色", coat: "cream" },
    { label: "三花", coat: "calico" }, { label: "黑白", coat: "tuxedo" }, { label: "纯黑", coat: "black" },
    { label: "纯白", coat: "white" }, { label: "重点色", coat: "pointed" }
  ];
  var COAT_WORDS = [[/三花|玳瑁|calico/i, "calico"], [/奶牛|黑白|tuxedo/i, "tuxedo"], [/重点|暹罗|海豹|point/i, "pointed"],
    [/金/, "golden"], [/银|silver/i, "silver"], [/狸|虎斑|tabby/i, "tabby"], [/橘|橙|红|ginger|orange/i, "ginger"],
    [/蓝|灰|grey|gray|blue/i, "grey"], [/奶油|奶|米|cream/i, "cream"], [/黑|black/i, "black"], [/白|white/i, "white"], [/无毛|hairless/i, "hairless"]];
  /** Resolve the illustrated avatar coat from a coat colour (label or key) and/or breed. */
  function coatKey(coatColor, breed) {
    var c = String(coatColor == null ? "" : coatColor).trim();
    if (c && COATS[c]) return c;
    for (var i = 0; c && i < CAT_COATS.length; i++) if (CAT_COATS[i].label === c) return CAT_COATS[i].coat;
    for (var j = 0; c && j < COAT_WORDS.length; j++) if (COAT_WORDS[j][0].test(c)) return COAT_WORDS[j][1];
    var b = String(breed == null ? "" : breed).trim();
    for (var k = 0; b && k < CAT_BREEDS.length; k++) if (CAT_BREEDS[k].label === b && CAT_BREEDS[k].coat) return CAT_BREEDS[k].coat;
    for (var n = 0; b && n < COAT_WORDS.length; n++) if (COAT_WORDS[n][0].test(b)) return COAT_WORDS[n][1];
    return "ginger";
  }
  /**
   * Breed quick-pick chips + "其他" custom input. opts: { value, name }
   * A value outside the curated list selects 其他 and pre-fills the custom input.
   */
  function breedPicker(opts) {
    opts = opts || {};
    var value = String(opts.value == null ? "" : opts.value).trim();
    var known = CAT_BREEDS.some(function (b) { return b.label === value && b.label !== "其他"; });
    var custom = value && !known;
    var chips = CAT_BREEDS.map(function (b) {
      var on = b.label === "其他" ? custom : b.label === value;
      return '<button type="button" class="pm-chip pm-breed-chip' + (on ? " is-selected" : "") + '" data-breed="' + escapeHtml(b.label) + '" aria-pressed="' + on + '">' +
        (b.coat ? '<span class="pm-breed-chip__dot" data-coat="' + b.coat + '"></span>' : "") + escapeHtml(b.label === "其他" ? "其他品种" : b.label) + "</button>";
    }).join("");
    return '<div class="pm-breed-picker" data-breed-picker><div class="pm-chip-group pm-breed-chips" role="group" aria-label="选择品种">' + chips + "</div>" +
      '<input class="pm-input pm-breed-custom" name="breed_custom" maxlength="100" placeholder="写下它的品种，例如：孟加拉豹猫" value="' + escapeHtml(custom ? value : "") + '"' + (custom ? "" : " hidden") + ">" +
      '<input type="hidden" name="breed" value="' + escapeHtml(custom ? "其他" : value) + '"></div>';
  }
  /** Coat colour chips. opts: { value } */
  function coatPicker(opts) {
    opts = opts || {};
    var value = String(opts.value == null ? "" : opts.value).trim();
    var chips = CAT_COATS.map(function (c) {
      var on = c.label === value || (c.coat === value && !CAT_COATS.some(function (x) { return x.label === value; }));
      return '<button type="button" class="pm-chip pm-coat-chip' + (on ? " is-selected" : "") + '" data-coat-pick="' + escapeHtml(c.label) + '" aria-pressed="' + on + '">' +
        '<span class="pm-breed-chip__dot" data-coat="' + c.coat + '"></span>' + escapeHtml(c.label) + "</button>";
    }).join("");
    return '<div class="pm-chip-group pm-coat-chips" role="group" aria-label="选择毛色">' + chips + "</div>" +
      '<input type="hidden" name="coat_color" value="' + escapeHtml(value) + '">';
  }

  /** Time-of-day greeting with a gentle companion line. */
  function dayGreeting(hour, name) {
    var h = Number(hour);
    var who = String(name == null ? "" : name).trim();
    var g = !isFinite(h) || h < 5 ? ["夜深了", "早点休息吧，{name}也会在你身边安静地打个盹。"]
      : h < 9 ? ["早安", "新的一天，和{name}一起慢慢醒来，留意它今天的小表情。"]
      : h < 12 ? ["上午好", "今天也和{name}一起，留心它藏起来的小情绪。"]
      : h < 17 ? ["午后暖阳", "趁{name}晒太阳发呆的时候，轻轻拍一张就好。"]
      : h < 20 ? ["傍晚好", "忙完一天，看看{name}今天过得舒不舒服吧。"]
      : ["夜深了", "灯光柔和的时候，{name}最放松，也最适合温柔地看看它。"];
    return { title: g[0], line: g[1].replace(/\{name\}/g, who || "猫咪") };
  }

  /** Compact green bar shown instead of the full gate when the photo passes. opts: { score } */
  function qualityPassBar(opts) {
    opts = opts || {};
    var s = opts.score == null || isNaN(Number(opts.score)) ? "—" : Math.round(Number(opts.score));
    return '<div class="pm-quality-pass" role="status">' + '<span class="pm-quality-pass__icon">' + icon("check", { size: 18 }) + "</span>" +
      '<span class="pm-grow"><strong>照片质量通过</strong><span>' + escapeHtml((String(opts.name == null ? "" : opts.name).trim() || "猫咪") + "的小脸清晰端正，光线、角度和五官 8 项检查都合格，可以开始分析了。") + "</span></span>" +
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
    GYPSY_ART: GYPSY_ART, gypsyArt: gypsyArt, gypsySticker: gypsySticker, stageArt: stageArt, gypsyArtSrc: gypsyArtSrc, gypsyCrest: gypsyCrest, gypsyDivider: gypsyDivider, caravanSlip: caravanSlip, CARAVAN_SLIPS: CARAVAN_SLIPS,
    analyzingState: analyzingState, analyzingProgress: analyzingProgress, botanicalSprig: botanicalSprig, seasonStamp: seasonStamp,
    careTip: careTip, CARE_TIPS: CARE_TIPS, dailyNote: dailyNote, careNote: careNote, fgsEveryday: fgsEveryday,
    trendChart: trendChart, trendLegend: trendLegend, sparkline: sparkline, baselineProgress: baselineProgress, baselineDeviation: baselineDeviation,
    NAV: NAV, tabBar: tabBar, rail: rail, catHeader: catHeader, catSheet: catSheet, qualityPassBar: qualityPassBar,
    // cat profile delight
    catHumanAge: catHumanAge, catLifeStage: catLifeStage, catAgeInsight: catAgeInsight, formatCatAge: formatCatAge, monthsSince: monthsSince,
    humanAgeCard: humanAgeCard, humanAgePill: humanAgePill, pawIcon: pawIcon, LIFE_STAGES: LIFE_STAGES,
    CAT_BREEDS: CAT_BREEDS, CAT_COATS: CAT_COATS, coatKey: coatKey, breedPicker: breedPicker, coatPicker: coatPicker, dayGreeting: dayGreeting
  };
});
