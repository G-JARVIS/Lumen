import { PageHeader } from '../components/layout/PageHeader';

/**
 * Interim body for pages whose widgets arrive in Stage 3 (library) and Stage 4 (wiring).
 * It states that plainly rather than rendering sample figures.
 */
export function StageNotice() {
  return (
    <div className="rounded-md border border-dashed border-hairline bg-surface px-6 py-16 text-center">
      <p className="text-body-sm text-ink-muted">
        This page's widgets are being built. They will render your live data — nothing here is a
        sample.
      </p>
    </div>
  );
}

export function StagePage({ title, description }: { title: string; description: string }) {
  return (
    <>
      <PageHeader title={title} description={description} />
      <StageNotice />
    </>
  );
}
