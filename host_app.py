"""Compatibility launcher: the app is wallwalker.py now. Installs from
before the rename start host_app.py (their scheduled task and the restart
after an update), so this stays and hands over."""
import runpy
from pathlib import Path

if __name__ == "__main__":
    runpy.run_path(str(Path(__file__).resolve().with_name("wallwalker.py")), run_name="__main__")
