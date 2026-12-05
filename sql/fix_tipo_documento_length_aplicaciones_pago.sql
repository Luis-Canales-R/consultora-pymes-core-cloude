-- ============================================================================
-- Fix: tbl_aplicaciones_pago.tipo_documento quedó en VARCHAR(10) desde Fase A
-- (alcanzaba para 'VENTA'/'COMPRA'). Fase B amplió el CHECK para aceptar
-- 'CUOTA_CREDITO' (13 caracteres) pero no amplió la columna -- SQL Server
-- truncaba silenciosamente el valor a insertar ('CUOTA_CRED') y rechazaba la
-- fila por violar el CHECK ck_aplic_tipo_v2. Nunca se detectó porque hasta
-- ahora no se había intentado aplicar un pago de tipo CUOTA_CREDITO.
--
-- Idempotente.
-- ============================================================================

USE consultora_pymes_core;
GO

IF EXISTS (
    SELECT 1 FROM sys.columns
    WHERE object_id = OBJECT_ID('tbl_aplicaciones_pago') AND name = 'tipo_documento' AND max_length = 10
)
BEGIN
    -- SQL Server no deja ALTER COLUMN mientras existan CHECK constraints que
    -- la referencian -- hay que soltarlas y volver a crearlas después.
    IF EXISTS (SELECT 1 FROM sys.check_constraints WHERE name = 'ck_aplic_tipo_v2')
        ALTER TABLE tbl_aplicaciones_pago DROP CONSTRAINT ck_aplic_tipo_v2;
    IF EXISTS (SELECT 1 FROM sys.check_constraints WHERE name = 'ck_aplic_doc_exclusivo_v2')
        ALTER TABLE tbl_aplicaciones_pago DROP CONSTRAINT ck_aplic_doc_exclusivo_v2;

    ALTER TABLE tbl_aplicaciones_pago ALTER COLUMN tipo_documento VARCHAR(20) NOT NULL;

    ALTER TABLE tbl_aplicaciones_pago ADD CONSTRAINT ck_aplic_tipo_v2
        CHECK (tipo_documento IN ('VENTA', 'COMPRA', 'CUOTA_CREDITO'));
    ALTER TABLE tbl_aplicaciones_pago ADD CONSTRAINT ck_aplic_doc_exclusivo_v2
        CHECK (
            (tipo_documento = 'VENTA' AND id_venta_devengada IS NOT NULL AND id_orden_compra IS NULL AND id_cuota_credito IS NULL) OR
            (tipo_documento = 'COMPRA' AND id_orden_compra IS NOT NULL AND id_venta_devengada IS NULL AND id_cuota_credito IS NULL) OR
            (tipo_documento = 'CUOTA_CREDITO' AND id_cuota_credito IS NOT NULL AND id_venta_devengada IS NULL AND id_orden_compra IS NULL)
        );
    PRINT 'tbl_aplicaciones_pago.tipo_documento ampliada a VARCHAR(20) y constraints recreadas.';
END
ELSE
    PRINT 'tbl_aplicaciones_pago.tipo_documento ya tenía el largo correcto -- no se hizo nada.';
GO

-- Verificación
SELECT c.name, ty.name AS tipo_dato, c.max_length
FROM sys.columns c
JOIN sys.types ty ON ty.user_type_id = c.user_type_id
WHERE c.object_id = OBJECT_ID('tbl_aplicaciones_pago') AND c.name = 'tipo_documento';
GO
