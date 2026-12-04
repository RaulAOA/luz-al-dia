# Luz al día

Pipeline de datos que descarga **cada día** el precio de la luz y la generación eléctrica de
España desde la API abierta de Red Eléctrica. Guarda el histórico en el repositorio, lo agrega con
**DuckDB** y lo publica en un panel web que se actualiza solo con **GitHub Actions**.

**Web:** https://raulaoa.github.io/luz-al-dia/

![Panel de Luz al día](docs/captura.png)

## Qué muestra

- **Precio de hoy (y de mañana a partir de las 20:15) hora a hora**, con horas baratas, medias y
  caras, la hora más barata, la más cara y la **mejor franja de 3 horas** para poner la lavadora.
- **Comparación** del precio del día con la media de los 30 días anteriores.
- **Evolución histórica** del PVPC (tarifa regulada) y del mercado mayorista desde 2023, y
  comparación mes a mes entre años.
- **Mix de generación** mensual por tecnología y **peso de las renovables** día a día.
- **Relación entre renovables y precio**: en el último año, más renovables va de la mano de una luz
  más barata en el mercado mayorista (correlación de −0,73).

## Cómo funciona

```
API de REE ──► extracción (luz/ree.py) ──► CSV versionados (data/) ──► DuckDB (luz/sql/) ──► site/data/luz.json ──► web estática
                 tramos, reintentos           upsert idempotente          staging + agregados     controles de calidad       GitHub Pages
```

Cada día hacia las 20:45 y las 8:15 (hora peninsular en invierno; una hora más tarde en verano), una GitHub Action ejecuta el pipeline:

1. Descarga los precios de los últimos 7 días y de mañana, y la generación de las últimas 3 semanas.
2. Hace un *upsert* en los CSV: añade lo nuevo y corrige lo que REE haya revisado, sin duplicar.
3. Agrega con SQL en DuckDB y genera el JSON de la web.
4. Pasa los **controles de calidad**. Si fallan, no se guarda nada y la web no cambia.
5. Hace commit de los datos (el historial de git es el historial de los datos) y despliega la web.

## Tecnologías

Python 3.10+ · DuckDB (SQL) · GitHub Actions (tarea programada + CI + despliegue) · GitHub Pages ·
HTML, CSS y JavaScript sin framework · Chart.js · pytest

## Ejecutarlo en local

```bash
git clone https://github.com/RaulAOA/luz-al-dia.git
cd luz-al-dia
python -m venv .venv
# Windows: .venv\Scripts\activate   ·   Linux/macOS: source .venv/bin/activate
pip install -e ".[dev]"
```

Ver la web con los datos que ya trae el repositorio:

```bash
python -m http.server 8000 -d site
# abre http://localhost:8000
```

## Cómo probarlo

```bash
python -m luz actualizar                 # descarga los últimos días y regenera la web (no necesita clave)
python -m luz historico --desde 2024-01-01 --hasta 2024-03-31   # carga un rango histórico
python -m luz construir                  # solo regenera site/data/luz.json
python -m luz comprobar                  # solo los controles de calidad
pytest -q                                # tests, sin red: usan respuestas reales de REE guardadas
```

También se pueden consultar los datos directamente con DuckDB:

```sql
-- duckdb · hora media más barata del año (fecha_hora como texto para conservar la hora local)
SELECT substr(fecha_hora, 12, 2) AS hora, round(avg(pvpc) / 1000, 3) AS eur_kwh
FROM read_csv('data/precios_horarios.csv', types = {'fecha_hora': 'VARCHAR'})
WHERE fecha_hora >= '2026-01-01'
GROUP BY hora ORDER BY eur_kwh;
```

## Datos

| Archivo | Contenido |
|---|---|
| `data/precios_horarios.csv` | Una fila por hora: `fecha_hora` (hora local con su desfase), `pvpc` y `spot` en €/MWh |
| `data/generacion_diaria.csv` | Una fila por día y tecnología: `fecha`, `tecnologia`, `tipo` (renovable / no_renovable), `mwh` |
| `site/data/luz.json` | Agregados que lee la web |

- **PVPC**: término de energía de la tarifa regulada 2.0TD (incluye peajes y cargos, sin impuestos).
- **Spot**: precio del mercado diario. Desde octubre de 2025 es cuartohorario y aquí se agrega a la media horaria.
- **Generación**: sistema peninsular. REE la consolida con unos días de retraso.

## Configuración

No necesita claves ni variables de entorno. Opciones de la línea de comandos:

| Opción | Por defecto | Uso |
|---|---|---|
| `--datos` | `data` | Carpeta de los CSV |
| `--salida` | `site/data/luz.json` | JSON de la web |
| `actualizar --dias-precios` | `7` | Días de precios que se vuelven a descargar |
| `actualizar --dias-generacion` | `21` | Días de generación que se vuelven a descargar |

Para tu propia copia, activa GitHub Pages con origen **GitHub Actions** (*Settings → Pages*). La
tarea programada empieza sola. GitHub puede desactivar las tareas programadas de repositorios sin
actividad durante 60 días; se reactivan desde la pestaña *Actions*.

## Estructura

```
luz/
  ree.py            extracción: cliente de la API de REE, tramos y reintentos
  store.py          carga: upsert idempotente en CSV
  sql/              transformación en DuckDB: 01_staging.sql y 02_marts.sql
  transform.py      ejecuta el SQL, calcula la mejor franja y genera el JSON
  quality.py        controles de calidad (errores que paran el pipeline y avisos)
  cli.py            comandos actualizar, historico, construir y comprobar
data/               histórico en CSV (lo actualiza la Action)
site/               web estática: index.html, style.css, app.js y data/luz.json
tests/              pytest con respuestas reales de REE en tests/fixtures
.github/workflows/  datos.yml: tests, actualización diaria, commit de datos y despliegue
```

## Decisiones técnicas

- **Los CSV en git como almacén.** Para unos pocos MB es más simple y transparente que una base de
  datos: cada actualización es un commit y cualquier cambio de REE queda registrado.
- **Upsert idempotente.** Repetir una carga no duplica nada, y repasar los últimos días recoge las
  revisiones de REE.
- **Hora local con su desfase.** `2026-10-25T02:00:00+02:00` y `…+01:00` son horas distintas, así que
  los días de cambio de hora tienen 23 o 25 horas sin mezclar datos. Hay un test con un día real.
- **Peticiones por tramos.** La API rechaza rangos horarios de más de un mes y a veces repite una
  serie; el cliente divide las peticiones, reintenta con espera creciente y elimina repetidos.
- **SQL por capas.** *Staging* (tipos y columnas derivadas) separado de los agregados que usa la
  web, como en un proyecto dbt pero sin la dependencia.
- **La calidad bloquea la publicación.** Días con horas imposibles, precios fuera de rango o
  generación casi nula paran el pipeline antes del commit.

## Licencia

MIT. Datos: [Red Eléctrica de España](https://www.ree.es/es/apidatos). Proyecto personal sin relación con REE.
