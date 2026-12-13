"""FastAPI app. Owned by the `runtime` worker. See docs/CONTRACT.md for the API."""

from fastapi import FastAPI

app = FastAPI(title="Swarm Debugger")


@app.get("/api/health")
def health() -> dict:
    return {"ok": True}
