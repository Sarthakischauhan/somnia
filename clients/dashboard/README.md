# Somnia Dashboard (`clients/dashboard/`)

Next.js App Router dashboard for inspecting and curating memories, conflicts, learnings, sessions, and dream runs. Consumes shared OpenAPI types and client helpers from [`@somnia/api`](../../packages/api/README.md).

## Feature Map (`src/`)

| Path | Responsibility |
| --- | --- |
| `app/(dashboard)/memories/` | Memory list with Quick Add dialog, Pin/Unpin, Pinned & Stale filters, Verify/Archive actions, provenance chips, expiry badges |
| `app/(dashboard)/memories/[id]/` | Memory detail, source chain, supersession history, and Linked Memories (`coexist` neighbours + flagged disputes) |
| `app/(dashboard)/project/` | Project profiles and curated learnings table |
| `app/(dashboard)/conflicts/` | Open & resolved memory conflict triage |
| `app/(dashboard)/sessions/` | Active sessions, checkpoints, and task queues |
| `app/(dashboard)/dreaming/` | Dream run history and schedule controls |
| `app/(dashboard)/devices/` | Device token provisioning and revocation |
| `app/(dashboard)/usage/` | Token and model spend tracking |
| `app/(dashboard)/reviews/` | Ported `garmrr` GitHub PR review queue, PR overview/gates, unified diff viewer, inline threads, and review/merge actions (accessible via sidebar switcher) |
| `app/api/reviews/` | Next.js API routes for PR queue, PR detail, review/comment/reply/resolve/viewed/merge mutations, and optional direct GitHub App OAuth |
| `lib/api/` | Thin Next.js server-only wrapper (`somnia()`) over `@somnia/api` with Supabase session auth |
| `lib/reviews/` | GitHub GraphQL/REST client, section placement, `garmrr` finding parser, diff parser, encrypted GitHub token cookie session, and sample transport |
| `lib/*-actions.ts`, `lib/memory-*.ts` | Server actions and pure view/validation helpers (unit-tested with `node --test`) |

## Local Commands

```bash
npm ci
npm run gen:api && git diff --exit-code ../../packages/api/src/schema.d.ts
npm run lint && npm run typecheck && npm test && npm run build
```
