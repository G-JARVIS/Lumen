import { PageHeader } from '../components/layout/PageHeader';
import { useSession } from '../lib/api/session';
import { StageNotice } from './StagePage';

export function greeting(hour: number): string {
  if (hour < 5) return 'Good evening';
  if (hour < 12) return 'Good morning';
  if (hour < 17) return 'Good afternoon';
  return 'Good evening';
}

export default function DashboardPage() {
  const { user } = useSession();
  const now = new Date();
  const first = user?.full_name?.trim().split(/\s+/)[0];
  return (
    <>
      <PageHeader
        eyebrow={now.toLocaleDateString('en-IN', {
          weekday: 'long',
          day: 'numeric',
          month: 'long',
        })}
        title={first ? `${greeting(now.getHours())}, ${first}` : greeting(now.getHours())}
        className="mb-6"
      />
      <StageNotice />
    </>
  );
}
