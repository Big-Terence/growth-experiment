#!/usr/bin/env bash
# Installe le CLI `video-cuts` au niveau utilisateur, et (optionnellement) son
# manuel Claude Code (skill detect-cuts) pour toutes les sessions locales.
#
#   ./install.sh              # CLI + skill
#   ./install.sh --cli-only   # CLI seulement
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
BIN_DIR="${VIDEO_CUTS_BIN_DIR:-$HOME/.local/bin}"
SKILLS_DIR="${CLAUDE_SKILLS_DIR:-$HOME/.claude/skills}"

mkdir -p "$BIN_DIR"
install -m 0755 "$REPO_DIR/video_cuts.py" "$BIN_DIR/video-cuts"
echo "✓ CLI   : $BIN_DIR/video-cuts"

if [[ "${1:-}" != "--cli-only" ]]; then
  mkdir -p "$SKILLS_DIR"
  rm -rf "$SKILLS_DIR/detect-cuts"
  cp -r "$REPO_DIR/.claude/skills/detect-cuts" "$SKILLS_DIR/"
  echo "✓ Skill : $SKILLS_DIR/detect-cuts (manuel pour Claude Code)"
fi

if ! command -v ffmpeg >/dev/null; then
  echo "⚠ ffmpeg introuvable : sudo apt install ffmpeg (ou brew install ffmpeg)"
fi
if ! python3 -c "import scenedetect" 2>/dev/null; then
  echo "→ installation de PySceneDetect (recommandé)…"
  pip3 install --quiet -r "$REPO_DIR/requirements.txt" \
    || echo "⚠ pip a échoué — le CLI basculera sur le moteur ffmpeg"
fi

case ":$PATH:" in
  *":$BIN_DIR:"*) ;;
  *) echo "⚠ $BIN_DIR n'est pas dans ton PATH — ajoute : export PATH=\"$BIN_DIR:\$PATH\"" ;;
esac
