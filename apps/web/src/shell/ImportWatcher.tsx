import { useEffect, useRef } from 'react';
import { toast } from 'sonner';

import {
  activeImports,
  isImportRunning,
  useActiveImports,
  useImportBatch,
  useInvalidateAfterImport,
} from '../lib/queries';

export function importProgressLabel(b: { processed_rows: number; imported_rows: number }): string {
  return `Categorising ${b.processed_rows.toLocaleString('en-IN')} of ${b.imported_rows.toLocaleString('en-IN')} transactions…`;
}

/** One running import: a single toast that updates in place, then settles to done or failed. */
function TrackedImport({ batchId }: { batchId: string }) {
  const batch = useImportBatch(batchId);
  const invalidate = useInvalidateAfterImport();
  const finished = useRef(false);
  const data = batch.data;

  useEffect(() => {
    if (finished.current) return;
    if (batch.isError) {
      finished.current = true;
      toast.error('Lost track of the import. Its data will appear once it finishes.', {
        id: batchId,
      });
      activeImports.remove(batchId);
      return;
    }
    if (!data) return;
    if (isImportRunning(data)) {
      toast.loading(importProgressLabel(data), { id: batchId });
      return;
    }
    finished.current = true;
    if (data.status === 'completed') {
      toast.success(
        `Imported ${data.imported_rows.toLocaleString('en-IN')} transactions, categorised and analysed`,
        { id: batchId },
      );
    } else {
      toast.error(data.errors?.[0] ?? 'The import could not be processed.', { id: batchId });
    }
    void invalidate();
    activeImports.remove(batchId);
  }, [batch.isError, batchId, data, invalidate]);

  return null;
}

/**
 * Polls every import this tab started (GET /imports/{id}) until it is categorised and analysed,
 * then refreshes the data it changed. Rendered once, next to the toaster.
 */
export function ImportWatcher() {
  const ids = useActiveImports();
  return (
    <>
      {ids.map((id) => (
        <TrackedImport key={id} batchId={id} />
      ))}
    </>
  );
}
