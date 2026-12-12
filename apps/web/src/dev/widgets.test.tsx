/**
 * Widget library tests: AI band contract, keyboard paths, integer money maths, load states, and
 * the rule that the aurora only appears inside model-generated ([data-ai]) elements. Lives in
 * src/dev because it renders the showcase fixtures.
 */
import { render, screen } from '@testing-library/react';
import { format } from 'date-fns';
import userEvent from '@testing-library/user-event';
import type { ReactElement } from 'react';
import { describe, expect, it, vi } from 'vitest';

import { BAND_LABEL, asBand, parseFeature } from '../components/ai/band';
import { ConfidenceChip } from '../components/ai/ConfidenceChip';
import { TooltipProvider } from '../components/ui/overlays';
import { LoadState, Panel } from '../components/ui/panel';
import { Modal } from '../components/ui/sheet';
import { BudgetTides, likelyRange, riskHint, tideStatus } from '../components/widgets/BudgetTides';
import { toSlices } from '../components/widgets/CategoryDonut';
import { monthsToReach, requiredMonthly, whatIf } from '../components/widgets/GoalRing';
import { ForecastRibbon, forecastState } from '../components/widgets/ForecastRibbon';
import { describeSpendDay, HeatCalendar, spendLevels } from '../components/widgets/HeatCalendar';
import { InsightCard, InsightStories } from '../components/widgets/Insights';
import { topFlows } from '../components/widgets/MoneyRiver';
import { ReviewStack } from '../components/widgets/ReviewStack';
import { TransactionRow, categoryState } from '../components/widgets/TransactionRow';
import { parseDay } from '../lib/format';
import { PENDING_FORECAST_POLL_MS, pollWhilePending } from '../lib/queries/ml';
import { setMedia } from '../test/media';
import * as fx from './fixtures';

const ui = (el: ReactElement) => render(<TooltipProvider>{el}</TooltipProvider>);

describe('AI band contract', () => {
  it('maps the model band to the confidence label, unknown bands to "not applied"', () => {
    expect(BAND_LABEL[asBand('auto_apply')]).toBe('High');
    expect(BAND_LABEL[asBand('review')]).toBe('Medium');
    expect(BAND_LABEL[asBand('suggest_only')]).toBe('Low');
    expect(asBand('something_new')).toBe('suggest_only');
  });

  it('parses the explanation features into word and character n-grams', () => {
    expect(parseFeature('word__amazon')).toEqual({ kind: 'word', text: 'amazon' });
    expect(parseFeature('char__ta ')).toEqual({ kind: 'char', text: 'ta ' });
    expect(parseFeature('char_wb__zep')).toEqual({ kind: 'char', text: 'zep' });
  });

  it('shows the label, not the raw score, on the confidence chip', () => {
    ui(<ConfidenceChip band="review" confidence={0.8123} />);
    expect(screen.getByText('Medium confidence')).toBeInTheDocument();
    expect(screen.queryByText(/0\.81/)).not.toBeInTheDocument(); // only in the hover/focus hint
  });

  it('marks a row as AI only when the applied category is the model’s own auto choice', () => {
    const [auto, review, suggested, , , corrected] = fx.transactions;
    expect(categoryState(auto, 'Quick Commerce').kind).toBe('ai');
    expect(categoryState(review, 'Shopping').kind).toBe('review');
    expect(categoryState(suggested, null)).toMatchObject({
      kind: 'suggested',
      suggestion: 'Bills & Utilities',
    });
    // The user changed Cab & Auto → Transport: a plain ledger fact now.
    expect(categoryState(corrected, 'Transport')).toEqual({ kind: 'plain', name: 'Transport' });
  });

  it('never shows a suggest_only prediction as applied, in the shape the API stores it', () => {
    // ml_service leaves category_id null and sets needs_review for every non-auto band.
    const apiShape = { ...fx.transactions[2], category_id: null, needs_review: true };
    expect(categoryState(apiShape, null)).toEqual({
      kind: 'suggested',
      suggestion: 'Bills & Utilities',
      name: null,
    });
    ui(<TransactionRow txn={apiShape} categoryName={null} onAccept={() => {}} />);
    expect(screen.getByText('Suggested: Bills & Utilities')).toBeInTheDocument();
    expect(screen.queryByText('Needs review')).not.toBeInTheDocument();
  });

  it('offers confirm and change on a needs-review row', async () => {
    const onAccept = vi.fn();
    ui(
      <TransactionRow
        txn={fx.transactions[1]}
        categoryName="Shopping"
        onAccept={onAccept}
        onChangeCategory={() => {}}
      />,
    );
    expect(screen.getByText('Needs review')).toBeInTheDocument();
    await userEvent.click(screen.getByRole('button', { name: 'Confirm Shopping' }));
    expect(onAccept).toHaveBeenCalledOnce();
  });
});

describe('ReviewStack keyboard', () => {
  const setup = () => {
    setMedia({ reducedMotion: true });
    const onDecide = vi.fn();
    const onUndo = vi.fn();
    ui(
      <ReviewStack
        data={fx.reviewQueue}
        categories={fx.categories}
        total={fx.reviewQueue.length}
        onDecide={onDecide}
        onUndo={onUndo}
      />,
    );
    return { onDecide, onUndo, region: screen.getByRole('region', { name: 'Review stack' }) };
  };

  it('Y confirms, Z undoes, arrows move, N opens the category picker', async () => {
    const { onDecide, onUndo, region } = setup();
    const user = userEvent.setup();
    region.focus();
    expect(screen.getByText(/^1$/)).toBeInTheDocument();

    await user.keyboard('y');
    expect(onDecide).toHaveBeenCalledWith({
      item: fx.reviewQueue[0],
      decision: { kind: 'confirm' },
    });
    expect(await screen.findByRole('article', { name: /Taxi Bar/ })).toBeInTheDocument();

    await user.keyboard('z');
    expect(onUndo).toHaveBeenCalledOnce();
    expect(await screen.findByRole('article', { name: /Amazon/ })).toBeInTheDocument();

    await user.keyboard('{ArrowRight}');
    expect(await screen.findByRole('article', { name: /Taxi Bar/ })).toBeInTheDocument();

    await user.keyboard('n');
    expect(screen.getByRole('combobox', { name: 'Correct category' })).toHaveFocus();
  });

  it('shows "All caught up" after the last decision', async () => {
    const { region } = setup();
    region.focus();
    await userEvent.keyboard('yyy');
    expect(await screen.findByText('All caught up')).toBeInTheDocument();
  });
});

describe('HeatCalendar', () => {
  it('ramps by quartiles of spending days and keeps zero days empty', () => {
    const level = spendLevels([0, 100, 200, 300, 400]);
    expect([0, 100, 200, 300, 400].map(level)).toEqual([0, 1, 2, 3, 4]);
  });

  it('names the top merchant in the day description, and leaves it out when there is none', () => {
    const base = { day: '2026-12-08', income_minor: 0, transaction_count: 3 };
    expect(describeSpendDay({ ...base, expense_minor: 1_250_00, top_merchant: 'indian oil' })).toBe(
      'Tue 8 Dec: ₹1,250 spent · mostly at Indian Oil · 3 transactions',
    );
    expect(describeSpendDay({ ...base, expense_minor: 1_250_00, top_merchant: null })).toBe(
      'Tue 8 Dec: ₹1,250 spent · 3 transactions',
    );
    expect(describeSpendDay({ ...base, expense_minor: 0, top_merchant: null })).toBe(
      'Tue 8 Dec: nothing spent · 3 transactions',
    );
  });

  it('moves between days with the arrow keys (←/→ a week, ↑/↓ a day)', async () => {
    const days = fx.dailyActuals.slice(-21);
    ui(<HeatCalendar data={days} />);
    const user = userEvent.setup();
    await user.tab();
    const focused = () => document.activeElement?.getAttribute('aria-label') ?? '';
    const label = (back: number) => format(parseDay(days[days.length - 1 - back].day), 'EEE d MMM');
    expect(focused().startsWith(`${label(0)}:`)).toBe(true);
    await user.keyboard('{ArrowLeft}');
    expect(focused().startsWith(`${label(7)}:`)).toBe(true);
    await user.keyboard('{ArrowUp}');
    expect(focused().startsWith(`${label(8)}:`)).toBe(true);
  });
});

describe('integer money maths', () => {
  it('goal what-if: whole months and a ₹500-rounded monthly amount', () => {
    expect(monthsToReach(37_500_00, 7_500_00)).toBe(5);
    expect(monthsToReach(37_500_01, 7_500_00)).toBe(6);
    expect(monthsToReach(0, 0)).toBe(0);
    expect(monthsToReach(100, 0)).toBeNull();
    // 5 months from 9 Dec 2026 to 15 May 2027: ₹37,500 / 5 = ₹7,500.
    expect(requiredMonthly(37_500_00, fx.TODAY, new Date(2027, 4, 15))).toBe(7_500_00);
    expect(requiredMonthly(37_400_00, fx.TODAY, new Date(2027, 4, 15))).toBe(7_500_00); // ₹7,480 → ₹7,500
    expect(whatIf(37_500_00, 7_500_00, fx.TODAY, new Date(2027, 4, 15))).toMatch(
      /5 months, around May 2027, right on your target/,
    );
    expect(whatIf(37_500_00, 5_000_00, fx.TODAY, new Date(2027, 4, 15))).toMatch(
      /about 3 months after your target/,
    );
  });

  it('category slices: top 5 plus an integer "Other"', () => {
    const slices = toSlices(fx.breakdown);
    expect(slices).toHaveLength(6);
    expect(slices[5]).toMatchObject({ key: 'other', amount_minor: 6_380_00 + 1_240_00 + 948_00 });
    expect(slices.reduce((s, x) => s + x.amount_minor, 0)).toBe(
      fx.breakdown.reduce((s, x) => s + x.total_amount_minor, 0),
    );
    expect(slices.every((x) => Number.isInteger(x.amount_minor))).toBe(true);
  });

  it('money river summary lists the largest flows first', () => {
    expect(topFlows(fx.flows, 2)).toEqual([
      { from: 'Salary', to: 'HDFC Savings', amount_minor: 1_12_000_00 },
      { from: 'HDFC Savings', to: 'House Rent', amount_minor: 22_939_00 },
    ]);
  });

  it('budget tide: a ledger overspend outranks the forecast', () => {
    const [groceries, food, transport, shopping] = fx.budgets;
    const risk = (i: number) => fx.budgetRisks[i];
    expect(tideStatus(groceries, risk(0))).toBe('on-track');
    expect(tideStatus(food, risk(1))).toBe('likely-over');
    expect(tideStatus(transport, risk(2))).toBe('near');
    expect(tideStatus(shopping, risk(3))).toBe('over');
    expect(tideStatus(food)).toBe('on-track'); // 69% used, no forecast: the ledger alone says on track
  });

  it('phrases the month-end projection as a range, or "about" when it collapses', () => {
    const r = fx.budgetRisks[0];
    expect(likelyRange(r)).toMatch(/^Likely ₹[\d,]+–₹[\d,]+$/);
    expect(
      likelyRange({ ...r, projected_p10_minor: 0, projected_p50_minor: 0, projected_p90_minor: 0 }),
    ).toBe('Likely about ₹0');
  });
});

describe('Modal', () => {
  it('is exposed as a named dialog when no role is passed', () => {
    render(
      <Modal open onOpenChange={() => {}} title="New budget">
        <p>body</p>
      </Modal>,
    );
    expect(screen.getByRole('dialog', { name: 'New budget' })).toBeInTheDocument();
  });
});

describe('load states', () => {
  const body = (state: Parameters<typeof LoadState<string[]>>[0]['state']) =>
    render(
      <LoadState
        state={state}
        skeleton={<p>skeleton</p>}
        isEmpty={(d) => d.length === 0}
        empty={<p>empty</p>}
      >
        {(d) => <p>{d.join(',')}</p>}
      </LoadState>,
    );

  it('loading → skeleton (busy), error → retry, empty → empty, data → content', async () => {
    const { unmount } = body({ data: undefined, isLoading: true });
    expect(screen.getByText('skeleton').parentElement).toHaveAttribute('aria-busy', 'true');
    unmount();
    const onRetry = vi.fn();
    const r2 = body({ data: undefined, error: new TypeError('fetch failed'), onRetry });
    await userEvent.click(screen.getByRole('button', { name: 'Try again' }));
    expect(onRetry).toHaveBeenCalled();
    r2.unmount();
    const r3 = body({ data: [] });
    expect(screen.getByText('empty')).toBeInTheDocument();
    r3.unmount();
    body({ data: ['a', 'b'], error: new Error('refetch failed') }); // data stays on screen
    expect(screen.getByText('a,b')).toBeInTheDocument();
  });
});

describe('aurora rule', () => {
  it('every aurora element sits inside a [data-ai] element', () => {
    const { container } = ui(
      <>
        <Panel ai title="AI panel">
          x
        </Panel>
        <BudgetTides data={fx.budgets} risks={fx.budgetRisks} />
        <InsightStories data={fx.insightsList} />
        <InsightCard insight={fx.insightsList[0]} />
        <ReviewStack data={fx.reviewQueue} categories={fx.categories} onDecide={() => {}} />
        <TransactionRow txn={fx.transactions[0]} categoryName="Quick Commerce" />
      </>,
    );
    const aurora = container.querySelectorAll('[class*="aurora-"]');
    expect(aurora.length).toBeGreaterThan(5);
    for (const el of aurora) expect(el.closest('[data-ai]')).not.toBeNull();
  });
});

describe('precomputed forecast states (ADR-0015)', () => {
  const ready = fx.forecast;

  it('flags nothing for a ready forecast with enough history', () => {
    expect(forecastState(ready)).toBeNull();
  });

  it('says "Computing" over the moving-average stand-in, "Updating" over an older run', () => {
    const computing = forecastState({ ...ready, status: 'computing', low_data_confidence: true });
    expect(computing).toMatchObject({ label: 'Computing', busy: true });
    expect(computing?.hint).toMatch(/28-day average/);
    const stale = forecastState({ ...ready, status: 'stale' });
    expect(stale).toMatchObject({ label: 'Updating', busy: true });
    expect(stale?.hint).toMatch(/Showing the forecast from/);
    expect(forecastState({ ...ready, low_data_confidence: true, history_days: 30 })?.label).toBe(
      'Limited data',
    );
  });

  it('shows the state chip on the ribbon and names it for screen readers', () => {
    ui(
      <ForecastRibbon
        data={{ ...ready, status: 'computing', low_data_confidence: true }}
        isLoading={false}
      />,
    );
    expect(screen.getByLabelText(/^Computing\./)).toBeInTheDocument();
    expect(
      screen.getByText(/quick estimate while the full forecast is computed/),
    ).toBeInTheDocument();
  });

  it('polls only while the stored forecast is missing or stale', () => {
    expect(pollWhilePending(undefined)).toBe(false);
    expect(pollWhilePending({ status: 'ready' as const })).toBe(false);
    expect(pollWhilePending({ status: 'computing' as const })).toBe(PENDING_FORECAST_POLL_MS);
    expect(pollWhilePending({ status: 'stale' as const })).toBe(PENDING_FORECAST_POLL_MS);
  });

  it('budget hint says where the month-end estimate comes from', () => {
    const r = fx.budgetRisks[0];
    expect(riskHint(r, 'computing')).toMatch(/28-day average/);
    expect(riskHint(r, 'stale')).toMatch(/previous forecast/);
    expect(riskHint(r)).toMatch(/^Model estimate from \d+ days left/);
  });
});
