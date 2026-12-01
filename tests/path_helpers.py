"""Test-only helpers for exercising Windows path aliases."""
import ctypes
import os
from pathlib import Path

import pytest


def short_path_alias_or_skip(path: Path) -> Path:
    """Return an 8.3 alias for path, or skip when the host cannot provide one."""
    if os.name != "nt":
        pytest.skip("Windows 8.3 short paths are required")
    buffer = ctypes.create_unicode_buffer(32768)
    length = ctypes.windll.kernel32.GetShortPathNameW(str(path), buffer, len(buffer))
    if not length:
        pytest.skip("Windows could not create an 8.3 short path")
    alias = Path(buffer.value)
    if alias == Path(path):
        if Path(path).resolve() == Path(path):
            pytest.skip("8.3 short path generation is disabled for this volume")
    return alias
