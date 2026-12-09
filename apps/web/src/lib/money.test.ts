import { describe, expect, it } from 'vitest';

import { MINUS, formatMoney, formatMoneyCompact, groupIndian, parseMoney } from './money';

const rupees = (r: number) => r * 100;

describe('groupIndian', () => {
  it.each([
    [0, '0'],
    [999, '999'],
    [1000, '1,000'],
    [99999, '99,999'],
    [100000, '1,00,000'],
    [1234567, '12,34,567'],
    [10000000, '1,00,00,000'],
    [123456789012, '1,23,45,67,89,012'],
  ])('%i → %s', (n, s) => expect(groupIndian(n)).toBe(s));
});

describe('formatMoney', () => {
  it('formats whole rupees with Indian grouping', () => {
    expect(formatMoney(0)).toBe('₹0');
    expect(formatMoney(rupees(1))).toBe('₹1');
    expect(formatMoney(rupees(482350))).toBe('₹4,82,350');
    expect(formatMoney(rupees(123456789))).toBe('₹12,34,56,789');
  });

  it('shows paise only when non-zero by default, always when asked', () => {
    expect(formatMoney(150)).toBe('₹1.50');
    expect(formatMoney(5)).toBe('₹0.05');
    expect(formatMoney(rupees(1), { paise: 'always' })).toBe('₹1.00');
    expect(formatMoney(rupees(142000) + 7, { paise: 'always' })).toBe('₹1,42,000.07');
  });

  it('rounds half-up (away from zero) when paise are hidden', () => {
    expect(formatMoney(149, { paise: 'never' })).toBe('₹1');
    expect(formatMoney(150, { paise: 'never' })).toBe('₹2');
    expect(formatMoney(-150, { paise: 'never' })).toBe(`${MINUS}₹2`);
    expect(formatMoney(99, { paise: 'never' })).toBe('₹1');
    expect(formatMoney(rupees(99999) + 50, { paise: 'never' })).toBe('₹1,00,000');
  });

  it('signs negatives with U+2212 and never signs zero', () => {
    expect(formatMoney(-rupees(642))).toBe(`${MINUS}₹642`);
    expect(formatMoney(rupees(142000), { sign: 'always' })).toBe('+₹1,42,000');
    expect(formatMoney(-rupees(642), { sign: 'always' })).toBe(`${MINUS}₹642`);
    expect(formatMoney(-rupees(642), { sign: 'never' })).toBe('₹642');
    expect(formatMoney(0, { sign: 'always' })).toBe('₹0');
    expect(formatMoney(-49, { paise: 'never', sign: 'always' })).toBe('₹0'); // rounds to zero
  });

  it('can omit the symbol', () => {
    expect(formatMoney(rupees(1200), { symbol: false })).toBe('1,200');
  });

  it('rejects non-integer paise (no floats in money paths)', () => {
    expect(() => formatMoney(1.5)).toThrow(TypeError);
    expect(() => formatMoney(Number.NaN)).toThrow(TypeError);
    expect(() => formatMoney(2 ** 53)).toThrow(TypeError);
  });
});

describe('formatMoneyCompact', () => {
  it.each([
    [rupees(999), '₹999'],
    [rupees(45000), '₹45K'],
    [rupees(99940), '₹99.9K'],
    [rupees(99960), '₹1L'], // rounding carries into the next unit
    [rupees(482350), '₹4.8L'],
    [rupees(485000), '₹4.9L'], // half-up
    [rupees(9995000), '₹1Cr'],
    [rupees(12000000), '₹1.2Cr'],
    [rupees(120000000), '₹12Cr'],
    [rupees(1234567890), '₹123.5Cr'],
  ])('%i paise → %s', (minor, s) => expect(formatMoneyCompact(minor)).toBe(s));

  it('keeps the sign', () => {
    expect(formatMoneyCompact(-rupees(482350))).toBe(`${MINUS}₹4.8L`);
    expect(formatMoneyCompact(rupees(482350), { sign: 'always' })).toBe('+₹4.8L');
  });
});

describe('parseMoney', () => {
  it.each([
    ['₹4,82,350.50', 48235050],
    ['4,82,350', 48235000],
    ['1200', 120000],
    [' 1,200 ', 120000],
    ['₹ 1,200', 120000],
    ['12.5', 1250],
    ['0.05', 5],
    ['-50', -5000],
    [`${MINUS}50`, -5000],
    [`${MINUS}₹642`, -64200],
    ['+1,42,000', 14200000],
    ['1,234,567', 123456700], // western grouping is accepted too
  ])('%s → %i', (input, minor) => expect(parseMoney(input)).toBe(minor));

  it.each(['', '   ', 'abc', '1.234', '1..2', '12,34,5', '1e3', '₹', '.5', '1.', '--5'])(
    'rejects %j',
    (input) => expect(parseMoney(input)).toBeNull(),
  );

  it('round-trips formatMoney output', () => {
    for (const minor of [0, 5, 150, 64200, -64200, 48235050, 123456789012]) {
      expect(parseMoney(formatMoney(minor, { paise: 'always' }))).toBe(minor);
    }
  });
});
