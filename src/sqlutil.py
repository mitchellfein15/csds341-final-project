"""Connections and SQL file helpers."""

import subprocess
from pathlib import Path

import psycopg

from src.config import DSN

ROOT = Path(__file__).resolve().parents[1]
SQL = ROOT / "sql"
DATA = ROOT / "data"


def connect():
    conn = psycopg.connect(DSN)
    conn.execute("set timezone to 'UTC'")
    return conn


def psql_file(path: Path) -> None:
    sql = path.read_text(encoding="utf-8")
    result = subprocess.run(
        [
            "docker",
            "compose",
            "exec",
            "-T",
            "db",
            "psql",
            "-U",
            "risk",
            "-d",
            "risk",
            "-v",
            "ON_ERROR_STOP=1",
            "-q",
        ],
        input=sql,
        text=True,
        cwd=ROOT,
        capture_output=True,
    )
    if result.returncode != 0:
        raise SystemExit(
            f"psql failed for {path.name}\n{result.stdout}\n{result.stderr}"
        )


def split_sql(sql: str) -> list[str]:
    parts = []
    for chunk in sql.split(";"):
        statement = chunk.strip()
        if statement:
            parts.append(statement)
    return parts


def substitute(sql: str, **params: int) -> str:
    rendered = sql
    for name, value in params.items():
        if not isinstance(value, int):
            raise TypeError(f"{name} must be an int")
        rendered = rendered.replace(f":{name}", str(value))
    return rendered


def run_script(conn, sql: str):
    """Run one or more statements. Return [(columns, rows), ...] for queries."""
    outputs = []
    with conn.cursor() as cur:
        for statement in split_sql(sql):
            cur.execute(statement)
            if cur.description:
                columns = [col.name for col in cur.description]
                outputs.append((columns, cur.fetchall()))
    return outputs


def format_table(columns, rows, limit=20) -> str:
    shown = rows[:limit]
    if not shown:
        return "(no rows)"
    widths = [len(col) for col in columns]
    text_rows = []
    for row in shown:
        cells = [str(value) for value in row]
        text_rows.append(cells)
        widths = [max(width, len(cell)) for width, cell in zip(widths, cells)]
    header = " | ".join(col.ljust(width) for col, width in zip(columns, widths))
    line = "-+-".join("-" * width for width in widths)
    body = [
        " | ".join(cell.ljust(width) for cell, width in zip(cells, widths))
        for cells in text_rows
    ]
    extra = ""
    if len(rows) > limit:
        extra = f"\n... {len(rows) - limit} more rows"
    return "\n".join([header, line, *body]) + extra
