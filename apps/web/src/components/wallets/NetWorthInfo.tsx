import { Info } from 'lucide-react';

import { formatMoney } from '../../lib/money';
import { Hint } from '../ui/overlays';

const rupees = (minor: number) => formatMoney(minor, { paise: 'never' });

/** An info button whose tooltip (hover or keyboard focus) says how net worth is worked out. */
export function NetWorthInfo({ assets, liabilities }: { assets: number; liabilities: number }) {
  return (
    <Hint
      content={
        <>
          Net worth is assets minus liabilities: {rupees(assets)} − {rupees(liabilities)}.
          Liabilities are credit card dues and overdrawn wallets. Archived wallets are not counted.
        </>
      }
    >
      <button
        type="button"
        aria-label="How net worth is worked out"
        className="-my-1 inline-flex size-6 items-center justify-center rounded-full align-middle text-ink-muted hover:bg-surface-2 hover:text-ink"
      >
        <Info className="size-4" aria-hidden />
      </button>
    </Hint>
  );
}
