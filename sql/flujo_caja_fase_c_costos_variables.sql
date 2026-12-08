-- ====================================================================
-- Proyecto: Sistema RDBMS para PyMEs -- Plataforma de Control de Gestión
-- Objeto: Flujo de Caja Proyectado -- Fase C: Costos variables
--         proyectados + Forecast Accuracy.
--
-- CONTEXTO: las Fases A y B (ver sql/flujo_caja_fase_a_cxc_cxp.sql,
-- sql/flujo_caja_fase_b_compromisos_creditos.sql) proyectan flujo de
-- caja a partir de DOCUMENTOS REALES ya existentes (facturas pendientes,
-- cuotas de crédito, compromisos recurrentes). La Fase C es distinta:
-- proyecta el costo variable de VENTAS FUTURAS QUE TODAVÍA NO EXISTEN
-- como documento -- no hay ninguna factura ni orden de compra que
-- leer, así que no puede construirse con el mismo patrón de
-- "repartir documento real". Es, a propósito, una estimación.
--
-- DISEÑO (acordado con el usuario, 2026-12-08):
-- 1. Se marca cuenta por cuenta (cat_plan_cuentas.es_costo_variable) si
--    un Costo/Gasto escala con la venta (variable) o no (fijo) -- mismo
--    patrón ya usado para subclasificacion_resultado (Hallazgo #33):
--    columna NULLABLE con default, backfill razonable por prefijo de
--    código, y el usuario puede corregir cuentas puntuales con UPDATE.
--    No existe una pantalla de edición del Plan de Cuentas en la
--    plataforma (el catálogo se carga y ajusta vía scripts SQL en SSMS,
--    igual que las cuentas de Seguro/Comisión del Hallazgo #33) -- Fase C
--    sigue el mismo patrón, no se construye una pantalla nueva solo
--    para esto.
-- 2. % histórico de costo variable = costos variables reales / ventas
--    reales de los últimos 6 meses CERRADOS (no incluye el mes en
--    curso, que todavía no terminó). Un solo % global (no por centro
--    de costo) -- decisión explícita del usuario, para empezar simple.
-- 3. Ventas futuras proyectadas: por defecto, promedio móvil de ventas
--    reales de los últimos 6 meses; el usuario puede sobrescribir un
--    mes puntual con un monto manual (tbl_ventas_proyectadas_manual) si
--    tiene mejor información (ej. un contrato ya firmado).
-- 4. El costo variable proyectado para un mes futuro se muestra como
--    una fila INFORMATIVA aparte en la cascada del Flujo de Caja
--    ("Costos variables proyectados (estimado)") -- a propósito NO se
--    suma al saldo de Liquidez proyectada: proyectar solo el costo sin
--    proyectar también el ingreso de la venta que lo origina
--    distorsionaría la liquidez en sentido negativo (se vería solo la
--    salida de caja, nunca la entrada). Mismo principio conservador que
--    el Hallazgo #36: mejor no tocar algo que modelarlo a medias.
-- 5. Forecast accuracy: para cada mes ya CERRADO, compara lo que se
--    habría proyectado en ese momento (con el % histórico y la venta
--    proyectada calculados SOLO con datos anteriores a ese mes, para
--    que la comparación sea justa) contra lo real de ese mes.
-- ====================================================================

USE consultora_pymes_core;
GO

-- --------------------------------------------------------------------
-- 1. cat_plan_cuentas.es_costo_variable
-- --------------------------------------------------------------------
IF NOT EXISTS (
    SELECT 1 FROM sys.columns
    WHERE object_id = OBJECT_ID('dbo.cat_plan_cuentas') AND name = 'es_costo_variable'
)
BEGIN
    ALTER TABLE dbo.cat_plan_cuentas ADD es_costo_variable BIT NOT NULL DEFAULT 0;
    PRINT 'Columna es_costo_variable agregada a cat_plan_cuentas (default 0 = fijo).';
END
ELSE
BEGIN
    PRINT 'La columna es_costo_variable ya existía -- no se agregó de nuevo.';
END
GO

-- Backfill razonable por defecto (el usuario puede corregir cuentas
-- puntuales después con UPDATE, igual que las cuentas de Seguro/
-- Comisión del Hallazgo #33):
--   - 5.x (COSTO/COGS): variable por defecto -- materia prima, mano de
--     obra directa, normalmente escalan con la venta.
--   - 6.1.x/6.2.x (GAV): fijo por defecto -- sueldos administrativos,
--     arriendos, servicios básicos normalmente NO escalan con la venta.
--     Si el usuario tiene una cuenta de comisiones de venta o similar
--     que sí es variable, debe marcarla manualmente:
--       UPDATE dbo.cat_plan_cuentas SET es_costo_variable = 1
--       WHERE codigo_cuenta = '6.2.0X.00X';
--   - 6.3.x/6.4.x (Depreciación, Financiero, Impuesto): fijo por
--     defecto -- ninguno de estos escala con el volumen de venta.
UPDATE dbo.cat_plan_cuentas
SET es_costo_variable = 1
WHERE tipo_cuenta = 'COSTO' AND es_imputable = 1;

-- --------------------------------------------------------------------
-- 2. tbl_ventas_proyectadas_manual -- override manual de venta futura
--    por mes, cuando el usuario tiene mejor información que el
--    promedio móvil (ej. un contrato ya firmado para un mes puntual).
-- --------------------------------------------------------------------
IF OBJECT_ID('dbo.tbl_ventas_proyectadas_manual', 'U') IS NULL
BEGIN
    CREATE TABLE dbo.tbl_ventas_proyectadas_manual (
        anio_mes CHAR(7) PRIMARY KEY,  -- 'YYYY-MM'
        monto_proyectado DECIMAL(18,2) NOT NULL CHECK (monto_proyectado >= 0),
        created_at DATETIME DEFAULT GETDATE()
    );
    PRINT 'Tabla tbl_ventas_proyectadas_manual creada.';
END
ELSE
BEGIN
    PRINT 'La tabla tbl_ventas_proyectadas_manual ya existía -- no se creó de nuevo.';
END
GO

-- Verificación: cuentas imputables de tipo COSTO/GASTO que podrían
-- necesitar revisión manual de es_costo_variable (ej. una comisión de
-- venta clasificada como GASTO que en realidad es variable).
SELECT id_cuenta, codigo_cuenta, nombre_cuenta, tipo_cuenta, es_costo_variable
FROM dbo.cat_plan_cuentas
WHERE tipo_cuenta IN ('COSTO', 'GASTO') AND es_imputable = 1
ORDER BY codigo_cuenta;
GO
