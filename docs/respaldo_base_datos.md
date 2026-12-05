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

## Paso 2 — Crear la carpeta de respaldo

Crea la carpeta `C:\RespaldosSQL\consultora_pymes_core\` en el mismo computador (el `.bat` la crea sola si no existe, pero puedes crearla tú antes para confirmar permisos). Esto es un respaldo **local** (mismo equipo, disco distinto en la práctica si tienes más de un disco) — protege contra un error humano, una corrupción del archivo de datos, o un mal paso al correr un script. **No protege** contra robo/incendio/falla total del equipo — si más adelante quieres esa capa extra, la carpeta de respaldo se puede sincronizar con OneDrive/Google Drive sin cambiar nada de este script (solo apuntar `CARPETA_RESPALDO` a esa carpeta sincronizada).

## Paso 3 — Probar el respaldo manualmente primero

Antes de programarlo, corre el `.bat` una vez a mano (doble clic, o desde `cmd`) y confirma:
1. Que aparece un archivo `.bak` en `C:\RespaldosSQL\consultora_pymes_core\`.
2. Que el log (`log_respaldo_AAAAMMDD.txt`, misma carpeta) no muestra errores.

Si tu instancia/carpeta son distintas a las que confirmamos (`LAPTOP-GVU4J36R\SQLEXPRESS`, `C:\RespaldosSQL\consultora_pymes_core\`), ajusta esos 2 valores al principio del `.bat` (y la ruta `@carpeta_respaldo` dentro del `.sql`, deben coincidir).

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
RESTORE HEADERONLY FROM DISK = 'C:\RespaldosSQL\consultora_pymes_core\consultora_pymes_core_20261205_130000.bak';

-- 2. Restaurar (esto SOBRESCRIBE la base de datos actual -- usar con cuidado)
USE master;
ALTER DATABASE consultora_pymes_core SET SINGLE_USER WITH ROLLBACK IMMEDIATE;

RESTORE DATABASE consultora_pymes_core
FROM DISK = 'C:\RespaldosSQL\consultora_pymes_core\consultora_pymes_core_20261205_130000.bak'
WITH REPLACE;

ALTER DATABASE consultora_pymes_core SET MULTI_USER;
```

Reemplaza el nombre del archivo `.bak` por el respaldo que quieras restaurar.

## Resumen de lo que esta solución SÍ y NO cubre

- ✅ Respaldo completo diario automático, con verificación de integridad del archivo generado.
- ✅ Limpieza automática de respaldos de más de 30 días (no llena el disco).
- ✅ Instrucciones de restauración probadas.
- ❌ No cubre pérdida física del equipo (robo, incendio, falla de disco) — para eso, sincronizar la carpeta de respaldo con una nube (ver Paso 2).
- ❌ No cubre recuperación "al segundo exacto" (solo al momento del último respaldo diario) — aceptable en esta etapa; se puede mejorar con respaldos de log si el volumen de datos reales lo justifica más adelante.
