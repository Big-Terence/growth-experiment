# video-cuts — Détection de cuts & storyboard sans IA

Outil CLI qui détecte **tous les changements de plan (cuts)** d'une vidéo et extrait
**une image de référence par plan, dans l'ordre**, pour construire un storyboard.

## Pourquoi

Pour analyser une vidéo virale avec un modèle de vision, l'échantillonnage dense
(4 à 10 frames/seconde envoyées à l'API) coûte très cher et rate quand même des
plans courts. La détection de cuts n'a **pas besoin d'IA** : c'est de l'analyse
de signal (différence de contenu entre frames consécutives). C'est exactement ce
que fait le mode supercomputer de Higgsfield sous le capot (ffmpeg/ffprobe).

Résultat : pour une vidéo de 34s avec 30 plans, tu envoies **30 images** au modèle
de vision (une par plan) au lieu de ~340 à 10 fps — **~10x moins cher**, et avec
la garantie de couvrir chaque plan exactement une fois.

## Installation

```bash
# ffmpeg est requis dans tous les cas
sudo apt install ffmpeg        # ou : brew install ffmpeg

# recommandé (meilleure détection) — sinon le script bascule tout seul sur ffmpeg
pip install -r requirements.txt
```

## Installer le CLI partout (`video-cuts`)

L'outil est un CLI autonome. `./install.sh` l'installe au niveau utilisateur :

```bash
git clone --depth 1 -b claude/video-cut-detection-kh2r4m \
  https://github.com/Big-Terence/growth-experiment /tmp/ge \
  && /tmp/ge/install.sh && rm -rf /tmp/ge
```

(Retire `-b claude/video-cut-detection-kh2r4m` une fois la branche mergée sur main.)

Ça installe :
- **le CLI** → `~/.local/bin/video-cuts`, utilisable dans n'importe quel
  terminal : `video-cuts video.mp4 --extreme-motion` ;
- **son manuel pour Claude Code** (skill `detect-cuts`) → `~/.claude/skills/`,
  pour que toutes tes sessions locales sachent quand et comment appeler le CLI
  (« trouve les cuts de cette vidéo » le déclenche ; `/detect-cuts` pour forcer).
  `./install.sh --cli-only` si tu ne veux que le CLI.

Le skill n'est qu'un manuel : le code vit uniquement dans `video_cuts.py`.

## Usage

```bash
# fichier local
python3 video_cuts.py video.mp4

# URL directe (CDN Instagram/TikTok, etc.)
python3 video_cuts.py "https://cdn.example.com/video.mp4" --out output/analyse

# avec planche contact de tous les plans
python3 video_cuts.py video.mp4 --contact-sheet
```

Sorties dans le dossier `--out` (défaut `cuts_output/`) :

| Fichier | Contenu |
|---|---|
| `cuts.json` | timestamps de tous les cuts + liste des plans (start/end/durée/timecode/frame) |
| `frames/shot_001.jpg`… | une image par plan, numérotée dans l'ordre |
| `storyboard.md` | storyboard markdown : image + timecodes de chaque plan |
| `contact_sheet.jpg` | grille de tous les plans (avec `--contact-sheet`) |

## Moteurs de détection

- **`scenedetect`** (défaut si installé) : [PySceneDetect](https://www.scenedetect.com)
  avec `AdaptiveDetector`, robuste aux mouvements de caméra rapides typiques des
  vidéos virales. C'est le standard de l'industrie, 100 % local et gratuit.
- **`ffmpeg`** (fallback automatique, `--engine ffmpeg`) : filtre `scene` de ffmpeg.
  Zéro dépendance Python, un peu moins sensible — baisser `--ffmpeg-threshold`
  (ex. `0.2`) s'il rate des cuts.

## Réglages utiles

| Option | Défaut | Effet |
|---|---|---|
| `--threshold` | `3.0` | sensibilité AdaptiveDetector (plus bas = plus de cuts détectés) |
| `--ffmpeg-threshold` | `0.3` | sensibilité du moteur ffmpeg, 0–1 (plus bas = plus sensible) |
| `--min-scene-len` | `0.25` | durée minimale d'un plan en secondes (anti faux positifs) |
| `--frame-pos` | `start` | image extraite au début (`start`), milieu (`middle`) ou fin (`end`) du plan |
| `--detailed-motion` | off | 3 images par plan : première frame, milieu exact, dernière frame avant le cut suivant — pour donner la continuité du mouvement au modèle de génération (3x plus d'images, à activer seulement quand nécessaire) |
| `--extreme-motion` | off | comme `--detailed-motion`, puis **raffinement récursif** : tant que le mouvement entre deux images consécutives d'un plan est jugé ambigu, une image est insérée au milieu des deux timestamps (bisection), jusqu'à ce que le mouvement soit clair. Les plans calmes ne reçoivent aucune image en plus, les plans rapides en reçoivent jusqu'à `--max-extra-per-shot` (8) |
| `--judge` | `local` | juge de clarté pour `--extreme-motion` : `local` = différence de contenu HSV entre les deux images (gratuit, aucune API) ; `claude` = un modèle de vision (API Anthropic, `ANTHROPIC_API_KEY` requis) juge sémantiquement si le mouvement est interpolable |
| `--motion-threshold` | `30.0` | seuil du juge local (0-255) — plus bas = plus d'images intermédiaires |
| `--judge-model` | `claude-opus-4-8` | modèle pour `--judge claude` (ex. `claude-haiku-4-5` pour réduire le coût) |
| `--detector` | `adaptive` | `content` pour le ContentDetector classique (`--content-threshold`) |

S'il **manque des cuts** : baisse le seuil (`--threshold 2.0` ou `--ffmpeg-threshold 0.2`)
et/ou `--min-scene-len 0.15` pour les montages très rapides.
S'il y a des **faux positifs** (flashs, transitions lumineuses) : monte le seuil ou
`--min-scene-len 0.4`.

Limite connue : les **transitions douces** (fondus enchaînés longs) sont moins bien
détectées que les cuts francs par tous les moteurs de ce type.

## Intégration dans un pipeline d'analyse (réplication de vidéos virales)

1. `python3 video_cuts.py <url_ou_fichier> --out output/<slug>`
2. Lire `output/<slug>/cuts.json` → liste ordonnée des plans avec timestamps.
3. Envoyer **uniquement** les `frames/shot_*.jpg` au modèle de vision (une passe
   par plan : description, cadrage, action, texte à l'écran…).
4. Utiliser ces frames comme **images de référence ordonnées** pour la génération
   (storyboard → image-to-video plan par plan, ex. via Higgsfield).

Le `cuts.json` donne aussi la **durée exacte de chaque plan**, indispensable pour
répliquer le rythme de montage de la vidéo originale.
