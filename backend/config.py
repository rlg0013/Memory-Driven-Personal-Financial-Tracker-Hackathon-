"""Local settings shared by the launcher and optional provider integrations."""

import os
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1]
load_dotenv(ROOT / ".env")


def server_port():
    value = os.getenv("CATMONEY_PORT", "8080")
    if not value.isascii() or not value.isdecimal() or not 1 <= int(value) <= 65535:
        raise ValueError("CATMONEY_PORT must be an integer from 1 to 65535")
    return int(value)


EXTERNAL_AI = os.getenv("CATMONEY_EXTERNAL_AI", "").strip().lower() == "true"
