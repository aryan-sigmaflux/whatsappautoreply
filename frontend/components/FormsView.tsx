'use client';

import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { ClipboardList, Info, Pencil, Plus, Send, Trash2 } from 'lucide-react';
import { useState } from 'react';
import { endpoints, timeAgo, type WhatsAppForm, type Workspace } from '@/lib/api';
import { Button, ErrorText, Field, Input, Modal, Spinner } from './ui';

/** Add or edit one form. */
function FormModal({
  ws,
  form,
  open,
  onClose,
}: {
  ws: Workspace;
  /** null = add a new form */
  form: WhatsAppForm | null;
  open: boolean;
  onClose: () => void;
}) {
  const qc = useQueryClient();
  const [name, setName] = useState(form?.name ?? '');
  const [flowId, setFlowId] = useState(form?.flow_id ?? '');
  const [screen, setScreen] = useState(form?.screen ?? '');
  const save = useMutation({
    mutationFn: () => {
      const body = { name: name.trim(), flow_id: flowId.trim(), screen: screen.trim() || null };
      return form ? endpoints.updateForm(ws.id, form.id, body) : endpoints.createForm(ws.id, body);
    },
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ['forms', ws.id] });
      onClose();
    },
  });
  const idOk = /^\d+$/.test(flowId.trim());
  const ready = !!name.trim() && idOk;
  return (
    <Modal
      open={open}
      onClose={onClose}
      title={form ? `Edit ${form.name}` : 'Add a WhatsApp form'}
      subtitle="A WhatsApp Flow that is published in this GetGabs account."
      icon={<ClipboardList className="size-4" />}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Cancel
          </Button>
          <Button onClick={() => save.mutate()} loading={save.isPending} disabled={!ready}>
            {form ? 'Save' : 'Add form'}
          </Button>
        </>
      }
    >
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (ready) save.mutate();
        }}
      >
        <Field label="Name" required hint="Only for you, to pick it from a list.">
          <Input autoFocus value={name} onChange={(e) => setName(e.target.value)} placeholder="Used Car" />
        </Field>
        <Field
          label="Flow ID"
          required
          hint={flowId.trim() && !idOk ? 'The Flow ID is a number, e.g. 1304845874860945' : 'The long number WhatsApp gives the flow.'}
        >
          <Input inputMode="numeric" value={flowId} onChange={(e) => setFlowId(e.target.value)} placeholder="1304845874860945" className="font-mono" />
        </Field>
        <Field label="First screen ID" hint="Optional. Leave empty to open the flow's first screen.">
          <Input value={screen} onChange={(e) => setScreen(e.target.value)} placeholder="e.g. WELCOME_SCREEN" className="font-mono" />
        </Field>
        {form && form.used_by.length > 0 && (
          <p className="rounded-lg bg-amber-50 px-3 py-2 text-xs text-amber-800">
            Triggers and flow steps keep the Flow ID and screen they were set up with. After changing them here, open each
            one ({form.used_by.join(', ')}) and pick the form again.
          </p>
        )}
        <ErrorText error={save.error} />
      </form>
    </Modal>
  );
}

/** Send the form to a phone, to check WhatsApp opens it. */
function TestModal({ ws, form, onClose }: { ws: Workspace; form: WhatsAppForm; onClose: () => void }) {
  const [to, setTo] = useState('');
  const test = useMutation({ mutationFn: () => endpoints.testForm(ws.id, form.id, to) });
  const ready = to.replace(/\D/g, '').length >= 6;
  return (
    <Modal
      open
      onClose={onClose}
      title={`Send a test of ${form.name}`}
      subtitle="Sends this form as a WhatsApp message, so you can check it opens."
      icon={<Send className="size-4" />}
      footer={
        <>
          <Button variant="secondary" onClick={onClose}>
            Close
          </Button>
          <Button onClick={() => test.mutate()} loading={test.isPending} disabled={!ready}>
            <Send className="size-4" /> Send test
          </Button>
        </>
      }
    >
      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          if (ready) test.mutate();
        }}
      >
        <Field label="WhatsApp number" hint="With country code. It must have messaged this account in the last 24 hours.">
          <Input autoFocus inputMode="tel" value={to} onChange={(e) => setTo(e.target.value)} placeholder="91 98765 43210" />
        </Field>
        {test.isSuccess && (
          <p className="rounded-lg bg-emerald-50 px-3 py-2 text-sm text-emerald-800">
            Sent. On that phone, tap <span className="font-medium">Open form</span>. If WhatsApp can&apos;t open it, check the
            Flow ID, that the flow is Published, and the screen ID.
          </p>
        )}
        <ErrorText error={test.error} />
      </form>
    </Modal>
  );
}

export function FormsView({ ws }: { ws: Workspace }) {
  const qc = useQueryClient();
  const key = ['forms', ws.id];
  const { data, isLoading, error } = useQuery({ queryKey: key, queryFn: () => endpoints.forms(ws.id) });
  // undefined = closed, null = adding a new one
  const [editing, setEditing] = useState<WhatsAppForm | null | undefined>(undefined);
  const [testing, setTesting] = useState<WhatsAppForm | null>(null);
  const [deleting, setDeleting] = useState<WhatsAppForm | null>(null);
  const remove = useMutation({
    mutationFn: (f: WhatsAppForm) => endpoints.deleteForm(ws.id, f.id),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: key });
      setDeleting(null);
    },
  });

  return (
    <div className="mx-auto max-w-7xl px-4 py-8 sm:px-8">
      <div className="mb-6 flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-semibold text-slate-900">WhatsApp Forms</h1>
          <p className="mt-1 text-sm text-muted">
            WhatsApp Flows (forms that open inside WhatsApp) published in this GetGabs account. Add one here, then send it from
            Auto Reply or a Flow Builder step.
          </p>
        </div>
        <Button onClick={() => setEditing(null)}>
          <Plus className="size-4" /> Add form
        </Button>
      </div>

      <div className="mb-6 flex gap-3 rounded-2xl border border-indigo-200 bg-indigo-50/60 px-5 py-4 text-sm text-indigo-900">
        <Info className="mt-0.5 size-4 shrink-0 text-indigo-500" />
        <div className="space-y-1">
          <p>
            WhatsApp doesn&apos;t let this app read your flows, so add each one by its <span className="font-medium">Flow ID</span>.
            You can copy it from the flow in Meta&apos;s WhatsApp Manager (Account tools → Flows). Only Published flows reach
            customers.
          </p>
          <p className="text-indigo-700">Use Send test to check a form opens before using it in a reply.</p>
        </div>
      </div>

      <div className="rounded-2xl border border-line bg-white">
        {isLoading ? (
          <Spinner />
        ) : error ? (
          <div className="p-4">
            <ErrorText error={error} />
          </div>
        ) : !data?.length ? (
          <div className="px-6 py-16 text-center">
            <ClipboardList className="mx-auto size-8 text-slate-400" />
            <p className="mt-3 font-medium text-slate-800">No forms yet</p>
            <p className="mt-1 text-sm text-muted">Add a published WhatsApp Flow by its Flow ID.</p>
            <Button className="mt-5" onClick={() => setEditing(null)}>
              <Plus className="size-4" /> Add form
            </Button>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full min-w-[760px] text-left">
              <thead className="border-b border-line bg-slate-50/60 text-sm text-slate-600">
                <tr>
                  <th className="px-5 py-3.5 font-medium">Form</th>
                  <th className="px-3 py-3.5 font-medium">Flow ID</th>
                  <th className="px-3 py-3.5 font-medium">Opens on</th>
                  <th className="px-3 py-3.5 font-medium">Used by</th>
                  <th className="px-3 py-3.5 font-medium">Added</th>
                  <th className="px-5 py-3.5 text-right font-medium">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {data.map((f) => (
                  <tr key={f.id} className="hover:bg-slate-50/50">
                    <td className="px-5 py-3.5">
                      <span className="flex items-center gap-3">
                        <span className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-emerald-50 text-emerald-600">
                          <ClipboardList className="size-4" />
                        </span>
                        <span className="font-medium text-slate-900">{f.name}</span>
                      </span>
                    </td>
                    <td className="px-3 py-3.5 font-mono text-sm text-slate-700">{f.flow_id}</td>
                    <td className="px-3 py-3.5 text-sm text-slate-600">
                      {f.screen ? <span className="font-mono">{f.screen}</span> : <span className="text-muted">First screen</span>}
                    </td>
                    <td className="max-w-64 px-3 py-3.5 text-sm">
                      {f.used_by.length ? (
                        <span className="line-clamp-2 text-slate-700">{f.used_by.join(', ')}</span>
                      ) : (
                        <span className="text-muted">Not used yet</span>
                      )}
                    </td>
                    <td className="px-3 py-3.5 text-sm text-slate-600">{timeAgo(f.created_at)}</td>
                    <td className="px-5 py-3.5">
                      <div className="flex justify-end gap-1">
                        <button onClick={() => setTesting(f)} className="rounded-md p-2 text-slate-600 hover:bg-slate-100" title="Send test">
                          <Send className="size-4" />
                        </button>
                        <button onClick={() => setEditing(f)} className="rounded-md p-2 text-slate-600 hover:bg-slate-100" title="Edit">
                          <Pencil className="size-4" />
                        </button>
                        <button onClick={() => setDeleting(f)} className="rounded-md p-2 text-red-500 hover:bg-red-50" title="Delete">
                          <Trash2 className="size-4" />
                        </button>
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>

      {editing !== undefined && (
        <FormModal key={editing?.id ?? 'new'} ws={ws} form={editing} open onClose={() => setEditing(undefined)} />
      )}
      {testing && <TestModal ws={ws} form={testing} onClose={() => setTesting(null)} />}
      <Modal
        open={!!deleting}
        onClose={() => {
          setDeleting(null);
          remove.reset();
        }}
        title={`Delete ${deleting?.name ?? 'form'}?`}
        subtitle={
          deleting?.used_by.length
            ? `${deleting.used_by.join(', ')} will keep sending it; they keep their own copy of the Flow ID.`
            : 'It is removed from this list only. The flow itself stays in WhatsApp.'
        }
        footer={
          <>
            <Button variant="secondary" onClick={() => setDeleting(null)}>
              Cancel
            </Button>
            <Button variant="danger" loading={remove.isPending} onClick={() => deleting && remove.mutate(deleting)}>
              Delete
            </Button>
          </>
        }
      >
        <ErrorText error={remove.error} />
      </Modal>
    </div>
  );
}
