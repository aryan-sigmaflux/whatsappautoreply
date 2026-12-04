'use client';

import { BellRing } from 'lucide-react';
import AppShell, { useWorkspaces } from '@/components/AppShell';
import NoWorkspace from '@/components/NoWorkspace';
import { ReminderView } from '@/components/ReminderView';
import { ErrorText, Spinner } from '@/components/ui';

function RemindersPage() {
  const { current, isLoading, error } = useWorkspaces();
  if (isLoading) return <Spinner />;
  if (error)
    return (
      <div className="p-8">
        <ErrorText error={error} />
      </div>
    );
  if (!current) return <NoWorkspace />;
  if (!current.has_reminders)
    return (
      <div className="mx-auto max-w-xl px-4 py-24 text-center">
        <BellRing className="mx-auto size-8 text-slate-400" />
        <p className="mt-3 font-medium text-slate-800">Reminders aren&apos;t available for {current.name}</p>
        <p className="mt-1 text-sm text-muted">Renewal reminders are only sent from the Sigmaflux account. Switch to it to use this tab.</p>
      </div>
    );
  return <ReminderView key={current.id} ws={current} />;
}

export default function Page() {
  return (
    <AppShell>
      <RemindersPage />
    </AppShell>
  );
}
