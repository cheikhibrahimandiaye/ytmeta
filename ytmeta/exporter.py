"""Écriture du fichier de sortie : un seul JSON pour toutes les chaînes."""

from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path
from typing import Any


def write_output(
    rows: list[dict[str, Any]],
    out_dir: str | Path,
    channels: list[dict[str, Any]] | None = None,
    errors: list[str] | None = None,
) -> Path:
    """Écrit un unique ytmeta_<horodatage>.json et renvoie son chemin.

    Le fichier regroupe toutes les vidéos de toutes les chaînes dans un seul
    tableau `videos`, précédé d'un bloc `meta` auto-descriptif.
    """
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = out_dir / f"ytmeta_{stamp}.json"

    payload = {
        "meta": {
            "generated_at": datetime.now().isoformat(timespec="seconds"),
            "channels": channels or [],
            "video_count": len(rows),
            "error_count": sum(1 for r in rows if r.get("error")) + len(errors or []),
            "errors": errors or [],
        },
        "videos": rows,
    }

    # ensure_ascii=False : les accents restent lisibles dans le fichier.
    # Pas de troncature : les transcripts sont écrits intégralement.
    with path.open("w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)

    return path
