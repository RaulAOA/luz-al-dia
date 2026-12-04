"""Controles de calidad de los datos. Los errores paran el pipeline; los avisos solo se muestran."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date
from pathlib import Path

from .transform import connect


@dataclass
class Finding:
    level: str  # "error" | "aviso"
    message: str

    def __str__(self) -> str:
        return f"[{self.level.upper()}] {self.message}"


PVPC_RANGE = (-50.0, 1000.0)      # €/MWh
SPOT_RANGE = (-500.0, 4000.0)     # €/MWh (el mercado admite precios negativos)
MIN_DAILY_GENERATION = 100_000.0  # MWh; un día peninsular normal ronda los 600 000


def check(data_dir: Path, today: date | None = None) -> list[Finding]:
    con = connect(data_dir)
    findings: list[Finding] = []

    def scalar(sql: str, *args):
        return con.execute(sql, list(args)).fetchone()[0]

    dup = scalar("SELECT count(*) - count(DISTINCT fecha_hora) FROM precios")
    if dup:
        findings.append(Finding("error", f"{dup} horas duplicadas en precios"))

    bad_days = con.execute(
        "SELECT fecha, count(*) FROM precios GROUP BY fecha HAVING count(*) NOT IN (23, 24, 25) ORDER BY fecha"
    ).fetchall()
    if bad_days:
        sample = ", ".join(f"{d} ({n} h)" for d, n in bad_days[:5])
        findings.append(Finding("error", f"{len(bad_days)} días con un número de horas imposible: {sample}"))

    missing_pvpc = scalar("SELECT count(*) FROM precios WHERE pvpc IS NULL")
    if missing_pvpc:
        findings.append(Finding("aviso", f"{missing_pvpc} horas sin PVPC"))

    for column, (lo, hi) in (("pvpc", PVPC_RANGE), ("spot", SPOT_RANGE)):
        out = scalar(f"SELECT count(*) FROM precios WHERE {column} < ? OR {column} > ?", lo, hi)
        if out:
            findings.append(Finding("error", f"{out} valores de {column} fuera del rango [{lo}, {hi}] €/MWh"))

    gaps = scalar(
        """
        SELECT count(*) FROM (
            SELECT fecha, lead(fecha) OVER (ORDER BY fecha) AS siguiente
            FROM (SELECT DISTINCT fecha FROM precios)
        ) WHERE siguiente - fecha > 1
        """
    )
    if gaps:
        findings.append(Finding("aviso", f"Hay {gaps} huecos de días sin precios"))

    low = con.execute(
        "SELECT fecha, sum(mwh) AS total FROM generacion GROUP BY fecha HAVING sum(mwh) < ? ORDER BY fecha",
        [MIN_DAILY_GENERATION],
    ).fetchall()
    if low:
        findings.append(Finding("error", f"{len(low)} días con generación sospechosamente baja (p. ej. {low[0][0]}: {low[0][1]:.0f} MWh)"))

    last_price = scalar("SELECT max(fecha) FROM precios")
    if today and last_price and (today - last_price).days > 1:
        findings.append(Finding("aviso", f"Los precios no están al día: el último es del {last_price}"))

    return findings
