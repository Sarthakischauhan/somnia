import './site.css';

const basePath = process.env.NEXT_PUBLIC_BASE_PATH || '';

export const metadata = {
  title: "Somnia | Shared memory for Claude Code and Codex",
  description: "Carry decisions, files and next steps between Claude Code, Codex, Grok Build and Symphony. Explore a sample handoff or connect your coding agents.",
  alternates: { canonical: 'https://somnia.sarchauhan.dev/' },
  openGraph: { title: "Somnia | Shared memory for Claude Code and Codex", description: "Carry decisions, files and next steps between Claude Code, Codex, Grok Build and Symphony. Explore a sample handoff or connect your coding agents.", url: 'https://somnia.sarchauhan.dev/', siteName: 'Somnia' },
  twitter: { card: 'summary', title: "Somnia | Shared memory for Claude Code and Codex", description: "Carry decisions, files and next steps between Claude Code, Codex, Grok Build and Symphony. Explore a sample handoff or connect your coding agents." },
  icons: { icon: `${basePath}/brand/icon.svg` },
};

export default function RootLayout({ children }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
