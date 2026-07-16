---
name: detect-cuts
description: Détecte tous les cuts d'une vidéo (sans IA — PySceneDetect/ffmpeg) et extrait des images de référence ordonnées par plan (1 image, 3 avec --detailed-motion, ou raffinement adaptatif avec --extreme-motion). Utiliser dès qu'il faut analyser les plans d'une vidéo, détecter des changements de scène, récupérer les timestamps de cuts, construire un storyboard, ou capturer la continuité du mouvement de chaque plan pour répliquer/générer une vidéo virale. Args - chemin local ou URL de la vidéo.
---

# Détection de cuts & storyboard

## Choix du mode

| L'utilisateur veut… | Mode |
|---|---|
| Les cuts, un storyboard, une image de référence par plan | défaut (1 image/plan) |
| Analyser/décrire chaque plan avec un modèle de vision | défaut (1 image/plan) |
| La continuité du mouvement (début/milieu/fin de chaque plan) | `--detailed-motion` |
| Répliquer/générer la vidéo, mouvements rapides, un maximum de contexte | `--extreme-motion` |

Toujours commencer par le mode défaut sauf si la demande implique la
génération/réplication du mouvement. Ne jamais cumuler les flags entre eux.

## Étapes

Le script `video_cuts.py` et son `requirements.txt` vivent dans le répertoire
de base de ce skill (indiqué au chargement) — noté `<SKILL_DIR>` ci-dessous.
Le skill est autonome : il fonctionne dans n'importe quel projet.

1. Vérifier les prérequis (une seule fois par session) :
   ```bash
   which ffmpeg || sudo apt install -y ffmpeg
   python3 -c "import scenedetect" 2>/dev/null || pip install -r "<SKILL_DIR>/requirements.txt"
   ```
2. Lancer la détection (l'argument peut être un fichier local ou une URL http(s)) :
   ```bash
   python3 "<SKILL_DIR>/video_cuts.py" "<video>" --out output/<slug> --contact-sheet
   ```
3. Lire `output/<slug>/cuts.json` :
   - `cut_timestamps` : tous les timestamps de cuts en secondes ;
   - `shots[]` : chaque plan avec `start`, `end`, `duration`, timecodes et le
     chemin de sa frame (`frames/shot_NNN.jpg`).
4. Pour l'analyse vision : envoyer **uniquement** les `frames/shot_*.jpg` au modèle
   (une image par plan) — jamais d'échantillonnage dense à N fps.
5. Pour le storyboard : les frames sont déjà ordonnées ; `storyboard.md` est généré
   automatiquement avec image + timecodes par plan.

## Si le résultat semble faux

- Cuts manquants → `--threshold 2.0`, et `--min-scene-len 0.15` pour les montages
  très rapides. Avec `--engine ffmpeg` → `--ffmpeg-threshold 0.2`.
- Trop de cuts (flashs, transitions lumineuses) → `--threshold 4.0` ou
  `--min-scene-len 0.4`.
- Frame de transition floue au début d'un plan → `--frame-pos middle`.

## Mode continuité de mouvement (--detailed-motion)

Off par défaut (triple le nombre d'images). L'activer quand l'utilisateur veut
répliquer/générer la vidéo et a besoin du mouvement complet de chaque plan :
3 images par plan — première frame (`shot_NNN_a_start.jpg`), milieu
(`shot_NNN_b_mid.jpg`), dernière frame avant le cut suivant
(`shot_NNN_c_end.jpg`). Dans `cuts.json`, chaque plan gagne alors un objet
`frames` avec `start`/`middle`/`end` (time + path). Le tri alphabétique des
fichiers = ordre chronologique.

## Mode raffinement extrême (--extreme-motion)

Pour les vidéos avec des mouvements très rapides où 3 images par plan ne
suffisent pas : après les ancres début/milieu/fin, un juge vérifie chaque paire
d'images consécutives et insère une image au milieu des deux timestamps si le
mouvement est ambigu, récursivement (bisection), jusqu'à ce que le mouvement
soit clair. Les plans calmes ne reçoivent rien, les plans d'action jusqu'à 8
images en plus (`--max-extra-per-shot`).

- Juge par défaut : `local` (diff HSV, gratuit). `--judge claude` = jugement
  sémantique par modèle de vision (nécessite `ANTHROPIC_API_KEY` et
  `pip install anthropic`).
- Fichiers : `shot_NNN_t<ms>.jpg` (tri alphabétique = chronologique) ;
  `cuts.json` → `frames` = liste `[{role: start|refine|middle|end, time, path}]`.
- Trop/pas assez d'images → ajuster `--motion-threshold` (défaut 30, plus bas
  = plus d'images).
