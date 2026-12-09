import { zodResolver } from '@hookform/resolvers/zod';
import { Banknote, CreditCard, Landmark, Smartphone, Vault, type LucideIcon } from 'lucide-react';
import { Controller, useForm } from 'react-hook-form';
import { Navigate, useNavigate } from 'react-router';
import { z } from 'zod';

import { BootSplash } from '../app/BootSplash';
import { errorMessage } from '../components/layout/states';
import { Wordmark } from '../components/layout/Wordmark';
import { Button } from '../components/ui/button';
import { Field } from '../components/ui/field';
import { Input } from '../components/ui/input';
import type { components } from '../lib/api/schema';
import { cn } from '../lib/cn';
import { parseMoney } from '../lib/money';
import { useCreateWallet, useWallets } from '../lib/queries';

type WalletType = components['schemas']['WalletType'];

const TYPES: { value: WalletType; label: string; hint: string; icon: LucideIcon }[] = [
  { value: 'bank', label: 'Bank account', hint: 'Savings or current', icon: Landmark },
  { value: 'upi', label: 'UPI', hint: 'GPay, PhonePe, Paytm', icon: Smartphone },
  { value: 'cash', label: 'Cash', hint: 'In your wallet', icon: Banknote },
  { value: 'credit_card', label: 'Credit card', hint: 'Tracks utilisation', icon: CreditCard },
  { value: 'savings', label: 'Savings', hint: 'FD, RD, emergency fund', icon: Vault },
];

const money = (msg: string) =>
  z.string().refine((v) => v.trim() === '' || parseMoney(v) !== null, msg);

const schema = z
  .object({
    name: z.string().trim().min(1, 'Give the wallet a name').max(120),
    type: z.enum(['bank', 'upi', 'cash', 'credit_card', 'savings']),
    opening: money('Enter an amount like 25,000 or 1,250.50'),
    creditLimit: money('Enter a limit like 1,00,000'),
  })
  .refine((v) => v.type !== 'credit_card' || (parseMoney(v.creditLimit) ?? 0) > 0, {
    path: ['creditLimit'],
    message: 'A credit card needs a limit above ₹0',
  });
type Values = z.infer<typeof schema>;

export default function OnboardingPage() {
  const wallets = useWallets();
  const create = useCreateWallet();
  const navigate = useNavigate();
  const { register, handleSubmit, control, watch, formState, setError } = useForm<Values>({
    resolver: zodResolver(schema),
    defaultValues: { name: '', type: 'bank', opening: '', creditLimit: '' },
  });
  const type = watch('type');

  if (wallets.isPending) return <BootSplash />;
  if (wallets.data && wallets.data.some((w) => !w.is_archived)) return <Navigate to="/" replace />;

  const onSubmit = handleSubmit(async (v) => {
    const opening = v.opening.trim() ? parseMoney(v.opening)! : 0;
    try {
      await create.mutateAsync({
        name: v.name.trim(),
        type: v.type,
        currency: 'INR',
        // The ledger treats a card's negative balance as credit used (used = −balance), so an
        // amount owed is stored as a negative opening balance.
        opening_balance_minor: v.type === 'credit_card' ? -Math.abs(opening) : opening,
        credit_limit_minor: v.type === 'credit_card' ? parseMoney(v.creditLimit) : null,
      });
      navigate('/', { replace: true });
    } catch (e) {
      setError('root', { message: errorMessage(e) });
    }
  });

  return (
    <div className="min-h-dvh px-6 py-10 sm:px-12">
      <Wordmark />
      <main id="main" className="mx-auto max-w-xl animate-rise py-12">
        <p className="text-caption text-ink-muted">Step 1 of 1</p>
        <h1 className="mt-1 font-display-optical text-h1">Add your first wallet</h1>
        <p className="mt-2 text-body text-ink-muted">
          A wallet is anywhere money lives. Its balance is always worked out from the transactions
          in it, starting from the opening balance you set here.
        </p>

        <form onSubmit={onSubmit} noValidate className="mt-8 flex flex-col gap-6">
          <fieldset>
            <legend className="mb-2 text-body-sm font-medium">Type</legend>
            <Controller
              control={control}
              name="type"
              render={({ field }) => (
                <div
                  role="radiogroup"
                  aria-label="Wallet type"
                  className="grid grid-cols-1 gap-2 sm:grid-cols-2"
                >
                  {TYPES.map((t) => {
                    const checked = field.value === t.value;
                    return (
                      <label
                        key={t.value}
                        className={cn(
                          'flex cursor-pointer items-center gap-3 rounded-sm border bg-surface p-3 has-[:focus-visible]:outline-2 has-[:focus-visible]:outline-offset-2 has-[:focus-visible]:outline-focus-ring',
                          checked
                            ? 'border-accent-mark bg-accent-soft'
                            : 'border-hairline hover:border-border-strong',
                        )}
                      >
                        <input
                          type="radio"
                          className="sr-only"
                          name={field.name}
                          value={t.value}
                          checked={checked}
                          onChange={() => field.onChange(t.value)}
                        />
                        <t.icon
                          className={cn('size-5', checked ? 'text-accent-text' : 'text-ink-muted')}
                          aria-hidden
                        />
                        <span>
                          <span className="block text-body-sm font-medium">{t.label}</span>
                          <span className="block text-caption text-ink-muted">{t.hint}</span>
                        </span>
                      </label>
                    );
                  })}
                </div>
              )}
            />
          </fieldset>

          <Field label="Name" error={formState.errors.name?.message}>
            <Input {...register('name')} placeholder="e.g. HDFC Savings" autoComplete="off" />
          </Field>

          <div className="grid grid-cols-1 gap-6 sm:grid-cols-2">
            <Field
              label={type === 'credit_card' ? 'Amount owed today (₹)' : 'Opening balance (₹)'}
              hint="Leave empty for ₹0"
              error={formState.errors.opening?.message}
            >
              <Input
                {...register('opening')}
                inputMode="decimal"
                className="num"
                autoComplete="off"
              />
            </Field>
            {type === 'credit_card' ? (
              <Field label="Credit limit (₹)" error={formState.errors.creditLimit?.message}>
                <Input
                  {...register('creditLimit')}
                  inputMode="decimal"
                  className="num"
                  autoComplete="off"
                />
              </Field>
            ) : null}
          </div>

          {formState.errors.root?.message ? (
            <p
              role="alert"
              className="rounded-sm bg-expense-soft px-3 py-2 text-body-sm text-expense"
            >
              {formState.errors.root.message}
            </p>
          ) : null}

          <div>
            <Button type="submit" variant="primary" size="lg" loading={formState.isSubmitting}>
              Create wallet and continue
            </Button>
          </div>
        </form>
      </main>
    </div>
  );
}
