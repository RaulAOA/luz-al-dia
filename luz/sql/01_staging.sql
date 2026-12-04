-- Capa de staging: lee los CSV y deriva las columnas de fecha en hora local española.
-- fecha_hora ya viene en hora local con su desfase (+01:00 / +02:00), así que la fecha
-- y la hora local salen del propio texto, sin conversiones de zona horaria.

CREATE OR REPLACE VIEW precios AS
SELECT
    fecha_hora,
    CAST(substr(fecha_hora, 1, 10) AS DATE)        AS fecha,
    CAST(substr(fecha_hora, 12, 2) AS INTEGER)     AS hora,
    pvpc,
    spot
FROM read_csv('{precios_csv}', header = true,
              columns = {{'fecha_hora': 'VARCHAR', 'pvpc': 'DOUBLE', 'spot': 'DOUBLE'}});

CREATE OR REPLACE VIEW generacion AS
SELECT
    CAST(fecha AS DATE) AS fecha,
    tecnologia,
    tipo,
    mwh,
    CASE
        WHEN tecnologia = 'Eólica'                                         THEN 'Eólica'
        WHEN tecnologia = 'Solar fotovoltaica'                             THEN 'Solar fotovoltaica'
        WHEN tecnologia IN ('Hidráulica', 'Hidroeólica')                   THEN 'Hidráulica'
        WHEN tecnologia = 'Nuclear'                                        THEN 'Nuclear'
        WHEN tecnologia = 'Ciclo combinado'                                THEN 'Ciclo combinado'
        WHEN tecnologia IN ('Cogeneración', 'Residuos no renovables',
                            'Residuos renovables')                         THEN 'Cogeneración y residuos'
        WHEN tecnologia IN ('Carbón', 'Turbina de vapor', 'Turbina de gas',
                            'Motores diésel', 'Fuel + Gas')                THEN 'Carbón y fuel'
        ELSE 'Otras renovables'
    END AS grupo
FROM read_csv('{generacion_csv}', header = true,
              columns = {{'fecha': 'VARCHAR', 'tecnologia': 'VARCHAR', 'tipo': 'VARCHAR', 'mwh': 'DOUBLE'}});
