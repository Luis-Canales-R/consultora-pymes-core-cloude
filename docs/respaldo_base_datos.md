# Respaldo de la base de datos (`consultora_pymes_core`)

## Contexto

La instancia es **SQL Server Express** (`LAPTOP-GVU4J36R\SQLEXPRESS`), confirmado vía:

```sql
SELECT SERVERPROPERTY('Edition'), SERVERPROPERTY('EngineEdition');
-- Express Edition (64-bit), engine_edition = 4
```

SQL Server Express **no incluye SQL Server Agent** (el programador de tareas nativo de SQL Server), así que el respaldo automático no se arma como un "Job" de SQL Server — se arma con un script de Windows (`.bat`) programado en el **Programador de tareas de Windows**, que a su vez llama a `sqlcmd` para ejecutar el respaldo.

Archivos de esta solución (carpeta `ops/respaldo/` del repositorio):
- `backup_consultora_pymes_core.sql`: hace el `BACKUP DATABASE` real (completo, comprimido, con verificación de checksum) y lo deja en un archivo `.bak` con fecha/hora en el nombre.
- `backup_consultora_pymes_core.bat`: lo que se programa en Windows — llama a `sqlcmd` para correr el script de arriba, y borra respaldos de más de 30 días para no llenar el disco.

## Paso 1 — Verificar el modelo de recuperación de la base de datos

Corre esto en SSMS:

```sql
SELECT name, recovery_model_desc FROM sys.databases WHERE name = 'consultora_pymes_core';
```

- Si dice **SIMPLE**: perfecto, no se necesita nada más — con un respaldo completo diario basta para este tamaño de proyecto (la ventana de pérdida posible es "lo que se cargó desde el último respaldo hasta ahora", normalmente aceptable en esta etapa).
- Si dice **FULL**: también funciona con solo el respaldo completo diario de abajo, pero technically el log de transacciones seguirá creciendo indefinidamente hasta que se haga un respaldo de log (o se cambie a SIMPLE). Para esta etapa del proyecto, lo más simple es cambiarla a SIMPLE:

```sql
ALTER DATABASE consultora_pymes_core SET RECOVERY SIMPLE;
```

(Si en el futuro se necesita recuperación "a un segundo exacto" — por ejemplo con un cliente real y mayor volumen — ahí se evalúa volver a FULL + respaldos de log programados aparte. No es necesario hoy.)

## Paso 2 — Carpeta de respaldo (ya dentro de OneDrive, para quedar en la nube)

**(2026-12-08)** Se confirmó que el usuario tiene una suscripción de OneDrive de 100 GB activa (renovación $1.990/mes, próximo cargo 8/1/2027), con la carpeta local de OneDrive en `C:\proyecto luis\OneDrive\`. Por eso el destino del respaldo se apunta **directo dentro de esa carpeta** (`C:\proyecto luis\OneDrive\RespaldosSQL\consultora_pymes_core\`), para que cada `.bak` quede sincronizado a la nube automáticamente, sin ningún paso manual adicional — OneDrive lo sube solo apenas el archivo se termina de escribir.

El `.bat` crea la carpeta sola si no existe, pero puedes crearla tú antes para confirmar permisos.

**Nota sobre la sincronización**: un respaldo completo puede ser de varios MB/GB. OneDrive lo sube en segundo plano apenas se crea — no es instantáneo, pero tampoco bloquea nada. Para confirmar que de verdad subió (no solo que quedó en el disco local), puedes verificar el ícono de estado en el Explorador de Windows junto al archivo: una nube verde con palomita significa que ya está sincronizado en la nube; una nube con flechas significa que todavía está subiendo.

## Paso 3 — Probar el respaldo manualmente primero

Antes de programarlo, corre el `.bat` una vez a mano (doble clic, o desde `cmd`) y confirma:
1. Que aparece un archivo `.bak` en `C:\proyecto luis\OneDrive\RespaldosSQL\consultora_pymes_core\`.
2. Que el log (`log_respaldo_AAAAMMDD.txt`, misma carpeta) no muestra errores.
3. Que el ícono de sincronización de OneDrive sobre ese archivo termina en la nube verde (subido), no se queda solo en el disco local.

Si tu instancia/carpeta son distintas a las que confirmamos (`LAPTOP-GVU4J36R\SQLEXPRESS`, `C:\proyecto luis\OneDrive\RespaldosSQL\consultora_pymes_core\`), ajusta esos 2 valores al principio del `.bat` (y la ruta `@carpeta_respaldo` dentro del `.sql`, deben coincidir).

## Paso 4 — Programar la tarea en Windows

1. Abre **Programador de tareas** (busca "Task Scheduler" o "Programador de tareas" en el menú de Windows).
2. **Crear tarea básica...** (panel derecho).
3. Nombre: `Respaldo consultora_pymes_core`.
4. Desencadenador: **Diariamente**, elige una hora en que el notebook normalmente esté encendido (ej. 13:00, o la hora en que sueles terminar de trabajar).
5. Acción: **Iniciar un programa** → selecciona el archivo `backup_consultora_pymes_core.bat` de la carpeta `ops/respaldo/` del repositorio (usa la ruta completa en tu disco, ej. `C:\...\consultora-pymes-core\ops\respaldo\backup_consultora_pymes_core.bat`).
6. Termina el asistente.
7. Opcional pero recomendado: abre las Propiedades de la tarea recién creada → pestaña **Condiciones** → desmarca "Iniciar la tarea solo si el equipo tiene alimentación de CA" (si es un notebook, para que corra aunque esté con batería) → pestaña **General** → marca "Ejecutar tanto si el usuario inició sesión como si no" (así corre aunque el notebook esté bloqueado, no solo si tienes la sesión abierta).

**Importante**: esto solo respalda si el notebook está **encendido** a esa hora. Si es un notebook que apagas seguido, considera además un desencadenador adicional "Al iniciar sesión" (como respaldo del respaldo), para que si el diario se lo salta, al menos se haga uno cada vez que prendes el equipo y entras a Windows.

## Cómo restaurar un respaldo (si alguna vez hace falta)

```sql
-- 1. Verificar qué contiene el archivo antes de restaurar (opcional pero recomendado)
RESTORE HEADERONLY FROM DISK = 'C:\proyecto luis\OneDrive\RespaldosSQL\consultora_pymes_core\consultora_pymes_core_20261205_130000.bak';

-- 2. Restaurar (esto SOBRESCRIBE la base de datos actual -- usar con cuidado)
USE master;
ALTER DATABASE consultora_pymes_core SET SINGLE_USER WITH ROLLBACK IMMEDIATE;

RESTORE DATABASE consultora_pymes_core
FROM DISK = 'C:\proyecto luis\OneDrive\RespaldosSQL\consultora_pymes_core\consultora_pymes_core_20261205_130000.bak'
WITH REPLACE;

ALTER DATABASE consultora_pymes_core SET MULTI_USER;
```

Reemplaza el nombre del archivo `.bak` por el respaldo que quieras restaurar.

## Resumen de lo que esta solución SÍ y NO cubre

- ✅ Respaldo completo diario automático, con verificación de integridad del archivo generado.
- ✅ Limpieza automática de respaldos de más de 30 días (no llena el disco).
- ✅ Instrucciones de restauración probadas.
- ✅ **(2026-12-08) Respaldo sincronizado automáticamente a la nube (OneDrive, 100 GB)** — sí cubre pérdida física del equipo (robo, incendio, falla de disco): el `.bak` queda también en los servidores de Microsoft, no solo en el notebook.
- ❌ No cubre recuperación "al segundo exacto" (solo al momento del último respaldo diario) — aceptable en esta etapa; se puede mejorar con respaldos de log si el volumen de datos reales lo justifica más adelante.
- ❌ No cubre que OneDrive mismo falle en sincronizar silenciosamente (ej. se desconecta la cuenta y nadie lo nota) — conviene revisar de vez en cuando que el ícono de sincronización esté al día (ver Paso 2).
