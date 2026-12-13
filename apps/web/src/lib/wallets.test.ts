import { describe, expect, it } from 'vitest';

import { wallets } from '../dev/fixtures';
import {
  balanceFigure,
  creditLevel,
  creditStatus,
  netWorthOf,
  openingBalanceMinor,
  overdraftFor,
} from './wallets';

const [bank, upi, card] = wallets;

describe('netWorthOf', () => {
  it('is assets minus liabilities, counting cards and overdrawn wallets as money owed', () => {
    const overdrawn = { ...upi, balance_minor: -5_000_00 };
    expect(netWorthOf([bank, overdrawn, card])).toEqual({
      assets: 1_42_318_50,
      liabilities: 5_000_00 + 18_642_75,
      net: 1_42_318_50 - 5_000_00 - 18_642_75,
    });
  });

  it('leaves archived wallets out', () => {
    expect(netWorthOf([bank, { ...card, is_archived: true }]).net).toBe(1_42_318_50);
  });
});

describe('balanceFigure', () => {
  it('shows a card as outstanding, never as a negative balance', () => {
    expect(balanceFigure('credit_card', -500_00)).toEqual({ label: 'Outstanding', minor: 500_00 });
    expect(balanceFigure('credit_card', 0)).toEqual({ label: 'Outstanding', minor: 0 });
    expect(balanceFigure('credit_card', 200_00)).toEqual({ label: 'In credit', minor: 200_00 });
    expect(balanceFigure('bank', -500_00)).toEqual({ label: 'Balance', minor: -500_00 });
  });
});

describe('credit utilisation', () => {
  it.each([
    [0, 'ok'],
    [79.99, 'ok'],
    [80, 'near'],
    [99.99, 'near'],
    [100, 'over'],
    [152, 'over'],
  ])('%s%% is %s', (percent, level) => expect(creditLevel(percent)).toBe(level));

  it('says the state in words', () => {
    const at = (percent: number, available: number, over: number) =>
      creditStatus({
        credit_utilization_percent: percent,
        available_minor: available,
        over_limit_minor: over,
      }).text;
    expect(at(12, 88_000_00, 0)).toBe('₹88,000 available');
    expect(at(85, 15_000_00, 0)).toBe('Near limit, ₹15,000 available');
    expect(at(100, 0, 0)).toBe('Limit reached');
    expect(at(152, 0, 51_814_46)).toBe('Over limit by ₹51,814');
  });
});

describe('overdraftFor', () => {
  const w = { available_minor: 1_000_00, allow_overdraft: true };
  it('is null while the wallet covers the amount', () => {
    expect(overdraftFor(w, 1_000_00)).toBeNull();
    expect(overdraftFor({ ...w, available_minor: null }, 9_999_99)).toBeNull();
  });
  it('gives the shortfall, and blocks only a no-overdraft wallet', () => {
    expect(overdraftFor(w, 1_000_01)).toEqual({ shortfallMinor: 1, blocked: false });
    expect(overdraftFor({ ...w, allow_overdraft: false }, 1_500_00)).toEqual({
      shortfallMinor: 500_00,
      blocked: true,
    });
  });
});

it('stores an amount owed on a card as a negative opening balance', () => {
  expect(openingBalanceMinor('credit_card', 2_500_00)).toBe(-2_500_00);
  expect(Object.is(openingBalanceMinor('credit_card', 0), 0)).toBe(true);
  expect(openingBalanceMinor('bank', -100_00)).toBe(-100_00);
});
