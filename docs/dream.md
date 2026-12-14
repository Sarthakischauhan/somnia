# Dream modes

The worker consolidates each user's new sessions in one of two modes, chosen with
`SOMNIA_DREAM_MODE`.

| Mode | What runs |
| --- | --- |
| `pipeline` (default) | Single-turn calls: summarize each session, reconcile each candidate against its nearest memory, classify profile sections. |
| `agent` | One bounded dream agent per user per run (Symphony `CoreHarness`) that reads with tools and returns a typed action plan. |

`pipeline` stays the default until the real-model eval (`scripts/eval_dream.py --provider real`)
shows the agent is better on the seeded fixture at an acceptable cost. Switching is a
worker restart; both modes write the same tables.

## The agent

```mermaid
flowchart LR
    brief[Brief: pending sessions, changed memories, open conflicts] --> agent[Dream agent]
    agent -->|read-only, RLS as the user| tools[search_memories / get_memory / read_session_evidence / list_neighbors / list_open_conflicts]
    agent --> plan[JSON plan]
    plan --> review[Pydantic parse + review]
    review -->|valid| apply[somnia_merge_memories, conflict paths]
    review -->|invalid| rejected[dream_runs.rejected_actions]
```

- **Tools** run in a `read only` transaction under the user's RLS role. `search_memories` is
  the hybrid (vector + full-text, RRF) search; `list_neighbors` returns memories of the same
  repo and branch plus global ones; `read_session_evidence` returns a session's redacted events.
- **Plan**: new memories and checkpoints per session, then actions — `merge`, `supersede`,
  `link`, `promote_to_learning`, `flag`. Every entry cites evidence ids (events or memories
  the user owns). Each entry is validated on its own; a bad entry is rejected and logged, the
  rest still apply.
- **Review** refuses cross-repo merges and supersedes (only a global keeper may absorb across
  homes), references to inactive or foreign memories, evidence the user does not own, and
  duplicate checkpoints.
- **Apply** runs each action in its own transaction under a per-user advisory lock. Merges go
  through `somnia_merge_memories`; supersede, link and flag go through the conflict paths
  (`record_conflict` / `resolve_conflict`). A memory changed since review is a rejection, not
  an error.
- **Bounds** (`HarnessLimitExceeded`) end the run with nothing applied and the reason logged.
- `investigate_conflict` is folded into the agent: it reads the conflict's evidence itself.

## Environment variables (worker)

| Variable | Default | Meaning |
| --- | --- | --- |
| `SOMNIA_DREAM_MODE` | `pipeline` | `pipeline` or `agent` |
| `SOMNIA_AGENT_MODEL` | unset | Core AI model id for the agent; unset uses `SOMNIA_CHAT_MODEL` |
| `SOMNIA_AGENT_REASONING_EFFORT` | `low` | Core AI effort level |
| `SOMNIA_AGENT_MAX_TURNS` | `8` | Model turns per user run |
| `SOMNIA_AGENT_MAX_TOOL_CALLS` | `40` | Tool calls per user run |
| `SOMNIA_AGENT_MAX_RUNTIME_S` | `180` | Wall-clock seconds per user run |
| `SOMNIA_AGENT_MAX_TOKENS` | `200000` | Total tokens per user run |
| `SOMNIA_AGENT_BRIEF_MEMORIES` | `60` | Memories changed since the last run included in the brief |
| `SOMNIA_AGENT_MAX_SESSIONS` | `8` | Sessions per run, oldest first; the rest carry over to the next run |

The bounds are proposals from measured runs (see the PR that introduced them), not final.
The model connection uses the existing `SOMNIA_LLM_BASE_URL`, `SOMNIA_LLM_API_KEY` and
`SOMNIA_CHAT_MODEL`. A model whose Core AI catalog entry uses the Responses API (for example
`gpt-6-luna`) is called through `/responses`; others through Chat Completions.

## Dry run

```bash
uv run somnia dream --user <auth.users id> [--repo owner/name] --dry-run
```

Runs the agent and prints its tool calls, the plan, and what review would apply or reject.
It writes no memories and no `dream_runs` row, but it does record the model usage it spent
(`model_usage` rows for the user, also when the run fails). Without `--dry-run` it
runs one real dream for that user (`--mode` overrides `SOMNIA_DREAM_MODE`).

## Monitoring

Each agent run logs one line and fills the `dream_runs` columns from migration 15:

```
dream run=<id> user=<id> mode=agent status=succeeded turns=3 tool_calls=25 tokens=24900 applied=8 rejected=1
```

`dream_mode`, `agent_turns`, `agent_tool_calls`, `agent_tokens`, `actions_applied`,
`actions_rejected`, and `rejected_actions` (the first 50 rejections as JSON, each with the
section, index, kind and reason). Per-call model usage and cost stay in `model_usage`.
