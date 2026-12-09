import { useEffect, useRef, useState } from 'react';

import { readToken } from '../design/contrast';
import { durations, easeOutExpo, motionLimits, type DurationToken } from '../design/tokens';
import { cubicBezier } from './hooks';
import { Card, Label, Section } from './Section';

const rows: { token: DurationToken; ease: 'expo' | 'spring'; use: string }[] = [
  { token: 'instant', ease: 'expo', use: 'Hover, press, toggles' },
  { token: 'fast', ease: 'expo', use: 'Popovers, chips, tooltips' },
  { token: 'page', ease: 'expo', use: 'Route crossfade' },
  { token: 'base', ease: 'expo', use: 'Drawers, cards entering' },
  { token: 'slow', ease: 'expo', use: 'Chart draw-in, number tween' },
  { token: 'spring', ease: 'spring', use: 'Drag, reorder, review stack' },
];

const inr = new Intl.NumberFormat('en-IN', {
  style: 'currency',
  currency: 'INR',
  maximumFractionDigits: 0,
});
const amounts = [482350, 1145000, 31420, 9840, 2284900];
const easeFn = cubicBezier(...easeOutExpo);

function TweenNumber({ value, reduced }: { value: number; reduced: boolean }) {
  const [shown, setShown] = useState(value);
  const from = useRef(value);
  useEffect(() => {
    if (reduced) {
      from.current = value;
      setShown(value);
      return;
    }
    const start = performance.now();
    const a = from.current;
    let raf = 0;
    const tick = (now: number) => {
      const t = Math.min(1, (now - start) / durations.slow);
      const v = Math.round(a + (value - a) * easeFn(t));
      from.current = v;
      setShown(v);
      if (t < 1) raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [value, reduced]);
  return (
    <>
      <span aria-hidden className="num font-display-optical text-num-hero">
        {inr.format(shown)}
      </span>
      {/* Screen readers hear only the settled value, never the intermediate frames. */}
      <span className="sr-only" aria-live="polite">
        {inr.format(value)}
      </span>
    </>
  );
}

export function MotionSection({ reduced }: { reduced: boolean }) {
  const [played, setPlayed] = useState(false);
  const [amountIdx, setAmountIdx] = useState(0);
  const [staggerKey, setStaggerKey] = useState(0);
  const [drawKey, setDrawKey] = useState(0);
  const [page, setPage] = useState(0);

  const cssMs = (t: DurationToken) => parseFloat(readToken(`--dur-${t}`));
  const mismatched = reduced ? [] : rows.filter((r) => cssMs(r.token) !== durations[r.token]);

  return (
    <Section
      id="motion"
      title="Motion"
      lede="Transform and opacity only. Easing cubic-bezier(0.22, 1, 0.36, 1); spring 300/30 for drag and reorder. Under reduced motion, movement becomes an instant or opacity change."
    >
      <Card>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <Label>Durations × easing</Label>
          <div className="flex items-center gap-3">
            <span
              className={`text-caption ${mismatched.length ? 'text-expense' : 'text-ink-muted'}`}
            >
              {reduced
                ? 'Reduced motion: durations shortened, distances 0'
                : mismatched.length
                  ? `CSS/TS mismatch: ${mismatched.map((m) => m.token).join(', ')}`
                  : '✓ CSS and TS durations match'}
            </span>
            <button
              type="button"
              onClick={() => setPlayed((p) => !p)}
              className="lift rounded-sm bg-accent px-4 py-2 text-body-sm font-semibold text-on-accent"
            >
              {played ? 'Reset' : 'Play all'}
            </button>
          </div>
        </div>
        <ul className="mt-5 space-y-4">
          {rows.map((r) => (
            <li key={r.token} className="grid items-center gap-2 md:grid-cols-[240px_1fr]">
              <div>
                <p className="num text-body-sm font-medium">
                  {r.token} · {durations[r.token]}ms
                </p>
                <p className="text-caption text-ink-muted">
                  {r.ease === 'spring' ? 'spring (linear())' : 'ease-out-expo'} · {r.use}
                </p>
              </div>
              <div className="@container relative h-6 rounded-full bg-surface-2">
                <span
                  className="absolute top-1 left-1 size-4 rounded-full bg-ink"
                  style={{
                    transitionProperty: 'transform, opacity',
                    transitionDuration: `var(--dur-${r.token})`,
                    transitionTimingFunction:
                      r.ease === 'spring' ? 'var(--ease-spring)' : 'var(--ease-out-expo)',
                    transform: played && !reduced ? 'translateX(calc(100cqw - 1.5rem))' : 'none',
                    opacity: reduced && !played ? 0.35 : 1,
                  }}
                />
              </div>
            </li>
          ))}
        </ul>
      </Card>

      <div className="mt-4 grid gap-4 md:grid-cols-2 xl:grid-cols-3">
        <Card>
          <Label>Hover lift 2px · press 0.98</Label>
          <button
            type="button"
            className="lift mt-4 w-full rounded-md border border-hairline bg-surface-2 p-5 text-left"
          >
            <p className="text-body-sm font-medium">Interactive card</p>
            <p className="text-caption text-ink-muted">Hover (pointer devices only), then press.</p>
          </button>
        </Card>

        <Card>
          <Label>Skeleton shimmer</Label>
          <div className="mt-4 space-y-3" aria-busy="true" aria-label="Loading example">
            <div className="skeleton h-4 w-2/3 rounded-xs" />
            <div className="skeleton h-8 w-1/2 rounded-xs" />
            <div className="skeleton h-4 w-5/6 rounded-xs" />
          </div>
        </Card>

        <Card>
          <div className="flex items-center justify-between">
            <Label>Number transition · tabular</Label>
            <button
              type="button"
              className="rounded-sm border border-border-strong px-3 py-1 text-caption font-medium"
              onClick={() => setAmountIdx((i) => (i + 1) % amounts.length)}
            >
              Change value
            </button>
          </div>
          <div className="mt-4">
            <TweenNumber value={amounts[amountIdx]} reduced={reduced} />
          </div>
          <p className="mt-1 text-caption text-ink-muted">600ms, no layout shift (tnum).</p>
        </Card>

        <Card>
          <div className="flex items-center justify-between">
            <Label>List stagger · first {motionLimits.staggerMaxRows} rows</Label>
            <button
              type="button"
              className="rounded-sm border border-border-strong px-3 py-1 text-caption font-medium"
              onClick={() => setStaggerKey((k) => k + 1)}
            >
              Replay
            </button>
          </div>
          <ul key={staggerKey} className="mt-4 space-y-1">
            {Array.from({ length: 15 }, (_, i) => (
              <li
                key={i}
                className="flex animate-rise justify-between rounded-xs bg-surface-2 px-3 py-1 text-caption"
                style={{
                  animationDelay: `calc(var(--stagger-step) * ${Math.min(i, motionLimits.staggerMaxRows - 1)})`,
                }}
              >
                <span>Row {i + 1}</span>
                <span className="num text-ink-muted">
                  {i < motionLimits.staggerMaxRows
                    ? `+${i * motionLimits.staggerStepMs}ms`
                    : 'with row 12'}
                </span>
              </li>
            ))}
          </ul>
        </Card>

        <Card>
          <div className="flex items-center justify-between">
            <Label>Chart draw-in · once per mount</Label>
            <button
              type="button"
              className="rounded-sm border border-border-strong px-3 py-1 text-caption font-medium"
              onClick={() => setDrawKey((k) => k + 1)}
            >
              Replay
            </button>
          </div>
          <svg
            key={drawKey}
            viewBox="0 0 300 100"
            className="mt-4 w-full"
            role="img"
            aria-label="Example line rising from 80 to 20"
          >
            <defs>
              <clipPath id={`reveal-${drawKey}`}>
                <rect
                  width="300"
                  height="100"
                  className={reduced ? '' : 'animate-draw-in'}
                  style={{ transformOrigin: 'left', transformBox: 'fill-box' }}
                />
              </clipPath>
            </defs>
            <g clipPath={`url(#reveal-${drawKey})`} className={reduced ? 'animate-fade-in' : ''}>
              <polyline
                points="0,80 50,70 100,74 150,52 200,48 250,30 300,22"
                fill="none"
                stroke="var(--ink)"
                strokeWidth="2"
              />
            </g>
          </svg>
          <p className="mt-1 text-caption text-ink-muted">
            Clip rect scaled on X. Disabled above {motionLimits.chartAnimationMaxPoints} points.
          </p>
        </Card>

        <Card>
          <div className="flex items-center justify-between">
            <Label>Page crossfade · 180ms</Label>
            <button
              type="button"
              className="rounded-sm border border-border-strong px-3 py-1 text-caption font-medium"
              onClick={() => setPage((p) => 1 - p)}
            >
              Navigate
            </button>
          </div>
          <div key={page} className="mt-4 animate-fade-in rounded-sm bg-surface-2 p-4">
            <p className="font-display-optical text-h2">{page ? 'Budgets' : 'Dashboard'}</p>
            <p className="text-caption text-ink-muted">
              Enter only; no exit wait, never blocks input.
            </p>
          </div>
        </Card>
      </div>
    </Section>
  );
}
