# Somnia API reference

All endpoints except `/healthz` need `Authorization: Bearer <device token>`. Interactive
docs are at `/docs`.

| Method and path | Body or query | Returns |
| --- | --- | --- |
| `POST /v1/sessions` | `{repo, branch, git_ref?}` | `201` session (`device_id` from the token) |
| `POST /v1/sessions/{id}/events` | `{events: [{seq, kind, payload}]}` (at most 500) | `202 {accepted, duplicates}` |
| `POST /v1/sessions/{id}/checkpoints` | `{goal, state, next_steps[], files_touched[], git_ref?, pushed}` | `201` checkpoint |
| `POST /v1/sessions/{id}/close` | | session |
| `GET /v1/sessions/{id}/status` | | `{session, latest_checkpoint, unprocessed_events}` |
| `POST /v1/tasks` | `{title, payload?, repo?, branch?, session_id?, priority?}` | `201` task |
| `POST /v1/tasks/claim` | `lease_seconds=900` | running task, or `204` when the queue is empty |
| `POST /v1/tasks/{id}/complete` | `{status: done\|failed, result?}` | task |
| `GET /v1/tasks/{id}/status` | | `{task, latest_checkpoint}` |
| `GET /v1/context` | `repo`, `branch`, `token_budget?` (tiktoken tokens), `k=10`, `query?` | checkpoint, ranked memories, and token usage |
| `GET /healthz` | | `{status: ok}` |

`GET /v1/context` responds with `checkpoint`, `token_budget`, `token_encoding`,
`tokens_used`, and `dropped`. Each memory has `id`, `type`, `scope`, `content`,
`confidence`, `similarity`, and `score` (the fused relevance; first in both lists is 1.0).

Event kinds and payloads:

| Kind | Payload |
| --- | --- |
| `message` | `{role: user\|assistant\|system\|tool, content}` |
| `tool_call` | `{name, input: {}, output?, is_error?}` |
| `files_touched` | `{paths: [], action: read\|write\|delete}` |
| `git_ref` | `{ref, pushed?}`. Also updates `sessions.git_ref`. |

Open a session, post one message, then read context:

```bash
TOKEN=smn_dev_local_token_change_me
S=$(curl -s -XPOST localhost:8000/v1/sessions \
  -H "Authorization: Bearer $TOKEN" \
  -H 'content-type: application/json' \
  -d '{"repo":"acme/api","branch":"main"}' | jq -r .id)
curl -XPOST "localhost:8000/v1/sessions/$S/events" \
  -H "Authorization: Bearer $TOKEN" \
  -H 'content-type: application/json' \
  -d '{"events":[{"seq":1,"kind":"message","payload":{"role":"user","content":"remember: run uv run pytest"}}]}'
curl "localhost:8000/v1/context?repo=acme/api&branch=main&token_budget=800" \
  -H "Authorization: Bearer $TOKEN"
```

Back to the [README](../README.md).
