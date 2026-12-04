"""Carga: los datos se guardan como CSV versionados en el propio repositorio.

Cada actualización hace un «upsert» idempotente: añade filas nuevas y corrige las
existentes si REE ha revisado el dato, sin duplicar nunca una clave. Así el historial
de git es también el historial de los datos.
"""

from __future__ import annotations

import csv
from datetime import datetime
from pathlib import Path
from typing import Any, Callable

PRICES_FILE = "precios_horarios.csv"
GENERATION_FILE = "generacion_diaria.csv"

PRICE_FIELDS = ["fecha_hora", "pvpc", "spot"]
GENERATION_FIELDS = ["fecha", "tecnologia", "tipo", "mwh"]


def _fmt(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, float):
        return f"{value:.3f}".rstrip("0").rstrip(".") if value != int(value) else str(int(value))
    return str(value)


def _parse(value: str, field: str) -> Any:
    if value == "":
        return None
    if field in ("pvpc", "spot", "mwh"):
        return float(value)
    return value


def read_rows(path: Path, fields: list[str]) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    with path.open(newline="", encoding="utf-8") as f:
        return [{k: _parse(row[k], k) for k in fields} for row in csv.DictReader(f)]


def upsert(
    path: Path,
    rows: list[dict[str, Any]],
    key: Callable[[dict[str, Any]], tuple],
    fields: list[str],
    sort_key: Callable[[dict[str, Any]], Any],
) -> tuple[int, int]:
    """Fusiona `rows` en el CSV. Devuelve (añadidas, modificadas).

    Un valor vacío en los datos nuevos no borra uno existente (a veces un indicador
    llega más tarde que otro).
    """
    existing = {key(r): r for r in read_rows(path, fields)}
    added = updated = 0
    for row in rows:
        k = key(row)
        if k not in existing:
            existing[k] = {f: row.get(f) for f in fields}
            added += 1
            continue
        current = existing[k]
        merged = {f: row.get(f) if row.get(f) is not None else current.get(f) for f in fields}
        if merged != current:
            existing[k] = merged
            updated += 1

    path.parent.mkdir(parents=True, exist_ok=True)
    ordered = sorted(existing.values(), key=sort_key)
    with path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields, lineterminator="\n")
        writer.writeheader()
        for r in ordered:
            writer.writerow({k: _fmt(r.get(k)) for k in fields})
    return added, updated


def upsert_prices(data_dir: Path, rows: list[dict[str, Any]]) -> tuple[int, int]:
    return upsert(
        data_dir / PRICES_FILE,
        rows,
        key=lambda r: (r["fecha_hora"],),
        fields=PRICE_FIELDS,
        sort_key=lambda r: datetime.fromisoformat(r["fecha_hora"]),  # orden real, también con el cambio de hora
    )


def upsert_generation(data_dir: Path, rows: list[dict[str, Any]]) -> tuple[int, int]:
    return upsert(
        data_dir / GENERATION_FILE,
        rows,
        key=lambda r: (r["fecha"], r["tecnologia"]),
        fields=GENERATION_FIELDS,
        sort_key=lambda r: (r["fecha"], r["tecnologia"]),
    )
