# @somnia/api (`packages/api/`)

Reusable TypeScript client and OpenAPI schema generated from `server/`.

## Feature Map (`src/`)

| File | Responsibility |
| --- | --- |
| `schema.d.ts` | Auto-generated OpenAPI types from `server/scripts/export_openapi.py` (do not hand-edit) |
| `types.ts` | Ergonomic domain aliases (`Memory`, `MemoryDetail`, `ConflictView`, `DreamRun`, etc.) and sort/scope constants |
| `client.ts` | Framework-agnostic `createSomniaClient`, `ApiError`, and `unwrap` over `openapi-fetch` |
| `index.ts` | Public barrel exports for `@somnia/api` |

## Regenerating Schema

```bash
cd clients/dashboard && npm run gen:api
```
