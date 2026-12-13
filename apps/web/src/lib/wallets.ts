/**
 * What a wallet's numbers mean on screen. The API derives the figures (balance, available,
 * outstanding, over-limit); this maps them to labels and states, in integer paise only.
 */
import type { components } from './api/schema';
import { formatMoney } from './money';

type Wallet = components['schemas']['WalletResponse'];
type WalletType = components['schemas']['WalletType'];

const ORDER: Record<WalletType, number> = { bank: 0, savings: 1, upi: 2, credit_card: 3, cash: 4 };

export const byTypeThenName = (a: Wallet, b: Wallet) =>
  ORDER[a.type] - ORDER[b.type] || a.name.localeCompare(b.name);

export interface NetWorth {
  assets: number;
  liabilities: number;
  net: number;
}

/**
 * Net worth = assets minus liabilities, over the wallets that are not archived. Money owed is a
 * liability on a credit card or in an overdrawn account. The same rule as the API's
 * `/analytics/summary`, applied to the list so the header always matches the cards below it.
 */
export function netWorthOf(list: readonly Wallet[]): NetWorth {
  let assets = 0;
  let liabilities = 0;
  for (const w of list) {
    if (w.is_archived) continue;
    if (w.balance_minor >= 0) assets += w.balance_minor;
    else liabilities -= w.balance_minor;
  }
  return { assets, liabilities, net: assets - liabilities };
}

/**
 * How a balance is shown for this type of wallet. A credit card shows what is owed as a positive
 * "Outstanding", never as a negative bank balance.
 */
export function balanceFigure(
  type: WalletType,
  balanceMinor: number,
): { label: string; minor: number } {
  if (type !== 'credit_card') return { label: 'Balance', minor: balanceMinor };
  return balanceMinor > 0
    ? { label: 'In credit', minor: balanceMinor }
    : { label: 'Outstanding', minor: Math.abs(balanceMinor) };
}

export type CreditLevel = 'ok' | 'near' | 'over';

export const NEAR_LIMIT_PERCENT = 80;

/** The utilisation bar changes state at 80% and at 100%. */
export function creditLevel(percent: number): CreditLevel {
  if (percent >= 100) return 'over';
  return percent >= NEAR_LIMIT_PERCENT ? 'near' : 'ok';
}

/** The words that go with the utilisation bar, so its state is never colour alone. */
export function creditStatus(
  w: Pick<Wallet, 'over_limit_minor' | 'available_minor' | 'credit_utilization_percent'>,
  paise: 'auto' | 'never' = 'never',
): { level: CreditLevel; text: string } {
  const level = creditLevel(w.credit_utilization_percent ?? 0);
  if (w.over_limit_minor > 0)
    return { level, text: `Over limit by ${formatMoney(w.over_limit_minor, { paise })}` };
  const left = `${formatMoney(w.available_minor ?? 0, { paise })} available`;
  if (level === 'over') return { level, text: 'Limit reached' };
  return { level, text: level === 'near' ? `Near limit, ${left}` : left };
}

export interface Overdraft {
  /** How much of the amount the wallet does not have. */
  shortfallMinor: number;
  /** The wallet is set to no-overdraft, so the API will refuse it. */
  blocked: boolean;
}

/** Whether spending `amountMinor` goes past what the wallet has (the API's rule). */
export function overdraftFor(
  w: Pick<Wallet, 'available_minor' | 'allow_overdraft'>,
  amountMinor: number,
): Overdraft | null {
  if (w.available_minor === null || amountMinor <= w.available_minor) return null;
  return { shortfallMinor: amountMinor - w.available_minor, blocked: !w.allow_overdraft };
}

/**
 * The signed opening balance for the ledger. The card form asks what is owed, which the ledger
 * stores as a negative balance.
 */
export const openingBalanceMinor = (type: WalletType, entered: number) =>
  type === 'credit_card' ? -Math.abs(entered) || 0 : entered;

/** "Bank account ••4821" needs only the dots and digits; nothing when no digits are stored. */
export const maskedNumber = (last4: string | null) => (last4 ? `••${last4}` : null);
