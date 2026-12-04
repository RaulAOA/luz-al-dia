"""Transformación: DuckDB lee los CSV, aplica los SQL de luz/sql y genera el JSON de la web."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from importlib import resources
from pathlib import Path
from typing import Any

import duckdb

from .store import GENERATION_FIELDS, GENERATION_FILE, PRICE_FIELDS, PRICES_FILE

RECENT_DAYS = 8  # días con detalle horario en la web (los 7 últimos + mañana si ya está publicado)
WINDOW_HOURS = 3  # duración de la «mejor franja» para concentrar consumos


def connect(data_dir: Path) -> duckdb.DuckDBPyConnection:
    for name, fields in ((PRICES_FILE, PRICE_FIELDS), (GENERATION_FILE, GENERATION_FIELDS)):
        path = data_dir / name
        if not path.exists():  # sin datos todavía: CSV vacío con cabecera
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(",".join(fields) + "\n", encoding="utf-8")
    con = duckdb.connect()
    params = {
        "precios_csv": (data_dir / PRICES_FILE).as_posix(),
        "generacion_csv": (data_dir / GENERATION_FILE).as_posix(),
    }
    for name in sorted(resources.files("luz.sql").iterdir(), key=lambda p: p.name):
        if name.name.endswith(".sql"):
            con.execute(name.read_text(encoding="utf-8").format(**params))
    return con


def rows(con: duckdb.DuckDBPyConnection, sql: str, *args) -> list[dict[str, Any]]:
    cur = con.execute(sql, list(args))
    cols = [d[0] for d in cur.description]
    out = []
    for values in cur.fetchall():
        out.append({c: (v.isoformat() if hasattr(v, "isoformat") else v) for c, v in zip(cols, values)})
    return out


def best_window(prices: list[float | None], hours: int = WINDOW_HOURS) -> tuple[int, float] | None:
    """Franja de `hours` horas seguidas con el precio medio más bajo: (índice de inicio, media)."""
    best: tuple[int, float] | None = None
    for i in range(len(prices) - hours + 1):
        window = prices[i : i + hours]
        if any(p is None for p in window):
            continue
        avg = sum(window) / hours
        if best is None or avg < best[1]:
            best = (i, avg)
    return best


def recent_days(con: duckdb.DuckDBPyConnection) -> list[dict[str, Any]]:
    days = [r["fecha"] for r in rows(con, "SELECT DISTINCT fecha FROM precios ORDER BY fecha DESC LIMIT ?", RECENT_DAYS)]
    result = []
    for day in sorted(days):
        hourly = rows(
            con,
            "SELECT hora, pvpc, spot FROM precios WHERE fecha = ? ORDER BY CAST(fecha_hora AS TIMESTAMPTZ)",
            day,
        )
        pvpc = [h["pvpc"] for h in hourly]
        valid = [p for p in pvpc if p is not None]
        entry: dict[str, Any] = {"fecha": day, "horas": hourly}
        if valid:
            cheapest = min(range(len(pvpc)), key=lambda i: pvpc[i] if pvpc[i] is not None else float("inf"))
            priciest = max(range(len(pvpc)), key=lambda i: pvpc[i] if pvpc[i] is not None else float("-inf"))
            entry.update(
                media=round(sum(valid) / len(valid), 2),
                mas_barata={"hora": hourly[cheapest]["hora"], "pvpc": pvpc[cheapest]},
                mas_cara={"hora": hourly[priciest]["hora"], "pvpc": pvpc[priciest]},
            )
            window = best_window(pvpc)
            if window:
                start, avg = window
                entry["mejor_franja"] = {
                    "desde": hourly[start]["hora"],
                    "hasta": (hourly[start + WINDOW_HOURS - 1]["hora"] + 1) % 24,
                    "pvpc": round(avg, 2),
                }
        result.append(entry)
    return result


def build(data_dir: Path, out_file: Path, now: datetime | None = None) -> dict[str, Any]:
    """Genera el JSON único que lee la web y lo devuelve."""
    con = connect(data_dir)
    daily = rows(con, "SELECT * FROM diario ORDER BY fecha")
    corr = rows(
        con,
        """
        SELECT round(corr(pct_renovable, spot_media), 3) AS r, count(*) AS n
        FROM diario
        WHERE pct_renovable IS NOT NULL AND spot_media IS NOT NULL
          AND fecha >= (SELECT max(fecha) FROM diario WHERE pct_renovable IS NOT NULL) - INTERVAL 365 DAY
        """,
    )[0]
    ranges = rows(
        con,
        """
        SELECT (SELECT min(fecha) FROM precios) AS precios_desde, (SELECT max(fecha) FROM precios) AS precios_hasta,
               (SELECT min(fecha) FROM generacion) AS generacion_desde, (SELECT max(fecha) FROM generacion) AS generacion_hasta,
               (SELECT count(*) FROM precios) AS filas_precios, (SELECT count(*) FROM generacion) AS filas_generacion
        """,
    )[0]
    data = {
        "meta": {
            "actualizado": (now or datetime.now(timezone.utc)).isoformat(timespec="minutes"),
            "fuente": "Red Eléctrica de España · apidatos.ree.es",
            **ranges,
        },
        "recientes": recent_days(con),
        "diario": daily,
        "mensual": rows(con, "SELECT * FROM mensual ORDER BY mes"),
        "mix_mensual": rows(con, "SELECT * FROM mix_mensual ORDER BY mes, grupo"),
        "correlacion": corr,
    }
    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(json.dumps(data, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    return data
