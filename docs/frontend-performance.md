# Frontend performance (Phase 9, Stage 4F)

Every number below was measured on 2026-12-10 on the development machine against the Docker Compose
API with real data: user `smoke.d`, 90 simulated days, 442 transactions. Nothing here is estimated.

## Bundle

`npm run build` runs `scripts/check-size.mjs` after `vite build`, and CI runs the build, so these
budgets are enforced:

| Budget | Limit | Measured |
|---|---|---|
| Entry chunk (minified) | 350 KiB | **192.98 KiB** (62.26 KiB gzip) |
| Initial JS: entry + `modulepreload`, gzip | 210 KiB | **175.93 KiB** |
| Largest lazy chunk (minified) | 500 KiB | 446.82 KiB (`AnalyticsPage`: Recharts + d3-sankey) |
| CSS | 80 KiB | 53.98 KiB |

**Before (Stage 4E):** one entry chunk of 603.52 kB, 191.53 kB gzip (Vite's units, 1 kB = 1000 B).

**What changed:**
- **Vendor chunks.** `vendor-react` holds react, react-dom, scheduler and react-router (311.43 KiB). `vendor-query` holds TanStack Query and openapi-fetch (48.23 KiB). They change far less often than app code, so they stay cached across deploys.
- **The app shell is a lazy route.** Sidebar, menus, popovers, the command palette and the feedback provider are no longer fetched on `/login` or `/register`. Initial JS fell from 191.53 kB to 175.93 KiB gzip.
- **Chart-heavy routes were already lazy** and stay lazy: Analytics (Recharts, d3-sankey) and the Dashboard (d3-scale/shape).
- **Gate check:** a negative run, `node scripts/check-size.mjs --entry=100000`, exits 1 and names the chunk.

## Lighthouse 12

Lighthouse was run with `npx lighthouse@12`, categories performance and accessibility, headless Chrome, light theme unless marked dark (`?theme=dark`).
- **Production pages** come from `vite build` with `VITE_API_URL=` (same origin), served by `vite preview`. Its `/api` proxy is in `vite.config.ts`.
- **The dashboard run is authenticated:** each run sends a fresh refresh-token cookie, because tokens rotate with reuse detection.
- **`/dev/components`** exists only in development builds, so it was measured on the dev server. Its performance score reflects unminified dev-mode modules and is not comparable; its accessibility score is.

Dashboard rows are the median of 3 runs (all three runs are listed); other rows are single runs. All runs are on the final 4F code.

| Page | Build | Theme | Preset | Perf | A11y | FCP | LCP | TBT | CLS |
|---|---|---|---|---|---|---|---|---|---|
| `/login` | prod | light | mobile | 86 | 100 | 2.8 s | 3.3 s | 170 ms | 0 |
| `/login` | prod | light | desktop | 99 | 100 | 0.7 s | 0.8 s | 0 ms | 0 |
| `/` dashboard | prod | light | mobile | **48** (48, 49, 48) | 100 | 3.4 s | 5.8 s | 1,040 ms | 0.005 |
| `/` dashboard | prod | light | desktop | **90** (90, 90, 94) | 100 | 0.9 s | 1.7 s | 120 ms | 0.028 |
| `/` dashboard | prod | dark | mobile | **51** (51, 51, 51) | 100 | 3.5 s | 5.7 s | 900 ms | 0.005 |
| `/` dashboard | prod | dark | desktop | 91 | 100 | 0.9 s | 1.6 s | 110 ms | 0.028 |
| `/dev/components` | dev | light + dark panels | mobile | 25 | 100 | 20.5 s | 53.6 s | 4,350 ms | 0 |
| `/dev/components` | dev | light + dark panels | desktop | 27 | 100 | 3.7 s | 9.5 s | 990 ms | 0 |

**A single run can mislead.** One earlier dark mobile run scored 71 (TBT 230 ms); the three runs above, on the same build, scored 51. That is why the dashboard rows are medians.

**`/dev/components` performance** measures Vite's unbundled dev modules (hundreds of requests, no minification) and says nothing about production. Its accessibility score is the meaningful one.

**/dev/components accessibility, before → after (94 → 100):**
- **Contrast.** Rejected recurring cards and archived wallets faded their text with `opacity-70`, giving 3.21:1 in dark. They now rely on their status chip.
- **Contrast.** A selected filter chip's count was muted ink on the amber fill (3.88:1). It now uses the chip's own ink.
- **Hidden focus.** The `aria-hidden` donut was focusable through Recharts' default `rootTabIndex=0`. It is now set to -1.
- **Label in name.** MoneyRiver's node buttons had names that did not contain their abbreviated visible labels. The button role moved to each node's bar, and the label stays clickable.

**A first set of `/dev/components` runs was discarded.** They scored 100/89 because they hit a stale `lumen-web` container that was also bound to port 5173. That container was created before `web` moved behind a compose profile, so it predates that change. It was removed: `docker compose up` no longer creates it, and `docker compose --profile web up` brings it back.

Before the 4F changes, the dashboard scored mobile 44 (TBT 1,420 ms) and desktop 85 (TBT 190 ms), and both
failed `label-content-name-mismatch` on the account button.

**Fixes from these runs:**
- **Deferred dashboard panels.** Recent activity, Review, Insights and Wallets are below the fold at 1440×900 and on phones. They mount on approach or in the next idle period, one panel per idle callback (`LazyMount`). They also use `content-visibility: auto`, so they skip layout and paint until scrolled near. They still enter the DOM shortly after load, for screen readers and find-in-page.
- **Label in name.** The account button's accessible name now starts with its visible initials (WCAG 2.5.3).
- **No fade on first load.** The first route no longer fades in from opacity 0; only navigations crossfade.

**Why mobile dashboard performance stays near 50:**
- Lighthouse's mobile preset simulates slow 4G (about 1.6 Mbps) and a 4× slower CPU.
- 92% of the dashboard's LCP is render delay. The `<h1>` greeting appears only after the initial JS (176 KiB gzip), the session refresh and the route chunks have downloaded and run on the throttled CPU.
- On this machine, unthrottled, observed LCP was 1.46 s.
- The remaining levers are larger changes, recorded as follow-ups:
  - preload the dashboard chunks from `index.html` (this costs `/login`, which would download them too);
  - split the above-the-fold dashboard into a smaller first chunk;
  - render the greeting before the session refresh finishes.

**Reproduce:**
1. Build: `VITE_API_URL= npx vite build`.
2. Serve: `npx vite preview` (port 4173).
3. Run `npx lighthouse@12 http://localhost:4173/ --only-categories=performance,accessibility`. Add `--preset=desktop` for desktop. For `/` add `--extra-headers` with a `lumen_refresh_token` cookie from a fresh `POST /api/v1/auth/login`.
