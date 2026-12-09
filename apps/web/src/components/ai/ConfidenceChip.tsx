import { cn } from '../../lib/cn';
import { Hint } from '../ui/overlays';
import { BAND_LABEL, asBand, formatConfidence } from './band';

const BARS: Record<string, number> = { High: 3, Medium: 2, Low: 1 };

/**
 * "High / Medium / Low confidence" from the model's band, with a three-step meter (shape, not
 * colour, carries the level). The exact score is on hover and on keyboard focus.
 */
export function ConfidenceChip({
  band,
  confidence,
  className,
}: {
  band: string;
  confidence: number;
  className?: string;
}) {
  const label = BAND_LABEL[asBand(band)];
  const filled = BARS[label];
  return (
    <Hint content={`Confidence ${formatConfidence(confidence)}`}>
      <span
        data-ai=""
        tabIndex={0}
        className={cn(
          'inline-flex h-6 shrink-0 cursor-default items-center gap-1.5 rounded-full bg-ai-soft px-2 text-caption font-medium text-ai',
          className,
        )}
      >
        <span aria-hidden className="flex items-end gap-px">
          {[0, 1, 2].map((i) => (
            <span
              key={i}
              className={cn(
                'w-[3px] rounded-[1px]',
                i === 0 ? 'h-1.5' : i === 1 ? 'h-2' : 'h-2.5',
                i < filled ? 'bg-ai-mark' : 'bg-ai-mark/30',
              )}
            />
          ))}
        </span>
        {label} confidence
      </span>
    </Hint>
  );
}
