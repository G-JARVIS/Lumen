# ADR-0016: Demo Seed Safety and a Retrain Gate That Sees Feedback

- **Status**: Accepted
- **Date**: 2026-12-12
- **Amends**: ADR-0006 §5 (promotion gate), ADR-0014 §1 (seeding) and §3 (retraining)

## 1. Demo commands never delete silently

### Context
`seed-demo` looked up `DEMO_USER_EMAIL` and purged whatever account it found. On the development database that erased an existing account's 658 transactions, with no warning and no backup. The email alone also decided who "Enter demo" signed in, without a password.

### Decision
- **An explicit flag.** `users.is_demo` (migration 0010) is the only thing that makes an account a demo account. Seeding, reset, password-less sign-in, the account locks and dataset replay all check the flag, never the email. The purge query checks it again in the transaction that deletes.
- **Refusal.** If the email belongs to an unflagged account, `seed-demo`, `reset-demo` and `POST /admin/demo/reset` stop with `DEMO_ACCOUNT_NOT_FLAGGED` and change nothing, including the password. Confirming does not override this.
- **Explicit adoption.** The migration flags nobody, because it cannot know which account is disposable. `cli mark-demo` flags an existing account after showing its row counts and asking for confirmation. It deletes nothing.
- **Before any deletion**, in this order:
  1. print the rows to be removed, per table;
  2. require `--yes`, or the account's email typed at an interactive prompt (the admin endpoint requires `{"confirm": true}`, else it answers 409 with the counts);
  3. write a `pg_dump` to `backups/` (git-ignored) and read it back with `pg_restore --list`. If either fails, nothing is deleted.

  A first seed deletes nothing, so it needs neither confirmation nor backup.
- **Backup tooling.** The API image installs `postgresql-client-16` from the PostgreSQL apt repository. Debian's default client is a newer major version, and its dumps cannot be read by the `postgres:16` image's `pg_restore`.

### Measured
On a scratch clone of the development database, where `demo@example.com` is unflagged and owns 2,374 rows:

| Command | Result |
|---|---|
| `seed-demo`, `reset-demo --yes` | Refused, exit 1 |
| `mark-demo`, no terminal and no `--yes` | Counts shown, refused, exit 1 |
| `mark-demo --yes` | Flagged; 0 rows deleted |
| `reset-demo`, no `--yes` | Counts shown, refused, exit 1 |
| `reset-demo --yes`, unwritable backup folder | `BACKUP_FAILED`, 0 rows deleted |
| `reset-demo --yes` | 3.4 MB backup, 2,374 rows deleted (the announced counts), reseeded, 3.4 s |

Restoring that backup into an empty database gave the original counts (31 users, 13,422 transactions, 48 corrections). The other accounts' 12,974 transactions were untouched by the reset.

### Consequences
- A backup contains every account's data, so `backups/` needs the same care as the database. Old files are not removed automatically.
- Deployments that already have a demo account must run `mark-demo` once. Until then "Enter demo" answers 404 `DEMO_ACCOUNT_NOT_FLAGGED`.
- `POST /admin/demo/reset` now needs a request body.

## 2. A retrain gate that can learn from feedback

### Context
The gate of ADR-0006 scored only the global validation set, which contains none of the merchants users correct. Such corrections could not produce a measurable gain, so it could never promote them (ADR-0014, known limitation).

### What a global retrain is for
In single-tenant mode, a **per-user override already fixes a corrected merchant immediately**, for every later transaction with the same normalised merchant name. No retrain is needed for that. The value of a global retrain is **generalisation to similar merchants** that no override matches, such as other spellings or branches.

### Decision
- **Split.** Merchants still qualify by the K-count rule (ADR-0014 §3). Each qualifying merchant's corrected transactions are divided by a SHA-256 hash of merchant, label, transaction text and the occurrence number of that text (until ADR-0020: of merchant and transaction id, which made the split differ between replays): about a third are held out as "feedback validation" and the rest train the candidate. A merchant with two or more corrected transactions always has at least one on each side. The split does not depend on row order.
- **Identical texts count once.** The model gives identical texts identical predictions, so repeats are not independent evidence. The report also says how many held-out texts appear in the training part too.
- **Too little feedback.** Fewer than `RETRAIN_MIN_MERCHANTS` (default 5) qualifying merchants: rejected as "insufficient feedback", with nothing trained. Five is the smallest number of independent examples at which the test below can pass (0.5⁵ = 0.031).
- **Two checks, both required:**
  1. **Feedback validation.** The candidate must be right where production is wrong significantly more often than the reverse: one-sided exact binomial (McNemar) test on the discordant examples, p < 0.05.
  2. **Global validation.** Macro-F1 may not fall by more than one paired-bootstrap standard error, and no class may lose more than 3 points of F1.
- **Constants were fixed before the first run.** They were committed (641262c) before the gate saw real feedback, and were not changed afterwards.

### Measured: the real run
43 corrections in the demo account, 21 of them from 6 qualifying merchants (12 training rows, 9 held out). MLflow run `36a7ff4c…`, candidate version 3, 62.5 s.

| Check | Production | Candidate | Test | Result |
|---|---|---|---|---|
| Feedback validation accuracy (6 distinct texts) | 0.0 | 1.0 | 6 : 0 discordant, p = 0.0156 | Passed |
| Global validation macro-F1 | 0.995488 | 0.995350 | Δ −0.000139, allowance 0.000101 | **Failed** |
| Largest class drop | | | −0.0013, limit −0.03 | Passed |

**Decision: rejected**, "global validation macro-F1 fell by more than bootstrap noise". Production stays on version 1.

How to read this:
- **The global failure is two rows.** The models disagree on 2 of 12,026 validation rows, and the candidate is wrong on both. When models differ this little the bootstrap error is tiny as well, so the one-standard-error rule is strict.
- **The feedback pass is weaker than its p-value.** All 6 held-out texts also appear in the training part, because the demo's repeated transactions have identical texts. It shows the candidate learned those strings, not that it generalises. The 6 merchant names are also misspellings of only 2 brands, so the examples are not fully independent.

**Does it generalise?** Measured separately on the replay pool's hidden labels. This is for the record only and is not part of the gate:

| Held-out texts, distinct | Production correct | Candidate correct |
|---|---|---|
| Licious, spellings that were never corrected (49) | 4 | 39 |
| Saravana Bhavan, spellings that were never corrected (49) | 0 | 17 |
| Other unseen merchants (1,520) | 688 | 680 |

So 12 training rows did generalise to similar names, at a small cost on unrelated ones.

### Measured: the promote path (FIXTURE)
`python -m ml.registry.gate_fixture` runs the same code on **made-up data** in a temporary registry: five fictional merchants that a deliberately weak "production" model mislabels. It demonstrates the mechanism and says nothing about the real model.

| Fixture run | Feedback validation | p | Global Δ macro-F1 | Decision |
|---|---|---|---|---|
| Corrections that can be learned | 0/8 → 8/8 | 0.0039 | +0.333 | **Promoted**, production 1 → 2 |
| Same corrections again | 8/8 → 8/8 | 1.0 | 0.0 | Rejected: no significant improvement |
| Four merchants only | not trained | none | none | Rejected: insufficient feedback |

A rollback then returned production to version 1. The real manifest and history were byte-identical before and after.

### Known limitations
- The exact test assumes independent examples. Misspellings of one brand count as separate merchants, which makes p-values optimistic.
- Retrying a retrain as corrections accumulate repeats the test without correcting for multiple attempts.
- The candidate is calibrated on the global validation set that also scores it. This was already so, and applies to both models.
- Whether one standard error is the right global allowance is open. It was kept, because changing it after seeing this result would be tuning the gate to the outcome.
