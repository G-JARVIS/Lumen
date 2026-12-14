# ADR-0020: Audit Log, Stable Gate Split, Comparable Drift Reference and One-Command Setup

- **Status**: Accepted
- **Date**: 2026-12-13
- **Amends**: ADR-0016 (how corrections are split), ADR-0019 (what drift is compared with)

## 1. An append-only audit log

The table `audit_log` existed since migration 0001, but nothing wrote to it. It now records who did what, to what, when and in which request.

| Recorded | Actor |
|---|---|
| Correction submitted, correction undone | user |
| Wallet created, archived, restored; money moved between wallets | user |
| Failed sign-in | anonymous |
| Demo data created or reset; retrain or rollback requested | operator (admin token or command line) |
| Model registered, promoted, rejected, rolled back | trainer |

- **Append-only in the database.** Migration 0014 adds a trigger that refuses every `DELETE` and `UPDATE`. The one exception is the foreign key clearing `user_id` when an account is deleted. A demo reset does not touch the log.
- **No secrets.** An entry's details come from a closed list of keys, and any other key is an error. Passwords, tokens, email addresses, amounts and transaction text are not on the list. A failed sign-in records only the reason, not the email that was typed, because people sometimes type their password there.
- **Request ID.** Every response carries `X-Request-ID`. A caller's own ID is kept if it is 8 to 64 letters, digits or hyphens; otherwise a new one is made. Background jobs have none.
- **Model decisions.** The trainer has no database access. It writes each decision to its history file, and the monitoring task copies new lines into the log under an ID derived from the line, so a line is never copied twice. The trainer asks for that task after each decision.
- **Reading.** `GET /api/v1/admin/audit` follows the access rules of Model Health: the admin token sees every account, the demo account sees its own entries and the models', and everyone else is refused. The last 50 entries are shown on the Model Health page.

**If an entry cannot be written, the action still succeeds** and the failure is logged as an error. The action is already committed at that point, and an error response would invite the user to repeat, for example, a transfer. The log is therefore a record of what happened, not proof that nothing else did. Closing that gap needs the action and its entry in one database transaction, and repositories commit separately today.

## 2. The same corrections always give the same gate decision

The gate holds out about a third of the corrections to test a candidate (ADR-0016). Transaction IDs decided which ones. A replay creates new IDs, so two replays with the same 19 corrections gave one promotion and one rejection.

The split now hashes the normalised merchant, the corrected label, the transaction text and the occurrence number of that text. Transaction IDs play no part. No threshold changed.

**Why not only merchant and label?** All corrections of one merchant would then land on the same side. With six merchants, about two would be held out, and the exact test needs five wins without a loss to reach p < 0.05, so the gate could rarely pass anything.

The 19 corrections of that case, run twice with new transaction IDs and in a different order:

| | Run 1 | Run 2 |
|---|---|---|
| Training rows / held out | 12 / 7 | 12 / 7 |
| Feedback check | p = 0.015625, passed | p = 0.015625, passed |
| Global macro-F1 change | −0.000080 | −0.000080 |
| Allowed fall | 0.000058 | 0.000058 |
| Margin | −0.000022 | −0.000022 |
| Decision | Rejected | Rejected |

The decision is now repeatable, but the margin is still tiny. A slightly different set of corrections can go the other way.

## 3. Drift is compared with household spending, not with dataset rows

The reference was the 17,694 training rows that have an amount. Bare merchant names without an amount were already left out, but 97% of the remaining rows came from the dataset generator, which spreads amounts evenly up to ₹5,000 and draws categories evenly. No household spends like that, so amount and category drifted for every account, whatever the model did.

The reference is now built from **training merchants on a simulated household timeline**: 60 households of 60 days from the same simulator the replay uses, with the text taken from the training rows (12,967 rows). What differs from a replay is the merchants.

| PSI, 60-day replay (limit 0.2) | Text length | Amount | Category | Confidence |
|---|---|---|---|---|
| Default persona, before | 0.23 | 2.39 | 1.92 | 3.12 |
| **Default persona, after** | **0.13** | **0.07** | **1.04** | **2.47** |
| `salaried` persona, before | 0.19 | 1.35 | 1.92 | 3.02 |
| `salaried` persona, after | 0.08 | 0.20 | 0.96 | 2.33 |
| Control: same replay, training merchants, after | 0.04 | 0.07 | 0.17 | 0.03 |

**"Drifting" still holds, for category and confidence.** The control shows that the check stays quiet when the merchants are known.

**What an alert means in this demo:** the replay uses only merchants that the model never saw, so it is less sure and predicts other categories than usual. It is not proof that the model got worse, and nothing is retrained because of it.

## 4. One command builds the model on a fresh clone

The model file, the training data and the evaluation files are not in Git. `python -m ml.registry.setup` in the `trainer` service downloads the public datasets, builds the training data, trains the categoriser with the settings of the served model, registers it in MLflow, and writes the manifest, the evaluation file and the replay rows. It skips what exists and never replaces a model.

One of the three datasets needs an accepted licence and a Hugging Face token (`HF_TOKEN`). Without it the command says so and trains on the rest. The split goes by row position, so leaving out a dataset would move some rows of the committed test set into training; the command removes those rows first. The scores then differ from the published ones.

## Consequences

- A reader can check every promotion, rejection and reset on the Model Health page.
- The trainer image grows by the Hugging Face client libraries.
- `.env.example` turns demo mode on for local development. Compose still leaves it off when the setting is missing.
- Evaluation files written before this change hold the old reference. Refresh them with `python -m ml.registry.lifecycle export-evaluations`.
