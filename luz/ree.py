"""Extracción: cliente de la API de datos abiertos de Red Eléctrica (apidatos.ree.es).

La API no necesita clave. Limita los rangos (los datos horarios, a unos 31 días por
petición), así que se piden en tramos. Las funciones `parse_*` son puras y se prueban
con respuestas reales guardadas en tests/fixtures.
"""

from __future__ import annotations

import json
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import date, timedelta
from typing import Any, Callable, Iterator

BASE_URL = "https://apidatos.ree.es/es/datos"
USER_AGENT = "luz-al-dia (+https://github.com/RaulAOA/luz-al-dia)"
PENINSULAR = {"geo_trunc": "electric_system", "geo_limit": "peninsular", "geo_ids": "8741"}

PRICE_CHUNK_DAYS = 28
GENERATION_CHUNK_DAYS = 90

# Identificadores de los indicadores dentro de la respuesta de precios
PVPC_ID = "1001"
SPOT_ID = "600"


class REEError(RuntimeError):
    """La API respondió con un error que no se resuelve reintentando."""


Fetcher = Callable[[str, dict[str, str]], "dict[str, Any] | None"]


def http_get(path: str, params: dict[str, str], retries: int = 4, timeout: int = 60) -> dict[str, Any] | None:
    """GET con reintentos. Devuelve None cuando REE indica que no hay datos para ese rango."""
    url = f"{BASE_URL}/{path}?{urllib.parse.urlencode(params)}"
    request = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": USER_AGENT})
    for attempt in range(retries):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            body = e.read().decode("utf-8", errors="replace")
            if "No hay datos" in body:
                return None
            if e.code == 400:
                raise REEError(f"Petición rechazada por REE ({url}): {body[:300]}") from e
            error = e
        except (urllib.error.URLError, TimeoutError) as e:
            error = e
        time.sleep(2 ** (attempt + 1))
    raise REEError(f"REE no respondió tras {retries} intentos ({url}): {error}")


def date_chunks(start: date, end: date, days: int) -> Iterator[tuple[date, date]]:
    """Divide [start, end] (ambos incluidos) en tramos de como mucho `days` días."""
    current = start
    while current <= end:
        chunk_end = min(current + timedelta(days=days - 1), end)
        yield current, chunk_end
        current = chunk_end + timedelta(days=1)


def _range_params(start: date, end: date, trunc: str) -> dict[str, str]:
    return {
        "start_date": f"{start.isoformat()}T00:00",
        "end_date": f"{end.isoformat()}T23:59",
        "time_trunc": trunc,
    }


def hour_key(datetime_str: str) -> str:
    """'2026-12-03T00:15:00+01:00' → '2026-12-03T00:00:00+01:00'.

    Se conserva el desfase horario: en el cambio de hora de octubre hay dos «02:00»
    distintos (+02:00 y +01:00) y así no se mezclan.
    """
    offset = datetime_str[-6:] if len(datetime_str) >= 25 and datetime_str[-6] in "+-" else ""
    return f"{datetime_str[:13]}:00:00{offset}"


def parse_prices(payload: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Precios horarios en €/MWh: PVPC (tarifa regulada) y mercado mayorista (spot).

    El spot se publica cada 15 minutos desde octubre de 2025; se agrega a la media horaria.
    """
    if not payload:
        return []
    pvpc: dict[str, float] = {}
    spot: dict[str, list[float]] = defaultdict(list)
    for indicator in payload.get("included", []):
        values = indicator.get("attributes", {}).get("values", [])
        if indicator.get("id") == PVPC_ID:
            for v in values:
                pvpc[hour_key(v["datetime"])] = float(v["value"])
        elif indicator.get("id") == SPOT_ID:
            for v in values:
                spot[hour_key(v["datetime"])].append(float(v["value"]))
    rows = []
    for key in sorted(set(pvpc) | set(spot)):
        quarter = spot.get(key)
        rows.append(
            {
                "fecha_hora": key,
                "pvpc": pvpc.get(key),
                "spot": round(sum(quarter) / len(quarter), 3) if quarter else None,
            }
        )
    return rows


def parse_generation(payload: dict[str, Any] | None) -> list[dict[str, Any]]:
    """Generación diaria por tecnología en MWh (sistema peninsular).

    En algunos rangos REE repite la misma serie dos veces con valores idénticos; se
    conserva una sola fila por (fecha, tecnología).
    """
    if not payload:
        return []
    rows: dict[tuple[str, str], dict[str, Any]] = {}
    for indicator in payload.get("included", []):
        attrs = indicator.get("attributes", {})
        kind = attrs.get("type")
        if kind not in ("Renovable", "No-Renovable"):
            continue  # «Generación total» se recalcula; así no se cuenta dos veces
        for v in attrs.get("values", []):
            key = (v["datetime"][:10], attrs["title"])
            rows.setdefault(
                key,
                {
                    "fecha": key[0],
                    "tecnologia": key[1],
                    "tipo": "renovable" if kind == "Renovable" else "no_renovable",
                    "mwh": round(float(v["value"]), 3),
                },
            )
    return list(rows.values())


def fetch_prices(start: date, end: date, get: Fetcher = http_get, pause: float = 0.5) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for a, b in date_chunks(start, end, PRICE_CHUNK_DAYS):
        rows += parse_prices(get("mercados/precios-mercados-tiempo-real", _range_params(a, b, "hour")))
        time.sleep(pause)
    return rows


def fetch_generation(start: date, end: date, get: Fetcher = http_get, pause: float = 0.5) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for a, b in date_chunks(start, end, GENERATION_CHUNK_DAYS):
        params = {**_range_params(a, b, "day"), **PENINSULAR}
        rows += parse_generation(get("generacion/estructura-generacion", params))
        time.sleep(pause)
    return rows
