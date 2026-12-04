-- Capa de agregados que consume la web.

-- Un registro por día: precios (media, mínimo, máximo) y generación (total y % renovable).
CREATE OR REPLACE TABLE diario AS
WITH p AS (
    SELECT fecha,
           avg(pvpc) AS pvpc_media, min(pvpc) AS pvpc_min, max(pvpc) AS pvpc_max,
           avg(spot) AS spot_media,
           count(*)  AS horas
    FROM precios
    GROUP BY fecha
), g AS (
    SELECT fecha,
           sum(mwh)                                         AS generacion_mwh,
           sum(mwh) FILTER (WHERE tipo = 'renovable')       AS renovable_mwh
    FROM generacion
    GROUP BY fecha
)
SELECT
    coalesce(p.fecha, g.fecha)                              AS fecha,
    round(p.pvpc_media, 2)                                  AS pvpc_media,
    round(p.pvpc_min, 2)                                    AS pvpc_min,
    round(p.pvpc_max, 2)                                    AS pvpc_max,
    round(p.spot_media, 2)                                  AS spot_media,
    p.horas,
    round(g.generacion_mwh, 0)                              AS generacion_mwh,
    round(100 * g.renovable_mwh / nullif(g.generacion_mwh, 0), 1) AS pct_renovable
FROM p FULL OUTER JOIN g ON p.fecha = g.fecha
ORDER BY fecha;

-- Un registro por mes con medias de precio y peso de las renovables.
CREATE OR REPLACE TABLE mensual AS
SELECT
    strftime(fecha, '%Y-%m')                                AS mes,
    round(avg(pvpc_media), 2)                               AS pvpc_media,
    round(avg(spot_media), 2)                               AS spot_media,
    round(100 * sum(generacion_mwh * pct_renovable / 100) / nullif(sum(generacion_mwh), 0), 1) AS pct_renovable,
    count(*)                                                AS dias
FROM diario
GROUP BY mes
ORDER BY mes;

-- Mix de generación mensual por grupo de tecnología, en GWh.
CREATE OR REPLACE TABLE mix_mensual AS
SELECT
    strftime(fecha, '%Y-%m')                                AS mes,
    grupo,
    round(sum(mwh) / 1000, 1)                               AS gwh
FROM generacion
GROUP BY mes, grupo
ORDER BY mes, grupo;
