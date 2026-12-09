import { Card, Label, Section } from './Section';

const radii = [
  { cls: 'rounded-xs', name: 'xs · 6px', use: 'Checkbox, kbd' },
  { cls: 'rounded-sm', name: 'sm · 12px', use: 'Inputs, buttons, chips' },
  { cls: 'rounded-md', name: 'md · 16px', use: 'Cards' },
  { cls: 'rounded-lg', name: 'lg · 24px', use: 'Hero card, sheets' },
  { cls: 'rounded-full', name: 'full', use: 'Pills, avatars' },
];

export function ShapeSection({
  grain,
  onGrain,
}: {
  grain: boolean;
  onGrain: (v: boolean) => void;
}) {
  return (
    <Section
      id="shape"
      title="Shape & depth"
      lede="Hairlines instead of shadows. One soft elevation, for overlays only. Glass only on the command palette."
    >
      <div className="grid gap-4 lg:grid-cols-2">
        <Card>
          <Label>Radius</Label>
          <div className="mt-4 grid grid-cols-2 gap-4 sm:grid-cols-5">
            {radii.map((r) => (
              <div key={r.name}>
                <div className={`h-16 border border-border-strong bg-surface-2 ${r.cls}`} />
                <p className="mt-2 text-body-sm font-medium">{r.name}</p>
                <p className="text-caption text-ink-muted">{r.use}</p>
              </div>
            ))}
          </div>
        </Card>

        <Card>
          <Label>Elevation</Label>
          <div className="mt-4 grid gap-4 sm:grid-cols-3">
            <div>
              <div className="h-20 rounded-md border border-hairline bg-surface" />
              <p className="mt-2 text-body-sm font-medium">Flat + hairline</p>
              <p className="text-caption text-ink-muted">All cards</p>
            </div>
            <div>
              <div className="h-20 rounded-md border border-hairline bg-surface shadow-overlay" />
              <p className="mt-2 text-body-sm font-medium">Overlay</p>
              <p className="text-caption text-ink-muted">Popover, drawer, dialog</p>
            </div>
            <div>
              <div className="relative h-20 overflow-hidden rounded-md border border-hairline">
                <div className="absolute inset-0 grid grid-cols-4 gap-1 p-1" aria-hidden>
                  {Array.from({ length: 8 }, (_, i) => (
                    <span key={i} className={i % 3 ? 'bg-accent' : 'bg-info-mark'} />
                  ))}
                </div>
                <div className="glass absolute inset-3 rounded-sm border border-hairline" />
              </div>
              <p className="mt-2 text-body-sm font-medium">Glass</p>
              <p className="text-caption text-ink-muted">Command palette only</p>
            </div>
          </div>
        </Card>

        <Card className="lg:col-span-2">
          <div className="flex flex-wrap items-center justify-between gap-4">
            <div>
              <Label>Paper grain</Label>
              <p className="mt-1 text-body-sm text-ink-muted">
                Static tiled SVG noise at 2.5% (light) / 2% (dark), under content on the paper only.
                No animation, no repaint on scroll.
              </p>
            </div>
            <label className="inline-flex items-center gap-2 text-body-sm">
              <input
                type="checkbox"
                className="size-4 accent-[var(--accent-mark)]"
                checked={grain}
                onChange={(e) => onGrain(e.target.checked)}
              />
              Grain on
            </label>
          </div>
        </Card>
      </div>
    </Section>
  );
}
