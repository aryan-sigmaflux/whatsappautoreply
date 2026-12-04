'use client';

import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Plus, Send, Settings2, X } from 'lucide-react';
import { useState } from 'react';
import { endpoints, stepLabel, type ReminderConfig, type ReminderState, type Workspace } from '@/lib/api';
import { Button, ErrorText, Field, Input, Modal, Toggle } from './ui';

const DEFAULTS: Pick<ReminderConfig, 'days_before' | 'body_params'> = {
  days_before: [15, 7, 1, 0],
  body_params: ['{{name}}', '{{expiry_date}}'],
};

const VARIABLE_HINT: Record<string, string> = {
  '{{name}}': 'customer name',
  '{{expiry_date}}': 'e.g. 02 Nov 2026',
  '{{days_left}}': 'e.g. 7',
  '{{plan}}': 'e.g. Basic Annual',
  '{{phone}}': 'their number',
};

export function ReminderSettingsModal({
  ws,
  state,
  open,
  onClose,
}: {
  ws: Workspace;
  state: ReminderState;
  open: boolean;
  onClose: () => void;
}) {
  const qc = useQueryClient();
  const [cfg, setCfg] = useState<ReminderConfig>(state.config);
  const [newDay, setNewDay] = useState('');
  const [testTo, setTestTo] = useState('');
  const set = <K extends keyof ReminderConfig>(k: K, v: ReminderConfig[K]) => setCfg((c) => ({ ...c, [k]: v }));

  const save = useMutation({
    mutationFn: () => endpoints.saveReminderConfig(ws.id, cfg),
    onSuccess: (next) => {
      qc.setQueryData(['reminders', ws.id], next);
      qc.invalidateQueries({ queryKey: ['reminder-customers', ws.id] });
      onClose();
    },
  });
  const test = useMutation({ mutationFn: () => endpoints.testReminder(ws.id, testTo, cfg) });

  const addDay = () => {
    const n = Number(newDay);
    if (newDay.trim() === '' || !Number.isInteger(n) || n < 0 || n > 365) return;
    set('days_before', [...new Set([...cfg.days_before, n])].sort((a, b) => b - a));
    setNewDay('');
  };

  const setParam = (i: number, v: string) => set('body_params', cfg.body_params.map((p, j) => (j === i ? v : p)));

  return (
    <Modal
      open={open}
      onClose={onClose}
      wide
      icon={<Settings2 className="size-5" />}
      title="Reminder settings"
      subtitle="When renewal reminders go out and which template they use"
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button loading={save.isPending} disabled={!cfg.days_before.length} onClick={() => save.mutate()}>
            Save
          </Button>
        </>
      }
    >
      <div className="space-y-6">
        <div className="flex items-start justify-between gap-4 rounded-xl border border-line p-4">
          <div>
            <p className="font-medium text-slate-900">Send reminders automatically</p>
            <p className="text-sm text-muted">
              Once a day at the time below. Off: nothing is sent unless you press Run now.
            </p>
          </div>
          <Toggle checked={cfg.enabled} onChange={(v) => set('enabled', v)} label="Send reminders automatically" />
        </div>

        <section className="space-y-3">
          <h3 className="text-sm font-semibold text-slate-900">Schedule</h3>
          <Field
            label="Days before expiry"
            hint={
              <>
                One reminder per step. 0 = on the expiry day. A customer who joins late, or a day the server missed,
                gets the step they are in at the next run.{' '}
                <button type="button" className="underline" onClick={() => set('days_before', DEFAULTS.days_before)}>
                  Reset to 15, 7, 1, 0
                </button>
              </>
            }
          >
            <div className="flex flex-wrap items-center gap-2">
              {cfg.days_before.map((d) => (
                <span
                  key={d}
                  className="inline-flex items-center gap-1 rounded-full bg-slate-100 py-1 pr-1 pl-3 text-sm text-slate-800 ring-1 ring-slate-200"
                >
                  {stepLabel(d)}
                  <button
                    type="button"
                    onClick={() => set('days_before', cfg.days_before.filter((x) => x !== d))}
                    className="rounded-full p-0.5 text-slate-400 hover:bg-slate-200 hover:text-slate-700"
                    aria-label={`Remove ${stepLabel(d)}`}
                  >
                    <X className="size-3.5" />
                  </button>
                </span>
              ))}
              <span className="inline-flex items-center gap-1">
                <Input
                  type="number"
                  min={0}
                  max={365}
                  value={newDay}
                  onChange={(e) => setNewDay(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') {
                      e.preventDefault();
                      addDay();
                    }
                  }}
                  placeholder="Days"
                  className="w-20 py-1"
                />
                <Button type="button" variant="secondary" className="px-2 py-1" onClick={addDay} aria-label="Add step">
                  <Plus className="size-4" />
                </Button>
              </span>
            </div>
          </Field>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Send time (IST)" required>
              <Input type="time" value={cfg.send_time} onChange={(e) => set('send_time', e.target.value)} />
            </Field>
            <Field label="Who gets them">
              <label className="flex items-center gap-2 py-2 text-sm text-slate-700">
                <input
                  type="checkbox"
                  className="size-4 accent-slate-800"
                  checked={cfg.include_free}
                  onChange={(e) => set('include_free', e.target.checked)}
                />
                Also remind accounts on the Free plan
              </label>
            </Field>
          </div>
        </section>

        <section className="space-y-3">
          <h3 className="text-sm font-semibold text-slate-900">Template</h3>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Template name" required hint="Approved in GetGabs">
              <Input value={cfg.template_name} onChange={(e) => set('template_name', e.target.value)} />
            </Field>
            <Field label="Language code" required>
              <Input value={cfg.language} onChange={(e) => set('language', e.target.value)} placeholder="en_US" />
            </Field>
            <Field label="Sender number" required hint="With country code, digits only">
              <Input value={cfg.sender} onChange={(e) => set('sender', e.target.value)} placeholder="919082583422" />
            </Field>
            <Field
              label="Campaign ID"
              hint={
                <a
                  href="https://getgabs.com/blogs/how-to-get-campaign-id-on-getgabs-to-send-template-messages-via-api/"
                  target="_blank"
                  rel="noreferrer"
                  className="underline"
                >
                  Where to find it
                </a>
              }
            >
              <Input value={cfg.campaign_id} onChange={(e) => set('campaign_id', e.target.value)} />
            </Field>
          </div>

          <Field
            label="Template variables"
            hint={
              <>
                In order: the first fills {'{{1}}'} in the template, the second {'{{2}}'}, and so on. Use{' '}
                {state.variables.map((v, i) => (
                  <span key={v}>
                    <code className="rounded bg-slate-100 px-1">{v}</code> ({VARIABLE_HINT[v] ?? v})
                    {i < state.variables.length - 1 ? ', ' : '.'}
                  </span>
                ))}
              </>
            }
          >
            <div className="space-y-2">
              {cfg.body_params.map((p, i) => (
                <div key={i} className="flex items-center gap-2">
                  <span className="w-10 shrink-0 text-sm text-slate-500">{`{{${i + 1}}}`}</span>
                  <Input value={p} onChange={(e) => setParam(i, e.target.value)} />
                  <select
                    value=""
                    onChange={(e) => e.target.value && setParam(i, p + e.target.value)}
                    className="w-28 shrink-0 rounded-lg border border-line bg-white px-2 py-2 text-sm"
                    aria-label="Insert a variable"
                  >
                    <option value="">Insert…</option>
                    {state.variables.map((v) => (
                      <option key={v} value={v}>
                        {v}
                      </option>
                    ))}
                  </select>
                  <button
                    type="button"
                    onClick={() => set('body_params', cfg.body_params.filter((_, j) => j !== i))}
                    className="rounded-md p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700"
                    aria-label="Remove variable"
                  >
                    <X className="size-4" />
                  </button>
                </div>
              ))}
              <Button
                type="button"
                variant="secondary"
                className="py-1.5"
                onClick={() => set('body_params', [...cfg.body_params, ''])}
              >
                <Plus className="size-4" /> Add variable
              </Button>
            </div>
          </Field>
        </section>

        <section className="space-y-2 rounded-xl bg-slate-50 p-4">
          <h3 className="text-sm font-semibold text-slate-900">Send a test</h3>
          <p className="text-sm text-muted">
            Sends this template (as set above, even unsaved) to one number, with &quot;Test&quot; as the name and an expiry
            date {cfg.days_before[0] ?? 0} days from today.
          </p>
          <div className="flex gap-2">
            <Input value={testTo} onChange={(e) => setTestTo(e.target.value)} placeholder="919876543210" />
            <Button
              variant="secondary"
              loading={test.isPending}
              disabled={testTo.replace(/\D/g, '').length < 6}
              onClick={() => test.mutate()}
            >
              <Send className="size-4" /> Send test
            </Button>
          </div>
          {test.isSuccess && (
            <p className="text-sm text-emerald-700">Sent, with variables: {test.data.params.join(' · ') || '(none)'}</p>
          )}
          <ErrorText error={test.error} />
        </section>

        <ErrorText error={save.error} />
      </div>
    </Modal>
  );
}
