"""Temporary M4 schema inspection helper (deleted after verification)."""

from __future__ import annotations

import sqlite3

from app.core.config import get_settings

url = get_settings().database_url
path = url.split(":///", 1)[-1]
print(f"database file: {path}")

connection = sqlite3.connect(path)
print("\ntables:")
for (name,) in connection.execute(
    "SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"
):
    print(f"  {name}")

print("\nPRAGMA table_info(memory_items):")
for cid, name, col_type, notnull, default, pk in connection.execute(
    "PRAGMA table_info(memory_items)"
):
    print(f"  {cid}: {name} {col_type} notnull={notnull} default={default} pk={pk}")

print("\nPRAGMA index_list(memory_items):")
indexes = list(connection.execute("PRAGMA index_list(memory_items)"))
for row in indexes:
    print(f"  {row}")

print("\nindex columns:")
for row in indexes:
    index_name = row[1]
    columns = [
        info[2]
        for info in connection.execute(f"PRAGMA index_info({index_name})")
    ]
    print(f"  {index_name}: {columns}")

connection.close()
