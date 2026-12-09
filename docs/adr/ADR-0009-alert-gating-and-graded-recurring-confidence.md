# ADR-0009: Amount-Spike Alert Gating and Graded Recurring Confidence (Phase 8b)

- **Status**: Accepted
- **Date**: 2026-12-09
- **Amends**: ADR-0008 (anomaly and recurring detection)

## Context
Phase 8 raised amount-spike alerts against any baseline, including the `Others` catch-all
category and cold-start baselines (global prior / blended user median, `low_confidence=True`).
Recurring confidence was `0.60 * regularity + 0.40 * amount_score`, which saturated at `1.0`
for any regular, fixed-amount series, and only the exact strings `""`/`"unknown"` were rejected
as merchants.

## Decision
1. **Skip, don't de-emphasise.** `RobustZScoreDetector` never flags an amount spike when the
   category is in `AMOUNT_SPIKE_EXCLUDED_CATEGORIES` (`{"Others"}`) or the baseline is below the
   configured minimum history (`min_merchant_txns` for a merchant baseline,
   `cold_start_min_category_txns` for a category baseline). The score is returned unflagged with
   `low_confidence=True` and no ratio reason. Skipping was chosen over "flag with
   `low_confidence`" because every stored insight consumes the per-user daily alert cap.
2. The rule is shared (`amount_baseline_is_reliable`) so `IsolationForestDetector` neither cites a
   ratio against an unreliable baseline nor labels such a flag `amount_spike`.
3. `CombinedAnomalyDetector` ignores an unreliable z-score when computing severity, and marks a
   union flag `low_confidence` only if every flagging component was low-confidence (a duplicate or
   velocity flag is not weakened by short amount history).
4. **Generic merchants.** A recurring merchant is rejected when every token is a payment-rail,
   direction or filler word (`bill`, `payment`, `transfer`, `upi`, …) or numeric. Merchants that
   merely contain such words (e.g. `bescom bill payment`) are kept.
5. **Graded recurring confidence** = `0.30·regularity + 0.20·interval_stability +
   0.25·amount_stability + 0.25·occurrence_evidence`, where interval stability is
   `1 − std(gap − k·period)/tolerance`, amount stability is `1 − CV/variable_cv_max`, and
   occurrence evidence is `gaps/(gaps + 2)`. It is strictly below `1.0`.

## Consequences
- New users get no amount-spike alerts until a baseline meets the minimum history (lower
  cold-start recall, by design).
- Recurring candidates with only 3 occurrences now score ~0.85 rather than 1.0; the existing
  `0.80` suppression / price-change gate therefore admits fewer weakly-evidenced candidates.
- `ml.models.anomaly.evaluate` re-tunes `zscore_threshold` from a fixed alert budget and rewrites
  `anomaly_thresholds.yaml`; with low-confidence scores now zero, a re-tune would lower the
  threshold (observed 11.23 → 4.72). The production threshold stays at 11.23 until a deliberate
  re-tune decision is made (see PHASE_STATUS deferred items).
