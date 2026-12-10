-- =============================================================================
-- purga_datos_ejemplo.sql
-- Purga de datos de prueba/ejemplo cargados durante el desarrollo, dejando la
-- base de datos lista para el primer cliente real.
--
-- QUÉ BORRA: todos los datos TRANSACCIONALES y de CATÁLOGO CLIENTE-ESPECÍFICOS
-- (Terceros, Productos/Servicios, Centros de Costo, Ventas, Compras, Caja,
-- Asientos contables, Cuentas por Cobrar/Pagar, Compromisos Recurrentes,
-- Créditos, Flujo de Caja (ventas proyectadas manuales), kardex de inventario,
-- tablas de homologación map_clientes/map_productos/map_insumos, y las tablas
-- de staging/log de errores ETL si tienen filas).
--
-- QUÉ NO TOCA (esquema y configuración base, reutilizable para cualquier
-- cliente): cat_plan_cuentas (el plan de cuentas base de Chile y sus columnas
-- de clasificación como es_costo_variable/subclasificacion_resultado/
-- clasificacion_corriente — eso se AJUSTA en el proceso de homologación de
-- plan de cuentas, nunca se borra aquí), ni ningún catálogo de sistema
-- (cat_paises, cat_roles, cat_tipos_*, cat_unidades_medida,
-- cat_condiciones_pago, cat_categorias_item, cat_recursos_costeo_estandar —
-- este último es la estructura de recursos de costeo estándar, reutilizable).
-- Tampoco toca el esquema (tablas, vistas, SPs) en sí.
--
-- METODOLOGÍA (igual que toda corrección retroactiva de este proyecto):
--   Sección 0 → solo lectura, correr primero y revisar los conteos.
--   Sección 1 → los DELETE reales, envueltos en una transacción.
--   Sección 2 → reseed de IDENTITY para que el primer cliente real parta
--               de ids limpios (opcional pero recomendado).
--   Sección 3 → verificación final (todo en 0, catálogos de sistema intactos).
--
-- IMPORTANTE: este script es IRREVERSIBLE sobre los datos de prueba. Antes de
-- correrlo, confirmar que la instancia es efectivamente la de desarrollo/demo
-- y que existe un respaldo reciente (ver Instructivo Técnico, sección 5).
-- =============================================================================


-- =============================================================================
-- SECCIÓN 0 — Solo lectura. Correr primero y revisar los números antes de
-- seguir. Ningún UPDATE/DELETE en esta sección.
-- =============================================================================

SELECT 'tbl_aplicaciones_pago'        AS tabla, COUNT(*) AS filas FROM tbl_aplicaciones_pago
UNION ALL SELECT 'tbl_credito_cuotas',            COUNT(*) FROM tbl_credito_cuotas
UNION ALL SELECT 'tbl_creditos_prestamos',        COUNT(*) FROM tbl_creditos_prestamos
UNION ALL SELECT 'tbl_compromisos_generados',     COUNT(*) FROM tbl_compromisos_generados
UNION ALL SELECT 'tbl_compromisos_recurrentes',   COUNT(*) FROM tbl_compromisos_recurrentes
UNION ALL SELECT 'tbl_movimientos_inventario',    COUNT(*) FROM tbl_movimientos_inventario
UNION ALL SELECT 'tbl_asientos_detalle',          COUNT(*) FROM tbl_asientos_detalle
UNION ALL SELECT 'tbl_asientos_cabecera',         COUNT(*) FROM tbl_asientos_cabecera
UNION ALL SELECT 'tbl_ventas_detalle',            COUNT(*) FROM tbl_ventas_detalle
UNION ALL SELECT 'tbl_ventas_devengadas',         COUNT(*) FROM tbl_ventas_devengadas
UNION ALL SELECT 'tbl_compras_detalle',           COUNT(*) FROM tbl_compras_detalle
UNION ALL SELECT 'tbl_ordenes_compra',            COUNT(*) FROM tbl_ordenes_compra
UNION ALL SELECT 'tbl_movimientos_caja',          COUNT(*) FROM tbl_movimientos_caja
UNION ALL SELECT 'tbl_ventas_proyectadas_manual', COUNT(*) FROM tbl_ventas_proyectadas_manual
UNION ALL SELECT 'map_clientes',                  COUNT(*) FROM map_clientes
UNION ALL SELECT 'map_productos',                 COUNT(*) FROM map_productos
UNION ALL SELECT 'map_insumos',                    COUNT(*) FROM map_insumos
UNION ALL SELECT 'tbl_staging_carga',             COUNT(*) FROM tbl_staging_carga
UNION ALL SELECT 'tbl_log_errores_etl',           COUNT(*) FROM tbl_log_errores_etl
UNION ALL SELECT 'tbl_item_extension_producto',   COUNT(*) FROM tbl_item_extension_producto
UNION ALL SELECT 'tbl_item_extension_servicio',   COUNT(*) FROM tbl_item_extension_servicio
UNION ALL SELECT 'tbl_productos_servicios',       COUNT(*) FROM tbl_productos_servicios
UNION ALL SELECT 'tbl_terceros_extension_cliente', COUNT(*) FROM tbl_terceros_extension_cliente
UNION ALL SELECT 'tbl_terceros_extension_proveedor', COUNT(*) FROM tbl_terceros_extension_proveedor
UNION ALL SELECT 'rel_terceros_roles',            COUNT(*) FROM rel_terceros_roles
UNION ALL SELECT 'tbl_terceros',                  COUNT(*) FROM tbl_terceros
UNION ALL SELECT 'tbl_empleados_usuarios',        COUNT(*) FROM tbl_empleados_usuarios
UNION ALL SELECT 'tbl_centros_costo',             COUNT(*) FROM tbl_centros_costo
ORDER BY tabla;

-- Catálogos que el script NO debe tocar — confirmar que siguen con sus filas
-- base (no deberían cambiar antes/después de la purga):
SELECT 'cat_plan_cuentas (NO SE TOCA)' AS tabla, COUNT(*) AS filas FROM cat_plan_cuentas;


-- =============================================================================
-- SECCIÓN 1 — Borrado real, en orden de dependencias (hijos primero).
-- Revisar los conteos de la Sección 0 antes de descomentar y ejecutar.
-- =============================================================================

BEGIN TRANSACTION;

    -- Flujo de Caja / Cobros y Pagos / Créditos / Compromisos
    DELETE FROM tbl_aplicaciones_pago;
    DELETE FROM tbl_credito_cuotas;
    DELETE FROM tbl_creditos_prestamos;
    DELETE FROM tbl_compromisos_generados;
    DELETE FROM tbl_compromisos_recurrentes;
    DELETE FROM tbl_ventas_proyectadas_manual;

    -- Inventario / Kardex
    DELETE FROM tbl_movimientos_inventario;

    -- Motor contable (detalle antes que cabecera)
    DELETE FROM tbl_asientos_detalle;
    DELETE FROM tbl_asientos_cabecera;

    -- Transaccional granular
    DELETE FROM tbl_ventas_detalle;
    DELETE FROM tbl_ventas_devengadas;
    DELETE FROM tbl_compras_detalle;
    DELETE FROM tbl_ordenes_compra;
    DELETE FROM tbl_movimientos_caja;

    -- Homologación (Fase 2) y staging/log (Fase 3) — vacías o con residuos de
    -- pruebas antiguas en la mayoría de las instalaciones
    DELETE FROM map_clientes;
    DELETE FROM map_productos;
    DELETE FROM map_insumos;
    DELETE FROM tbl_staging_carga;
    DELETE FROM tbl_log_errores_etl;

    -- Catálogos cliente-específicos (dejar al final: tienen más dependencias
    -- entrantes de lo ya borrado arriba)
    DELETE FROM tbl_item_extension_producto;
    DELETE FROM tbl_item_extension_servicio;
    DELETE FROM tbl_productos_servicios;
    DELETE FROM tbl_terceros_extension_cliente;
    DELETE FROM tbl_terceros_extension_proveedor;
    DELETE FROM rel_terceros_roles;
    DELETE FROM tbl_terceros;
    DELETE FROM tbl_empleados_usuarios;
    DELETE FROM tbl_centros_costo;

    -- Verificación de cuadratura antes de comprometer: todo debe estar en 0,
    -- salvo lo que esta sección no tocó.
    IF EXISTS (
        SELECT 1 FROM tbl_asientos_detalle
        UNION ALL SELECT 1 FROM tbl_ventas_devengadas
        UNION ALL SELECT 1 FROM tbl_ordenes_compra
        UNION ALL SELECT 1 FROM tbl_movimientos_caja
        UNION ALL SELECT 1 FROM tbl_terceros
        UNION ALL SELECT 1 FROM tbl_productos_servicios
    )
    BEGIN
        ROLLBACK TRANSACTION;
        RAISERROR('Purga incompleta: quedaron filas en alguna tabla. ROLLBACK aplicado, nada se perdió.', 16, 1);
    END
    ELSE
    BEGIN
        COMMIT TRANSACTION;
        PRINT 'Purga aplicada y confirmada (COMMIT).';
    END


-- =============================================================================
-- SECCIÓN 2 — Reseed de IDENTITY (opcional, recomendado para que el primer
-- cliente real parta de ids limpios en 1). Ejecutar solo después del COMMIT
-- de la Sección 1.
-- =============================================================================

DBCC CHECKIDENT ('tbl_terceros', RESEED, 0);
DBCC CHECKIDENT ('tbl_productos_servicios', RESEED, 0);
DBCC CHECKIDENT ('tbl_centros_costo', RESEED, 0);
DBCC CHECKIDENT ('tbl_empleados_usuarios', RESEED, 0);
DBCC CHECKIDENT ('tbl_ventas_devengadas', RESEED, 0);
DBCC CHECKIDENT ('tbl_ordenes_compra', RESEED, 0);
DBCC CHECKIDENT ('tbl_movimientos_caja', RESEED, 0);
DBCC CHECKIDENT ('tbl_asientos_cabecera', RESEED, 0);
DBCC CHECKIDENT ('tbl_aplicaciones_pago', RESEED, 0);
DBCC CHECKIDENT ('tbl_compromisos_recurrentes', RESEED, 0);
DBCC CHECKIDENT ('tbl_creditos_prestamos', RESEED, 0);


-- =============================================================================
-- SECCIÓN 3 — Verificación final.
-- =============================================================================

SELECT 'tbl_terceros'            AS tabla, COUNT(*) AS filas_restantes FROM tbl_terceros
UNION ALL SELECT 'tbl_productos_servicios', COUNT(*) FROM tbl_productos_servicios
UNION ALL SELECT 'tbl_centros_costo',       COUNT(*) FROM tbl_centros_costo
UNION ALL SELECT 'tbl_ventas_devengadas',   COUNT(*) FROM tbl_ventas_devengadas
UNION ALL SELECT 'tbl_ordenes_compra',      COUNT(*) FROM tbl_ordenes_compra
UNION ALL SELECT 'tbl_movimientos_caja',    COUNT(*) FROM tbl_movimientos_caja
UNION ALL SELECT 'tbl_asientos_cabecera',   COUNT(*) FROM tbl_asientos_cabecera
UNION ALL SELECT 'tbl_creditos_prestamos',  COUNT(*) FROM tbl_creditos_prestamos
UNION ALL SELECT 'tbl_compromisos_recurrentes', COUNT(*) FROM tbl_compromisos_recurrentes;
-- Todas deben mostrar 0.

SELECT 'cat_plan_cuentas (debe seguir igual que en la Sección 0)' AS tabla, COUNT(*) AS filas FROM cat_plan_cuentas;
