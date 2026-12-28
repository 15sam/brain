"""`python -m brainlib`, and how Brain starts itself in the background."""
import sys
from pathlib import Path

if __package__ in (None, ""):                   # started as a file: look for brainlib beside it, not inside it
    sys.path[0] = str(Path(__file__).resolve().parents[1])

if __name__ == "__main__":
    from brainlib.cli import main
    sys.exit(main())
