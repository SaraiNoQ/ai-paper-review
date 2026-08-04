#!/usr/bin/env python3
"""Compatibility entry point for the packaged runtime validator."""

from pathlib import Path
import sys


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from validate_review import main  # noqa: E402


if __name__ == "__main__":
    sys.exit(main())
