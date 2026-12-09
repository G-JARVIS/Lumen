import { contrastRatio, readToken, resolveColour, toHex } from '../design/contrast';
import type { Theme } from '../design/theme';
import {
  accentTokens,
  aiTokens,
  contrastPairs,
  neutralTokens,
  semanticHues,
  type ColourRole,
} from '../design/tokens';
import { Card, Label, Section } from './Section';

// Measured during render: the parent re-renders on every theme switch, so values are always current.
function Swatch({ token, label, role }: ColourRole) {
  const hex = toHex(resolveColour(readToken(token)));
  return (
    <div className="flex items-center gap-3">
      <span
        aria-hidden
        className="size-12 shrink-0 rounded-sm border border-hairline"
        style={{ background: `var(${token})` }}
      />
      <div className="min-w-0">
        <p className="text-body-sm font-medium">{label}</p>
        <p className="num font-mono text-caption text-ink-muted">
          {hex} · {token}
        </p>
        <p className="text-caption text-ink-muted">{role}</p>
      </div>
    </div>
  );
}

function SwatchGroup({ title, items }: { title: string; items: ColourRole[] }) {
  return (
    <Card>
      <Label>{title}</Label>
      <div className="mt-4 grid gap-4 sm:grid-cols-2">
        {items.map((t) => (
          <Swatch key={t.token} {...t} />
        ))}
      </div>
    </Card>
  );
}

export function PaletteSection({ theme }: { theme: Theme }) {
  const rows = contrastPairs.map((p) => {
    const ratio = contrastRatio(resolveColour(readToken(p.fg)), resolveColour(readToken(p.bg)));
    return { ...p, ratio, pass: ratio >= p.min };
  });
  const failing = rows.filter((r) => !r.pass);
  const minText = Math.min(...rows.filter((r) => r.min === 4.5).map((r) => r.ratio));
  const minMark = Math.min(...rows.filter((r) => r.min === 3).map((r) => r.ratio));

  const semantic: ColourRole[] = semanticHues.flatMap((h) => [
    { token: `--${h.key}-text`, label: `${h.label} — text`, role: '≥ 4.5:1 amounts, labels' },
    { token: `--${h.key}-mark`, label: `${h.label} — mark`, role: '≥ 3:1 chart marks, icons' },
    { token: `--${h.key}-soft`, label: `${h.label} — soft`, role: 'Chip / row tint' },
  ]);

  return (
    <Section
      id="palette"
      title="Palette"
      lede="Every hex below is read from the live CSS variables for the current theme. Each hue has a text role (≥ 4.5:1) and a mark role (≥ 3:1); soft tints never carry meaning on their own."
    >
      <div className="grid gap-4 lg:grid-cols-2">
        <SwatchGroup title="Neutrals" items={neutralTokens} />
        <SwatchGroup title="Accent — marigold (interactive chrome only)" items={accentTokens} />
        <SwatchGroup title="Semantic" items={semantic} />
        <Card>
          <Label>AI — aurora (model-generated elements only)</Label>
          <div className="mt-4 h-10 rounded-sm aurora-fill" aria-hidden />
          <div className="mt-4 grid gap-4 sm:grid-cols-2">
            {aiTokens.map((t) => (
              <Swatch key={t.token} {...t} />
            ))}
          </div>
          <ul className="mt-5 list-disc space-y-1 pl-5 text-body-sm text-ink-muted">
            <li>Gradient only as a fill, stroke or 1px edge — never behind or inside text.</li>
            <li>Labels on AI elements use AI text on surface or AI soft.</li>
            <li>
              Forecast band: gradient at low opacity; P10/P90 carried by ≥ 3:1 strokes and text.
            </li>
          </ul>
        </Card>
      </div>

      <Card className="mt-6">
        <div className="flex flex-wrap items-baseline justify-between gap-3">
          <Label>Measured contrast (WCAG 2.x) — {theme}</Label>
          <p
            className={`num text-body-sm font-medium ${failing.length ? 'text-expense' : 'text-income'}`}
            data-testid="contrast-summary"
          >
            {failing.length === 0 ? '✓ ' : '✗ '}
            {rows.length - failing.length}/{rows.length} pairs pass · lowest text{' '}
            {minText.toFixed(2)}:1 · lowest mark {minMark.toFixed(2)}:1
          </p>
        </div>
        <div className="mt-4 overflow-x-auto">
          <table className="w-full min-w-[560px] border-collapse text-left text-body-sm">
            <thead>
              <tr className="border-b border-hairline text-caption text-ink-muted">
                <th className="py-2 pr-3 font-medium">Sample</th>
                <th className="py-2 pr-3 font-medium">Foreground → background</th>
                <th className="py-2 pr-3 font-medium">Use</th>
                <th className="py-2 pr-3 text-right font-medium">Ratio</th>
                <th className="py-2 pr-3 text-right font-medium">Min</th>
                <th className="py-2 text-right font-medium">Result</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={`${r.fg}|${r.bg}`} className="border-b border-hairline last:border-0">
                  <td className="py-1.5 pr-3">
                    <span
                      className="inline-flex h-7 w-14 items-center justify-center rounded-xs border border-hairline text-body-sm font-semibold"
                      style={{ background: `var(${r.bg})`, color: `var(${r.fg})` }}
                    >
                      {r.min === 3 ? (
                        <span
                          className="block h-2.5 w-8 rounded-full"
                          style={{ background: `var(${r.fg})` }}
                        />
                      ) : (
                        'Aa'
                      )}
                    </span>
                  </td>
                  <td className="py-1.5 pr-3 font-mono text-caption">
                    {r.fg} → {r.bg}
                  </td>
                  <td className="py-1.5 pr-3 text-ink-muted">{r.use}</td>
                  <td className="num py-1.5 pr-3 text-right font-medium">{r.ratio.toFixed(2)}</td>
                  <td className="num py-1.5 pr-3 text-right text-ink-muted">{r.min.toFixed(1)}</td>
                  <td
                    className={`py-1.5 text-right font-medium ${r.pass ? 'text-income' : 'text-expense'}`}
                  >
                    {r.pass ? '✓ AA' : '✗ fail'}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </Card>
    </Section>
  );
}
