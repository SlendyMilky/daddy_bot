"""Filesystem locations shared by every module (repo root = parent of `src/`)."""

from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
ASSETS_DIR = ROOT / "assets"
DATA_DIR = ROOT / "data"
