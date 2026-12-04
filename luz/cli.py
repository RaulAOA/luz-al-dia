"""Línea de comandos del pipeline.

    python -m luz actualizar               # lo de cada día: últimos días + mañana
    python -m luz historico --desde 2023-01-01
    python -m luz construir                # solo regenera el JSON de la web
    python -m luz comprobar                # solo los controles de calidad
"""

from __future__ import annotations

import argparse
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

from . import ree
from .quality import check
from .store import upsert_generation, upsert_prices
from .transform import build

MADRID = ZoneInfo("Europe/Madrid")


def today_madrid() -> date:
    return datetime.now(MADRID).date()


def load(data_dir: Path, start_prices: date, end_prices: date, start_gen: date, end_gen: date) -> None:
    print(f"Precios {start_prices} → {end_prices}…", flush=True)
    prices = ree.fetch_prices(start_prices, end_prices)
    added, updated = upsert_prices(data_dir, prices)
    print(f"  {len(prices)} horas recibidas · {added} nuevas · {updated} corregidas")

    print(f"Generación {start_gen} → {end_gen}…", flush=True)
    generation = ree.fetch_generation(start_gen, end_gen)
    added, updated = upsert_generation(data_dir, generation)
    print(f"  {len(generation)} registros recibidos · {added} nuevos · {updated} corregidos")


def finish(args: argparse.Namespace) -> int:
    data = build(Path(args.datos), Path(args.salida))
    meta = data["meta"]
    print(f"Web: {args.salida} · precios {meta['precios_desde']} → {meta['precios_hasta']} · "
          f"generación {meta['generacion_desde']} → {meta['generacion_hasta']}")
    return cmd_check(args)


def cmd_update(args: argparse.Namespace) -> int:
    today = today_madrid()
    # Precios: los últimos días (REE corrige a veces) y mañana, que se publica hacia las 20:15.
    # Generación: se consolida con varios días de retraso, así que se repasan las últimas semanas.
    load(Path(args.datos),
         today - timedelta(days=args.dias_precios), today + timedelta(days=1),
         today - timedelta(days=args.dias_generacion), today - timedelta(days=1))
    return finish(args)


def cmd_backfill(args: argparse.Namespace) -> int:
    start = date.fromisoformat(args.desde)
    end = date.fromisoformat(args.hasta) if args.hasta else today_madrid()
    load(Path(args.datos), start, end + timedelta(days=1), start, end)
    return finish(args)


def cmd_build(args: argparse.Namespace) -> int:
    return finish(args)


def cmd_check(args: argparse.Namespace) -> int:
    findings = check(Path(args.datos), today=today_madrid())
    for f in findings:
        print(f)
    errors = [f for f in findings if f.level == "error"]
    print("Calidad: OK" if not errors else f"Calidad: {len(errors)} errores")
    return 1 if errors else 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="luz", description="Pipeline de precio de la luz y generación eléctrica (REE).")
    p.add_argument("--datos", default="data", help="Carpeta de los CSV (por defecto data/)")
    p.add_argument("--salida", default="site/data/luz.json", help="JSON que lee la web")
    sub = p.add_subparsers(dest="command", required=True)

    u = sub.add_parser("actualizar", help="Descarga los últimos días y regenera la web")
    u.add_argument("--dias-precios", type=int, default=7)
    u.add_argument("--dias-generacion", type=int, default=21)
    u.set_defaults(func=cmd_update)

    h = sub.add_parser("historico", help="Carga un rango histórico completo")
    h.add_argument("--desde", required=True, help="AAAA-MM-DD")
    h.add_argument("--hasta", help="AAAA-MM-DD (por defecto, hoy)")
    h.set_defaults(func=cmd_backfill)

    sub.add_parser("construir", help="Regenera el JSON de la web").set_defaults(func=cmd_build)
    sub.add_parser("comprobar", help="Ejecuta los controles de calidad").set_defaults(func=cmd_check)
    return p


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    args = build_parser().parse_args(argv)
    try:
        return args.func(args)
    except ree.REEError as e:
        print(f"Error de REE: {e}", file=sys.stderr)
        return 2
