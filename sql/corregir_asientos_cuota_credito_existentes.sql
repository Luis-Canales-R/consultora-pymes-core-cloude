-- PRERREQUISITO: ejecutar en orden, ANTES de este script:
--   1. sql/fix_movimientos_caja_id_asiento.sql
--   2. sql/sp_corregir_asiento_pago_cuota_credito.sql
--
-- PROPÓSITO: corregir retroactivamente el/los asiento(s) ya generados por
-- pagos de cuota de crédito existentes (ej. el crédito de prueba de este
-- mismo ciclo de validación), que quedaron con el débito genérico
-- 2111/6215 en vez de las cuentas propias del crédito. Reutiliza el mismo
-- SP que se usará a futuro para cada pago nuevo, así que no hay lógica
-- duplicada.
--
-- Es seguro ejecutarlo más de una vez: el SP detecta solo si la línea
-- genérica (2111/6215) todavía está presente -- si ya fue corregido, lo
-- informa como "no corregido" sin tocar nada.

USE consultora_pymes_core;
GO

DECLARE @id_mov INT, @id_cuota INT, @monto DECIMAL(18,2);
DECLARE @ok BIT, @motivo VARCHAR(400);

DECLARE cur CURSOR LOCAL FAST_FORWARD FOR
    SELECT id_movimiento, id_cuota_credito, monto_aplicado
    FROM tbl_aplicaciones_pago
    WHERE tipo_documento = 'CUOTA_CREDITO' AND estado_activo = 1;

OPEN cur;
FETCH NEXT FROM cur INTO @id_mov, @id_cuota, @monto;

WHILE @@FETCH_STATUS = 0
BEGIN
    SET @ok = 0;
    SET @motivo = NULL;

    EXEC dbo.sp_corregir_asiento_pago_cuota_credito
        @id_movimiento = @id_mov,
        @id_cuota_credito = @id_cuota,
        @monto_aplicado = @monto,
        @corregido_out = @ok OUTPUT,
        @motivo_out = @motivo OUTPUT;

    IF @ok = 1
        PRINT 'Movimiento ' + CAST(@id_mov AS VARCHAR(20)) + ' / cuota ' + CAST(@id_cuota AS VARCHAR(20)) + ': CORREGIDO.';
    ELSE
        PRINT 'Movimiento ' + CAST(@id_mov AS VARCHAR(20)) + ' / cuota ' + CAST(@id_cuota AS VARCHAR(20)) + ': NO corregido -- ' + ISNULL(@motivo, '(sin motivo)');

    FETCH NEXT FROM cur INTO @id_mov, @id_cuota, @monto;
END

CLOSE cur;
DEALLOCATE cur;
GO

-- Verificación: Estado de Resultados de diciembre 2026 después de la
-- corrección -- deberían aparecer ahora las cuentas de Gasto Financiero,
-- Seguro y Comisión del crédito de prueba.
SELECT periodo_contable, tipo_cuenta, codigo_cuenta, nombre_cuenta, monto_periodo
FROM dbo.vw_estado_resultados
WHERE periodo_contable = '2026-12'
ORDER BY tipo_cuenta, codigo_cuenta;
GO
