# ADR-0013: Phase 9b — Direction-Aware Categorisation, Async Imports, Auth Limits, Demo Personas

- **Status**: Accepted
- **Date**: 2026-12-10
- **Amends**: ADR-0005 (categorizer selection), ADR-0006 (ML integration), ADR-0004 (ingestion)

## 1. Direction-aware categorisation

### Context
The Phase 9 smoke run showed salary credits labelled *Bills & Utilities* and *Transfers*, so the Money River listed an expense category as an income source.

The categoriser reads only the narration. It cannot see whether money came in or went out, and none of its training, validation or test datasets record a direction.

### Decision
- **Restrict labels by direction at inference.** The API passes each transaction's direction (income means credit, expense means debit).
  - Credits may be `Income`, `Transfers`, `Investments` or `Others`.
  - Debits may be anything except `Income`.
- **Renormalise.** Calibrated probabilities are cut to the allowed set and rescaled. If the model put no mass on any allowed label, the result is a low-confidence `Others`.
- **Rules layer.**
  - Credit-only rules map salary/payroll/stipend and interest/dividend narrations to `Income`.
  - A merchant rule whose label the direction rules out counts as unmatched.
- **Review policy** (thresholds v3.1). A *direction conflict* (the unrestricted top label was ruled out) is never auto-applied.
- The model artifact is unchanged. `predict()` without a direction behaves exactly as before, and a test pins this.

### Measured
Source: `ml/reports/categorizer_direction_eval.md`.

| Set | Credits labelled as spending | Macro-F1 | ECE |
|---|---|---|---|
| Persona stream (true direction, 11,666 rows), before | 27/150 | 0.5239 | 0.1854 |
| Persona stream, after | **0/150** | 0.5644 | 0.1765 |

- Persona stream review policy: auto-apply share unchanged at 91.0%, precision 0.8121 → 0.8212.
- On the frozen test and validation sets no row gets worse, and 10–25 rows per set get better. Validation ECE goes from 0.0016 to 0.0017–0.0023.
  - These "after" numbers take direction from the gold label, which makes them an upper bound.
- **Live stack**, fresh user, 90-day import: the Money River's only income source is `Income`.

### Rejected
A refund/cashback → `Others` credit rule. The training data labels refunds and cashback `Income`, so the rule made 73 frozen-test rows wrong.

### Consequences
- **Known limitation of a text-only model.** Direction is applied, not learned. It should become a training feature at the next retrain, which needs datasets that record it. The refund convention should be revisited then too.
- `POST /ml/categorize` accepts an optional `type` (income/expense) for live suggestions.
