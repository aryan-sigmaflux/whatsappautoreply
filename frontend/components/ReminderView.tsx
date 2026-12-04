'use client';

import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { BellRing, Check, Play, RefreshCw, Search, Settings2 } from 'lucide-react';
import Link from 'next/link';
import { useMemo, useState } from 'react';
import {
  endpoints,
  formatDate,
  formatDateTime,
  stepLabel,
  timeAgo,
  type ReminderCustomer,
  type ReminderRun,
  type ReminderSendStatus,
  type Workspace,
} from '@/lib/api';
import { ReminderSettingsModal } from './ReminderSettingsModal';
import { Button, ErrorText, Input, Modal, Select, Spinner } from './ui';

const PAGE = 100;

type CustomerFilter = 'soon' | 'due' | 'all' | 'expired' | 'skipped';
const FILTERS: { value: CustomerFilter; label: string }[] = [
  { value: 'soon', label: 'Expiring in 30 days' },
  { value: 'due', label: 'Due at next run' },
  { value: 'all', label: 'All customers' },
  { value: 'expired', label: 'Expired' },
  { value: 'skipped', label: 'Never reminded' },
];

const SEND_STATUS: Record<ReminderSendStatus, { label: string; className: string }> = {
  sent: { label: 'Sent', className: 'bg-emerald-50 text-emerald-700 ring-emerald-100' },
  failed: { label: 'Failed', className: 'bg-red-50 text-red-700 ring-red-100' },
  sending: { label: 'Sending', className: 'bg-slate-100 text-slate-600 ring-slate-200' },
};

/** The server sends "now" when today's run is due but hasn't started yet (it checks every 2 minutes). */
function nextRunLabel(iso: string) {
  return new Date(iso).getTime() - Date.now() < 5 * 60_000 ? 'In a few minutes' : formatDateTime(iso);
}

function joinAnd(parts: string[]) {
  return parts.length > 1 ? `${parts.slice(0, -1).join(', ')} and ${parts[parts.length - 1]}` : (parts[0] ?? '');
}

/** [15, 7, 1, 0] -> "15, 7 and 1 days before a plan expires, and on the expiry day" */
function describeSteps(steps: number[]) {
  const before = steps.filter((d) => d > 0);
  const parts = [];
  if (before.length) {
    const unit = before.length === 1 && before[0] === 1 ? 'day' : 'days';
    parts.push(`${joinAnd(before.map(String))} ${unit} before a plan expires`);
  }
  if (steps.includes(0)) parts.push(before.length ? 'and on the expiry day' : 'on the day a plan expires');
  return parts.join(', ');
}

function expiryText(c: ReminderCustomer) {
  if (c.days_left === null) return 'No expiry';
  if (c.days_left === 0) return 'Expires today';
  if (c.days_left < 0) return `Expired ${-c.days_left} day${c.days_left === -1 ? '' : 's'} ago`;
  return `In ${c.days_left} day${c.days_left === 1 ? '' : 's'}`;
}

function Steps({ c, steps }: { c: ReminderCustomer; steps: number[] }) {
  if (c.skip_reason) return <span className="text-sm text-slate-400">{c.skip_reason}</span>;
  return (
    <div className="flex flex-wrap gap-1">
      {steps.map((d) => {
        const sent = c.sent_steps.includes(d);
        const due = c.due_step === d;
        const cls = sent
          ? 'bg-emerald-50 text-emerald-700 ring-emerald-100'
          : due
            ? 'bg-amber-50 text-amber-800 ring-amber-200'
            : 'bg-white text-slate-400 ring-line';
        return (
          <span
            key={d}
            title={`${stepLabel(d)}: ${sent ? 'sent' : due ? 'due at the next run' : 'not sent'}`}
            className={`inline-flex items-center gap-0.5 rounded-md px-1.5 py-0.5 text-xs font-medium ring-1 ${cls}`}
          >
            {sent && <Check className="size-3" />}
            {d === 0 ? 'Day 0' : `${d}d`}
            {due && ' · due'}
          </span>
        );
      })}
    </div>
  );
}

function Customers({ ws, steps }: { ws: Workspace; steps: number[] }) {
  const [filter, setFilter] = useState<CustomerFilter>('soon');
  const [search, setSearch] = useState('');
  const qc = useQueryClient();
  const key = ['reminder-customers', ws.id];
  const { data, isLoading, error } = useQuery({
    queryKey: key,
    queryFn: () => endpoints.reminderCustomers(ws.id),
    staleTime: 60_000,
  });
  // Skips the server's one-minute cache of the reseller API
  const refresh = useMutation({
    mutationFn: () => endpoints.reminderCustomers(ws.id, true),
    onSuccess: (fresh) => qc.setQueryData(key, fresh),
  });

  const visible = useMemo(() => {
    const q = search.trim().toLowerCase();
    return (data ?? [])
      .filter((c) => {
        if (filter === 'soon' && (c.days_left === null || c.days_left < 0 || c.days_left > 30)) return false;
        if (filter === 'due' && c.due_step === null) return false;
        if (filter === 'expired' && !c.is_expired) return false;
        if (filter === 'skipped' && !c.skip_reason) return false;
        if (!q) return true;
        return [c.name, c.phone, c.email].some((v) => v.toLowerCase().includes(q));
      })
      .sort((a, b) => (a.expires_at ?? '9').localeCompare(b.expires_at ?? '9'));
  }, [data, filter, search]);

  return (
    <>
      <div className="mb-4 flex flex-col gap-3 sm:flex-row">
        <Select value={filter} onChange={(e) => setFilter(e.target.value as CustomerFilter)} className="sm:w-52">
          {FILTERS.map((f) => (
            <option key={f.value} value={f.value}>
              {f.label}
            </option>
          ))}
        </Select>
        <div className="relative flex-1">
          <Search className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-slate-400" />
          <Input
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            placeholder="Search name, number or email..."
            className="pl-9"
          />
        </div>
        <Button variant="secondary" loading={refresh.isPending} onClick={() => refresh.mutate()}>
          {!refresh.isPending && <RefreshCw className="size-4" />} Refresh
        </Button>
      </div>

      <ErrorText error={refresh.error} />
      {isLoading ? (
        <Spinner />
      ) : error ? (
        <ErrorText error={error} />
      ) : !visible.length ? (
        <div className="rounded-xl border border-line bg-white px-6 py-16 text-center">
          <BellRing className="mx-auto size-8 text-slate-400" />
          <p className="mt-3 font-medium text-slate-800">{data?.length ? 'No customers match' : 'No customers found'}</p>
        </div>
      ) : (
        <div className="overflow-x-auto rounded-xl border border-line bg-white">
          <table className="w-full min-w-[760px] text-left">
            <thead className="border-b border-line bg-slate-50 text-xs font-medium text-slate-500">
              <tr>
                <th className="px-4 py-2.5">Customer</th>
                <th className="px-3 py-2.5">Plan</th>
                <th className="px-3 py-2.5">Expiry</th>
                <th className="py-2.5 pr-4 pl-3">Reminders</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {visible.map((c) => (
                <tr key={c.id} className="align-top hover:bg-slate-50/50">
                  <td className="px-4 py-3">
                    <p className="max-w-56 truncate text-sm font-medium text-slate-900">{c.name || '—'}</p>
                    <p className="text-xs text-muted">{c.phone ? `+${c.phone}` : 'no number'}</p>
                  </td>
                  <td className="px-3 py-3 text-sm text-slate-700">{c.plan || '—'}</td>
                  <td className="px-3 py-3 whitespace-nowrap">
                    <p className="text-sm text-slate-800">{c.expires_at ? formatDate(c.expires_at) : '—'}</p>
                    <p className={`text-xs ${c.is_expired ? 'text-red-600' : 'text-slate-400'}`}>{expiryText(c)}</p>
                  </td>
                  <td className="py-3 pr-4 pl-3">
                    <Steps c={c} steps={steps} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="border-t border-line px-4 py-2 text-xs text-muted">
            {visible.length} of {data?.length ?? 0} customers
          </p>
        </div>
      )}
    </>
  );
}

function Sent({ ws }: { ws: Workspace }) {
  const [search, setSearch] = useState('');
  const q = search.trim();
  const { data, isLoading, error, fetchNextPage, hasNextPage, isFetchingNextPage } = useInfiniteQuery({
    queryKey: ['reminder-sends', ws.id, q],
    queryFn: ({ pageParam }) => endpoints.reminderSends(ws.id, { q, before: pageParam, limit: PAGE }),
    initialPageParam: null as number | null,
    getNextPageParam: (last) => (last.length === PAGE ? last[last.length - 1]!.id : undefined),
    placeholderData: (previous) => previous,
  });
  const sends = data?.pages.flat() ?? [];

  return (
    <>
      <div className="relative mb-4">
        <Search className="pointer-events-none absolute top-1/2 left-3 size-4 -translate-y-1/2 text-slate-400" />
        <Input value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search name or number..." className="pl-9" />
      </div>
      {isLoading ? (
        <Spinner />
      ) : error ? (
        <ErrorText error={error} />
      ) : !sends.length ? (
        <div className="rounded-xl border border-line bg-white px-6 py-16 text-center">
          <BellRing className="mx-auto size-8 text-slate-400" />
          <p className="mt-3 font-medium text-slate-800">{q ? 'No reminders match' : 'No reminders sent yet'}</p>
        </div>
      ) : (
        <>
          <div className="overflow-x-auto rounded-xl border border-line bg-white">
            <table className="w-full min-w-[820px] text-left">
              <thead className="border-b border-line bg-slate-50 text-xs font-medium text-slate-500">
                <tr>
                  <th className="px-4 py-2.5">Time</th>
                  <th className="px-3 py-2.5">Customer</th>
                  <th className="px-3 py-2.5">Reminder</th>
                  <th className="px-3 py-2.5">Status</th>
                  <th className="py-2.5 pr-4 pl-3">Sent by</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {sends.map((s) => {
                  const status = SEND_STATUS[s.status] ?? SEND_STATUS.sending;
                  return (
                    <tr key={s.id} className="align-top">
                      <td className="px-4 py-3 whitespace-nowrap">
                        <p className="text-sm text-slate-800" title={formatDateTime(s.updated_at)}>
                          {formatDateTime(s.updated_at)}
                        </p>
                        <p className="text-xs text-slate-400">{timeAgo(s.updated_at)}</p>
                      </td>
                      <td className="px-3 py-3">
                        <p className="max-w-56 truncate text-sm font-medium text-slate-900">{s.name || '—'}</p>
                        <p className="text-xs text-muted">+{s.phone}</p>
                      </td>
                      <td className="px-3 py-3">
                        <p className="text-sm text-slate-800">{stepLabel(s.days_before)}</p>
                        <p className="text-xs text-slate-400">
                          {s.plan ? `${s.plan} · ` : ''}expires {formatDate(s.expires_at)}
                        </p>
                      </td>
                      <td className="px-3 py-3">
                        <span className={`rounded-md px-1.5 py-0.5 text-xs font-medium ring-1 ${status.className}`}>
                          {status.label}
                        </span>
                        {s.attempts > 1 && <span className="ml-1.5 text-xs text-slate-400">{s.attempts} tries</span>}
                        {s.error && <p className="mt-1 max-w-sm text-xs break-words text-red-600">{s.error}</p>}
                      </td>
                      <td className="py-3 pr-4 pl-3 text-sm text-slate-600">{s.sent_by}</td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
          {hasNextPage && (
            <div className="mt-4 text-center">
              <Button variant="secondary" loading={isFetchingNextPage} onClick={() => fetchNextPage()}>
                Load older
              </Button>
            </div>
          )}
        </>
      )}
    </>
  );
}

function RunModal({ ws, preview, onClose }: { ws: Workspace; preview: ReminderRun; onClose: () => void }) {
  const qc = useQueryClient();
  const run = useMutation({
    mutationFn: () => endpoints.runReminders(ws.id, false),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['reminders', ws.id] });
      qc.invalidateQueries({ queryKey: ['reminder-customers', ws.id] });
      qc.invalidateQueries({ queryKey: ['reminder-sends', ws.id] });
    },
  });
  const n = preview.planned.length;
  const done = run.data;

  return (
    <Modal
      open
      onClose={onClose}
      wide
      icon={<Play className="size-5" />}
      title="Run reminders now"
      subtitle={`${preview.customers} customers checked`}
      footer={
        done ? (
          <Button onClick={onClose}>Done</Button>
        ) : (
          <>
            <Button variant="secondary" onClick={onClose}>
              Cancel
            </Button>
            <Button loading={run.isPending} disabled={!n} onClick={() => run.mutate()}>
              Send {n} reminder{n === 1 ? '' : 's'}
            </Button>
          </>
        )
      }
    >
      {done ? (
        <p className={`rounded-lg px-3 py-2 text-sm ${done.failed ? 'bg-amber-50 text-amber-800' : 'bg-emerald-50 text-emerald-700'}`}>
          {done.summary}. {done.failed ? 'See the Sent tab for the errors; failed ones are retried at the next run.' : ''}
        </p>
      ) : !n ? (
        <p className="text-sm text-muted">Nothing is due: every customer has had the reminder for the step they are in.</p>
      ) : (
        <>
          <p className="mb-3 text-sm text-muted">
            These customers get the template now. Steps already sent are never sent again.
          </p>
          <div className="max-h-80 divide-y divide-line overflow-y-auto rounded-lg border border-line">
            {preview.planned.map((p) => (
              <div key={`${p.customer_id}-${p.step}`} className="flex items-start justify-between gap-3 px-3 py-2">
                <div className="min-w-0">
                  <p className="truncate text-sm font-medium text-slate-900">{p.name || '—'}</p>
                  <p className="text-xs text-muted">
                    +{p.phone} · {p.params.join(' · ')}
                  </p>
                </div>
                <div className="shrink-0 text-right">
                  <p className="text-sm text-slate-800">{stepLabel(p.step)}</p>
                  <p className="text-xs text-slate-400">
                    {p.days_left === 0 ? 'expires today' : `${p.days_left} day${p.days_left === 1 ? '' : 's'} left`}
                  </p>
                </div>
              </div>
            ))}
          </div>
        </>
      )}
      <ErrorText error={run.error} />
    </Modal>
  );
}

export function ReminderView({ ws }: { ws: Workspace }) {
  const [tab, setTab] = useState<'customers' | 'sent'>('customers');
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [preview, setPreview] = useState<ReminderRun | null>(null);
  const { data: state, isLoading, error } = useQuery({
    queryKey: ['reminders', ws.id],
    queryFn: () => endpoints.reminders(ws.id),
    refetchInterval: 30_000,
  });
  const dryRun = useMutation({ mutationFn: () => endpoints.runReminders(ws.id, true), onSuccess: setPreview });

  if (isLoading) return <Spinner />;
  if (error || !state)
    return (
      <div className="p-8">
        <ErrorText error={error} />
      </div>
    );
  const cfg = state.config;
  const scheduleText = describeSteps(cfg.days_before);

  return (
    <div className="mx-auto max-w-7xl px-4 py-8 sm:px-8">
      <div className="mb-6 flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">Reminders</h1>
          <p className="mt-1 max-w-2xl text-sm text-muted">
            Renewal reminders for customers on app.sigmaflux.chat. The <span className="font-medium">{cfg.template_name}</span>{' '}
            template is sent {scheduleText}, checked every day at {cfg.send_time} IST.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <Button variant="secondary" onClick={() => setSettingsOpen(true)}>
            <Settings2 className="size-4" /> Settings
          </Button>
          <Button
            loading={dryRun.isPending}
            disabled={!state.has_reseller_key || !state.has_api_key}
            onClick={() => dryRun.mutate()}
          >
            {!dryRun.isPending && <Play className="size-4" />} Run now
          </Button>
        </div>
      </div>

      {!state.has_reseller_key && (
        <p className="mb-4 rounded-lg bg-amber-50 px-4 py-2.5 text-sm text-amber-800">
          The server has no reseller API key, so customers can&apos;t be listed. Set <code>RESELLER_API_KEY</code> in the
          backend&apos;s <code>.env</code> and restart it.
        </p>
      )}
      {!state.has_api_key && (
        <p className="mb-4 rounded-lg bg-amber-50 px-4 py-2.5 text-sm text-amber-800">
          No GetGabs API key for {ws.name}, so reminders can&apos;t be sent.{' '}
          <Link href="/setup" className="font-medium underline">
            Add it in Setup
          </Link>
          .
        </p>
      )}
      <ErrorText error={dryRun.error} />

      <div className="mb-6 grid gap-3 sm:grid-cols-3">
        <div className="rounded-xl border border-line bg-white px-4 py-3">
          <p className="text-xs font-medium text-slate-500">Automatic sending</p>
          <p className={`mt-1 font-semibold ${cfg.enabled ? 'text-emerald-700' : 'text-slate-500'}`}>
            {cfg.enabled ? 'On' : 'Off'}
          </p>
          {!cfg.enabled && (
            <button onClick={() => setSettingsOpen(true)} className="text-xs text-slate-500 underline">
              Turn on in Settings
            </button>
          )}
        </div>
        <div className="rounded-xl border border-line bg-white px-4 py-3">
          <p className="text-xs font-medium text-slate-500">Next run</p>
          <p className="mt-1 font-semibold text-slate-900">
            {state.next_run_at ? nextRunLabel(state.next_run_at) : '—'}
          </p>
        </div>
        <div className="rounded-xl border border-line bg-white px-4 py-3">
          <p className="text-xs font-medium text-slate-500">Last run</p>
          <p className="mt-1 font-semibold text-slate-900" title={state.last_run_at ? formatDateTime(state.last_run_at) : ''}>
            {state.last_run_at ? timeAgo(state.last_run_at) : 'Never'}
          </p>
          {state.last_run_summary && <p className="text-xs text-muted">{state.last_run_summary}</p>}
        </div>
      </div>

      <div className="mb-4 flex gap-1 border-b border-line">
        {(
          [
            ['customers', 'Customers'],
            ['sent', 'Sent'],
          ] as const
        ).map(([value, label]) => (
          <button
            key={value}
            onClick={() => setTab(value)}
            className={`-mb-px border-b-2 px-3 py-2 text-sm font-medium ${
              tab === value ? 'border-slate-900 text-slate-900' : 'border-transparent text-slate-500 hover:text-slate-800'
            }`}
          >
            {label}
          </button>
        ))}
      </div>

      {tab === 'customers' ? (
        state.has_reseller_key ? (
          <Customers ws={ws} steps={cfg.days_before} />
        ) : null
      ) : (
        <Sent ws={ws} />
      )}

      {settingsOpen && <ReminderSettingsModal ws={ws} state={state} open onClose={() => setSettingsOpen(false)} />}
      {preview && <RunModal ws={ws} preview={preview} onClose={() => setPreview(null)} />}
    </div>
  );
}
