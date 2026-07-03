from __future__ import annotations

import hashlib
import logging
from datetime import UTC, datetime


logger = logging.getLogger("yuxi_kg")
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")


def hashstr(value: str, length: int = 32) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:length]


def utc_isoformat() -> str:
    return datetime.now(UTC).isoformat()
