import { cn } from '../../lib/cn';

/**
 * Marks model-generated content. The aurora appears only as a small fill dot beside the label,
 * never behind text; the label uses --ai-text on --ai-soft (≥ 4.5:1).
 */
export function AiBadge({ label = 'AI', className }: { label?: string; className?: string }) {
  return (
    <span
      data-ai=""
      className={cn(
        'inline-flex h-5 shrink-0 items-center gap-1 rounded-full bg-ai-soft px-1.5 text-caption font-medium text-ai',
        className,
      )}
    >
      <span aria-hidden className="aurora-fill size-1.5 rounded-full" />
      {label}
    </span>
  );
}
