"""Carga, transformación y calidad sobre datos pequeños escritos en una carpeta temporal."""

import json
from datetime import date

import pytest

from luz.cli import main
from luz.quality import check
from luz.store import PRICES_FILE, read_rows, PRICE_FIELDS, upsert_generation, upsert_prices
from luz.transform import best_window, build


def day_prices(day: str, values, offset="+01:00"):
    return [{"fecha_hora": f"{day}T{h:02d}:00:00{offset}", "pvpc": v, "spot": v - 30} for h, v in enumerate(values)]


def generation(day: str, wind=300_000.0, gas=200_000.0):
    return [
        {"fecha": day, "tecnologia": "Eólica", "tipo": "renovable", "mwh": wind},
        {"fecha": day, "tecnologia": "Ciclo combinado", "tipo": "no_renovable", "mwh": gas},
    ]


FLAT = [200.0] * 24
CHEAP_NIGHT = [200.0] * 24
CHEAP_NIGHT[2:5] = [90.0, 80.0, 100.0]  # franja más barata 02:00–05:00


@pytest.fixture
def data_dir(tmp_path):
    d = tmp_path / "data"
    upsert_prices(d, day_prices("2026-11-01", FLAT) + day_prices("2026-11-02", CHEAP_NIGHT))
    upsert_generation(d, generation("2026-11-01", wind=200_000, gas=300_000) + generation("2026-11-02"))
    return d


# ---------- carga ----------

def test_upsert_is_idempotent(data_dir):
    assert upsert_prices(data_dir, day_prices("2026-11-01", FLAT)) == (0, 0)
    assert upsert_generation(data_dir, generation("2026-11-02")) == (0, 0)


def test_upsert_updates_revised_values_and_keeps_known_ones(data_dir):
    revised = day_prices("2026-11-01", FLAT)[:1]
    revised[0]["pvpc"] = 210.0
    revised[0]["spot"] = None  # un dato que no llega no borra el que ya había
    assert upsert_prices(data_dir, revised) == (0, 1)
    row = read_rows(data_dir / PRICES_FILE, PRICE_FIELDS)[0]
    assert row["pvpc"] == 210.0 and row["spot"] == 170.0


def test_upsert_orders_by_real_instant_across_dst(tmp_path):
    rows = [
        {"fecha_hora": "2026-10-25T02:00:00+01:00", "pvpc": 2.0, "spot": None},
        {"fecha_hora": "2026-10-25T02:00:00+02:00", "pvpc": 1.0, "spot": None},
    ]
    upsert_prices(tmp_path, rows)
    stored = read_rows(tmp_path / PRICES_FILE, PRICE_FIELDS)
    assert [r["pvpc"] for r in stored] == [1.0, 2.0]  # +02:00 ocurre antes que +01:00


# ---------- transformación ----------

def test_best_window():
    assert best_window(CHEAP_NIGHT) == (2, 90.0)
    assert best_window([1.0, None, 1.0, 1.0, 1.0]) == (2, 1.0)
    assert best_window([1.0, 2.0]) is None


def test_build_outputs_daily_monthly_and_recent(data_dir, tmp_path):
    out = tmp_path / "site" / "luz.json"
    data = build(data_dir, out)
    assert json.loads(out.read_text(encoding="utf-8")) == data

    d1, d2 = data["diario"]
    assert d1["fecha"] == "2026-11-01" and d1["pvpc_media"] == 200.0 and d1["horas"] == 24
    assert d1["pct_renovable"] == 40.0 and d2["pct_renovable"] == 60.0
    assert d1["spot_media"] == 170.0

    assert data["mensual"][0]["mes"] == "2026-11"
    groups = {m["grupo"]: m["gwh"] for m in data["mix_mensual"]}
    assert groups == {"Eólica": 500.0, "Ciclo combinado": 500.0}

    recent = data["recientes"][-1]
    assert recent["fecha"] == "2026-11-02"
    assert recent["mejor_franja"] == {"desde": 2, "hasta": 5, "pvpc": 90.0}
    assert recent["mas_barata"]["hora"] == 3
    assert data["meta"]["filas_precios"] == 48


# ---------- calidad ----------

def test_quality_passes_on_good_data(data_dir):
    assert [f for f in check(data_dir) if f.level == "error"] == []


def test_quality_accepts_23_and_25_hour_days(tmp_path):
    upsert_prices(tmp_path, day_prices("2026-03-29", [100.0] * 23))
    rows = day_prices("2026-10-25", [100.0] * 24)
    rows.append({"fecha_hora": "2026-10-25T02:00:00+02:00", "pvpc": 100.0, "spot": 70.0})
    upsert_prices(tmp_path, rows)
    assert not [f for f in check(tmp_path) if f.level == "error"]


def test_quality_detects_problems(tmp_path):
    bad = day_prices("2026-11-01", [100.0] * 20)  # día incompleto
    bad[0]["pvpc"] = 5000.0                          # precio imposible
    upsert_prices(tmp_path, bad)
    upsert_generation(tmp_path, generation("2026-11-01", wind=10, gas=10))  # generación casi nula
    errors = " | ".join(f.message for f in check(tmp_path) if f.level == "error")
    assert "número de horas imposible" in errors
    assert "fuera del rango" in errors
    assert "sospechosamente baja" in errors


def test_quality_warns_when_data_is_stale(data_dir):
    warnings = [f.message for f in check(data_dir, today=date(2026, 12, 1)) if f.level == "aviso"]
    assert any("no están al día" in w for w in warnings)


# ---------- línea de comandos ----------

def test_cli_build_and_check(data_dir, tmp_path):
    out = tmp_path / "luz.json"
    assert main(["--datos", str(data_dir), "--salida", str(out), "construir"]) == 0
    assert out.exists()
    assert main(["--datos", str(data_dir), "comprobar"]) == 0
