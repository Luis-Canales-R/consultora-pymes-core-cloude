@echo off
REM ======================================================================
REM Ejecuta el respaldo de consultora_pymes_core via sqlcmd y limpia
REM respaldos de mas de 30 dias para no llenar el disco.
REM
REM Pensado para ser programado con el Programador de tareas de Windows
REM (SQL Server Express no tiene SQL Server Agent). Ver
REM docs/respaldo_base_datos.md para las instrucciones de instalacion.
REM
REM AJUSTAR si es necesario:
REM   - SERVIDOR: instancia de SQL Server (confirmada: LAPTOP-GVU4J36R\SQLEXPRESS)
REM   - CARPETA_RESPALDO: debe coincidir EXACTO con @carpeta_respaldo del .sql
REM     (2026-12-08: carpeta de OneDrive del usuario, suscripcion 100 GB activa,
REM     para que el respaldo quede sincronizado en la nube automaticamente)
REM   - DIAS_RETENCION: cuantos dias de respaldos se conservan
REM ======================================================================
setlocal

set SERVIDOR=LAPTOP-GVU4J36R\SQLEXPRESS
set CARPETA_RESPALDO=C:\proyecto luis\OneDrive\RespaldosSQL\consultora_pymes_core
set DIAS_RETENCION=30
set CARPETA_SCRIPT=%~dp0
set ARCHIVO_LOG=%CARPETA_RESPALDO%\log_respaldo_%date:~-4,4%%date:~-7,2%%date:~-10,2%.txt

if not exist "%CARPETA_RESPALDO%" mkdir "%CARPETA_RESPALDO%"

echo [%date% %time%] Iniciando respaldo... > "%ARCHIVO_LOG%"

REM -C = confiar en el certificado del servidor (autofirmado). Necesario
REM desde que sqlcmd usa el driver ODBC 18, que por defecto exige cifrado
REM con un certificado validado por una entidad de confianza -- SQL Server
REM Express usa un certificado autofirmado, asi que sin -C la conexion
REM falla con "SSL Provider: La cadena de certificacion fue emitida por una
REM entidad en la que no se confia."
REM -b = si un comando SQL falla, sqlcmd termina con codigo de salida
REM distinto de cero. Sin esto, un BACKUP DATABASE fallido no se detecta
REM aqui abajo (el .bat seguia e imprimia "Respaldo OK" igual).
sqlcmd -S "%SERVIDOR%" -E -C -b -i "%CARPETA_SCRIPT%backup_consultora_pymes_core.sql" >> "%ARCHIVO_LOG%" 2>&1

if %ERRORLEVEL% NEQ 0 (
    echo [%date% %time%] ERROR: el respaldo fallo. Ver log arriba. >> "%ARCHIVO_LOG%"
    exit /b 1
)

echo [%date% %time%] Respaldo OK. Limpiando respaldos de mas de %DIAS_RETENCION% dias... >> "%ARCHIVO_LOG%"

REM forfiles viene incluido en Windows -- borra .bak mas antiguos que DIAS_RETENCION
forfiles /p "%CARPETA_RESPALDO%" /m *.bak /d -%DIAS_RETENCION% /c "cmd /c del @path" 2>nul

echo [%date% %time%] Proceso de respaldo finalizado. >> "%ARCHIVO_LOG%"

endlocal
