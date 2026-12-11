# PetMind Design System v1.0 — "Warm Healing Medical"（温暖治愈医疗风）

Handoff for Wave 2. It explains how to wire `index.html` and `app.js` to the new visual layer without editing the design files.

| File | Role |
|---|---|
| `design-tokens.css` | All CSS custom properties (`--pm-*`) plus aliases for the legacy variable names. `style.css` imports it, so `index.html` keeps linking only `style.css`. |
| `style.css` | Layer 0 is the reset. Layer 1 re-themes the **existing** `app.js` classes (`.btn`, `.card`, `.sidebar`, `.status.medium` …), so the current app picks up the new look with no code change. Layer 2 is the new `pm-*` component library. |
| `ui-kit.js` | Pure render helpers. Each one returns an HTML/SVG **string**, with no DOM access, network calls or state. It exposes `window.PetMindUI` and `module.exports`. |
| `assets/` | Standalone SVGs: `icons/` (37 × 24px line icons), `fgs/` (5 FGS action-unit glyphs), `brand/logo-mark.svg`, and `illustrations/` (launch hero, empty state, cat-face guide, sample cats). The same artwork is built into `ui-kit.js`, so the app needs no extra requests. |
| `design-preview.html` | Standalone interactive showcase of all 10 PRD §43 screens. It has a mobile 390 / desktop toggle and state variants. Open it from any static server, e.g. `python -m http.server`. Add `?frame=1#s=<1-10>&v=<variant>` to render a single screen at the real viewport size. |

> All sample content in the preview is marked **设计预览示例**. The cat photos are illustrations, not real data.

---

## 1. Tokens (`design-tokens.css`)

| Group | Tokens |
|---|---|
| Canvas | `--pm-bg #FAF8F4` · `--pm-surface #FFF` · `--pm-surface-subtle #F2EFE9` · `--pm-surface-sunken` · `--pm-surface-glass` · `--pm-border #E8E3DA` · `--pm-border-strong` · `--pm-divider` |
| Brand | `--pm-primary #4E7A6E` · `--pm-primary-hover #3B6257` · `--pm-primary-wash #EBF3F0` · `--pm-accent #C98B63` · `--pm-accent-wash #FAF1E8` |
| Ink | `--pm-ink #1E2A26` · `--pm-ink-secondary #596661` · `--pm-ink-muted #87928E` · `--pm-ink-faint` |
| Risk | `--pm-risk-{low,medium,high,unable}`, each with `-bg` and `-line` variants (low `#3A7A63/#E8F5EF`, medium `#B5721E/#FDF3E1`, high `#BE483E/#FBEBE9`, unable `#5C6975/#EEF1F4`) |
| Quality | `--pm-q-pass` / `--pm-q-caution` / `--pm-q-reject` |
| Type | `--pm-font` (PingFang SC → Hiragino → YaHei → Noto Sans SC), `--pm-font-num`, `--pm-text-2xs … --pm-text-4xl` (11 → 38px), `--pm-leading*`, `--pm-weight-*` |
| Space / radius | `--pm-space-1 … -10` (4pt rhythm), `--pm-radius-xs … -xl`, `--pm-radius-pill` |
| Elevation | `--pm-shadow-xs/sm` · `--pm-shadow` (`0 4px 20px rgba(31,42,38,.055)`) · `--pm-shadow-lg` · `--pm-shadow-primary` · `--pm-focus-ring` |
| Layout | `--pm-content-max 1040px` · `--pm-rail-width 248px` · `--pm-tabbar-height 64px` · `--pm-safe-bottom` |
| Motion | `--pm-ease`, `--pm-ease-spring`, `--pm-dur-fast/-/-slow`, `--pm-breath 3.2s`. These collapse to 0 under `prefers-reduced-motion`. |
| Legacy aliases | `--green --deep --ink --muted --line --cream --orange` now resolve to the tokens above |

Show every number with `font-variant-numeric: tabular-nums`. Use the utility `.pm-num` for this; the score, chart, history and stat components already apply it.

---

## 2. App shell

```html
<div class="pm-app">                      <!-- add pm-app--bare for launch / analyzing (no nav) -->
  ${PetMindUI.rail({ active: "home" })}   <!-- ≥960px: sticky left rail (hidden on mobile) -->
  <main class="pm-main"><div class="pm-content">
    <header class="pm-topbar">…<h1 class="pm-topbar__title">首页</h1><div class="pm-topbar__actions">…</div></header>
    <div class="pm-page-head"><h1>…</h1><p>…</p></div>
    …
  </div></main>
  ${PetMindUI.tabBar({ active: "home" })} <!-- <960px: floating frosted 5-tab bar (hidden on desktop) -->
</div>
```

* Breakpoints: mobile-first. `720px` switches to 2-column forms and grids. `960px` switches to the desktop workspace: left rail, content column up to 1040px.
* Nav keys emitted via `data-go` (configurable with `attr`): `home · profile · capture · history · me` (tab bar) and `home · profile · history · trend · me` (rail), plus `capture` on the rail CTA. Hook these into `app.js`'s existing `[data-go]` router.
* `.pm-only-mobile` / `.pm-only-desktop` show or hide elements at the 960px breakpoint.
* Layout helpers: `.pm-stack(--sm|--lg)`, `.pm-row(--between|--wrap)`, `.pm-grow`, `.pm-grid(--2|--3|--main)`. `--main` is 1.55fr / 1fr on desktop.

---

## 3. Component classes

| Component | Markup / classes |
|---|---|
| Card | `.pm-card` (+ `--flat`, `--subtle`, `--sage`, `--cream`, `--interactive`), `.pm-card__head/__title/__sub` |
| Button | `.pm-btn` + `--primary`, `--secondary`, `--tonal`, `--ghost`, `--danger`, `--danger-soft`, `--hero` (58px CTA), `--sm`, `--block`; `.pm-link`, `.pm-icon-btn` |
| Pills | `.pm-pill` (+ `--sage`, `--cream`, `--outline`, `--sample`), `.pm-chip` with `aria-pressed="true"` or `.is-selected`, `.pm-chip-group` |
| Risk badge | `<span class="pm-risk-badge" data-risk="low|medium|high|unable">`. Any element with `data-risk` exposes `--c` / `--bg` / `--line` |
| Forms | `.pm-field`, `.pm-label` (with `.pm-req`, `.pm-opt`), `.pm-hint`, `.pm-input`, `.pm-select`, `.pm-textarea`, `.pm-input-group` + `__suffix`, `.pm-form-grid` (`.pm-span-2`), `.pm-fieldset` |
| Segmented | `.pm-segmented(--block) > button[aria-selected="true"]` |
| Switch | `<button class="pm-switch" role="switch" aria-checked="true">` |
| Consent | `<label class="pm-consent"><input type="checkbox"><span><span class="pm-consent__title">…</span><span class="pm-consent__desc">…</span></span></label>` |
| List / settings | `.pm-list > .pm-list__item` (`li` or `button`; `--danger`), `__icon(--cream|--danger|--slate)`, `__title`, `__desc`, `__chev`; `.pm-section-label` |
| Avatar / multi-cat | `.pm-avatar(--sm|--lg|--xl)`, `.pm-cat-switcher > .pm-cat-chip(.is-active | --add)` |
| Modal | `.pm-modal-backdrop > .pm-modal[role=dialog]` with `__grip`, `__icon`, `__title`, `__body`, `__actions`. It is a bottom sheet on mobile and a centered dialog from 720px |
| Toast | `.pm-toast` + `.is-visible`. Legacy `#toast.show` is also styled |
| Skeleton | `.pm-skeleton(--circle|--text)` |
| Notices | `.pm-notice(--sage|--amber|--coral|--slate)`, `.pm-disclaimer`, `.pm-deviation(--calm)`, `.pm-summary` |
| Home | `.pm-today` (`__cat`, `__name`, `__meta`, `__status`, `__headline`, `__facts` > `.pm-fact`), `.pm-spark`, `.pm-stat` |
| Capture | `.pm-capture(.is-ready)`, `.pm-checklist > .pm-check-pill(.is-ok|.is-warn)`, `.pm-shutter(.is-ready)`, `.pm-shutter-row`, `.pm-shutter-side` |
| Quality | `.pm-quality`, `.pm-gauge`, `.pm-quality-grid > .pm-q-item[data-state=ok|warn|fail]` |
| Analyzing | `.pm-analyzing`, `.pm-progress-steps > .pm-progress-step(.is-done|.is-active)`, `.pm-bar > span` |
| Result | `.pm-risk-hero[data-risk]`, `.pm-risk-scale`, `.pm-confidence`, `.pm-fgs-grid > .pm-fgs-card[data-score=0|1|2|unable]`, `.pm-score-dots`, `.pm-feedback` |
| History | `.pm-filters`, `.pm-history-day`, `.pm-history-item(.is-open)` with `__row`, `__thumb`, `__time`, `__meta`, `__chev`, and `__detail > div > __inner`. The detail panel animates its height through grid rows. Also `.pm-mini-scores > .pm-mini-score` |
| Trend | `.pm-trend` (SVG), `.pm-trend-legend`, `.pm-baseline-progress`, `.pm-baseline-dots` |
| Launch | `.pm-launch`, `__art`, `__title` (with `<em>` for the sage highlight), `__lead`, `__panel`, `.pm-promise` |
| Motion | `.pm-enter`, `.pm-enter-stagger`. Every animation respects `prefers-reduced-motion` |

---

## 4. `window.PetMindUI` API

Every helper returns a string; build the page with it, e.g. `el.innerHTML = UI.riskHero({...})`. The helpers HTML-escape all text arguments. Arguments documented as `svg/html` are inserted as-is, so pass only trusted markup.

### Constants
`RISK` (`{low,medium,high,unable}` → `{label, short, text, order}` using the PRD §19 copy) · `FGS_UNITS` (`ear, orbital, muzzle, whisker, head`) · `QUALITY_DIMS` (8 PRD §14 dimensions: `face_present, face_angle, blur, brightness, occlusion, eyes_visible, ears_visible, muzzle_visible`, with Chinese labels and recapture tips) · `CAPTURE_CHECKS` (`cat, frontal, eyes, ears, muzzle, sharp, light`) · `ANALYSIS_STEPS` · `DISCLAIMER_TEXT` (exact PRD §40 text) · `CAT_LANDMARKS` (48 points that line up with `catPortrait`).

### Utilities
| Signature | Notes |
|---|---|
| `escapeHtml(v)` | |
| `riskMeta(level)` / `normalizeRisk(level)` | Accepts `low / medium / moderate / high`. Anything else, including null, becomes `unable` |
| `qualityTier(score)` | Returns `"pass"` (≥80), `"caution"` (60–79) or `"reject"` (<60 or invalid) |
| `isCaptureReady(checks)` | True only when all 7 checks are `true` |

### Primitives
| Signature | Output |
|---|---|
| `icon(name, {size, className, strokeWidth})` | 24px line icon. Names include `home cat camera scan history trend user settings image check x alert info shield lock trash chevronRight chevronLeft chevronDown plus sparkle heart eye sun refresh calendar filter flash stethoscope logout edit leaf doc database wechat phone sliders flip` |
| `fgsIcon(key, {size})` | 40px FGS glyph |
| `logo({size})`, `brand({tagline})` | Brand mark, and the mark with its wordmark |
| `avatar({coat, size: "sm"|"lg"|"xl", name})` | Uses an illustrated cat. When a real photo exists, put an `<img>` inside `.pm-avatar` instead |
| `catPortrait({coat: ginger|grey|cream|tuxedo, expression: calm|squint, crop: photo|avatar|face|capture, extra, title})` | Illustrated stand-in for a photo (preview only) |
| `catPhotoDataUri(opts)` | The same portrait as a data URI, for `<img src>` |
| `illustration("launch"|"empty")` | |

### PRD components
| Signature | PRD | Notes |
|---|---|---|
| `captureViewfinder({checks, photo, hint, readyText})` | §13 | `checks[key]` is `true`, `"warn"` or `false`. When all 7 are true the guide turns sage and shows **可以拍摄**. Put the live `<video>` or `<img>` into `photo`, which is rendered under the guide |
| `captureChecklist(checks)` / `catFaceGuide(opts)` / `catFaceGuideSvg()` | §13 | `catFaceGuide` stacks the viewfinder and the 7 pills |
| `qualityGauge(score, {label})` | §14 | 240° arc with 60 and 80 ticks. Colour depends on the tier |
| `qualityGate({score, dimensions})` | §14 | `dimensions[key]` is `"ok"`, `"warn"` or `"fail"` (default `"ok"`). Renders the gauge, the tier badge, the verdict, the 8-item grid and recapture tips. Action buttons are left to the page |
| `analyzingState({step, coat, photo, title, subtitle})` | §43 #6 | `step` 0–3 marks the active step; 4 means all done. From step 2 on, the 48 landmark dots pop in |
| `riskHero({level, confidence, qualityScore, time, catName, photo, text, note})` | §18–19 | Four risk states. `confidence` is a number from 0 to 100 |
| `confidenceRing(pct)` | §18 | |
| `riskBadge(level, {text, large})` | §19 | |
| `fgsCard({key, score, evidence, label})` | §17–18 | `score` is `0`, `1`, `2`, or `null`/`"unable"` for 无法判断 |
| `fgsPanel(items, {disclaimer})` | §17–18 | Always renders the 5 units in PRD order; missing units show as 无法判断. Appends the §40 disclaimer unless you pass `{disclaimer:false}` |
| `scoreDots(score)` | | |
| `disclaimer({title})` | §40 | Fixed medical disclaimer card |
| `trendChart({points, width, height, baseline, zones, catName})` | §22–23 | `points: [{label, value: 0–1 \| null, risk}]`. A `null` value draws a hollow 无法判断 marker and breaks the line. `baseline: {mean, low, high}` draws the dashed band and adds a "高于基线 +x" callout when the latest point exceeds `high`. Set `width` to the container's `clientWidth` so the chart stays crisp, and redraw on resize. `zones` only shade the background; feed them from the calibrated backend thresholds, because the PRD forbids hard-coded medical thresholds |
| `trendLegend({baseline})`, `sparkline(values, {width, height, label})` | §11, §22 | |
| `baselineProgress({count, target=10, catName})` | §23 | Collecting state: "已积累 X/10 次高质量低风险记录" |
| `baselineDeviation({catName, baselineMean, baselineHigh, today})` | §23 | Gives the PRD copy "今天的面部状态明显高于{猫}近期正常水平。" |
| `tabBar({active, attr})`, `rail({active, attr, items, footer})` | §9 | Navigation |

---

## 5. Wave 2 wiring checklist (for `app.js` / `index.html`)

1. Add `<script src="ui-kit.js"></script>` before `app.js`. Change `<meta name="theme-color">` to `#FAF8F4`.
2. Replace the shell in `render()` with `pm-app` + `UI.rail()` + `UI.tabBar()`. The `data-go` routing stays the same; map `capture → scan` and `me → settings`, or rename the routes.
3. **Result page.** Map the API's `risk_level` through `normalizeRisk`, and pass `confidence×100` (if it is a 0–1 ratio) to `riskHero`. Map `ear_score`, `orbital_score`, `muzzle_score`, `whisker_score` and `head_score` to `fgsPanel([{key:"ear", score, evidence}, …])`. Keep `UI.disclaimer()` permanently on the page.
4. **Quality Gate.** Pass `quality_score` and the per-dimension flags to `qualityGate`. Show buttons by `qualityTier`: `pass` → 开始分析; `caution` → 仍然分析 + 重新拍摄; `reject` → 重新拍摄 only.
5. **Trend.** Map `/history` rows to `{label: "MM/DD", value: pain_score, risk: risk_level}`, using `value:null` for unable rows. Show `baselineProgress` until the backend reports `baseline.ready`, then pass `baseline` to `trendChart`.
6. **Consent.** Keep the single-analysis consent and the training opt-in as two separate `.pm-consent` checkboxes. In settings, the opt-in is a `.pm-switch` that defaults to off.
7. Every legacy class still renders, so the screens can be migrated one at a time.
