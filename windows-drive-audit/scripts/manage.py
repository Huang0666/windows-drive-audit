"""Windowed entry point for the separate Windows storage manager."""

import sys

from drive_audit import main


if __name__ == '__main__':
    raise SystemExit(main(['--manage', *sys.argv[1:]]))
