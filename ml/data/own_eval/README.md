# Personal Transaction Evaluation Kit (`own_eval`)

Use this folder to evaluate the trained Phase 5 Categorizer (`model_a_final.joblib`) on **100–200 hand-labelled rows** of your own real transactions.

## Steps
1. Copy `template.csv` to `my_transactions.csv` (gitignored / local only — do not commit personal bank data).
2. Fill in `raw_description`, `amount` (in minor units / paise, or integer INR), and `my_label` using the 14 Lumen categories:
   - `Bills & Utilities`, `Education`, `Entertainment`, `Food & Dining`, `Groceries`, `Health`, `Income`, `Investments`, `Others`, `Rent`, `Shopping`, `Transfers`, `Transport`, `Travel`
3. Run the evaluation script once:
   ```powershell
   ml\.venv\Scripts\python.exe -m ml.models.categorizer.eval_own --csv ml/data/own_eval/my_transactions.csv
   ```

## Optional `note` Column & Evaluation Discipline
- You may include an optional `note` column (set `note=ambiguous` for genuinely multi-category merchants like `Amazon` or `Flipkart`) to see separate accuracy/Macro-F1 metrics for ambiguous vs. non-ambiguous rows.
- **IMPORTANT**: Evaluate on `my_transactions.csv` **once** and **never use these rows for tuning, threshold selection, or retraining**.
