#!/usr/bin/env python3
"""Entrypoint chạy Google Flow MCP Server qua giao thức stdio cho Antigravity."""

import os
import sys
from pathlib import Path

os.environ.setdefault("PYTHONUTF8", "1")
os.environ.setdefault("PYTHONIOENCODING", "utf-8")

ROOT_DIR = Path(__file__).resolve().parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from flow_mcp.mcp_server import main  # noqa: E402

if __name__ == "__main__":
    main()
