# growth-experiment

Outillage pour analyser et répliquer des vidéos virales.

## Outil principal : `video_cuts.py`

Détecte tous les cuts d'une vidéo (sans IA, via PySceneDetect ou le filtre scene
de ffmpeg) et extrait une image par plan pour construire un storyboard ordonné.

```bash
python3 video_cuts.py <fichier_ou_url> --out output/<slug> [--contact-sheet]
```

Sorties : `cuts.json` (timestamps des cuts + plans), `frames/shot_*.jpg`
(une image par plan, ordonnée), `storyboard.md`, `contact_sheet.jpg`.

Règles pour Claude :

- **Ne jamais échantillonner une vidéo à N fps pour trouver les plans** — toujours
  lancer `video_cuts.py` d'abord, puis n'analyser que les `frames/shot_*.jpg`
  (une image par plan suffit).
- Prérequis : `ffmpeg` installé ; `pip install -r requirements.txt` pour le moteur
  PySceneDetect (recommandé). Sans lui, le script bascule seul sur ffmpeg.
- S'il manque des cuts : `--threshold 2.0` (scenedetect) ou `--ffmpeg-threshold 0.2`.
  Montages très rapides : ajouter `--min-scene-len 0.15`.
- `cuts.json` contient la durée exacte de chaque plan — l'utiliser pour répliquer
  le rythme de montage.
- `--detailed-motion` (off par défaut) : 3 images par plan (première frame, milieu,
  dernière frame avant le cut suivant) — à activer uniquement quand on a besoin de
  la continuité du mouvement pour la génération, car ça triple le nombre d'images.
- `--extreme-motion` (off par défaut) : detailed-motion + bisection récursive — si
  le mouvement entre deux images consécutives est ambigu (juge local HSV gratuit,
  ou `--judge claude` pour un jugement IA), une image est insérée entre les deux,
  récursivement. En mode extrême, `frames` dans cuts.json est une liste ordonnée
  `[{role: start|refine|middle|end, time, path}]` et les fichiers sont nommés
  `shot_NNN_t<ms>.jpg` (tri alphabétique = chronologique).
