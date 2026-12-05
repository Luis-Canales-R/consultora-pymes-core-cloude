-- ============================================================================
-- Fase B2 (2026-12-05): Seguro de desgravamen + Comisión en cuotas de crédito
-- ============================================================================
-- El usuario preguntó si el diseño de Créditos (Fase B, ver
-- sql/flujo_caja_fase_b_compromisos_creditos.sql) contemplaba seguros y
-- comisiones -- no los contemplaba: solo modelaba capital + interés.
--
-- En la práctica bancaria chilena, casi todo crédito de consumo/hipotecario
-- cobra en CADA cuota, además del interés:
--   - Seguro de Desgravamen (casi siempre obligatorio): un % mensual sobre el
--     saldo insoluto -- misma mecánica que el interés, baja con el tiempo.
--   - Comisión de administración: un monto fijo mensual, independiente del
--     saldo.
-- Ambos son GASTOS reales, pero NO son Gasto Financiero -- van a sus propias
-- cuentas (ej. "Seguros" y "Gastos Bancarios/Comisiones"), separadas de
-- "Gasto Financiero por Intereses". Mezclarlos distorsionaría el indicador de
-- costo financiero real de la deuda en el Estado de Resultados.
--
-- Diseño (ambos campos opcionales, default 0 -- no rompe créditos ya
-- cargados en Fase B, que seguirán funcionando con seguro/comisión = 0):
--   - tbl_creditos_prestamos gana tasa_seguro_mensual (% sobre el saldo
--     insoluto ANTES de amortizar esa cuota, igual mecánica que el interés),
--     monto_comision_fija (monto fijo que se repite en cada cuota), e
--     id_cuenta_seguro / id_cuenta_comision (cuentas de Gasto, NULL si no
--     aplica).
--   - tbl_credito_cuotas gana monto_seguro y monto_comision; monto_cuota
--     (computed column) pasa de (capital + interes) a
--     (capital + interes + seguro + comision) -- se recrea porque SQL Server
--     no permite ALTER de una computed column, solo DROP + ADD.
--   - vw_credito_cuotas_pendientes se recrea exponiendo las columnas nuevas
--     y las 2 cuentas nuevas, para que la cascada de Flujo de Caja pueda
--     prorratear seguro/comisión a Gastos igual que ya hace con el interés.
-- ============================================================================

-- ----------------------------------------------------------------------------
-- 1. tbl_creditos_prestamos: tasas/cuentas de seguro y comisión
-- ----------------------------------------------------------------------------
IF NOT EXISTS (
    SELECT 1 FROM INFORMATION_SCHEMA.COLUMNS
    WHERE TABLE_NAME = 'tbl_creditos_prestamos' AND COLUMN_NAME = 'tasa_seguro_mensual'
)
BEGIN
    ALTER TABLE tbl_creditos_prestamos ADD tasa_seguro_mensual DECIMAL(9,6) NOT NULL
        CONSTRAINT df_credito_tasa_seguro DEFAULT 0
        CONSTRAINT ck_credito_tasa_seguro CHECK (tasa_seguro_mensual >= 0);
    PRINT 'Columna tasa_seguro_mensual agregada a tbl_creditos_prestamos.';
END
ELSE
    PRINT 'tbl_creditos_prestamos.tasa_seguro_mensual ya existia -- no se hizo nada.';
GO

IF NOT EXISTS (
    SELECT 1 FROM INFORMATION_SCHEMA.COLUMNS
    WHERE TABLE_NAME = 'tbl_creditos_prestamos' AND COLUMN_NAME = 'monto_comision_fija'
)
BEGIN
    ALTER TABLE tbl_creditos_prestamos ADD monto_comision_fija DECIMAL(18,2) NOT NULL
        CONSTRAINT df_credito_comision_fija DEFAULT 0
        CONSTRAINT ck_credito_comision_fija CHECK (monto_comision_fija >= 0);
    PRINT 'Columna monto_comision_fija agregada a tbl_creditos_prestamos.';
END
ELSE
    PRINT 'tbl_creditos_prestamos.monto_comision_fija ya existia -- no se hizo nada.';
GO

IF NOT EXISTS (
    SELECT 1 FROM INFORMATION_SCHEMA.COLUMNS
    WHERE TABLE_NAME = 'tbl_creditos_prestamos' AND COLUMN_NAME = 'id_cuenta_seguro'
)
BEGIN
    ALTER TABLE tbl_creditos_prestamos ADD id_cuenta_seguro INT NULL;
    ALTER TABLE tbl_creditos_prestamos ADD CONSTRAINT fk_credito_cuenta_seguro
        FOREIGN KEY (id_cuenta_seguro) REFERENCES cat_plan_cuentas(id_cuenta);
    PRINT 'Columna id_cuenta_seguro agregada a tbl_creditos_prestamos.';
END
ELSE
    PRINT 'tbl_creditos_prestamos.id_cuenta_seguro ya existia -- no se hizo nada.';
GO

IF NOT EXISTS (
    SELECT 1 FROM INFORMATION_SCHEMA.COLUMNS
    WHERE TABLE_NAME = 'tbl_creditos_prestamos' AND COLUMN_NAME = 'id_cuenta_comision'
)
BEGIN
    ALTER TABLE tbl_creditos_prestamos ADD id_cuenta_comision INT NULL;
    ALTER TABLE tbl_creditos_prestamos ADD CONSTRAINT fk_credito_cuenta_comision
        FOREIGN KEY (id_cuenta_comision) REFERENCES cat_plan_cuentas(id_cuenta);
    PRINT 'Columna id_cuenta_comision agregada a tbl_creditos_prestamos.';
END
ELSE
    PRINT 'tbl_creditos_prestamos.id_cuenta_comision ya existia -- no se hizo nada.';
GO

-- ----------------------------------------------------------------------------
-- 2. tbl_credito_cuotas: monto_seguro, monto_comision, y recrear monto_cuota
-- ----------------------------------------------------------------------------
IF NOT EXISTS (
    SELECT 1 FROM INFORMATION_SCHEMA.COLUMNS
    WHERE TABLE_NAME = 'tbl_credito_cuotas' AND COLUMN_NAME = 'monto_seguro'
)
BEGIN
    -- Se dropea primero el computed column monto_cuota: depende solo de
    -- monto_capital/monto_interes hoy, y hay que recrearlo para que sume
    -- tambien monto_seguro/monto_comision (SQL Server no permite ALTER de
    -- una computed column).
    ALTER TABLE tbl_credito_cuotas DROP COLUMN monto_cuota;
    ALTER TABLE tbl_credito_cuotas ADD monto_seguro DECIMAL(18,2) NOT NULL
        CONSTRAINT df_cuota_seguro DEFAULT 0
        CONSTRAINT ck_cuota_seguro CHECK (monto_seguro >= 0);
    ALTER TABLE tbl_credito_cuotas ADD monto_comision DECIMAL(18,2) NOT NULL
        CONSTRAINT df_cuota_comision DEFAULT 0
        CONSTRAINT ck_cuota_comision CHECK (monto_comision >= 0);
    ALTER TABLE tbl_credito_cuotas ADD monto_cuota AS
        (monto_capital + monto_interes + monto_seguro + monto_comision) PERSISTED;
    PRINT 'Columnas monto_seguro/monto_comision agregadas y monto_cuota recreado en tbl_credito_cuotas.';
END
ELSE
    PRINT 'tbl_credito_cuotas.monto_seguro ya existia -- no se hizo nada.';
GO

-- ----------------------------------------------------------------------------
-- 3. Vista: se recrea exponiendo las columnas/cuentas nuevas (CREATE OR ALTER
--    es siempre seguro de re-ejecutar)
-- ----------------------------------------------------------------------------
CREATE OR ALTER VIEW vw_credito_cuotas_pendientes AS
SELECT
    cu.id_cuota,
    cu.id_credito,
    cr.descripcion AS descripcion_credito,
    cr.id_cuenta_gasto_financiero,
    cr.id_cuenta_pasivo,
    cr.id_cuenta_seguro,
    cr.id_cuenta_comision,
    cr.id_centro_costo,
    cu.numero_cuota,
    cu.fecha_vencimiento,
    cu.monto_capital,
    cu.monto_interes,
    cu.monto_seguro,
    cu.monto_comision,
    cu.monto_cuota,
    ISNULL(ap.monto_aplicado_total, 0) AS monto_aplicado,
    cu.monto_cuota - ISNULL(ap.monto_aplicado_total, 0) AS saldo_pendiente,
    CASE
        WHEN cu.monto_cuota - ISNULL(ap.monto_aplicado_total, 0) <= 0 THEN 'PAGADO'
        WHEN ISNULL(ap.monto_aplicado_total, 0) > 0 THEN 'PARCIAL'
        ELSE 'PENDIENTE'
    END AS estado_pago
FROM tbl_credito_cuotas cu
INNER JOIN tbl_creditos_prestamos cr ON cr.id_credito = cu.id_credito
LEFT JOIN (
    SELECT id_cuota_credito, SUM(monto_aplicado) AS monto_aplicado_total
    FROM tbl_aplicaciones_pago
    WHERE estado_activo = 1 AND tipo_documento = 'CUOTA_CREDITO'
    GROUP BY id_cuota_credito
) ap ON ap.id_cuota_credito = cu.id_cuota
WHERE cr.activo = 1;
GO
