-- ============================================================================
-- Agrega 2 cuentas nuevas al Plan de Cuentas, para poder cargar Créditos con
-- Seguro de Desgravamen y Comisión de administración (Fase B2, Hallazgo #32)
-- separados del interés -- hasta ahora el plan de cuentas de prueba solo
-- tenía "6.4.01.001 Intereses Bancarios y Comisiones" (mezclaba ambos
-- conceptos) y ninguna cuenta de Seguros.
--
-- Esto es SOLO una carga de datos al catálogo (no un cambio de esquema ni
-- de ningún motor): tipo_cuenta = GASTO hace que el motor de partida doble
-- las trate exactamente igual que cualquier otra cuenta de Gasto, sin tocar
-- código. Se clasifican con subclasificacion_resultado = 'FINANCIERO' (igual
-- que el interés, id_cuenta 6411) porque conceptualmente son cargos
-- asociados al financiamiento, no Gastos de Administración y Ventas (GAV) --
-- ver sql/agregar_subclasificacion_resultado.sql para el porqué el grupo 6.4
-- se clasifica cuenta por cuenta y no por prefijo de código.
-- ============================================================================

USE consultora_pymes_core;
GO

IF NOT EXISTS (SELECT 1 FROM cat_plan_cuentas WHERE codigo_cuenta = '6.4.01.003')
BEGIN
    DECLARE @id_comision INT;
    SELECT @id_comision = ISNULL(MAX(id_cuenta), 0) + 1 FROM cat_plan_cuentas;
    INSERT INTO cat_plan_cuentas
        (id_cuenta, codigo_cuenta, nombre_cuenta, nivel, id_cuenta_padre, naturaleza,
         tipo_cuenta, es_imputable, subclasificacion_resultado)
    VALUES
        (@id_comision, '6.4.01.003', 'Comisiones Bancarias sobre Créditos', 4, 640, 'DEUDORA',
         'GASTO', 1, 'FINANCIERO');
    PRINT 'Cuenta 6.4.01.003 Comisiones Bancarias sobre Créditos creada.';
END
ELSE
    PRINT 'Cuenta 6.4.01.003 ya existía -- no se hizo nada.';
GO

IF NOT EXISTS (SELECT 1 FROM cat_plan_cuentas WHERE codigo_cuenta = '6.4.01.004')
BEGIN
    DECLARE @id_seguro INT;
    SELECT @id_seguro = ISNULL(MAX(id_cuenta), 0) + 1 FROM cat_plan_cuentas;
    INSERT INTO cat_plan_cuentas
        (id_cuenta, codigo_cuenta, nombre_cuenta, nivel, id_cuenta_padre, naturaleza,
         tipo_cuenta, es_imputable, subclasificacion_resultado)
    VALUES
        (@id_seguro, '6.4.01.004', 'Seguros sobre Créditos (Desgravamen)', 4, 640, 'DEUDORA',
         'GASTO', 1, 'FINANCIERO');
    PRINT 'Cuenta 6.4.01.004 Seguros sobre Créditos (Desgravamen) creada.';
END
ELSE
    PRINT 'Cuenta 6.4.01.004 ya existía -- no se hizo nada.';
GO

-- Verificación
SELECT codigo_cuenta, nombre_cuenta, tipo_cuenta, subclasificacion_resultado
FROM cat_plan_cuentas
WHERE codigo_cuenta LIKE '6.4.01%'
ORDER BY codigo_cuenta;
GO
