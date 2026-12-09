import { Check, ChevronLeft, ChevronRight, Info, Pencil, Shuffle, Undo2 } from 'lucide-react';
import { useEffect, useRef, useState, type KeyboardEvent } from 'react';

import type { components } from '../../lib/api/schema';
import { cn } from '../../lib/cn';
import { fmtDay, merchantName } from '../../lib/format';
import { formatMoney } from '../../lib/money';
import { AnimatePresence, motion, transitions, useMotionPrefs } from '../../motion';
import { AiBadge } from '../ai/AiBadge';
import { parseFeature, showSpaces } from '../ai/band';
import { ConfidenceChip } from '../ai/ConfidenceChip';
import { EmptyState } from '../layout/states';
import { Button } from '../ui/button';
import { Select } from '../ui/input';
import { Kbd } from '../ui/overlays';
import { LoadState, Panel, Skeleton, type Loadable } from '../ui/panel';

type Item = components['schemas']['MlReviewQueueItemResponse'];
type Category = Pick<components['schemas']['CategoryResponse'], 'id' | 'name'>;

export type ReviewDecision = { kind: 'confirm' } | { kind: 'change'; categoryId: string };
export interface ReviewEntry {
  item: Item;
  decision: ReviewDecision;
}

interface ReviewStackProps extends Loadable<Item[]> {
  categories: readonly Category[];
  /** Total in the queue (the API pages it); defaults to the items loaded. */
  total?: number;
  /**
   * Y / N: the caller saves the answer. Returning a promise that rejects puts the card back
   * (optimistic with rollback).
   */
  onDecide: (entry: ReviewEntry) => void | Promise<unknown>;
  /** Z / Undo: the caller reverts the last answer; a rejected promise keeps it answered. */
  onUndo?: (entry: ReviewEntry) => void | Promise<unknown>;
  /** E: edit the item (category and explanation). */
  onEdit?: (item: Item) => void;
  /**
   * An answer undone outside the stack (toast, global Z): bump `seq` and the card comes back.
   */
  restored?: { transactionId: string; seq: number } | null;
}

const isTyping = (t: EventTarget) =>
  t instanceof HTMLSelectElement ||
  t instanceof HTMLInputElement ||
  t instanceof HTMLTextAreaElement;

function Stack({
  items,
  categories,
  total,
  onDecide,
  onUndo,
  onEdit,
  restored,
}: Omit<ReviewStackProps, keyof Loadable<Item[]>> & { items: Item[]; total: number }) {
  const [history, setHistory] = useState<ReviewEntry[]>([]);
  const [index, setIndex] = useState(0);
  const [changing, setChanging] = useState(false);
  const [choice, setChoice] = useState('');
  const [exit, setExit] = useState(1);
  const selectRef = useRef<HTMLSelectElement>(null);
  const regionRef = useRef<HTMLDivElement>(null);
  const { reduced } = useMotionPrefs();

  const decided = new Set(history.map((h) => h.item.transaction_id));
  const queue = items.filter((i) => !decided.has(i.transaction_id));
  const pos = Math.min(index, Math.max(queue.length - 1, 0));
  const cur = queue[pos];

  useEffect(() => {
    if (changing) selectRef.current?.focus();
  }, [changing]);

  // Bring a card back to the top of the stack.
  const reinstate = (txnId: string) => {
    setHistory((h) => h.filter((x) => x.item.transaction_id !== txnId));
    const rest = new Set(
      history.filter((x) => x.item.transaction_id !== txnId).map((x) => x.item.transaction_id),
    );
    const visible = items.filter((i) => !rest.has(i.transaction_id));
    setIndex(
      Math.max(
        visible.findIndex((i) => i.transaction_id === txnId),
        0,
      ),
    );
    setExit(-1);
  };
  const reinstateRef = useRef(reinstate);
  reinstateRef.current = reinstate;
  useEffect(() => {
    if (restored) reinstateRef.current(restored.transactionId);
  }, [restored]);

  const decide = (decision: ReviewDecision) => {
    if (!cur) return;
    const entry = { item: cur, decision };
    setExit(decision.kind === 'confirm' ? 1 : -1);
    setHistory((h) => [...h, entry]);
    setChanging(false);
    setChoice('');
    const saved = onDecide(entry);
    if (saved instanceof Promise)
      saved.catch(() => reinstateRef.current(entry.item.transaction_id));
    regionRef.current?.focus();
  };
  const undo = () => {
    const last = history[history.length - 1];
    if (!last) return;
    const rest = new Set(history.slice(0, -1).map((h) => h.item.transaction_id));
    const restored = items.filter((i) => !rest.has(i.transaction_id));
    setHistory((h) => h.slice(0, -1));
    setIndex(
      Math.max(
        restored.findIndex((i) => i.transaction_id === last.item.transaction_id),
        0,
      ),
    );
    setExit(-1);
    const undone = onUndo?.(last);
    if (undone instanceof Promise) undone.catch(() => setHistory((h) => [...h, last]));
  };
  const go = (d: 1 | -1) => {
    if (queue.length < 2) return;
    setExit(-d);
    setChanging(false);
    setIndex((pos + d + queue.length) % queue.length);
  };

  const onKey = (e: KeyboardEvent) => {
    if (e.key === 'Escape' && changing) {
      e.preventDefault();
      setChanging(false);
      regionRef.current?.focus();
      return;
    }
    if (isTyping(e.target) || e.metaKey || e.ctrlKey || e.altKey) return;
    const k = e.key.toLowerCase();
    const act: Record<string, () => void> = {
      y: () => decide({ kind: 'confirm' }),
      n: () => setChanging(true),
      e: () => cur && onEdit?.(cur),
      z: undo,
      arrowright: () => go(1),
      arrowleft: () => go(-1),
    };
    if (act[k]) {
      e.preventDefault();
      act[k]();
    }
  };

  // `total` is the server's count of items still to review; answered items the cache has not
  // dropped yet are still in it (and in `items`), so subtract those. Works whether or not the
  // caller removes answered items optimistically.
  const answeredStillListed = items.length - queue.length;
  const remaining = Math.max(total - answeredStillListed, queue.length);
  const transition = reduced ? { duration: 0 } : transitions.spring;

  return (
    <div
      ref={regionRef}
      tabIndex={0}
      onKeyDown={onKey}
      role="region"
      aria-label="Review stack"
      aria-keyshortcuts="Y N E Z ArrowLeft ArrowRight"
      className="-m-1 flex flex-col gap-4 rounded-sm p-1"
    >
      <div className="flex items-center justify-between gap-3">
        <p className="num text-body-sm text-ink-muted" aria-live="polite">
          {cur ? (
            <>
              <span className="font-medium text-ink">{pos + 1}</span> of {remaining} to review
            </>
          ) : (
            `${history.length} reviewed`
          )}
        </p>
        <div className="flex items-center gap-1">
          {history.length ? (
            <Button size="sm" variant="quiet" onClick={undo}>
              <Undo2 aria-hidden />
              Undo <Kbd className="ml-1 hidden sm:inline-flex">Z</Kbd>
            </Button>
          ) : null}
          <Button
            size="icon-sm"
            variant="quiet"
            aria-label="Previous"
            disabled={queue.length < 2}
            onClick={() => go(-1)}
          >
            <ChevronLeft />
          </Button>
          <Button
            size="icon-sm"
            variant="quiet"
            aria-label="Next"
            disabled={queue.length < 2}
            onClick={() => go(1)}
          >
            <ChevronRight />
          </Button>
        </div>
      </div>

      {cur ? (
        <div className="relative">
          {/* Static cards behind the top one: depth cue only. */}
          {queue.length > 2 ? (
            <div
              aria-hidden
              className="absolute inset-x-6 -bottom-3 h-full rounded-md border border-hairline bg-surface-2"
            />
          ) : null}
          {queue.length > 1 ? (
            <div
              aria-hidden
              className="absolute inset-x-3 -bottom-1.5 h-full rounded-md border border-hairline bg-surface"
            />
          ) : null}
          <AnimatePresence mode="popLayout" initial={false} custom={exit}>
            <motion.article
              key={cur.transaction_id}
              custom={exit}
              data-ai=""
              aria-label={`${merchantName(cur)}, suggested ${cur.predicted_label}`}
              initial={reduced ? { opacity: 0 } : { opacity: 0, y: 12, scale: 0.98 }}
              animate={{ opacity: 1, y: 0, x: 0, scale: 1 }}
              exit={reduced ? { opacity: 0 } : { opacity: 0, x: exit * 56 }}
              transition={transition}
              className="relative flex flex-col gap-4 rounded-md border border-hairline bg-surface p-5"
            >
              <span
                aria-hidden
                className="aurora-fill absolute inset-x-5 top-0 h-px rounded-full"
              />
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <p className="truncate text-h3 font-semibold">{merchantName(cur)}</p>
                  <p className="text-caption text-ink-muted">
                    {fmtDay(cur.occurred_at, 'EEE d MMM')}
                  </p>
                </div>
                <p className="num shrink-0 text-body font-semibold">
                  {formatMoney(-cur.amount_minor)}
                </p>
              </div>
              {cur.merchant_raw || cur.description ? (
                <p className="truncate rounded-xs bg-surface-2 px-2 py-1 font-mono text-caption text-ink-muted">
                  {cur.merchant_raw ?? cur.description}
                </p>
              ) : null}

              <div>
                <p className="text-caption text-ink-muted">Lumen suggests</p>
                <div className="mt-1 flex flex-wrap items-center gap-2">
                  <span className="text-h2 font-semibold">{cur.predicted_label}</span>
                  <AiBadge />
                  <ConfidenceChip band={cur.band} confidence={cur.confidence} />
                </div>
                {cur.explanation.length ? (
                  <p className="mt-2 flex flex-wrap items-center gap-1.5 text-caption text-ink-muted">
                    Because of
                    {cur.explanation.slice(0, 3).map((f, i) => {
                      const g = parseFeature(f);
                      return (
                        <span
                          key={`${f}-${i}`}
                          className={cn(
                            'rounded-xs border border-hairline px-1.5 py-0.5 text-ink',
                            g.kind === 'char' && 'font-mono',
                          )}
                        >
                          {g.kind === 'char' ? showSpaces(g.text) : g.text}
                        </span>
                      );
                    })}
                  </p>
                ) : null}
                {cur.is_ambiguous ? (
                  <p className="mt-2 flex items-center gap-1.5 text-caption text-info">
                    <Info className="size-3.5" aria-hidden />
                    Another category scored almost as high.
                  </p>
                ) : null}
              </div>

              {changing ? (
                <form
                  className="flex flex-wrap items-center gap-2"
                  onSubmit={(e) => {
                    e.preventDefault();
                    if (choice) decide({ kind: 'change', categoryId: choice });
                  }}
                >
                  <label className="sr-only" htmlFor="review-category">
                    Correct category
                  </label>
                  <div className="min-w-48 flex-1">
                    <Select
                      id="review-category"
                      ref={selectRef}
                      value={choice}
                      onChange={(e) => setChoice(e.target.value)}
                    >
                      <option value="" disabled>
                        Choose the right category…
                      </option>
                      {categories.map((c) => (
                        <option key={c.id} value={c.id}>
                          {c.name}
                        </option>
                      ))}
                    </Select>
                  </div>
                  <Button type="submit" variant="primary" disabled={!choice}>
                    Save
                  </Button>
                  <Button variant="ghost" onClick={() => setChanging(false)}>
                    Cancel
                  </Button>
                </form>
              ) : (
                <div className="flex flex-wrap gap-2">
                  <Button variant="primary" onClick={() => decide({ kind: 'confirm' })}>
                    <Check aria-hidden />
                    Correct{' '}
                    <Kbd className="ml-1 hidden border-on-accent/20 bg-transparent text-on-accent sm:inline-flex">
                      Y
                    </Kbd>
                  </Button>
                  <Button onClick={() => setChanging(true)}>
                    <Shuffle aria-hidden />
                    Change <Kbd className="ml-1 hidden sm:inline-flex">N</Kbd>
                  </Button>
                  {onEdit ? (
                    <Button variant="quiet" onClick={() => onEdit(cur)}>
                      <Pencil aria-hidden />
                      Edit <Kbd className="ml-1 hidden sm:inline-flex">E</Kbd>
                    </Button>
                  ) : null}
                </div>
              )}
            </motion.article>
          </AnimatePresence>
        </div>
      ) : (
        <EmptyState
          illustration="inbox"
          title="All caught up"
          body="Every suggestion has been reviewed. New ones arrive as transactions come in."
        />
      )}
    </div>
  );
}

/** Needs-review predictions, one at a time: Y confirm · N change · E edit · ←/→ move · Z undo. */
export function ReviewStack({
  categories,
  total,
  onDecide,
  onUndo,
  onEdit,
  restored,
  ...state
}: ReviewStackProps) {
  return (
    <Panel
      ai
      title="Review suggestions"
      description="Confirm or correct what the categoriser was unsure about. It learns from each answer."
    >
      <LoadState
        state={state}
        errorTitle="The review queue could not be loaded"
        skeleton={<Skeleton className="h-[260px] w-full rounded-md" />}
        isEmpty={(d) => d.length === 0}
        empty={
          <EmptyState
            illustration="inbox"
            title="Nothing to review"
            body="Lumen is confident about every recent transaction."
          />
        }
      >
        {(items) => (
          <Stack
            items={items}
            total={Math.max(total ?? items.length, items.length)}
            categories={categories}
            onDecide={onDecide}
            onUndo={onUndo}
            onEdit={onEdit}
            restored={restored}
          />
        )}
      </LoadState>
    </Panel>
  );
}
