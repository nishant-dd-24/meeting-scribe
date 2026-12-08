"""PyInstaller / double-click entry point for MeetingScribe."""

import sys

from meeting_scribe.main import main

if __name__ == "__main__":
    sys.exit(main())
