import { useSession } from '@/store/session';

export const API_URL = (process.env.NEXT_PUBLIC_API_URL ?? 'http://localhost:8010').replace(/\/$/, '');

// ── Types ──────────────────────────────────────────

export type User = { id: string; email: string; name: string };

export type Workspace = {
  id: string;
  name: string;
  is_active: boolean;
  /** This account sends renewal reminders, so it gets the Reminders tab. */
  has_reminders: boolean;
  has_api_key: boolean;
  api_key_masked: string | null;
  webhook_url: string;
  last_webhook_at: string | null;
  created_at: string;
};

export type MatchType = 'equals' | 'contains' | 'any';
export type ResponseType = 'text' | 'file' | 'quick_reply' | 'cta_url' | 'list' | 'location' | 'flow' | 'whatsapp_form';
export type MediaType = 'image' | 'video' | 'audio' | 'document';

export type Header = {
  type: 'none' | 'text' | 'image' | 'video' | 'document';
  text?: string;
  url?: string;
  filename?: string;
};

export type TextResponse = { body: string };
export type FileResponse = { media_type: MediaType; url: string; filename?: string; caption?: string };
export type QuickReplyResponse = {
  header?: Header;
  body: string;
  footer?: string;
  buttons: { id: string; title: string }[];
};
export type CtaUrlResponse = { header?: Header; body: string; footer?: string; display_text: string; url: string };
export type ListResponse = {
  header_text?: string;
  body: string;
  footer?: string;
  button_text: string;
  sections: { title: string; rows: { id: string; title: string; description?: string }[] }[];
};
export type LocationResponse = { latitude: number | string; longitude: number | string; name?: string; address?: string };
export type FlowRefResponse = { flow_id: string };
/** Sends a WhatsApp Flow (Meta's in-chat form). flow_id is Meta's id, copied from the WhatsApp Forms tab. */
export type WhatsAppFormResponse = {
  flow_id: string;
  flow_name?: string;
  screen?: string;
  header?: Header;
  body: string;
  footer?: string;
  button_text: string;
};

export type AnyResponse =
  | TextResponse
  | FileResponse
  | QuickReplyResponse
  | CtaUrlResponse
  | ListResponse
  | LocationResponse
  | FlowRefResponse
  | WhatsAppFormResponse;

export type Trigger = {
  id: string;
  name: string;
  match_type: MatchType;
  keywords: string[];
  source: string | null;
  response_type: ResponseType;
  response: AnyResponse;
  is_active: boolean;
  created_at: string;
  updated_at: string;
  created_by: User | null;
  updated_by: User | null;
};

export type TriggerInput = Omit<Trigger, 'id' | 'created_at' | 'updated_at' | 'created_by' | 'updated_by'>;

export type TryResult = { trigger: Trigger | null; matched_keyword: string | null; reason: string };

// Flows — graph is stored in React Flow's own shape. See backend app/services/flows.py.
export type FlowNodeType = 'start' | 'send' | 'buttons' | 'list' | 'question' | 'form';
export type SendType = 'text' | 'file' | 'cta_url' | 'location';
export type QuestionCase = { id: string; match_type: 'equals' | 'contains'; keywords: string[] };
export type FlowNodeData = {
  response_type?: SendType; // send
  response?: AnyResponse; // send, buttons (QuickReplyResponse), list (ListResponse), form (WhatsAppFormResponse)
  body?: string; // question
  cases?: QuestionCase[]; // question
};
export type FlowGraphNode = { id: string; type: FlowNodeType; position: { x: number; y: number }; data: FlowNodeData };
export type FlowGraphEdge = { id: string; source: string; target: string; sourceHandle?: string | null };
export type FlowGraph = { nodes: FlowGraphNode[]; edges: FlowGraphEdge[] };
export type FlowStatus = 'active' | 'draft';

export type FlowSummary = {
  id: string;
  name: string;
  description: string | null;
  status: FlowStatus;
  node_count: number;
  triggers: { id: string; name: string; match_type: MatchType; keywords: string[]; is_active: boolean }[];
  created_at: string;
  updated_at: string;
  created_by: User | null;
  updated_by: User | null;
};
export type Flow = FlowSummary & { graph: FlowGraph };

export type SimulateResult = {
  outputs: { node_id: string; response_type: ResponseType; response: AnyResponse }[];
  waiting_node_id: string | null;
  note: string | null;
};

/** A WhatsApp Flow published in the GetGabs account, added in the WhatsApp Forms tab. */
export type WhatsAppForm = {
  id: string;
  name: string;
  /** Meta's id for the flow */
  flow_id: string;
  /** The screen it opens on; null = the flow's first screen */
  screen: string | null;
  /** "Trigger: X" / "Flow: Y" */
  used_by: string[];
  created_at: string;
  updated_at: string;
};
export type WhatsAppFormInput = { name: string; flow_id: string; screen: string | null };
/** A submitted form, as logged in the Chats tab. */
export type FormAnswers = { flow_name?: string; flow_id?: string | null; answers?: { label: string; value: string }[] };

export type Chat = {
  id: number;
  contact: string;
  name: string;
  last_inbound_at: string | null;
  last_message_at: string;
  last_preview: string;
  /** The contact wrote in the last 24 hours, so a message can be sent by hand. */
  window_open: boolean;
  window_closes_at: string | null;
};
export type ChatMessage = {
  id: number;
  direction: 'in' | 'out';
  /** in: text | button | media | form; out: a reply type */
  kind: string;
  content: Record<string, unknown>;
  sent_by: string | null;
  error: string | null;
  created_at: string;
};
export type LogStatus = 'received' | 'duplicate' | 'outbound' | 'paused' | 'unreadable';
/** One request GetGabs sent to the webhook URL, as received. */
export type WebhookLog = {
  id: number;
  contact: string;
  name: string;
  message_type: string;
  /** The text we matched on (a tapped button's title, empty for media). */
  text: string;
  payload: Record<string, unknown>;
  status: LogStatus;
  /** What happened; null while a received message is still being handled. */
  result: string | null;
  created_at: string;
};
// Reminders: renewal templates for reseller customers (one workspace only).
export type ReminderConfig = {
  enabled: boolean;
  /** Days before expiry, largest first; 0 = the expiry day. */
  days_before: number[];
  /** HH:MM, IST */
  send_time: string;
  template_name: string;
  language: string;
  sender: string;
  campaign_id: string;
  /** The template's body variables {{1}}, {{2}}, ... in order. */
  body_params: string[];
  include_free: boolean;
};
export type ReminderState = {
  config: ReminderConfig;
  has_reseller_key: boolean;
  has_api_key: boolean;
  last_run_at: string | null;
  last_run_summary: string | null;
  next_run_at: string | null;
  variables: string[];
};
export type ReminderCustomer = {
  id: number;
  name: string;
  phone: string;
  email: string;
  plan: string;
  is_paid: boolean;
  expires_at: string | null;
  is_expired: boolean;
  days_left: number | null;
  /** The step due now and not sent yet. */
  due_step: number | null;
  /** Why this customer is never reminded. */
  skip_reason: string | null;
  sent_steps: number[];
};
export type ReminderSendStatus = 'sending' | 'sent' | 'failed';
export type ReminderSend = {
  id: number;
  customer_id: number;
  name: string;
  phone: string;
  plan: string;
  expires_at: string;
  days_before: number;
  status: ReminderSendStatus;
  attempts: number;
  error: string | null;
  sent_by: string;
  created_at: string;
  updated_at: string;
};
export type ReminderRun = {
  dry_run: boolean;
  customers: number;
  planned: { customer_id: number; name: string; phone: string; expires_at: string; days_left: number; step: number; params: string[] }[];
  sent: number;
  failed: number;
  summary: string;
};

export type ChatSend = { response_type: 'text'; response: TextResponse } | { response_type: 'file'; response: FileResponse };

// ── Fetch ──────────────────────────────────────────

export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}

function errorMessage(body: unknown): string {
  const detail = (body as { detail?: unknown })?.detail;
  if (typeof detail === 'string') return detail;
  // FastAPI validation errors: [{loc, msg}, ...]
  if (Array.isArray(detail) && detail.length) {
    return detail.map((d) => String(d.msg ?? '').replace(/^Value error, /, '')).join('. ');
  }
  return 'Something went wrong';
}

export async function api<T>(path: string, options: RequestInit = {}): Promise<T> {
  const token = useSession.getState().token;
  const headers: Record<string, string> = {
    ...(options.body instanceof FormData ? {} : { 'Content-Type': 'application/json' }),
    ...(options.headers as Record<string, string>),
  };
  if (token) headers.Authorization = `Bearer ${token}`;

  let res: Response;
  try {
    res = await fetch(`${API_URL}${path}`, { ...options, headers });
  } catch {
    throw new ApiError(0, 'Could not reach the server');
  }

  if (res.status === 401 && token) {
    useSession.getState().logout();
  }
  if (!res.ok) {
    const body = await res.json().catch(() => ({}));
    throw new ApiError(res.status, errorMessage(body));
  }
  if (res.status === 204) return undefined as T;
  return res.json();
}

export const json = (body: unknown, method = 'POST'): RequestInit => ({ method, body: JSON.stringify(body) });

// ── Endpoints ──────────────────────────────────────

export const endpoints = {
  login: (email: string, password: string) =>
    api<{ access_token: string; user: User }>('/api/auth/login', json({ email, password })),

  workspaces: () => api<Workspace[]>('/api/workspaces'),
  createWorkspace: (body: { name: string; api_key?: string | null; is_active?: boolean }) =>
    api<Workspace>('/api/workspaces', json(body)),
  updateWorkspace: (id: string, body: { name: string; api_key?: string | null; is_active: boolean }) =>
    api<Workspace>(`/api/workspaces/${id}`, json(body, 'PUT')),
  deleteWorkspace: (id: string) => api<void>(`/api/workspaces/${id}`, { method: 'DELETE' }),
  rotateWebhook: (id: string) => api<Workspace>(`/api/workspaces/${id}/rotate-webhook`, { method: 'POST' }),
  testSend: (id: string, to: string, text: string) =>
    api<{ ok: boolean }>(`/api/workspaces/${id}/test-send`, json({ to, text })),

  triggers: (ws: string) => api<Trigger[]>(`/api/workspaces/${ws}/triggers`),
  trigger: (ws: string, id: string) => api<Trigger>(`/api/workspaces/${ws}/triggers/${id}`),
  createTrigger: (ws: string, body: TriggerInput) => api<Trigger>(`/api/workspaces/${ws}/triggers`, json(body)),
  updateTrigger: (ws: string, id: string, body: TriggerInput) =>
    api<Trigger>(`/api/workspaces/${ws}/triggers/${id}`, json(body, 'PUT')),
  setTriggerStatus: (ws: string, id: string, is_active: boolean) =>
    api<Trigger>(`/api/workspaces/${ws}/triggers/${id}/status`, json({ is_active }, 'PATCH')),
  deleteTrigger: (ws: string, id: string) => api<void>(`/api/workspaces/${ws}/triggers/${id}`, { method: 'DELETE' }),
  bulkDeleteTriggers: (ws: string, ids: string[]) =>
    api<void>(`/api/workspaces/${ws}/triggers/bulk-delete`, json({ ids })),
  tryMessage: (ws: string, body: { message: string; message_type: 'text' | 'button' | 'media'; source?: string }) =>
    api<TryResult>(`/api/workspaces/${ws}/triggers/try`, json(body)),

  flows: (ws: string) => api<FlowSummary[]>(`/api/workspaces/${ws}/flows`),
  flow: (ws: string, id: string) => api<Flow>(`/api/workspaces/${ws}/flows/${id}`),
  createFlow: (ws: string, body: { name: string; description?: string }) =>
    api<Flow>(`/api/workspaces/${ws}/flows`, json(body)),
  importFlow: (ws: string, body: { name: string; description?: string | null; graph: FlowGraph }) =>
    api<Flow>(`/api/workspaces/${ws}/flows/import`, json(body)),
  saveFlow: (ws: string, id: string, body: { name: string; description: string | null; status: FlowStatus; graph: FlowGraph }) =>
    api<Flow>(`/api/workspaces/${ws}/flows/${id}`, json(body, 'PUT')),
  duplicateFlow: (ws: string, id: string) => api<Flow>(`/api/workspaces/${ws}/flows/${id}/duplicate`, { method: 'POST' }),
  deleteFlow: (ws: string, id: string) => api<void>(`/api/workspaces/${ws}/flows/${id}`, { method: 'DELETE' }),
  simulateFlow: (
    ws: string,
    id: string,
    body: { graph: FlowGraph; waiting_node_id: string | null; message: string; option_id?: string | null; submitted_node_id?: string | null },
  ) =>
    api<SimulateResult>(`/api/workspaces/${ws}/flows/${id}/simulate`, json(body)),

  forms: (ws: string) => api<WhatsAppForm[]>(`/api/workspaces/${ws}/forms`),
  createForm: (ws: string, body: WhatsAppFormInput) => api<WhatsAppForm>(`/api/workspaces/${ws}/forms`, json(body)),
  updateForm: (ws: string, id: string, body: WhatsAppFormInput) =>
    api<WhatsAppForm>(`/api/workspaces/${ws}/forms/${id}`, json(body, 'PUT')),
  deleteForm: (ws: string, id: string) => api<void>(`/api/workspaces/${ws}/forms/${id}`, { method: 'DELETE' }),
  testForm: (ws: string, id: string, to: string) => api<{ ok: boolean }>(`/api/workspaces/${ws}/forms/${id}/test`, json({ to })),

  chats: (ws: string, q = '') => api<Chat[]>(`/api/workspaces/${ws}/chats?q=${encodeURIComponent(q)}`),
  chat: (ws: string, id: number) => api<{ chat: Chat; messages: ChatMessage[] }>(`/api/workspaces/${ws}/chats/${id}`),
  sendChatMessage: (ws: string, id: number, body: ChatSend) =>
    api<ChatMessage>(`/api/workspaces/${ws}/chats/${id}/messages`, json(body)),

  logs: (
    ws: string,
    params: { q?: string; status?: string; text?: string; before?: number | null; limit?: number } = {},
  ) => {
    const search = new URLSearchParams();
    if (params.q) search.set('q', params.q);
    if (params.status) search.set('status', params.status);
    if (params.text) search.set('text', params.text);
    if (params.before) search.set('before', String(params.before));
    if (params.limit) search.set('limit', String(params.limit));
    return api<WebhookLog[]>(`/api/workspaces/${ws}/logs?${search}`);
  },

  reminders: (ws: string) => api<ReminderState>(`/api/workspaces/${ws}/reminders`),
  saveReminderConfig: (ws: string, config: ReminderConfig) =>
    api<ReminderState>(`/api/workspaces/${ws}/reminders/config`, json(config, 'PUT')),
  reminderCustomers: (ws: string, fresh = false) =>
    api<ReminderCustomer[]>(`/api/workspaces/${ws}/reminders/customers${fresh ? '?fresh=true' : ''}`),
  reminderSends: (ws: string, params: { q?: string; before?: number | null; limit?: number } = {}) => {
    const search = new URLSearchParams();
    if (params.q) search.set('q', params.q);
    if (params.before) search.set('before', String(params.before));
    if (params.limit) search.set('limit', String(params.limit));
    return api<ReminderSend[]>(`/api/workspaces/${ws}/reminders/sends?${search}`);
  },
  runReminders: (ws: string, dry_run: boolean) => api<ReminderRun>(`/api/workspaces/${ws}/reminders/run`, json({ dry_run })),
  testReminder: (ws: string, to: string, config: ReminderConfig) =>
    api<{ ok: boolean; params: string[] }>(`/api/workspaces/${ws}/reminders/test`, json({ to, config })),

  upload: (ws: string, file: File) => {
    const form = new FormData();
    form.append('file', file);
    return api<{ url: string; filename: string; content_type: string | null; size: number }>(`/api/workspaces/${ws}/uploads`, {
      method: 'POST',
      body: form,
    });
  },
};

// ── Display helpers ────────────────────────────────

export const MATCH_LABEL: Record<MatchType, string> = {
  equals: 'Equals',
  contains: 'Contains',
  any: 'Any message',
};

export const RESPONSE_LABEL: Record<ResponseType, string> = {
  text: 'Text',
  file: 'File',
  quick_reply: 'Quick Reply',
  cta_url: 'CTA URL',
  list: 'List',
  location: 'Location',
  flow: 'Flow',
  whatsapp_form: 'WhatsApp Form',
};

/** "15 days before", "1 day before", "On expiry day" */
export function stepLabel(days: number): string {
  if (days === 0) return 'On expiry day';
  return `${days} day${days === 1 ? '' : 's'} before`;
}

export function timeAgo(iso: string): string {
  const s = (Date.now() - new Date(iso).getTime()) / 1000;
  if (s < 60) return 'just now';
  if (s < 3600) return `${Math.floor(s / 60)}m ago`;
  if (s < 86400) return `${Math.floor(s / 3600)}h ago`;
  return new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short' });
}

export function formatDate(iso: string): string {
  return new Date(iso).toLocaleDateString('en-GB');
}

export function formatDateTime(iso: string): string {
  return new Date(iso).toLocaleString('en-GB', { dateStyle: 'medium', timeStyle: 'short' });
}
