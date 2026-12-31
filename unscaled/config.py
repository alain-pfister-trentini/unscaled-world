"""Paths and configuration. Secrets come only from the environment, never from files."""
import os
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
ASSETS = ROOT / "assets"
STATE = Path(os.environ.get("UNSCALED_STATE", ROOT / "state"))
OUT = Path(os.environ.get("UNSCALED_OUT", ROOT / "out"))
MODELS = Path(os.environ.get("UNSCALED_MODELS", ROOT / "models"))

CFG = tomllib.loads((ROOT / "config.toml").read_text())
UA = "unscaled-content-engine/1.0"
