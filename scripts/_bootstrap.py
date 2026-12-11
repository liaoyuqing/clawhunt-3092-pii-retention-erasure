"""Make the repository root importable when a script is run as python scripts/<name>.py."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
