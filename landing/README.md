# Somnia landing site

A standalone Next.js site. Its production build exports static files, including a working copy of the dashboard with a sample workspace in `public/app/`. It does not run the Somnia API, worker or database.

From `landing/` (Node.js 20.9+):

```sh
npm ci
npm run dev
npm run build
```

Open `http://localhost:3000` for development. To preview the production export, run `python3 -m http.server 4173 --bind 127.0.0.1 --directory out` and open `http://localhost:4173`.

- **Vercel:** set the project root to `landing` and use the Next.js preset with default build settings. No environment variables are needed.
- **Other static hosts:** publish the contents of `landing/out/` at the site root. The embedded dashboard uses root paths (`/app/...`), so it doesn't work under a subpath.

## What's in it

- `app/`: the page. `hero-demo.jsx` embeds the live dashboard; `agent-ui.jsx` is the agent picker and setup commands; `agents.js` lists the agents and their commands.
- `public/app/`: the dashboard demo (see below).
- `public/gifs/`: short recordings of the demo.
- `public/brand/`: the Somnia mark (`mark.svg`, uses `currentColor`), app icon (`icon.svg`) and wordmark (`wordmark.svg`).
- `public/agents/`: official agent logos, if you add them (see the README there).

See [the demo notes](scripts/README.md) to refresh the dashboard copy, sample data and GIFs.
