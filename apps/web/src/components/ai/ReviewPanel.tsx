import { useMemo, useState } from 'react';

import { merchantName } from '../../lib/format';
import { useCategories, useReviewQueue, type ReviewItem } from '../../lib/queries';
import { fromQuery } from '../ui/panel';
import { ReviewStack, type ReviewEntry } from '../widgets/ReviewStack';
import { useFeedbackActions } from './FeedbackProvider';
import { WhyDrawer } from './WhyDrawer';

/**
 * The Review Stack on live data: GET /ml/review-queue, answers through FeedbackProvider
 * (POST /ml/feedback, optimistic with rollback; Z or the toast undoes via /ml/feedback/{id}/undo).
 * Y confirm · N change · E edit (Why drawer) · ←/→ move · Z undo.
 */
export function ReviewPanel({ limit = 20 }: { limit?: number }) {
  const queue = useReviewQueue(limit);
  const categories = useCategories();
  const { decide, undoTransaction } = useFeedbackActions();
  const [restored, setRestored] = useState<{ transactionId: string; seq: number } | null>(null);
  const [editing, setEditing] = useState<ReviewItem | null>(null);

  const sorted = useMemo(
    () => [...(categories.data ?? [])].sort((a, b) => a.name.localeCompare(b.name)),
    [categories.data],
  );
  const byName = useMemo(
    () => new Map(sorted.map((c) => [c.name.trim().toLowerCase(), c])),
    [sorted],
  );
  const byId = useMemo(() => new Map(sorted.map((c) => [c.id, c])), [sorted]);

  const answer = (item: ReviewItem, categoryId: string) => {
    const c = byId.get(categoryId);
    if (!c) return Promise.reject(new Error('Unknown category'));
    return decide({
      transactionId: item.transaction_id,
      predictionId: item.prediction_id,
      categoryId: c.id,
      merchant: merchantName(item),
      categoryName: c.name,
      onUndone: () =>
        setRestored((r) => ({ transactionId: item.transaction_id, seq: (r?.seq ?? 0) + 1 })),
    });
  };

  const onDecide = ({ item, decision }: ReviewEntry) => {
    if (decision.kind === 'change') return answer(item, decision.categoryId);
    const c = byName.get(item.predicted_label.trim().toLowerCase());
    if (!c) {
      setEditing(item); // the label is not one of the user's categories: pick one instead
      return Promise.reject(new Error('Label is not a category'));
    }
    return answer(item, c.id);
  };

  return (
    <>
      <ReviewStack
        {...fromQuery(queue)}
        data={queue.data?.items}
        total={queue.data?.total}
        categories={sorted}
        onDecide={onDecide}
        onUndo={(entry) => undoTransaction(entry.item.transaction_id)}
        onEdit={setEditing}
        restored={restored}
      />
      {editing ? (
        <WhyDrawer
          key={editing.transaction_id}
          open
          onOpenChange={(o) => (o ? undefined : setEditing(null))}
          prediction={editing}
          subject={{ merchant: merchantName(editing), amount_minor: editing.amount_minor }}
          categories={sorted}
          onConfirm={() => {
            const c = byName.get(editing.predicted_label.trim().toLowerCase());
            if (c) void answer(editing, c.id).catch(() => {});
            setEditing(null);
          }}
          onCorrect={(id) => {
            void answer(editing, id).catch(() => {});
            setEditing(null);
          }}
        />
      ) : null}
    </>
  );
}
