"""Entry point of the one-click app (PyInstaller). No arguments = open the app window."""
import multiprocessing
import sys

from footage_sorter.cli import main

if __name__ == "__main__":
    multiprocessing.freeze_support()
    # macOS passes -psn_... when launched from Finder on old systems; ignore it
    args = [a for a in sys.argv[1:] if not a.startswith("-psn_")]
    sys.exit(main(args or None))
