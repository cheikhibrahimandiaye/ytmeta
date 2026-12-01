"""Diagnostic : quel client YouTube permet de TELECHARGER les sous-titres ?

Lister les pistes ne suffit pas : YouTube exige parfois un "PO token" et le
telechargement renvoie alors du vide. Ce script va donc jusqu'au bout
(telechargement reel) pour chaque client.

Lance :  py diagnostic.py
Puis copie-colle toute la sortie.
"""

import sys
import urllib.request

from yt_dlp import YoutubeDL
from yt_dlp.version import __version__ as ytdlp_version

VID = "pPOKRGGTEDc"  # Mr. Finance - The Economics of Owning a Casino

CLIENTS = [
    None, ["android"], ["ios"], ["tv"], ["tv_embedded"],
    ["web"], ["mweb"], ["web_embedded"], ["android_vr"],
]

UA = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/122.0"

print(f"python : {sys.version.split()[0]}")
print(f"yt-dlp : {ytdlp_version}")
print(f"video  : {VID}\n")
print(f"{'client':14} {'pistes':>7}  {'langue':10} telechargement")
print("-" * 62)

for clients in CLIENTS:
    label = clients[0] if clients else "(defaut)"
    opts = {"quiet": True, "no_warnings": True, "skip_download": True}
    if clients:
        opts["extractor_args"] = {"youtube": {"player_client": list(clients)}}

    try:
        with YoutubeDL(opts) as ydl:
            info = ydl.extract_info(
                f"https://www.youtube.com/watch?v={VID}", download=False
            )
    except Exception as exc:
        print(f"{label:14} {'--':>7}  {'--':10} EXTRACTION ECHEC: "
              f"{type(exc).__name__}")
        continue

    subs = info.get("subtitles") or {}
    autos = info.get("automatic_captions") or {}
    pool = subs or autos
    total = len(subs) + len(autos)
    lang = str(info.get("language"))

    if not pool:
        print(f"{label:14} {total:>7}  {lang:10} AUCUNE PISTE listee")
        continue

    # On tente un telechargement reel : c'est le seul test qui compte.
    key = next((k for k in ("en-orig", "en") if k in pool), sorted(pool)[0])
    fmts = pool[key]
    chosen = next((f for f in fmts if f.get("ext") == "json3"), fmts[0])
    try:
        req = urllib.request.Request(chosen["url"], headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=30) as r:
            body = r.read()
        verdict = f"OK {len(body)} octets ({key})"
        if len(body) < 200:
            verdict += "  <-- VIDE !"
    except Exception as exc:
        verdict = f"ECHEC {type(exc).__name__}: {str(exc)[:40]}"

    print(f"{label:14} {total:>7}  {lang:10} {verdict}")

print("\nSi une ligne affiche 'OK' avec beaucoup d'octets, ce client fonctionne.")
