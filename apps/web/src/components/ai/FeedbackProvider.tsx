/**
 * The one place category answers are given and undone, so every surface (Review Stack, transaction
 * rows, the Why drawer) behaves the same:
 * - each answer shows a toast with "Undo (Z)"; the toast region is a polite live region, so the
 *   result and any failure are announced to screen readers;
 * - Z (outside text fields, with no modifier) undoes the latest answer whose toast is still up;
 *   surfaces that handle Z themselves call preventDefault and this listener stands aside;
 * - an answer undone from here tells its source (`onUndone`) so it can restore its own UI.
 */
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  type ReactNode,
} from 'react';
import { toast } from 'sonner';

import {
  useCategoryFeedback,
  useUndoFeedback,
  type FeedbackResult,
} from '../../lib/queries/feedback';
import { errorMessage } from '../layout/states';

export interface Decision {
  transactionId: string;
  predictionId?: string | null;
  categoryId: string;
  /** For messages: what was categorised and the category applied. */
  merchant: string;
  categoryName: string;
  /** Called when this answer is undone from the toast or the global Z key. */
  onUndone?: () => void;
}

interface Entry {
  feedbackId: string;
  decision: Decision;
  /** The toast is gone: Z no longer reaches this answer. */
  expired: boolean;
}

export interface FeedbackActions {
  decide: (d: Decision) => Promise<FeedbackResult>;
  /** Undo the latest answer this session gave for a transaction (e.g. the Review Stack's Z). */
  undoTransaction: (transactionId: string) => Promise<void>;
}

const FeedbackContext = createContext<FeedbackActions | null>(null);

const isTyping = (t: EventTarget | null) =>
  t instanceof HTMLInputElement ||
  t instanceof HTMLTextAreaElement ||
  t instanceof HTMLSelectElement ||
  (t instanceof HTMLElement && t.isContentEditable);

export const TOAST_MS = 8000;

export function FeedbackProvider({ children }: { children: ReactNode }) {
  const { submit } = useCategoryFeedback();
  const { undo: undoRequest } = useUndoFeedback();
  const entries = useRef<Entry[]>([]);
  const pending = useRef(new Map<string, Promise<FeedbackResult>>());

  const runUndo = useCallback(
    async (entry: Entry, source: 'stack' | 'toast' | 'key') => {
      const { decision: d } = entry;
      entries.current = entries.current.filter((e) => e !== entry);
      toast.dismiss(entry.feedbackId);
      try {
        const res = await undoRequest(entry.feedbackId);
        if (source !== 'stack') d.onUndone?.();
        toast(
          `Undone: ${d.merchant} ${res.needs_review ? 'is back in review' : 'has its earlier category again'}`,
          { id: `undo-${entry.feedbackId}`, duration: 4000 },
        );
      } catch (e) {
        entries.current = [...entries.current, entry];
        toast.error(`Could not undo ${d.merchant}: ${errorMessage(e)}`);
        throw e;
      }
    },
    [undoRequest],
  );

  const decide = useCallback(
    async (d: Decision) => {
      const p = submit({
        transactionId: d.transactionId,
        predictionId: d.predictionId,
        categoryId: d.categoryId,
      });
      pending.current.set(d.transactionId, p);
      try {
        const res = await p;
        const existing = entries.current.find((e) => e.feedbackId === res.feedback_id);
        const entry: Entry = existing ?? {
          feedbackId: res.feedback_id,
          decision: d,
          expired: false,
        };
        if (!existing) entries.current = [...entries.current, entry];
        entry.expired = false;
        toast.success(`${d.merchant}: ${d.categoryName}`, {
          id: res.feedback_id,
          description: 'Lumen will use this for similar transactions.',
          duration: TOAST_MS,
          action: {
            label: 'Undo (Z)',
            onClick: () => void runUndo(entry, 'toast').catch(() => {}),
          },
          onDismiss: () => (entry.expired = true),
          onAutoClose: () => (entry.expired = true),
        });
        return res;
      } catch (e) {
        toast.error(`Could not save the category for ${d.merchant}: ${errorMessage(e)}`);
        throw e;
      } finally {
        if (pending.current.get(d.transactionId) === p) pending.current.delete(d.transactionId);
      }
    },
    [submit, runUndo],
  );

  const undoTransaction = useCallback(
    async (transactionId: string) => {
      // An undo pressed before the answer's request returned waits for it.
      const inflight = pending.current.get(transactionId);
      if (inflight) await inflight.catch(() => undefined);
      const entry = [...entries.current]
        .reverse()
        .find((e) => e.decision.transactionId === transactionId);
      if (entry) await runUndo(entry, 'stack');
    },
    [runUndo],
  );

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.defaultPrevented || e.metaKey || e.ctrlKey || e.altKey || e.key.toLowerCase() !== 'z')
        return;
      if (isTyping(e.target)) return;
      const last = [...entries.current].reverse().find((x) => !x.expired);
      if (!last) return;
      e.preventDefault();
      void runUndo(last, 'key').catch(() => {});
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [runUndo]);

  const value = useMemo(() => ({ decide, undoTransaction }), [decide, undoTransaction]);
  return <FeedbackContext.Provider value={value}>{children}</FeedbackContext.Provider>;
}

export function useFeedbackActions(): FeedbackActions {
  const ctx = useContext(FeedbackContext);
  if (!ctx)
    throw new Error('useFeedbackActions needs <FeedbackProvider> (mounted by the app shell)');
  return ctx;
}
