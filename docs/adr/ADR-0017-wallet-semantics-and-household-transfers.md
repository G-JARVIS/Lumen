# ADR-0017: Wallet Semantics and Household Transfers

- **Status**: Accepted
- **Date**: 2026-12-13
- **Amends**: ADR-0003 (wallets and transfers), ADR-0004 (simulator), ADR-0014 §2 (replay)

## Context
The demo account's UPI wallet stood at −₹1,86,294, cash at −₹15,247 and the credit card at ₹639 over its limit. Per wallet, in rupees:

| Wallet | Opening | Credits | Debits | Balance |
|---|---|---|---|---|
| Bank | 85,000.00 | 3,33,188.30 | 1,50,583.67 | 2,67,604.63 |
| UPI | 12,000.00 | 0.00 | 1,98,293.55 | −1,86,293.55 |
| Cash | 3,000.00 | 0.00 | 18,246.69 | −15,246.69 |
| Credit card (limit 1,50,000) | 0.00 | 0.00 | 1,50,639.33 | −1,50,639.33 |

The ledger arithmetic and the signs were right. There were two causes:
- **No money ever moved between wallets.** The salary went to the bank and spending came out of UPI, cash and the card. The database held no transfer groups at all.
- **The `salaried` persona spends 48–67% more than it earns.**

The UI then showed a card's unused credit as a negative "available" amount, and had no state for an overdrawn wallet.

## Decision

### 1. Transfers are planned from the spending
- `ml/data/household.py` walks the simulated rows in time order and adds UPI top-ups, ATM withdrawals and a monthly card bill payment. It is a pure function with no randomness.
- Each movement is ingested as two linked rows with one `transfer_group_id`. Both rows are stored or neither is.
- In replay, a transfer is one position in the stream and has no hidden label.

**Why a separate step:** anomaly, recurring and forecast evaluations use the `student`, `salaried` and `freelancer` rows. Those rows are byte-identical to before, and a test pins their hashes.

### 2. Two household personas
- **`balanced`** is the new default for the simulator, replay and the demo seed. It saves part of its income.
- **`stretched`** overspends on purpose, to show the overdrawn state.
- Opening balances belong to the persona and apply only when a wallet is first created.

### 3. What a balance means
The rules are pure functions in `domain/wallet_rules.py`.
- **Credit card:** shows outstanding, available (never below zero), utilisation, and the amount over the limit. It is a liability.
- **Every other type below zero:** overdrawn, and also a liability.
- **Net worth** is assets minus liabilities, over wallets that are not archived.

### 4. Overdrafts warn by default
`wallets.allow_overdraft` (migration 0012) defaults to true.
- **True:** the expense and transfer forms show the shortfall and still save.
- **False:** the API answers 422 `WALLET_OVERDRAFT_BLOCKED`.
- **Never blocked:** imports and deletions, because they record what already happened, and any change that improves the balance.

### 5. Balance history is derived
`GET /wallets/balance-history` and `/wallets/{id}/balance-history` work back from the current balance through the ledger, in the user's timezone. No balance is stored.

### 6. Wallet grid
Cards share one structure with fixed row heights. The minimum column width is **264 px, not the 280 px first asked for**. At 1440 px the list is 1152 px wide, and four 280 px cards with 16 px gaps need 1168 px, which would leave the fourth card alone on its own row. With five or nine wallets the minimum is 340 px, which gives three columns and avoids the same orphan.

## Measured
**Simulator:** 1,440 runs of 90 days (40 seeds × 36 start dates).

| | `balanced` | `stretched` |
|---|---|---|
| Savings rate, mean (5th to 95th percentile) | 18.1% (9.4 to 26.5) | −20.7% (−34.6 to −8.1) |
| Runs with a bank, UPI or cash wallet below zero | 0 | UPI in 1,403 |
| Most owed on the card | ₹97,982 of ₹1,50,000 | ₹1,36,027 of ₹90,000 |

86% of the balanced runs save 10–25%. Single runs range from −9.6% to 29.9%, depending on festivals and injected anomalies.

**Real stack:** 90 days, seed 42, start → end in rupees.

| Wallet | `balanced` | `stretched` |
|---|---|---|
| Bank | 1,50,000 → 2,17,990.40 | 45,000 → 86,419.61 |
| UPI | 5,000 → 11,343.29 | 2,000 → −25,745.40 |
| Cash | 2,000 → 3,104.13 | 1,000 → 1,619.57 |
| Credit card, outstanding | 0 → 13,111.66 | 0 → 52,472.18 |
| **Net worth** | **1,57,000 → 2,19,326.16** | **48,000 → 9,821.60** |

**Layout:** before, four cards at 1440 px were 157–293 px wide and 154 or 192 px tall, on rows of 3 and 1. After, they are all 276 × 223 px on one row, with every balance at the same height. Figures for each width are in `docs/screenshots/wallets/*/layout.json`.

## Consequences
- The demo shows a plausible household by default, and each warning state has a way to be reached.
- Transaction lists and counts now include transfer rows. Income, spending, budgets and the categoriser still ignore them.
- Existing demo data keeps its old balances until the demo account is reset.
- **No lock on concurrent spends.** Two simultaneous requests can both pass the no-overdraft check and take the wallet below zero. The ledger stays correct and the wallet then shows as overdrawn. A row lock would close this; it was left out for a single-user app.
- The web app repeats the net worth sum and the overdraft check so that forms and the page header respond without a request. The API remains the authority, and the rules are tested on both sides.
