import { zodResolver } from '@hookform/resolvers/zod';
import { useEffect, useMemo } from 'react';
import { Controller, useForm } from 'react-hook-form';
import { toast } from 'sonner';
import { z } from 'zod';

import { errorMessage } from '../components/layout/states';
import { Button } from '../components/ui/button';
import { Field } from '../components/ui/field';
import { Input, Select, Textarea } from '../components/ui/input';
import { SegmentedControl } from '../components/ui/segmented';
import { SlideOver } from '../components/ui/sheet';
import { OverdraftNotice } from '../components/wallets/OverdraftNotice';
import { occurredAtFor, todayLocal } from '../lib/dates';
import { formatMoney, parseMoney } from '../lib/money';
import { useCategories, useCreateTransaction, useWallets } from '../lib/queries';
import { overdraftFor } from '../lib/wallets';

export const addTransactionSchema = z.object({
  type: z.enum(['expense', 'income']),
  amount: z.string().refine((v) => {
    const minor = parseMoney(v);
    return minor !== null && minor > 0;
  }, 'Enter an amount above ₹0, like 1,250 or 99.50'),
  wallet_id: z.string().min(1, 'Choose a wallet'),
  category_id: z.string(),
  date: z
    .string()
    .regex(/^\d{4}-\d{2}-\d{2}$/, 'Choose a date')
    .refine((v) => v <= todayLocal(), 'The date cannot be in the future'),
  merchant: z.string().max(255),
  description: z.string().max(2000),
});
export type AddTransactionValues = z.infer<typeof addTransactionSchema>;

export function AddTransactionSheet({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const wallets = useWallets();
  const categories = useCategories();
  const create = useCreateTransaction();
  const activeWallets = useMemo(
    () => (wallets.data ?? []).filter((w) => !w.is_archived),
    [wallets.data],
  );

  const categoryOptions = useMemo(() => {
    const list = categories.data ?? [];
    const byId = new Map(list.map((c) => [c.id, c]));
    return list
      .map((c) => ({
        id: c.id,
        label: c.parent_id ? `${byId.get(c.parent_id)?.name ?? '…'} › ${c.name}` : c.name,
      }))
      .sort((a, b) => a.label.localeCompare(b.label));
  }, [categories.data]);

  const form = useForm<AddTransactionValues>({
    resolver: zodResolver(addTransactionSchema),
    defaultValues: {
      type: 'expense',
      amount: '',
      wallet_id: '',
      category_id: '',
      date: todayLocal(),
      merchant: '',
      description: '',
    },
  });
  const { register, handleSubmit, control, reset, formState, setError, setValue, getValues } = form;
  const [type, amount, walletId] = form.watch(['type', 'amount', 'wallet_id']);
  const wallet = activeWallets.find((w) => w.id === walletId);
  // Warns before saving; the API refuses it only for a wallet set to no-overdraft.
  const overdraft =
    wallet && type === 'expense' ? overdraftFor(wallet, parseMoney(amount) ?? 0) : null;

  useEffect(() => {
    if (open) {
      reset({ ...form.formState.defaultValues, date: todayLocal() } as AddTransactionValues);
      create.reset();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps -- reset only when the sheet opens
  }, [open]);

  useEffect(() => {
    if (open && !getValues('wallet_id') && activeWallets.length > 0)
      setValue('wallet_id', activeWallets[0].id);
  }, [open, activeWallets, getValues, setValue]);

  const onSubmit = handleSubmit(async (v) => {
    const amount_minor = parseMoney(v.amount)!;
    try {
      const txn = await create.mutateAsync({
        type: v.type,
        amount_minor,
        wallet_id: v.wallet_id,
        category_id: v.category_id || null,
        occurred_at: occurredAtFor(v.date),
        merchant_raw: v.merchant.trim() || null,
        description: v.description.trim() || null,
        source: 'manual',
        splits: [],
        tags: [],
      });
      const signed = txn.type === 'expense' ? -txn.amount_minor : txn.amount_minor;
      toast.success(`Added ${formatMoney(signed, { sign: 'always' })}`, {
        description: txn.merchant_raw ?? txn.description ?? undefined,
      });
      onOpenChange(false);
    } catch (e) {
      setError('root', { message: errorMessage(e) });
    }
  });

  const errors = formState.errors;
  return (
    <SlideOver
      open={open}
      onOpenChange={onOpenChange}
      title="Add transaction"
      description="Recorded manually. The categoriser suggests a category if you leave it empty."
      footer={
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button
            variant="primary"
            type="submit"
            form="add-transaction"
            loading={formState.isSubmitting}
            disabled={overdraft?.blocked}
          >
            Add transaction
          </Button>
        </div>
      }
    >
      <form id="add-transaction" onSubmit={onSubmit} noValidate className="flex flex-col gap-5">
        <Controller
          control={control}
          name="type"
          render={({ field }) => (
            <SegmentedControl
              aria-label="Transaction type"
              value={field.value}
              onValueChange={field.onChange}
              options={[
                { value: 'expense', label: 'Expense' },
                { value: 'income', label: 'Income' },
              ]}
              className="w-full"
            />
          )}
        />

        <Field
          label="Amount (₹)"
          error={errors.amount?.message}
          hint="Indian grouping is fine: 1,25,000.50"
        >
          <Input
            {...register('amount')}
            inputMode="decimal"
            autoComplete="off"
            placeholder="0"
            className="num h-12 font-display text-h2"
            autoFocus
          />
        </Field>

        <Field label="Wallet" error={errors.wallet_id?.message}>
          <Select {...register('wallet_id')} disabled={wallets.isPending}>
            {activeWallets.length === 0 ? <option value="">No wallets yet</option> : null}
            {activeWallets.map((w) => (
              <option key={w.id} value={w.id}>
                {w.name}
              </option>
            ))}
          </Select>
        </Field>

        {wallet && overdraft ? <OverdraftNotice wallet={wallet} overdraft={overdraft} /> : null}

        <Field label="Category" hint="Optional — leave empty to let the model suggest one">
          <Select {...register('category_id')} disabled={categories.isPending}>
            <option value="">Let Lumen suggest</option>
            {categoryOptions.map((c) => (
              <option key={c.id} value={c.id}>
                {c.label}
              </option>
            ))}
          </Select>
        </Field>

        <div className="grid grid-cols-1 gap-5 sm:grid-cols-2">
          <Field label="Date" error={errors.date?.message}>
            <Input type="date" max={todayLocal()} {...register('date')} />
          </Field>
          <Field label="Merchant" error={errors.merchant?.message}>
            <Input {...register('merchant')} autoComplete="off" placeholder="e.g. Swiggy" />
          </Field>
        </div>

        <Field label="Note" error={errors.description?.message}>
          <Textarea {...register('description')} rows={2} />
        </Field>

        {errors.root?.message ? (
          <p
            role="alert"
            className="rounded-sm bg-expense-soft px-3 py-2 text-body-sm text-expense"
          >
            {errors.root.message}
          </p>
        ) : null}
      </form>
    </SlideOver>
  );
}
