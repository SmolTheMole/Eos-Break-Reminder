# Double-click (or run with pythonw) to start Eos without a console window.
# Add --test / --debug after the file name when running from a terminal.
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from eos.__main__ import main  # noqa: E402

sys.exit(main())
