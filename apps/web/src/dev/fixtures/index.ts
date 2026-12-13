/**
 * Showcase fixtures for /dev/components ONLY. Typed as API responses so the widgets render exactly
 * what the API would send; merchants, reasons and predictions are copied from the seeded demo
 * account. App code cannot import this module (ESLint no-restricted-imports), and
 * scripts/check-dist.mjs fails the build if any of it reaches a production bundle.
 *
 * Contract rule: every object literal here is checked against a generated schema type at the point
 * it is written (annotated variable, annotated helper return, or annotated callback return), so a
 * field the API adds, renames or drops is a compile error here, not a silent drift. No `as` casts.
 */
import { addDays, format, subDays } from 'date-fns';

import type { components } from '../../lib/api/schema';
import { formatMoney } from '../../lib/money';
import type { Insight } from '../../lib/queries/insights';

type S = components['schemas'];

/** Fixed "today" so screenshots are reproducible. */
export const TODAY = new Date(2026, 11, 9);
const iso = (d: Date) => d.toISOString();
const day = (d: Date) => format(d, 'yyyy-MM-dd');
const USER = '00000000-0000-4000-8000-000000000001';
const STAMP = iso(TODAY);

/** Deterministic PRNG (mulberry32) for the generated series. */
function rng(seed: number) {
  return () => {
    seed |= 0;
    seed = (seed + 0x6d2b79f5) | 0;
    let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
    t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

const id = (n: number) => `00000000-0000-4000-8000-${String(n).padStart(12, '0')}`;

export const categories: Pick<S['CategoryResponse'], 'id' | 'name'>[] = [
  'Bills & Utilities',
  'Cab & Auto',
  'Food Delivery',
  'Fuel',
  'Groceries',
  'House Rent',
  'OTT & Streaming',
  'Pharmacy',
  'Quick Commerce',
  'Restaurants & Cafes',
  'Salary',
  'Shopping',
  'Transport',
].map((name, i) => ({ id: id(100 + i), name }));
export const categoryName = (cid: string | null) =>
  categories.find((c) => c.id === cid)?.name ?? null;
const cat = (name: string) => categories.find((c) => c.name === name)!.id;

const wallet = (
  n: number,
  name: string,
  type: S['WalletType'],
  balance: number,
  extra: Partial<S['WalletResponse']> = {},
): S['WalletResponse'] => ({
  id: id(n),
  user_id: USER,
  name,
  type,
  currency: 'INR',
  opening_balance_minor: balance,
  credit_limit_minor: null,
  is_archived: false,
  balance_minor: balance,
  created_at: STAMP,
  updated_at: STAMP,
  account_last4: null,
  allow_overdraft: true,
  available_minor: Math.max(balance, 0),
  outstanding_minor: 0,
  over_limit_minor: 0,
  is_overdrawn: type !== 'credit_card' && balance < 0,
  month_in_minor: 0,
  month_out_minor: 0,
  ...extra,
});

export const wallets: S['WalletResponse'][] = [
  wallet(1, 'HDFC Savings', 'bank', 1_42_318_50, {
    account_last4: '4821',
    month_in_minor: 1_12_000_00,
    month_out_minor: 68_400_00,
  }),
  wallet(2, 'PhonePe UPI', 'upi', 3_204_00, {
    month_in_minor: 12_000_00,
    month_out_minor: 9_860_00,
  }),
  wallet(3, 'ICICI Credit Card', 'credit_card', -18_642_75, {
    credit_limit_minor: 1_50_000_00,
    account_last4: '7730',
    outstanding_minor: 18_642_75,
    available_minor: 1_31_357_25,
    available_credit_minor: 1_31_357_25,
    credit_utilization_percent: 12.43,
  }),
  wallet(4, 'Emergency fund', 'savings', 2_10_000_00),
  wallet(5, 'Cash', 'cash', 1_850_00),
];

const prediction = (
  label: string,
  band: string,
  confidence: number,
  explanation: string[],
  extra: Partial<S['TransactionPredictionResponse']> = {},
): S['TransactionPredictionResponse'] => ({
  prediction_id: id(900 + explanation.length + Math.round(confidence * 100)),
  predicted_label: label,
  confidence,
  margin: 0.41,
  band,
  is_ambiguous: false,
  unseen_score: 0.12,
  explanation,
  model_name: 'tfidf_logreg',
  model_version: '2026.11.3',
  created_at: STAMP,
  ...extra,
});

const txn = (
  n: number,
  daysAgo: number,
  type: S['TransactionType'],
  amount: number,
  raw: string,
  norm: string | null,
  category: string | null,
  extra: Partial<S['TransactionResponse']> = {},
): S['TransactionResponse'] => ({
  id: id(200 + n),
  user_id: USER,
  wallet_id: wallets[0].id,
  amount_minor: amount,
  type,
  direction: null,
  category_id: category ? cat(category) : null,
  merchant_raw: raw,
  merchant_norm: norm,
  description: raw,
  occurred_at: iso(subDays(TODAY, daysAgo)),
  transfer_group_id: null,
  source: 'simulator',
  tags: [],
  splits: [],
  needs_review: false,
  prediction: null,
  created_at: STAMP,
  updated_at: STAMP,
  ...extra,
});

export const transactions: S['TransactionResponse'][] = [
  txn(1, 0, 'expense', 932_53, 'UPI/376295913/zepto/okaxis', 'zepto', 'Quick Commerce', {
    wallet_id: wallets[1].id,
    prediction: prediction('Quick Commerce', 'auto_apply', 0.97, [
      'word__zepto',
      'word__okaxis',
      'char__zep',
    ]),
  }),
  txn(2, 0, 'expense', 2_499_00, 'UPI/510923771/AMAZON PAY INDIA/ibl', 'amazon', 'Shopping', {
    needs_review: true,
    prediction: prediction('Shopping', 'review', 0.81, ['word__amazon', 'word__upi', 'word__ibl'], {
      is_ambiguous: true,
      margin: 0.06,
    }),
  }),
  txn(
    3,
    1,
    'expense',
    1_180_00,
    'NEFT/HDFC0000240/SRI VENKATESWARA ENTERPRISES LTD',
    'sri venkateswara enterprises',
    null,
    {
      prediction: prediction(
        'Bills & Utilities',
        'suggest_only',
        0.41,
        ['word__ltd', 'char__96/c', 'char__ltd'],
        {
          unseen_score: 0.88,
        },
      ),
    },
  ),
  txn(
    4,
    1,
    'income',
    1_12_000_00,
    'NEFT/ACME TECHNOLOGIES PVT LTD/SALARY DEC',
    'acme technologies',
    'Salary',
  ),
  txn(5, 2, 'transfer', 10_000_00, 'Transfer to Emergency fund', null, null, {
    direction: 'outflow',
    transfer_group_id: id(700),
  }),
  txn(6, 3, 'expense', 419_75, 'POS/432150XXXXXX2604/Uber Auto/CHENNAI', 'uber auto', 'Transport', {
    wallet_id: wallets[2].id,
    // The user corrected the model (it said Cab & Auto): a plain ledger fact now, no AI badge.
    prediction: prediction('Cab & Auto', 'auto_apply', 0.93, ['word__uber', 'word__auto']),
  }),
];

export const insightsList: Insight[] = [
  {
    id: id(301),
    user_id: USER,
    txn_id: id(206),
    type: 'anomaly_amount_spike',
    severity: 'medium',
    status: 'open',
    created_at: iso(subDays(TODAY, 1)),
    payload: {
      reasons: ['16.9x your usual Transport spend'],
      contributions: { robust_z: 18.19, amount_ratio: 16.87 },
      score: 0.81,
      anomaly_type: 'amount_spike',
      low_confidence: false,
      merchant_norm: 'indianoil',
      amount_minor: 4_197_53,
    },
  },
  {
    id: id(302),
    user_id: USER,
    txn_id: id(207),
    type: 'anomaly_burst_small',
    severity: 'low',
    status: 'open',
    created_at: iso(subDays(TODAY, 2)),
    payload: {
      reasons: ['Unusually many transactions: 4 in 60 minutes (blinkit)'],
      contributions: { txns_wallet_1h: 4 },
      score: 0.5,
      anomaly_type: 'burst_small',
      low_confidence: true,
      merchant_norm: 'blinkit',
      amount_minor: 943_87,
    },
  },
  {
    id: id(303),
    user_id: USER,
    txn_id: id(208),
    type: 'anomaly_recurring_price_change',
    severity: 'medium',
    status: 'open',
    created_at: iso(subDays(TODAY, 4)),
    payload: {
      reasons: ['Netflix charged ₹799, usually ~₹649'],
      contributions: {},
      score: 0.75,
      anomaly_type: 'recurring_price_change',
      low_confidence: false,
      merchant_norm: 'netflix',
      amount_minor: 799_00,
    },
  },
  {
    id: id(304),
    user_id: USER,
    txn_id: id(209),
    type: 'anomaly_amount_spike',
    severity: 'medium',
    status: 'dismissed',
    created_at: iso(subDays(TODAY, 6)),
    payload: {
      reasons: ['2.4x your usual dmart spend'],
      contributions: { amount_ratio: 2.44 },
      score: 0.64,
      anomaly_type: 'amount_spike',
      low_confidence: false,
      merchant_norm: 'dmart',
      amount_minor: 4_428_33,
    },
  },
];

const TOP_MERCHANTS = ['swiggy', 'bigbasket', 'uber', 'amazon', 'zomato', 'indian oil'];

/** 90 days of history (the forecast below covers the next 30). */
export const dailyActuals: S['DailyTotalsItemResponse'][] = (() => {
  const r = rng(7);
  return Array.from({ length: 90 }, (_, i): S['DailyTotalsItemResponse'] => {
    const d = subDays(TODAY, 89 - i);
    const weekend = d.getDay() === 0 || d.getDay() === 6;
    const quiet = r() < 0.12;
    const base = quiet ? 0 : Math.round((600 + r() * (weekend ? 3200 : 1800)) * 100);
    const spike = r() < 0.05 ? Math.round(r() * 9000) * 100 : 0;
    return {
      day: day(d),
      income_minor: d.getDate() === 1 ? 1_12_000_00 : 0,
      expense_minor: base + spike,
      transaction_count: quiet ? 0 : 1 + Math.floor(r() * 5),
      top_merchant: base + spike > 0 ? TOP_MERCHANTS[i % TOP_MERCHANTS.length] : null,
    };
  });
})();

export const forecast: S['MlForecastResponse'] = (() => {
  const r = rng(11);
  const daily = Array.from({ length: 30 }, (_, i): S['ForecastDayResponse'] => {
    const d = addDays(TODAY, i + 1);
    const weekend = d.getDay() === 0 || d.getDay() === 6;
    const p50 = Math.round((1400 + (weekend ? 900 : 0) + r() * 300) * 100);
    const spread = 1 + i / 40;
    return {
      day: day(d),
      point_minor: p50,
      p50_minor: p50,
      p10_minor: Math.round(p50 * (1 - 0.45 * Math.min(spread, 1.6) * 0.8)),
      p90_minor: Math.round(p50 * (1 + 0.6 * spread)),
    };
  });
  const sum = (k: 'p10_minor' | 'p50_minor' | 'p90_minor' | 'point_minor') =>
    daily.reduce((s, x) => s + x[k], 0);
  return {
    model_name: 'ets_quantile',
    horizon: 30,
    history_days: 90,
    low_data_confidence: false,
    cached: true,
    status: 'ready',
    data_sufficiency: 'sufficient',
    model_version: 'lightgbm_quantile-p1-fixture',
    input_hash: 'f'.repeat(64),
    computed_at: TODAY.toISOString(),
    refresh_queued: false,
    total_point_minor: sum('point_minor'),
    total_p50_minor: sum('p50_minor'),
    // Totals come from the model's own simulation, so they are narrower than summed daily bounds.
    total_p10_minor: Math.round(sum('p50_minor') * 0.86),
    total_p90_minor: Math.round(sum('p50_minor') * 1.17),
    daily,
    by_category: [],
  };
})();

const month = format(TODAY, 'yyyy-MM');
const budget = (
  n: number,
  name: string,
  amount: number,
  spent: number,
): S['BudgetStatusResponse'] => {
  const pct = (spent * 100) / amount;
  return {
    id: id(400 + n),
    user_id: USER,
    category_id: cat(name),
    category_name: name,
    month,
    period: 'monthly',
    start_date: `${month}-01`,
    end_date: null,
    amount_minor: amount,
    rollover_enabled: false,
    rollover_minor: 0,
    effective_amount_minor: amount,
    spent_minor: spent,
    remaining_minor: amount - spent,
    percentage_used: pct,
    alert_level: spent >= amount ? 'exceeded_100' : pct >= 80 ? 'warning_80' : 'none',
    created_at: STAMP,
    updated_at: STAMP,
  };
};
export const budgets: S['BudgetStatusResponse'][] = [
  budget(1, 'Groceries', 12_000_00, 5_480_00),
  budget(2, 'Food Delivery', 6_000_00, 4_120_00),
  budget(3, 'Transport', 4_000_00, 3_380_00),
  budget(4, 'Shopping', 8_000_00, 8_650_00),
];
const risk = (
  b: S['BudgetStatusResponse'],
  p10: number,
  p50: number,
  p90: number,
  prob: number,
  level: string,
): S['BudgetRiskItemResponse'] => ({
  budget_id: b.id,
  category_id: b.category_id,
  category_name: b.category_name,
  month,
  effective_budget_minor: b.effective_amount_minor,
  spent_so_far_minor: b.spent_minor,
  projected_p10_minor: p10,
  projected_p50_minor: p50,
  projected_p90_minor: p90,
  exceed_probability: prob,
  risk_level: level,
  remaining_days: 22,
  low_data_confidence: false,
});
export const budgetRisks: S['BudgetRiskItemResponse'][] = [
  risk(budgets[0], 9_400_00, 10_800_00, 12_600_00, 0.22, 'low'),
  risk(budgets[1], 6_100_00, 7_300_00, 8_900_00, 0.78, 'high'),
  risk(budgets[2], 3_900_00, 4_350_00, 5_100_00, 0.55, 'medium'),
  risk(budgets[3], 8_650_00, 9_400_00, 10_900_00, 1, 'high'),
];

export const budgetRiskResponse: S['MlBudgetRiskResponse'] = {
  month,
  items: budgetRisks,
  cached: false,
  status: 'ready',
  model_version: forecast.model_version,
  input_hash: forecast.input_hash,
  computed_at: forecast.computed_at,
  refresh_queued: false,
};

const node = (
  nid: string,
  kind: S['FlowNodeKind'],
  label: string,
  total: number,
): S['FlowNodeResponse'] => ({
  id: nid,
  kind,
  label,
  ref_id: null,
  total_minor: total,
});
export const flows: S['MoneyFlowsResponse'] = {
  start_day: day(subDays(TODAY, 29)),
  end_day: day(TODAY),
  total_income_minor: 1_30_000_00,
  total_expense_minor: 78_430_00,
  nodes: [
    node('in:salary', 'income', 'Salary', 1_12_000_00),
    node('in:freelance', 'income', 'Freelance & Business', 18_000_00),
    node('w:hdfc', 'wallet', 'HDFC Savings', 1_30_000_00),
    node('w:upi', 'wallet', 'PhonePe UPI', 14_200_00),
    node('w:icici', 'wallet', 'ICICI Credit Card', 18_630_00),
    node('ex:rent', 'expense', 'House Rent', 22_939_00),
    node('ex:groc', 'expense', 'Groceries', 12_480_00),
    node('ex:food', 'expense', 'Food Delivery', 9_120_00),
    node('ex:shop', 'expense', 'Shopping', 13_650_00),
    node('ex:trans', 'expense', 'Transport', 6_380_00),
    node('ex:bills', 'expense', 'Bills & Utilities', 13_861_00),
  ],
  links: [
    { source: 'in:salary', target: 'w:hdfc', amount_minor: 1_12_000_00 },
    { source: 'in:freelance', target: 'w:hdfc', amount_minor: 18_000_00 },
    { source: 'w:hdfc', target: 'ex:rent', amount_minor: 22_939_00 },
    { source: 'w:hdfc', target: 'ex:bills', amount_minor: 13_861_00 },
    { source: 'w:hdfc', target: 'ex:groc', amount_minor: 8_800_00 },
    { source: 'w:upi', target: 'ex:groc', amount_minor: 3_680_00 },
    { source: 'w:upi', target: 'ex:food', amount_minor: 6_140_00 },
    { source: 'w:upi', target: 'ex:trans', amount_minor: 4_380_00 },
    { source: 'w:icici', target: 'ex:shop', amount_minor: 13_650_00 },
    { source: 'w:icici', target: 'ex:food', amount_minor: 2_980_00 },
    { source: 'w:icici', target: 'ex:trans', amount_minor: 2_000_00 },
  ],
};

export const breakdown: S['CategoryBreakdownItemResponse'][] = (
  [
    ['House Rent', 22_939_00],
    ['Shopping', 13_650_00],
    ['Bills & Utilities', 13_861_00],
    ['Groceries', 12_480_00],
    ['Food Delivery', 9_120_00],
    ['Transport', 6_380_00],
    ['Pharmacy', 1_240_00],
    ['OTT & Streaming', 948_00],
  ] as const
).map(([name, amt]): S['CategoryBreakdownItemResponse'] => ({
  category_id: cat(name),
  category_name: name,
  total_amount_minor: amt,
  percentage: (amt * 100) / 80_618_00,
}));

const trendRows: [month: string, income: number, expense: number][] = [
  ['2026-07', 1_12_000_00, 71_240_00],
  ['2026-08', 1_12_000_00, 84_910_00],
  ['2026-09', 1_24_500_00, 76_380_00],
  ['2026-10', 1_12_000_00, 98_760_00],
  ['2026-11', 1_30_000_00, 81_120_00],
  ['2026-12', 1_12_000_00, 29_870_00],
];
export const monthlyTrend: S['MonthlyTrendItemResponse'][] = trendRows.map(
  ([month, inc, exp]): S['MonthlyTrendItemResponse'] => ({
    month,
    income_minor: inc,
    expense_minor: exp,
    net_savings_minor: inc - exp,
  }),
);

const goal = (
  n: number,
  name: string,
  target: number,
  current: number,
  targetDate: Date | null,
  status: S['GoalStatus'] = 'active',
): S['GoalResponse'] => ({
  id: id(500 + n),
  user_id: USER,
  name,
  target_amount_minor: target,
  current_amount_minor: current,
  remaining_minor: Math.max(target - current, 0),
  progress_percent: (current * 100) / target,
  target_date: targetDate ? day(targetDate) : null,
  status,
  contributions_count: 6,
  created_at: STAMP,
  updated_at: STAMP,
});
export const goals: S['GoalResponse'][] = [
  goal(1, 'Goa trip', 60_000_00, 22_500_00, new Date(2027, 4, 15)),
  goal(2, 'New laptop', 1_20_000_00, 18_000_00, null),
  goal(3, 'Emergency fund', 2_10_000_00, 2_10_000_00, new Date(2026, 9, 1), 'completed'),
];

const recurring = (
  n: number,
  merchant: string,
  interval: string,
  amount: number,
  next: Date,
  status: string,
  extra: Partial<S['RecurringCandidateResponse']> = {},
): S['RecurringCandidateResponse'] => ({
  id: id(600 + n),
  user_id: USER,
  merchant_norm: merchant,
  interval,
  amount_minor: amount,
  annualised_cost_minor:
    amount *
    (interval === 'monthly' ? 12 : interval === 'weekly' ? 52 : interval === 'quarterly' ? 4 : 1),
  expected_next_date: day(next),
  confidence: 0.9,
  is_variable: false,
  occurrence_count: 3,
  reason: `Detected ${interval} fixed bill (3 occurrences, ~${formatMoney(amount, { paise: 'never' })})`,
  config_version: '1.0',
  status,
  created_at: STAMP,
  updated_at: STAMP,
  ...extra,
});
export const recurringList: S['RecurringCandidateResponse'][] = [
  recurring(1, 'netflix', 'monthly', 649_00, addDays(TODAY, 3), 'detected'),
  recurring(2, 'landlord rent', 'monthly', 22_939_00, addDays(TODAY, 22), 'detected', {
    is_variable: true,
    reason: 'Detected monthly variable bill (3 occurrences, ~₹22,939)',
  }),
  recurring(3, 'cult.fit', 'monthly', 1_499_00, addDays(TODAY, 11), 'confirmed'),
  recurring(4, 'amazon prime', 'yearly', 1_499_00, addDays(TODAY, 140), 'rejected'),
];

export const reviewQueue: S['MlReviewQueueItemResponse'][] = [
  {
    transaction_id: id(801),
    prediction_id: id(851),
    amount_minor: 2_499_00,
    occurred_at: iso(TODAY),
    merchant_raw: 'UPI/510923771/AMAZON PAY INDIA/ibl',
    merchant_norm: 'amazon',
    description: null,
    predicted_label: 'Shopping',
    confidence: 0.81,
    band: 'review',
    margin: 0.06,
    is_ambiguous: true,
    unseen_score: 0.2,
    uncertainty: 0.94,
    explanation: ['word__amazon', 'word__upi', 'word__ibl'],
    model_version: '2026.11.3',
  },
  {
    transaction_id: id(802),
    prediction_id: id(852),
    amount_minor: 350_00,
    occurred_at: iso(subDays(TODAY, 1)),
    merchant_raw: 'CASH/TAXI BAR/0042',
    merchant_norm: 'taxi bar',
    description: null,
    predicted_label: 'Transport',
    confidence: 0.74,
    band: 'review',
    margin: 0.18,
    is_ambiguous: false,
    unseen_score: 0.71,
    uncertainty: 0.82,
    explanation: ['word__cash', 'char__ta ', 'char__ bar'],
    model_version: '2026.11.3',
  },
  {
    transaction_id: id(803),
    prediction_id: id(853),
    amount_minor: 8_480_00,
    occurred_at: iso(subDays(TODAY, 2)),
    merchant_raw: 'POS/8480/CHAI POINT INTL',
    merchant_norm: 'chai point',
    description: null,
    predicted_label: 'Restaurants & Cafes',
    confidence: 0.69,
    band: 'review',
    margin: 0.11,
    is_ambiguous: false,
    unseen_score: 0.35,
    uncertainty: 0.78,
    explanation: ['char__cha', 'char__8480', 'char__int '],
    model_version: '2026.11.3',
  },
];

export const summary: S['AnalyticsSummaryResponse'] = {
  total_income_minor: 1_12_000_00,
  total_expense_minor: 29_870_00,
  net_savings_minor: 82_130_00,
  savings_rate_percent: 73.3,
  net_worth_minor: wallets.reduce((s, w) => s + w.balance_minor, 0),
  assets_minor: wallets.reduce((s, w) => s + Math.max(w.balance_minor, 0), 0),
  liabilities_minor: wallets.reduce((s, w) => s + Math.max(-w.balance_minor, 0), 0),
};
