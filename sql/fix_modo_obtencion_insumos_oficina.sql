-- ============================================================================
-- Hallazgo #42: el item "Insumos de Oficina y Materiales" (id_item = 40)
-- quedo cargado con modo_obtencion = 'COMPRADO_REVENTA' por un error en el
-- archivo de ejemplo de carga masiva del Hallazgo #40 (se copio literalmente
-- el texto de ayuda de la plantilla, "COMPRADO_REVENTA (o FABRICADO /
-- SERVICIO / vacio)", como si fuera un valor real).
--
-- Efecto del error: sp_procesar_compra_externa, al ver modo_obtencion =
-- 'COMPRADO_REVENTA', trato cada una de las 12 compras de prueba (jun-nov
-- 2026) como si fueran mercaderia para reventa: en vez de debitar la cuenta
-- de Costo/Gasto mapeada (5111 = 5.1.01.001 "Costo de Ventas Insumos /
-- Bodega"), debito Inventario (1141, cuenta de ACTIVO) y genero una entrada
-- de kardex (tbl_movimientos_inventario). Por eso el libro contable real
-- (vw_estado_resultados, y con el Dashboard/Comparacion entre
-- Periodos/EBITDA que se alimentan de el) nunca mostro ese costo para
-- jun-oct 2026, aunque Fase C (Forecast Accuracy) si lo "veia", porque lee
-- directo de tbl_compras_detalle sin filtrar por la cuenta real del asiento.
--
-- Esta corrige: (1) el item hacia adelante, (2) los 12 asientos ya
-- generados (reclasifica Debe de 1141 a 5111), (3) limpia las 12 entradas
-- de kardex que nunca debieron existir para este item.
--
-- IMPORTANTE: antes de correr la Seccion 2, ejecuta la Seccion 0 (chequeos)
-- y confirma que los conteos coinciden con lo esperado (12 en todos).
-- ============================================================================
USE consultora_pymes_core;
GO

-- ----------------------------------------------------------------------
-- SECCION 0: Chequeos previos (solo lectura, correr primero y revisar)
-- ----------------------------------------------------------------------

-- 0a) Confirmar que el item es el esperado y que sigue en COMPRADO_REVENTA
SELECT id_item, nombre, modo_obtencion, id_cuenta_costo_gasto
FROM tbl_productos_servicios
WHERE id_item = 40;

-- 0b) Debe dar exactamente 12 filas (las 12 compras de prueba)
SELECT d.id_asiento, d.id_cuenta, d.debe, d.glosa_detalle, a.periodo_contable
FROM tbl_asientos_detalle d
INNER JOIN tbl_asientos_cabecera a ON a.id_asiento = d.id_asiento
WHERE d.id_cuenta = 1141
  AND d.glosa_detalle LIKE 'Ingreso a Inventario Compra C-2026-%'
ORDER BY d.glosa_detalle;

-- 0c) Debe dar exactamente 12 filas, todas tipo_movimiento = 'ENTRADA' y
--     sin ninguna 'SALIDA' para este item (si hay alguna SALIDA, DETENTE:
--     significa que en algun momento se "vendio" este item y la limpieza
--     de kardex de abajo no es segura sin revisar antes manualmente).
SELECT id_movimiento_inventario, tipo_movimiento, origen_documento, glosa,
       cantidad, costo_unitario_movimiento, saldo_cantidad, saldo_valor
FROM tbl_movimientos_inventario
WHERE id_item = 40
ORDER BY fecha_movimiento;

-- Si 0b y 0c no dan exactamente 12 filas cada una, o 0c muestra alguna
-- 'SALIDA', NO continues con la Seccion 2: avisa primero.


-- ----------------------------------------------------------------------
-- SECCION 1: Corregir el item hacia adelante (las proximas compras de
-- este item deben ir directo a Costo/Gasto, no a Inventario)
-- ----------------------------------------------------------------------
UPDATE tbl_productos_servicios
SET modo_obtencion = NULL
WHERE id_item = 40;
GO


-- ----------------------------------------------------------------------
-- SECCION 2: Corregir retroactivamente los 12 asientos ya generados
-- ----------------------------------------------------------------------
BEGIN TRANSACTION;

    UPDATE d
    SET d.id_cuenta = 5111
    FROM tbl_asientos_detalle d
    INNER JOIN tbl_asientos_cabecera a ON a.id_asiento = d.id_asiento
    WHERE d.id_cuenta = 1141
      AND d.glosa_detalle LIKE 'Ingreso a Inventario Compra C-2026-%';

    -- Verificacion: debe decir "(12 row(s) affected)" en el panel de
    -- Mensajes de SSMS. Si dice un numero distinto de 12, ROLLBACK y avisa.

COMMIT TRANSACTION;
GO


-- ----------------------------------------------------------------------
-- SECCION 3: Limpiar el kardex (estas 12 entradas nunca debieron existir,
-- ya que el item no es inventariable)
-- ----------------------------------------------------------------------
DELETE FROM tbl_movimientos_inventario
WHERE id_item = 40
  AND origen_documento = 'COMPRA'
  AND tipo_movimiento = 'ENTRADA';
GO

-- Verificacion: debe decir "(12 row(s) affected)".


-- ----------------------------------------------------------------------
-- SECCION 4: Verificacion final
-- ----------------------------------------------------------------------

-- 4a) Ahora deberian aparecer costos reales en jun-nov 2026 (antes no
--     aparecia ninguna fila para esos meses)
SELECT periodo_contable, SUM(monto_periodo) AS costo_gasto_real
FROM vw_estado_resultados
WHERE tipo_cuenta IN ('COSTO', 'GASTO')
GROUP BY periodo_contable
ORDER BY periodo_contable;

-- 4b) El total nuevo en la cuenta 5111 debe subir en exactamente $5.110.000
--     (suma de las 12 compras) respecto al balance anterior
SELECT cp.codigo_cuenta, cp.nombre_cuenta, SUM(d.debe) - SUM(d.haber) AS saldo
FROM tbl_asientos_detalle d
INNER JOIN cat_plan_cuentas cp ON cp.id_cuenta = d.id_cuenta
WHERE cp.id_cuenta = 5111
GROUP BY cp.codigo_cuenta, cp.nombre_cuenta;

-- 4c) El kardex del item 40 debe quedar completamente vacio
SELECT COUNT(*) AS movimientos_restantes
FROM tbl_movimientos_inventario
WHERE id_item = 40;
