# ADR-0006: ML Categorization Integration, Event Pipeline & Active Learning

- **Status**: Accepted
- **Date**: 2026-12-06
- **Phase**: Phase 6 — ML Integration into `apps/api`

## Context
With Model A (`TF-IDF + LinearSVC`, isotonic-calibrated + deterministic rules) selected in ADR-0005, we needed to integrate transaction categorization into `apps/api` with:
- Policy thresholds driven by `ml/config/categorizer_thresholds.yaml` (no hardcoded thresholds in Python).
- Ambiguous and unseen merchant review triggers (without Model B, per ADR-0005 v3 `require_ab_agreement: false`).
- Asynchronous processing on `TransactionCreated` via Celery/Redis plus a synchronous live-suggestion endpoint (`POST /api/v1/ml/categorize`).
- Idempotent event handling, manual-category preservation, and description-edit re-prediction.
- User feedback loop (`POST /api/v1/ml/feedback`) with per-user overrides, a `user_seen_merchants` table, and an uncertainty-ranked active learning queue (`GET /api/v1/ml/review-queue`).
- Gated retraining (`ml/models/categorizer/retrain.py` + Celery task) that uses consensus-validated feedback and promotes strictly on validation-set statistical criteria.

## Decisions
1. **Dependency Inversion & Graceful Fallback in `MlService`**:
   - `MlService` depends on the `Categorizer` protocol (`ml/models/categorizer/interface.py`) and repository protocols (`MlRepository`, `TransactionRepository`, `CategoryRepository`).
   - At startup (both API lifespan and Celery `worker_ready`), `warmup_categorizer_from_registry` loads the active model from `model_versions` (or configured artifact path) and degrades gracefully to `RulesCategorizer` if loading fails.
2. **Policy & Review Triggers from YAML**:
   - `load_categorizer_thresholds()` reads `ml/config/categorizer_thresholds.yaml` (`auto_confidence_min: 0.92`, `auto_margin_min: 0.70`, `unseen_score_max: 0.50`, `require_ab_agreement: false`, `block_ambiguous_auto: true`, `suggest_floor: 0.55`).
   - Ambiguous merchants (`ml/config/mapping.yaml`) and unseen merchants (`unseen_score > unseen_score_max`) trigger `needs_review = True`.
3. **Per-User Overrides & Seen Merchants**:
   - Corrections via `POST /api/v1/ml/feedback` record `ml_feedback`, update the transaction's `category_id` and `needs_review = False`, upsert `user_merchant_overrides` (scoped by `user_id`), and upsert `user_seen_merchants` so the merchant is no longer flagged as unseen on subsequent transactions.
   - An override fixes a corrected merchant at once, for later transactions with the same normalised name. It does not need a retrain and does not help similar names (other spellings or branches); that generalisation is what the global retrain in decision 5 can add (measured in [ADR-0016](ADR-0016-demo-seed-safety-and-feedback-gate.md) §2).
4. **Event Pipeline, Idempotency & Manual Preservation**:
   - `TransactionCreated` events (from `TransactionService` and `IngestionService`) are subscribed to `MlService.handle_transaction_created`, dispatching `lumen.ml.categorize_transaction` via Celery/Redis when `ml_celery_enabled=True` (with inline async fallback).
   - `categorize_transaction(..., force=False)` is idempotent: re-delivering the same `TransactionCreated` event returns the existing prediction without inserting a duplicate `ml_predictions` row.
   - Manually categorized transactions (`txn.category_id is not None`) are never overwritten by ML.
   - `TransactionUpdated` with `description_changed=True` triggers `categorize_transaction(..., force=True)` to record a fresh prediction while still preserving any manual `category_id`.
   - Every prediction is logged as structured JSON (`lumen_api.ml.predictions`) with `model_version` and `band`.
5. **Validation-Gated Retraining & Consensus Feedback**:
   - **Consensus filtering** (*superseded by [ADR-0014](ADR-0014-single-tenant-demo-replay-and-model-lifecycle.md) §3: a merchant now qualifies after K corrections to one label, whoever made them*): Global retraining only includes feedback where at least `N` distinct users (default `N=3`, configurable via `--min-distinct-users`) corrected the same `(merchant_norm, user_label)`. Per-user overrides remain strictly per-user in `user_merchant_overrides`.
   - **Validation-set promotion gate** (*superseded by [ADR-0016](ADR-0016-demo-seed-safety-and-feedback-gate.md) §2: promotion now needs a significant gain on held-out corrections and no regression on this validation set*): Candidate models are evaluated against the current active model on `ml/data/processed/val_rebalanced.parquet`. Promotion requires BOTH:
     1. `delta_macro_f1 > bootstrap_1se` (paired bootstrap 1-SE of `macro_f1(candidate) - macro_f1(current)`, `n_bootstrap=200`), AND
     2. `min_class_delta >= -0.03` (no individual category drops by more than 3 percentage points).
   - **Sealed Final Test**: `ml/data/frozen/final_test.parquet` (created in Phase 5 with `seed=20261206`, SHA-256 `e69b521ccba97aa6e7429847a2ccbe8974c3bce7d4e5a5d49983ae92b0fed351`) is used solely for final reporting, never for promotion gating.

## Consequences
- `apps/api` and the Celery `worker` share the same codebase and model artifact mount (`./ml:/app/ml`), guaranteeing identical `model_version` at startup.
- Multi-tenant isolation is enforced on all `ml_predictions`, `ml_feedback`, `user_merchant_overrides`, `user_seen_merchants`, and review-queue queries via mandatory `user_id` scoping.
