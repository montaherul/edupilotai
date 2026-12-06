"""Test configuration: make the project importable no matter where pytest runs."""

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

os.environ.setdefault("EDUPILOT_TESTING", "1")

