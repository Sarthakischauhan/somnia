# Refreshing the dashboard demo

The demo in `public/app/` is the production dashboard's own output, captured page by page with a sample workspace. A small script (`public/app/demo-shim.js`, source in `scripts/somnia-demo-shim.js`) stands in for the server on a static host:

- Navigation goes to the saved page instead of fetching from the server.
- Memory filters run in the browser over the real rows.
- Forms that change data (resolve conflict, run dream, archive, confidence, sign out) show their effect and say nothing is saved.

To rebuild it:

1. **Database:** run the migrations and `supabase/seed.sql` on a Postgres with pgvector. Without the Supabase CLI, apply `scripts/somnia_supabase_stub.sql` first for the roles, `auth.uid()` and the `extensions` schema.
2. **Sample workspace:** run `python -m scripts.seed_demo` from the repo root against the local API, then `scripts/somnia_seed_extra.sql`, `scripts/somnia_usage_and_times.py` and `scripts/somnia_timeline.py`. These add devices, Gemini usage priced by Somnia's own pricing code, and timestamps spread over two weeks.
3. **Sign-in:** for a local capture, `scripts/fake_supabase_auth.py` answers `/auth/v1/user` for the seeded dev user, and `scripts/somnia_session_cookie.py` prints a matching session cookie. Never deploy either.
4. **Dashboard:** build it with `basePath: "/app"` and run `next start`. Where Google Fonts can't be reached, swap `next/font/google` for `next/font/local` with the same Geist files.
5. **Snapshot:** `python3 scripts/somnia_snapshot.py <out>`, then copy `<out>/app/memories/all/index.html` over `<out>/app/memories/index.html`. In that file, set the filter values in the RSC payload to `false` and the canonical path to `memories`. Inject `<script src="/app/demo-shim.js"></script>` at the top of every page's `<head>`, and copy the result to `public/app/`.
6. **GIFs:** serve the site and run `python3 scripts/somnia_record.py <dir> --all`. Convert each clip with ffmpeg (`fps=12, scale=960`, palettegen + paletteuse) into `public/gifs/`.

If `tiktoken` can't download its encoding files, `scripts/tiktoken_offline_sitecustomize.py` estimates token counts locally (put it on `PYTHONPATH` as `sitecustomize.py`). It's only for local captures.
