-- PRERREQUISITO: sql/fix_movimientos_caja_id_asiento.sql debe estar
-- ejecutado (agrega tbl_movimientos_caja.id_asiento). Este archivo es un
-- ALTER seguro: solo crea/reemplaza este stored procedure.

USE consultora_pymes_core;
GO

SET ANSI_NULLS ON
GO
SET QUOTED_IDENTIFIER ON
GO

-- ======================================================================
-- STORED PROCEDURE: sp_corregir_asiento_pago_cuota_credito
--
-- CONTEXTO (Hallazgo #36 del plan): sp_procesar_movimiento_caja_externo
-- no tiene ninguna noción de CUOTA_CREDITO -- al registrar el Egreso de
-- Caja que paga una cuota, su lógica genérica debita Proveedores (2111,
-- si hay tercero) o Gasto genérico (6215, si no). Como un crédito nunca
-- genera asiento al crearse (para no distorsionar el Estado de
-- Resultados con la sola existencia de la deuda -- ver Hallazgo #30),
-- ese débito a 2111/6215 queda incorrecto: no hay un haber previo que lo
-- compense, y las cuentas propias del crédito (Pasivo por el capital,
-- Gasto Financiero por el interés, y Seguro/Comisión si aplican) nunca
-- reciben movimiento. El resultado: el Estado de Resultados no refleja
-- el gasto financiero real de la cuota pagada.
--
-- Este SP se llama DESPUÉS de registrar la aplicación de pago en
-- tbl_aplicaciones_pago (tipo_documento = 'CUOTA_CREDITO'). Ubica el
-- asiento generado por el movimiento de Caja asociado y, si reconcilia
-- exactamente con el monto de la cuota, reemplaza la línea genérica por
-- las líneas correctas -- reutilizando el mismo id_asiento (misma
-- cabecera, mismo folio), no uno nuevo.
--
-- Casos en que NO corrige nada (y devuelve el motivo en @motivo_out, sin
-- tocar el asiento) -- preferible dejarlo para revisión manual a
-- corromper un asiento que no se entiende del todo:
--   - El movimiento no tiene id_asiento enlazado (dato viejo sin
--     backfill, o algo falló al registrarlo).
--   - El pago aplicado no es el monto completo del movimiento (pago
--     parcial de la cuota, o el movimiento se repartió entre varios
--     documentos) -- la proporción exacta a corregir no es inferible
--     con seguridad en ese caso.
--   - El asiento ya no tiene la línea genérica 2111/6215 esperada
--     (podría ya haber sido corregido antes).
--   - La suma capital+interés+seguro+comisión de la cuota no coincide
--     con el monto de esa línea (algo no cuadra -- mejor no adivinar).
-- ======================================================================
CREATE OR ALTER PROCEDURE sp_corregir_asiento_pago_cuota_credito
    @id_movimiento    INT,
    @id_cuota_credito INT,
    @monto_aplicado   DECIMAL(18,2),
    @corregido_out    BIT OUTPUT,
    @motivo_out       VARCHAR(400) = NULL OUTPUT
AS
BEGIN
    SET NOCOUNT ON;
    SET @corregido_out = 0;
    SET @motivo_out = NULL;

    BEGIN TRY
        DECLARE @id_asiento INT;
        DECLARE @monto_absoluto DECIMAL(18,2);

        SELECT @id_asiento = id_asiento, @monto_absoluto = monto_absoluto
        FROM tbl_movimientos_caja
        WHERE id_movimiento = @id_movimiento;

        IF @id_asiento IS NULL
        BEGIN
            SET @motivo_out = 'El movimiento de Caja ' + CAST(@id_movimiento AS VARCHAR(20))
                + ' no tiene un asiento contable enlazado -- revisar manualmente.';
            RETURN;
        END

        IF ABS(@monto_aplicado - @monto_absoluto) > 1.00
        BEGIN
            SET @motivo_out = 'El pago aplicado (' + CAST(@monto_aplicado AS VARCHAR(20))
                + ') no coincide con el monto total del movimiento de Caja ('
                + CAST(@monto_absoluto AS VARCHAR(20))
                + ') -- posible pago parcial o movimiento compartido entre varios documentos. '
                + 'Revisar manualmente el asiento ' + CAST(@id_asiento AS VARCHAR(20)) + '.';
            RETURN;
        END

        DECLARE @monto_capital DECIMAL(18,2), @monto_interes DECIMAL(18,2),
                @monto_seguro DECIMAL(18,2), @monto_comision DECIMAL(18,2),
                @numero_cuota INT, @id_credito INT;

        SELECT @monto_capital = monto_capital, @monto_interes = monto_interes,
               @monto_seguro = monto_seguro, @monto_comision = monto_comision,
               @numero_cuota = numero_cuota, @id_credito = id_credito
        FROM tbl_credito_cuotas
        WHERE id_cuota = @id_cuota_credito;

        IF @id_credito IS NULL
        BEGIN
            SET @motivo_out = 'No se encontró la cuota de crédito ' + CAST(@id_cuota_credito AS VARCHAR(20)) + '.';
            RETURN;
        END

        DECLARE @id_cuenta_pasivo INT, @id_cuenta_gasto_financiero INT,
                @id_cuenta_seguro INT, @id_cuenta_comision INT,
                @id_centro_costo INT, @descripcion_credito VARCHAR(150);

        SELECT @id_cuenta_pasivo = id_cuenta_pasivo, @id_cuenta_gasto_financiero = id_cuenta_gasto_financiero,
               @id_cuenta_seguro = id_cuenta_seguro, @id_cuenta_comision = id_cuenta_comision,
               @id_centro_costo = id_centro_costo, @descripcion_credito = descripcion
        FROM tbl_creditos_prestamos
        WHERE id_credito = @id_credito;

        -- Ubicar la línea Debe "genérica" (2111 Proveedores o 6215 Gasto
        -- genérico) que generó sp_procesar_movimiento_caja_externo.
        DECLARE @id_detalle_incorrecto INT, @debe_incorrecto DECIMAL(18,2);

        SELECT TOP 1 @id_detalle_incorrecto = id_asiento_detalle, @debe_incorrecto = debe
        FROM tbl_asientos_detalle
        WHERE id_asiento = @id_asiento AND id_cuenta IN (2111, 6215) AND debe > 0;

        IF @id_detalle_incorrecto IS NULL
        BEGIN
            SET @motivo_out = 'El asiento ' + CAST(@id_asiento AS VARCHAR(20))
                + ' ya no tiene la línea genérica esperada (2111/6215) -- posiblemente ya fue corregido. '
                + 'Revisar manualmente.';
            RETURN;
        END

        DECLARE @suma_nueva DECIMAL(18,2) = @monto_capital + @monto_interes
            + ISNULL(@monto_seguro, 0) + ISNULL(@monto_comision, 0);

        IF ABS(@suma_nueva - @debe_incorrecto) > 1.00
        BEGIN
            SET @motivo_out = 'La suma capital+interés+seguro+comisión de la cuota ('
                + CAST(@suma_nueva AS VARCHAR(20)) + ') no coincide con el monto de la línea del asiento ('
                + CAST(@debe_incorrecto AS VARCHAR(20)) + ') -- revisar manualmente el asiento '
                + CAST(@id_asiento AS VARCHAR(20)) + '.';
            RETURN;
        END

        IF ISNULL(@monto_seguro, 0) > 0 AND @id_cuenta_seguro IS NULL
        BEGIN
            SET @motivo_out = 'La cuota tiene monto_seguro > 0 pero el crédito no tiene cuenta de seguro configurada -- revisar manualmente.';
            RETURN;
        END

        IF ISNULL(@monto_comision, 0) > 0 AND @id_cuenta_comision IS NULL
        BEGIN
            SET @motivo_out = 'La cuota tiene monto_comision > 0 pero el crédito no tiene cuenta de comisión configurada -- revisar manualmente.';
            RETURN;
        END

        BEGIN TRANSACTION;

            DELETE FROM tbl_asientos_detalle WHERE id_asiento_detalle = @id_detalle_incorrecto;

            DECLARE @base_id INT = ISNULL((SELECT MAX(id_asiento_detalle) FROM tbl_asientos_detalle), 0);
            DECLARE @n INT = 0;

            SET @n = @n + 1;
            INSERT INTO tbl_asientos_detalle (id_asiento_detalle, id_asiento, id_cuenta, debe, haber, id_centro_costo, glosa_detalle)
            VALUES (@base_id + @n, @id_asiento, @id_cuenta_pasivo, @monto_capital, 0.00, @id_centro_costo,
                    'Amortización capital cuota ' + CAST(@numero_cuota AS VARCHAR(10)) + ' - ' + @descripcion_credito);

            IF @monto_interes > 0
            BEGIN
                SET @n = @n + 1;
                INSERT INTO tbl_asientos_detalle (id_asiento_detalle, id_asiento, id_cuenta, debe, haber, id_centro_costo, glosa_detalle)
                VALUES (@base_id + @n, @id_asiento, @id_cuenta_gasto_financiero, @monto_interes, 0.00, @id_centro_costo,
                        'Interés cuota ' + CAST(@numero_cuota AS VARCHAR(10)) + ' - ' + @descripcion_credito);
            END

            IF ISNULL(@monto_seguro, 0) > 0
            BEGIN
                SET @n = @n + 1;
                INSERT INTO tbl_asientos_detalle (id_asiento_detalle, id_asiento, id_cuenta, debe, haber, id_centro_costo, glosa_detalle)
                VALUES (@base_id + @n, @id_asiento, @id_cuenta_seguro, @monto_seguro, 0.00, @id_centro_costo,
                        'Seguro cuota ' + CAST(@numero_cuota AS VARCHAR(10)) + ' - ' + @descripcion_credito);
            END

            IF ISNULL(@monto_comision, 0) > 0
            BEGIN
                SET @n = @n + 1;
                INSERT INTO tbl_asientos_detalle (id_asiento_detalle, id_asiento, id_cuenta, debe, haber, id_centro_costo, glosa_detalle)
                VALUES (@base_id + @n, @id_asiento, @id_cuenta_comision, @monto_comision, 0.00, @id_centro_costo,
                        'Comisión cuota ' + CAST(@numero_cuota AS VARCHAR(10)) + ' - ' + @descripcion_credito);
            END

        COMMIT TRANSACTION;

        SET @corregido_out = 1;
        PRINT 'Asiento ' + CAST(@id_asiento AS VARCHAR(20)) + ' corregido: línea genérica reemplazada por '
            + CAST(@n AS VARCHAR(10)) + ' línea(s) propia(s) del crédito.';

    END TRY
    BEGIN CATCH
        IF XACT_STATE() <> 0 ROLLBACK TRANSACTION;
        THROW;
    END CATCH
END
GO
