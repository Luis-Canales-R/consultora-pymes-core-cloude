-- ============================================================================
-- Flujo de Caja Proyectado -- Fase B: Compromisos recurrentes (arriendos,
-- servicios, sueldos) + Creditos/Prestamos con tabla de amortizacion.
--
-- DISEÑO ACORDADO CON EL USUARIO (2026-12-05):
-- 1. Compromisos recurrentes (arriendo, servicios basicos, sueldos):
--    se modelan como una "plantilla de documento recurrente" (patron
--    estandar de ERP -- Odoo/SAP/QuickBooks "recurring vendor bill"), NO
--    como un catalogo paralelo con su propia logica de conciliacion. El
--    backend, periodicamente o a pedido, genera documentos REALES de
--    Compras y Gastos (via el mismo _ejecutar_linea_compra_mssql / SP
--    sp_procesar_compra_externa ya validado en Fase A) con su fecha de
--    vencimiento futura. Esos documentos quedan pendientes en
--    vw_cuentas_por_pagar igual que cualquier otra compra, y se pagan y
--    aplican con el MISMO mecanismo de tbl_aplicaciones_pago de Fase A.
--    No se crea ninguna tabla ni vista nueva de "pendientes" para esto --
--    solo el catalogo de la plantilla (tbl_compromisos_recurrentes).
--
-- 2. Creditos/Prestamos: una cuota mezcla Capital (reduce un Pasivo, NO es
--    gasto) e Interes (si es Gasto Financiero real). Forzar esto a pasar
--    por sp_procesar_compra_externa distorsionaria el Estado de Resultados
--    (todo el monto de la cuota se cargaria a una cuenta de Costo/Gasto).
--    Por eso los creditos usan su PROPIA tabla de "documento pendiente"
--    (tbl_credito_cuotas, un analogo de tbl_ordenes_compra) + su propia
--    vista de pendientes (vw_credito_cuotas_pendientes, analoga a
--    vw_cuentas_por_pagar) -- pero reutilizando tbl_aplicaciones_pago
--    (un nuevo tipo_documento = 'CUOTA_CREDITO') para aplicar pagos
--    parciales/totales, exactamente igual que Fase A. La cascada del
--    Flujo de Caja reparte cada cuota pendiente en 2: el interes va a la
--    seccion GASTOS (cuenta de Gasto Financiero del credito) y el capital
--    va a la seccion OTROS_FINANCIAMIENTO (cuenta de Pasivo del credito),
--    reusando el mismo patron de prorrateo ya construido para
--    ventas/compras.
--
-- Asientos contables: el desembolso inicial de un credito nuevo, y el
-- pago real de cada cuota (Debe Gasto Financiero + Debe Pasivo / Haber
-- Caja), se registran con el mecanismo generico ya existente
-- (sp_registrar_asiento_contable) desde el backend al aplicar el pago --
-- no requiere cambios en este script.
--
-- Idempotente.
-- ============================================================================

USE consultora_pymes_core;
GO

-- ============================================================================
-- 1. Compromisos recurrentes (plantilla de documento recurrente)
-- ============================================================================
IF NOT EXISTS (SELECT 1 FROM sys.tables WHERE name = 'tbl_compromisos_recurrentes')
BEGIN
    CREATE TABLE tbl_compromisos_recurrentes (
        id_compromiso INT IDENTITY(1,1) PRIMARY KEY,
        descripcion VARCHAR(150) NOT NULL,
        id_tercero INT NOT NULL,
        id_item INT NOT NULL, -- item de tbl_productos_servicios ya homologado (trae su propia cuenta de costo/gasto)
        monto_estimado DECIMAL(18,2) NOT NULL CHECK (monto_estimado > 0),
        periodicidad VARCHAR(20) NOT NULL CHECK (periodicidad IN ('MENSUAL', 'BIMESTRAL', 'TRIMESTRAL', 'SEMESTRAL', 'ANUAL')),
        dias_plazo_pago INT NOT NULL DEFAULT 0, -- dias entre fecha_emision y fecha_vencimiento_pago del documento generado
        fecha_proxima_generacion DATE NOT NULL, -- proxima fecha_emision pendiente de generar
        fecha_termino DATE NULL, -- NULL = contrato indefinido
        meses_anticipacion INT NOT NULL DEFAULT 3, -- cuantos periodos adelante mantener generados
        id_centro_costo INT NULL,
        activo BIT NOT NULL DEFAULT 1,
        created_at DATETIME NOT NULL DEFAULT GETDATE(),
        CONSTRAINT fk_compromiso_tercero FOREIGN KEY (id_tercero) REFERENCES tbl_terceros(id_tercero),
        CONSTRAINT fk_compromiso_item FOREIGN KEY (id_item) REFERENCES tbl_productos_servicios(id_item),
        CONSTRAINT fk_compromiso_centro_costo FOREIGN KEY (id_centro_costo) REFERENCES tbl_centros_costo(id_centro_costo)
    );
    PRINT 'Tabla tbl_compromisos_recurrentes creada.';
END
ELSE
    PRINT 'tbl_compromisos_recurrentes ya existia -- no se hizo nada.';
GO

-- Historial de folios generados por cada compromiso (para no regenerar dos
-- veces el mismo periodo si el usuario aprieta "Generar" mas de una vez).
IF NOT EXISTS (SELECT 1 FROM sys.tables WHERE name = 'tbl_compromisos_generados')
BEGIN
    CREATE TABLE tbl_compromisos_generados (
        id_generado INT IDENTITY(1,1) PRIMARY KEY,
        id_compromiso INT NOT NULL,
        folio_oc VARCHAR(50) NOT NULL UNIQUE,
        fecha_emision_generada DATE NOT NULL,
        created_at DATETIME NOT NULL DEFAULT GETDATE(),
        CONSTRAINT fk_compromiso_generado FOREIGN KEY (id_compromiso) REFERENCES tbl_compromisos_recurrentes(id_compromiso)
    );
    PRINT 'Tabla tbl_compromisos_generados creada.';
END
ELSE
    PRINT 'tbl_compromisos_generados ya existia -- no se hizo nada.';
GO

-- ============================================================================
-- 2. Creditos / Prestamos
-- ============================================================================
IF NOT EXISTS (SELECT 1 FROM sys.tables WHERE name = 'tbl_creditos_prestamos')
BEGIN
    CREATE TABLE tbl_creditos_prestamos (
        id_credito INT IDENTITY(1,1) PRIMARY KEY,
        descripcion VARCHAR(150) NOT NULL,
        id_tercero INT NOT NULL, -- banco / acreedor
        monto_original DECIMAL(18,2) NOT NULL CHECK (monto_original > 0),
        saldo_insoluto_inicial DECIMAL(18,2) NOT NULL CHECK (saldo_insoluto_inicial > 0), -- = monto_original si es credito nuevo
        tasa_interes_mensual DECIMAL(9,6) NOT NULL CHECK (tasa_interes_mensual >= 0), -- ej 0.012 = 1.2% mensual
        plazo_cuotas INT NOT NULL CHECK (plazo_cuotas > 0), -- cuotas restantes desde fecha_primera_cuota
        fecha_primera_cuota DATE NOT NULL,
        tipo_amortizacion VARCHAR(10) NOT NULL CHECK (tipo_amortizacion IN ('FRANCES', 'MANUAL')),
        id_cuenta_gasto_financiero INT NOT NULL, -- cat_plan_cuentas, tipo_cuenta = GASTO (interes)
        id_cuenta_pasivo INT NOT NULL, -- cat_plan_cuentas, tipo_cuenta = PASIVO (capital)
        id_centro_costo INT NULL,
        activo BIT NOT NULL DEFAULT 1,
        created_at DATETIME NOT NULL DEFAULT GETDATE(),
        CONSTRAINT fk_credito_tercero FOREIGN KEY (id_tercero) REFERENCES tbl_terceros(id_tercero),
        CONSTRAINT fk_credito_cuenta_gasto FOREIGN KEY (id_cuenta_gasto_financiero) REFERENCES cat_plan_cuentas(id_cuenta),
        CONSTRAINT fk_credito_cuenta_pasivo FOREIGN KEY (id_cuenta_pasivo) REFERENCES cat_plan_cuentas(id_cuenta),
        CONSTRAINT fk_credito_centro_costo FOREIGN KEY (id_centro_costo) REFERENCES tbl_centros_costo(id_centro_costo)
    );
    PRINT 'Tabla tbl_creditos_prestamos creada.';
END
ELSE
    PRINT 'tbl_creditos_prestamos ya existia -- no se hizo nada.';
GO

IF NOT EXISTS (SELECT 1 FROM sys.tables WHERE name = 'tbl_credito_cuotas')
BEGIN
    CREATE TABLE tbl_credito_cuotas (
        id_cuota INT IDENTITY(1,1) PRIMARY KEY,
        id_credito INT NOT NULL,
        numero_cuota INT NOT NULL,
        fecha_vencimiento DATE NOT NULL,
        monto_capital DECIMAL(18,2) NOT NULL CHECK (monto_capital >= 0),
        monto_interes DECIMAL(18,2) NOT NULL CHECK (monto_interes >= 0),
        monto_cuota AS (monto_capital + monto_interes) PERSISTED,
        saldo_despues DECIMAL(18,2) NOT NULL,
        created_at DATETIME NOT NULL DEFAULT GETDATE(),
        CONSTRAINT fk_cuota_credito FOREIGN KEY (id_credito) REFERENCES tbl_creditos_prestamos(id_credito),
        CONSTRAINT uq_cuota_credito_numero UNIQUE (id_credito, numero_cuota)
    );
    PRINT 'Tabla tbl_credito_cuotas creada.';
END
ELSE
    PRINT 'tbl_credito_cuotas ya existia -- no se hizo nada.';
GO

-- ============================================================================
-- 3. tbl_aplicaciones_pago: agregar tipo CUOTA_CREDITO (reutiliza Fase A)
-- ============================================================================
IF NOT EXISTS (
    SELECT 1 FROM INFORMATION_SCHEMA.COLUMNS
    WHERE TABLE_NAME = 'tbl_aplicaciones_pago' AND COLUMN_NAME = 'id_cuota_credito'
)
BEGIN
    ALTER TABLE tbl_aplicaciones_pago ADD id_cuota_credito INT NULL;
    ALTER TABLE tbl_aplicaciones_pago ADD CONSTRAINT fk_aplic_cuota_credito
        FOREIGN KEY (id_cuota_credito) REFERENCES tbl_credito_cuotas(id_cuota);
    PRINT 'Columna id_cuota_credito agregada a tbl_aplicaciones_pago.';
END
ELSE
    PRINT 'tbl_aplicaciones_pago.id_cuota_credito ya existia -- no se hizo nada.';
GO

-- Las 2 CHECK constraints originales de Fase A solo contemplaban
-- VENTA/COMPRA. Se recrean (no se modifican "en el sitio" -- SQL Server no
-- permite ALTER de un CHECK, hay que DROP + ADD) para incluir CUOTA_CREDITO.
IF EXISTS (SELECT 1 FROM sys.check_constraints WHERE name = 'ck_aplic_tipo')
BEGIN
    ALTER TABLE tbl_aplicaciones_pago DROP CONSTRAINT ck_aplic_tipo;
END
IF NOT EXISTS (SELECT 1 FROM sys.check_constraints WHERE name = 'ck_aplic_tipo_v2')
BEGIN
    ALTER TABLE tbl_aplicaciones_pago ADD CONSTRAINT ck_aplic_tipo_v2
        CHECK (tipo_documento IN ('VENTA', 'COMPRA', 'CUOTA_CREDITO'));
    PRINT 'ck_aplic_tipo_v2 creada (agrega CUOTA_CREDITO).';
END
ELSE
    PRINT 'ck_aplic_tipo_v2 ya existia -- no se hizo nada.';
GO

IF EXISTS (SELECT 1 FROM sys.check_constraints WHERE name = 'ck_aplic_doc_exclusivo')
BEGIN
    ALTER TABLE tbl_aplicaciones_pago DROP CONSTRAINT ck_aplic_doc_exclusivo;
END
IF NOT EXISTS (SELECT 1 FROM sys.check_constraints WHERE name = 'ck_aplic_doc_exclusivo_v2')
BEGIN
    ALTER TABLE tbl_aplicaciones_pago ADD CONSTRAINT ck_aplic_doc_exclusivo_v2
        CHECK (
            (tipo_documento = 'VENTA' AND id_venta_devengada IS NOT NULL AND id_orden_compra IS NULL AND id_cuota_credito IS NULL) OR
            (tipo_documento = 'COMPRA' AND id_orden_compra IS NOT NULL AND id_venta_devengada IS NULL AND id_cuota_credito IS NULL) OR
            (tipo_documento = 'CUOTA_CREDITO' AND id_cuota_credito IS NOT NULL AND id_venta_devengada IS NULL AND id_orden_compra IS NULL)
        );
    PRINT 'ck_aplic_doc_exclusivo_v2 creada (agrega CUOTA_CREDITO).';
END
ELSE
    PRINT 'ck_aplic_doc_exclusivo_v2 ya existia -- no se hizo nada.';
GO

-- ============================================================================
-- 4. Vista: Cuotas de credito pendientes (analoga a vw_cuentas_por_pagar)
-- ============================================================================
CREATE OR ALTER VIEW vw_credito_cuotas_pendientes AS
SELECT
    cu.id_cuota,
    cu.id_credito,
    cr.descripcion AS descripcion_credito,
    cr.id_cuenta_gasto_financiero,
    cr.id_cuenta_pasivo,
    cr.id_centro_costo,
    cu.numero_cuota,
    cu.fecha_vencimiento,
    cu.monto_capital,
    cu.monto_interes,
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
