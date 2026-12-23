"""Standalone queue subprocess entrypoint; resolve imports from the server root."""
import sys
from pathlib import Path

# Queue workers execute this file directly with no PYTHONPATH inherited.
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sources.ixdzs_download import main

if __name__ == "__main__":
    raise SystemExit(main())
