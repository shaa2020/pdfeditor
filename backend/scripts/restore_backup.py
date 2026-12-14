"""Restore a DocuFlow backup file into an empty database.

    1. Create an empty database and migrate it to the backup's version:
         DATABASE_URL=postgresql://... .venv/bin/alembic upgrade <migration>
       (the migration is printed by --check, and shown next to each backup in Settings)
    2. DATABASE_URL=postgresql://... .venv/bin/python scripts/restore_backup.py docuflow-backup-....json.gz

--check only reads the file and prints what it holds. Restore refuses a database that already has rows.
"""

import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.core.database import engine  # noqa: E402
from app.services.backup import load_backup, restore_database  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("file", type=Path)
    parser.add_argument("--check", action="store_true", help="only show what the backup holds")
    args = parser.parse_args()
    data = load_backup(args.file.read_bytes())
    print(f"Backup from {data['created_at']}, migration {data['migration']}")
    for table, rows in sorted(data["tables"].items()):
        print(f"  {table:24} {len(rows)}")
    if args.check:
        return
    with engine.begin() as conn:  # one transaction: all or nothing
        counts = restore_database(conn, data)
    print(f"Restored {sum(counts.values())} rows into {len(counts)} tables.")


if __name__ == "__main__":
    main()
