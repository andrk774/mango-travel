"""Refuse to run browser fixtures against a cached or previously populated DB."""

import os
from pathlib import Path


def fresh_storage(directory, *, backups=False):
    root = Path(directory).resolve(strict=True)
    target = root / "travel.db"
    if target.is_symlink() or target.exists():
        raise RuntimeError("Browser tests require a fresh temporary database")
    os.environ.update(
        TRAVEL_DB=str(target),
        TRAVEL_DEMO="1",
        COOKIE_SECURE="0",
        OPENAI_API_KEY="",
        BACKUP_HOURS="24" if backups else "0",
        TRAVEL_BACKUP_DIR=str(root / "backups"),
        MANGO_COMPARE_URL="",
        MANGO_COMPARE_TOKEN="",
    )
    import storage

    # Module-level DB is resolved at first import. A later environment
    # override alone cannot redirect a previously cached module.
    if Path(storage.DB) != target or not storage.DEMO:
        raise RuntimeError("Test storage points outside the new demo database")
    storage.setup()
    return storage
