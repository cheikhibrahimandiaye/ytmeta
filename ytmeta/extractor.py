"""Extraction des métadonnées YouTube via yt-dlp.

Aucune dépendance web ici : ce module est utilisable seul, en script comme en
import. Le serveur ne fait que l'appeler.
"""

from __future__ import annotations

import json
import random
import re
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Callable, Iterable

from yt_dlp import YoutubeDL

_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/122.0 Safari/537.36"
)

# Selon le "client" que yt-dlp imite, YouTube renvoie ou non les pistes de
# sous-titres : certains clients répondent `automatic_captions` vide et
# `language=None` alors que la vidéo en possède des dizaines. On essaie donc
# plusieurs clients tant qu'aucune piste n'est trouvée.
_CLIENT_FALLBACKS: tuple[list[str] | None, ...] = (
    None,  # défaut de yt-dlp
    ["android"],
    ["tv_embedded"],
    ["ios"],
)

# Options communes : on ne télécharge jamais de média, seulement des métadonnées.
_BASE_OPTS: dict[str, Any] = {
    "quiet": True,
    "no_warnings": True,
    "skip_download": True,
    "ignoreerrors": False,
    "noprogress": True,
    # Certains environnements Windows resolvent YouTube en IPv6 mais ne
    # parviennent pas a etablir la connexion; forcer IPv4 evite des lignes
    # detaillees vides alors que le listing fonctionne.
    "force_ipv4": True,
}

_HANDLE_RE = re.compile(r"^@[\w.\-]+$")


def normalize_channel_url(raw: str) -> str:
    """Transforme une saisie utilisateur en URL d'onglet /videos exploitable.

    Accepte : @handle seul, youtube.com/@handle, /c/nom, /user/nom,
    /channel/UC..., une URL de playlist (laissée telle quelle), ou une URL
    complète pointant déjà sur un onglet.
    """
    url = raw.strip()
    if not url:
        raise ValueError("lien vide")

    # "@machin" collé seul, sans domaine.
    if _HANDLE_RE.match(url):
        return f"https://www.youtube.com/{url}/videos"

    if not url.startswith(("http://", "https://")):
        url = "https://" + url

    # Une playlist s'extrait directement, sans onglet.
    if "list=" in url:
        return url

    # Onglet déjà présent : ne pas en rajouter un second.
    if re.search(r"/(videos|streams|shorts|playlists|featured)/?$", url):
        return re.sub(r"/$", "", url)

    if re.search(r"/(@[\w.\-]+|c/[^/]+|user/[^/]+|channel/[^/]+)$", url):
        return url.rstrip("/") + "/videos"

    # Autre chose (URL de vidéo par ex.) : on laisse yt-dlp se débrouiller.
    return url


def _hms(seconds: Any) -> str:
    """Formate une durée en H:MM:SS ; chaîne vide si inconnue (live à venir)."""
    if not isinstance(seconds, (int, float)) or seconds < 0:
        return ""
    total = int(seconds)
    h, rem = divmod(total, 3600)
    m, s = divmod(rem, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m}:{s:02d}"


def _iso_date(compact: Any) -> str:
    """'20240115' -> '2024-01-15'. Chaîne vide si absent ou inattendu."""
    if isinstance(compact, str) and len(compact) == 8 and compact.isdigit():
        return f"{compact[:4]}-{compact[4:6]}-{compact[6:]}"
    return ""


def list_videos(channel_url: str, limit: int) -> list[dict[str, Any]]:
    """Liste les `limit` premières vidéos d'une chaîne, sans les détailler.

    `playlistend` fait s'arrêter yt-dlp tôt : c'est ce qui rend le paramètre
    "nombre de vidéos" réellement économe en temps.
    """
    opts = {
        **_BASE_OPTS,
        "extract_flat": "in_playlist",
        "playlistend": max(1, int(limit)),
    }
    with YoutubeDL(opts) as ydl:
        info = ydl.extract_info(normalize_channel_url(channel_url), download=False)

    if not info:
        raise RuntimeError("aucune donnée renvoyée pour ce lien")

    entries = info.get("entries") or []
    # Une URL de vidéo unique ne renvoie pas d'entries : on la traite seule.
    if not entries and info.get("id"):
        entries = [info]

    channel_name = info.get("channel") or info.get("uploader") or info.get("title") or ""
    out: list[dict[str, Any]] = []
    for entry in entries:
        if not entry:
            continue
        vid = entry.get("id")
        if not vid:
            continue
        out.append(
            {
                "video_id": vid,
                "channel_name": entry.get("channel") or entry.get("uploader") or channel_name,
                "channel_url": info.get("channel_url") or info.get("webpage_url") or channel_url,
            }
        )
        if len(out) >= limit:
            break
    return out


def _candidate_langs(pool: dict[str, Any], declared: str | None) -> list[str]:
    """Codes de langue à essayer, du plus fidèle au moins fidèle.

    YouTube propose ~157 traductions automatiques pour une seule vidéo. Prendre
    la première venue donnait de l'abkhaze ou de l'afar sur des vidéos anglaises
    (tri alphabétique : 'aa', 'ab'...). On s'appuie donc sur `language`, que
    YouTube déclare de façon fiable.

    Le suffixe "-orig" ne désigne pas une piste unique : sur une chaîne qui a
    activé le doublage multilingue, YouTube expose une piste "-orig" par doublage
    ('ar-orig', 'bn-orig', 'en-orig'...) dans un ordre arbitraire. Les balayer
    avant `language` donnait de l'arabe sur des vidéos 'en-US' : la langue
    déclarée passe donc toujours en premier.
    """
    if not pool:
        return []

    ordered: list[str] = []

    def add(code: str | None) -> None:
        if code and code in pool and code not in ordered:
            ordered.append(code)

    # 1. La langue déclarée par YouTube, puis sa base ("en-US" -> "en").
    if declared:
        base = declared.split("-")[0]
        add(f"{declared}-orig")
        add(f"{base}-orig")
        add(declared)
        add(base)
        # Variantes régionales : en-US, en-GB...
        for key in pool:
            if key.split("-")[0] == base:
                add(key)

    # 2. Repli : pistes "-orig" quelconques, faute de langue déclarée exploitable.
    for key in pool:
        if key.endswith("-orig"):
            add(key)

    if ordered:
        return ordered

    # 3. Rien de déterminé : YouTube renvoie parfois `language: null`. Sans ce
    # repli, une vidéo pourtant sous-titrée était rapportée "pas de sous-titres".
    # Peu de pistes = pas de traductions automatiques en masse, donc les prendre
    # est sûr. Beaucoup de pistes = on se limite aux langues probables pour ne
    # pas retomber sur de l'abkhaze ou de l'afar.
    if len(pool) <= 12:
        ordered.extend(pool)
    else:
        for code in ("en-orig", "en", "fr-orig", "fr", "es", "pt", "de", "it"):
            add(code)
        for key in pool:
            if key.endswith("-orig"):
                add(key)

    return ordered


def _pick_track(info: dict[str, Any]) -> tuple[list[dict], str, str]:
    """Choisit une piste de sous-titres dans la langue réelle de la vidéo.

    Sous-titres manuels en priorité (meilleure qualité), sinon auto-générés.
    Les traductions automatiques vers d'autres langues sont ignorées.
    """
    declared = info.get("language")

    for key, source in (("subtitles", "manual"), ("automatic_captions", "auto")):
        pool = info.get(key) or {}
        for lang in _candidate_langs(pool, declared):
            if pool.get(lang):
                return pool[lang], lang, source

    return [], "", "none"


def _flatten_json3(payload: dict[str, Any]) -> str:
    """Aplatit le format json3 de YouTube en texte continu."""
    parts: list[str] = []
    for event in payload.get("events") or []:
        for seg in event.get("segs") or []:
            text = seg.get("utf8")
            if text:
                parts.append(text)
    # Les segments auto-générés arrivent en fragments : on recolle puis on
    # normalise les espaces et retours à la ligne.
    return re.sub(r"\s+", " ", "".join(parts)).strip()


def _download_track(url: str, attempts: int = 4) -> str | None:
    """Télécharge une piste, en réessayant sur HTTP 429 (limite de débit).

    YouTube renvoie 429 quand trop de requêtes partent en parallèle. Sans
    réessai, le transcript était perdu alors qu'il existait bel et bien.
    Renvoie None si l'échec persiste.
    """
    for attempt in range(attempts):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": _UA})
            with urllib.request.urlopen(req, timeout=30) as resp:
                return resp.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as exc:
            if exc.code not in (429, 503) or attempt == attempts - 1:
                return None
            # Backoff exponentiel + part aléatoire pour désynchroniser
            # les threads qui se sont fait bloquer en même temps.
            time.sleep(2 ** attempt + random.uniform(0, 1.5))
        except Exception:
            if attempt == attempts - 1:
                return None
            time.sleep(1 + attempt)
    return None


def fetch_transcript(info: dict[str, Any]) -> tuple[str, str, str]:
    """Renvoie (texte, langue, source).

    `source` vaut "manual", "auto", "none" (aucun sous-titre publié) ou
    "failed" (des sous-titres existent mais le téléchargement a échoué) —
    la distinction évite de croire à tort qu'une vidéo n'a pas de transcript.
    """
    formats, lang, source = _pick_track(info)
    if not formats:
        return "", "", "none"

    # On privilégie json3 (structuré) ; sinon on prend ce qui est disponible.
    chosen = next((f for f in formats if f.get("ext") == "json3"), formats[0])
    url = chosen.get("url")
    if not url:
        return "", lang, "failed"

    raw = _download_track(url)
    if raw is None:
        return "", lang, "failed"

    if chosen.get("ext") == "json3":
        try:
            return _flatten_json3(json.loads(raw)), lang, source
        except json.JSONDecodeError:
            return "", lang, "failed"

    # Format texte (vtt/srv) : on retire balises et horodatages.
    text = re.sub(r"<[^>]+>", "", raw)
    text = re.sub(r"^(WEBVTT|Kind:|Language:).*$", "", text, flags=re.MULTILINE)
    text = re.sub(r"^\d+$", "", text, flags=re.MULTILINE)
    text = re.sub(r"^[\d:.,]+\s*-->.*$", "", text, flags=re.MULTILINE)
    return re.sub(r"\s+", " ", text).strip(), lang, source


def _empty_row(video_id: str, channel_name: str, channel_url: str) -> dict[str, Any]:
    return {
        "channel_name": channel_name,
        "channel_url": channel_url,
        "video_id": video_id,
        "video_url": f"https://www.youtube.com/watch?v={video_id}" if video_id else "",
        "title": "",
        "upload_date": "",
        "duration_seconds": None,
        "duration_hms": "",
        "view_count": None,
        "tags": [],
        "description": "",
        "transcript": "",
        "transcript_lang": "",
        "transcript_source": "none",
        "error": None,
    }


def _has_captions(info: dict[str, Any] | None) -> bool:
    if not info:
        return False
    return bool(info.get("subtitles") or info.get("automatic_captions"))


def _extract_info(video_id: str) -> dict[str, Any]:
    """Extrait une vidéo en essayant plusieurs clients YouTube.

    Deux problèmes distincts sont traités ici :
    - le blocage de débit (HTTP 429), par des réessais espacés ;
    - le client qui répond sans aucune piste de sous-titres, en basculant
      sur un autre client. Sans ce repli, une vidéo pourtant sous-titrée
      était rapportée comme "pas de sous-titres".
    """
    url = f"https://www.youtube.com/watch?v={video_id}"
    best: dict[str, Any] | None = None
    last_exc: Exception | None = None

    for clients in _CLIENT_FALLBACKS:
        opts = {**_BASE_OPTS, "writesubtitles": False}
        if clients:
            opts["extractor_args"] = {"youtube": {"player_client": list(clients)}}

        for attempt in range(4):
            try:
                with YoutubeDL(opts) as ydl:
                    info = ydl.extract_info(url, download=False)
                if info:
                    # On garde la première extraction réussie comme repli :
                    # les métadonnées sont bonnes même sans sous-titres.
                    if best is None:
                        best = info
                    if _has_captions(info):
                        return info
                break  # extraction OK mais sans sous-titres : client suivant
            except Exception as exc:
                last_exc = exc
                msg = str(exc)
                # Un 429 mérite d'attendre ; les autres erreurs (format
                # indisponible pour ce client) passent au client suivant.
                network_error = any(
                    marker in msg
                    for marker in ("getaddrinfo failed", "TransportError", "timed out")
                )
                if "429" in msg or "Too Many Requests" in msg or network_error:
                    if attempt < 3:
                        time.sleep(2 ** attempt + random.uniform(0, 1.5))
                        continue
                break

    if best is not None:
        return best
    raise last_exc or RuntimeError("extraction impossible")


def fetch_video(video_id: str, channel_name: str = "", channel_url: str = "") -> dict[str, Any]:
    """Extrait une vidéo complète. Ne lève jamais : les erreurs vont dans `error`."""
    row = _empty_row(video_id, channel_name, channel_url)
    try:
        info = _extract_info(video_id)

        transcript, lang, source = fetch_transcript(info)
        row.update(
            {
                "channel_name": info.get("channel") or info.get("uploader") or channel_name,
                "channel_url": info.get("channel_url") or channel_url,
                "video_url": info.get("webpage_url") or row["video_url"],
                "title": info.get("title") or "",
                "upload_date": _iso_date(info.get("upload_date")),
                "duration_seconds": info.get("duration"),
                "duration_hms": _hms(info.get("duration")),
                "view_count": info.get("view_count"),
                "tags": info.get("tags") or [],
                "description": info.get("description") or "",
                "transcript": transcript,
                "transcript_lang": lang,
                "transcript_source": source,
            }
        )
    except Exception as exc:
        row["error"] = f"{type(exc).__name__}: {exc}"
    return row


def run_job(
    entries: Iterable[dict[str, Any]],
    workers: int = 4,
    progress_cb: Callable[[str, int, int, str], None] | None = None,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Traite plusieurs chaînes en parallèle.

    `entries` : [{"url": ..., "limit": N}, ...]
    `progress_cb(phase, done, total, label)` est appelé à chaque étape.
    Renvoie (lignes, erreurs_de_listing).
    """
    entries = list(entries)
    workers = max(1, min(int(workers), 8))
    errors: list[str] = []
    pending: list[dict[str, Any]] = []

    def report(phase: str, done: int, total: int, label: str = "") -> None:
        if progress_cb:
            progress_cb(phase, done, total, label)

    # Phase 1 : listing. Séquentiel et rapide ; une chaîne en échec n'arrête rien.
    for idx, entry in enumerate(entries, start=1):
        url = str(entry.get("url", "")).strip()
        limit = int(entry.get("limit") or 10)
        report("listing", idx - 1, len(entries), url)
        try:
            found = list_videos(url, limit)
            if not found:
                errors.append(f"{url} : aucune vidéo trouvée")
            pending.extend(found)
        except Exception as exc:
            errors.append(f"{url} : {type(exc).__name__}: {exc}")
    report("listing", len(entries), len(entries), "")

    # Phase 2 : détail. Toutes les vidéos de toutes les chaînes dans un seul
    # pool -> les chaînes progressent simultanément.
    rows: list[dict[str, Any]] = []
    total = len(pending)
    report("running", 0, total, "")
    if total:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futures = {
                pool.submit(
                    fetch_video, item["video_id"], item["channel_name"], item["channel_url"]
                ): item
                for item in pending
            }
            for done, future in enumerate(as_completed(futures), start=1):
                row = future.result()
                rows.append(row)
                report("running", done, total, row.get("title") or row["video_id"])

    # Ordre stable : par chaîne, dans l'ordre du listing d'origine.
    order = {item["video_id"]: i for i, item in enumerate(pending)}
    rows.sort(key=lambda r: order.get(r["video_id"], 10**9))
    return rows, errors
