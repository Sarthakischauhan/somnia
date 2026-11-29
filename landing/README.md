# Somnia landing site

A standalone static Next.js homepage with an embedded interactive dashboard. The scroll-linked walkthroughs are short MP4s that load only when played. Visitors with reduced motion enabled see still previews instead. The landing deployment does not bundle the dashboard app or require the Somnia API, worker, or database.

## Deploy on Vercel

Import the repository as a Next.js project and set **Root Directory** to `landing`. Keep the default install and build settings. No environment variables are required for the static preview.

The hero embeds the [public sample dashboard](https://somnia-dashboard-demo.vercel.app/app/sessions/) from a separate Vercel project. It uses sample data and does not save changes. Setup commands use `@sarchauhan/code-markdown` and its built-in Copy button. While embedded, the dashboard forwards vertical wheel and touch gestures to the landing page. When refreshing the separate sample deployment, append `scripts/demo-scroll.js` to its `public/app/demo-shim.js` once. The full-page demo keeps its own scrolling.

## Preview locally

From `landing/` (Node.js 20.9+):

```sh
npm ci
npm run dev
```

To preview the production export:

```sh
npm run build
python3 -m http.server 4173 --bind 127.0.0.1 --directory out
```

Open `http://127.0.0.1:4173`. Other static hosts can serve `out/` at the site root.

When refreshing `public/demo/`, capture only a seeded sample workspace. Export stills as WebP and silent walkthroughs as H.264 MP4 with `-pix_fmt yuv420p -movflags +faststart`. Don't copy dashboard HTML, JavaScript, or session data into `public/`.
