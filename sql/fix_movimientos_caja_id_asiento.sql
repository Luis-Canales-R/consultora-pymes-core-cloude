-- PRERREQUISITO: sql/crear_tablas_transaccionales_granular.sql y
-- sql/crear_modulo_contabilidad_transacciones.sql deben estar ejecutados.
-- Este archivo es un ALTER seguro: no borra tablas ni datos.
--
-- CONTEXTO (Hallazgo #36 del plan): se detectó que el pago de una cuota de
-- crédito queda mal contabilizado en el libro real (ver sp_corregir_
-- asiento_pago_cuota_credito.sql para la corrección en sí). Para poder
-- ubicar de forma confiable el asiento contable que generó un movimiento
-- de Caja (hoy solo se puede inferir por coincidencia de glosa + fecha,
-- algo frágil), se agrega esta columna de enlace directo.
--
-- A futuro, el backend (app.py) la completa automáticamente al registrar
-- cada movimiento nuevo (sp_procesar_movimiento_caja_externo ya devuelve
-- el id_asiento generado en su SELECT; antes se descartaba).

USE consultora_pymes_core;
GO

IF NOT EXISTS (
    SELECT 1 FROM INFORMATION_SCHEMA.COLUMNS
    WHERE TABLE_NAME = 'tbl_movimientos_caja' AND COLUMN_NAME = 'id_asiento'
)
BEGIN
    ALTER TABLE tbl_movimientos_caja ADD id_asiento INT NULL;
    ALTER TABLE tbl_movimientos_caja ADD CONSTRAINT fk_caja_asiento
        FOREIGN KEY (id_asiento) REFERENCES tbl_asientos_cabecera(id_asiento);
    PRINT 'Columna id_asiento agregada a tbl_movimientos_caja.';
END
ELSE
    PRINT 'tbl_movimientos_caja.id_asiento ya existía -- no se hizo nada.';
GO

-- ----------------------------------------------------------------------
-- Backfill best-effort para movimientos ya existentes (creados antes de
-- este cambio): se identifica el asiento por coincidencia de glosa_general
-- ('Ingreso de caja: '/'Egreso de caja: '/'Traspaso de caja: ' + glosa del
-- movimiento) y misma fecha. Si hay más de un movimiento con la misma
-- glosa+fecha, se deja sin completar (NULL) en vez de adivinar -- es
-- preferible no enlazar a enlazar mal.
-- ----------------------------------------------------------------------
;WITH candidatos AS (
    SELECT
        m.id_movimiento,
        a.id_asiento,
        ROW_NUMBER() OVER (PARTITION BY m.id_movimiento ORDER BY a.id_asiento) AS rn_por_mov,
        COUNT(*) OVER (PARTITION BY m.id_movimiento) AS total_por_mov
    FROM tbl_movimientos_caja m
    INNER JOIN tbl_asientos_cabecera a
        ON a.fecha_asiento = m.fecha_movimiento
       AND a.glosa_general = (
            CASE m.tipo_flujo
                WHEN 'INGRESO' THEN 'Ingreso de caja: '
                WHEN 'EGRESO' THEN 'Egreso de caja: '
                ELSE 'Traspaso de caja: '
            END + m.glosa_movimiento)
    WHERE m.id_asiento IS NULL
)
UPDATE mc
SET mc.id_asiento = c.id_asiento
FROM tbl_movimientos_caja mc
INNER JOIN candidatos c ON c.id_movimiento = mc.id_movimiento
WHERE c.total_por_mov = 1;  -- solo si el match es único

-- Verificación: cuántos movimientos quedaron sin enlazar (requieren
-- revisión manual si en algún momento se necesita corregir su asiento).
SELECT
    COUNT(*) AS total_movimientos,
    SUM(CASE WHEN id_asiento IS NOT NULL THEN 1 ELSE 0 END) AS con_asiento_enlazado,
    SUM(CASE WHEN id_asiento IS NULL THEN 1 ELSE 0 END) AS sin_enlazar
FROM tbl_movimientos_caja;
GO
