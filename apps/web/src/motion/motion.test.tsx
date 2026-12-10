import { render, screen } from '@testing-library/react';
import { describe, expect, it, vi } from 'vitest';

import { setMedia } from '../test/media';
import { AnimatedMoney, ChartReveal, motionPrefsFor, StaggerItem } from './index';
import { RouteTransition } from './RouteTransition';

// NumberFlow is a custom element driven by the Web Animations API, which jsdom lacks. The test
// checks what Lumen passes to it (integers only) and what assistive tech gets.
const numberFlowProps: Array<Record<string, unknown>> = [];
vi.mock('@number-flow/react', () => ({
  default: (props: Record<string, unknown>) => {
    numberFlowProps.push(props);
    return <span data-testid="number-flow">{String(props.value)}</span>;
  },
}));

describe('motion preferences', () => {
  it('uses token durations and distances normally', () => {
    const p = motionPrefsFor(false);
    expect([
      p.duration('instant'),
      p.duration('base'),
      p.duration('slow'),
      p.duration('spring'),
    ]).toEqual([120, 320, 600, 500]);
    expect(p.distance(6)).toBe(6);
    expect([0, 1, 11, 12, 40].map(p.staggerDelay)).toEqual([0, 30, 330, 330, 330]);
  });

  it('under reduced motion: no distance, no stagger, instant springs, ≤120ms durations', () => {
    const p = motionPrefsFor(true);
    expect([
      p.duration('instant'),
      p.duration('base'),
      p.duration('slow'),
      p.duration('spring'),
    ]).toEqual([120, 120, 120, 0]);
    expect(p.distance(6)).toBe(0);
    expect([0, 5, 20].map(p.staggerDelay)).toEqual([0, 0, 0]);
  });
});

describe('<StaggerItem>', () => {
  it('delays the first 12 rows by 30ms steps and caps the rest', () => {
    render(
      <ul>
        {[0, 1, 11, 30].map((i) => (
          <StaggerItem key={i} index={i} as="li">
            row {i}
          </StaggerItem>
        ))}
      </ul>,
    );
    expect(screen.getAllByRole('listitem').map((li) => li.style.animationDelay)).toEqual([
      '0ms',
      '30ms',
      '330ms',
      '330ms',
    ]);
  });

  it('removes the delay under reduced motion', () => {
    setMedia({ reducedMotion: true });
    render(<StaggerItem index={8}>row</StaggerItem>);
    expect(screen.getByText('row').style.animationDelay).toBe('0ms');
  });
});

describe('<ChartReveal>', () => {
  const reveal = (points: number) => {
    const { container } = render(
      <ChartReveal points={points}>
        <svg aria-label="chart" />
      </ChartReveal>,
    );
    return container.firstElementChild as HTMLElement;
  };

  it('draws in with a transform-only cover', () => {
    const el = reveal(90);
    expect(el.dataset.reveal).toBe('draw');
    expect(el.querySelector('[aria-hidden="true"]')).toHaveClass(
      'animate-cover-out',
      'origin-right',
    );
  });

  it('does not animate above 500 points', () => {
    const el = reveal(501);
    expect(el.dataset.reveal).toBe('none');
    expect(el.querySelector('.animate-cover-out')).toBeNull();
  });

  it('falls back to a fade under reduced motion', () => {
    setMedia({ reducedMotion: true });
    const el = reveal(90);
    expect(el.dataset.reveal).toBe('fade');
    expect(el).toHaveClass('animate-fade-in');
    expect(el.querySelector('.animate-cover-out')).toBeNull();
  });
});

describe('<AnimatedMoney>', () => {
  it('animates whole rupees as an integer and gives screen readers the settled text', () => {
    numberFlowProps.length = 0;
    render(<AnimatedMoney minor={-4823550} sign="auto" />);
    const props = numberFlowProps.at(-1)!;
    expect(props.value).toBe(48236); // ₹48,235.50 → half-up to ₹48,236, still an integer
    expect(Number.isInteger(props.value)).toBe(true);
    expect(props.prefix).toBe('−₹');
    expect(props.locales).toBe('en-IN');
    expect(screen.getByText('−₹48,236')).toHaveClass('sr-only');
    expect(screen.getByTestId('number-flow').parentElement).toHaveAttribute('aria-hidden', 'true');
  });

  it('keeps paise as static text when shown', () => {
    numberFlowProps.length = 0;
    render(<AnimatedMoney minor={12345} paise="always" />);
    expect(numberFlowProps.at(-1)).toMatchObject({ value: 123, suffix: '.45', prefix: '₹' });
  });

  it('disables the roll under reduced motion', () => {
    setMedia({ reducedMotion: true });
    numberFlowProps.length = 0;
    render(<AnimatedMoney minor={100} />);
    expect(numberFlowProps.at(-1)).toMatchObject({ transformTiming: { duration: 0 } });
  });
});

describe('<RouteTransition>', () => {
  it('does not fade the first route, then fades every navigation (including back)', () => {
    const view = (key: string) => (
      <RouteTransition routeKey={key}>
        <p>{key}</p>
      </RouteTransition>
    );
    const { rerender } = render(view('/'));
    expect(screen.getByText('/').parentElement).not.toHaveClass('animate-fade-in');
    rerender(view('/'));
    expect(screen.getByText('/').parentElement).not.toHaveClass('animate-fade-in');
    rerender(view('/wallets'));
    expect(screen.getByText('/wallets').parentElement).toHaveClass('animate-fade-in');
    rerender(view('/'));
    expect(screen.getByText('/').parentElement).toHaveClass('animate-fade-in');
  });
});
