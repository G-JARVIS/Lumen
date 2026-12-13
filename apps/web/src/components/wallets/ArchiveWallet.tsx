import { toast } from 'sonner';

import { formatMoney } from '../../lib/money';
import { useUpdateWallet, type Wallet } from '../../lib/queries';
import { errorMessage } from '../layout/states';
import { ConfirmDialog } from '../ui/confirm-dialog';

const patch = (is_archived: boolean) => ({ is_archived, clear_credit_limit: false });

/** Asks before archiving, and says what happens to net worth. */
export function ArchiveDialog({
  wallet: w,
  open,
  onOpenChange,
  onArchived,
}: {
  wallet: Wallet;
  open: boolean;
  onOpenChange: (open: boolean) => void;
  onArchived?: () => void;
}) {
  const update = useUpdateWallet();
  const amount = formatMoney(Math.abs(w.balance_minor));
  const effect =
    w.balance_minor === 0
      ? 'Its balance is ₹0, so your net worth does not change.'
      : w.balance_minor > 0
        ? `Your net worth goes down by ${amount}, because archived wallets are not counted.`
        : `Your net worth goes up by ${amount}, because the money it owes is no longer counted.`;
  return (
    <ConfirmDialog
      open={open}
      onOpenChange={onOpenChange}
      title={`Archive ${w.name}?`}
      description={`${effect} Its transactions are kept, and you can restore it at any time.`}
      confirmLabel="Archive wallet"
      onConfirm={async () => {
        await update.mutateAsync({ id: w.id, body: patch(true) });
        toast.success(`${w.name} archived`);
        onArchived?.();
      }}
    />
  );
}

export function useRestoreWallet() {
  const update = useUpdateWallet();
  return {
    isPending: update.isPending,
    restore: (w: Wallet) =>
      update.mutate(
        { id: w.id, body: patch(false) },
        {
          onSuccess: () => toast.success(`${w.name} restored`),
          onError: (e) => toast.error(errorMessage(e)),
        },
      ),
  };
}
