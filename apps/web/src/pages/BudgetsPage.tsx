import { zodResolver } from '@hookform/resolvers/zod';
import { format } from 'date-fns';
import { Plus } from 'lucide-react';
import { useMemo, useState } from 'react';
import { useForm } from 'react-hook-form';
import { toast } from 'sonner';
import { z } from 'zod';

import { PageHeader } from '../components/layout/PageHeader';
import { errorMessage } from '../components/layout/states';
import { Button } from '../components/ui/button';
import { Field } from '../components/ui/field';
import { Input, Select } from '../components/ui/input';
import { fromQuery } from '../components/ui/panel';
import { Modal } from '../components/ui/sheet';
import { BudgetTides } from '../components/widgets/BudgetTides';
import { formatMoney, parseMoney } from '../lib/money';
import { useBudgetRisk, useBudgets, useCategories, useCreateBudget } from '../lib/queries';

const budgetSchema = z.object({
  category: z.string().min(1, 'Choose a category'),
  amount: z.string().refine((v) => {
    const minor = parseMoney(v);
    return minor !== null && minor > 0;
  }, 'Enter an amount above ₹0, like 8,000'),
});
type BudgetValues = z.infer<typeof budgetSchema>;

function NewBudget({
  open,
  onOpenChange,
  month,
  taken,
}: {
  open: boolean;
  onOpenChange: (o: boolean) => void;
  month: string;
  /** Categories that already have a budget this month. */
  taken: Set<string>;
}) {
  const categories = useCategories();
  const create = useCreateBudget();
  const form = useForm<BudgetValues>({
    resolver: zodResolver(budgetSchema),
    defaultValues: { category: '', amount: '' },
  });
  const options = (categories.data ?? [])
    .filter((c) => !taken.has(c.id))
    .sort((a, b) => a.name.localeCompare(b.name));
  const submit = form.handleSubmit((v) => {
    const minor = parseMoney(v.amount)!;
    create.mutate(
      { category_id: v.category, month, amount_minor: minor, rollover_enabled: false },
      {
        onSuccess: (b) => {
          toast.success(
            `Budget of ${formatMoney(minor)} set for ${b.category_name ?? 'the category'}`,
          );
          form.reset();
          onOpenChange(false);
        },
        onError: (e) => toast.error(errorMessage(e)),
      },
    );
  });
  const { errors } = form.formState;
  return (
    <Modal
      open={open}
      onOpenChange={onOpenChange}
      title="New budget"
      description={`For ${format(new Date(`${month}-01T00:00:00`), 'MMMM yyyy')}.`}
    >
      <form onSubmit={submit} className="flex flex-col gap-4" noValidate>
        <Field label="Category" error={errors.category?.message}>
          <Select {...form.register('category')} disabled={!categories.data}>
            <option value="">{categories.data ? 'Choose a category' : 'Loading…'}</option>
            {options.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </Select>
        </Field>
        <Field label="Monthly limit" error={errors.amount?.message}>
          <Input {...form.register('amount')} inputMode="decimal" placeholder="₹8,000" />
        </Field>
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button type="submit" variant="primary" loading={create.isPending}>
            Create budget
          </Button>
        </div>
      </form>
    </Modal>
  );
}

/** This month's budgets: ledger spend so far plus the model's likely month-end range. */
export default function BudgetsPage() {
  const month = useMemo(() => format(new Date(), 'yyyy-MM'), []);
  const budgets = useBudgets(month);
  const risk = useBudgetRisk(month);
  const [creating, setCreating] = useState(false);
  const taken = useMemo(
    () => new Set((budgets.data ?? []).map((b) => b.category_id)),
    [budgets.data],
  );

  return (
    <>
      <PageHeader
        title="Budgets"
        description="Where each budget stands, and where it is likely to end the month. The likely range is a model estimate, not a promise."
        actions={
          <Button variant="primary" onClick={() => setCreating(true)}>
            <Plus aria-hidden />
            New budget
          </Button>
        }
      />
      <BudgetTides
        {...fromQuery(budgets)}
        risks={risk.data?.items}
        riskStatus={risk.data?.status}
      />
      <NewBudget open={creating} onOpenChange={setCreating} month={month} taken={taken} />
    </>
  );
}
