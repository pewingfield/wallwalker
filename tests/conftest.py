import sys
from pathlib import Path

# The project is a flat folder of scripts (see README for why), not a
# package - put the repo root on the path so tests can import them.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
