import { useMemo, useState } from 'react';
import { toast } from 'sonner';

import { merchantName } from '../../lib/format';
import type { Category, Transaction } from '../../lib/queries';
import { useFeedbackActions } from './FeedbackProvider';
import { WhyDrawer } from './WhyDrawer';

/**
 * Category answers from transaction rows: ✓ accepts the model's label (or applies a suggestion),
 * ✎ opens the Why drawer on the picker, "Why?" opens it on the explanation. All answers go
 * through FeedbackProvider (optimistic, undo toast, Z).
 */
export function useRowFeedback(categories: readonly Category[] | undefined) {
  const { decide } = useFeedbackActions();
  const [open, setOpen] = useState<{ txn: Transaction; correcting: boolean } | null>(null);
  const byName = useMemo(
    () => new Map((categories ?? []).map((c) => [c.name.trim().toLowerCase(), c])),
    [categories],
  );
  const byId = useMemo(() => new Map((categories ?? []).map((c) => [c.id, c])), [categories]);

  const apply = (txn: Transaction, categoryId: string) => {
    const c = byId.get(categoryId);
    if (!c) return;
    void decide({
      transactionId: txn.id,
      predictionId: txn.prediction?.prediction_id ?? null,
      categoryId: c.id,
      merchant: merchantName(txn),
      categoryName: c.name,
    }).catch(() => {}); // the provider already reported it; the cache rolled back
  };

  const accept = (txn: Transaction) => {
    const label = txn.prediction?.predicted_label;
    if (!label) return;
    const c = byName.get(label.trim().toLowerCase());
    if (!c) {
      toast.error(`“${label}” is not one of your categories. Choose one instead.`);
      setOpen({ txn, correcting: true });
      return;
    }
    apply(txn, c.id);
  };

  const rowProps = (txn: Transaction) =>
    txn.type === 'transfer' || !txn.prediction
      ? {}
      : {
          onWhy: () => setOpen({ txn, correcting: false }),
          onAccept: () => accept(txn),
          onChangeCategory: () => setOpen({ txn, correcting: true }),
        };

  const drawer =
    open && open.txn.prediction ? (
      <WhyDrawer
        key={`${open.txn.id}-${open.correcting}`}
        open
        onOpenChange={(o) => (o ? undefined : setOpen(null))}
        prediction={open.txn.prediction}
        subject={{ merchant: merchantName(open.txn), amount_minor: open.txn.amount_minor }}
        categories={[...(categories ?? [])].sort((a, b) => a.name.localeCompare(b.name))}
        startCorrecting={open.correcting}
        onConfirm={() => {
          accept(open.txn);
          setOpen(null);
        }}
        onCorrect={(id) => {
          apply(open.txn, id);
          setOpen(null);
        }}
      />
    ) : null;

  return { rowProps, drawer };
}
