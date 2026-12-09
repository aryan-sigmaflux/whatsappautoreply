# Sigmaflux Auto Reply

Keyword auto-replies for WhatsApp numbers connected through **GetGabs**. GetGabs' own
auto-reply is unreliable, so GetGabs only forwards incoming messages to our webhook; we
match keywords and send the reply back through the GetGabs send API.

- Frontend: `https://webhook.sigmaflux.in` (Vercel, root directory `frontend/`)
- Backend: `https://api.webhook.sigmaflux.in` (Docker container on the VPS)
- Repo: `https://github.com/aryan-sigmaflux/whatsappautoreply` (branch `main`)
- Users are the Sigmaflux team. There is no signup; everyone sees every workspace.

## Layout

```
backend/                  FastAPI + async SQLAlchemy (asyncpg), Python 3.12
  app/main.py             app, CORS, create_all + admin seed on startup, /media static mount
  app/config.py           Settings from env / .env (see backend/.env.example)
  app/models.py           User, Workspace, Trigger, Flow, WhatsAppForm, Chat, ChatMessage, FlowSession, ProcessedMessage,
                          WebhookLog, ReminderSettings, ReminderSend
  app/schemas.py          Pydantic models, incl. one response model per reply type + WhatsApp limits
  app/security.py         bcrypt, JWT (PyJWT), Fernet encryption for GetGabs API keys
  app/deps.py             current_user, workspace_or_404
  app/routers/            auth, workspaces, triggers (+ /try), flows (+ /simulate, /import), forms (+ /test), chats, logs,
                          reminders, uploads, webhook
  app/services/matcher.py extract_text() + find_match(): all matching rules live here; also sender() and
                          extract_form() (WhatsApp Form submissions)
  app/services/getgabs.py build_message() (trigger -> GetGabs payload) + send() + send_template()
  app/services/flows.py   flow engine: pure functions (run, choose, next_target, clean_graph, prepare_import)
  app/services/conversation.py  what to send for one inbound message (flows + triggers)
  app/services/chats.py   Chats tab log: logging messages per contact, 24-hour window
  app/services/reseller.py  reseller API client (customers + plan expiry), read-only
  app/services/reminders.py renewal reminders: due steps, run(), daily scheduler task
  app/create_user.py      CLI: add a login / reset a password
frontend/                 Next.js 16 App Router, React 19, Tailwind 4, React Query, zustand
  lib/api.ts              types, fetch wrapper, all endpoint calls, labels
  store/session.ts        persisted token, user, selected workspaceId
  components/AppShell.tsx sidebar (Setup, Auto Reply, Flow Builder, WhatsApp Forms, Chats, Logs, Reminders*), workspace switcher, auth guard;
                          `bare` prop = no sidebar (used by the full-screen flow canvas)
  components/ResponseForm.tsx   per-reply-type forms + validation, shared by triggers and flow steps
  components/TriggerEditor.tsx  create/edit keyword trigger
  components/ResponsePreview.tsx WhatsApp-style preview
  components/TryMessageModal.tsx "Try a message" (dry run, sends nothing)
  components/ChatView.tsx      Chats tab: chat list, conversation, composer (text or file)
  components/LogView.tsx       Logs tab: every webhook request, status, result, raw payload
  components/FormsView.tsx     WhatsApp Forms tab (add by Flow ID, Send test)
  components/ReminderView.tsx  Reminders tab (customers, sent history, Run now); ReminderSettingsModal.tsx = settings
  components/flow/        Flow Builder: FlowBuilder (canvas, palette, save), nodes (step components,
                          handles, BuilderContext), NodeEditor (side panel), TestPanel (chat simulator),
                          ImportFlowModal (JSON upload + the sample file)
  app/setup, app/auto-reply, app/auto-reply/new, app/auto-reply/[id], app/flows, app/flows/[id], app/forms, app/chats, app/logs,
  app/reminders, app/login
screenshots/              GetGabs UI references (gitignored)
flow-json/                flow files ready for Import JSON (e.g. gt-auto.json)
```

## Core concepts

- **Workspace** = one GetGabs account. It stores the GetGabs API key (Fernet-encrypted with
  `ENCRYPTION_KEY`) and a random `webhook_token`. GetGabs payloads have no account id and no
  signature, so the URL `/webhook/{token}` is the only thing that routes a message to its
  workspace. "Generate new URL" rotates the token.
- **Trigger**: `match_type` is `equals | contains | any`, plus `keywords[]` and an optional
  `source` (matched against `referral_source_domain`, e.g. `facebook`). `response_type` is
  `text | file | quick_reply | cta_url | list | location | flow | whatsapp_form`, and `response` is JSONB validated
  by `RESPONSE_MODELS[response_type]`. A `flow` trigger's response is `{flow_id}` and starts that flow.
- **Matching** (`matcher.py`) ignores case and repeated whitespace. Priority: Equals >
  Contains > Any. Within a level, a source-restricted trigger beats an unrestricted one, then
  the longest Contains keyword, then the oldest trigger. Exactly one reply per message.
  - Contains is a plain substring match, so "pest" matches "pesticide".
- **Button/list taps** arrive with `message_text` as a JSON string. `extract_text()` matches
  on the tapped title, which lets triggers chain. Media messages give empty text, so only
  Any triggers fire for them.
- **`{{name}}`** in reply text is replaced with the payload's `profile_name`.

## Flows

- **Flow** = `graph` JSONB in React Flow's shape: `nodes [{id, type, position, data}]` and
  `edges [{id, source, sourceHandle, target}]`. `status` is `active | draft`; drafts never run.
- **Step types** (`services/flows.py` docstring has the exact `data` shapes):
  - `start`: exactly one, can't be deleted. Output `next`.
  - `send`: text, file, cta_url or location. Output `next`; chains straight on.
  - `buttons` (quick reply) and `list`: wait for a reply. One output per button/row id, plus `default`.
  - `question`: sends text and waits. One output per case (`equals`/`contains` keywords), plus `default`.
  - `form`: sends a WhatsApp Form and waits. Outputs `submitted` and `default` (typed text instead).
  - A step with nothing connected ends the flow. `MAX_STEPS = 25` stops loops of sending steps.
- **Choosing an option:** the reply's text equals a button/row title (or its id), or matches a
  case's keywords.
- **Tapping an older message:** a contact can scroll up and tap a button/row of any earlier
  message in the flow; the flow continues from that option. It is found by the option id
  WhatsApp sends back (`matcher.extract_tap`, `flows.option_by_id`, searched in every Active
  flow), or without an id by a title that is unique in the contact's flow (`option_by_title`).
  An older option with nothing connected falls through to the triggers, never to the waiting
  step's `default` path. Typed text only ever matches the waiting step.
- **FlowSession** (one row per workspace + contact) stores the waiting step. `node_id` is `""`
  once the path has finished; the row is kept so older taps still work. A non-flow trigger
  deletes it. It expires after 24 hours (`SESSION_HOURS`).
- **Saving:** a draft may be incomplete. Saving as Active runs `clean_graph(strict=True)`, which
  checks every step and requires the Trigger to be connected. Saving always drops connections
  to options that no longer exist.
- `nodeHandles` / `nodeProblem` in `components/flow/nodes.tsx` mirror the backend's handles and
  validation; keep the two in sync.
- A flow can't be deleted while a trigger uses it (409).
- `/flows/{id}/simulate` runs the unsaved canvas graph for the Test panel and sends nothing.
- **Import JSON** (Flow Builder → New Flow menu): the file is `{name, description?, graph: {nodes, edges}}`,
  the same graph shape the builder saves; the sample is the `SAMPLE` constant in `ImportFlowModal.tsx`.
  `POST /flows/import` (`flows.prepare_import`) gives every button/row/case a fresh id (taps are
  looked up by option id across all Active flows, so two imports must not share ids), checks
  every step like saving as Active, lays the flow out when any step has no `position`, and
  saves it as a Draft.
- **Export JSON** (download icon on each row of the Flow Builder list, `exportFlow` in `ImportFlowModal.tsx`)
  downloads a saved flow as `{name, description, graph}`, ready for Import JSON in any workspace.

## WhatsApp Forms (WhatsApp Flows)

- Meta's in-chat forms. Neither GetGabs' API nor Meta (no token) lets us list or read flows, so the
  **WhatsApp Forms tab** stores them by hand: `WhatsAppForm {name, flow_id (Meta's, digits), screen}`,
  unique per workspace. **Send test** (`POST /forms/{id}/test`) sends it, the only way to check an id.
- Reply type `whatsapp_form` (`WhatsAppFormResponse`): `flow_id`, `flow_name`, `screen`, header/body/footer,
  `button_text` (max 30). Triggers and `form` steps **copy** flow_id/screen when the form is picked,
  so editing or deleting a form in the tab never changes what they send (the tab shows `used_by`).
- Sent as `interactive.type = "flow"`, `flow_message_version "3"`, `flow_action "navigate"`; a screen
  adds `flow_action_payload {screen}`, no screen lets WhatsApp open the first entry screen.
- **Submissions** (`matcher.extract_form`) come as GetGabs' form webhook `{userInfo {receiver,
  profile_name}, flow_id, flow_name, targetedMsgId, data [{field: [answers]}]}` (no message_id or
  direction) or as Meta's `nfm_reply` inside `message_text`. Both dedupe on `form:{targeted msg id}`.
  A submission never fires keyword triggers: it follows the `submitted` path of the contact's waiting
  `form` step (or the only step in their flow that sends that form), else it is only logged. Answers
  show in Chats (`kind = "form"`). Field names are Meta's raw keys; we can't read the flow's labels.
- Not built: saving answers as variables, a no-response timeout.

## Webhook flow (`routers/webhook.py`)

GetGabs treats anything except a fast 200 as a failure and retries. The handler:
1. Looks up the workspace by token (unknown token → 404) and sets `last_webhook_at`.
2. Inserts `(workspace_id, message_id)` into `processed_messages` with ON CONFLICT DO
   NOTHING. A duplicate means a retry and is ignored.
3. Stores the request in **`webhook_logs`** (Logs tab), whatever it is: `status` is
   `received | duplicate | outbound | paused | unreadable`. `handle()` fills in `result`
   (what was sent, why nothing was, or the error). NUL characters are stripped from the
   payload (Postgres rejects them). Logs older than 30 days (`LOG_DAYS`) are deleted.
4. Ignores paused workspaces and `direction != inbound`.
5. Returns 200, then `conversation.handle()` decides what to send, in a `BackgroundTask`:
   1. The contact is mid-flow and the reply picks an option → follow that path.
   2. Otherwise an **Equals** keyword trigger wins, even mid-flow (so "hi" restarts).
   3. Mid-flow with a `default` path → follow it.
   4. Otherwise the normal trigger matching.
   - A non-flow trigger ends the contact's flow.
   - If nothing fires, the contact stays where they were, so a later button tap still works.
6. Paused workspaces (and workspaces with no API key) send nothing, but `conversation.record()`
   still logs the message into the contact's chat.

## Chats tab

- A contact gets a **Chat** the first time they message the workspace. Every message in and
  out is a **ChatMessage**:
  inbound (`text | button | media`) and outbound (reply type + response with `{{name}}` filled,
  `sent_by` = `Flow: X`, `Trigger: X` or the team member's name, `error` if GetGabs refused it).
- Sending by hand (`POST /chats/{id}/messages`, text or file) is allowed only while the
  contact's last inbound message is under 24 hours old (`chats.window_open`), else 409.
- The UI polls (list every 10 s, open chat every 5 s). Messages sent from GetGabs' own panel
  aren't seen, because the webhook ignores `direction != inbound`.

## Reminders tab (renewal reminders)

- Only the workspace named by `REMINDERS_WORKSPACE` (exact name or id; `.env`) has it:
  `WorkspaceOut.has_reminders` shows the nav item, and every `/reminders` endpoint 404s for others.
- Customers come from the **reseller API** (`https://app.sigmaflux.chat/api/reseller`, header
  `X-Reseller-Api-Key: RESELLER_API_KEY`): `GET /users?role=main&paid=1&per_page=100&page=N`, using
  `plan.expires_at`, `phone`, `name`. 60 requests/min. Never call `POST /users/{id}/plan` (spends credits).
  Docs: `resellerdocs.pdf` in the repo root (image-only PDF of the docs page).
- Settings (`reminder_settings.config` JSONB = `ReminderConfig`): on/off (default **off**), steps
  (default 15, 7, 1, 0 days before), send time IST (10:00), template `renewal_template` / `en_US`,
  sender `919082583422`, campaign id, body params (`{{name}}`, `{{expiry_date}}` = "02 Nov 2026", ...).
- The scheduler (`reminders.scheduler()`, started in `main.py` lifespan) checks every 2 minutes and runs
  once a day after the send time (`last_run_on`). The due step is the smallest step >= days left, so
  missed days catch up. Each step is sent once per customer + expiry date (unique in `reminder_sends`);
  a renewal moves the date and starts over. Failed sends retry at the next run, up to 3 attempts.
- Sent with `POST /whatsappbusiness/send-templated-message` (`getgabs.send_template`) using the
  workspace's own API key. Reminders are not added to the Chats tab.

## GetGabs API (from their Postman docs)

Docs: https://documenter.getpostman.com/view/40451098/2sAYJ1k2VV
(The raw collection JSON is at `documenter.gw.postman.com/api/collections/40451098/2sAYJ1k2VV`.)

- Send: `POST https://app.getgabs.com/sendservicemessages/sendmessages`. JSON body with
  `to`, `api_key`, `messaging_product: "whatsapp"`, `recipient_type: "individual"`, and
  Meta-style `type` + content (`text`, `image|video|audio|document {link, caption, filename}`,
  `interactive` of type `button | cta_url | list`, `location`). Success means the response
  has `messages[0].id`.
- Incoming webhook fields: `message_id`, `message_from`, `message_text`, `message_type`,
  `message_sub_type`, `direction`, `profile_name`, `referral_source_domain`,
  `referral_source_type`.
- Service messages only reach customers inside the 24-hour window, which an inbound
  message always opens.
- Templates (`/whatsappbusiness/send-templated-message`) are used only by the Reminders tab.

## Conventions

- **Frontend: read `frontend/AGENTS.md`.** Next.js 16 differs from older versions; check
  `frontend/node_modules/next/dist/docs/` before using unfamiliar APIs.
  - Pages are client components wrapped in `<AppShell>`.
  - Use `useParams()` for route params. Avoid `useSearchParams` (it needs Suspense).
  - Page files may only export the default component; shared pieces go in `components/`.
- Input components in `components/ui.tsx` are typed with `React.ComponentProps<'input'>`
  etc., so `ref` passes through (React 19).
- API base URL comes from `NEXT_PUBLIC_API_URL`, which is baked in at build time, so
  redeploy Vercel after changing it.
- Backend errors are `HTTPException(detail=str)`. The frontend's `errorMessage()` also
  flattens FastAPI 422 lists.
- **No migrations.** Tables come from `Base.metadata.create_all` at startup, which creates
  new tables but never alters existing ones. Changing columns needs Alembic or a manual
  `ALTER TABLE` on the VPS.
- Git: commit as the user only. **No Claude co-author / attribution lines** in commits or PRs.

## Checking changes

GitHub Actions (`ci.yml`) runs on every push and PR:
- Frontend: eslint and `next build`.
- Backend: builds the Docker image and smoke-tests it against a Postgres 16 service.

- Frontend: `cd frontend && npx next build && npx eslint .`
- UI: Playwright works for checking the canvas. Run a backend on `pgserver` plus `next dev`, and
  seed the session via localStorage key `autoreply-session` (zustand persist: `{state:{token,user,workspaceId}}`).
- Backend: there is no test suite yet. For a real-Postgres check, use the `pgserver` pip
  package (embedded Postgres) with FastAPI's `TestClient`, and monkeypatch
  `app.services.getgabs.send` so nothing is sent.
  - Don't use other projects' database credentials for this.

## Production (VPS)

- `ssh aryan@185.193.19.205`: Ubuntu 24.04 managed by **aaPanel**. It hosts many other
  projects (CRM, ambe, memorae, bniconnect, n8n…). **Don't touch anything that isn't ours.**
  - Ports in use: 8000, 8001, 8003, 8005, 8010, 8100, 8101, 5433, 6380, 55432, 9000/9001,
    11434, 13762 (panel).
- **Container** `autoreply-api`: built from `~/whatsappautoreply/backend` and run with
  `--network host`. It listens on `127.0.0.1:8020` (`HOST`/`PORT` in `.env`).
- **Data:**
  - Env file: `~/whatsappautoreply/backend/.env` (chmod 600, never commit it).
  - Uploaded media: `~/whatsappautoreply-data/media`, mounted at `/data/media`.
- **Database:** aaPanel Postgres 16 at `127.0.0.1:5432`, database `autoreply`, role
  `autoreply`. Its psql is `/www/server/pgsql/bin/psql -U postgres -h 127.0.0.1`
  (local connections are `trust`).
- **nginx is aaPanel's:**
  - Binary: `/www/server/nginx/sbin/nginx -c /www/server/nginx/conf/nginx.conf`. Always run
    `-t` before `-s reload`.
  - Site: `/www/server/panel/vhost/nginx/api.webhook.sigmaflux.in.conf`, created in aaPanel
    with an aaPanel SSL certificate.
  - Reverse proxy: `/www/server/panel/vhost/nginx/proxy/api.webhook.sigmaflux.in/autoreply_api.conf`
    (`location ^~ /` → `127.0.0.1:8020`, `client_max_body_size 110m`).
- **Cloudflare DNS:** `api.webhook` and `webhook` must stay **DNS only (grey cloud)**. The
  free Cloudflare certificate doesn't cover two-level subdomains, so the orange cloud breaks
  HTTPS.
- **CORS** allows `https://webhook.sigmaflux.in` and `http://localhost:3000` (`CORS_ORIGINS`).
  Add Vercel preview URLs there if they're needed.
- Logs: `docker logs -f autoreply-api`.
- **Redeploying the backend is automatic** (`.github/workflows/ci.yml`):
  - A push to `main` that changes `backend/` runs the checks, then SSHes in and runs `backend/deploy.sh`.
  - `deploy.sh` rebuilds the image and restarts the container. If `/health` fails, it starts the
    `autoreply-api:previous` image again.
  - The `DEPLOY_SSH_KEY` secret is locked in `~/.ssh/authorized_keys` (comment
    `autoreply-github-deploy`) to `git pull` + `deploy.sh` and can't run anything else.
  - Run it by hand from the Actions tab ("Run workflow"), or on the VPS:
    `cd ~/whatsappautoreply && git pull --ff-only && bash backend/deploy.sh`.
- Add a login or reset a password:
  `docker exec -it autoreply-api python -m app.create_user EMAIL 'PASSWORD' 'Name'`
- The frontend redeploys automatically on push to `main` (Vercel).

## Not built (by choice)

- GetGabs' "Default Actions" (working hours, first message) and "Chat Distribution".
- Template, Chatbot/AI Chatbot, Address and payment reply types.
- Flow steps that save answers ("Collected Data"), delays, or appointment booking.
- Fired counts, per-contact cooldown.
- A users page (logins are managed by CLI).
