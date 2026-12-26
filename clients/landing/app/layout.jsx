import './site.css';

const basePath = process.env.NEXT_PUBLIC_BASE_PATH || '';

export const metadata = {
  title: 'Somnia: memory for coding agents',
  description: 'Somnia turns every agent session into memory while your agents sleep. The next one starts where the last one stopped.',
  icons: { icon: `${basePath}/brand/icon.svg` },
};

export default function RootLayout({ children }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
