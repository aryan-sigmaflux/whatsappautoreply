'use client';

import AppShell, { useWorkspaces } from '@/components/AppShell';
import { FormsView } from '@/components/FormsView';
import NoWorkspace from '@/components/NoWorkspace';
import { ErrorText, Spinner } from '@/components/ui';

function FormsPage() {
  const { current, isLoading, error } = useWorkspaces();
  if (isLoading) return <Spinner />;
  if (error)
    return (
      <div className="p-8">
        <ErrorText error={error} />
      </div>
    );
  if (!current) return <NoWorkspace />;
  return <FormsView key={current.id} ws={current} />;
}

export default function Page() {
  return (
    <AppShell>
      <FormsPage />
    </AppShell>
  );
}
