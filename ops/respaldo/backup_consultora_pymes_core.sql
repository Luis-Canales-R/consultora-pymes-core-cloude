-- ======================================================================
-- Respaldo completo (FULL) de la base de datos consultora_pymes_core.
--
-- CONTEXTO: SQL Server Express no incluye SQL Server Agent (el
-- programador de tareas nativo de SQL Server), así que este script NO se
-- programa desde adentro de SQL Server -- se ejecuta desde el
-- Programador de Tareas de Windows, vía sqlcmd, usando el archivo
-- backup_consultora_pymes_core.bat de esta misma carpeta. Ver
-- docs/respaldo_base_datos.md para las instrucciones completas de
-- instalación (carpeta de destino, creación de la tarea programada,
-- cómo restaurar).
--
-- Genera un archivo .bak con fecha y hora en el nombre (no sobrescribe
-- el respaldo anterior), así que la limpieza de respaldos antiguos la
-- hace el .bat (no este script).
-- ======================================================================
SET NOCOUNT ON;

-- (2026-12-08) Destino cambiado a la carpeta de OneDrive del usuario
-- (suscripción de 100 GB activa, confirmada) para que el respaldo quede
-- sincronizado en la nube automáticamente, sin pasos manuales extra.
DECLARE @carpeta_respaldo NVARCHAR(260) = N'C:\proyecto luis\OneDrive\RespaldosSQL\consultora_pymes_core\';
DECLARE @nombre_bd       NVARCHAR(128) = N'consultora_pymes_core';
DECLARE @sello_fecha     NVARCHAR(20)  = CONVERT(NVARCHAR(8), GETDATE(), 112)  -- YYYYMMDD
                                        + '_' + REPLACE(CONVERT(NVARCHAR(8), GETDATE(), 108), ':', ''); -- HHMMSS
DECLARE @ruta_archivo    NVARCHAR(400) = @carpeta_respaldo + @nombre_bd + '_' + @sello_fecha + '.bak';
DECLARE @sql             NVARCHAR(MAX);

PRINT 'Iniciando respaldo de ' + @nombre_bd + ' hacia: ' + @ruta_archivo;

-- Nota (2026-12-08): WITH COMPRESSION no está disponible en SQL Server
-- Express (es una función de las ediciones Standard/Enterprise); si se
-- incluye, el BACKUP DATABASE falla con el error 1844. Por eso NO se usa
-- aquí -- el respaldo simplemente pesa un poco más sin comprimir.
SET @sql = N'
BACKUP DATABASE ' + QUOTENAME(@nombre_bd) + N'
TO DISK = ''' + @ruta_archivo + N'''
WITH CHECKSUM, STATS = 10,
     NAME = ''' + @nombre_bd + N' - Respaldo completo'';';

EXEC sp_executesql @sql;

PRINT 'Respaldo completado: ' + @ruta_archivo;

-- Verificación: confirma que el archivo recién creado es un respaldo
-- válido y restaurable (sin restaurarlo de verdad -- solo valida
-- la integridad del archivo .bak).
RESTORE VERIFYONLY FROM DISK = @ruta_archivo;

PRINT 'Verificación de integridad del respaldo: OK.';
