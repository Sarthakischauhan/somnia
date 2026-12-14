# Somnia dashboard

Next.js 15 App Router + shadcn/ui. Users sign in with GitHub via Supabase Auth (PKCE). The dashboard verifies the user with Supabase and sends the user's Supabase access JWT to the Somnia FastAPI service as a server-to-server bearer token. The API must be configured to accept JWTs from the same Supabase project and authorize dashboard access. There is no shared dashboard credential or fallback.

## Configure GitHub and Supabase

1. Create a [GitHub OAuth app](https://github.com/settings/developers). Set its **Authorization callback URL** to the OAuth callback shown in Supabase under **Authentication → Sign In / Providers → GitHub** (typically `https://<project-ref>.supabase.co/auth/v1/callback`). Enter the GitHub client ID and secret there and enable GitHub. Do not put the secret in Next.js or Vercel env.
2. In Supabase **Authentication → URL Configuration**, set **Site URL** to the production dashboard origin. Add the exact dashboard callback URLs under **Redirect URLs**, e.g. `http://localhost:3000/auth/callback` and `https://dashboard.example.com/auth/callback`. For Vercel Preview, add the callback for each trusted preview domain you use (or use a stable preview domain). Use the same origin to start and complete OAuth so the browser retains the PKCE cookie.

## Configure the dashboard

From `dashboard/`, copy `.env.example` to `.env.local` if you don't have one, then set:

| Variable | Value |
| --- | --- |
| `SUPABASE_URL` | Server-only URL of the Supabase project used for GitHub sign-in |
| `SUPABASE_PUBLISHABLE_KEY` | Server-only publishable key from that project; not a secret or service-role key |
| `SOMNIA_API_URL` | Server-only base URL of the Somnia FastAPI service, without `/v1`; use `http://127.0.0.1:8000` locally |

Use Node.js 22 or later for the dashboard runtime. Run `npm ci` and `npm run dev`, then open `http://localhost:3000`. All three variables are server-only and are not bundled into browser code. For local development, run the FastAPI service on `127.0.0.1:8000` and keep `SOMNIA_API_URL=http://127.0.0.1:8000`. For Vercel, set the project root directory to `dashboard`, select Node.js 22 or later, and set the same three variables for each intended environment. The deployed API must be reachable from Vercel (not `localhost`).

The app can build without these values. `/login` starts GitHub sign-in; `/auth/error` shows recovery steps for an unconfigured deployment, cancelled or failed OAuth, service outages, rejected sessions, denied access, and failed sign-out. For callback failures, retry from `/login` in the same browser and check the exact Supabase redirect allowlist. If the API rejects a signed-in user, check that it trusts the same project and that the account has access.

Checks: `npm run lint`, `npm run typecheck`, `npm run build` (the existing `next/font/google` setup needs network access to Google Fonts on a clean build).

## Dashboard pages and API

Next.js 15 (App Router, TypeScript strict) with plain shadcn/ui. Navigation is a
collapsible sidebar. Light and dark themes come from next-themes: system is the default,
the toggle sits in the sidebar footer, and there is no hydration flash. Radius is
`--radius: 0.25rem`, and `--border` stays low-contrast in both themes.

Every page is a server component. It calls only the FastAPI service, through a typed client
generated from the service OpenAPI schema (`openapi-typescript` and `openapi-fetch`).
The dashboard signs users in with GitHub via Supabase Auth and forwards their verified
Supabase access token to FastAPI server-to-server. Mutations go through server actions.
OAuth, local development, and Vercel are covered above. There is
no shared `SOMNIA_ADMIN_TOKEN` in the dashboard.

| Page | Shows |
| --- | --- |
| `/project` | project learnings table across repos: section counts, repo / section filters, search, sort, edit wording or section, retire / restore, merge duplicates within a repo; provenance (memory / checkpoint, sessions) |
| `/conflicts` | flagged contradictions side by side with **Keep existing / Keep new / Keep both**; history of resolved and auto-reconciled (superseded / coexist) conflicts |
| `/memories` | sortable table (updated, created, last used, confidence, uses, type, repo) with repo / branch / type / scope filters, content search, include superseded / archived, paging; edit, archive, select-and-merge duplicates |
| `/memories/[id]` | provenance (`source_session_ids` → sessions), full `superseded_by` chain both ways, edit confidence, archive / restore, similar active memories with **Merge here** |
| `/dreaming` | `dream_runs` history (sessions, added, merged, superseded, decayed, duration), **Run dream now**, schedule status (worker interval, pg_cron job, last success, pending requests) |
| `/sessions` | latest checkpoint per repo/branch, task queue counts and recent tasks |

Dashboard routes accept Supabase access tokens when configured, and still accept Somnia
device tokens for existing API clients. Both credentials are scoped by RLS to their owner.
Agent session, context, and task routes still require a device token.
Column grants allow updates to `content`, `embedding`, `type`, `confidence`, `archived_at`,
`last_used_at`, and `use_count` on memories, and to the curated columns of profile entries.
Merging runs in `somnia_merge_memories` (security definer, checks ownership). Nothing is
hard-deleted: delete means archive (memories) or retire (learnings).

### Dashboard API

| Method and path | Body or query | Returns |
| --- | --- | --- |
| `GET /v1/memories` | `repo`, `branch`, `type`, `scope`, `q`, `include_superseded`, `include_archived`, `limit`, `offset`, `sort`, `order` | `{items: Memory[], total}` |
| `GET /v1/memories/{id}` | | `{memory, sources: Session[], supersedes: Memory[], superseded_by_chain: Memory[]}` |
| `PATCH /v1/memories/{id}` | `{content?, type?, confidence?: 0..1, archived?: bool}` | memory. New content is re-embedded. Archive is soft (`archived_at`). |
| `DELETE /v1/memories/{id}` | | archived memory (soft delete) |
| `POST /v1/memories/merge` | `{keep_id, merge_ids, content?}` | kept memory. Merged rows are superseded by it; it takes their sessions, use counts and the highest confidence. `404` if a row is missing or no longer active. `422` if `keep_id` is listed or the memories differ in scope, repo or branch (a global keeper may absorb any). Open conflicts on a merged row are closed or redirected to the keeper. |
| `GET /v1/memories/{id}/similar` | `limit` | `[{memory, similarity}]` active memories in the same scope, most similar first |
| `GET /v1/project-learnings` | `repo`, `section`, `q`, `include_retired`, `limit`, `offset`, `sort`, `order` | `{items: Learning[], total, sections: {section: count}}` |
| `PATCH /v1/project-learnings/{id}` | `{content?, section?, retired?: bool, section_pinned?: bool}` | learning. Wording is saved on its source memory; a chosen section and a retirement survive profile rebuilds. `section_pinned: false` unpins the section, so the next rebuild classifies it again. |
| `DELETE /v1/project-learnings/{id}` | | retired learning |
| `POST /v1/project-learnings/merge` | `{keep_id, merge_ids}` | kept learning (same repo). Memory-backed duplicates are merged as memories; others are retired. `409` (nothing changes) if a memory behind one was archived or merged since it was listed. |
| `GET /v1/repos` | | `[{repo, branch}]` for filters |
| `GET /v1/dream-runs` | `limit`, `offset` | `{items: DreamRun[], total}` |
| `POST /v1/dream-runs` | | `202` requested run. The worker picks it up. |
| `GET /v1/dream-schedule` | | `{pg_cron_schedule, worker_interval_s, last_run, last_success_at, pending_requests}` |
| `GET /v1/checkpoints/latest` | `limit` (optional: all), `offset` | `{items: Checkpoint[], total}`, latest checkpoint per repo and branch |
| `GET /v1/tasks` | `status` (repeatable), `limit`, `offset` | `{counts: {queued, running, done, failed}, items, total}` (`total` counts the requested statuses) |
| `GET /v1/project-profile` | `repo` | `{repo, version, updated_at, entries: ProfileEntry[]}` (404 before the first build) |
| `GET /v1/conflicts` | `status` (default `open`), `outcome` (both repeatable), `limit`, `offset` | `{items: [{conflict, existing: Memory, candidate: Memory}], total}` |
| `POST /v1/conflicts/{id}/resolve` | `{resolution: keep_existing \| keep_candidate \| keep_both}` | the resolved conflict (`409` if already resolved) |

Archived memories are excluded from retrieval, dedupe, and decay. Every `dream_runs` row
that carries stats belongs to one user (RLS is owner-only). A scheduled or pg_cron run
writes one row per user it processed. `parent_run_id` links those rows to a global request
marker, which carries no stats (enforced by a CHECK). `started_at` and `finished_at` are
wall-clock. `logical_now` is the time used for decay.

```bash
cd dashboard && cp .env.example .env.local && npm ci
npm run dev   # http://localhost:3000

# Demo data through the real API and dream pipeline. The API must already be running.
SOMNIA_API_URL=http://127.0.0.1:8000 \
SOMNIA_ADMIN_TOKEN=smn_dev_local_token_change_me \
SOMNIA_SERVICE_DATABASE_URL=postgresql://postgres:postgres@127.0.0.1:54322/postgres \
  uv run python -m scripts.seed_demo

# After changing API models, from dashboard/:
npm run gen:api
```

