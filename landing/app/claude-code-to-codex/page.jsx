const basePath = process.env.NEXT_PUBLIC_BASE_PATH || '';

export const metadata = {
  title: "How to resume a Claude Code session in Codex with Somnia",
  description: "Share a repository checkpoint between Claude Code and Codex, verify the Git branch and recover missing session context.",
  alternates: { canonical: 'https://somnia.sarchauhan.dev/claude-code-to-codex/' },
  openGraph: { title: "How to resume a Claude Code session in Codex with Somnia", description: "Share a repository checkpoint between Claude Code and Codex, verify the Git branch and recover missing session context.", url: 'https://somnia.sarchauhan.dev/claude-code-to-codex/', siteName: 'Somnia' },
  twitter: { card: 'summary', title: "How to resume a Claude Code session in Codex with Somnia", description: "Share a repository checkpoint between Claude Code and Codex, verify the Git branch and recover missing session context." },
};

export default function Guide() {
  return (
    <main className="wrap guide">
      <a href={`${basePath}/`}>← Somnia</a>
      <h1>Pick up a Claude Code task in Codex</h1>
      <p>Say Claude Code traced a flaky test to a clock dependency. You want Codex to add a regression test without repeating the investigation. Somnia can pass on the goal, last result, file paths and Git ref in a checkpoint.</p>
      <h2>1. Connect both agents</h2>
      <p>Use a repository you are allowed to share with your Somnia instance. The hooks capture session events. Review what each integration records before enabling it.</p>
      <p>Follow the <a href="https://github.com/Sarthakischauhan/somnia#setup">service setup</a> if you need an instance. Sign in to the same account on both devices. Install the <a href="https://github.com/Sarthakischauhan/somnia/tree/main/plugins/claude-code">Claude Code plugin</a> and the <a href="https://github.com/Sarthakischauhan/somnia/tree/main/plugins/codex">Codex hooks</a>. In Codex, use <code>/hooks</code> to review and trust the hooks you installed.</p>
      <h2>2. Leave a checkpoint</h2>
      <p>Ask Claude Code to summarize what failed, which file it inspected and the next test to run. Finish the turn and check Session handoffs in the dashboard for the latest result.</p>
      <h2>3. Verify the handoff</h2>
      <p>Open the same repository and branch. In that checkout run <code>somnia-agent resume</code>. Compare the returned ref and paths with <code>git status</code>. Transfer any uncommitted changes separately when switching devices.</p>
      <p>In Codex, try “Read the checkpoint, verify the clock dependency in the current code and propose one regression test before editing.” Treat recalled text as context and verify it against the checkout.</p>
      <h2>If the checkpoint is missing</h2>
      <p>Check the account, branch and latest dashboard entry first. If the entry exists but the agent has no context, check hook trust again after updates and start a fresh session.</p>
      <p><a href={`${basePath}/#setup`}>Connect your first agent →</a></p>
    </main>
  );
}
