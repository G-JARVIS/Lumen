import { zodResolver } from '@hookform/resolvers/zod';
import { Plus } from 'lucide-react';
import { useState } from 'react';
import { useForm } from 'react-hook-form';
import { toast } from 'sonner';
import { z } from 'zod';

import { PageHeader } from '../components/layout/PageHeader';
import { EmptyState, errorMessage } from '../components/layout/states';
import { Button } from '../components/ui/button';
import { Field } from '../components/ui/field';
import { Input } from '../components/ui/input';
import { LoadState, fromQuery } from '../components/ui/panel';
import { Modal } from '../components/ui/sheet';
import { GoalRing, GoalRingSkeleton } from '../components/widgets/GoalRing';
import { dayParam } from '../lib/dates';
import { formatMoney, parseMoney } from '../lib/money';
import { useAddGoalContribution, useCreateGoal, useGoals, type Goal } from '../lib/queries';

const amount = z.string().refine((v) => {
  const minor = parseMoney(v);
  return minor !== null && minor > 0;
}, 'Enter an amount above ₹0, like 25,000');

const goalSchema = z.object({
  name: z.string().trim().min(1, 'Name the goal').max(120),
  target: amount,
  date: z
    .string()
    .refine((v) => v === '' || v >= dayParam(new Date()), 'Choose today or a later date'),
});
type GoalValues = z.infer<typeof goalSchema>;

function NewGoal({ open, onOpenChange }: { open: boolean; onOpenChange: (o: boolean) => void }) {
  const create = useCreateGoal();
  const form = useForm<GoalValues>({
    resolver: zodResolver(goalSchema),
    defaultValues: { name: '', target: '', date: '' },
  });
  const submit = form.handleSubmit((v) =>
    create.mutate(
      {
        name: v.name.trim(),
        target_amount_minor: parseMoney(v.target)!,
        target_date: v.date || null,
      },
      {
        onSuccess: (g) => {
          toast.success(`Goal “${g.name}” created`);
          form.reset();
          onOpenChange(false);
        },
        onError: (e) => toast.error(errorMessage(e)),
      },
    ),
  );
  const { errors } = form.formState;
  return (
    <Modal open={open} onOpenChange={onOpenChange} title="New goal">
      <form id="new-goal" onSubmit={submit} className="flex flex-col gap-4" noValidate>
        <Field label="Name" error={errors.name?.message}>
          <Input {...form.register('name')} placeholder="e.g. Goa trip" autoComplete="off" />
        </Field>
        <Field label="Target amount" error={errors.target?.message}>
          <Input {...form.register('target')} inputMode="decimal" placeholder="₹60,000" />
        </Field>
        <Field label="Target date" hint="Optional" error={errors.date?.message}>
          <Input {...form.register('date')} type="date" min={dayParam(new Date())} />
        </Field>
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={() => onOpenChange(false)}>
            Cancel
          </Button>
          <Button type="submit" variant="primary" loading={create.isPending}>
            Create goal
          </Button>
        </div>
      </form>
    </Modal>
  );
}

const contributionSchema = z.object({ amount });

function AddMoney({ goal, onClose }: { goal: Goal | null; onClose: () => void }) {
  const add = useAddGoalContribution();
  const form = useForm<{ amount: string }>({
    resolver: zodResolver(contributionSchema),
    defaultValues: { amount: '' },
  });
  const submit = form.handleSubmit((v) => {
    if (!goal) return;
    const minor = parseMoney(v.amount)!;
    add.mutate(
      { goalId: goal.id, body: { amount_minor: minor } },
      {
        onSuccess: () => {
          toast.success(`Added ${formatMoney(minor)} to ${goal.name}`);
          form.reset();
          onClose();
        },
        onError: (e) => toast.error(errorMessage(e)),
      },
    );
  });
  return (
    <Modal
      open={goal !== null}
      onOpenChange={(o) => (o ? undefined : onClose())}
      title={goal ? `Add money to ${goal.name}` : 'Add money'}
      description={
        goal
          ? `${formatMoney(goal.remaining_minor)} to go of ${formatMoney(goal.target_amount_minor)}.`
          : undefined
      }
    >
      <form onSubmit={submit} className="flex flex-col gap-4" noValidate>
        <Field label="Amount" error={form.formState.errors.amount?.message}>
          <Input {...form.register('amount')} inputMode="decimal" placeholder="₹5,000" />
        </Field>
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={onClose}>
            Cancel
          </Button>
          <Button type="submit" variant="primary" loading={add.isPending}>
            Add money
          </Button>
        </div>
      </form>
    </Modal>
  );
}

export default function GoalsPage() {
  const goals = useGoals();
  const [creating, setCreating] = useState(false);
  const [contributing, setContributing] = useState<Goal | null>(null);
  const newGoal = (
    <Button variant="primary" onClick={() => setCreating(true)}>
      <Plus aria-hidden />
      New goal
    </Button>
  );
  return (
    <>
      <PageHeader
        title="Goals"
        description="Progress toward what you are saving for. The what-if slider is arithmetic, not a forecast."
        actions={newGoal}
      />
      <LoadState
        state={fromQuery(goals)}
        errorTitle="Goals could not be loaded"
        skeleton={
          <div className="grid gap-4 lg:grid-cols-3">
            {[0, 1, 2].map((i) => (
              <GoalRingSkeleton key={i} />
            ))}
          </div>
        }
        isEmpty={(d) => d.length === 0}
        empty={
          <EmptyState
            illustration="target"
            title="No goals yet"
            body="Set a target and Lumen tracks your contributions toward it."
            action={newGoal}
          />
        }
      >
        {(list) => (
          <ul className="grid grid-cols-1 gap-4 md:grid-cols-2 lg:grid-cols-3 [&>*]:min-w-0">
            {list.map((g) => (
              <li key={g.id}>
                <GoalRing
                  goal={g}
                  onContribute={g.status === 'active' ? () => setContributing(g) : undefined}
                />
              </li>
            ))}
          </ul>
        )}
      </LoadState>
      <NewGoal open={creating} onOpenChange={setCreating} />
      <AddMoney goal={contributing} onClose={() => setContributing(null)} />
    </>
  );
}
