import { zodResolver } from '@hookform/resolvers/zod';
import { ArrowRight, CircleCheck, Link2 } from 'lucide-react';
import { useEffect, useRef, useState } from 'react';
import { useForm } from 'react-hook-form';
import { z } from 'zod';

import { occurredAtFor, todayLocal } from '../../lib/dates';
import { formatMoney, parseMoney } from '../../lib/money';
import {
  useTransfer,
  useTransferPreview,
  type TransferResult,
  type Wallet,
} from '../../lib/queries';
import { useDebounced } from '../../lib/useDebounced';
import { balanceFigure, byTypeThenName } from '../../lib/wallets';
import { errorMessage } from '../layout/states';
import { Button } from '../ui/button';
import { Field } from '../ui/field';
import { Input, Select } from '../ui/input';
import { Modal } from '../ui/sheet';
import { TransactionRow } from '../widgets/TransactionRow';
import { OverdraftNotice } from './OverdraftNotice';

const SAME_WALLET = 'Choose a different wallet from the one you are moving money out of';

export const transferSchema = z
  .object({
    from: z.string().min(1, 'Choose the wallet to move money from'),
    to: z.string().min(1, 'Choose the wallet to move money to'),
    amount: z.string().refine((v) => (parseMoney(v) ?? 0) > 0, {
      message: 'Enter an amount above ₹0, like 5,000',
    }),
    date: z
      .string()
      .regex(/^\d{4}-\d{2}-\d{2}$/, 'Choose a date')
      .refine((v) => v <= todayLocal(), 'The date cannot be in the future'),
    note: z.string().max(2000),
  })
  .refine((v) => !v.from || v.from !== v.to, { path: ['to'], message: SAME_WALLET });
type Values = z.infer<typeof transferSchema>;

/** "HDFC Savings · ₹1,50,000 available": what can be moved, in whole rupees. */
const optionLabel = (w: Wallet) =>
  w.available_minor === null
    ? w.name
    : `${w.name} · ${formatMoney(w.available_minor, { paise: 'never' })} available`;

function BalanceChange({
  wallet,
  before,
  after,
}: {
  wallet: Wallet;
  before: number;
  after: number;
}) {
  const from = balanceFigure(wallet.type, before);
  const to = balanceFigure(wallet.type, after);
  // A card's two figures can mean different things (owed, then in credit), so each says which.
  const words = (f: typeof from) =>
    wallet.type === 'credit_card' ? (
      <span className="text-caption text-ink-muted">
        {f.label === 'Outstanding' ? 'owed' : 'in credit'}
      </span>
    ) : null;
  return (
    <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-0.5 py-2">
      <dt className="min-w-0 truncate text-ink-muted">{wallet.name}</dt>
      <dd className="num flex items-center gap-1.5 text-ink">
        <span className="sr-only">From </span>
        <span className="text-ink-muted">{formatMoney(from.minor)}</span>
        {words(from)}
        <ArrowRight className="size-3.5 text-ink-muted" aria-hidden />
        <span className="sr-only"> to </span>
        <span className="font-medium">{formatMoney(to.minor)}</span>
        {words(to)}
      </dd>
    </div>
  );
}

function TransferForm({
  wallets,
  fromId,
  onDone,
  onCancel,
}: {
  wallets: Wallet[];
  fromId?: string;
  onDone: (r: TransferResult) => void;
  onCancel: () => void;
}) {
  const transfer = useTransfer();
  const first = wallets.find((w) => w.id === fromId) ?? wallets[0];
  const { register, handleSubmit, watch, formState, setError } = useForm<Values>({
    resolver: zodResolver(transferSchema),
    defaultValues: { from: first?.id ?? '', to: '', amount: '', date: todayLocal(), note: '' },
  });
  const { errors } = formState;
  const v = watch();
  const same = v.from !== '' && v.from === v.to;
  const amountMinor = useDebounced(parseMoney(v.amount) ?? 0, 250);
  const ready = v.from !== '' && v.to !== '' && !same && amountMinor > 0;
  const preview = useTransferPreview(ready ? { fromId: v.from, toId: v.to, amountMinor } : null);
  const p = ready ? preview.data : undefined;
  const from = wallets.find((w) => w.id === v.from);
  const to = wallets.find((w) => w.id === v.to);

  const onSubmit = handleSubmit(async (values) => {
    try {
      onDone(
        await transfer.mutateAsync({
          fromId: values.from,
          body: {
            to_wallet_id: values.to,
            amount_minor: parseMoney(values.amount)!,
            occurred_at: occurredAtFor(values.date),
            description: values.note.trim() || null,
          },
        }),
      );
    } catch (e) {
      setError('root', { message: errorMessage(e) });
    }
  });

  return (
    <form onSubmit={onSubmit} noValidate className="flex flex-col gap-4">
      <Field label="From" error={errors.from?.message}>
        <Select {...register('from')}>
          {wallets.map((w) => (
            <option key={w.id} value={w.id}>
              {optionLabel(w)}
            </option>
          ))}
        </Select>
      </Field>
      <Field label="To" error={same ? SAME_WALLET : errors.to?.message}>
        <Select {...register('to')}>
          <option value="">Choose a wallet</option>
          {wallets.map((w) => (
            <option key={w.id} value={w.id}>
              {w.name}
            </option>
          ))}
        </Select>
      </Field>
      <div className="grid grid-cols-1 items-start gap-4 sm:grid-cols-2">
        <Field label="Amount (₹)" error={errors.amount?.message}>
          <Input
            {...register('amount')}
            inputMode="decimal"
            autoComplete="off"
            placeholder="5,000"
            className="num"
          />
        </Field>
        <Field label="Date" error={errors.date?.message}>
          <Input {...register('date')} type="date" max={todayLocal()} />
        </Field>
      </div>
      <Field label="Note" hint="Optional" error={errors.note?.message}>
        <Input {...register('note')} autoComplete="off" placeholder="e.g. UPI top-up" />
      </Field>

      <section
        aria-label="Balances after this transfer"
        aria-live="polite"
        aria-busy={ready && preview.isFetching}
        className="rounded-sm border border-hairline bg-surface-2 px-3 py-1 text-body-sm"
      >
        {p && from && to ? (
          <dl className="divide-y divide-hairline">
            <BalanceChange
              wallet={from}
              before={p.from_balance_before_minor}
              after={p.from_balance_after_minor}
            />
            <BalanceChange
              wallet={to}
              before={p.to_balance_before_minor}
              after={p.to_balance_after_minor}
            />
          </dl>
        ) : (
          <p className="py-2 text-ink-muted">
            {ready && preview.error
              ? errorMessage(preview.error)
              : ready
                ? 'Working out the new balances…'
                : 'Choose both wallets and an amount to see the new balances.'}
          </p>
        )}
      </section>
      {p && from && p.shortfall_minor > 0 ? (
        <OverdraftNotice
          wallet={from}
          overdraft={{ shortfallMinor: p.shortfall_minor, blocked: p.blocked }}
        />
      ) : null}
      {errors.root?.message ? (
        <p role="alert" className="rounded-sm bg-expense-soft px-3 py-2 text-body-sm text-expense">
          {errors.root.message}
        </p>
      ) : null}
      <div className="flex justify-end gap-2">
        <Button variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
        <Button
          type="submit"
          variant="primary"
          loading={formState.isSubmitting}
          disabled={p?.blocked}
        >
          Transfer
        </Button>
      </div>
    </form>
  );
}

function Result({
  result: r,
  names,
  onAgain,
  onClose,
}: {
  result: TransferResult;
  names: Map<string, string>;
  onAgain: () => void;
  onClose: () => void;
}) {
  const done = useRef<HTMLButtonElement>(null);
  // The form that held the focus is gone; move it to the safe next step.
  useEffect(() => done.current?.focus(), []);
  const before = formatMoney(r.net_worth_before_minor);
  const after = formatMoney(r.net_worth_after_minor);
  const same = r.net_worth_before_minor === r.net_worth_after_minor;
  return (
    <div className="flex flex-col gap-4">
      <p role="status" className="flex items-center gap-2 text-body font-medium text-income">
        <CircleCheck className="size-5 shrink-0" aria-hidden />
        {formatMoney(r.outflow_transaction.amount_minor)} moved
      </p>
      <div>
        <p className="mb-1 flex items-center gap-1.5 text-caption text-ink-muted">
          <Link2 className="size-3.5" aria-hidden />
          Two linked entries, one in each wallet
        </p>
        <ul
          aria-label="Linked entries"
          className="divide-y divide-hairline rounded-sm border border-hairline"
        >
          {[r.outflow_transaction, r.inflow_transaction].map((t) => (
            <li key={t.id}>
              <TransactionRow txn={t} categoryName={null} walletName={names.get(t.wallet_id)} />
            </li>
          ))}
        </ul>
      </div>
      <dl className="num flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1 text-body-sm">
        <dt className="text-ink-muted">Net worth</dt>
        <dd className="text-ink">
          {same ? (
            <>
              {after} <span className="text-ink-muted">before and after, unchanged</span>
            </>
          ) : (
            // Another change landed between the two readings; say what was read, not "unchanged".
            `${before} before, ${after} after`
          )}
        </dd>
      </dl>
      <div className="flex justify-end gap-2">
        <Button variant="ghost" onClick={onAgain}>
          Make another transfer
        </Button>
        <Button ref={done} variant="primary" onClick={onClose}>
          Done
        </Button>
      </div>
    </div>
  );
}

/** Move money between two wallets: form with a live preview, then the two linked entries. */
export function TransferModal({
  open,
  onOpenChange,
  wallets,
  fromId,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  wallets: readonly Wallet[];
  /** Preselected source, e.g. the wallet whose page this was opened from. */
  fromId?: string;
}) {
  const [result, setResult] = useState<TransferResult | null>(null);
  const active = wallets.filter((w) => !w.is_archived).sort(byTypeThenName);
  const change = (next: boolean) => {
    if (next) setResult(null);
    onOpenChange(next);
  };
  useEffect(() => {
    if (open) setResult(null);
  }, [open]);
  return (
    <Modal
      open={open}
      onOpenChange={change}
      title={result ? 'Transfer complete' : 'Transfer money'}
      description={
        result ? undefined : 'Moves money between your own wallets. Net worth stays the same.'
      }
      className="max-h-[92dvh] overflow-y-auto"
    >
      {result ? (
        <Result
          result={result}
          names={new Map(active.map((w) => [w.id, w.name]))}
          onAgain={() => setResult(null)}
          onClose={() => change(false)}
        />
      ) : active.length < 2 ? (
        <div className="flex flex-col gap-4">
          <p className="text-body-sm text-ink-muted">
            A transfer needs two active wallets. Add another one first.
          </p>
          <div className="flex justify-end">
            <Button onClick={() => change(false)}>Close</Button>
          </div>
        </div>
      ) : (
        <TransferForm
          wallets={active}
          fromId={fromId}
          onDone={setResult}
          onCancel={() => change(false)}
        />
      )}
    </Modal>
  );
}
