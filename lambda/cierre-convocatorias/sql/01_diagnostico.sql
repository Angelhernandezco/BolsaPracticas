-- Ejecutar en bd_bolsa_practicas mediante psql desde la EC2 autorizada.
-- NO MODIFICA DATOS.
\echo '=== Columnas de convocatoria ==='
SELECT column_name, data_type, is_nullable, column_default
FROM information_schema.columns
WHERE table_schema = 'public' AND table_name = 'convocatoria'
ORDER BY ordinal_position;

\echo '=== Estados registrados ==='
SELECT estado, COUNT(*) AS cantidad FROM public.convocatoria GROUP BY estado;

\echo '=== Restricciones de estado y estructura ==='
SELECT conname, pg_get_constraintdef(oid)
FROM pg_constraint
WHERE conrelid = 'public.convocatoria'::regclass;

\echo '=== Zona horaria de PostgreSQL ==='
SHOW TIME ZONE;
SELECT (CURRENT_TIMESTAMP AT TIME ZONE 'America/Mazatlan')::date AS fecha_local_mochis;

\echo '=== Convocatorias: revisar fecha_cierre SIN modificar datos ==='
SELECT id_convocatoria, titulo, estado, fecha_cierre, CURRENT_TIMESTAMP AS ahora,
       CASE WHEN fecha_cierre IS NULL THEN 'SIN FECHA'
            WHEN fecha_cierre <= CURRENT_TIMESTAMP THEN 'VENCIDA'
            ELSE 'VIGENTE' END AS situacion
FROM public.convocatoria ORDER BY id_convocatoria;
