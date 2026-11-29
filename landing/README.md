# Somnia landing site

A standalone static Next.js homepage. The product preview is a WebP screenshot of a sample workspace, and the scroll-linked walkthroughs are short MP4s that load only when played. Visitors with reduced motion enabled see still previews instead. The deployment does not include the dashboard app or require the Somnia API, worker, or database.

## Deploy on Vercel

Import the repository as a Next.js project and set **Root Directory** to `landing`. Keep the default install and build settings. No environment variables are required for the static preview.

**Try the live dashboard** loads the [public sample dashboard](https://somnia-dashboard-demo.vercel.app/app/sessions/) from a separate Vercel project, only after the visitor opts in. It uses sample data and does not save changes. To replace it, set `SOMNIA_DEMO_URL` at build time to a separate HTTPS origin that allows the landing site to frame it. Do not link a production or sign-in dashboard.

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
