# -*- coding: utf-8 -*-
"""EasyDownloadManager 命令行启动器（供用户脚本和 agent 调用）。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from edm.cli import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
