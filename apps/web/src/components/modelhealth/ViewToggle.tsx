import { SegmentedControl } from '../ui/segmented';

export type View = 'chart' | 'table';

export function ViewToggle({
  label,
  value,
  onChange,
}: {
  /** What is being viewed, e.g. "Drift". */
  label: string;
  value: View;
  onChange: (v: View) => void;
}) {
  return (
    <SegmentedControl
      aria-label={`${label} view`}
      value={value}
      onValueChange={onChange}
      options={[
        { value: 'chart', label: 'Chart' },
        { value: 'table', label: 'Table' },
      ]}
    />
  );
}
