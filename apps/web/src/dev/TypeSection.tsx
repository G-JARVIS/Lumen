import { useLayoutEffect, useRef, useState } from 'react';

import { Card, Label, Section } from './Section';

const scale = [
  {
    cls: 'font-display-optical text-display',
    name: 'display',
    spec: 'Newsreader · 40–56px / 1.05 · −0.02em',
    sample: 'Your month, in plain sight',
  },
  {
    cls: 'font-display-optical text-h1',
    name: 'h1 — page title',
    spec: 'Newsreader · 30–36px / 1.2 · −0.015em',
    sample: 'Transactions',
  },
  {
    cls: 'text-h2 font-semibold',
    name: 'h2 — card title',
    spec: 'Geist 600 · 20 / 28 · −0.01em',
    sample: 'Spending this month',
  },
  {
    cls: 'text-h3 font-semibold',
    name: 'h3 — group label',
    spec: 'Geist 600 · 16 / 24',
    sample: 'Needs review',
  },
  {
    cls: 'text-body',
    name: 'body',
    spec: 'Geist 400 · 15 / 24',
    sample: 'You will likely spend between ₹38,200 and ₹43,500 by 31 December.',
  },
  {
    cls: 'text-body-sm',
    name: 'body-sm',
    spec: 'Geist 400 · 14 / 20',
    sample: 'Categorised as Food & Dining because the text contains “swiggy”.',
  },
  {
    cls: 'text-caption text-ink-muted',
    name: 'caption',
    spec: 'Geist 400 · 12 / 16 · +0.01em',
    sample: 'Model categoriser v3.0 · updated 4 min ago',
  },
  {
    cls: 'font-display-optical text-num-hero num',
    name: 'numeric-hero',
    spec: 'Newsreader · 36–48px / 1.05 · tnum lnum',
    sample: '₹4,82,350',
  },
  {
    cls: 'text-num-table num font-medium',
    name: 'numeric-table',
    spec: 'Geist 500 · 14 / 20 · tnum lnum',
    sample: '−₹1,42,000.00',
  },
  {
    cls: 'font-mono text-caption',
    name: 'mono — raw bank text',
    spec: 'Geist Mono 400 · 12 / 16',
    sample: 'UPI/P2M/433918288/SWIGGY ORDER',
  },
];

type Check = { font: string; rupee: boolean; tabular: boolean; w1: number; w8: number };

function measureChecks(): Check[] {
  const ctx = document.createElement('canvas').getContext('2d');
  if (!ctx) return [];
  const fonts = [
    { font: 'Newsreader Variable', label: 'Newsreader' },
    { font: 'Geist Variable', label: 'Geist' },
    { font: 'Geist Mono Variable', label: 'Geist Mono' },
  ];
  return fonts.map(({ font, label }) => {
    // ₹ present iff its width differs from the width of both generic fallbacks.
    const w = (stack: string) => {
      ctx.font = `48px ${stack}`;
      return ctx.measureText('₹').width;
    };
    const rupee =
      w(`"${font}", monospace`) !== w('monospace') && w(`"${font}", serif`) !== w('serif');
    return { font: label, rupee, tabular: false, w1: 0, w8: 0 };
  });
}

export function TypeSection({ fontsReady }: { fontsReady: boolean }) {
  const [checks, setChecks] = useState<Check[]>([]);
  const refs = useRef<Record<string, HTMLSpanElement | null>>({});

  useLayoutEffect(() => {
    if (!fontsReady) return;
    const base = measureChecks();
    const width = (k: string) => refs.current[k]?.getBoundingClientRect().width ?? 0;
    setChecks(
      base.map((c) => {
        const w1 = width(`${c.font}-1`);
        const w8 = width(`${c.font}-8`);
        return { ...c, w1, w8, tabular: Math.abs(w1 - w8) < 0.01 };
      }),
    );
  }, [fontsReady]);

  const fontCls: Record<string, string> = {
    Newsreader: 'font-display text-h2',
    Geist: 'font-sans text-h2',
    'Geist Mono': 'font-mono text-h2',
  };

  return (
    <Section
      id="type"
      title="Typography"
      lede="Newsreader (serif, tabular by default) for page titles and hero numbers; Geist for UI; Geist Mono for raw bank narration. Money always uses tabular, lining figures."
    >
      <Card className="divide-y divide-hairline p-0">
        {scale.map((s) => (
          <div
            key={s.name}
            className="grid gap-2 px-5 py-5 md:grid-cols-[220px_1fr] md:items-baseline"
          >
            <div>
              <p className="text-body-sm font-medium">{s.name}</p>
              <p className="text-caption text-ink-muted">{s.spec}</p>
            </div>
            <p className={`${s.cls} min-w-0 break-words`}>{s.sample}</p>
          </div>
        ))}
      </Card>

      <Card className="mt-6">
        <Label>Font checks (measured in this browser)</Label>
        <div className="mt-4 grid gap-4 md:grid-cols-3">
          {Object.keys(fontCls).map((f) => {
            const c = checks.find((x) => x.font === f);
            return (
              <div key={f} className="rounded-sm border border-hairline bg-surface-2 p-4">
                <p className="text-body-sm font-medium">{f}</p>
                <div className={`num mt-3 flex flex-col items-start ${fontCls[f]}`}>
                  <span ref={(el) => void (refs.current[`${f}-1`] = el)}>₹1,11,111.11</span>
                  <span ref={(el) => void (refs.current[`${f}-8`] = el)}>₹8,88,888.88</span>
                </div>
                <dl className="mt-3 space-y-1 text-caption">
                  <div className="flex justify-between gap-2">
                    <dt className="text-ink-muted">₹ glyph (U+20B9)</dt>
                    <dd className={c?.rupee ? 'text-income' : 'text-expense'}>
                      {c ? (c.rupee ? '✓ in font' : '✗ fallback') : '…'}
                    </dd>
                  </div>
                  <div className="flex justify-between gap-2">
                    <dt className="text-ink-muted">Tabular widths</dt>
                    <dd className={`num ${c?.tabular ? 'text-income' : 'text-expense'}`}>
                      {c
                        ? `${c.tabular ? '✓' : '✗'} ${c.w1.toFixed(2)} / ${c.w8.toFixed(2)}px`
                        : '…'}
                    </dd>
                  </div>
                </dl>
              </div>
            );
          })}
        </div>
      </Card>
    </Section>
  );
}
