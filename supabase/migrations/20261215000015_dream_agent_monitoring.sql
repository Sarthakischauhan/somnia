-- Dream agent monitoring: one line per user run in dream_runs. dream_mode says which
-- dreamer ran (pipeline or agent); the agent columns hold its harness turns, tool calls and
-- tokens and how many plan entries were applied or rejected; rejected_actions keeps the
-- first 50 rejections with their reasons. Pipeline rows leave the agent columns null.
--
-- Non-blocking: nullable columns without defaults are a catalog-only change (no table
-- rewrite or scan), so the ACCESS EXCLUSIVE lock is held only for the catalog update.
-- lock_timeout makes the migration fail fast instead of queueing behind a long dream.
set lock_timeout = '5s';
alter table public.dream_runs
    add column dream_mode text,
    add column agent_turns integer,
    add column agent_tool_calls integer,
    add column agent_tokens integer,
    add column actions_applied integer,
    add column actions_rejected integer,
    add column rejected_actions jsonb;
reset lock_timeout;
