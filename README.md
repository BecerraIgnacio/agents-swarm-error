# agents-swarm-error

Debugger visual de propagación de errores para sistemas multiagente: grafo de ejecución por swimlanes,
seguimiento de propagación, time travel, backward tracing, rollback selectivo y replay contrafactual.

Ver `docs/CONTRACT.md` para arquitectura, API y semántica.

```sh
cd backend && uv run uvicorn app.main:app --reload --port 8000
cd frontend && pnpm install && pnpm dev
```
