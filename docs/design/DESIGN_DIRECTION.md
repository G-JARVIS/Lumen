# Lumen — Design Direction

Status: **adopted** · 2026-12-09 · Tokens: [`apps/web/src/styles/tokens.css`](../../apps/web/src/styles/tokens.css), [`apps/web/src/index.css`](../../apps/web/src/index.css), [`apps/web/src/design/tokens.ts`](../../apps/web/src/design/tokens.ts) · Live reference: `/dev/tokens` (dev server only) · Screenshots: [`docs/design/tokens/`](tokens/)

The Stitch screens in [`docs/design/stitch/`](stitch/) are a **UX reference only**: page inventory, widget placement and information hierarchy. Their visual style (indigo/purple SaaS, gradient wallet cards, glass panels) is not used.

---

## 1. Concept — calm editorial, data-forward

A quiet, paper-like interface where the data and the models are the subject. It should feel premium through restraint, typography and the quality of its motion, not through gradients, glass or decoration.

**Principles**

1. **Data and ML first.** Every screen answers one question; the hero card shows the answer. Chrome recedes.
2. **AI is always marked.** Anything a model produced carries the aurora signature (§3.4). Anything without it is a fact from the ledger.
3. **Never certain about the future.** Predictions are ranges in plain language, with a confidence label and a way to say "wrong".
4. **Meaning never rests on colour alone.** Sign, icon and text accompany every semantic colour.
5. **Motion explains, never decorates.** It shows where something came from or what changed, and it never blocks input.

---

## 2. Refinements to the original brief

Each change below was made because a measurement or a project constraint showed a problem.

| # | Brief said | Problem (measured) | Decision |
|---|---|---|---|
| 1 | Moss `#2F7D5B`, terracotta `#C4503A` for income/expense | As text on paper: 4.44 and 4.09 (< 4.5 AA) | Each hue gets a **text** role (≥ 4.5:1) and a **mark** role (≥ 3:1). The brief's hexes stay as light-theme chart marks, and slightly darker variants are used as text. |
| 2 | Amber `#D9942B`, marigold `#E8A33D`, cyan `#36C2CE` | On light paper: 2.27 / 1.92 / 1.91, failing even the 3:1 non-text minimum (WCAG 1.4.11) | Darker light-theme marks (§3); the brief hexes remain as fills and as dark-theme values (where they pass). |
| 3 | Marigold primary buttons | White label on marigold = 2.16 | `--on-accent` is near-black ink in both themes (8.72:1). |
| 4 | Marigold focus ring | 1.92:1 on paper (fails 2.4.11/1.4.11) | Light ring = `--accent-mark` `#B67516` (≥ 3.14:1 on all surfaces); dark ring = `#E8A33D`. |
| 5 | Dark palette had no muted ink; moss/terracotta/slate fail as dark text (3.65 / 3.95 / 3.56) | — | Added dark `--ink-muted` `#90887B`; lighter dark-theme text variants (§3). |
| 6 | Hairline `#E4DDD1` for borders | 1.20:1 — fine for decorative card edges, not for form controls | Added `--border-strong` (≥ 3:1) for inputs, checkboxes and toggles. Hairlines stay decorative. |
| 7 | Caution amber and brand marigold | About 5° apart in hue: they read as the same colour | Usage split: **marigold never encodes data** (it is only for actions, focus, active nav and selection), and **amber never appears on a control**. Caution is always icon + label as well. |
| 8 | Aurora gradient violet → cyan | The cyan end is 1.91:1 on light, and gradient text is unreadable | Aurora is only a fill, a stroke or a 1px edge, never behind or inside text. AI labels use `--ai-text`. |
| 9 | Instrument Serif or Fraunces for hero numbers | **Instrument Serif** (fontTools): no `tnum`, no ₹ glyph. **Fraunces** (fontsource variable build, measured in Chrome with `tnum` on): `₹1,11,111.11` = 94.64px vs `₹8,88,888.88` = 116.09px, so not tabular. | **Newsreader** (variable `wght` 200–800): digits are tabular by default and ₹ is in the font; measured 113.72 / 113.72px. Fraunces was removed. The `opsz` build was rejected on weight: latin + latin-ext = 218 KB vs **94 KB** for `wght` only. |
| 10 | High / Medium / Low confidence | Not defined; numeric cut-offs would contradict the model's own decision | The label maps to the API's `ConfidenceBand` (§8). |
| 11 | "Animate only transform and opacity", yet also skeleton shimmer, chart draw-in and number transitions | Usually built with background-position, stroke-dashoffset or layout-changing text | Shimmer = pseudo-element `translateX`; draw-in = clip rect `scaleX`; number transitions = tabular digits (no reflow), `aria-live` reads only the final value. |
| 12 | Radius 12 / 16 / 24 | No size for checkboxes, kbd or pills | Added `xs` 6px and `full`. |
| 13 | Glass on the command palette | `backdrop-filter` cost and readability | Solid fallback under `prefers-reduced-transparency` and when unsupported. |

---

## 3. Colour

All values are CSS custom properties on `:root` (light) and `[data-theme='dark']`, exposed to Tailwind as utilities (`bg-surface`, `text-ink-muted`, `text-income`, `bg-income-mark`, …). **Tailwind's default palette is removed** (`--color-*: initial`), so only token colours compile.

### 3.1 Neutrals

| Token | Light | Dark | Role |
|---|---|---|---|
| `--paper` | `#F5F1EA` | `#0F0E0D` | Page background (carries the grain) |
| `--surface` | `#FBF9F5` | `#171513` | Cards, panels |
| `--surface-2` | `#EFE9DF` | `#211E1B` | Inset areas, hover, skeleton base |
| `--ink` | `#14110F` | `#F3EEE6` | Primary text |
| `--ink-muted` | `#6B645A` | `#90887B` | Secondary text |
| `--hairline` | `#E4DDD1` | `#2A2723` | Card edges, dividers (decorative only) |
| `--border-strong` | `#8F8374` | `#71695E` | Form-control borders (≥ 3:1) |

### 3.2 Brand accent — marigold (interactive chrome only)

| Token | Light | Dark | Role |
|---|---|---|---|
| `--accent` | `#E8A33D` | `#E8A33D` | Primary action fill, active-nav indicator bar |
| `--on-accent` | `#14110F` | `#14110F` | Label on marigold |
| `--accent-text` | `#915D11` | `#E8A33D` | Accent-coloured text and links |
| `--accent-mark` / `--focus-ring` | `#B67516` | `#E8A33D` | Focus ring (2px, 2px offset), accent icons |
| `--accent-soft` | `#F9EFDF` | `#382C1A` | Selected row, active nav background |

### 3.3 Semantic

Per hue: **text** (≥ 4.5:1 on paper, surface, surface-2 and its own soft), **mark** (≥ 3:1 on paper, surface, surface-2), **soft** (tint, never meaning on its own).

| Hue | Light text / mark / soft | Dark text / mark / soft | Always paired with |
|---|---|---|---|
| Income · moss | `#2B7354` / `#2F7D5B` / `#E3EAE3` | `#3B9C72` / `#2F7D5B` / `#1B261F` | `+` sign, ↓-in icon |
| Expense · terracotta | `#AC4633` / `#C4503A` / `#F4E5DF` | `#D0715F` / `#C4503A` / `#331E19` | `−` sign, ↑-out icon |
| Caution · amber | `#8C5F19` / `#B27820` / `#F7EDDD` | `#D9942B` / `#D9942B` / `#362917` | ⚠ icon + word ("Near limit") |
| Info · slate-blue | `#46689B` / `#4A6FA5` / `#E6E8EB` | `#6C8DBD` / `#4A6FA5` / `#1F232A` | ⓘ icon |

Expense terracotta is deliberately soft: spending is normal, not an alarm. Over-budget is shown with words and an icon, not with a stronger red.

### 3.4 AI — aurora

| Token | Light | Dark | Role |
|---|---|---|---|
| `--ai-violet` → `--ai-cyan` (`--aurora`) | `#7C5CFF` → `#36C2CE` | same | Gradient: fills, strokes, 1px edges only |
| `--ai-text` | `#6640FF` | `#9076FF` | AI badge label, "Why?" links |
| `--ai-mark` | `#7C5CFF` | `#7C5CFF` | Forecast line, AI icons |
| `--ai-cyan-mark` | `#26919B` | `#36C2CE` | Secondary AI stroke (e.g. P90 edge) |
| `--ai-soft` | `#ECE6F6` | `#272039` | AI chip background |

**Rules.** The aurora appears **only on model-generated elements**: AI badge, confidence chip, forecast ribbon, insight cards, the Why drawer, review-stack predictions and AI-suggested budgets. It never appears on ledger facts, navigation or primary actions. Never place text on the gradient. In the forecast ribbon, the P10–P90 band is the gradient at `--aurora-band-opacity` (0.22 light / 0.28 dark), and the range is carried by ≥ 3:1 edge strokes and by the scrub readout text.

### 3.5 Measured contrast (WCAG 2.x)

Measured by `/dev/tokens` in Chrome from the resolved CSS variables (`src/design/contrast.ts`), 2026-12-09. **55/55 pairs pass in both themes.** Lowest text pair 4.60:1; lowest mark pair 3.07:1.

| Pair (foreground → background) | Use | Min | Light | Dark |
|---|---|---:|---:|---:|
| `--ink → --paper` | Body text | 4.5 | 16.70 | 16.70 |
| `--ink-muted → --paper` | Secondary text | 4.5 | 5.19 | 5.50 |
| `--accent-text → --paper` | Accent text | 4.5 | 4.94 | 8.94 |
| `--income-text → --paper` | Income text | 4.5 | 5.06 | 5.68 |
| `--expense-text → --paper` | Expense text | 4.5 | 5.07 | 5.70 |
| `--caution-text → --paper` | Caution text | 4.5 | 4.95 | 7.55 |
| `--info-text → --paper` | Info text | 4.5 | 5.02 | 5.68 |
| `--ai-text → --paper` | AI label | 4.5 | 4.98 | 5.71 |
| `--ink → --surface` | Body text | 4.5 | 17.88 | 15.77 |
| `--ink-muted → --surface` | Secondary text | 4.5 | 5.55 | 5.20 |
| `--accent-text → --surface` | Accent text | 4.5 | 5.29 | 8.44 |
| `--income-text → --surface` | Income text | 4.5 | 5.42 | 5.36 |
| `--expense-text → --surface` | Expense text | 4.5 | 5.43 | 5.38 |
| `--caution-text → --surface` | Caution text | 4.5 | 5.30 | 7.13 |
| `--info-text → --surface` | Info text | 4.5 | 5.38 | 5.36 |
| `--ai-text → --surface` | AI label | 4.5 | 5.34 | 5.40 |
| `--ink → --surface-2` | Body text | 4.5 | 15.57 | 14.36 |
| `--ink-muted → --surface-2` | Secondary text | 4.5 | 4.84 | 4.73 |
| `--accent-text → --surface-2` | Accent text | 4.5 | 4.60 | 7.69 |
| `--income-text → --surface-2` | Income text | 4.5 | 4.72 | 4.88 |
| `--expense-text → --surface-2` | Expense text | 4.5 | 4.73 | 4.90 |
| `--caution-text → --surface-2` | Caution text | 4.5 | 4.62 | 6.49 |
| `--info-text → --surface-2` | Info text | 4.5 | 4.68 | 4.88 |
| `--ai-text → --surface-2` | AI label | 4.5 | 4.65 | 4.91 |
| `--income-text → --income-soft` | Income chip | 4.5 | 4.66 | 4.60 |
| `--expense-text → --expense-soft` | Expense chip | 4.5 | 4.65 | 4.63 |
| `--caution-text → --caution-soft` | Caution chip | 4.5 | 4.81 | 5.53 |
| `--info-text → --info-soft` | Info chip | 4.5 | 4.61 | 4.64 |
| `--accent-text → --accent-soft` | Active nav label | 4.5 | 4.88 | 6.31 |
| `--ai-text → --ai-soft` | AI badge | 4.5 | 4.60 | 4.60 |
| `--on-accent → --accent` | Primary button label | 4.5 | 8.72 | 8.72 |
| `--focus-ring → --paper` | Focus ring | 3.0 | 3.36 | 8.94 |
| `--border-strong → --paper` | Input border | 3.0 | 3.29 | 3.57 |
| `--income-mark → --paper` | Income chart mark | 3.0 | 4.44 | 3.86 |
| `--expense-mark → --paper` | Expense chart mark | 3.0 | 4.09 | 4.18 |
| `--caution-mark → --paper` | Caution chart mark | 3.0 | 3.33 | 7.55 |
| `--info-mark → --paper` | Info chart mark | 3.0 | 4.54 | 3.77 |
| `--ai-mark → --paper` | Forecast line | 3.0 | 3.86 | 4.44 |
| `--ai-cyan-mark → --paper` | AI secondary stroke | 3.0 | 3.33 | 8.97 |
| `--focus-ring → --surface` | Focus ring | 3.0 | 3.60 | 8.44 |
| `--border-strong → --surface` | Input border | 3.0 | 3.52 | 3.37 |
| `--income-mark → --surface` | Income chart mark | 3.0 | 4.75 | 3.65 |
| `--expense-mark → --surface` | Expense chart mark | 3.0 | 4.38 | 3.95 |
| `--caution-mark → --surface` | Caution chart mark | 3.0 | 3.57 | 7.13 |
| `--info-mark → --surface` | Info chart mark | 3.0 | 4.86 | 3.56 |
| `--ai-mark → --surface` | Forecast line | 3.0 | 4.13 | 4.19 |
| `--ai-cyan-mark → --surface` | AI secondary stroke | 3.0 | 3.56 | 8.47 |
| `--focus-ring → --surface-2` | Focus ring | 3.0 | 3.14 | 7.69 |
| `--border-strong → --surface-2` | Input border | 3.0 | 3.07 | 3.07 |
| `--income-mark → --surface-2` | Income chart mark | 3.0 | 4.14 | 3.32 |
| `--expense-mark → --surface-2` | Expense chart mark | 3.0 | 3.82 | 3.60 |
| `--caution-mark → --surface-2` | Caution chart mark | 3.0 | 3.11 | 6.49 |
| `--info-mark → --surface-2` | Info chart mark | 3.0 | 4.23 | 3.24 |
| `--ai-mark → --surface-2` | Forecast line | 3.0 | 3.60 | 3.82 |
| `--ai-cyan-mark → --surface-2` | AI secondary stroke | 3.0 | 3.10 | 7.71 |

Any new colour pair must be added to `contrastPairs` in `src/design/tokens.ts`, so the token page measures it in both themes.

---

## 4. Typography

| Family | Package | Use |
|---|---|---|
| **Newsreader** (variable: `wght` 200–800; `wght.css` entry) | `@fontsource-variable/newsreader` | Page titles, display, hero numbers |
| **Geist** (variable: `wght` 100–900) | `@fontsource-variable/geist` | All UI text, table figures |
| **Geist Mono** (variable) | `@fontsource-variable/geist-mono` | Raw bank narration, UPI refs, model versions |

All fonts are self-hosted (OFL-1.1) and loaded per `unicode-range`, so a page downloads only the subsets it uses. ₹ (U+20B9) is in each family's **latin-ext** subset, so any screen showing money also fetches that file. Measured woff2 sizes (production build): Newsreader latin 58 KB + latin-ext 36 KB; Geist latin 29 KB + latin-ext 17 KB; Geist Mono latin 23 KB + latin-ext 15 KB.

**Measured** (`/dev/tokens`, Chrome): ₹ is drawn by the font itself in all three families; tabular widths `₹1,11,111.11` vs `₹8,88,888.88` are equal: Newsreader 113.72 / 113.72px, Geist 119.27 / 119.27px, Geist Mono 141.61 / 141.61px.

| Step | Utility | Family · weight | Size / line-height | Tracking | Notes |
|---|---|---|---|---|---|
| display | `font-display-optical text-display` | Newsreader 400 | clamp(40→56px) / 1.05 | −0.02em | Dashboard greeting, auth hero |
| h1 | `font-display-optical text-h1` | Newsreader 400 | clamp(30→36px) / 1.2 | −0.015em | One per page: the page title |
| h2 | `text-h2 font-semibold` | Geist 600 | 20 / 28 | −0.01em | Card titles |
| h3 | `text-h3 font-semibold` | Geist 600 | 16 / 24 | — | Group labels |
| body | `text-body` | Geist 400 | 15 / 24 | — | Default |
| body-sm | `text-body-sm` | Geist 400 | 14 / 20 | — | Tables, dense cards |
| caption | `text-caption` | Geist 400–500 | 12 / 16 | +0.01em | Metadata, axis labels |
| numeric-hero | `font-display-optical text-num-hero num` | Newsreader 400 | clamp(36→48px) / 1.05 | −0.01em | One hero figure per card |
| numeric-table | `text-num-table num font-medium` | Geist 500 | 14 / 20 | — | Amount columns, right-aligned |

**Money rules.** Every money figure uses `num` (tabular, lining). Format with `Intl.NumberFormat('en-IN')` (Indian grouping, `₹4,82,350`); compact form `₹4.8L` / `₹1.2Cr` only where space is short, with the full value in a tooltip. Always signed (`−₹642`, `+₹1,42,000`); colour is never the only signal. Amount columns are right-aligned.

---

## 5. Shape, depth, texture

- **Radius:** `xs` 6 (checkbox, kbd) · `sm` 12 (inputs, buttons, chips) · `md` 16 (cards) · `lg` 24 (hero card, sheets) · `full` (pills, avatars).
- **Borders over shadows:** cards are flat `surface` + 1px `hairline`. The **only** shadow is `shadow-overlay` (popovers, drawers, dialogs, the command palette).
- **Grain:** static tiled SVG `feTurbulence` noise at 2.5% (light) / 2% (dark), fixed behind `#root`. Cards are opaque, so only the paper shows grain. It never animates and doesn't repaint on scroll. Can be turned off with `html[data-grain='off']`.
- **Glass:** the `glass` utility, **only** on the command palette. Solid `surface` under `prefers-reduced-transparency` or without `backdrop-filter`.

---

## 6. Motion

| Token | ms | Easing | Use |
|---|---:|---|---|
| `--dur-instant` | 120 | ease-out-expo | Hover, press, toggles |
| `--dur-fast` | 200 | ease-out-expo | Popovers, chips, tooltips |
| `--dur-page` | 180 | ease-out-expo | Route crossfade (enter only) |
| `--dur-base` | 320 | ease-out-expo | Drawers, entering cards, list rise |
| `--dur-slow` | 600 | ease-out-expo | Chart draw-in, number transitions |
| `--dur-spring` | ~500 | `--ease-spring` | Drag, reorder, review stack |

- `--ease-out-expo` = `cubic-bezier(0.22, 1, 0.36, 1)`.
- Spring = stiffness 300, damping 30, mass 1 (ζ ≈ 0.87, 0.4% overshoot). In JS it is `spring` in `tokens.ts`; in CSS it is `--ease-spring`, a sampled `linear()` curve.
- Keyframe utilities: `animate-rise` (6px + fade), `animate-fade-in`, `animate-draw-in` (scaleX), `animate-shimmer`. Interaction utility: `lift` (2px hover lift on `(hover:hover)` pointers + 0.98 press). Components must use these or the shared motion layer; they never hand-roll animations.

**Rules**

1. Animate **transform and opacity only**. No colour, width, height, top/left, background-position or stroke-dashoffset animation.
2. **Charts:** draw in once per mount (clip rect `scaleX`); never re-animate on data refresh; no animation above **500 points**.
3. **Numbers:** transition on value change over 600ms with tabular digits (no layout shift). Screen readers get only the settled value.
4. **Lists:** stagger only the first **12** rows at 30ms steps; later rows arrive with row 12.
5. **Hover lift** only on interactive cards, never on table rows. **Press** scale 0.98.
6. **Routes:** 180ms enter crossfade; no exit animation, nothing waits for an animation.
7. No parallax, scroll-jacking or scroll-linked animation on data pages.
8. **Reduced motion** (`prefers-reduced-motion: reduce`): distances (`--lift`, `--rise`, `--press`, `--stagger-step`) become 0; durations shrink to 120ms; springs are instant; shimmer stops; draw-in becomes a fade. Verified on `/dev/tokens` (the page reports `reduce` under Chrome's emulation).
9. Target 60 fps; no animation may block input or delay data.

---

## 7. Layout & density

- **Grid:** 8px base unit. 12 columns at ≥ 1024px, 8 at 640–1023px, 4 below 640px. Gutters 16 (mobile) / 24 (desktop). Content max width 1280px.
- **Shell (structure from the Stitch reference):** collapsible left sidebar (Dashboard, Wallets, Transactions, Budgets, Goals, Recurring, Analytics, Insights, Reports, Model health, Settings); a top bar with search / command palette, "Add transaction", notifications and avatar; at **390px**, a bottom tab bar (Home, Transactions, **Add**, Insights, More). The active nav item uses `accent-soft` + `accent-text` + a 2px marigold bar.
- **Dashboard bento (asymmetric):** a row of KPI stat cards; then **one hero card**, the Forecast Ribbon (8 of 12 columns), beside Wallets (4/12); then Budget Tides (7/12) with Review Stack entry and Upcoming bills (5/12); then Insight Stories (full width); Money River and Heat Calendar on Analytics. At 390px everything stacks in priority order: net worth → forecast → review count → budgets → insights.
- **Whitespace:** card padding 20–24px; 24–32px between cards; one idea per card.

---

## 8. Voice & confidence

- Plain language, second person, no jargon ("You'll likely spend **₹38,200–₹43,500** by 31 Dec", not "P10–P90 forecast").
- **Never present a prediction as certain:** use "likely", "about", or ranges. No "will" for forecasts.
- **Confidence label = the API's `ConfidenceBand`**, not a separate threshold (`ml/models/categorizer/interface.py`; `auto_confidence_min 0.92`, `auto_margin_min 0.7`, `suggest_floor 0.55`; ambiguous or unseen merchants are blocked from auto):

| Band | Label | Treatment |
|---|---|---|
| `auto_apply` | **High** | Category shown + AI badge |
| `review` | **Medium** | "Needs review" (caution) + confirm/change; enters the Review Stack |
| `suggest_only` | **Low** | "Suggested: X", not applied |

  The exact value appears on hover/focus ("Confidence 0.87"). Insights flagged `low_confidence` use the muted style.
- Every AI element offers a way to disagree (Correct / Wrong, Not useful, Dismiss).

---

## 9. Signature widgets

Data sources name existing endpoints. Field-level completeness is checked in the Phase 9 plan; **no widget fakes data**.

1. **Money River** — Sankey: income sources → wallets → categories. Hovering a node or link highlights its full path (opacity); clicking filters Transactions. A text summary lists the top 5 flows. Source: `/api/v1/analytics/*`, `/api/v1/transactions`. Empty state: "Add income and a few expenses to see where money flows." Static link widths under reduced motion.
2. **Forecast Ribbon** (dashboard hero, AI) — actuals as a solid ink line; forecast as a dashed `--ai-mark` line inside a P10–P90 aurora band. Scrubbing (pointer, or ←/→ when focused) shows "By 31 Dec: likely ₹38,200–₹43,500". A **"Limited data"** badge shows when `data_sufficiency` is low. Source: `/api/v1/ml/forecast`.
3. **Heat Calendar** — spending intensity by day (sequential ramp of `--expense-mark` opacity steps, plus a legend). Hover/focus shows the day total and top merchant; clicking filters to that day. Arrow keys move between days. Source: `/api/v1/transactions`.
4. **Review Stack** (AI) — needs-review predictions as a card stack: **Y** confirm, **N** change, **E** edit, ←/→ navigate, **Z** undo; progress "3 of 12"; spring motion. Source: `/api/v1/ml/review-queue`, `POST /api/v1/ml/feedback`.
5. **Why Drawer** (AI) — per prediction: top n-grams as chips, confidence label + value, model version, Correct / Wrong. A slide-over at `--dur-base`.
6. **Budget Tides** — horizontal tide bars per category with a forecast marker. State is shown by colour **and** icon **and** text (On track / Near limit / Likely over). Source: `/api/v1/budgets`, `/api/v1/ml/budget-risk`.
7. **Insight Stories** (AI) — a horizontally scrollable strip of insight cards (snap, ←/→, visible scroll buttons). Each card has Correct / Not useful / Dismiss. Source: `/api/v1/insights`, `POST /api/v1/insights/{id}/feedback`.
8. **Command Palette** (Ctrl/Cmd + K) — pages, "Add transaction", "Simulate 7 days" (dev/demo), transaction search. The only glass surface; focus trapped; Esc closes.

Every widget ships loading (skeleton), empty, error and reduced-motion states, and every chart has an `aria-label` plus a text summary.

---

## 10. Accessibility checklist

- [x] All text pairs ≥ 4.5:1 and all mark/UI pairs ≥ 3:1 in both themes (§3.5, measured).
- [x] Visible focus ring on every interactive element (`:focus-visible`, 2px + 2px offset, ≥ 3:1).
- [x] Reduced motion honoured by tokens (§6.8).
- [ ] Per component: keyboard path, `aria-*`, chart text summaries, no colour-only meaning (verified per widget in Phase 9).
- Theme: `?theme=` > stored choice > OS preference, applied before first paint (no flash).

---

## 11. Open questions

- **Font weight for ₹:** every money screen fetches three latin-ext files (≈ 68 KB total) just for one glyph. Keep, or ship a custom subset (digits + ₹ + punctuation) if Lighthouse flags it?
- **Optical sizing:** dropped to save 124 KB. Revisit only if the display sizes look too heavy in real screens.
- **Heat Calendar ramp:** terracotta opacity steps vs a neutral ink ramp. Decide when real data renders (Phase 9).
- **Grain in dark mode** at 2% is barely visible; keep for consistency, or drop to save the layer?
