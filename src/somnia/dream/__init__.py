"""The dream agent: one CoreHarness run per user per dream that reads the user's memories
and new session evidence through read-only, RLS-scoped tools and proposes a typed plan,
which is validated and applied through the locked merge and conflict code paths."""
