"""Database Migration Tool for Freja.

Migrates all data from a source database (e.g. SQLite keys.db) to a target database
(e.g. PostgreSQL or another SQLite database) defined by SQLAlchemy models.

Usage:
    python -m scripts.migrate_db --target "postgresql://user:pass@localhost:5432/freja"
    python -m scripts.migrate_db --source "sqlite:///keys.db" --target "postgresql://user:pass@192.168.107.15:5432/frejadb"
"""

import sys
import argparse
from pathlib import Path

# Add project root to sys.path
PROJECT_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(PROJECT_ROOT))

from sqlalchemy import create_engine, MetaData, text
from sqlalchemy.engine import make_url
from backend.models import Base
from backend.config import DB_FILE


def _same_database(source_url: str, target_url: str) -> bool:
    """True when both URLs point at the same database (#57: drop_all would wipe the source)."""
    src, tgt = make_url(source_url), make_url(target_url)
    if src.get_backend_name() != tgt.get_backend_name():
        return False
    if src.get_backend_name() == "sqlite":
        def _path(url):
            return str(Path(url.database or "").resolve()) if url.database not in (None, "", ":memory:") else url.database
        return _path(src) == _path(tgt)
    return (src.host, src.port, src.database) == (tgt.host, tgt.port, tgt.database)


def _reset_sequences(target_engine, table_names) -> None:
    """Move Postgres id sequences past the copied ids, or the next INSERT hits a duplicate key (#57)."""
    if target_engine.dialect.name != "postgresql":
        return
    with target_engine.begin() as conn:
        for table_name in table_names:
            table = Base.metadata.tables.get(table_name)
            if table is None or "id" not in table.columns:
                continue
            seq = conn.execute(text("SELECT pg_get_serial_sequence(:t, 'id')"), {"t": table_name}).scalar()
            if not seq:
                continue
            conn.execute(text(
                f'SELECT setval(:seq, COALESCE((SELECT MAX(id) FROM "{table_name}"), 1), '
                f'(SELECT MAX(id) IS NOT NULL FROM "{table_name}"))'
            ), {"seq": seq})
            print(f"  [OK] Sequence for {table_name} moved past the copied ids.")


def migrate_database(source_url: str, target_url: str):
    print(f"[FREJA DB MIGRATE] Source: {make_url(source_url).render_as_string(hide_password=True)}")
    print(f"[FREJA DB MIGRATE] Target: {make_url(target_url).render_as_string(hide_password=True)}")

    if _same_database(source_url, target_url):
        raise SystemExit("[FREJA DB MIGRATE] Refusing to run: source and target are the same database.")

    source_engine = create_engine(source_url)
    target_engine = create_engine(target_url)

    # Step 1: read everything from the source BEFORE touching the target (#57).
    source_meta = MetaData()
    source_meta.reflect(bind=source_engine)
    source_rows = {}
    with source_engine.connect() as src_conn:
        for table_name in Base.metadata.tables.keys():
            if table_name in source_meta.tables:
                source_rows[table_name] = src_conn.execute(source_meta.tables[table_name].select()).mappings().all()
    print(f"[FREJA DB MIGRATE] Read {sum(len(r) for r in source_rows.values())} rows from the source.")

    # Step 2: recreate the target tables so they match the current models.
    print("[FREJA DB MIGRATE] Recreating target tables...")
    try:
        Base.metadata.drop_all(bind=target_engine)
    except Exception as e:
        print(f"  Warning during drop_all: {e}")
    Base.metadata.create_all(bind=target_engine)

    target_meta = MetaData()
    target_meta.reflect(bind=target_engine)

    total_rows = 0
    migrated_tables = []

    # Iterate over tables in dependency order
    for table_name in Base.metadata.tables.keys():
        if table_name not in source_rows or table_name not in target_meta.tables:
            print(f"  - Table {table_name}: missing in source or target, skipping.")
            continue

        src_table = source_meta.tables[table_name]
        tgt_table = target_meta.tables[table_name]
        common_cols = set(src_table.columns.keys()).intersection(set(tgt_table.columns.keys()))
        rows = source_rows[table_name]

        if not rows:
            print(f"  - Table {table_name}: 0 rows.")
            continue

        dict_rows = [{k: row[k] for k in common_cols if k in row} for row in rows]

        with target_engine.begin() as tgt_conn:
            tgt_conn.execute(tgt_table.delete())
            chunk_size = 500
            for i in range(0, len(dict_rows), chunk_size):
                tgt_conn.execute(tgt_table.insert(), dict_rows[i:i + chunk_size])

        print(f"  [OK] Table {table_name}: {len(rows)} rows migrated.")
        total_rows += len(rows)
        migrated_tables.append(table_name)

    _reset_sequences(target_engine, migrated_tables)

    print(f"\n[FREJA DB MIGRATE] Successfully migrated {total_rows} rows total across all tables.")

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Migrate Freja SQLite database to another database (PostgreSQL/SQLite).")
    parser.add_argument("--source", default=f"sqlite:///{DB_FILE}", help="Source database URL (default: keys.db)")
    parser.add_argument("--target", required=True, help="Target database URL (e.g. postgresql://user:pass@host/dbname)")

    args = parser.parse_args()
    migrate_database(args.source, args.target)
