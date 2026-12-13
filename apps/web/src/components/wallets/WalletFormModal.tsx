import { zodResolver } from '@hookform/resolvers/zod';
import { Controller, useForm } from 'react-hook-form';
import { toast } from 'sonner';
import { z } from 'zod';

import { formatMoney, parseMoney } from '../../lib/money';
import { useCreateWallet, useUpdateWallet, type Wallet } from '../../lib/queries';
import { openingBalanceMinor } from '../../lib/wallets';
import { errorMessage } from '../layout/states';
import { Button } from '../ui/button';
import { Field } from '../ui/field';
import { Input, Select } from '../ui/input';
import { Modal } from '../ui/sheet';
import { SwitchRow } from '../ui/switch';
import { WALLET_TYPE } from '../widgets/WalletCard';

const TYPES = ['bank', 'savings', 'upi', 'credit_card', 'cash'] as const;

export const walletFormSchema = z
  .object({
    type: z.enum(TYPES),
    name: z.string().trim().min(1, 'Give the wallet a name').max(120, 'Use at most 120 characters'),
    last4: z
      .string()
      .trim()
      .regex(/^(\d{4})?$/, 'Enter exactly four digits, or leave this empty'),
    opening: z.string(),
    creditLimit: z.string(),
    noOverdraft: z.boolean(),
  })
  .superRefine((v, ctx) => {
    const opening = v.opening.trim() === '' ? 0 : parseMoney(v.opening);
    if (opening === null)
      ctx.addIssue({
        code: 'custom',
        path: ['opening'],
        message: 'Enter an amount like 25,000 or 1,250.50',
      });
    // A bank account can already be overdrawn; the others cannot start below zero.
    else if (opening < 0 && v.type !== 'bank')
      ctx.addIssue({
        code: 'custom',
        path: ['opening'],
        message:
          v.type === 'credit_card' ? 'Enter what you owe, without a minus' : 'Enter ₹0 or more',
      });
    if (v.type === 'credit_card' && (parseMoney(v.creditLimit) ?? 0) <= 0)
      ctx.addIssue({
        code: 'custom',
        path: ['creditLimit'],
        message: 'Enter a limit above ₹0, like 1,00,000',
      });
  });
type Values = z.infer<typeof walletFormSchema>;

/** Paise → what the amount field would hold: "1,50,000" or "1,250.50". */
const asInput = (minor: number | null) =>
  minor === null ? '' : formatMoney(minor, { symbol: false });

const valuesFor = (w: Wallet | null): Values => ({
  type: w?.type ?? 'bank',
  name: w?.name ?? '',
  last4: w?.account_last4 ?? '',
  opening: '',
  creditLimit: asInput(w?.credit_limit_minor ?? null),
  noOverdraft: w ? !w.allow_overdraft : false,
});

function WalletForm({ wallet, onDone }: { wallet: Wallet | null; onDone: () => void }) {
  const create = useCreateWallet();
  const update = useUpdateWallet();
  const { register, handleSubmit, control, watch, formState, setError } = useForm<Values>({
    resolver: zodResolver(walletFormSchema),
    defaultValues: valuesFor(wallet),
  });
  const type = watch('type');
  const card = type === 'credit_card';
  const { errors } = formState;

  const onSubmit = handleSubmit(async (v) => {
    const limit = v.type === 'credit_card' ? parseMoney(v.creditLimit) : null;
    try {
      if (wallet) {
        const w = await update.mutateAsync({
          id: wallet.id,
          body: {
            name: v.name,
            account_last4: v.last4,
            allow_overdraft: !v.noOverdraft,
            clear_credit_limit: false,
            ...(limit !== null ? { credit_limit_minor: limit } : {}),
          },
        });
        toast.success(`${w.name} saved`);
      } else {
        const w = await create.mutateAsync({
          name: v.name,
          type: v.type,
          currency: 'INR',
          opening_balance_minor: openingBalanceMinor(
            v.type,
            v.opening.trim() ? parseMoney(v.opening)! : 0,
          ),
          credit_limit_minor: limit,
          allow_overdraft: !v.noOverdraft,
          account_last4: v.last4 || null,
        });
        toast.success(`${w.name} added`);
      }
      onDone();
    } catch (e) {
      setError('root', { message: errorMessage(e) });
    }
  });

  return (
    <form onSubmit={onSubmit} noValidate className="flex flex-col gap-4">
      {wallet ? null : (
        <Field label="Type">
          <Select {...register('type')}>
            {TYPES.map((t) => (
              <option key={t} value={t}>
                {WALLET_TYPE[t].label}
              </option>
            ))}
          </Select>
        </Field>
      )}
      <Field label="Name" error={errors.name?.message}>
        <Input {...register('name')} autoComplete="off" placeholder="e.g. HDFC Savings" />
      </Field>
      <div className="grid grid-cols-1 items-start gap-4 sm:grid-cols-2">
        {wallet ? null : (
          <Field
            label={card ? 'Amount owed today (₹)' : 'Opening balance (₹)'}
            hint="Leave empty for ₹0"
            error={errors.opening?.message}
          >
            <Input
              {...register('opening')}
              inputMode="decimal"
              autoComplete="off"
              className="num"
              placeholder="0"
            />
          </Field>
        )}
        {card ? (
          <Field label="Credit limit (₹)" error={errors.creditLimit?.message}>
            <Input
              {...register('creditLimit')}
              inputMode="decimal"
              autoComplete="off"
              className="num"
              placeholder="1,00,000"
            />
          </Field>
        ) : null}
        <Field
          label="Last 4 digits"
          hint="Optional, to tell accounts apart"
          error={errors.last4?.message}
        >
          <Input
            {...register('last4')}
            inputMode="numeric"
            autoComplete="off"
            maxLength={4}
            className="num"
            placeholder="4821"
          />
        </Field>
      </div>
      <Controller
        control={control}
        name="noOverdraft"
        render={({ field }) => (
          <SwitchRow
            label={card ? 'Never go over the limit' : 'Never go below zero'}
            hint="On: entries and transfers past this are refused. Off: they only show a warning."
            checked={field.value}
            onCheckedChange={field.onChange}
          />
        )}
      />
      {wallet ? (
        <p className="text-caption text-ink-muted">
          The balance comes from the opening balance and the transactions, so it can’t be edited
          here. Add a transaction to correct it.
        </p>
      ) : null}
      {errors.root?.message ? (
        <p role="alert" className="rounded-sm bg-expense-soft px-3 py-2 text-body-sm text-expense">
          {errors.root.message}
        </p>
      ) : null}
      <div className="flex justify-end gap-2">
        <Button variant="ghost" onClick={onDone}>
          Cancel
        </Button>
        <Button type="submit" variant="primary" loading={formState.isSubmitting}>
          {wallet ? 'Save changes' : 'Add wallet'}
        </Button>
      </div>
    </form>
  );
}

/** Add a wallet, or edit one when `wallet` is given. */
export function WalletFormModal({
  open,
  onOpenChange,
  wallet = null,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
  wallet?: Wallet | null;
}) {
  return (
    <Modal
      open={open}
      onOpenChange={onOpenChange}
      title={wallet ? 'Edit wallet' : 'Add wallet'}
      className="max-h-[92dvh] overflow-y-auto"
    >
      {/* Unmounted with the dialog, so every opening starts from the wallet's current values. */}
      <WalletForm wallet={wallet} onDone={() => onOpenChange(false)} />
    </Modal>
  );
}
