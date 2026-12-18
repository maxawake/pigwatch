"""Project paths for the editable checkout used by the CLI and service."""
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CONFIG = ROOT / "data/config"
IMAGES = ROOT / "data/images"
VIEWS = IMAGES / "views"
VIDEOS = ROOT / "data/videos"
