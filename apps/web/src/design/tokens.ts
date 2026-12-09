/**
 * JS-side design tokens. Colours, radii and durations live in CSS (src/styles/tokens.css, src/index.css);
 * this module holds what JavaScript animation code needs, plus the token names /dev/tokens renders.
 * Keep the duration values in sync with tokens.css (the token page flags any mismatch).
 */

export const durations = {
  instant: 120,
  fast: 200,
  base: 320,
  slow: 600,
  page: 180,
  spring: 500,
} as const;
export type DurationToken = keyof typeof durations;

/** cubic-bezier(0.22, 1, 0.36, 1) — default easing for every non-spring transition. */
export const easeOutExpo = [0.22, 1, 0.36, 1] as const;

/** Physical spring for drag and reorder (also available in CSS as --ease-spring). */
export const spring = { type: 'spring', stiffness: 300, damping: 30, mass: 1 } as const;

export const motionLimits = {
  /** Charts with more points than this render without animation. */
  chartAnimationMaxPoints: 500,
  /** Only the first N rows of a list stagger in; the rest appear with the last staggered row. */
  staggerMaxRows: 12,
  staggerStepMs: 30,
  hoverLiftPx: 2,
  pressScale: 0.98,
} as const;

export type ColourRole = { token: string; label: string; role: string };

export const neutralTokens: ColourRole[] = [
  { token: '--paper', label: 'Paper', role: 'Page background' },
  { token: '--surface', label: 'Surface', role: 'Cards, panels' },
  { token: '--surface-2', label: 'Surface 2', role: 'Inset, hover, skeleton' },
  { token: '--ink', label: 'Ink', role: 'Primary text' },
  { token: '--ink-muted', label: 'Muted ink', role: 'Secondary text' },
  { token: '--hairline', label: 'Hairline', role: 'Card borders, dividers (decorative)' },
  { token: '--border-strong', label: 'Border strong', role: 'Form-control borders (3:1)' },
];

export const accentTokens: ColourRole[] = [
  { token: '--accent', label: 'Marigold', role: 'Primary action fill, active nav bar' },
  { token: '--accent-text', label: 'Marigold text', role: 'Accent-coloured text/links' },
  { token: '--accent-mark', label: 'Marigold mark', role: 'Focus ring, accent icons' },
  { token: '--accent-soft', label: 'Marigold soft', role: 'Selected/active background' },
  { token: '--on-accent', label: 'On accent', role: 'Text on marigold fill' },
];

export const semanticHues = [
  { key: 'income', label: 'Income · moss' },
  { key: 'expense', label: 'Expense · terracotta' },
  { key: 'caution', label: 'Caution · amber' },
  { key: 'info', label: 'Info · slate-blue' },
] as const;

export const aiTokens: ColourRole[] = [
  { token: '--ai-violet', label: 'Aurora violet', role: 'Gradient start (fill only)' },
  { token: '--ai-cyan', label: 'Aurora cyan', role: 'Gradient end (fill only)' },
  { token: '--ai-text', label: 'AI text', role: 'AI badge label, AI links' },
  { token: '--ai-mark', label: 'AI mark', role: 'Forecast line, AI icons' },
  { token: '--ai-cyan-mark', label: 'AI cyan mark', role: 'Secondary AI stroke' },
  { token: '--ai-soft', label: 'AI soft', role: 'AI chip background' },
];

/** Every foreground/background pair the UI is allowed to use, with its WCAG threshold. */
export type ContrastPair = { fg: string; bg: string; min: 4.5 | 3; use: string };

const textBgs = ['--paper', '--surface', '--surface-2'] as const;

export const contrastPairs: ContrastPair[] = [
  ...textBgs.flatMap((bg) => [
    { fg: '--ink', bg, min: 4.5 as const, use: 'Body text' },
    { fg: '--ink-muted', bg, min: 4.5 as const, use: 'Secondary text' },
    { fg: '--accent-text', bg, min: 4.5 as const, use: 'Accent text' },
    ...semanticHues.map((h) => ({
      fg: `--${h.key}-text`,
      bg,
      min: 4.5 as const,
      use: `${h.label} text`,
    })),
    { fg: '--ai-text', bg, min: 4.5 as const, use: 'AI label' },
  ]),
  ...semanticHues.map((h) => ({
    fg: `--${h.key}-text`,
    bg: `--${h.key}-soft`,
    min: 4.5 as const,
    use: `${h.label} chip`,
  })),
  { fg: '--accent-text', bg: '--accent-soft', min: 4.5, use: 'Active nav label' },
  { fg: '--ai-text', bg: '--ai-soft', min: 4.5, use: 'AI badge' },
  { fg: '--on-accent', bg: '--accent', min: 4.5, use: 'Primary button label' },
  ...textBgs.flatMap((bg) => [
    { fg: '--focus-ring', bg, min: 3 as const, use: 'Focus ring' },
    { fg: '--border-strong', bg, min: 3 as const, use: 'Input border' },
    ...semanticHues.map((h) => ({
      fg: `--${h.key}-mark`,
      bg,
      min: 3 as const,
      use: `${h.label} chart mark`,
    })),
    { fg: '--ai-mark', bg, min: 3 as const, use: 'Forecast line' },
    { fg: '--ai-cyan-mark', bg, min: 3 as const, use: 'AI secondary stroke' },
  ]),
];
