"""Extracción: se prueba con respuestas reales de REE guardadas en tests/fixtures (sin red)."""

import json
from datetime import date
from pathlib import Path

import pytest

from luz import ree

FIXTURES = Path(__file__).parent / "fixtures"


def load(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def test_hour_key_keeps_the_utc_offset():
    assert ree.hour_key("2026-12-03T00:45:00+01:00") == "2026-12-03T00:00:00+01:00"
    assert ree.hour_key("2026-10-25T02:15:00+02:00") != ree.hour_key("2026-10-25T02:15:00+01:00")


def test_parse_prices_real_day():
    payload = load("precios_2026-12-03.json")
    rows = ree.parse_prices(payload)
    assert len(rows) == 24
    assert rows[0]["fecha_hora"] == "2026-12-03T00:00:00+01:00"
    assert rows[0]["pvpc"] == 220.76

    # El spot llega cada 15 minutos: debe ser la media de los cuatro cuartos de la hora
    spot = next(i for i in payload["included"] if i["id"] == ree.SPOT_ID)["attributes"]["values"]
    first_hour = [v["value"] for v in spot if v["datetime"].startswith("2026-12-03T00:")]
    assert len(first_hour) == 4
    assert rows[0]["spot"] == pytest.approx(sum(first_hour) / 4, abs=0.001)


def test_parse_prices_daylight_saving_day_has_23_hours():
    rows = ree.parse_prices(load("precios_cambio_hora.json"))
    assert len(rows) == 23
    assert not any(r["fecha_hora"][11:13] == "02" for r in rows)  # en marzo, las 2:00 no existen


def test_parse_generation_real_days():
    rows = ree.parse_generation(load("generacion_2026-11-20.json"))
    days = {r["fecha"] for r in rows}
    assert days == {"2026-11-20", "2026-11-21", "2026-11-22"}
    assert not any(r["tecnologia"] == "Generación total" for r in rows)
    eolica = next(r for r in rows if r["fecha"] == "2026-11-20" and r["tecnologia"] == "Eólica")
    assert eolica["tipo"] == "renovable" and eolica["mwh"] == 201800.8
    nuclear = next(r for r in rows if r["tecnologia"] == "Nuclear")
    assert nuclear["tipo"] == "no_renovable"


def test_parse_generation_sum_matches_ree_total():
    payload = load("generacion_2026-11-20.json")
    total = next(i for i in payload["included"] if i["attributes"]["type"] == "total")["attributes"]["values"][0]["value"]
    ours = sum(r["mwh"] for r in ree.parse_generation(payload) if r["fecha"] == "2026-11-20")
    assert ours == pytest.approx(total, rel=1e-6)


def test_parse_generation_drops_repeated_series():
    payload = load("generacion_2026-11-20.json")
    payload["included"].append(payload["included"][0])  # REE a veces repite una serie
    rows = ree.parse_generation(payload)
    keys = [(r["fecha"], r["tecnologia"]) for r in rows]
    assert len(keys) == len(set(keys))


def test_empty_responses():
    assert ree.parse_prices(None) == [] and ree.parse_generation(None) == []


def test_date_chunks_cover_the_range_without_overlap():
    chunks = list(ree.date_chunks(date(2026, 1, 1), date(2026, 3, 15), 28))
    assert chunks[0] == (date(2026, 1, 1), date(2026, 1, 28))
    assert chunks[-1][1] == date(2026, 3, 15)
    for (_, end), (start, _) in zip(chunks, chunks[1:]):
        assert (start - end).days == 1


def test_fetch_prices_requests_each_chunk():
    calls = []

    def fake_get(path, params):
        calls.append((path, params))
        return load("precios_2026-12-03.json")

    rows = ree.fetch_prices(date(2026, 1, 1), date(2026, 2, 20), get=fake_get, pause=0)
    assert len(calls) == 2
    assert calls[0][1]["start_date"] == "2026-01-01T00:00" and calls[0][1]["time_trunc"] == "hour"
    assert calls[1][1]["end_date"] == "2026-02-20T23:59"
    assert len(rows) == 48


def test_fetch_generation_uses_peninsular_system():
    calls = []
    ree.fetch_generation(date(2026, 1, 1), date(2026, 1, 5), get=lambda p, q: calls.append(q), pause=0)
    assert calls[0]["geo_limit"] == "peninsular" and calls[0]["time_trunc"] == "day"
