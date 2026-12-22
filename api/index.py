"""Vercel entry point."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from twiggy.app import app  # noqa: F401
