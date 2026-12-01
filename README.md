# ytmeta

Extraction des métadonnées de vidéos YouTube pour plusieurs chaînes à la fois,
regroupées dans **un seul fichier JSON**.

## Lancement

Double-clique sur `run.bat`. Le navigateur s'ouvre sur http://127.0.0.1:8765.

Aucune clé API YouTube n'est nécessaire.

## Utilisation

Colle un lien de chaîne par ligne. Le nombre de vidéos peut être précisé
directement à la fin de chaque ligne :

```
https://www.youtube.com/@chaine1 30
@chaine2 10
https://www.youtube.com/channel/UCxxxxxxxxxxxx
```

Les lignes sans nombre utilisent la valeur « nombre de vidéos par défaut ».
Les chaînes sont traitées **simultanément**, pas l'une après l'autre.

Formats de lien acceptés : `@handle` seul, `youtube.com/@handle`, `/c/nom`,
`/user/nom`, `/channel/UC...`, une URL de playlist, une URL de vidéo.

## Sortie

Un unique fichier `output/ytmeta_<date>_<heure>.json` :

```json
{
  "meta": {
    "generated_at": "...",
    "channels": [{ "url": "...", "limit": 30 }],
    "video_count": 42,
    "error_count": 0,
    "errors": []
  },
  "videos": [
    {
      "channel_name": "...",
      "channel_url": "...",
      "video_id": "...",
      "video_url": "...",
      "title": "...",
      "upload_date": "2024-01-15",
      "duration_seconds": 733,
      "duration_hms": "12:13",
      "view_count": 15230,
      "tags": ["tag1", "tag2"],
      "description": "...",
      "transcript": "...",
      "transcript_lang": "en-orig",
      "transcript_source": "auto",
      "error": null
    }
  ]
}
```

Toutes les vidéos de toutes les chaînes sont dans le même tableau `videos` ;
le champ `channel_name` permet de les distinguer.

## À savoir

- **Transcript** : provient des sous-titres YouTube, manuels en priorité (meilleure
  qualité), sinon auto-générés. La langue retenue est la **langue réellement parlée**
  dans la vidéo, déterminée par le champ `language` de YouTube. Une vidéo anglaise
  propose souvent ~157 traductions automatiques : elles sont ignorées, seule la
  piste d'origine (`en-orig` ou `en`) est prise.

  Le champ `transcript_source` indique ce qui s'est passé :

  | Valeur | Signification |
  |---|---|
  | `manual` | Sous-titres écrits par la chaîne — la meilleure qualité |
  | `auto` | Sous-titres auto-générés par YouTube |
  | `none` | La vidéo n'a réellement aucun sous-titre publié |
  | `failed` | Des sous-titres existent, mais le téléchargement a échoué |

  Un `failed` signale presque toujours une limite de débit YouTube (HTTP 429).
  L'app réessaie automatiquement 4 fois avec des délais croissants ; si le
  problème persiste, relance avec moins de téléchargements simultanés (2 ou 3).

- **Repli multi-clients** : selon le « client » que yt-dlp imite (web, android,
  tv…), YouTube renvoie parfois *aucune* piste de sous-titres et `language=None`
  pour une vidéo qui en possède pourtant des dizaines. L'app détecte ce cas et
  réessaie automatiquement avec d'autres clients (`android`, `tv_embedded`,
  `ios`). Cela corrige aussi les métadonnées, qui peuvent être incomplètes sur
  ces réponses tronquées.

- **Si tout ressort en `none`** : lance `py diagnostic.py` à la racine du projet.
  Le script teste chaque client sur une vidéo connue et affiche le nombre de
  pistes trouvées — de quoi identifier si le blocage vient de yt-dlp, du réseau
  ou d'une version à mettre à jour (`py -m pip install -U yt-dlp`).
- **Erreurs isolées** : une vidéo privée, supprimée ou un lien invalide n'arrête
  jamais le lot. L'erreur est consignée (champ `error` de la vidéo, ou
  `meta.errors` pour un lien entier) et le reste continue.
- **Téléchargements simultanés** : 4 par défaut. Au-delà de 8, YouTube commence à
  renvoyer des erreurs 429 (trop de requêtes).
- **Shorts et lives** : présents selon les chaînes. Les lives à venir n'ont ni
  durée ni vues — ces champs restent `null`.

## Utilisation sans interface

Le module d'extraction ne dépend pas du serveur web :

```python
from ytmeta.extractor import run_job
from ytmeta.exporter import write_output

rows, errors = run_job([{"url": "@chaine", "limit": 5}], workers=4)
print(write_output(rows, "output", errors=errors))
```

## Structure

```
ytmeta/extractor.py   listing, métadonnées, transcripts, parallélisme
ytmeta/exporter.py    écriture du JSON consolidé
ytmeta/server.py      API locale + service de l'interface
static/               interface web (sans framework ni CDN)
output/               fichiers générés
```
