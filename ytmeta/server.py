"""API locale : lance les extractions et sert l'interface web."""

from __future__ import annotations

import threading
import uuid
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from .exporter import write_output
from .extractor import run_job

ROOT = Path(__file__).resolve().parent.parent
STATIC_DIR = ROOT / "static"
OUTPUT_DIR = ROOT / "output"

app = FastAPI(title="ytmeta")

# État en mémoire : usage local mono-utilisateur, pas de base de données.
_jobs: dict[str, dict[str, Any]] = {}
_lock = threading.Lock()


class Entry(BaseModel):
    url: str
    limit: int = Field(default=10, ge=1, le=5000)


class JobRequest(BaseModel):
    entries: list[Entry]
    workers: int = Field(default=4, ge=1, le=8)


def _update(job_id: str, **fields: Any) -> None:
    with _lock:
        job = _jobs.get(job_id)
        if job is not None:
            job.update(fields)


def _run(job_id: str, entries: list[dict[str, Any]], workers: int) -> None:
    """Exécute un job dans un thread de fond."""

    def progress(phase: str, done: int, total: int, label: str) -> None:
        _update(job_id, status=phase, done=done, total=total, current=label)

    try:
        rows, errors = run_job(entries, workers=workers, progress_cb=progress)
        path = write_output(rows, OUTPUT_DIR, channels=entries, errors=errors)

        # Aperçu léger : le transcript complet reste dans le fichier.
        preview = [
            {
                **{k: v for k, v in row.items() if k != "transcript"},
                "transcript_preview": (row.get("transcript") or "")[:200],
                "transcript_chars": len(row.get("transcript") or ""),
            }
            for row in rows[:20]
        ]

        _update(
            job_id,
            status="done",
            done=len(rows),
            total=len(rows),
            current="",
            file=str(path),
            filename=path.name,
            errors=errors + [r["error"] for r in rows if r.get("error")],
            preview=preview,
        )
    except Exception as exc:
        _update(job_id, status="error", errors=[f"{type(exc).__name__}: {exc}"])


@app.post("/api/jobs")
def create_job(req: JobRequest) -> dict[str, str]:
    entries = [e.model_dump() for e in req.entries if e.url.strip()]
    if not entries:
        raise HTTPException(status_code=400, detail="aucun lien fourni")

    job_id = uuid.uuid4().hex[:12]
    with _lock:
        _jobs[job_id] = {
            "status": "queued",
            "done": 0,
            "total": 0,
            "current": "",
            "errors": [],
            "preview": [],
            "file": None,
            "filename": None,
        }

    threading.Thread(
        target=_run, args=(job_id, entries, req.workers), daemon=True
    ).start()
    return {"job_id": job_id}


@app.get("/api/jobs/{job_id}")
def get_job(job_id: str) -> dict[str, Any]:
    with _lock:
        job = _jobs.get(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="job introuvable")
        return dict(job)


@app.get("/api/jobs/{job_id}/download")
def download(job_id: str) -> FileResponse:
    with _lock:
        job = _jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="job introuvable")
    if not job.get("file"):
        raise HTTPException(status_code=409, detail="extraction non terminée")
    return FileResponse(
        job["file"], media_type="application/json", filename=job["filename"]
    )


app.mount("/", StaticFiles(directory=str(STATIC_DIR), html=True), name="static")


def main() -> None:
    import webbrowser

    import uvicorn

    url = "http://127.0.0.1:8765"
    threading.Timer(1.5, lambda: webbrowser.open(url)).start()
    print(f"ytmeta -> {url}")
    uvicorn.run(app, host="127.0.0.1", port=8765, log_level="warning")


if __name__ == "__main__":
    main()
