# Liaison.legal — Project Context

## What This Is
Liaison.legal is a white-labeled B2B SaaS platform for family law firms. It replaces manual paralegal review of co-parenting communications with an AI Forensic Auditor. The current MVP implements BR-101 (Immutable Ledger) and BR-102 (Read/Open Confirmation).

## Tech Stack
- **Frontend:** Next.js 14+ (App Router), TypeScript, Tailwind CSS
- **Backend:** Supabase (PostgreSQL, Auth, Realtime, RLS, Edge Functions)
- **Hashing:** SHA-256 — server-side via Edge Functions, client-side for verification only

## Architecture Principles
- **Zero trust on client:** All hashing and timestamping is server-authoritative (Edge Functions). Clients can verify but never generate authoritative hashes.
- **Immutability is non-negotiable:** The message and read_receipt tables have NO update/delete RLS policies. PostgreSQL triggers block UPDATE/DELETE as defense-in-depth.
- **Court defensibility:** Every message has a SHA-256 content_hash and a prev_hash linking to the prior message in the same thread, forming a per-thread verifiable chain.
- **Mobile-first responsive:** Parents use phones; attorneys use desktop. All pages must work at 375px+ viewport. Use Tailwind responsive breakpoints (sm/md/lg). Sidebar collapses to hamburger/drawer on mobile. Audit trail switches from table to card layout on mobile.
- **Solo-mode:** respondent_id on `case` is nullable. System works with one parent building a one-sided evidence file.
- **No legal advice:** The system records and presents facts. UI copy uses neutral terms ("Message Log" not "Evidence Report").

## Auth & Roles (3-role model)
- `firm_admin` — Manages firm attorneys and cases. Sees all firm data.
- `attorney` — Assigned to specific cases. Sees case message ledger + audit trail.
- `parent_client` — Self-registers, auto-gets a case (Solo-Mode), sends/receives messages.
- `profile.firm_id` is scoped by firm for staff; it is NULL for all parent_client users.
- `case.firm_id` is nullable — parent-initiated cases start with no firm. Attorneys cannot see these via RLS (NULL ≠ UUID).

## Database Tables (All Singular Names)
- `firm` — Multi-tenant firm records
- `profile` — Users linked to auth.users, with firm_id (nullable for parent_client) and role
- `case` — Links firm (nullable), attorney, petitioner, respondent (nullable for solo-mode)
- `thread` — Immutable subject-based conversation within a case. Fields: id, case_id, subject, created_by
- `message` — Immutable. Fields: id, thread_id, sender_id, body, sent_at, content_hash, prev_hash
- `read_receipt` — Immutable. One per (message, reader) pair. Fields: id, message_id, reader_id, read_at
- `invite` — Co-parent invitation. Fields: id, case_id, initiated_by, invited_email, invited_name, invited_role (petitioner|respondent), status (pending|accepted|declined|expired|revoked), token, accepted_by, expires_at
- `attachment` — Immutable. One per uploaded file. Fields: id, message_id, storage_path, file_name, file_size, mime_type, content_hash (SHA-256 of file bytes)
- `court_order` — Uploaded order/parenting plan. Fields: id, case_id, title, file_path, effective_date
- `order_rule` — Obligation extracted from the order (BR-202). Fields: id, order_id, rule_type, label, description, parameters (jsonb), source_excerpt
- `deviation` — Flagged potential deviation (BR-203). Fields: id, case_id, rule_id, deviation_type, severity, summary, occurred_on, status (pending|confirmed|dismissed), confirmed_by, confirmed_at
- `deviation_source` — Source grounding join. Fields: id, deviation_id, message_id, note

## Onboarding & Invites

### Profile Creation — Trigger-Based (CRITICAL)
Profiles are created by the `handle_new_user` SECURITY DEFINER trigger on `auth.users`, NOT by client-side INSERT.
**Do NOT insert into `profile` from client code or signup pages.** Doing so after the trigger fires causes a PK conflict.
The trigger creates the profile and conditionally a Solo-Mode case based on metadata passed to `supabase.auth.signUp()`.

### Signup Metadata Convention
`supabase.auth.signUp({ options: { data: { full_name, case_role, invite_token? } } })`
- `case_role`: `'petitioner'` | `'respondent'` — the party slot this user fills
- `invite_token`: only present on invite-driven signups; suppresses case creation in the trigger

### CaseRole vs profile.role
- `CaseRole` (`'petitioner'` | `'respondent'`) is the **party slot** in a case. Stored in `case.petitioner_id`/`respondent_id` and in the `invite.invited_role` column.
- `profile.role` (`'firm_admin'` | `'attorney'` | `'parent_client'`) is the **system role**. These are distinct concepts — do not confuse them.

### Invite Lifecycle
`pending → accepted | declined | revoked | expired`

- **Create**: `inviteOtherParty` Server Action in `lib/actions/invite.ts` — inserts invite row, calls `send-invite` Edge Function.
- **Accept**: `accept_invite(token)` SECURITY DEFINER Postgres function — the ONLY write path to `case.petitioner_id`/`respondent_id` outside the trigger.
- **Decline**: `declineInvite` Server Action — invitee sets `status = 'declined'` via RLS.
- **Revoke**: `revokeInvite` Server Action — initiator sets `status = 'revoked'` via RLS.
- **Resend**: `resendInvite` Server Action — uses admin client (RLS only allows 'revoked' writes; resend resets to 'pending').

### Admin Client
`lib/supabase/admin.ts` exports `createAdminClient()` using `SUPABASE_SERVICE_ROLE_KEY`.
**Use only in Server Actions and Route Handlers. Never import in client/browser code.**
When using the admin client, always manually verify authorization (check `user.id` matches expected owner) since RLS is bypassed.

### Onboarding Gate
The `/threads` layout gate for `parent_client`:
- READY → user has an active case as petitioner or respondent → continue
- HAS_PENDING_INVITE → no case but pending invite for their email → `redirect('/invite/accept?token=...')`
- NEEDS_ONBOARDING → neither → `redirect('/onboarding')` (recovery: calls `createSelfCase`)

### send-invite Edge Function
Called from the `inviteOtherParty` Server Action with the service-role key.
Reads `RESEND_API_KEY` env var: if set, sends real email via Resend; if not, stubs and logs the invite link.
After deploying, disable "Verify JWT" in the Supabase gateway (same as other functions).
Optionally set `APP_BASE_URL` Edge Function secret (defaults to `https://app.liaison.legal`).

## Attachments
- Up to 3 files per message, 50 MB each. Allowed types: JPEG, PNG, GIF, WebP, PDF, DOCX, DOC, TXT.
- Storage bucket: `attachments` (private). Path: `{case_id}/{thread_id}/{uuid}`.
- **Upload flow**: client computes SHA-256 → uploads directly to Supabase Storage → calls `send-message` with attachment metadata → Edge Function inserts `attachment` rows.
- **Read**: signed URLs generated client-side on demand via `supabase.storage.from('attachments').createSignedUrl(path, 3600)`.
- Storage RLS: upload restricted to case participants (parents); read extended to attorney + firm admin/attorney on matching firm.
- `attachment` rows are immutable (same trigger pattern as `message` and `read_receipt`).

## Key Patterns
- Threads are created via the `create-thread` Edge Function. Subject is immutable.
- Messages are created via the `send-message` Edge Function (never direct INSERT from client).
- Read receipts are created via the `mark-read` Edge Function.
- content_hash = SHA-256(id + sender_id + thread_id + body + sent_at)
- prev_hash = content_hash of the previous message in the same thread (NULL for first).
- Auto-mark-read uses Intersection Observer on message bubbles.
- Supabase Realtime subscriptions on message and read_receipt per thread_id.
- parent_client logs in → redirected to /threads (conversation list for their case).
- firm_admin/attorney logs in → redirected to /firm/cases (forensic audit dashboard).

## Transcript Export (Court-Ready Print)
- **Purpose:** Full verbatim transcript of a single thread for court submission. No cherry-picking — the entire thread is always included to prevent context manipulation.
- **Parent route:** `app/print/thread/[threadId]/page.tsx` — standalone page (no sidebar layout). Protected by middleware (`/print` prefix). Uses `createClient()` — RLS restricts to user's own case threads. Opened in new tab via "Print transcript" link in the thread header.
- **Firm route:** `app/firm/cases/[caseId]/transcript/[threadId]/page.tsx` — inside firm layout (FirmSidebar has `print:hidden`). Verify access with regular client, fetch data with admin client (same pattern as declaration page). Opened in new tab via "Print transcript ↗" link in the MessagesTab thread sidebar.
- **Content:** Letterhead (Liaison.legal wordmark, case name, parties, date range, total messages), all messages in chronological order with sender label (PETITIONER/RESPONDENT · Name), timestamp, body, attachment filenames, and read receipt ("✓ Read — [date]") where the other party has read the message.
- **No raw hashes shown** — footer includes a tamper-evidence statement referencing the SHA-256 hash chain and availability for forensic review.
- **Print CSS:** `@media print` — Georgia serif, 11pt, 1.25in margins, `page-break-inside: avoid` per message block. Same pattern as declaration page.

## Search
- Both sides use **client-side filtering** — no database round-trip, no full-text search infrastructure.
- **Parent side:** `threads/layout.tsx` preloads all messages for the case alongside threads (select `id, thread_id, body, sent_at`). Both are passed as props to `ThreadListPanel` (client component), which filters in a `useMemo`. Thread subject matches are ranked first; body matches are deduplicated per thread and ranked second.
- **Firm side:** Case detail page already fetches all messages (up to 500). `MessagesTab` filters in `useMemo`. Clicking a body match result switches to the correct thread and scrolls to the target message via `useEffect` + `document.getElementById`, with a 2-second yellow ring highlight.
- **Future upgrade path:** If message volume grows large (multi-year cases, high-frequency users), replace client-side filtering with PostgreSQL full-text search. Recommended approach: `tsvector` generated columns on `message.body` and `thread.subject` with a GIN index, queried via `websearch_to_tsquery`. The UI surface (ranked results, subject-first) stays the same.

## Project Structure
- `app/(auth)/` — Login + signup flows
- `app/(dashboard)/threads/` — parent_client experience: thread list + message threads
- `app/(dashboard)/cases/` — legacy attorney/admin case list (simple view)
- `app/(dashboard)/admin/` — Firm admin panel
- `app/firm/` — Firm-side forensic audit dashboard (attorney/admin)
- `app/firm/cases/` — Case dashboard with deviation status badges
- `app/firm/cases/[caseId]/` — Case detail: Overview, Messages, Audit tabs
- `app/firm/cases/[caseId]/declaration/` — Print-to-PDF declaration route
- `app/invite/accept/` — Public invite accept page (works without auth)
- `app/onboarding/` — Recovery page for parent_client with no case
- `lib/supabase/` — Client, server, and admin (service-role) Supabase helpers
- `lib/actions/` — Next.js Server Actions (invite.ts, case.ts, deviation.ts)
- `lib/crypto.ts` — SHA-256 utility for client-side hash verification
- `lib/logger.ts` — Structured JSON logger (used everywhere)
- `lib/errors.ts` — Custom error classes (ValidationError, AuthorizationError, NotFoundError, ConflictError)
- `lib/api.ts` — fetchApi wrapper for all Edge Function calls from the browser
- `supabase/migrations/` — SQL migrations (tables, RLS, triggers, functions)
- `supabase/functions/` — Edge Functions (create-thread, send-message, mark-read, send-invite)
- `docs/specs/` — Design specs

## Commands
- `npm run dev` — Start Next.js dev server
- `npx supabase start` — Start local Supabase
- `npx supabase db push` — Apply migrations
- `npx supabase functions serve` — Serve Edge Functions locally
- `npx supabase login` — Authenticate CLI with Supabase cloud
- `npx supabase link --project-ref YOUR_PROJECT_REF` — Link CLI to cloud project
- `npx supabase functions deploy` — Deploy all Edge Functions to cloud
- `npx supabase functions deploy send-invite` — Deploy send-invite function (after creating it)

## Supabase Cloud Deployment Notes
- **Project ref:** `vpnvvehzkgwqojjiryke` (from the project URL)
- **Next.js config:** Use `next.config.mjs` — Next.js 14 does NOT support `next.config.ts`
- **Anon key:** Supabase Dashboard labels it "Legacy" in newer UI but it is identical to the new "Publishable" key. Use `NEXT_PUBLIC_SUPABASE_ANON_KEY` as named in `.env.local`.
- **Edge Function JWT verification:** Disabled at the gateway level on all six functions (create-thread, send-message, mark-read, send-invite, demo-request, send-auth-email). Browser-invoked functions perform their own auth via `userClient.auth.getUser()` internally — the gateway check caused 401s with the `@supabase/ssr` token format. `send-auth-email` is invoked by Supabase Auth (not a browser) and authenticates the caller via Standard Webhooks signature verification (`SEND_AUTH_EMAIL_HOOK_SECRET`) instead — gateway JWT verification must stay off here since GoTrue's hook caller never sends a Supabase JWT (it returns `401 Hook requires authorization token` otherwise).
- **Deploying Edge Functions:** The shared imports (`../_shared/logger.ts`, `../_shared/errors.ts`) require CLI deploy — the Supabase Dashboard UI editor is single-file only and cannot resolve relative imports.
- **Re-seeding:** Run `supabase/migrations/000_cleanup.sql` first to drop all objects, then 001 → 002 → 003 → 004, then seed. Auth users must be created in the Dashboard before running seed.sql since profile.id is a FK to auth.users. Note: the `handle_new_user` trigger (migration 004) will fire when Dashboard users are created — if you're seeding firm staff, the trigger creates a parent_client profile first but seed.sql inserts with `ON CONFLICT (id) DO NOTHING` so you must use UPDATE to correct the role/firm_id for staff users.

## Database Naming Convention
- All table names are **singular**: `firm`, `profile`, `case`, `thread`, `message`, `read_receipt`.
- All new tables must follow this convention.

## Logging & Error Handling Standard
Every file must follow the project logging and error handling patterns. This is non-negotiable for all current and future code.

### Logger
- Use `lib/logger.ts` — structured JSON logger with `info`, `warn`, `error`, `debug` methods.
- Every log entry includes: `timestamp`, `level`, `context` (module name), `message`, optional `data`, optional `error`.
- Output is JSON to stdout.

### Error Classes
- Use `lib/errors.ts` — custom error classes: `ValidationError` (400), `AuthorizationError` (403), `NotFoundError` (404), `ConflictError` (409).
- Each extends `Error` and carries a `statusCode` property.

### Server-Side Rules
- Every Edge Function/API route logs at entry and exit.
- Every `catch` block must log before returning an error. Silent catches are forbidden.
- Generate a `requestId` (UUID) per request; include in all logs and error responses.
- Never log PII (no message bodies, emails, or full names) — only IDs.
- Use custom error classes for all known failure modes; return structured JSON errors with appropriate HTTP status codes.

### Client-Side Rules
- Use `lib/api.ts` `fetchApi` wrapper for all Edge Function calls.
- React Error Boundaries wrap dashboard layout (`components/ErrorBoundary.tsx`).
- Next.js route-segment `error.tsx` files (`app/error.tsx`, `app/global-error.tsx`,
  `app/(auth)/error.tsx`, `app/(dashboard)/error.tsx`, `app/firm/error.tsx`) catch errors from
  Server Component rendering/data-fetching that the class-based ErrorBoundary won't see. All
  share `app/components/ErrorFallback.tsx`, which logs via `lib/logger` (with `error.digest`)
  and shows a generic "Something went wrong" message with Try again / Refresh page actions —
  never raw error text or stacks.
- Toast notifications for user-facing errors — never show raw errors, stacks, or internal IDs.
- Supabase Realtime subscriptions handle `CHANNEL_ERROR` and `TIMED_OUT` with auto-reconnect and UI indicator.

### When Adding New Code
- New Edge Functions: copy the try/catch + logger pattern from `send-message`.
- New API routes: same pattern.
- New components: wrap data fetching in try/catch, show error states, never blank screens.
- New Realtime subscriptions: always handle error/timeout states.

## Future BRs (Not in MVP)
- BR-103: Zero-Knowledge Privacy (encryption beyond Supabase defaults)
- BR-104: White-Label Engine (dynamic firm branding)
- BR-301–302: Attorney War Room (conflict heatmap, one-click export)

### Data model — Forensic Audit layer

Four tables support the AI Forensic Auditor. They are the durable output target of the
live audit pipeline (BR-201/202/203); for the current demo milestone they are populated by
seed, not a live pipeline.

- `court_order`        — uploaded order/judgment/parenting plan, FK → case
- `order_rule`         — obligations extracted from the order (BR-202); rule_type, label,
                         description, parameters (jsonb), source_excerpt
- `deviation`          — flagged potential deviations (BR-203); type, severity, summary,
                         status ∈ {pending, confirmed, dismissed}, confirmed_by, confirmed_at
- `deviation_source`   — join: deviation → message(s) (BR-203 source grounding)

Invariants:
- Singular table naming (consistent with firm/profile/case/message/read_receipt).
- **Source-grounding:** every `deviation` MUST have ≥1 `deviation_source` row. No ungrounded findings.

### RLS — the analysis layer is attorney-gated (security/compliance invariant)

`order_rule`, `deviation`, and `deviation_source` are selectable ONLY by a `profile` with
`role ∈ {firm_admin, attorney}` whose firm owns the related `case`. `parent_client` has NO
read path to these tables under any circumstance, including solo-mode. This is a correctness
and compliance invariant — the analysis must never reach a layperson — not a UI preference.

### BR-2xx — Human-in-the-loop (CORE, non-negotiable)

No audit finding may be exported or included in any court-facing document without explicit
attorney confirmation (`deviation.status = 'confirmed'`, attributed via confirmed_by/
confirmed_at). This is the legal firewall (see Regulatory Posture Brief): it keeps the product
inside ABA Formal Opinion 512 (lawyer supervision/judgment) and emerging AI-UPL frameworks.
Promoted from Proposed → CORE.

### Layering invariant — neutral ledger vs. analysis

The ledger (`message`/`read_receipt`, BR-101/102) and the analysis layer (`order_rule`/
`deviation`/`deviation_source`) are distinct. The ledger is the admissible evidence; the
analysis is attorney work-product. Keep them separable so ledger admissibility is never
tainted by the analysis layer.

### Product language invariant

Product surfaces never render "violation" or any legal conclusion. Use "potential deviation"
/ "flagged for attorney review." The legal characterization is the attorney's, made on
confirmation/filing. Applies to UI copy and any seeded `summary` text.

### BR status

- BR-201 Document Ingestion — schema present (`court_order`); live extraction is follow-on.
- BR-202 Rule Extraction   — schema present (`order_rule`); seeded for demo; live agent follow-on.
- BR-203 Source Grounding  — enforced via `deviation_source` (≥1 per deviation); seeded for demo.
- BR-2xx Human-in-the-Loop — CORE; implemented via `deviation.status` confirmation.
