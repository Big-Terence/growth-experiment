#!/usr/bin/env python3
"""Lanceur : l'outil vit dans .claude/skills/detect-cuts/ (skill autonome,
copiable tel quel dans ~/.claude/skills/). Voir README.md."""
import pathlib
import runpy

runpy.run_path(
    str(pathlib.Path(__file__).resolve().parent
        / ".claude" / "skills" / "detect-cuts" / "video_cuts.py"),
    run_name="__main__",
)
