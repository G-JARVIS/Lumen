import { CircleHelp, Lightbulb } from 'lucide-react';

import { Chip } from '../ui/chip';
import { asBand } from './band';

/**
 * The categorisation state a row needs to show, by band:
 * - review → "Needs review" (caution, with icon): the category was applied tentatively.
 * - suggest_only → "Suggested: X" (AI tone, dashed): not applied.
 * - auto_apply → nothing here; the row shows the category with an AI badge.
 */
export function ReviewChip({ band, label }: { band: string; label: string }) {
  const b = asBand(band);
  if (b === 'review')
    return (
      <Chip tone="caution">
        <CircleHelp aria-hidden />
        Needs review
      </Chip>
    );
  if (b === 'suggest_only')
    return (
      <Chip tone="ai" data-ai="" className="border border-dashed border-ai-mark/60">
        <Lightbulb aria-hidden />
        Suggested: {label}
      </Chip>
    );
  return null;
}
