#!/usr/bin/env python3
"""
video_cuts.py — Détection de cuts et extraction de plans pour storyboard.

Détecte tous les changements de plan (cuts) d'une vidéo SANS modèle d'IA,
puis extrait une image de référence par plan, dans l'ordre, pour construire
un storyboard. Conçu pour remplacer l'échantillonnage dense (N frames/sec
envoyées à un modèle de vision) par 1 seule image par plan.

Moteurs de détection :
  - scenedetect (défaut) : PySceneDetect, AdaptiveDetector ou ContentDetector.
    Robuste aux mouvements de caméra rapides (vidéos virales TikTok/Reels).
  - ffmpeg : filtre `select gt(scene,threshold)`. Aucune dépendance Python.

Usage :
  python3 video_cuts.py video.mp4
  python3 video_cuts.py "https://cdn.exemple.com/video.mp4" --out output/analyse
  python3 video_cuts.py video.mp4 --engine ffmpeg --ffmpeg-threshold 0.3
  python3 video_cuts.py video.mp4 --frame-pos middle --contact-sheet
  python3 video_cuts.py video.mp4 --detailed-motion   # 3 images/plan (début/milieu/fin)

Sorties (dans --out, défaut ./cuts_output) :
  cuts.json          timestamps de tous les cuts + liste des plans
  frames/shot_*.jpg  une image par plan, ordonnée
  storyboard.md      storyboard markdown (image + timecodes par plan)
  contact_sheet.jpg  planche contact de tous les plans (--contact-sheet)
"""

import argparse
import json
import math
import re
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path

DOWNLOAD_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)


def die(msg: str) -> None:
    print(f"erreur: {msg}", file=sys.stderr)
    sys.exit(1)


def run(cmd: list, **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, **kw)


def check_binaries() -> None:
    for binary in ("ffmpeg", "ffprobe"):
        if shutil.which(binary) is None:
            die(f"{binary} introuvable — installe ffmpeg (apt install ffmpeg / brew install ffmpeg)")


def download(url: str, dest: Path) -> Path:
    print(f"→ téléchargement de {url[:80]}…")
    req = urllib.request.Request(url, headers={"User-Agent": DOWNLOAD_UA})
    with urllib.request.urlopen(req, timeout=120) as resp, open(dest, "wb") as f:
        shutil.copyfileobj(resp, f)
    size_mb = dest.stat().st_size / 1e6
    print(f"  ok ({size_mb:.1f} Mo)")
    return dest


def probe(video: Path) -> dict:
    """Métadonnées vidéo via ffprobe (durée, dimensions, fps)."""
    proc = run([
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height,r_frame_rate,codec_name:format=duration",
        "-of", "json", str(video),
    ])
    if proc.returncode != 0:
        die(f"ffprobe a échoué sur {video} : {proc.stderr.strip()}")
    data = json.loads(proc.stdout)
    stream = data["streams"][0]
    num, den = stream["r_frame_rate"].split("/")
    fps = float(num) / float(den or 1)
    return {
        "path": str(video),
        "codec": stream.get("codec_name"),
        "width": stream.get("width"),
        "height": stream.get("height"),
        "fps": round(fps, 3),
        "duration": float(data["format"]["duration"]),
    }


def detect_scenedetect(video: Path, meta: dict, args) -> list:
    """Retourne les timestamps (s) de début de chaque nouveau plan (hors t=0)."""
    from scenedetect import detect
    from scenedetect.detectors import AdaptiveDetector, ContentDetector

    min_len_frames = max(1, round(args.min_scene_len * meta["fps"]))
    if args.detector == "adaptive":
        detector = AdaptiveDetector(
            adaptive_threshold=args.threshold, min_scene_len=min_len_frames
        )
    else:
        detector = ContentDetector(
            threshold=args.content_threshold, min_scene_len=min_len_frames
        )
    scenes = detect(str(video), detector, show_progress=not args.quiet, start_in_scene=True)
    # `.seconds` (scenedetect >= 0.7) avec repli sur get_seconds() (0.6.x).
    return [
        start.seconds if hasattr(start, "seconds") else start.get_seconds()
        for start, _ in scenes[1:]
    ]


def detect_ffmpeg(video: Path, meta: dict, args) -> list:
    """Fallback sans dépendance Python : filtre scene de ffmpeg."""
    proc = run([
        "ffmpeg", "-hide_banner", "-i", str(video),
        "-filter:v", f"select='gt(scene,{args.ffmpeg_threshold})',metadata=print:file=-",
        "-an", "-f", "null", "-",
    ])
    cuts = [float(m) for m in re.findall(r"pts_time:([0-9.]+)", proc.stdout)]
    # Applique l'écart minimum entre deux cuts (équivalent min_scene_len).
    filtered, last = [], 0.0
    for t in cuts:
        if t - last >= args.min_scene_len:
            filtered.append(t)
            last = t
    return filtered


def build_shots(cuts: list, duration: float) -> list:
    bounds = [0.0] + cuts + [duration]
    shots = []
    for i in range(len(bounds) - 1):
        start, end = bounds[i], bounds[i + 1]
        shots.append({
            "index": i + 1,
            "start": round(start, 3),
            "end": round(end, 3),
            "duration": round(end - start, 3),
            "start_tc": to_timecode(start),
            "end_tc": to_timecode(end),
        })
    return shots


def to_timecode(seconds: float) -> str:
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{int(h):02d}:{int(m):02d}:{s:06.3f}"


def frame_content_delta(path_a: Path, path_b: Path) -> float:
    """Différence de contenu HSV moyenne entre deux images (échelle 0-255) —
    même famille de métrique que le ContentDetector de PySceneDetect."""
    import cv2
    a = cv2.imread(str(path_a))
    b = cv2.imread(str(path_b))
    if a is None or b is None:
        return 0.0
    size = (256, 256)
    a = cv2.cvtColor(cv2.resize(a, size), cv2.COLOR_BGR2HSV).astype("float32")
    b = cv2.cvtColor(cv2.resize(b, size), cv2.COLOR_BGR2HSV).astype("float32")
    return float(abs(a - b).mean())


CLAUDE_JUDGE_PROMPT = (
    "These are two consecutive reference frames from the SAME shot of a video, "
    "captured {gap_ms} ms apart. A video generation model will use them as "
    "keyframes and must recreate the motion between them. Is the motion between "
    "these two frames unambiguous — could the in-between movement be interpolated "
    "with confidence? Answer clear=false if significant action, pose change, or "
    "camera movement happens between them that these two frames do not capture."
)


def make_judge(args):
    """Retourne judge(path_a, path_b, gap_s) -> True si le mouvement entre les
    deux images est ambigu et qu'il faut insérer une image intermédiaire."""
    if args.judge == "claude":
        return make_claude_judge(args)

    try:
        import cv2  # noqa: F401
    except ImportError:
        die("le juge local nécessite OpenCV : pip install opencv-python-headless")

    def local_judge(path_a: Path, path_b: Path, gap_s: float) -> bool:
        return frame_content_delta(path_a, path_b) > args.motion_threshold

    return local_judge


def make_claude_judge(args):
    try:
        import anthropic
    except ImportError:
        die("--judge claude nécessite le SDK Anthropic : pip install anthropic")
    import base64
    import cv2

    client = anthropic.Anthropic()
    schema = {
        "type": "object",
        "properties": {
            "clear": {"type": "boolean"},
            "reason": {"type": "string"},
        },
        "required": ["clear", "reason"],
        "additionalProperties": False,
    }

    def image_block(path: Path) -> dict:
        img = cv2.imread(str(path))
        h, w = img.shape[:2]
        if w > 512:
            img = cv2.resize(img, (512, round(h * 512 / w)))
        _, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 80])
        return {
            "type": "image",
            "source": {
                "type": "base64",
                "media_type": "image/jpeg",
                "data": base64.b64encode(buf.tobytes()).decode(),
            },
        }

    def judge(path_a: Path, path_b: Path, gap_s: float) -> bool:
        response = client.messages.create(
            model=args.judge_model,
            max_tokens=256,
            output_config={"format": {"type": "json_schema", "schema": schema}},
            messages=[{
                "role": "user",
                "content": [
                    image_block(path_a),
                    image_block(path_b),
                    {"type": "text",
                     "text": CLAUDE_JUDGE_PROMPT.format(gap_ms=round(gap_s * 1000))},
                ],
            }],
        )
        if response.stop_reason == "refusal":
            return False
        try:
            return not json.loads(response.content[0].text)["clear"]
        except (ValueError, KeyError, IndexError):
            print("  ⚠ réponse du juge illisible, paire considérée claire",
                  file=sys.stderr)
            return False

    return judge


def grab_frame(video: Path, t: float, dest: Path,
               retry_step: float = 0.0, retries: int = 0):
    """Extrait une frame à t. En cas d'échec (fin de flux), recule de
    retry_step par tentative. Retourne le temps de seek utilisé, ou None."""
    for i in range(retries + 1):
        seek = max(0.0, t - i * retry_step)
        proc = run([
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-ss", f"{seek:.3f}", "-i", str(video),
            "-frames:v", "1", "-q:v", "2", str(dest),
        ])
        if proc.returncode == 0 and dest.exists():
            return seek
    return None


def extract_frames(video: Path, meta: dict, shots: list, out_dir: Path, args) -> None:
    frames_dir = out_dir / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    frame_step = 1.0 / meta["fps"]
    for shot in shots:
        if args.detailed_motion:
            # 3 images par plan : première frame, milieu, dernière frame avant
            # le cut suivant — pour donner la continuité du mouvement au modèle.
            last_frame_t = max(shot["start"], shot["end"] - frame_step)
            # Les suffixes a/b/c gardent l'ordre chronologique en tri alphabétique.
            targets = [
                ("start", "a_start", shot["start"], shot["start"]),
                ("middle", "b_mid", shot["start"] + shot["duration"] / 2,
                 shot["start"] + shot["duration"] / 2),
                # seek une demi-frame avant la dernière frame du plan pour ne
                # jamais attraper la première frame du plan suivant
                ("end", "c_end", max(shot["start"], last_frame_t - 0.5 * frame_step),
                 last_frame_t),
            ]
            shot["frames"] = {}
            for key, suffix, seek_t, frame_t in targets:
                seek_t = min(max(seek_t, 0.0), meta["duration"] - frame_step)
                path = frames_dir / f"shot_{shot['index']:03d}_{suffix}.jpg"
                used = grab_frame(video, seek_t, path,
                                  retry_step=frame_step, retries=3)
                if used is not None:
                    shot["frames"][key] = {
                        "time": round(frame_t if used == seek_t else used, 3),
                        "path": str(path.relative_to(out_dir)),
                    }
                else:
                    print(f"  ⚠ extraction échouée pour le plan {shot['index']} "
                          f"({key}, t={seek_t:.3f}s)", file=sys.stderr)
            if "start" in shot["frames"]:
                shot["frame_time"] = shot["frames"]["start"]["time"]
                shot["frame"] = shot["frames"]["start"]["path"]
            continue

        if args.frame_pos == "start":
            # +2 frames pour éviter la frame de transition exacte au cut.
            t = shot["start"] + min(2 * frame_step, shot["duration"] * 0.25)
        elif args.frame_pos == "end":
            t = max(shot["start"], shot["end"] - 2 * frame_step)
        else:  # middle
            t = shot["start"] + shot["duration"] / 2
        t = min(max(t, 0.0), meta["duration"] - frame_step)
        frame_path = frames_dir / f"shot_{shot['index']:03d}.jpg"
        used = grab_frame(video, t, frame_path, retry_step=frame_step, retries=3)
        if used is None:
            print(f"  ⚠ extraction échouée pour le plan {shot['index']} (t={t:.3f}s)",
                  file=sys.stderr)
            continue
        shot["frame_time"] = round(used, 3)
        shot["frame"] = str(frame_path.relative_to(out_dir))


def extract_frames_extreme(video: Path, meta: dict, shots: list,
                           out_dir: Path, args) -> None:
    """Mode --extreme-motion : ancres début/milieu/fin par plan, puis bisection
    récursive — tant qu'un juge (local ou IA) trouve le mouvement ambigu entre
    deux images consécutives, on insère une image au milieu des deux timestamps.
    Fichiers nommés shot_NNN_t<ms>.jpg : tri alphabétique = ordre chronologique."""
    frames_dir = out_dir / "frames"
    frames_dir.mkdir(parents=True, exist_ok=True)
    step = 1.0 / meta["fps"]
    judge = make_judge(args)
    total_extra = 0

    for shot in shots:
        used_ms = set()

        def grab_at(t: float, role: str):
            ms = round(t * 1000)
            if ms in used_ms:
                return None
            # pour la dernière frame d'un plan, seek une demi-frame plus tôt
            # afin de ne pas attraper la première frame du plan suivant
            seek = t - 0.5 * step if role == "end" else t
            seek = min(max(seek, shot["start"] if role != "start" else 0.0),
                       meta["duration"] - step)
            path = frames_dir / f"shot_{shot['index']:03d}_t{ms:07d}.jpg"
            if grab_frame(video, seek, path, retry_step=step, retries=3) is None:
                print(f"  ⚠ extraction échouée pour le plan {shot['index']} "
                      f"(t={t:.3f}s)", file=sys.stderr)
                return None
            used_ms.add(ms)
            return {"role": role, "time": round(t, 3),
                    "path": str(path.relative_to(out_dir))}

        last_t = max(shot["start"], shot["end"] - step)
        entries = [e for e in (
            grab_at(shot["start"], "start"),
            grab_at(shot["start"] + shot["duration"] / 2, "middle"),
            grab_at(last_t, "end"),
        ) if e]
        entries.sort(key=lambda e: e["time"])

        budget = args.max_extra_per_shot
        stack = [(entries[i], entries[i + 1], 1)
                 for i in range(len(entries) - 1)]
        while stack and budget > 0:
            a, b, depth = stack.pop()
            if depth > args.max_refine_depth or (b["time"] - a["time"]) < 2.5 * step:
                continue
            if not judge(out_dir / a["path"], out_dir / b["path"],
                         b["time"] - a["time"]):
                continue
            mid = grab_at((a["time"] + b["time"]) / 2, "refine")
            if mid is None:
                continue
            entries.append(mid)
            budget -= 1
            total_extra += 1
            stack.append((a, mid, depth + 1))
            stack.append((mid, b, depth + 1))

        entries.sort(key=lambda e: e["time"])
        shot["frames"] = entries
        if entries:
            shot["frame_time"] = entries[0]["time"]
            shot["frame"] = entries[0]["path"]

    n_frames = sum(len(s.get("frames", [])) for s in shots)
    print(f"→ raffinement du mouvement : {total_extra} images ajoutées "
          f"({n_frames} images au total)")


def write_storyboard(shots: list, meta: dict, out_dir: Path) -> None:
    lines = [
        "# Storyboard",
        "",
        f"Vidéo : `{Path(meta['path']).name}` — {meta['duration']:.2f}s, "
        f"{meta['width']}x{meta['height']} @ {meta['fps']}fps — "
        f"**{len(shots)} plans** ({len(shots) - 1} cuts)",
        "",
    ]
    for shot in shots:
        lines += [
            f"## Plan {shot['index']} — {shot['start_tc']} → {shot['end_tc']} "
            f"({shot['duration']:.2f}s)",
            "",
        ]
        if isinstance(shot.get("frames"), list):  # mode --extreme-motion
            lines += [
                " ".join(f"![{e['role']}]({e['path']})" for e in shot["frames"]),
                "",
                "_" + " · ".join(f"{e['role']} {e['time']:.3f}s"
                                 for e in shot["frames"]) + "_",
                "",
            ]
        elif shot.get("frames"):  # mode --detailed-motion : début / milieu / fin
            f = shot["frames"]
            cells = [
                f"![{k}]({f[k]['path']})" if k in f else "—"
                for k in ("start", "middle", "end")
            ]
            times = [f"{f[k]['time']:.3f}s" if k in f else "—"
                     for k in ("start", "middle", "end")]
            lines += [
                f"| début ({times[0]}) | milieu ({times[1]}) | fin ({times[2]}) |",
                "|---|---|---|",
                f"| {cells[0]} | {cells[1]} | {cells[2]} |",
                "",
            ]
        elif shot.get("frame"):
            lines += [f"![Plan {shot['index']}]({shot['frame']})", ""]
    (out_dir / "storyboard.md").write_text("\n".join(lines), encoding="utf-8")


def write_contact_sheet(shots: list, out_dir: Path, mode: str = "single") -> None:
    # Le glob trie alphabétiquement = ordre chronologique (suffixes a/b/c ou t<ms>).
    n_frames = len(sorted((out_dir / "frames").glob("shot_*.jpg")))
    if n_frames == 0:
        return
    # En mode détaillé : 3 colonnes → une ligne = un plan (début|milieu|fin).
    cols = {"detailed": 3, "extreme": 6}.get(mode, min(5, n_frames))
    rows = math.ceil(n_frames / cols)
    scale = {"detailed": 240, "extreme": 200}.get(mode, 320)
    sheet = out_dir / "contact_sheet.jpg"
    proc = run([
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
        "-framerate", "1", "-pattern_type", "glob",
        "-i", str(out_dir / "frames" / "shot_*.jpg"),
        "-vf", f"scale={scale}:-1,tile={cols}x{rows}",
        "-frames:v", "1", "-q:v", "3", str(sheet),
    ])
    if proc.returncode == 0:
        print(f"→ planche contact : {sheet}")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Détecte les cuts d'une vidéo et extrait une image par plan (storyboard).",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("input", help="chemin local ou URL http(s) de la vidéo")
    parser.add_argument("--out", default="cuts_output", help="dossier de sortie")
    parser.add_argument("--engine", choices=["auto", "scenedetect", "ffmpeg"], default="auto",
                        help="moteur de détection")
    parser.add_argument("--detector", choices=["adaptive", "content"], default="adaptive",
                        help="détecteur PySceneDetect (adaptive = robuste au motion)")
    parser.add_argument("--threshold", type=float, default=3.0,
                        help="seuil AdaptiveDetector (plus bas = plus sensible)")
    parser.add_argument("--content-threshold", type=float, default=27.0,
                        help="seuil ContentDetector")
    parser.add_argument("--ffmpeg-threshold", type=float, default=0.3,
                        help="seuil du moteur ffmpeg, 0-1 (plus bas = plus sensible)")
    parser.add_argument("--min-scene-len", type=float, default=0.25,
                        help="durée minimale d'un plan en secondes")
    parser.add_argument("--frame-pos", choices=["start", "middle", "end"], default="start",
                        help="position de l'image extraite dans chaque plan")
    parser.add_argument("--detailed-motion", action="store_true",
                        help="extrait 3 images par plan (première frame, milieu, dernière "
                             "frame avant le cut suivant) pour la continuité du mouvement ; "
                             "ignore --frame-pos")
    parser.add_argument("--extreme-motion", action="store_true",
                        help="comme --detailed-motion, puis raffine récursivement : tant "
                             "que le mouvement entre deux images consécutives d'un plan "
                             "est jugé ambigu, insère une image au milieu des deux "
                             "timestamps (bisection)")
    parser.add_argument("--judge", choices=["local", "claude"], default="local",
                        help="juge de clarté du mouvement pour --extreme-motion : "
                             "local (diff de contenu HSV, gratuit) ou claude "
                             "(IA vision via l'API Anthropic, ANTHROPIC_API_KEY requis)")
    parser.add_argument("--judge-model", default="claude-opus-4-8",
                        help="modèle utilisé par --judge claude")
    parser.add_argument("--motion-threshold", type=float, default=30.0,
                        help="seuil du juge local, échelle 0-255 (plus bas = plus "
                             "d'images intermédiaires)")
    parser.add_argument("--max-refine-depth", type=int, default=3,
                        help="profondeur maximale de bisection par paire d'images")
    parser.add_argument("--max-extra-per-shot", type=int, default=8,
                        help="nombre maximal d'images intermédiaires ajoutées par plan")
    parser.add_argument("--contact-sheet", action="store_true",
                        help="génère une planche contact de tous les plans")
    parser.add_argument("--quiet", action="store_true", help="sortie minimale")
    args = parser.parse_args()

    check_binaries()
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    if re.match(r"^https?://", args.input):
        video = download(args.input, out_dir / "source.mp4")
    else:
        video = Path(args.input)
        if not video.exists():
            die(f"fichier introuvable : {video}")

    meta = probe(video)
    if not args.quiet:
        print(f"→ vidéo : {meta['duration']:.2f}s, {meta['width']}x{meta['height']} "
              f"@ {meta['fps']}fps ({meta['codec']})")

    engine = args.engine
    if engine == "auto":
        try:
            import scenedetect  # noqa: F401
            engine = "scenedetect"
        except ImportError:
            engine = "ffmpeg"
            print("→ PySceneDetect absent, bascule sur le moteur ffmpeg "
                  "(pip install scenedetect opencv-python-headless pour de meilleurs résultats)")

    if not args.quiet:
        print(f"→ détection des cuts (moteur : {engine})…")
    if engine == "scenedetect":
        cuts = detect_scenedetect(video, meta, args)
        engine_label = f"scenedetect:{args.detector}"
    else:
        cuts = detect_ffmpeg(video, meta, args)
        engine_label = "ffmpeg:scene"

    shots = build_shots(cuts, meta["duration"])
    print(f"→ {len(cuts)} cuts détectés → {len(shots)} plans")

    if not args.quiet:
        print("→ extraction d'une image par plan…")
    if args.extreme_motion:
        extract_frames_extreme(video, meta, shots, out_dir, args)
    else:
        extract_frames(video, meta, shots, out_dir, args)
    write_storyboard(shots, meta, out_dir)
    if args.contact_sheet:
        mode = ("extreme" if args.extreme_motion
                else "detailed" if args.detailed_motion else "single")
        write_contact_sheet(shots, out_dir, mode=mode)

    result = {
        "video": meta,
        "engine": engine_label,
        "params": {
            "threshold": args.threshold if args.detector == "adaptive" else args.content_threshold,
            "ffmpeg_threshold": args.ffmpeg_threshold,
            "min_scene_len": args.min_scene_len,
            "frame_pos": args.frame_pos,
            "detailed_motion": args.detailed_motion,
            "extreme_motion": args.extreme_motion,
            "judge": args.judge if args.extreme_motion else None,
            "motion_threshold": args.motion_threshold if args.extreme_motion else None,
        },
        "cut_timestamps": [round(t, 3) for t in cuts],
        "shots": shots,
    }
    json_path = out_dir / "cuts.json"
    json_path.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"→ résultats : {json_path}")
    print(f"→ storyboard : {out_dir / 'storyboard.md'}")


if __name__ == "__main__":
    main()
