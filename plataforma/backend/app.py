"""
app.py — Plataforma de Control de Gestión (MVP)

API REST + archivos estáticos del frontend. Arranca con:

    cd plataforma/backend
    python3 app.py

Sirve en http://localhost:5000  (dashboard + captura de Ventas, Compras y
Caja). Usa SQLite localmente (ver db.py); ver ese archivo para el modo
producción contra SQL Server.
"""

import calendar
import os
import sqlite3
from datetime import date, timedelta
from uuid import uuid4

from flask import Flask, jsonify, request, send_file, send_from_directory

import db
import excel_export
import carga_masiva

FRONTEND_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "frontend")

app = Flask(__name__, static_folder=None)

IVA_RATE = 0.19


# ---------------------------------------------------------------------------
# Archivos estáticos (frontend)
# ---------------------------------------------------------------------------

@app.route("/")
def index():
    return send_from_directory(FRONTEND_DIR, "index.html")


@app.route("/<path:filename>")
def static_files(filename):
    return send_from_directory(FRONTEND_DIR, filename)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def rows_to_dicts(rows):
    return [dict(r) for r in rows]


def error(msg, code=400):
    return jsonify({"error": msg}), code


def require_fields(payload, fields):
    missing = [f for f in fields if payload.get(f) in (None, "")]
    if missing:
        return f"Campos requeridos faltantes: {', '.join(missing)}"
    return None


def _desactivar_masivo(tabla, col_id, col_estado):
    """Endpoint genérico de desactivación masiva (soft-delete, igual que la
    desactivación individual -- nunca DELETE físico, ver Hallazgo #13 del
    plan): recibe {"ids": [...]} y marca esos registros como inactivos en
    UNA sola transacción (si algo falla, no se desactiva ninguno)."""
    payload = request.get_json(force=True) or {}
    ids = payload.get("ids") or []
    if not ids:
        return error("Debes indicar al menos un id para desactivar")
    conn = db.get_conn()
    try:
        placeholders = ",".join(["?"] * len(ids))
        conn.execute(f"UPDATE {tabla} SET {col_estado} = 0 WHERE {col_id} IN ({placeholders})", tuple(ids))
        conn.commit()
    except Exception as exc:
        conn.rollback()
        conn.close()
        return error(f"No se pudo desactivar la selección: {exc}")
    conn.close()
    return jsonify({"ok": True, "desactivados": len(ids)})


# ---------------------------------------------------------------------------
# Catálogos: terceros, productos/servicios, centros de costo
# ---------------------------------------------------------------------------

ROL_CLIENTE = 1
ROL_PROVEEDOR = 2


def _obtener_terceros():
    """Factorizado para que lo use tanto el endpoint JSON (listar_terceros)
    como el de exportación a Excel, sin duplicar la consulta."""
    conn = db.get_conn()
    if db.DB_ENGINE == "mssql":
        rows = db.fetch_dicts(
            conn,
            """SELECT t.id_tercero, t.codigo_tercero, t.razon_social, t.rut_dni,
                      t.contacto_email, t.estado_activo,
                      CASE WHEN EXISTS (SELECT 1 FROM rel_terceros_roles r
                                        WHERE r.id_tercero = t.id_tercero AND r.id_rol = ?)
                           THEN 1 ELSE 0 END AS es_cliente,
                      CASE WHEN EXISTS (SELECT 1 FROM rel_terceros_roles r
                                        WHERE r.id_tercero = t.id_tercero AND r.id_rol = ?)
                           THEN 1 ELSE 0 END AS es_proveedor
               FROM tbl_terceros t
               WHERE t.estado_activo = 1
               ORDER BY t.razon_social""",
            (ROL_CLIENTE, ROL_PROVEEDOR),
        )
    else:
        rows = rows_to_dicts(conn.execute(
            "SELECT * FROM tbl_terceros WHERE estado_activo = 1 ORDER BY razon_social"
        ).fetchall())
    conn.close()
    return rows


@app.route("/api/terceros", methods=["GET"])
def listar_terceros():
    return jsonify(_obtener_terceros())


@app.route("/api/terceros/export", methods=["GET"])
def exportar_terceros():
    filas = []
    for r in _obtener_terceros():
        fila = dict(r)
        fila["es_cliente"] = "Sí" if fila.get("es_cliente") else "No"
        fila["es_proveedor"] = "Sí" if fila.get("es_proveedor") else "No"
        filas.append(fila)

    columnas = [
        ("Código", "codigo_tercero", None),
        ("Razón Social", "razon_social", None),
        ("RUT/DNI", "rut_dni", None),
        ("Email", "contacto_email", None),
        ("Cliente", "es_cliente", None),
        ("Proveedor", "es_proveedor", None),
    ]
    wb = excel_export.libro_nuevo()
    excel_export.agregar_hoja_tabla(wb, "Terceros", columnas, filas)
    return send_file(
        excel_export.a_bytes(wb),
        as_attachment=True,
        download_name=excel_export.nombre_archivo("terceros"),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


def _registrar_tercero(conn, datos):
    """Inserta un tercero (+ sus roles + homologación en map_clientes en
    mssql). NO hace commit ni maneja errores: eso lo decide el llamador,
    porque el alta individual (crear_tercero) y la carga masiva
    (carga_masiva.procesar_carga) necesitan controlar el commit/rollback de
    forma distinta (una fila sola vs. muchas filas independientes).
    Extraído de crear_tercero para que ambos caminos no puedan divergir en
    cómo se crea un tercero (ver Hallazgo #5 del plan: todo importador de
    Terceros debe generar también las homologaciones, no solo el registro).
    Devuelve el id del tercero creado."""
    if db.DB_ENGINE == "mssql":
        new_id = db.next_id(conn, "tbl_terceros", "id_tercero")
        codigo_tercero = datos.get("codigo_tercero") or f"T-{new_id:04d}"
        conn.execute(
            """INSERT INTO tbl_terceros
               (id_tercero, codigo_tercero, id_tipo_persona, razon_social, rut_dni, id_pais, contacto_email)
               VALUES (?, ?, 1, ?, ?, 1, ?)""",
            (new_id, codigo_tercero, datos["razon_social"],
             datos["rut_dni"], datos.get("contacto_email")),
        )
        if datos.get("es_cliente"):
            conn.execute(
                "INSERT INTO rel_terceros_roles (id_tercero, id_rol) VALUES (?, ?)",
                (new_id, ROL_CLIENTE),
            )
        if datos.get("es_proveedor"):
            conn.execute(
                "INSERT INTO rel_terceros_roles (id_tercero, id_rol) VALUES (?, ?)",
                (new_id, ROL_PROVEEDOR),
            )
        if datos.get("es_cliente") or datos.get("es_proveedor"):
            # Homologación 1:1 (nombre real -> sí mismo), UNA sola vez
            # por tercero (nombre_informal_excel es UNIQUE en map_clientes),
            # para que sp_procesar_venta_externa y sp_procesar_compra_externa
            # puedan resolverlo directo sea cliente, proveedor, o ambos.
            conn.execute(
                "INSERT INTO map_clientes (nombre_informal_excel, id_tercero_oficial) VALUES (?, ?)",
                (datos["razon_social"], new_id),
            )
        return new_id

    codigo_tercero = datos.get("codigo_tercero")
    cur = conn.execute(
        """INSERT INTO tbl_terceros
           (codigo_tercero, razon_social, rut_dni, es_cliente, es_proveedor, contacto_email)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (
            codigo_tercero or f"__pending_{uuid4().hex}",
            datos["razon_social"],
            datos["rut_dni"],
            1 if datos.get("es_cliente") else 0,
            1 if datos.get("es_proveedor") else 0,
            datos.get("contacto_email"),
        ),
    )
    new_id = cur.lastrowid
    if not codigo_tercero:
        conn.execute(
            "UPDATE tbl_terceros SET codigo_tercero = ? WHERE id_tercero = ?",
            (f"T-{new_id:04d}", new_id),
        )
    return new_id


@app.route("/api/terceros", methods=["POST"])
def crear_tercero():
    payload = request.get_json(force=True)
    # codigo_tercero es opcional: si no se informa, se genera automático
    # (T-0001, T-0002, ...) para no depender de que cada persona invente
    # un código único a mano.
    missing = require_fields(payload, ["razon_social", "rut_dni"])
    if missing:
        return error(missing)
    conn = db.get_conn()
    try:
        new_id = _registrar_tercero(conn, payload)
        conn.commit()
    except Exception as exc:  # pyodbc.Error / sqlite3.IntegrityError
        conn.rollback()
        conn.close()
        return error(f"No se pudo crear el tercero: {exc}")
    conn.close()
    return jsonify({"id_tercero": new_id}), 201


_COLUMNAS_PLANTILLA_TERCEROS = [
    ("Código", "codigo_tercero", None),
    ("Razón Social", "razon_social", None),
    ("RUT/DNI", "rut_dni", None),
    ("Email", "contacto_email", None),
    ("Cliente", "es_cliente", None),
    ("Proveedor", "es_proveedor", None),
]
_EJEMPLO_TERCEROS = {
    "codigo_tercero": "(dejar vacío para autogenerar)",
    "razon_social": "BORRAR ESTA FILA - EJEMPLO",
    "rut_dni": "11.111.111-1",
    "contacto_email": "contacto@ejemplo.cl",
    "es_cliente": "No",
    "es_proveedor": "Sí",
}


_INSTRUCTIVO_TERCEROS = {
    "titulo": "Instructivo de carga masiva — Terceros (clientes / proveedores)",
    "secciones": [
        ("Antes de empezar", [
            "Esta plantilla es solo para CREAR terceros nuevos. No sirve para actualizar uno "
            "ya cargado: si subes de nuevo un RUT/DNI o un Código que ya existe, la carga "
            "completa se rechaza (ver más abajo). Para corregir un dato ya cargado, usa el "
            "botón \"Editar\" en la tabla de Terceros.",
            "Borra la fila de ejemplo (\"BORRAR ESTA FILA - EJEMPLO\") antes de cargar, o "
            "agrega tus filas debajo de ella y bórrala al final.",
            "La carga es TODO O NADA: si una sola fila del archivo tiene un error, NO se "
            "carga ninguna. El reporte te muestra todas las filas con error de una sola vez, "
            "para que corrijas el archivo completo y vuelvas a intentar.",
        ]),
        ("Requisitos por columna", [
            "Código: opcional. Si lo dejas vacío, se genera automático (T-0001, T-0002, ...). "
            "Si lo informas, debe ser único (no puede repetirse con otro tercero ya cargado "
            "ni con otra fila de este mismo archivo).",
            "Razón Social: obligatorio.",
            "RUT/DNI: obligatorio, y debe ser único (no puede repetirse con otro tercero ya "
            "cargado ni con otra fila de este mismo archivo).",
            "Email: opcional.",
            "Cliente / Proveedor: \"Sí\" o \"No\" (vacío se interpreta como \"No\"). Un tercero "
            "puede ser ambos a la vez.",
        ]),
        ("Si marcas Cliente o Proveedor", [
            "La Razón Social de un tercero marcado como Cliente o Proveedor también debe ser "
            "única entre los terceros que operan en Ventas/Compras (es el nombre con el que el "
            "sistema lo reconoce al registrar una venta o compra). Si ya existe un cliente o "
            "proveedor con esa misma Razón Social, esa fila se rechaza.",
        ]),
    ],
}


@app.route("/api/terceros/plantilla-carga", methods=["GET"])
def plantilla_terceros():
    contenido = carga_masiva.generar_plantilla(
        "Terceros", _COLUMNAS_PLANTILLA_TERCEROS, _EJEMPLO_TERCEROS, _INSTRUCTIVO_TERCEROS
    )
    return send_file(
        contenido, as_attachment=True,
        download_name="plantilla_terceros.xlsx",
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


def _validar_fila_tercero(conn, datos, vistos):
    """Validaciones de negocio para una fila de la carga masiva de
    Terceros, llamadas ANTES de cargar nada (ver carga_masiva.procesar_carga,
    modelo "todo o nada"). `vistos` detecta duplicados DENTRO del mismo
    archivo; las consultas detectan duplicados contra lo YA cargado en la
    base (sin filtrar por estado_activo: el UNIQUE de la base tampoco
    distingue activo/inactivo, así que un tercero desactivado igual bloquea
    reusar su RUT/Código)."""
    rut = datos["rut_dni"]
    ruts_vistos = vistos.setdefault("ruts", set())
    if rut in ruts_vistos:
        return f"El RUT/DNI '{rut}' está repetido en más de una fila de este archivo"
    ruts_vistos.add(rut)
    if db.fetch_one_dict(conn, "SELECT 1 FROM tbl_terceros WHERE rut_dni = ?", (rut,)):
        return f"Ya existe un tercero cargado con el RUT/DNI '{rut}'"

    codigo = datos.get("codigo_tercero")
    if codigo:
        codigos_vistos = vistos.setdefault("codigos", set())
        if codigo in codigos_vistos:
            return f"El Código '{codigo}' está repetido en más de una fila de este archivo"
        codigos_vistos.add(codigo)
        if db.fetch_one_dict(conn, "SELECT 1 FROM tbl_terceros WHERE codigo_tercero = ?", (codigo,)):
            return f"Ya existe un tercero cargado con el Código '{codigo}'"

    if db.DB_ENGINE == "mssql" and (datos.get("es_cliente") or datos.get("es_proveedor")):
        nombre = datos["razon_social"]
        nombres_vistos = vistos.setdefault("razones_sociales_cli_prov", set())
        if nombre in nombres_vistos:
            return (
                f"La Razón Social '{nombre}' está repetida en más de una fila marcada como "
                f"Cliente/Proveedor (cada cliente/proveedor necesita un nombre único)"
            )
        nombres_vistos.add(nombre)
        if db.fetch_one_dict(conn, "SELECT 1 FROM map_clientes WHERE nombre_informal_excel = ?", (nombre,)):
            return f"Ya existe un cliente/proveedor cargado con la Razón Social '{nombre}'"
    return None


@app.route("/api/terceros/carga-masiva", methods=["POST"])
def carga_masiva_terceros():
    archivo = request.files.get("archivo")
    if not archivo:
        return error("Debes adjuntar un archivo .xlsx")

    def fila_a_datos(valores):
        return {
            "codigo_tercero": carga_masiva.valor_texto(valores, "Código"),
            "razon_social": carga_masiva.valor_texto(valores, "Razón Social"),
            "rut_dni": carga_masiva.valor_texto(valores, "RUT/DNI"),
            "contacto_email": carga_masiva.valor_texto(valores, "Email"),
            "es_cliente": carga_masiva.valor_bool(valores, "Cliente"),
            "es_proveedor": carga_masiva.valor_bool(valores, "Proveedor"),
        }

    conn = db.get_conn()
    try:
        reporte = carga_masiva.procesar_carga(
            archivo, _COLUMNAS_PLANTILLA_TERCEROS, ["razon_social", "rut_dni"],
            fila_a_datos, _registrar_tercero, conn, validar_fn=_validar_fila_tercero,
        )
    finally:
        conn.close()
    return jsonify(reporte)


@app.route("/api/terceros/desactivar-masivo", methods=["POST"])
def desactivar_terceros_masivo():
    return _desactivar_masivo("tbl_terceros", "id_tercero", "estado_activo")


def _homologar_nombre(conn, tabla_map, col_nombre, col_id_oficial, id_oficial, nombre_nuevo, activar_si_falta):
    """Mantiene sincronizada la homologación 1:1 (map_clientes / map_productos)
    cuando se edita el nombre de un tercero/producto -- ver Hallazgo del
    plan: sp_procesar_venta_externa / sp_procesar_compra_externa resuelven
    al tercero/producto buscando por el NOMBRE vigente en tbl_terceros /
    tbl_productos_servicios contra esa tabla de homologación, así que un
    rename sin sincronizar esto dejaría la venta/compra futura sin poder
    encontrar al tercero/producto ("no se encuentra homologado").
    activar_si_falta: si no existe fila de homologación para este id y
    corresponde que exista (ej. ahora es_cliente/es_proveedor), la crea."""
    fila = db.fetch_one_dict(
        conn, f"SELECT 1 FROM {tabla_map} WHERE {col_id_oficial} = ?", (id_oficial,)
    )
    if fila:
        conn.execute(
            f"UPDATE {tabla_map} SET {col_nombre} = ? WHERE {col_id_oficial} = ?",
            (nombre_nuevo, id_oficial),
        )
    elif activar_si_falta:
        conn.execute(
            f"INSERT INTO {tabla_map} ({col_nombre}, {col_id_oficial}) VALUES (?, ?)",
            (nombre_nuevo, id_oficial),
        )


@app.route("/api/terceros/<int:id_tercero>", methods=["PUT"])
def editar_tercero(id_tercero):
    payload = request.get_json(force=True)
    missing = require_fields(payload, ["razon_social", "rut_dni"])
    if missing:
        return error(missing)
    conn = db.get_conn()
    try:
        if db.DB_ENGINE == "mssql":
            # COALESCE: si no se informa código, se conserva el actual (NO
            # se autogenera uno nuevo como en el alta -- eso cambiaría el
            # código de un tercero ya en uso sin que el usuario lo pidiera).
            conn.execute(
                """UPDATE tbl_terceros SET codigo_tercero = COALESCE(?, codigo_tercero),
                   razon_social = ?, rut_dni = ?, contacto_email = ? WHERE id_tercero = ?""",
                (payload.get("codigo_tercero"), payload["razon_social"],
                 payload["rut_dni"], payload.get("contacto_email"), id_tercero),
            )
            # Roles: se recalculan completos (borrar + reinsertar) en vez de
            # diffear uno por uno -- más simple y el volumen por tercero es
            # mínimo (a lo más 2 filas: cliente/proveedor).
            conn.execute("DELETE FROM rel_terceros_roles WHERE id_tercero = ?", (id_tercero,))
            if payload.get("es_cliente"):
                conn.execute("INSERT INTO rel_terceros_roles (id_tercero, id_rol) VALUES (?, ?)",
                             (id_tercero, ROL_CLIENTE))
            if payload.get("es_proveedor"):
                conn.execute("INSERT INTO rel_terceros_roles (id_tercero, id_rol) VALUES (?, ?)",
                             (id_tercero, ROL_PROVEEDOR))
            _homologar_nombre(
                conn, "map_clientes", "nombre_informal_excel", "id_tercero_oficial",
                id_tercero, payload["razon_social"],
                activar_si_falta=bool(payload.get("es_cliente") or payload.get("es_proveedor")),
            )
        else:
            conn.execute(
                """UPDATE tbl_terceros SET codigo_tercero = COALESCE(?, codigo_tercero),
                   razon_social = ?, rut_dni = ?, contacto_email = ?, es_cliente = ?, es_proveedor = ?
                   WHERE id_tercero = ?""",
                (payload.get("codigo_tercero"), payload["razon_social"], payload["rut_dni"],
                 payload.get("contacto_email"), 1 if payload.get("es_cliente") else 0,
                 1 if payload.get("es_proveedor") else 0, id_tercero),
            )
        conn.commit()
    except Exception as exc:
        conn.rollback()
        conn.close()
        return error(f"No se pudo editar el tercero: {exc}")
    conn.close()
    return jsonify({"ok": True})


@app.route("/api/terceros/<int:id_tercero>", methods=["DELETE"])
def desactivar_tercero(id_tercero):
    conn = db.get_conn()
    try:
        conn.execute("UPDATE tbl_terceros SET estado_activo = 0 WHERE id_tercero = ?", (id_tercero,))
        conn.commit()
    except Exception as exc:
        conn.rollback()
        conn.close()
        return error(f"No se pudo desactivar el tercero: {exc}")
    conn.close()
    return jsonify({"ok": True})


def _obtener_productos():
    """Factorizado para que lo use tanto el endpoint JSON (listar_productos)
    como el de exportación a Excel, sin duplicar la consulta."""
    conn = db.get_conn()
    if db.DB_ENGINE == "mssql":
        rows = db.fetch_dicts(
            conn,
            """SELECT p.id_item, p.sku_codigo, p.nombre, p.precio_venta_base,
                      p.modo_obtencion, p.aplica_iva, p.estado_activo,
                      p.id_cuenta_clearing_compra, p.id_cuenta_ingreso, p.id_cuenta_costo_gasto,
                      ti.nombre AS tipo_item, ci.nombre AS categoria, um.nombre AS unidad_medida
               FROM tbl_productos_servicios p
               JOIN cat_tipos_item ti ON ti.id_tipo_item = p.id_tipo_item
               JOIN cat_categorias_item ci ON ci.id_categoria_item = p.id_categoria_item
               JOIN cat_unidades_medida um ON um.id_unidad_medida = p.id_unidad_medida
               WHERE p.estado_activo = 1
               ORDER BY p.nombre""",
        )
    else:
        rows = rows_to_dicts(conn.execute(
            "SELECT * FROM tbl_productos_servicios WHERE estado_activo = 1 ORDER BY nombre"
        ).fetchall())
    conn.close()
    return rows


@app.route("/api/productos", methods=["GET"])
def listar_productos():
    return jsonify(_obtener_productos())


@app.route("/api/productos/export", methods=["GET"])
def exportar_productos():
    filas = []
    for r in _obtener_productos():
        fila = dict(r)
        fila["aplica_iva"] = "Afecto" if fila.get("aplica_iva") else "Exento"
        filas.append(fila)

    columnas = [("SKU", "sku_codigo", None), ("Nombre", "nombre", None)]
    if db.DB_ENGINE == "mssql":
        columnas += [("Tipo", "tipo_item", None), ("Categoría", "categoria", None), ("Unidad de Medida", "unidad_medida", None)]
    columnas += [
        ("Precio Venta Base", "precio_venta_base", excel_export.FORMATO_MONEDA),
        ("IVA", "aplica_iva", None),
        ("Modo Obtención", "modo_obtencion", None),
    ]
    wb = excel_export.libro_nuevo()
    excel_export.agregar_hoja_tabla(wb, "Productos", columnas, filas)
    return send_file(
        excel_export.a_bytes(wb),
        as_attachment=True,
        download_name=excel_export.nombre_archivo("productos"),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


def _registrar_producto(conn, datos):
    """Inserta un producto/servicio (+ homologación en map_productos en
    mssql). NO hace commit: ver la nota equivalente en _registrar_tercero.
    Devuelve el id del ítem creado."""
    if db.DB_ENGINE == "mssql":
        modo = datos.get("modo_obtencion") or None
        id_tipo_item = 2 if modo == "SERVICIO" else 1  # 1=PRODUCTO, 2=SERVICIO (cat_tipos_item)
        # aplica_iva: por defecto afecto (1); se puede marcar exento desde el
        # formulario (datos["aplica_iva"] == False -> venta exenta de IVA).
        aplica_iva = 0 if datos.get("aplica_iva") is False else 1
        # Fase 6 (ver Hallazgo #21/#22 del plan): si el ítem representa un
        # honorario real pagado a un tercero subcontratado, su compra debe
        # cancelar el pasivo 2125 en vez de ir a la cuenta de gasto normal.
        id_cuenta_clearing_compra = 2125 if datos.get("es_honorario_clearing") else None
        # Cuenta de Ingreso (al vender) y cuenta de Costo/Gasto (al comprar) --
        # ambas opcionales: si no se informan, los motores de venta/compra
        # usan su cuenta por defecto (ver _CUENTA_DEFAULT_COSTO_GASTO_CODIGO).
        id_cuenta_ingreso = datos.get("id_cuenta_ingreso") or None
        id_cuenta_costo_gasto = datos.get("id_cuenta_costo_gasto") or None
        new_id = db.next_id(conn, "tbl_productos_servicios", "id_item")
        sku_codigo = datos.get("sku_codigo") or f"SKU-{new_id:04d}"
        conn.execute(
            """INSERT INTO tbl_productos_servicios
               (id_item, sku_codigo, nombre, id_tipo_item, id_categoria_item,
                id_unidad_medida, precio_venta_base, aplica_iva, modo_obtencion,
                id_cuenta_clearing_compra, id_cuenta_ingreso, id_cuenta_costo_gasto)
               VALUES (?, ?, ?, ?, 1, 1, ?, ?, ?, ?, ?, ?)""",
            (new_id, sku_codigo, datos["nombre"], id_tipo_item,
             datos["precio_venta_base"], aplica_iva, modo, id_cuenta_clearing_compra,
             id_cuenta_ingreso, id_cuenta_costo_gasto),
        )
        # Homologación 1:1 para que sp_procesar_venta_externa lo resuelva directo.
        conn.execute(
            "INSERT INTO map_productos (descripcion_libre_excel, id_item_oficial) VALUES (?, ?)",
            (datos["nombre"], new_id),
        )
        return new_id

    sku_codigo = datos.get("sku_codigo")
    cur = conn.execute(
        """INSERT INTO tbl_productos_servicios
           (sku_codigo, nombre, precio_venta_base, modo_obtencion)
           VALUES (?, ?, ?, ?)""",
        (
            sku_codigo or f"__pending_{uuid4().hex}",
            datos["nombre"],
            datos["precio_venta_base"],
            datos.get("modo_obtencion"),
        ),
    )
    new_id = cur.lastrowid
    if not sku_codigo:
        conn.execute(
            "UPDATE tbl_productos_servicios SET sku_codigo = ? WHERE id_item = ?",
            (f"SKU-{new_id:04d}", new_id),
        )
    return new_id


@app.route("/api/productos", methods=["POST"])
def crear_producto():
    payload = request.get_json(force=True)
    # sku_codigo es opcional: si no se informa, se genera automático.
    missing = require_fields(payload, ["nombre", "precio_venta_base"])
    if missing:
        return error(missing)
    conn = db.get_conn()
    try:
        new_id = _registrar_producto(conn, payload)
        conn.commit()
    except Exception as exc:
        conn.rollback()
        conn.close()
        return error(f"No se pudo crear el producto: {exc}")
    conn.close()
    return jsonify({"id_item": new_id}), 201


_MODOS_OBTENCION_VALIDOS = {"COMPRADO_REVENTA", "FABRICADO", "SERVICIO"}

_COLUMNAS_PLANTILLA_PRODUCTOS = [
    ("SKU", "sku_codigo", None),
    ("Nombre", "nombre", None),
    ("Precio Venta Base", "precio_venta_base", excel_export.FORMATO_MONEDA),
    ("IVA", "aplica_iva", None),
    ("Modo Obtención", "modo_obtencion", None),
    ("Código Cuenta Ingreso", "codigo_cuenta_ingreso", None),
    ("Código Cuenta Costo/Gasto", "codigo_cuenta_costo_gasto", None),
]
_EJEMPLO_PRODUCTOS = {
    "sku_codigo": "(dejar vacío para autogenerar)",
    "nombre": "BORRAR ESTA FILA - EJEMPLO",
    "precio_venta_base": 15000,
    "aplica_iva": "Afecto",
    "modo_obtencion": "COMPRADO_REVENTA (o FABRICADO / SERVICIO / vacío)",
    "codigo_cuenta_ingreso": "(opcional, código del Plan de Cuentas; vacío = cuenta por defecto)",
    "codigo_cuenta_costo_gasto": "(opcional, código del Plan de Cuentas; vacío = cuenta por defecto)",
}


_INSTRUCTIVO_PRODUCTOS = {
    "titulo": "Instructivo de carga masiva — Productos / Servicios",
    "secciones": [
        ("Antes de empezar", [
            "Esta plantilla es solo para CREAR productos/servicios nuevos. No sirve para "
            "actualizar uno ya cargado: si subes de nuevo un SKU o un Nombre que ya existe, la "
            "carga completa se rechaza (ver más abajo). Para corregir un dato ya cargado, usa "
            "el botón \"Editar\" en la tabla de Productos / Servicios.",
            "Borra la fila de ejemplo (\"BORRAR ESTA FILA - EJEMPLO\") antes de cargar, o "
            "agrega tus filas debajo de ella y bórrala al final.",
            "La carga es TODO O NADA: si una sola fila del archivo tiene un error, NO se "
            "carga ninguna. El reporte te muestra todas las filas con error de una sola vez, "
            "para que corrijas el archivo completo y vuelvas a intentar.",
        ]),
        ("Requisitos por columna", [
            "SKU: opcional. Si lo dejas vacío, se genera automático (SKU-0001, SKU-0002, ...). "
            "Si lo informas, debe ser único (no puede repetirse con otro producto ya cargado "
            "ni con otra fila de este mismo archivo).",
            "Nombre: obligatorio, y debe ser único entre todos los productos/servicios (es el "
            "nombre con el que el sistema lo reconoce al registrar una venta o compra).",
            "Precio Venta Base: obligatorio, numérico (ej. 15000 o 15.000).",
            "IVA: escriba \"Exento\" para que quede exento de IVA; cualquier otro valor (o "
            "vacío) queda Afecto.",
            "Modo Obtención: opcional. Solo se acepta COMPRADO_REVENTA, FABRICADO, SERVICIO, o "
            "vacío (sin clasificar) -- cualquier otro texto rechaza la fila.",
            "Código Cuenta Ingreso: opcional. Si se informa, debe ser un código de cuenta "
            "imputable ya existente en el Plan de Cuentas -- es la cuenta que se usa al vender "
            "este ítem. Si se deja vacío, el sistema usa la cuenta de ingreso por defecto del "
            "Flujo de Caja Proyectado.",
            "Código Cuenta Costo/Gasto: opcional. Si se informa, debe ser un código de cuenta "
            "imputable ya existente en el Plan de Cuentas -- es la cuenta que se usa al comprar "
            "este ítem. Si se deja vacío, el sistema usa la cuenta de costo/gasto por defecto "
            "del Flujo de Caja Proyectado.",
        ]),
    ],
}


@app.route("/api/productos/plantilla-carga", methods=["GET"])
def plantilla_productos():
    contenido = carga_masiva.generar_plantilla(
        "Productos", _COLUMNAS_PLANTILLA_PRODUCTOS, _EJEMPLO_PRODUCTOS, _INSTRUCTIVO_PRODUCTOS
    )
    return send_file(
        contenido, as_attachment=True,
        download_name="plantilla_productos.xlsx",
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


def _validar_fila_producto(conn, datos, vistos):
    """Validaciones de negocio para una fila de la carga masiva de
    Productos, llamadas ANTES de cargar nada -- ver la nota equivalente en
    _validar_fila_tercero."""
    if datos.get("_error_modo"):
        return datos["_error_modo"]

    sku = datos.get("sku_codigo")
    if sku:
        skus_vistos = vistos.setdefault("skus", set())
        if sku in skus_vistos:
            return f"El SKU '{sku}' está repetido en más de una fila de este archivo"
        skus_vistos.add(sku)
        if db.fetch_one_dict(conn, "SELECT 1 FROM tbl_productos_servicios WHERE sku_codigo = ?", (sku,)):
            return f"Ya existe un producto/servicio cargado con el SKU '{sku}'"

    if db.DB_ENGINE == "mssql":
        nombre = datos["nombre"]
        nombres_vistos = vistos.setdefault("nombres", set())
        if nombre in nombres_vistos:
            return f"El Nombre '{nombre}' está repetido en más de una fila de este archivo"
        nombres_vistos.add(nombre)
        if db.fetch_one_dict(conn, "SELECT 1 FROM map_productos WHERE descripcion_libre_excel = ?", (nombre,)):
            return f"Ya existe un producto/servicio cargado con el Nombre '{nombre}'"

        codigo_ingreso = datos.get("codigo_cuenta_ingreso")
        if codigo_ingreso:
            cuenta_ingreso = db.fetch_one_dict(
                conn, "SELECT id_cuenta FROM cat_plan_cuentas WHERE codigo_cuenta = ? AND es_imputable = 1",
                (codigo_ingreso,),
            )
            if not cuenta_ingreso:
                return f"La Cuenta de Ingreso '{codigo_ingreso}' no existe o no es imputable"
            datos["id_cuenta_ingreso"] = cuenta_ingreso["id_cuenta"]

        codigo_costo_gasto = datos.get("codigo_cuenta_costo_gasto")
        if codigo_costo_gasto:
            cuenta_costo_gasto = db.fetch_one_dict(
                conn, "SELECT id_cuenta FROM cat_plan_cuentas WHERE codigo_cuenta = ? AND es_imputable = 1",
                (codigo_costo_gasto,),
            )
            if not cuenta_costo_gasto:
                return f"La Cuenta de Costo/Gasto '{codigo_costo_gasto}' no existe o no es imputable"
            datos["id_cuenta_costo_gasto"] = cuenta_costo_gasto["id_cuenta"]
    return None


@app.route("/api/productos/carga-masiva", methods=["POST"])
def carga_masiva_productos():
    archivo = request.files.get("archivo")
    if not archivo:
        return error("Debes adjuntar un archivo .xlsx")

    def fila_a_datos(valores):
        iva_txt = carga_masiva.valor_texto(valores, "IVA")
        modo_txt = carga_masiva.valor_texto(valores, "Modo Obtención")
        modo = modo_txt.strip().upper() if modo_txt else None
        datos = {
            "sku_codigo": carga_masiva.valor_texto(valores, "SKU"),
            "nombre": carga_masiva.valor_texto(valores, "Nombre"),
            "precio_venta_base": carga_masiva.valor_numero(valores, "Precio Venta Base"),
            # Exento solo si dice explícitamente "Exento"; cualquier otra
            # cosa (vacío, "Afecto") queda afecto, igual que el formulario.
            "aplica_iva": False if (iva_txt and iva_txt.strip().lower() == "exento") else True,
            "modo_obtencion": modo,
            "codigo_cuenta_ingreso": carga_masiva.valor_texto(valores, "Código Cuenta Ingreso"),
            "codigo_cuenta_costo_gasto": carga_masiva.valor_texto(valores, "Código Cuenta Costo/Gasto"),
        }
        if modo and modo not in _MODOS_OBTENCION_VALIDOS:
            datos["_error_modo"] = (
                f"Modo Obtención '{modo_txt}' no es válido "
                f"(use COMPRADO_REVENTA, FABRICADO, SERVICIO o déjelo vacío)"
            )
        return datos

    conn = db.get_conn()
    try:
        reporte = carga_masiva.procesar_carga(
            archivo, _COLUMNAS_PLANTILLA_PRODUCTOS, ["nombre", "precio_venta_base"],
            fila_a_datos, _registrar_producto, conn, validar_fn=_validar_fila_producto,
        )
    finally:
        conn.close()
    return jsonify(reporte)


@app.route("/api/productos/desactivar-masivo", methods=["POST"])
def desactivar_productos_masivo():
    return _desactivar_masivo("tbl_productos_servicios", "id_item", "estado_activo")


@app.route("/api/productos/<int:id_item>", methods=["PUT"])
def editar_producto(id_item):
    payload = request.get_json(force=True)
    missing = require_fields(payload, ["nombre", "precio_venta_base"])
    if missing:
        return error(missing)
    conn = db.get_conn()
    try:
        if db.DB_ENGINE == "mssql":
            modo = payload.get("modo_obtencion") or None
            aplica_iva = 0 if payload.get("aplica_iva") is False else 1
            # Fase 6: ver nota equivalente en _registrar_producto.
            id_cuenta_clearing_compra = 2125 if payload.get("es_honorario_clearing") else None
            id_cuenta_ingreso = payload.get("id_cuenta_ingreso") or None
            id_cuenta_costo_gasto = payload.get("id_cuenta_costo_gasto") or None
            conn.execute(
                """UPDATE tbl_productos_servicios SET sku_codigo = COALESCE(?, sku_codigo),
                   nombre = ?, precio_venta_base = ?, aplica_iva = ?, modo_obtencion = ?,
                   id_cuenta_clearing_compra = ?, id_cuenta_ingreso = ?, id_cuenta_costo_gasto = ?
                   WHERE id_item = ?""",
                (payload.get("sku_codigo"), payload["nombre"], payload["precio_venta_base"],
                 aplica_iva, modo, id_cuenta_clearing_compra,
                 id_cuenta_ingreso, id_cuenta_costo_gasto, id_item),
            )
            _homologar_nombre(
                conn, "map_productos", "descripcion_libre_excel", "id_item_oficial",
                id_item, payload["nombre"], activar_si_falta=True,
            )
        else:
            conn.execute(
                """UPDATE tbl_productos_servicios SET sku_codigo = COALESCE(?, sku_codigo),
                   nombre = ?, precio_venta_base = ?, modo_obtencion = ? WHERE id_item = ?""",
                (payload.get("sku_codigo"), payload["nombre"], payload["precio_venta_base"],
                 payload.get("modo_obtencion"), id_item),
            )
        conn.commit()
    except Exception as exc:
        conn.rollback()
        conn.close()
        return error(f"No se pudo editar el producto: {exc}")
    conn.close()
    return jsonify({"ok": True})


@app.route("/api/productos/<int:id_item>", methods=["DELETE"])
def desactivar_producto(id_item):
    conn = db.get_conn()
    try:
        conn.execute("UPDATE tbl_productos_servicios SET estado_activo = 0 WHERE id_item = ?", (id_item,))
        conn.commit()
    except Exception as exc:
        conn.rollback()
        conn.close()
        return error(f"No se pudo desactivar el producto: {exc}")
    conn.close()
    return jsonify({"ok": True})


def _obtener_centros_costo():
    """Factorizado para que lo use tanto el endpoint JSON (listar_centros_costo)
    como el de exportación a Excel, sin duplicar la consulta."""
    conn = db.get_conn()
    if db.DB_ENGINE == "mssql":
        rows = db.fetch_dicts(
            conn,
            """SELECT id_centro_costo, codigo_cc, nombre_cc AS nombre
               FROM tbl_centros_costo WHERE es_activo = 1 ORDER BY nombre_cc""",
        )
    else:
        rows = rows_to_dicts(conn.execute(
            "SELECT * FROM tbl_centros_costo WHERE estado_activo = 1 ORDER BY nombre"
        ).fetchall())
    conn.close()
    return rows


@app.route("/api/centros_costo", methods=["GET"])
def listar_centros_costo():
    return jsonify(_obtener_centros_costo())


@app.route("/api/centros_costo/export", methods=["GET"])
def exportar_centros_costo():
    filas = _obtener_centros_costo()
    columnas = []
    if db.DB_ENGINE == "mssql":
        columnas.append(("Código", "codigo_cc", None))
    columnas.append(("Nombre", "nombre", None))

    wb = excel_export.libro_nuevo()
    excel_export.agregar_hoja_tabla(wb, "Centros de Costo", columnas, filas)
    return send_file(
        excel_export.a_bytes(wb),
        as_attachment=True,
        download_name=excel_export.nombre_archivo("centros_costo"),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


def _registrar_centro_costo(conn, datos):
    """Inserta un centro de costo. NO hace commit: ver la nota equivalente
    en _registrar_tercero. Devuelve el id creado."""
    if db.DB_ENGINE == "mssql":
        new_id = db.next_id(conn, "tbl_centros_costo", "id_centro_costo")
        codigo_cc = datos.get("codigo_cc") or f"CC-{new_id:03d}"
        conn.execute(
            """INSERT INTO tbl_centros_costo (id_centro_costo, codigo_cc, nombre_cc, nivel)
               VALUES (?, ?, ?, 1)""",
            (new_id, codigo_cc, datos["nombre"]),
        )
        return new_id

    cur = conn.execute(
        "INSERT INTO tbl_centros_costo (nombre) VALUES (?)", (datos["nombre"],)
    )
    return cur.lastrowid


@app.route("/api/centros_costo", methods=["POST"])
def crear_centro_costo():
    payload = request.get_json(force=True)
    missing = require_fields(payload, ["nombre"])
    if missing:
        return error(missing)
    conn = db.get_conn()
    try:
        new_id = _registrar_centro_costo(conn, payload)
        conn.commit()
    except Exception as exc:
        conn.rollback()
        conn.close()
        return error(f"No se pudo crear el centro de costo: {exc}")
    conn.close()
    return jsonify({"id_centro_costo": new_id}), 201


_COLUMNAS_PLANTILLA_CENTROS_COSTO = [
    ("Código", "codigo_cc", None),
    ("Nombre", "nombre", None),
]
_EJEMPLO_CENTROS_COSTO = {
    "codigo_cc": "(dejar vacío para autogenerar; solo aplica en modo SQL Server)",
    "nombre": "BORRAR ESTA FILA - EJEMPLO",
}


_INSTRUCTIVO_CENTROS_COSTO = {
    "titulo": "Instructivo de carga masiva — Centros de Costo",
    "secciones": [
        ("Antes de empezar", [
            "Esta plantilla es solo para CREAR centros de costo nuevos. No sirve para "
            "actualizar uno ya cargado: si subes de nuevo un Código o un Nombre que ya existe, "
            "la carga completa se rechaza (ver más abajo). Para corregir un dato ya cargado, "
            "usa el botón \"Editar\" en la tabla de Centros de Costo.",
            "Borra la fila de ejemplo (\"BORRAR ESTA FILA - EJEMPLO\") antes de cargar, o "
            "agrega tus filas debajo de ella y bórrala al final.",
            "La carga es TODO O NADA: si una sola fila del archivo tiene un error, NO se "
            "carga ninguna. El reporte te muestra todas las filas con error de una sola vez, "
            "para que corrijas el archivo completo y vuelvas a intentar.",
        ]),
        ("Requisitos por columna", [
            "Código: solo aplica en modo SQL Server; opcional (se autogenera si se deja "
            "vacío). Si lo informas, debe ser único.",
            "Nombre: obligatorio, y debe ser único entre todos los centros de costo.",
        ]),
    ],
}


@app.route("/api/centros_costo/plantilla-carga", methods=["GET"])
def plantilla_centros_costo():
    contenido = carga_masiva.generar_plantilla(
        "Centros de Costo", _COLUMNAS_PLANTILLA_CENTROS_COSTO, _EJEMPLO_CENTROS_COSTO,
        _INSTRUCTIVO_CENTROS_COSTO,
    )
    return send_file(
        contenido, as_attachment=True,
        download_name="plantilla_centros_costo.xlsx",
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


def _validar_fila_centro_costo(conn, datos, vistos):
    """Validaciones de negocio para una fila de la carga masiva de Centros
    de Costo, llamadas ANTES de cargar nada -- ver la nota equivalente en
    _validar_fila_tercero."""
    nombre = datos["nombre"]
    nombres_vistos = vistos.setdefault("nombres", set())
    if nombre in nombres_vistos:
        return f"El Nombre '{nombre}' está repetido en más de una fila de este archivo"
    nombres_vistos.add(nombre)
    col_nombre = "nombre_cc" if db.DB_ENGINE == "mssql" else "nombre"
    if db.fetch_one_dict(conn, f"SELECT 1 FROM tbl_centros_costo WHERE {col_nombre} = ?", (nombre,)):
        return f"Ya existe un centro de costo cargado con el Nombre '{nombre}'"

    codigo = datos.get("codigo_cc")
    if codigo and db.DB_ENGINE == "mssql":
        codigos_vistos = vistos.setdefault("codigos", set())
        if codigo in codigos_vistos:
            return f"El Código '{codigo}' está repetido en más de una fila de este archivo"
        codigos_vistos.add(codigo)
        if db.fetch_one_dict(conn, "SELECT 1 FROM tbl_centros_costo WHERE codigo_cc = ?", (codigo,)):
            return f"Ya existe un centro de costo cargado con el Código '{codigo}'"
    return None


@app.route("/api/centros_costo/carga-masiva", methods=["POST"])
def carga_masiva_centros_costo():
    archivo = request.files.get("archivo")
    if not archivo:
        return error("Debes adjuntar un archivo .xlsx")

    def fila_a_datos(valores):
        return {
            "codigo_cc": carga_masiva.valor_texto(valores, "Código"),
            "nombre": carga_masiva.valor_texto(valores, "Nombre"),
        }

    conn = db.get_conn()
    try:
        reporte = carga_masiva.procesar_carga(
            archivo, _COLUMNAS_PLANTILLA_CENTROS_COSTO, ["nombre"],
            fila_a_datos, _registrar_centro_costo, conn, validar_fn=_validar_fila_centro_costo,
        )
    finally:
        conn.close()
    return jsonify(reporte)


@app.route("/api/centros_costo/desactivar-masivo", methods=["POST"])
def desactivar_centros_costo_masivo():
    col_estado = "es_activo" if db.DB_ENGINE == "mssql" else "estado_activo"
    return _desactivar_masivo("tbl_centros_costo", "id_centro_costo", col_estado)


@app.route("/api/centros_costo/<int:id_centro_costo>", methods=["PUT"])
def editar_centro_costo(id_centro_costo):
    payload = request.get_json(force=True)
    missing = require_fields(payload, ["nombre"])
    if missing:
        return error(missing)
    conn = db.get_conn()
    try:
        if db.DB_ENGINE == "mssql":
            conn.execute(
                "UPDATE tbl_centros_costo SET codigo_cc = COALESCE(?, codigo_cc), nombre_cc = ? WHERE id_centro_costo = ?",
                (payload.get("codigo_cc"), payload["nombre"], id_centro_costo),
            )
        else:
            conn.execute(
                "UPDATE tbl_centros_costo SET nombre = ? WHERE id_centro_costo = ?",
                (payload["nombre"], id_centro_costo),
            )
        conn.commit()
    except Exception as exc:
        conn.rollback()
        conn.close()
        return error(f"No se pudo editar el centro de costo: {exc}")
    conn.close()
    return jsonify({"ok": True})


@app.route("/api/centros_costo/<int:id_centro_costo>", methods=["DELETE"])
def desactivar_centro_costo(id_centro_costo):
    conn = db.get_conn()
    try:
        col_estado = "es_activo" if db.DB_ENGINE == "mssql" else "estado_activo"
        conn.execute(
            f"UPDATE tbl_centros_costo SET {col_estado} = 0 WHERE id_centro_costo = ?",
            (id_centro_costo,),
        )
        conn.commit()
    except Exception as exc:
        conn.rollback()
        conn.close()
        return error(f"No se pudo desactivar el centro de costo: {exc}")
    conn.close()
    return jsonify({"ok": True})


# ---------------------------------------------------------------------------
# Ventas devengadas (pestaña Excel "Ventas")
# ---------------------------------------------------------------------------

@app.route("/api/ventas", methods=["GET"])
def listar_ventas():
    conn = db.get_conn()
    if db.DB_ENGINE == "mssql":
        rows = db.fetch_dicts(
            conn,
            """SELECT TOP 200 v.*, t.razon_social AS cliente, c.nombre_cc AS centro_costo
               FROM tbl_ventas_devengadas v
               JOIN tbl_terceros t ON t.id_tercero = v.id_tercero
               LEFT JOIN tbl_centros_costo c ON c.id_centro_costo = v.id_centro_costo
               ORDER BY v.fecha_emision DESC, v.id_venta_devengada DESC""",
        )
    else:
        rows = rows_to_dicts(conn.execute(
            """SELECT v.*, t.razon_social AS cliente, c.nombre AS centro_costo
               FROM tbl_ventas_devengadas v
               JOIN tbl_terceros t ON t.id_tercero = v.id_tercero
               LEFT JOIN tbl_centros_costo c ON c.id_centro_costo = v.id_centro_costo
               ORDER BY v.fecha_emision DESC, v.id_venta_devengada DESC
               LIMIT 200"""
        ).fetchall())
    conn.close()
    return jsonify(rows)


def _obtener_ventas_export():
    """Datos para la exportación de Ventas a Excel. A diferencia de
    listar_ventas (que sirve la tabla de la UI, a nivel de encabezado),
    esto exporta a nivel de ÍTEM/línea en mssql (una fila por línea del
    documento, folio repetido) -- el mismo nivel de detalle que va a pedir
    la futura plantilla de carga masiva (Fase 5), por la simetría export/
    import que se definió en el plan del proyecto. En SQLite (demo) no
    existe tabla de detalle (esquema simplificado del MVP, ver schema_
    sqlite.sql), así que ahí se exporta a nivel de encabezado."""
    conn = db.get_conn()
    if db.DB_ENGINE == "mssql":
        rows = db.fetch_dicts(
            conn,
            """SELECT v.folio_factura, v.fecha_emision, v.fecha_vencimiento,
                      t.razon_social AS cliente, c.nombre_cc AS centro_costo,
                      v.estado_venta, p.sku_codigo, p.nombre AS producto,
                      d.cantidad, d.precio_unitario, d.porcentaje_descuento, d.subtotal_neto,
                      v.monto_neto, v.monto_iva, v.monto_total
               FROM tbl_ventas_devengadas v
               JOIN tbl_terceros t ON t.id_tercero = v.id_tercero
               LEFT JOIN tbl_centros_costo c ON c.id_centro_costo = v.id_centro_costo
               JOIN tbl_ventas_detalle d ON d.id_venta_devengada = v.id_venta_devengada
               JOIN tbl_productos_servicios p ON p.id_item = d.id_item
               ORDER BY v.fecha_emision DESC, v.id_venta_devengada DESC, d.id_venta_detalle""",
        )
        detalle = True
    else:
        rows = rows_to_dicts(conn.execute(
            """SELECT v.folio_factura, v.fecha_emision,
                      t.razon_social AS cliente, c.nombre AS centro_costo,
                      v.estado_venta, v.monto_neto, v.monto_iva, v.monto_total
               FROM tbl_ventas_devengadas v
               JOIN tbl_terceros t ON t.id_tercero = v.id_tercero
               LEFT JOIN tbl_centros_costo c ON c.id_centro_costo = v.id_centro_costo
               ORDER BY v.fecha_emision DESC, v.id_venta_devengada DESC"""
        ).fetchall())
        detalle = False
    conn.close()
    return rows, detalle


@app.route("/api/ventas/export", methods=["GET"])
def exportar_ventas():
    filas, detalle = _obtener_ventas_export()
    columnas = [
        ("Folio", "folio_factura", None),
        ("Fecha Emisión", "fecha_emision", None),
        ("Fecha Vencimiento", "fecha_vencimiento", None),
        ("Cliente", "cliente", None),
        ("Centro de Costo", "centro_costo", None),
        ("Estado", "estado_venta", None),
    ]
    if detalle:
        columnas += [
            ("SKU", "sku_codigo", None),
            ("Producto/Servicio", "producto", None),
            ("Cantidad", "cantidad", "#,##0.0000"),
            ("Precio Unitario", "precio_unitario", excel_export.FORMATO_MONEDA),
            ("% Descuento", "porcentaje_descuento", "0.00"),
            ("Subtotal Neto", "subtotal_neto", excel_export.FORMATO_MONEDA),
        ]
    columnas += [
        ("Monto Neto (Documento)", "monto_neto", excel_export.FORMATO_MONEDA),
        ("Monto IVA (Documento)", "monto_iva", excel_export.FORMATO_MONEDA),
        ("Monto Total (Documento)", "monto_total", excel_export.FORMATO_MONEDA),
    ]
    wb = excel_export.libro_nuevo()
    excel_export.agregar_hoja_tabla(wb, "Ventas", columnas, filas)
    return send_file(
        excel_export.a_bytes(wb),
        as_attachment=True,
        download_name=excel_export.nombre_archivo("ventas"),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


def _validar_lineas(payload):
    """Valida el arreglo 'lineas' (documento multi-ítem). Devuelve un
    mensaje de error (str) o None si está bien formado."""
    lineas = payload.get("lineas")
    if not isinstance(lineas, list) or len(lineas) == 0:
        return "Falta 'lineas' (debe ser una lista con al menos un ítem)."
    for i, linea in enumerate(lineas, start=1):
        for campo in ("id_item", "cantidad", "precio_unitario"):
            if linea.get(campo) in (None, ""):
                return f"Línea {i}: falta '{campo}'."
    return None


def _ejecutar_linea_venta_mssql(conn, folio, fecha, nombre_cliente, nombre_producto,
                                 cantidad, precio_unitario, estado_venta, id_centro_costo,
                                 id_asiento_existente):
    """Ejecuta sp_procesar_venta_externa para UNA línea de un documento de
    Venta. NO hace commit (eso lo decide el llamador, igual que el resto de
    los helpers "registrar sin commit" de este archivo -- ver Hallazgo #12
    del plan). Extraído de crear_venta para que el alta individual (loop de
    líneas de un solo folio) y la carga masiva (Fase 5, loop de líneas de
    TODOS los folios del archivo) usen exactamente la misma llamada al SP y
    no puedan divergir.

    Devuelve el id_asiento resultante: el nuevo asiento si el SP creó uno,
    o el mismo id_asiento_existente si esta línea se agregó a un asiento ya
    abierto (así el llamador puede reenviarlo a la siguiente línea del mismo
    folio para que todas compartan un solo asiento contable)."""
    cur = conn.execute(
        """EXEC dbo.sp_procesar_venta_externa
               @folio_factura = ?, @fecha_emision = ?,
               @nombre_informal_cliente = ?, @descripcion_libre_item = ?,
               @cantidad = ?, @precio_unitario = ?,
               @estado_venta = ?, @id_centro_costo = ?,
               @id_asiento_existente = ?""",
        (
            folio, fecha, nombre_cliente, nombre_producto,
            float(cantidad), float(precio_unitario), estado_venta,
            id_centro_costo, id_asiento_existente,
        ),
    )
    # El SP devuelve el id_asiento como un SELECT propio (no como parámetro
    # OUTPUT -- pyodbc no lo maneja bien en un solo EXEC).
    fila_asiento = cur.fetchone()
    if fila_asiento and fila_asiento[0]:
        return fila_asiento[0]
    return id_asiento_existente


@app.route("/api/ventas", methods=["POST"])
def crear_venta():
    payload = request.get_json(force=True)

    if db.DB_ENGINE == "mssql":
        # En el esquema real una venta es un DOCUMENTO (folio) con una o
        # varias líneas, cada una de un ítem/servicio concreto (se pasa a
        # sp_procesar_venta_externa, que calcula neto/IVA/total y genera
        # el asiento contable correcto según cada ítem). Todas las líneas
        # se procesan en UNA sola conexión/transacción: o se registran
        # todas, o no se registra ninguna (atomicidad del documento
        # completo, igual que en un ERP real).
        missing = require_fields(payload, ["folio_factura", "id_tercero", "fecha_emision"])
        if missing:
            return error(missing)
        err = _validar_lineas(payload)
        if err:
            return error(err)

        conn = db.get_conn()
        try:
            cliente = db.fetch_one_dict(
                conn, "SELECT razon_social FROM tbl_terceros WHERE id_tercero = ?", (payload["id_tercero"],)
            )
            if not cliente:
                return error("Cliente no encontrado.")

            # Todas las líneas de este folio se enlazan al MISMO asiento
            # contable (patrón ERP real: un documento = un asiento, con
            # varias líneas) -- ver sp_registrar_asiento_contable. La
            # primera línea crea el asiento (id_asiento_existente = NULL);
            # cada línea siguiente reenvía el id_asiento devuelto por la
            # anterior, para que se le agreguen sus propias líneas contables
            # en vez de crear un asiento nuevo.
            id_asiento_actual = None
            for i, linea in enumerate(payload["lineas"], start=1):
                producto = db.fetch_one_dict(
                    conn, "SELECT nombre FROM tbl_productos_servicios WHERE id_item = ?", (linea["id_item"],)
                )
                if not producto:
                    raise ValueError(f"Línea {i}: producto/servicio no encontrado.")

                id_asiento_actual = _ejecutar_linea_venta_mssql(
                    conn, payload["folio_factura"], payload["fecha_emision"],
                    cliente["razon_social"], producto["nombre"],
                    linea["cantidad"], linea["precio_unitario"],
                    payload.get("estado_venta", "DEVENGADO"), payload.get("id_centro_costo"),
                    id_asiento_actual,
                )

            # fecha_vencimiento es un dato de ENCABEZADO del documento (no
            # de cada línea), así que se actualiza una sola vez al final,
            # directo sobre la tabla -- no hace falta pasarla al SP, que ya
            # resuelve correctamente la creación/actualización de las
            # demás columnas del encabezado línea a línea.
            if payload.get("fecha_vencimiento"):
                conn.execute(
                    "UPDATE tbl_ventas_devengadas SET fecha_vencimiento = ? WHERE folio_factura = ?",
                    (payload["fecha_vencimiento"], payload["folio_factura"]),
                )

            conn.commit()
            resultado = db.fetch_one_dict(
                conn,
                "SELECT id_venta_devengada, monto_iva, monto_total FROM tbl_ventas_devengadas WHERE folio_factura = ?",
                (payload["folio_factura"],),
            )
        except Exception as exc:
            try:
                conn.rollback()
            except Exception:
                pass  # el SP ya pudo haber hecho su propio ROLLBACK ante el error
            conn.close()
            return error(f"No se pudo registrar la venta: {exc}")
        conn.close()
        return jsonify(resultado), 201

    missing = require_fields(payload, ["folio_factura", "id_tercero", "fecha_emision"])
    if missing:
        return error(missing)
    err = _validar_lineas(payload)
    if err:
        return error(err)
    monto_neto = round(
        sum(float(l["cantidad"]) * float(l["precio_unitario"]) for l in payload["lineas"]), 2
    )
    monto_iva = round(monto_neto * IVA_RATE, 2)
    monto_total = round(monto_neto + monto_iva, 2)
    conn = db.get_conn()
    try:
        cur = conn.execute(
            """INSERT INTO tbl_ventas_devengadas
               (folio_factura, id_tercero, id_centro_costo, fecha_emision,
                monto_neto, monto_iva, monto_total, estado_venta)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                payload["folio_factura"],
                payload["id_tercero"],
                payload.get("id_centro_costo"),
                payload["fecha_emision"],
                monto_neto,
                monto_iva,
                monto_total,
                payload.get("estado_venta", "DEVENGADO"),
            ),
        )
        conn.commit()
        new_id = cur.lastrowid
    except sqlite3.IntegrityError as exc:
        conn.close()
        return error(f"No se pudo registrar la venta: {exc}")
    conn.close()
    return jsonify({"id_venta_devengada": new_id, "monto_iva": monto_iva, "monto_total": monto_total}), 201


# --- Carga masiva de Ventas (Fase 5) ---------------------------------------
#
# Cada fila del Excel es UNA LÍNEA de un documento de venta (un folio puede
# traer varias filas, una por ítem -- igual que exportar_ventas en mssql, por
# la simetría export/import definida en el plan). El motor genérico de
# carga_masiva.procesar_carga (ver ese módulo) ya garantiza "todo o nada" a
# nivel de TODO el archivo: si cualquier línea de cualquier folio falla su
# validación, o algo inesperado falla al guardar, no se registra ninguna
# venta del archivo completo.
#
# Encadenado de asiento por folio: varias líneas del mismo folio deben
# compartir un solo asiento contable (igual que crear_venta). El motor
# genérico llama a registrar_fn(conn, datos) fila por fila sin mantener
# estado entre llamadas, así que ese encadenado se guarda en el diccionario
# `estado_folios` (closure, uno por llamada al endpoint) que mapea
# folio -> id_asiento ya abierto para ese folio.

_COLUMNAS_PLANTILLA_VENTAS = [
    ("Folio", "folio_factura", None),
    ("Fecha Emisión", "fecha_emision", None),
    ("Cliente", "cliente", None),
    ("Centro de Costo", "centro_costo", None),
    ("Estado", "estado_venta", None),
    ("Producto/Servicio", "producto", None),
    ("Cantidad", "cantidad", "#,##0.0000"),
    ("Precio Unitario", "precio_unitario", excel_export.FORMATO_MONEDA),
]
_EJEMPLO_VENTAS = {
    "folio_factura": "BORRAR ESTA FILA - EJEMPLO",
    "fecha_emision": "2026-11-01",
    "cliente": "(debe existir en Terceros, marcado como Cliente)",
    "centro_costo": "(opcional)",
    "estado_venta": "DEVENGADO",
    "producto": "(debe existir en Productos y Servicios)",
    "cantidad": 1,
    "precio_unitario": 10000,
}
_INSTRUCTIVO_VENTAS = {
    "titulo": "Instructivo de carga masiva — Ventas",
    "secciones": [
        ("Antes de empezar", [
            "Esta plantilla carga ventas NUEVAS. Un Folio puede repetirse en varias filas "
            "cuando el documento tiene varios ítems: cada fila es una LÍNEA del documento, "
            "no un documento completo. Todas las filas de un mismo Folio deben tener el "
            "mismo Cliente y la misma Fecha Emisión (son el mismo documento).",
            "Si el Folio ya existe en el sistema (de una carga o alta anterior), la fila se "
            "rechaza: esta plantilla no sirve para agregar líneas a una venta ya cargada.",
            "La carga es TODO O NADA: si una sola fila de todo el archivo tiene un error, no "
            "se carga ninguna venta (de ningún folio). El reporte muestra todas las filas con "
            "error de una sola vez.",
            "Borra la fila de ejemplo antes de cargar.",
        ]),
        ("Requisitos por columna", [
            "Folio: obligatorio.",
            "Fecha Emisión: obligatoria, formato AAAA-MM-DD (ej. 2026-11-01).",
            "Cliente: obligatorio. Debe coincidir EXACTAMENTE con la Razón Social de un "
            "tercero ya cargado y marcado como Cliente (ver pestaña Terceros).",
            "Centro de Costo: opcional. Si se informa, debe coincidir con uno ya cargado.",
            "Estado: opcional (si se deja vacío, queda como DEVENGADO). Valores válidos: "
            "DEVENGADO, FACTURADO, PAGADO, ANULADO.",
            "Producto/Servicio: obligatorio. Debe coincidir EXACTAMENTE con el Nombre de un "
            "ítem ya cargado en Productos y Servicios.",
            "Cantidad: obligatoria, mayor a cero.",
            "Precio Unitario: obligatorio, no puede ser negativo.",
        ]),
        ("Lo que no cubre esta plantilla", [
            "No admite descuentos por línea: el sistema calcula el IVA y el total de cada "
            "línea directo desde Cantidad x Precio Unitario.",
            "No permite editar una venta ya cargada (usa el botón \"Editar\" de la tabla, o "
            "pide una venta de ajuste/reverso).",
        ]),
    ],
}


@app.route("/api/ventas/plantilla-carga", methods=["GET"])
def plantilla_ventas():
    contenido = carga_masiva.generar_plantilla(
        "Ventas", _COLUMNAS_PLANTILLA_VENTAS, _EJEMPLO_VENTAS, _INSTRUCTIVO_VENTAS
    )
    return send_file(
        contenido, as_attachment=True,
        download_name="plantilla_ventas.xlsx",
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


def _fila_a_datos_venta(valores):
    return {
        "folio_factura": carga_masiva.valor_texto(valores, "Folio"),
        "fecha_emision": carga_masiva.valor_texto(valores, "Fecha Emisión"),
        "cliente": carga_masiva.valor_texto(valores, "Cliente"),
        "centro_costo": carga_masiva.valor_texto(valores, "Centro de Costo"),
        "estado_venta": carga_masiva.valor_texto(valores, "Estado") or "DEVENGADO",
        "producto": carga_masiva.valor_texto(valores, "Producto/Servicio"),
        "cantidad": carga_masiva.valor_numero(valores, "Cantidad"),
        "precio_unitario": carga_masiva.valor_numero(valores, "Precio Unitario"),
    }


def _validar_fila_venta(conn, datos, vistos):
    if datos["estado_venta"] not in ("DEVENGADO", "FACTURADO", "PAGADO", "ANULADO"):
        return (f"Estado '{datos['estado_venta']}' inválido "
                f"(debe ser DEVENGADO, FACTURADO, PAGADO o ANULADO)")
    if datos["cantidad"] is None or datos["cantidad"] <= 0:
        return "Cantidad debe ser un número mayor a cero"
    if datos["precio_unitario"] is None or datos["precio_unitario"] < 0:
        return "Precio Unitario debe ser un número no negativo"
    try:
        date.fromisoformat(str(datos["fecha_emision"])[:10])
    except ValueError:
        return f"Fecha Emisión '{datos['fecha_emision']}' no es una fecha válida (formato AAAA-MM-DD)"

    id_centro_costo = None
    if datos.get("centro_costo"):
        if db.DB_ENGINE == "mssql":
            cc = db.fetch_one_dict(conn, "SELECT id_centro_costo FROM tbl_centros_costo WHERE nombre_cc = ?", (datos["centro_costo"],))
        else:
            cc = db.fetch_one_dict(conn, "SELECT id_centro_costo FROM tbl_centros_costo WHERE nombre = ?", (datos["centro_costo"],))
        if not cc:
            return f"Centro de Costo '{datos['centro_costo']}' no existe"
        id_centro_costo = cc["id_centro_costo"]
    datos["_id_centro_costo"] = id_centro_costo

    if db.DB_ENGINE == "mssql":
        if not db.fetch_one_dict(conn, "SELECT 1 FROM map_clientes WHERE nombre_informal_excel = ?", (datos["cliente"],)):
            return f"Cliente '{datos['cliente']}' no está registrado en Terceros (como Cliente)"
        if not db.fetch_one_dict(conn, "SELECT 1 FROM map_productos WHERE descripcion_libre_excel = ?", (datos["producto"],)):
            return f"Producto/Servicio '{datos['producto']}' no está registrado en Productos y Servicios"
        if db.fetch_one_dict(conn, "SELECT 1 FROM tbl_ventas_devengadas WHERE folio_factura = ?", (datos["folio_factura"],)):
            # Puede ser que el folio ya exista porque una fila ANTERIOR de
            # este mismo archivo ya lo creó (línea 2+ de un mismo documento,
            # caso normal) -- eso no es un error. Solo es error si el folio
            # ya existía ANTES de empezar a procesar este archivo.
            if datos["folio_factura"] not in vistos.setdefault("folios_creados_en_este_archivo", set()):
                return f"El folio '{datos['folio_factura']}' ya existe (no se pueden agregar líneas a una venta ya cargada)"
    else:
        tercero = db.fetch_one_dict(conn, "SELECT id_tercero FROM tbl_terceros WHERE razon_social = ?", (datos["cliente"],))
        if not tercero:
            return f"Cliente '{datos['cliente']}' no está registrado en Terceros"
        datos["_id_tercero"] = tercero["id_tercero"]
        if db.fetch_one_dict(conn, "SELECT 1 FROM tbl_ventas_devengadas WHERE folio_factura = ?", (datos["folio_factura"],)):
            return f"El folio '{datos['folio_factura']}' ya existe"

    # Consistencia dentro del archivo: todas las filas de un mismo Folio
    # son líneas del MISMO documento, así que deben compartir Cliente y
    # Fecha Emisión.
    folios_vistos = vistos.setdefault("folios", {})
    previo = folios_vistos.get(datos["folio_factura"])
    if previo is None:
        folios_vistos[datos["folio_factura"]] = {"cliente": datos["cliente"], "fecha_emision": datos["fecha_emision"]}
        vistos.setdefault("folios_creados_en_este_archivo", set()).add(datos["folio_factura"])
    else:
        if previo["cliente"] != datos["cliente"]:
            return f"El folio '{datos['folio_factura']}' ya tiene otro Cliente en una fila anterior de este archivo"
        if previo["fecha_emision"] != datos["fecha_emision"]:
            return f"El folio '{datos['folio_factura']}' ya tiene otra Fecha Emisión en una fila anterior de este archivo"
        if db.DB_ENGINE != "mssql":
            return f"El folio '{datos['folio_factura']}' está repetido en más de una fila (en SQLite demo cada folio admite una sola línea)"
    return None


@app.route("/api/ventas/carga-masiva", methods=["POST"])
def carga_masiva_ventas():
    archivo = request.files.get("archivo")
    if not archivo:
        return error("Debes adjuntar un archivo .xlsx")

    # Encadenado de asiento por folio (ver nota arriba): se guarda entre
    # llamadas a registrar_fn de este mismo archivo.
    estado_folios = {}

    def registrar_fn(conn, datos):
        if db.DB_ENGINE == "mssql":
            id_asiento_actual = estado_folios.get(datos["folio_factura"])
            nuevo_id_asiento = _ejecutar_linea_venta_mssql(
                conn, datos["folio_factura"], datos["fecha_emision"],
                datos["cliente"], datos["producto"],
                datos["cantidad"], datos["precio_unitario"],
                datos["estado_venta"], datos.get("_id_centro_costo"),
                id_asiento_actual,
            )
            estado_folios[datos["folio_factura"]] = nuevo_id_asiento
            return

        monto_neto = round(float(datos["cantidad"]) * float(datos["precio_unitario"]), 2)
        monto_iva = round(monto_neto * IVA_RATE, 2)
        monto_total = round(monto_neto + monto_iva, 2)
        conn.execute(
            """INSERT INTO tbl_ventas_devengadas
               (folio_factura, id_tercero, id_centro_costo, fecha_emision,
                monto_neto, monto_iva, monto_total, estado_venta)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                datos["folio_factura"], datos["_id_tercero"], datos.get("_id_centro_costo"),
                datos["fecha_emision"], monto_neto, monto_iva, monto_total, datos["estado_venta"],
            ),
        )

    conn = db.get_conn()
    try:
        reporte = carga_masiva.procesar_carga(
            archivo, _COLUMNAS_PLANTILLA_VENTAS,
            ["folio_factura", "fecha_emision", "cliente", "producto", "cantidad", "precio_unitario"],
            _fila_a_datos_venta, registrar_fn, conn, validar_fn=_validar_fila_venta,
        )
    finally:
        conn.close()
    return jsonify(reporte)


# ---------------------------------------------------------------------------
# Compras y Gastos (pestaña Excel "Compras_y_Gastos")
# ---------------------------------------------------------------------------

@app.route("/api/compras", methods=["GET"])
def listar_compras():
    conn = db.get_conn()
    if db.DB_ENGINE == "mssql":
        rows = db.fetch_dicts(
            conn,
            """SELECT TOP 200 oc.*, t.razon_social AS proveedor, cc.nombre_cc AS centro_costo
               FROM tbl_ordenes_compra oc
               JOIN tbl_terceros t ON t.id_tercero = oc.id_tercero
               LEFT JOIN tbl_centros_costo cc ON cc.id_centro_costo = oc.id_centro_costo
               ORDER BY oc.fecha_emision DESC, oc.id_orden_compra DESC""",
        )
        conn.close()
        return jsonify(rows)

    rows = conn.execute(
        """SELECT c.*, t.razon_social AS proveedor, cc.nombre AS centro_costo
           FROM tbl_compras_gastos c
           JOIN tbl_terceros t ON t.id_tercero = c.id_tercero
           LEFT JOIN tbl_centros_costo cc ON cc.id_centro_costo = c.id_centro_costo
           ORDER BY c.fecha_emision DESC, c.id_compra DESC
           LIMIT 200"""
    ).fetchall()
    conn.close()
    return jsonify(rows_to_dicts(rows))


def _obtener_compras_export():
    """Análogo a _obtener_ventas_export: nivel de ítem/línea en mssql
    (tbl_compras_detalle), nivel de encabezado en SQLite (demo, sin tabla
    de detalle). Solo cubre compras de ítems del catálogo de Productos/
    Servicios (id_item) -- compras de insumos/materia prima (id_insumo)
    quedan fuera, igual que en el formulario web (ver Backlog Tarea #48)."""
    conn = db.get_conn()
    if db.DB_ENGINE == "mssql":
        rows = db.fetch_dicts(
            conn,
            """SELECT oc.folio_oc, oc.fecha_emision, oc.fecha_entrega_esperada,
                      t.razon_social AS proveedor, cc.nombre_cc AS centro_costo,
                      oc.estado_oc, p.sku_codigo, p.nombre AS producto,
                      cd.cantidad, cd.precio_unitario, cd.porcentaje_descuento, cd.subtotal_neto,
                      oc.monto_neto, oc.monto_iva, oc.monto_total
               FROM tbl_ordenes_compra oc
               JOIN tbl_terceros t ON t.id_tercero = oc.id_tercero
               LEFT JOIN tbl_centros_costo cc ON cc.id_centro_costo = oc.id_centro_costo
               JOIN tbl_compras_detalle cd ON cd.id_orden_compra = oc.id_orden_compra
               LEFT JOIN tbl_productos_servicios p ON p.id_item = cd.id_item
               ORDER BY oc.fecha_emision DESC, oc.id_orden_compra DESC, cd.id_compra_detalle""",
        )
        detalle = True
    else:
        rows = rows_to_dicts(conn.execute(
            """SELECT c.folio_documento AS folio_compra, c.fecha_emision, c.descripcion,
                      t.razon_social AS proveedor, cc.nombre AS centro_costo,
                      c.estado_compra, c.monto_neto, c.monto_iva, c.monto_total
               FROM tbl_compras_gastos c
               JOIN tbl_terceros t ON t.id_tercero = c.id_tercero
               LEFT JOIN tbl_centros_costo cc ON cc.id_centro_costo = c.id_centro_costo
               ORDER BY c.fecha_emision DESC, c.id_compra DESC"""
        ).fetchall())
        detalle = False
    conn.close()
    return rows, detalle


@app.route("/api/compras/export", methods=["GET"])
def exportar_compras():
    filas, detalle = _obtener_compras_export()
    columnas = [("Folio", "folio_oc" if detalle else "folio_compra", None)]
    columnas.append(("Fecha Emisión", "fecha_emision", None))
    if detalle:
        columnas.append(("Fecha Entrega Esperada", "fecha_entrega_esperada", None))
    columnas += [
        ("Proveedor", "proveedor", None),
        ("Centro de Costo", "centro_costo", None),
        ("Estado", "estado_oc" if detalle else "estado_compra", None),
    ]
    if detalle:
        columnas += [
            ("SKU", "sku_codigo", None),
            ("Producto/Servicio", "producto", None),
            ("Cantidad", "cantidad", "#,##0.0000"),
            ("Precio Unitario", "precio_unitario", excel_export.FORMATO_MONEDA),
            ("% Descuento", "porcentaje_descuento", "0.00"),
            ("Subtotal Neto", "subtotal_neto", excel_export.FORMATO_MONEDA),
        ]
    else:
        columnas.append(("Descripción", "descripcion", None))
    columnas += [
        ("Monto Neto (Documento)", "monto_neto", excel_export.FORMATO_MONEDA),
        ("Monto IVA (Documento)", "monto_iva", excel_export.FORMATO_MONEDA),
        ("Monto Total (Documento)", "monto_total", excel_export.FORMATO_MONEDA),
    ]
    wb = excel_export.libro_nuevo()
    excel_export.agregar_hoja_tabla(wb, "Compras", columnas, filas)
    return send_file(
        excel_export.a_bytes(wb),
        as_attachment=True,
        download_name=excel_export.nombre_archivo("compras"),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


def _ejecutar_linea_compra_mssql(conn, folio, fecha, nombre_proveedor, nombre_producto,
                                  cantidad, precio_unitario, estado_oc, id_centro_costo,
                                  id_asiento_existente):
    """Análogo a _ejecutar_linea_venta_mssql, para sp_procesar_compra_externa
    (ver esa función para la explicación del patrón "registrar sin commit" /
    encadenado de asiento por folio)."""
    cur = conn.execute(
        """EXEC dbo.sp_procesar_compra_externa
               @folio_oc = ?, @fecha_emision = ?,
               @nombre_informal_proveedor = ?, @descripcion_libre_item = ?,
               @cantidad = ?, @precio_unitario = ?,
               @estado_oc = ?, @id_centro_costo = ?,
               @id_asiento_existente = ?""",
        (
            folio, fecha, nombre_proveedor, nombre_producto,
            float(cantidad), float(precio_unitario), estado_oc,
            id_centro_costo, id_asiento_existente,
        ),
    )
    fila_asiento = cur.fetchone()
    if fila_asiento and fila_asiento[0]:
        return fila_asiento[0]
    return id_asiento_existente


@app.route("/api/compras", methods=["POST"])
def crear_compra():
    payload = request.get_json(force=True)

    if db.DB_ENGINE == "mssql":
        # En el esquema real una compra es un DOCUMENTO (folio) con una o
        # varias líneas, cada una de un ítem concreto del catálogo (se pasa
        # a sp_procesar_compra_externa, que calcula neto/IVA/total, mueve
        # el kardex si corresponde y genera el asiento contable correcto
        # según cada ítem). Todas las líneas se procesan en UNA sola
        # conexión/transacción: o se registran todas, o no se registra
        # ninguna (atomicidad del documento completo, igual que en un ERP
        # real).
        missing = require_fields(payload, ["folio_oc", "id_tercero", "fecha_emision"])
        if missing:
            return error(missing)
        err = _validar_lineas(payload)
        if err:
            return error(err)

        conn = db.get_conn()
        try:
            proveedor = db.fetch_one_dict(
                conn, "SELECT razon_social FROM tbl_terceros WHERE id_tercero = ?", (payload["id_tercero"],)
            )
            if not proveedor:
                return error("Proveedor no encontrado.")

            # Todas las líneas de este folio se enlazan al MISMO asiento
            # contable (patrón ERP real: un documento = un asiento, con
            # varias líneas) -- ver sp_registrar_asiento_contable. La
            # primera línea crea el asiento (id_asiento_existente = NULL);
            # cada línea siguiente reenvía el id_asiento devuelto por la
            # anterior, para que se le agreguen sus propias líneas contables
            # en vez de crear un asiento nuevo.
            id_asiento_actual = None
            for i, linea in enumerate(payload["lineas"], start=1):
                producto = db.fetch_one_dict(
                    conn, "SELECT nombre FROM tbl_productos_servicios WHERE id_item = ?", (linea["id_item"],)
                )
                if not producto:
                    raise ValueError(f"Línea {i}: producto/servicio no encontrado.")

                id_asiento_actual = _ejecutar_linea_compra_mssql(
                    conn, payload["folio_oc"], payload["fecha_emision"],
                    proveedor["razon_social"], producto["nombre"],
                    linea["cantidad"], linea["precio_unitario"],
                    payload.get("estado_oc", "RECIBIDA"), payload.get("id_centro_costo"),
                    id_asiento_actual,
                )

            # fecha_vencimiento_pago es un dato de ENCABEZADO del documento
            # (no de cada línea), así que se actualiza una sola vez al
            # final, directo sobre la tabla -- mismo patrón que
            # fecha_vencimiento en Ventas.
            if payload.get("fecha_vencimiento_pago"):
                conn.execute(
                    "UPDATE tbl_ordenes_compra SET fecha_vencimiento_pago = ? WHERE folio_oc = ?",
                    (payload["fecha_vencimiento_pago"], payload["folio_oc"]),
                )

            conn.commit()
            resultado = db.fetch_one_dict(
                conn,
                "SELECT id_orden_compra, monto_iva, monto_total FROM tbl_ordenes_compra WHERE folio_oc = ?",
                (payload["folio_oc"],),
            )
        except Exception as exc:
            try:
                conn.rollback()
            except Exception:
                pass  # el SP ya pudo haber hecho su propio ROLLBACK ante el error
            conn.close()
            return error(f"No se pudo registrar la compra: {exc}")
        conn.close()
        return jsonify(resultado), 201

    missing = require_fields(
        payload, ["folio_documento", "id_tercero", "fecha_emision", "descripcion"]
    )
    if missing:
        return error(missing)
    err = _validar_lineas(payload)
    if err:
        return error(err)
    monto_neto = round(
        sum(float(l["cantidad"]) * float(l["precio_unitario"]) for l in payload["lineas"]), 2
    )
    monto_iva = round(monto_neto * IVA_RATE, 2)
    monto_total = round(monto_neto + monto_iva, 2)
    conn = db.get_conn()
    try:
        cur = conn.execute(
            """INSERT INTO tbl_compras_gastos
               (folio_documento, id_tercero, id_centro_costo, fecha_emision,
                descripcion, monto_neto, monto_iva, monto_total, estado_compra)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                payload["folio_documento"],
                payload["id_tercero"],
                payload.get("id_centro_costo"),
                payload["fecha_emision"],
                payload["descripcion"],
                monto_neto,
                monto_iva,
                monto_total,
                payload.get("estado_compra", "RECIBIDA"),
            ),
        )
        conn.commit()
        new_id = cur.lastrowid
    except sqlite3.IntegrityError as exc:
        conn.close()
        return error(f"No se pudo registrar la compra: {exc}")
    conn.close()
    return jsonify({"id_compra": new_id, "monto_iva": monto_iva, "monto_total": monto_total}), 201


# --- Carga masiva de Compras (Fase 5) --------------------------------------
# Mismo modelo que la carga masiva de Ventas (ver esa sección para el
# detalle del patrón "una fila = una línea de un folio" y el encadenado de
# asiento): aquí solo cambian los nombres (Proveedor en vez de Cliente,
# Estado OC en vez de Estado Venta) y el SP que se llama.

_COLUMNAS_PLANTILLA_COMPRAS = [
    ("Folio", "folio_oc", None),
    ("Fecha Emisión", "fecha_emision", None),
    ("Proveedor", "proveedor", None),
    ("Centro de Costo", "centro_costo", None),
    ("Estado", "estado_oc", None),
    ("Producto/Servicio", "producto", None),
    ("Cantidad", "cantidad", "#,##0.0000"),
    ("Precio Unitario", "precio_unitario", excel_export.FORMATO_MONEDA),
]
_EJEMPLO_COMPRAS = {
    "folio_oc": "BORRAR ESTA FILA - EJEMPLO",
    "fecha_emision": "2026-11-01",
    "proveedor": "(debe existir en Terceros, marcado como Proveedor)",
    "centro_costo": "(opcional)",
    "estado_oc": "RECIBIDA",
    "producto": "(debe existir en Productos y Servicios)",
    "cantidad": 1,
    "precio_unitario": 10000,
}
_INSTRUCTIVO_COMPRAS = {
    "titulo": "Instructivo de carga masiva — Compras",
    "secciones": [
        ("Antes de empezar", [
            "Esta plantilla carga compras NUEVAS. Un Folio puede repetirse en varias filas "
            "cuando el documento tiene varios ítems: cada fila es una LÍNEA del documento, "
            "no un documento completo. Todas las filas de un mismo Folio deben tener el "
            "mismo Proveedor y la misma Fecha Emisión (son el mismo documento).",
            "Si el Folio ya existe en el sistema (de una carga o alta anterior), la fila se "
            "rechaza: esta plantilla no sirve para agregar líneas a una compra ya cargada.",
            "La carga es TODO O NADA: si una sola fila de todo el archivo tiene un error, no "
            "se carga ninguna compra (de ningún folio). El reporte muestra todas las filas con "
            "error de una sola vez.",
            "Borra la fila de ejemplo antes de cargar.",
        ]),
        ("Requisitos por columna", [
            "Folio: obligatorio.",
            "Fecha Emisión: obligatoria, formato AAAA-MM-DD (ej. 2026-11-01).",
            "Proveedor: obligatorio. Debe coincidir EXACTAMENTE con la Razón Social de un "
            "tercero ya cargado y marcado como Proveedor (ver pestaña Terceros).",
            "Centro de Costo: opcional. Si se informa, debe coincidir con uno ya cargado.",
            "Estado: opcional (si se deja vacío, queda como RECIBIDA). Valores válidos: "
            "BORRADOR, APROBADA, RECIBIDA, ANULADA.",
            "Producto/Servicio: obligatorio. Debe coincidir EXACTAMENTE con el Nombre de un "
            "ítem ya cargado en Productos y Servicios. Si el ítem es de tipo COMPRADO_REVENTA, "
            "la compra también ingresa la cantidad al kardex de inventario (costo promedio).",
            "Cantidad: obligatoria, mayor a cero.",
            "Precio Unitario: obligatorio, no puede ser negativo.",
        ]),
        ("Lo que no cubre esta plantilla", [
            "No admite descuentos por línea: el sistema calcula el IVA y el total de cada "
            "línea directo desde Cantidad x Precio Unitario.",
            "No admite compra de insumos/materia prima (solo ítems del catálogo de "
            "Productos y Servicios).",
        ]),
    ],
}


@app.route("/api/compras/plantilla-carga", methods=["GET"])
def plantilla_compras():
    contenido = carga_masiva.generar_plantilla(
        "Compras", _COLUMNAS_PLANTILLA_COMPRAS, _EJEMPLO_COMPRAS, _INSTRUCTIVO_COMPRAS
    )
    return send_file(
        contenido, as_attachment=True,
        download_name="plantilla_compras.xlsx",
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


def _fila_a_datos_compra(valores):
    return {
        "folio_oc": carga_masiva.valor_texto(valores, "Folio"),
        "fecha_emision": carga_masiva.valor_texto(valores, "Fecha Emisión"),
        "proveedor": carga_masiva.valor_texto(valores, "Proveedor"),
        "centro_costo": carga_masiva.valor_texto(valores, "Centro de Costo"),
        "estado_oc": carga_masiva.valor_texto(valores, "Estado") or "RECIBIDA",
        "producto": carga_masiva.valor_texto(valores, "Producto/Servicio"),
        "cantidad": carga_masiva.valor_numero(valores, "Cantidad"),
        "precio_unitario": carga_masiva.valor_numero(valores, "Precio Unitario"),
    }


def _validar_fila_compra(conn, datos, vistos):
    if datos["estado_oc"] not in ("BORRADOR", "APROBADA", "RECIBIDA", "ANULADA"):
        return (f"Estado '{datos['estado_oc']}' inválido "
                f"(debe ser BORRADOR, APROBADA, RECIBIDA o ANULADA)")
    if datos["cantidad"] is None or datos["cantidad"] <= 0:
        return "Cantidad debe ser un número mayor a cero"
    if datos["precio_unitario"] is None or datos["precio_unitario"] < 0:
        return "Precio Unitario debe ser un número no negativo"
    try:
        date.fromisoformat(str(datos["fecha_emision"])[:10])
    except ValueError:
        return f"Fecha Emisión '{datos['fecha_emision']}' no es una fecha válida (formato AAAA-MM-DD)"

    id_centro_costo = None
    if datos.get("centro_costo"):
        if db.DB_ENGINE == "mssql":
            cc = db.fetch_one_dict(conn, "SELECT id_centro_costo FROM tbl_centros_costo WHERE nombre_cc = ?", (datos["centro_costo"],))
        else:
            cc = db.fetch_one_dict(conn, "SELECT id_centro_costo FROM tbl_centros_costo WHERE nombre = ?", (datos["centro_costo"],))
        if not cc:
            return f"Centro de Costo '{datos['centro_costo']}' no existe"
        id_centro_costo = cc["id_centro_costo"]
    datos["_id_centro_costo"] = id_centro_costo

    if db.DB_ENGINE == "mssql":
        if not db.fetch_one_dict(conn, "SELECT 1 FROM map_clientes WHERE nombre_informal_excel = ?", (datos["proveedor"],)):
            return f"Proveedor '{datos['proveedor']}' no está registrado en Terceros (como Proveedor)"
        if not db.fetch_one_dict(conn, "SELECT 1 FROM map_productos WHERE descripcion_libre_excel = ?", (datos["producto"],)):
            return f"Producto/Servicio '{datos['producto']}' no está registrado en Productos y Servicios"
        if db.fetch_one_dict(conn, "SELECT 1 FROM tbl_ordenes_compra WHERE folio_oc = ?", (datos["folio_oc"],)):
            if datos["folio_oc"] not in vistos.setdefault("folios_creados_en_este_archivo", set()):
                return f"El folio '{datos['folio_oc']}' ya existe (no se pueden agregar líneas a una compra ya cargada)"
    else:
        tercero = db.fetch_one_dict(conn, "SELECT id_tercero FROM tbl_terceros WHERE razon_social = ?", (datos["proveedor"],))
        if not tercero:
            return f"Proveedor '{datos['proveedor']}' no está registrado en Terceros"
        datos["_id_tercero"] = tercero["id_tercero"]
        if db.fetch_one_dict(conn, "SELECT 1 FROM tbl_compras_gastos WHERE folio_documento = ?", (datos["folio_oc"],)):
            return f"El folio '{datos['folio_oc']}' ya existe"

    folios_vistos = vistos.setdefault("folios", {})
    previo = folios_vistos.get(datos["folio_oc"])
    if previo is None:
        folios_vistos[datos["folio_oc"]] = {"proveedor": datos["proveedor"], "fecha_emision": datos["fecha_emision"]}
        vistos.setdefault("folios_creados_en_este_archivo", set()).add(datos["folio_oc"])
    else:
        if previo["proveedor"] != datos["proveedor"]:
            return f"El folio '{datos['folio_oc']}' ya tiene otro Proveedor en una fila anterior de este archivo"
        if previo["fecha_emision"] != datos["fecha_emision"]:
            return f"El folio '{datos['folio_oc']}' ya tiene otra Fecha Emisión en una fila anterior de este archivo"
        if db.DB_ENGINE != "mssql":
            return f"El folio '{datos['folio_oc']}' está repetido en más de una fila (en SQLite demo cada folio admite una sola línea)"
    return None


@app.route("/api/compras/carga-masiva", methods=["POST"])
def carga_masiva_compras():
    archivo = request.files.get("archivo")
    if not archivo:
        return error("Debes adjuntar un archivo .xlsx")

    estado_folios = {}

    def registrar_fn(conn, datos):
        if db.DB_ENGINE == "mssql":
            id_asiento_actual = estado_folios.get(datos["folio_oc"])
            nuevo_id_asiento = _ejecutar_linea_compra_mssql(
                conn, datos["folio_oc"], datos["fecha_emision"],
                datos["proveedor"], datos["producto"],
                datos["cantidad"], datos["precio_unitario"],
                datos["estado_oc"], datos.get("_id_centro_costo"),
                id_asiento_actual,
            )
            estado_folios[datos["folio_oc"]] = nuevo_id_asiento
            return

        monto_neto = round(float(datos["cantidad"]) * float(datos["precio_unitario"]), 2)
        monto_iva = round(monto_neto * IVA_RATE, 2)
        monto_total = round(monto_neto + monto_iva, 2)
        conn.execute(
            """INSERT INTO tbl_compras_gastos
               (folio_documento, id_tercero, id_centro_costo, fecha_emision,
                descripcion, monto_neto, monto_iva, monto_total, estado_compra)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                datos["folio_oc"], datos["_id_tercero"], datos.get("_id_centro_costo"),
                datos["fecha_emision"], datos["producto"], monto_neto, monto_iva, monto_total,
                datos["estado_oc"],
            ),
        )

    conn = db.get_conn()
    try:
        reporte = carga_masiva.procesar_carga(
            archivo, _COLUMNAS_PLANTILLA_COMPRAS,
            ["folio_oc", "fecha_emision", "proveedor", "producto", "cantidad", "precio_unitario"],
            _fila_a_datos_compra, registrar_fn, conn, validar_fn=_validar_fila_compra,
        )
    finally:
        conn.close()
    return jsonify(reporte)


# ---------------------------------------------------------------------------
# Movimientos de Caja (pestaña Excel "Movimientos_Caja")
# ---------------------------------------------------------------------------

@app.route("/api/catalogos/cuentas-tesoreria", methods=["GET"])
def listar_cuentas_tesoreria():
    """Cuentas de Caja/Banco disponibles para registrar un movimiento.

    En modo real (mssql) son las cuentas imputables bajo "Disponible y
    Equivalentes de Efectivo" (Caja Chica, Banco Principal, Depósitos a
    Plazo) del plan de cuentas. En modo demo (sqlite, que no tiene plan de
    cuentas real) se devuelve una única cuenta genérica -- el campo existe
    igual para que el formulario sea consistente entre ambos modos, pero
    el backend sqlite no la usa para nada contable (ver crear_movimiento_caja).
    """
    if db.DB_ENGINE == "mssql":
        conn = db.get_conn()
        rows = db.fetch_dicts(
            conn,
            """SELECT codigo_cuenta, nombre_cuenta
               FROM cat_plan_cuentas
               WHERE id_cuenta_padre = 111 AND es_imputable = 1
               ORDER BY codigo_cuenta""",
        )
        conn.close()
        return jsonify(rows)
    return jsonify([{"codigo_cuenta": "CAJA-DEMO", "nombre_cuenta": "Caja / Banco (modo demo SQLite)"}])


@app.route("/api/catalogos/plan-cuentas", methods=["GET"])
def listar_plan_cuentas():
    """Plan de cuentas completo (cuentas imputables), para el selector
    manual de cuenta contable en un movimiento de Caja sin Venta/Compra
    asociada (aporte de capital, préstamo recibido, reembolso contra
    boleta -- Flujo de Caja Proyectado, ver Hallazgo correspondiente).
    Solo tiene sentido en modo mssql (el esquema sqlite/demo no tiene un
    plan de cuentas real)."""
    if db.DB_ENGINE != "mssql":
        return jsonify([])
    conn = db.get_conn()
    rows = db.fetch_dicts(
        conn,
        """SELECT id_cuenta, codigo_cuenta, nombre_cuenta, tipo_cuenta
           FROM cat_plan_cuentas
           WHERE es_imputable = 1
           ORDER BY codigo_cuenta""",
    )
    conn.close()
    return jsonify(rows)


# ---------------------------------------------------------------------------
# Plan de Cuentas — mantenedor completo (homologación de plan de cuentas
# para clientes nuevos; ver Instructivo Técnico, sección 8, y el documento
# de plan del proyecto). Distinto de /api/catalogos/plan-cuentas (arriba),
# que solo expone las cuentas imputables para selects de otros formularios.
# Solo tiene sentido en modo mssql: el esquema sqlite/demo no tiene un plan
# de cuentas real.
# ---------------------------------------------------------------------------

TIPOS_CUENTA_PLAN_VALIDOS = ("ACTIVO", "PASIVO", "PATRIMONIO", "INGRESO", "COSTO", "GASTO")
SUBCLASIFICACIONES_RESULTADO_VALIDAS = ("COSTO_VENTA", "GAV", "DEPRECIACION_AMORTIZACION", "FINANCIERO", "IMPUESTO")


def _naturaleza_por_tipo(tipo_cuenta):
    """ACTIVO/COSTO/GASTO son cuentas de naturaleza DEUDORA (aumentan con
    el Debe); PASIVO/PATRIMONIO/INGRESO son ACREEDORA (aumentan con el
    Haber) -- convención estándar de partida doble, igual que el resto del
    plan de cuentas ya cargado (ver crear_modulo_contabilidad_transacciones.sql)."""
    return "DEUDORA" if tipo_cuenta in ("ACTIVO", "COSTO", "GASTO") else "ACREEDORA"


def _nivel_por_codigo(codigo_cuenta):
    """El nivel jerárquico de una cuenta es la cantidad de segmentos de su
    código separados por punto (ej. '5.1.02.001' -> nivel 4), igual
    convención que el plan de cuentas base ya cargado."""
    return len([p for p in codigo_cuenta.split(".") if p != ""])


def _resolver_id_cuenta_padre(conn, codigo_cuenta_padre):
    if not codigo_cuenta_padre:
        return None
    padre = db.fetch_one_dict(conn, "SELECT id_cuenta FROM cat_plan_cuentas WHERE codigo_cuenta = ?", (codigo_cuenta_padre,))
    return padre["id_cuenta"] if padre else None


# Cuentas "reservadas" del sistema: a diferencia del resto del plan de
# cuentas (100% data-driven por tipo_cuenta/id_cuenta asignado en cada
# documento, ver Hallazgo #33), estos 3 stored procedures del motor de
# costeo las referencian de forma DIRECTA -- por id_cuenta fijo (2125,
# 5115) o por codigo_cuenta exacto (5.2.02.001) -- y no de forma genérica.
# Cambiarles el Tipo de cuenta, desactivarlas o eliminarlas podría romper
# esos SPs de forma silenciosa durante la homologación de un cliente
# nuevo. Ver Hallazgo #43 (homologación) e Instructivo Técnico, sección
# "Plan de Cuentas y cuentas reservadas", para el detalle completo.
_CUENTAS_RESERVADAS_POR_ID = {
    2125: (
        "Honorarios Profesionales por Pagar (cuenta clearing de Honorarios "
        "Subcontratados) -- referenciada por id_cuenta fijo en "
        "sp_procesar_transaccion_externa, sp_procesar_etl_fase3, "
        "generalizar_bom_recursos_costeo.sql y sp_cerrar_variacion_honorarios"
    ),
    5115: (
        "Variación de Costeo en Honorarios (contra-cuenta del cierre de "
        "variación de Fase 6) -- referenciada por id_cuenta fijo en "
        "sp_cerrar_variacion_honorarios"
    ),
}
_CODIGO_CUENTA_RESERVADA_CIF = "5.2.02.001"  # "CIF Absorbido", buscada por código exacto en sp_prorratear_cif_periodo

# Cuentas "Default ETL" del Flujo de Caja Proyectado (ver _cargar_cuenta_default
# más abajo en este archivo): cuando un ítem de Productos/Servicios no tiene su
# propia Cuenta de Ingreso / Cuenta de Costo-Gasto asignada, estas 2 cuentas son
# el fallback -- buscadas por codigo_cuenta exacto, igual que CIF. Si se
# desactivan o se eliminan, cualquier ítem sin cuenta propia queda sin cuenta
# resoluble (None), rompiendo silenciosamente el Flujo de Caja/Estado de
# Resultados para esas líneas. Detectado el 2026-12-10 al elegir justo esta
# cuenta como "de bajo riesgo" para una prueba de carga masiva -- ver Hallazgo #46.
_CODIGOS_CUENTA_RESERVADOS_DEFAULT_ETL = {
    "4.1.01.003": "Otros Ingresos Operacionales (Default ETL) -- fallback de Cuenta de Ingreso en _cargar_cuenta_default",
    "6.2.01.005": "Gastos Operacionales Generales (Default ETL) -- fallback de Cuenta de Costo/Gasto en _cargar_cuenta_default",
}


def _motivo_cuenta_reservada(conn, id_cuenta):
    """None si la cuenta no es reservada; si lo es, un texto explicando
    por qué (para el mensaje de error al usuario)."""
    if id_cuenta in _CUENTAS_RESERVADAS_POR_ID:
        return _CUENTAS_RESERVADAS_POR_ID[id_cuenta]
    cif = db.fetch_one_dict(
        conn, "SELECT id_cuenta FROM cat_plan_cuentas WHERE codigo_cuenta = ?", (_CODIGO_CUENTA_RESERVADA_CIF,)
    )
    if cif and cif["id_cuenta"] == id_cuenta:
        return (
            "CIF Absorbido (contra-cuenta de la absorción de Costos Indirectos de "
            "Fabricación) -- referenciada por codigo_cuenta exacto en sp_prorratear_cif_periodo"
        )
    for codigo, motivo in _CODIGOS_CUENTA_RESERVADOS_DEFAULT_ETL.items():
        fila = db.fetch_one_dict(conn, "SELECT id_cuenta FROM cat_plan_cuentas WHERE codigo_cuenta = ?", (codigo,))
        if fila and fila["id_cuenta"] == id_cuenta:
            return motivo
    return None


def _validar_payload_plan_cuentas(datos):
    """Validaciones de negocio compartidas por el alta individual, la
    edición y la carga masiva (upsert) de una cuenta del Plan de Cuentas."""
    tipo_cuenta = datos.get("tipo_cuenta")
    if tipo_cuenta not in TIPOS_CUENTA_PLAN_VALIDOS:
        return f"Tipo de cuenta inválido: '{tipo_cuenta}' (debe ser uno de {', '.join(TIPOS_CUENTA_PLAN_VALIDOS)})"
    subclas = datos.get("subclasificacion_resultado")
    if subclas and subclas not in SUBCLASIFICACIONES_RESULTADO_VALIDAS:
        return (
            f"Subclasificación de resultado inválida: '{subclas}' (debe ser una de "
            f"{', '.join(SUBCLASIFICACIONES_RESULTADO_VALIDAS)} o vacío)"
        )
    if subclas and tipo_cuenta not in ("COSTO", "GASTO"):
        return "Subclasificación de resultado solo aplica a cuentas de tipo COSTO o GASTO"
    if datos.get("es_costo_variable") and tipo_cuenta not in ("COSTO", "GASTO"):
        return "Costo variable solo aplica a cuentas de tipo COSTO o GASTO"
    return None


def _obtener_plan_cuentas():
    if db.DB_ENGINE != "mssql":
        return []
    conn = db.get_conn()
    rows = db.fetch_dicts(
        conn,
        """SELECT cp.id_cuenta, cp.codigo_cuenta, cp.nombre_cuenta, cp.nivel,
                  cp.id_cuenta_padre, padre.codigo_cuenta AS codigo_cuenta_padre,
                  cp.naturaleza, cp.tipo_cuenta, cp.es_imputable, cp.estado_activo,
                  cp.clasificacion_corriente, cp.subclasificacion_resultado, cp.es_costo_variable
           FROM cat_plan_cuentas cp
           LEFT JOIN cat_plan_cuentas padre ON padre.id_cuenta = cp.id_cuenta_padre
           ORDER BY cp.codigo_cuenta""",
    )
    conn.close()
    return rows


@app.route("/api/plan-cuentas", methods=["GET"])
def listar_plan_cuentas_completo():
    return jsonify(_obtener_plan_cuentas())


@app.route("/api/plan-cuentas/export", methods=["GET"])
def exportar_plan_cuentas():
    filas = []
    for r in _obtener_plan_cuentas():
        fila = dict(r)
        fila["es_imputable"] = "Sí" if fila.get("es_imputable") else "No"
        fila["estado_activo"] = "Sí" if fila.get("estado_activo") else "No"
        fila["es_costo_variable"] = "Sí" if fila.get("es_costo_variable") else "No"
        cc = fila.get("clasificacion_corriente")
        fila["clasificacion_corriente"] = "Sí" if cc else ("No" if cc is not None else "")
        filas.append(fila)

    columnas = [
        ("Código", "codigo_cuenta", None),
        ("Nombre", "nombre_cuenta", None),
        ("Código cuenta padre", "codigo_cuenta_padre", None),
        ("Tipo de cuenta", "tipo_cuenta", None),
        ("Imputable", "es_imputable", None),
        ("Activa", "estado_activo", None),
        ("Clasificación corriente", "clasificacion_corriente", None),
        ("Subclasificación resultado", "subclasificacion_resultado", None),
        ("Costo variable", "es_costo_variable", None),
    ]
    wb = excel_export.libro_nuevo()
    excel_export.agregar_hoja_tabla(wb, "Plan de Cuentas", columnas, filas)
    return send_file(
        excel_export.a_bytes(wb),
        as_attachment=True,
        download_name=excel_export.nombre_archivo("plan_cuentas"),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


def _registrar_cuenta_plan(conn, datos):
    """Inserta una cuenta nueva. NO hace commit (ver nota en
    _registrar_tercero). id_cuenta se asigna con el mismo patrón MAX+1 que
    usan los scripts de /sql (no es IDENTITY, ver
    crear_modulo_contabilidad_transacciones.sql)."""
    new_id = db.next_id(conn, "cat_plan_cuentas", "id_cuenta")
    id_cuenta_padre = _resolver_id_cuenta_padre(conn, datos.get("codigo_cuenta_padre"))
    tipo_cuenta = datos["tipo_cuenta"]
    conn.execute(
        """INSERT INTO cat_plan_cuentas
               (id_cuenta, codigo_cuenta, nombre_cuenta, nivel, id_cuenta_padre,
                naturaleza, tipo_cuenta, es_imputable, estado_activo,
                subclasificacion_resultado, es_costo_variable)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            new_id, datos["codigo_cuenta"], datos["nombre_cuenta"],
            _nivel_por_codigo(datos["codigo_cuenta"]), id_cuenta_padre,
            _naturaleza_por_tipo(tipo_cuenta), tipo_cuenta,
            1 if datos.get("es_imputable", True) else 0,
            1 if datos.get("estado_activo", True) else 0,
            datos.get("subclasificacion_resultado"),
            1 if datos.get("es_costo_variable") else 0,
        ),
    )
    return new_id


@app.route("/api/plan-cuentas", methods=["POST"])
def crear_cuenta_plan():
    if db.DB_ENGINE != "mssql":
        return error("El Plan de Cuentas solo existe en modo SQL Server (mssql)")
    payload = request.get_json(force=True)
    missing = require_fields(payload, ["codigo_cuenta", "nombre_cuenta", "tipo_cuenta"])
    if missing:
        return error(missing)
    payload["tipo_cuenta"] = (payload.get("tipo_cuenta") or "").upper()
    payload["subclasificacion_resultado"] = (payload.get("subclasificacion_resultado") or "").upper() or None
    motivo = _validar_payload_plan_cuentas(payload)
    if motivo:
        return error(motivo)
    conn = db.get_conn()
    try:
        if db.fetch_one_dict(conn, "SELECT 1 FROM cat_plan_cuentas WHERE codigo_cuenta = ?", (payload["codigo_cuenta"],)):
            conn.close()
            return error(f"Ya existe una cuenta con el código '{payload['codigo_cuenta']}'")
        new_id = _registrar_cuenta_plan(conn, payload)
        conn.commit()
    except Exception as exc:
        conn.rollback()
        conn.close()
        return error(f"No se pudo crear la cuenta: {exc}")
    conn.close()
    return jsonify({"id_cuenta": new_id}), 201


@app.route("/api/plan-cuentas/<int:id_cuenta>", methods=["PUT"])
def editar_cuenta_plan(id_cuenta):
    if db.DB_ENGINE != "mssql":
        return error("El Plan de Cuentas solo existe en modo SQL Server (mssql)")
    payload = request.get_json(force=True)
    missing = require_fields(payload, ["nombre_cuenta", "tipo_cuenta"])
    if missing:
        return error(missing)
    payload["tipo_cuenta"] = (payload.get("tipo_cuenta") or "").upper()
    payload["subclasificacion_resultado"] = (payload.get("subclasificacion_resultado") or "").upper() or None
    motivo = _validar_payload_plan_cuentas(payload)
    if motivo:
        return error(motivo)
    conn = db.get_conn()
    try:
        actual = db.fetch_one_dict(conn, "SELECT tipo_cuenta FROM cat_plan_cuentas WHERE id_cuenta = ?", (id_cuenta,))
        if not actual:
            conn.close()
            return error("Cuenta no encontrada", 404)
        if actual["tipo_cuenta"] != payload["tipo_cuenta"]:
            motivo_reservada = _motivo_cuenta_reservada(conn, id_cuenta)
            if motivo_reservada:
                conn.close()
                return error(
                    f"Esta es una cuenta reservada del sistema ({motivo_reservada}): no se puede cambiar "
                    f"su Tipo de cuenta en ningún caso, tenga o no movimientos todavía."
                )
            tiene_movimientos = db.fetch_one_dict(
                conn, "SELECT 1 FROM tbl_asientos_detalle WHERE id_cuenta = ?", (id_cuenta,)
            )
            if tiene_movimientos:
                conn.close()
                return error(
                    "Esta cuenta ya tiene movimientos contables reales: no se puede cambiar su Tipo de "
                    "cuenta (distorsionaría el Estado de Resultados/Balance General histórico). Si el tipo "
                    "está mal, crea una cuenta nueva y desactiva esta."
                )
        if not payload.get("estado_activo", True):
            motivo_reservada = _motivo_cuenta_reservada(conn, id_cuenta)
            if motivo_reservada:
                conn.close()
                return error(
                    f"Esta es una cuenta reservada del sistema ({motivo_reservada}): no se puede "
                    f"desactivar (el resto del motor contable no verifica 'Activa', así que desactivarla "
                    f"no detiene su uso interno, solo la ocultaría confusamente de los selects)."
                )
        id_cuenta_padre = _resolver_id_cuenta_padre(conn, payload.get("codigo_cuenta_padre"))
        conn.execute(
            """UPDATE cat_plan_cuentas
               SET nombre_cuenta = ?, id_cuenta_padre = ?, tipo_cuenta = ?, naturaleza = ?,
                   es_imputable = ?, estado_activo = ?, subclasificacion_resultado = ?, es_costo_variable = ?
               WHERE id_cuenta = ?""",
            (
                payload["nombre_cuenta"], id_cuenta_padre, payload["tipo_cuenta"],
                _naturaleza_por_tipo(payload["tipo_cuenta"]),
                1 if payload.get("es_imputable", True) else 0,
                1 if payload.get("estado_activo", True) else 0,
                payload.get("subclasificacion_resultado"),
                1 if payload.get("es_costo_variable") else 0,
                id_cuenta,
            ),
        )
        conn.commit()
    except Exception as exc:
        conn.rollback()
        conn.close()
        return error(f"No se pudo editar la cuenta: {exc}")
    conn.close()
    return jsonify({"ok": True})


@app.route("/api/plan-cuentas/<int:id_cuenta>", methods=["DELETE"])
def desactivar_cuenta_plan(id_cuenta):
    """Igual que el resto del proyecto (ver Hallazgo #13): nunca se borra
    físicamente una cuenta con historia. Solo se elimina de verdad si no
    tiene cuentas hijas ni movimientos contables reales (ej. una cuenta
    creada por error el mismo día) -- en cualquier otro caso, se desactiva
    (estado_activo = 0), que es lo que corresponde para una cuenta base del
    plan de cuentas estándar que un cliente no usa."""
    if db.DB_ENGINE != "mssql":
        return error("El Plan de Cuentas solo existe en modo SQL Server (mssql)")
    conn = db.get_conn()
    try:
        motivo_reservada = _motivo_cuenta_reservada(conn, id_cuenta)
        if motivo_reservada:
            conn.close()
            return error(
                f"Esta es una cuenta reservada del sistema ({motivo_reservada}): no se puede desactivar "
                f"ni eliminar, tenga o no movimientos todavía. Ver Instructivo Técnico, sección 'Plan de "
                f"Cuentas y cuentas reservadas'."
            )
        tiene_hijos = db.fetch_one_dict(conn, "SELECT 1 FROM cat_plan_cuentas WHERE id_cuenta_padre = ?", (id_cuenta,))
        tiene_movimientos = db.fetch_one_dict(conn, "SELECT 1 FROM tbl_asientos_detalle WHERE id_cuenta = ?", (id_cuenta,))
        if not tiene_hijos and not tiene_movimientos:
            conn.execute("DELETE FROM cat_plan_cuentas WHERE id_cuenta = ?", (id_cuenta,))
            accion = "eliminada"
        else:
            conn.execute("UPDATE cat_plan_cuentas SET estado_activo = 0 WHERE id_cuenta = ?", (id_cuenta,))
            accion = "desactivada"
        conn.commit()
    except Exception as exc:
        conn.rollback()
        conn.close()
        return error(f"No se pudo desactivar/eliminar la cuenta: {exc}")
    conn.close()
    return jsonify({"ok": True, "accion": accion})


@app.route("/api/plan-cuentas/desactivar-masivo", methods=["POST"])
def desactivar_plan_cuentas_masivo():
    """A diferencia del resto de catálogos, no puede delegar ciegamente en
    el helper genérico _desactivar_masivo: primero hay que descartar que
    alguno de los ids seleccionados sea una cuenta reservada del sistema
    (ver _motivo_cuenta_reservada) -- todo o nada, igual que el resto de
    las validaciones conservadoras del proyecto."""
    if db.DB_ENGINE != "mssql":
        return error("El Plan de Cuentas solo existe en modo SQL Server (mssql)")
    payload = request.get_json(force=True) or {}
    ids = payload.get("ids") or []
    conn = db.get_conn()
    try:
        for id_cuenta in ids:
            motivo_reservada = _motivo_cuenta_reservada(conn, id_cuenta)
            if motivo_reservada:
                conn.close()
                return error(
                    f"La selección incluye una cuenta reservada del sistema (id {id_cuenta}: "
                    f"{motivo_reservada}), que no se puede desactivar. No se desactivó ninguna cuenta de "
                    f"la selección."
                )
    finally:
        conn.close()
    return _desactivar_masivo("cat_plan_cuentas", "id_cuenta", "estado_activo")


_COLUMNAS_PLANTILLA_PLAN_CUENTAS = [
    ("Código", "codigo_cuenta", None),
    ("Nombre", "nombre_cuenta", None),
    ("Código cuenta padre", "codigo_cuenta_padre", None),
    ("Tipo de cuenta", "tipo_cuenta", None),
    ("Imputable", "es_imputable", None),
    ("Activa", "estado_activo", None),
    ("Subclasificación resultado", "subclasificacion_resultado", None),
    ("Costo variable", "es_costo_variable", None),
]
_EJEMPLO_PLAN_CUENTAS = {
    "codigo_cuenta": "5.1.02.001",
    "nombre_cuenta": "BORRAR ESTA FILA - EJEMPLO",
    "codigo_cuenta_padre": "5.1.02",
    "tipo_cuenta": "COSTO",
    "es_imputable": "Sí",
    "estado_activo": "Sí",
    "subclasificacion_resultado": "COSTO_VENTA",
    "es_costo_variable": "Sí",
}
_INSTRUCTIVO_PLAN_CUENTAS = {
    "titulo": "Instructivo de carga masiva — Plan de Cuentas",
    "secciones": [
        ("Antes de empezar", [
            "Esta plantilla sirve tanto para CREAR cuentas nuevas como para ACTUALIZAR cuentas ya "
            "cargadas (upsert por Código): si el Código ya existe, se actualiza esa cuenta; si no existe, "
            "se crea una nueva. Es la forma recomendada de hacer la homologación de plan de cuentas para "
            "un cliente nuevo: exporta el plan base ya cargado (botón \"Descargar Excel\"), ajusta Tipo de "
            "cuenta / Subclasificación / Costo variable / Activa fila por fila en Excel, y sube el archivo "
            "editado aquí.",
            "Borra la fila de ejemplo (\"BORRAR ESTA FILA - EJEMPLO\") antes de cargar, o agrega tus filas "
            "debajo de ella y bórrala al final.",
            "La carga es TODO O NADA: si una sola fila del archivo tiene un error, NO se carga ninguna.",
        ]),
        ("Requisitos por columna", [
            "Código: obligatorio. Formato jerárquico con puntos (ej. '5.1.02.001'), igual que el resto del "
            "plan de cuentas ya cargado.",
            "Nombre: obligatorio.",
            "Código cuenta padre: opcional. Debe ser el Código de otra cuenta ya existente (o incluida más "
            "arriba en este mismo archivo).",
            "Tipo de cuenta: obligatorio. Uno de: ACTIVO, PASIVO, PATRIMONIO, INGRESO, COSTO, GASTO.",
            "Imputable: Sí/No (vacío = Sí). Una cuenta NO imputable es solo de agrupación (no recibe "
            "asientos directamente).",
            "Activa: Sí/No (vacío = Sí).",
            "Subclasificación resultado: solo para cuentas COSTO o GASTO. Uno de: COSTO_VENTA, GAV, "
            "DEPRECIACION_AMORTIZACION, FINANCIERO, IMPUESTO, o vacío.",
            "Costo variable: Sí/No (vacío = No). Solo aplica a cuentas COSTO o GASTO. Afecta la proyección "
            "de Costos Variables del Flujo de Caja (Fase C).",
        ]),
        ("Importante: cuentas con movimientos ya registrados", [
            "No se puede cambiar el Tipo de cuenta de una cuenta que YA tiene asientos contables reales "
            "(distorsionaría el Estado de Resultados/Balance General histórico) -- esa fila se rechaza con "
            "un error explícito. El resto de los campos (Nombre, Imputable, Activa, Subclasificación, Costo "
            "variable) sí se puede actualizar siempre.",
        ]),
    ],
}


@app.route("/api/plan-cuentas/plantilla-carga", methods=["GET"])
def plantilla_plan_cuentas():
    contenido = carga_masiva.generar_plantilla(
        "Plan de Cuentas", _COLUMNAS_PLANTILLA_PLAN_CUENTAS, _EJEMPLO_PLAN_CUENTAS, _INSTRUCTIVO_PLAN_CUENTAS,
    )
    return send_file(
        contenido, as_attachment=True,
        download_name="plantilla_plan_cuentas.xlsx",
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


def _valor_bool_con_default(valores, encabezado, default):
    """Como carga_masiva.valor_bool, pero una celda vacía/ausente respeta
    el default documentado en el Instructivo (Sí para Imputable/Activa, No
    para Costo variable) en vez de caer siempre a False -- valor_bool por
    sí solo trata un campo vacío como 'checkbox sin marcar' (False), lo que
    aquí desactivaría/dejaría-no-imputable por error cualquier fila donde
    el usuario simplemente dejó la celda en blanco esperando el default."""
    raw = valores.get(encabezado)
    if raw is None or str(raw).strip() == "":
        return default
    return carga_masiva.valor_bool(valores, encabezado)


def _validar_fila_plan_cuentas(conn, datos, vistos):
    codigo = datos["codigo_cuenta"]
    codigos_vistos = vistos.setdefault("codigos", set())
    if codigo in codigos_vistos:
        return f"El Código '{codigo}' está repetido en más de una fila de este archivo"
    codigos_vistos.add(codigo)

    motivo = _validar_payload_plan_cuentas(datos)
    if motivo:
        return motivo

    existente = db.fetch_one_dict(
        conn, "SELECT id_cuenta, tipo_cuenta FROM cat_plan_cuentas WHERE codigo_cuenta = ?", (codigo,)
    )
    if existente:
        motivo_reservada = _motivo_cuenta_reservada(conn, existente["id_cuenta"])
        if motivo_reservada and existente["tipo_cuenta"] != datos["tipo_cuenta"]:
            return (
                f"La cuenta '{codigo}' es una cuenta reservada del sistema ({motivo_reservada}): no se "
                f"puede cambiar su Tipo de cuenta en ningún caso"
            )
        if motivo_reservada and not datos.get("estado_activo", True):
            return (
                f"La cuenta '{codigo}' es una cuenta reservada del sistema ({motivo_reservada}): no se "
                f"puede desactivar (columna Activa = No)"
            )
        if not motivo_reservada and existente["tipo_cuenta"] != datos["tipo_cuenta"]:
            tiene_movimientos = db.fetch_one_dict(
                conn, "SELECT 1 FROM tbl_asientos_detalle WHERE id_cuenta = ?", (existente["id_cuenta"],)
            )
            if tiene_movimientos:
                return (
                    f"La cuenta '{codigo}' ya tiene movimientos contables reales: no se puede cambiar su "
                    f"Tipo de cuenta de '{existente['tipo_cuenta']}' a '{datos['tipo_cuenta']}'"
                )

    padre_codigo = datos.get("codigo_cuenta_padre")
    if padre_codigo:
        padre = db.fetch_one_dict(conn, "SELECT 1 FROM cat_plan_cuentas WHERE codigo_cuenta = ?", (padre_codigo,))
        if not padre and padre_codigo not in codigos_vistos:
            return (
                f"El Código cuenta padre '{padre_codigo}' no existe (ni en la base ya cargada ni en una "
                f"fila anterior de este archivo)"
            )
    return None


def _registrar_fila_plan_cuentas(conn, datos):
    """Upsert por codigo_cuenta: actualiza la cuenta si el Código ya existe,
    la crea si no -- a diferencia del resto de catálogos (solo alta), porque
    el caso de uso principal de esta carga masiva es la HOMOLOGACIÓN de un
    plan de cuentas ya cargado (editar la clasificación de muchas cuentas a
    la vez), no solo dar de alta cuentas nuevas. Ver Instructivo Técnico,
    sección 8."""
    existente = db.fetch_one_dict(conn, "SELECT id_cuenta FROM cat_plan_cuentas WHERE codigo_cuenta = ?", (datos["codigo_cuenta"],))
    if existente:
        id_cuenta_padre = _resolver_id_cuenta_padre(conn, datos.get("codigo_cuenta_padre"))
        conn.execute(
            """UPDATE cat_plan_cuentas
               SET nombre_cuenta = ?, id_cuenta_padre = ?, tipo_cuenta = ?, naturaleza = ?,
                   es_imputable = ?, estado_activo = ?, subclasificacion_resultado = ?, es_costo_variable = ?
               WHERE id_cuenta = ?""",
            (
                datos["nombre_cuenta"], id_cuenta_padre, datos["tipo_cuenta"],
                _naturaleza_por_tipo(datos["tipo_cuenta"]),
                1 if datos.get("es_imputable", True) else 0,
                1 if datos.get("estado_activo", True) else 0,
                datos.get("subclasificacion_resultado"),
                1 if datos.get("es_costo_variable") else 0,
                existente["id_cuenta"],
            ),
        )
    else:
        _registrar_cuenta_plan(conn, datos)


@app.route("/api/plan-cuentas/carga-masiva", methods=["POST"])
def carga_masiva_plan_cuentas():
    if db.DB_ENGINE != "mssql":
        return error("El Plan de Cuentas solo existe en modo SQL Server (mssql)")
    archivo = request.files.get("archivo")
    if not archivo:
        return error("Debes adjuntar un archivo .xlsx")

    def fila_a_datos(valores):
        return {
            "codigo_cuenta": carga_masiva.valor_texto(valores, "Código"),
            "nombre_cuenta": carga_masiva.valor_texto(valores, "Nombre"),
            "codigo_cuenta_padre": carga_masiva.valor_texto(valores, "Código cuenta padre"),
            "tipo_cuenta": (carga_masiva.valor_texto(valores, "Tipo de cuenta") or "").upper() or None,
            "es_imputable": _valor_bool_con_default(valores, "Imputable", True),
            "estado_activo": _valor_bool_con_default(valores, "Activa", True),
            "subclasificacion_resultado": (carga_masiva.valor_texto(valores, "Subclasificación resultado") or "").upper() or None,
            "es_costo_variable": _valor_bool_con_default(valores, "Costo variable", False),
        }

    conn = db.get_conn()
    try:
        reporte = carga_masiva.procesar_carga(
            archivo, _COLUMNAS_PLANTILLA_PLAN_CUENTAS, ["codigo_cuenta", "nombre_cuenta", "tipo_cuenta"],
            fila_a_datos, _registrar_fila_plan_cuentas, conn, validar_fn=_validar_fila_plan_cuentas,
        )
    finally:
        conn.close()
    return jsonify(reporte)


def _obtener_caja(limite=None):
    """Factorizado para que lo use tanto el endpoint JSON (listar_caja,
    con el límite de 200 que ya tenía la UI) como el de exportación (sin
    límite, para que el Excel traiga todos los movimientos)."""
    conn = db.get_conn()
    if db.DB_ENGINE == "mssql":
        sql = """SELECT m.id_movimiento, m.fecha_movimiento, m.tipo_flujo, m.monto_absoluto, m.glosa_movimiento,
                         cp.nombre_cuenta AS cuenta_tesoreria, t.razon_social AS tercero, c.nombre_cc AS centro_costo
                  FROM tbl_movimientos_caja m
                  LEFT JOIN cat_plan_cuentas cp ON cp.id_cuenta = m.id_cuenta_bancaria
                  LEFT JOIN tbl_terceros t ON t.id_tercero = m.id_tercero
                  LEFT JOIN tbl_centros_costo c ON c.id_centro_costo = m.id_centro_costo
                  ORDER BY m.fecha_movimiento DESC, m.id_movimiento DESC"""
        if limite:
            sql += " OFFSET 0 ROWS FETCH NEXT ? ROWS ONLY"
            rows = db.fetch_dicts(conn, sql, (limite,))
        else:
            rows = db.fetch_dicts(conn, sql)
    else:
        sql = """SELECT m.*, t.razon_social AS tercero, c.nombre AS centro_costo
                  FROM tbl_movimientos_caja m
                  LEFT JOIN tbl_terceros t ON t.id_tercero = m.id_tercero
                  LEFT JOIN tbl_centros_costo c ON c.id_centro_costo = m.id_centro_costo
                  ORDER BY m.fecha_movimiento DESC, m.id_movimiento DESC"""
        if limite:
            sql += f" LIMIT {int(limite)}"
        rows = rows_to_dicts(conn.execute(sql).fetchall())
    conn.close()
    return rows


@app.route("/api/caja", methods=["GET"])
def listar_caja():
    return jsonify(_obtener_caja(limite=200))


@app.route("/api/caja/export", methods=["GET"])
def exportar_caja():
    filas = _obtener_caja()
    columnas = [
        ("Fecha", "fecha_movimiento", None),
        ("Tipo", "tipo_flujo", None),
        ("Monto", "monto_absoluto", excel_export.FORMATO_MONEDA),
        ("Glosa", "glosa_movimiento", None),
    ]
    if db.DB_ENGINE == "mssql":
        columnas.append(("Cuenta Tesorería", "cuenta_tesoreria", None))
    columnas += [("Tercero", "tercero", None), ("Centro de Costo", "centro_costo", None)]

    wb = excel_export.libro_nuevo()
    excel_export.agregar_hoja_tabla(wb, "Caja", columnas, filas)
    return send_file(
        excel_export.a_bytes(wb),
        as_attachment=True,
        download_name=excel_export.nombre_archivo("caja"),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


def _ejecutar_movimiento_caja_mssql(conn, fecha, tipo_flujo, monto, glosa,
                                     codigo_cuenta_origen, codigo_cuenta_destino,
                                     nombre_tercero, id_centro_costo):
    """Ejecuta sp_procesar_movimiento_caja_externo para UN movimiento. NO
    hace commit (ver _ejecutar_linea_venta_mssql para la explicación del
    patrón). A diferencia de Ventas/Compras, un movimiento de Caja es
    siempre independiente (no hay folio ni encadenado de asiento entre
    filas), así que no hace falta devolver/recibir estado entre llamadas.
    Devuelve una tupla (id_movimiento, id_asiento): id_asiento es el
    asiento contable generado por el SP (antes se descartaba) -- se
    persiste en tbl_movimientos_caja.id_asiento para poder ubicarlo
    después de forma confiable (ver sql/fix_movimientos_caja_id_asiento.sql
    y Hallazgo #36: corrección del asiento de pago de cuota de crédito)."""
    cur = conn.execute(
        """EXEC dbo.sp_procesar_movimiento_caja_externo
               @fecha_movimiento = ?, @tipo_flujo = ?, @monto_absoluto = ?,
               @glosa_movimiento = ?, @codigo_cuenta_origen = ?, @codigo_cuenta_destino = ?,
               @nombre_informal_tercero = ?, @id_centro_costo = ?""",
        (
            fecha, tipo_flujo, float(monto), glosa, codigo_cuenta_origen,
            codigo_cuenta_destino, nombre_tercero, id_centro_costo,
        ),
    )
    fila = cur.fetchone()
    if not fila:
        return None, None
    id_movimiento, id_asiento = fila[0], fila[1]
    if id_movimiento is not None and id_asiento is not None:
        conn.execute(
            "UPDATE tbl_movimientos_caja SET id_asiento = ? WHERE id_movimiento = ?",
            (id_asiento, id_movimiento),
        )
    return id_movimiento, id_asiento


@app.route("/api/caja", methods=["POST"])
def crear_movimiento_caja():
    payload = request.get_json(force=True)
    missing = require_fields(payload, ["fecha_movimiento", "tipo_flujo", "monto_absoluto", "glosa_movimiento"])
    if missing:
        return error(missing)
    if payload["tipo_flujo"] not in ("INGRESO", "EGRESO", "TRASPASO"):
        return error("tipo_flujo inválido")

    if db.DB_ENGINE == "mssql":
        missing_mssql = require_fields(payload, ["codigo_cuenta_origen"])
        if missing_mssql:
            return error(missing_mssql)
        if payload["tipo_flujo"] == "TRASPASO" and not payload.get("codigo_cuenta_destino"):
            return error("Un traspaso requiere indicar la cuenta de destino.")

        conn = db.get_conn()
        try:
            nombre_tercero = None
            if payload.get("id_tercero"):
                tercero = db.fetch_one_dict(
                    conn, "SELECT razon_social FROM tbl_terceros WHERE id_tercero = ?", (payload["id_tercero"],)
                )
                if not tercero:
                    raise ValueError("Tercero no encontrado.")
                nombre_tercero = tercero["razon_social"]

            id_movimiento, _id_asiento = _ejecutar_movimiento_caja_mssql(
                conn, payload["fecha_movimiento"], payload["tipo_flujo"], payload["monto_absoluto"],
                payload["glosa_movimiento"], payload["codigo_cuenta_origen"],
                payload.get("codigo_cuenta_destino"), nombre_tercero, payload.get("id_centro_costo"),
            )
            # Flujo de Caja Proyectado: cuenta contable manual, solo para
            # movimientos que NO van a vincularse a una Venta/Compra (ej.
            # aporte de capital, préstamo recibido, reembolso contra
            # boleta) -- ver sql/flujo_caja_cuenta_manual_movimiento.sql.
            if payload.get("id_cuenta_contable"):
                conn.execute(
                    "UPDATE tbl_movimientos_caja SET id_cuenta_contable = ? WHERE id_movimiento = ?",
                    (payload["id_cuenta_contable"], id_movimiento),
                )
            conn.commit()
        except Exception as exc:
            try:
                conn.rollback()
            except Exception:
                pass
            conn.close()
            return error(f"No se pudo registrar el movimiento: {exc}")
        conn.close()
        return jsonify({"id_movimiento": id_movimiento}), 201

    conn = db.get_conn()
    try:
        cur = conn.execute(
            """INSERT INTO tbl_movimientos_caja
               (fecha_movimiento, tipo_flujo, monto_absoluto, glosa_movimiento, id_tercero, id_centro_costo)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (
                payload["fecha_movimiento"],
                payload["tipo_flujo"],
                float(payload["monto_absoluto"]),
                payload["glosa_movimiento"],
                payload.get("id_tercero"),
                payload.get("id_centro_costo"),
            ),
        )
        conn.commit()
        new_id = cur.lastrowid
    except sqlite3.IntegrityError as exc:
        conn.close()
        return error(f"No se pudo registrar el movimiento: {exc}")
    conn.close()
    return jsonify({"id_movimiento": new_id}), 201


# --- Flujo de Caja Proyectado -- Fase A: Cuentas por Cobrar/Pagar y --------
# aplicaciones de pago (cash application). Disponible solo en modo mssql:
# las tablas/vistas nuevas (tbl_aplicaciones_pago, vw_cuentas_por_cobrar,
# vw_cuentas_por_pagar, vw_movimientos_caja_saldo_aplicacion) solo existen
# en el esquema real -- el esquema sqlite (demo) nunca tuvo
# tbl_ordenes_compra/tbl_ventas_devengadas, así que esta funcionalidad no
# tiene sentido ahí (mismo criterio que los Informes, ver Hallazgo #10 del
# plan del proyecto).

def _requiere_mssql():
    """Devuelve una respuesta de error si no estamos en modo mssql, o None
    si se puede continuar. Usar como: `err = _requiere_mssql(); if err: return err`."""
    if db.DB_ENGINE != "mssql":
        return error("Esta funcionalidad (Flujo de Caja Proyectado) solo está disponible en modo mssql.", 501)
    return None


@app.route("/api/cuentas-por-cobrar", methods=["GET"])
def listar_cuentas_por_cobrar():
    err = _requiere_mssql()
    if err:
        return err
    solo_pendientes = request.args.get("solo_pendientes", "true").lower() != "false"
    conn = db.get_conn()
    sql = """SELECT v.id_venta_devengada, v.folio_factura, v.id_tercero, t.razon_social AS tercero,
                     v.fecha_emision, v.fecha_vencimiento, v.monto_total, v.monto_aplicado,
                     v.saldo_pendiente, v.estado_pago, v.id_centro_costo, c.nombre_cc AS centro_costo
              FROM vw_cuentas_por_cobrar v
              LEFT JOIN tbl_terceros t ON t.id_tercero = v.id_tercero
              LEFT JOIN tbl_centros_costo c ON c.id_centro_costo = v.id_centro_costo"""
    if solo_pendientes:
        sql += " WHERE v.estado_pago <> 'PAGADO'"
    sql += " ORDER BY v.fecha_vencimiento ASC, v.id_venta_devengada ASC"
    rows = db.fetch_dicts(conn, sql)
    conn.close()
    return jsonify(rows)


@app.route("/api/cuentas-por-pagar", methods=["GET"])
def listar_cuentas_por_pagar():
    err = _requiere_mssql()
    if err:
        return err
    solo_pendientes = request.args.get("solo_pendientes", "true").lower() != "false"
    conn = db.get_conn()
    sql = """SELECT c.id_orden_compra, c.folio_oc, c.id_tercero, t.razon_social AS tercero,
                     c.fecha_emision, c.fecha_vencimiento_pago, c.monto_total, c.monto_aplicado,
                     c.saldo_pendiente, c.estado_pago, c.id_centro_costo, cc.nombre_cc AS centro_costo
              FROM vw_cuentas_por_pagar c
              LEFT JOIN tbl_terceros t ON t.id_tercero = c.id_tercero
              LEFT JOIN tbl_centros_costo cc ON cc.id_centro_costo = c.id_centro_costo"""
    if solo_pendientes:
        sql += " WHERE c.estado_pago <> 'PAGADO'"
    sql += " ORDER BY c.fecha_vencimiento_pago ASC, c.id_orden_compra ASC"
    rows = db.fetch_dicts(conn, sql)
    conn.close()
    return jsonify(rows)


@app.route("/api/caja/aplicables", methods=["GET"])
def listar_caja_aplicables():
    """Movimientos de Caja con saldo disponible para aplicar contra un
    documento (saldo_disponible > 0), opcionalmente filtrados por
    tipo_flujo (INGRESO para aplicar a Ventas, EGRESO para Compras)."""
    err = _requiere_mssql()
    if err:
        return err
    tipo_flujo = request.args.get("tipo_flujo")
    conn = db.get_conn()
    sql = """SELECT s.id_movimiento, s.fecha_movimiento, s.tipo_flujo, s.id_tercero,
                     t.razon_social AS tercero, s.monto_absoluto, s.monto_aplicado, s.monto_disponible
              FROM vw_movimientos_caja_saldo_aplicacion s
              LEFT JOIN tbl_terceros t ON t.id_tercero = s.id_tercero
              WHERE s.monto_disponible > 0"""
    params = ()
    if tipo_flujo:
        sql += " AND s.tipo_flujo = ?"
        params = (tipo_flujo,)
    sql += " ORDER BY s.fecha_movimiento DESC, s.id_movimiento DESC"
    rows = db.fetch_dicts(conn, sql, params)
    conn.close()
    return jsonify(rows)


@app.route("/api/aplicaciones-pago", methods=["GET"])
def listar_aplicaciones_pago():
    """Lista las aplicaciones activas de un movimiento o de un documento
    (pasar exactamente uno de los tres filtros)."""
    err = _requiere_mssql()
    if err:
        return err
    id_movimiento = request.args.get("id_movimiento")
    id_venta_devengada = request.args.get("id_venta_devengada")
    id_orden_compra = request.args.get("id_orden_compra")
    id_cuota_credito = request.args.get("id_cuota_credito")
    conn = db.get_conn()
    sql = """SELECT ap.id_aplicacion, ap.id_movimiento, ap.tipo_documento, ap.id_venta_devengada,
                     ap.id_orden_compra, ap.id_cuota_credito, ap.monto_aplicado, ap.fecha_aplicacion, ap.observacion
              FROM tbl_aplicaciones_pago ap
              WHERE ap.estado_activo = 1"""
    params = []
    if id_movimiento:
        sql += " AND ap.id_movimiento = ?"
        params.append(id_movimiento)
    if id_venta_devengada:
        sql += " AND ap.id_venta_devengada = ?"
        params.append(id_venta_devengada)
    if id_orden_compra:
        sql += " AND ap.id_orden_compra = ?"
        params.append(id_orden_compra)
    if id_cuota_credito:
        sql += " AND ap.id_cuota_credito = ?"
        params.append(id_cuota_credito)
    sql += " ORDER BY ap.fecha_aplicacion DESC"
    rows = db.fetch_dicts(conn, sql, tuple(params))
    conn.close()
    return jsonify(rows)


def _corregir_asiento_pago_cuota_credito(conn, id_movimiento, id_cuota_credito, monto_aplicado):
    """Llama a sp_corregir_asiento_pago_cuota_credito (ver Hallazgo #36 del
    plan) justo después de registrar una aplicación de pago de tipo
    CUOTA_CREDITO. Reemplaza la línea genérica (2111/6215) que
    sp_procesar_movimiento_caja_externo le puso al asiento del movimiento
    de Caja por las líneas correctas del crédito (Pasivo/Gasto Financiero/
    Seguro/Comisión) -- SIEMPRE que reconcilie exactamente; si no, no toca
    nada y devuelve el motivo para mostrarlo como advertencia.

    Devuelve (corregido: bool, motivo: str|None). No lanza excepción por un
    "no corregido" (es un resultado válido, no un error) -- solo propaga
    excepciones reales de la base de datos."""
    cur = conn.execute(
        """DECLARE @ok BIT, @motivo VARCHAR(400);
           EXEC dbo.sp_corregir_asiento_pago_cuota_credito
               @id_movimiento = ?, @id_cuota_credito = ?, @monto_aplicado = ?,
               @corregido_out = @ok OUTPUT, @motivo_out = @motivo OUTPUT;
           SELECT @ok AS corregido, @motivo AS motivo;""",
        (id_movimiento, id_cuota_credito, float(monto_aplicado)),
    )
    fila = cur.fetchone()
    if not fila:
        return False, "No se pudo verificar la corrección del asiento contable."
    return bool(fila[0]), fila[1]


@app.route("/api/aplicaciones-pago", methods=["POST"])
def crear_aplicacion_pago():
    """Aplica un movimiento de Caja real contra una venta o compra
    pendiente, por un monto que puede ser parcial o total. Valida que el
    monto no exceda ni el saldo pendiente del documento ni el saldo
    disponible del movimiento (un mismo movimiento puede repartirse entre
    varios documentos, así que no basta con mirar el monto total del
    movimiento -- hay que mirar lo ya aplicado antes)."""
    err = _requiere_mssql()
    if err:
        return err
    payload = request.get_json(force=True)
    missing = require_fields(payload, ["id_movimiento", "tipo_documento", "monto_aplicado"])
    if missing:
        return error(missing)
    tipo_documento = payload["tipo_documento"]
    if tipo_documento not in ("VENTA", "COMPRA", "CUOTA_CREDITO"):
        return error("tipo_documento debe ser 'VENTA', 'COMPRA' o 'CUOTA_CREDITO'.")
    id_venta_devengada = payload.get("id_venta_devengada")
    id_orden_compra = payload.get("id_orden_compra")
    id_cuota_credito = payload.get("id_cuota_credito")
    if tipo_documento == "VENTA" and not id_venta_devengada:
        return error("Falta id_venta_devengada.")
    if tipo_documento == "COMPRA" and not id_orden_compra:
        return error("Falta id_orden_compra.")
    if tipo_documento == "CUOTA_CREDITO" and not id_cuota_credito:
        return error("Falta id_cuota_credito.")
    try:
        monto_aplicado = float(payload["monto_aplicado"])
    except (TypeError, ValueError):
        return error("monto_aplicado inválido.")
    if monto_aplicado <= 0:
        return error("monto_aplicado debe ser mayor a 0.")

    conn = db.get_conn()
    try:
        movimiento = db.fetch_one_dict(
            conn, "SELECT tipo_flujo, monto_disponible FROM vw_movimientos_caja_saldo_aplicacion WHERE id_movimiento = ?",
            (payload["id_movimiento"],),
        )
        if not movimiento:
            raise ValueError("El movimiento de Caja indicado no existe.")
        # Una cuota de crédito siempre se paga con un EGRESO, igual que una Compra.
        tipo_flujo_esperado = "INGRESO" if tipo_documento == "VENTA" else "EGRESO"
        if movimiento["tipo_flujo"] != tipo_flujo_esperado:
            raise ValueError(
                f"Un movimiento de tipo '{movimiento['tipo_flujo']}' no puede aplicarse a una {tipo_documento.lower()} "
                f"(se esperaba '{tipo_flujo_esperado}')."
            )
        if monto_aplicado > float(movimiento["monto_disponible"]):
            raise ValueError(
                f"El monto excede el saldo disponible del movimiento (disponible: {movimiento['monto_disponible']})."
            )

        if tipo_documento == "VENTA":
            doc = db.fetch_one_dict(
                conn, "SELECT saldo_pendiente FROM vw_cuentas_por_cobrar WHERE id_venta_devengada = ?",
                (id_venta_devengada,),
            )
        elif tipo_documento == "COMPRA":
            doc = db.fetch_one_dict(
                conn, "SELECT saldo_pendiente FROM vw_cuentas_por_pagar WHERE id_orden_compra = ?",
                (id_orden_compra,),
            )
        else:
            doc = db.fetch_one_dict(
                conn, "SELECT saldo_pendiente FROM vw_credito_cuotas_pendientes WHERE id_cuota = ?",
                (id_cuota_credito,),
            )
        if not doc:
            raise ValueError("El documento indicado no existe.")
        if monto_aplicado > float(doc["saldo_pendiente"]):
            raise ValueError(
                f"El monto excede el saldo pendiente del documento (pendiente: {doc['saldo_pendiente']})."
            )

        cur = conn.execute(
            """INSERT INTO tbl_aplicaciones_pago
               (id_movimiento, tipo_documento, id_venta_devengada, id_orden_compra, id_cuota_credito, monto_aplicado, observacion)
               OUTPUT INSERTED.id_aplicacion
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            (
                payload["id_movimiento"], tipo_documento, id_venta_devengada, id_orden_compra, id_cuota_credito,
                monto_aplicado, payload.get("observacion"),
            ),
        )
        id_aplicacion = cur.fetchone()[0]

        advertencia_contable = None
        if tipo_documento == "CUOTA_CREDITO":
            # Hallazgo #36: el asiento que generó el Egreso de Caja debitó
            # genéricamente 2111/6215 -- se corrige aquí para que quede
            # contra las cuentas propias del crédito (Pasivo/Gasto
            # Financiero/Seguro/Comisión). Si no reconcilia exactamente
            # (pago parcial, movimiento compartido, etc.) no se toca nada
            # y se avisa para revisión manual, pero la aplicación del pago
            # igual queda registrada.
            corregido, motivo = _corregir_asiento_pago_cuota_credito(
                conn, payload["id_movimiento"], id_cuota_credito, monto_aplicado
            )
            if not corregido:
                advertencia_contable = motivo

        conn.commit()
    except Exception as exc:
        try:
            conn.rollback()
        except Exception:
            pass
        conn.close()
        return error(f"No se pudo aplicar el pago: {exc}")
    conn.close()
    respuesta = {"id_aplicacion": id_aplicacion}
    if advertencia_contable:
        respuesta["advertencia_contable"] = advertencia_contable
    return jsonify(respuesta), 201


@app.route("/api/aplicaciones-pago/<int:id_aplicacion>/desactivar", methods=["POST"])
def desactivar_aplicacion_pago(id_aplicacion):
    """Desvincula una aplicación de pago mal hecha (ej. un ingreso
    aplicado a la compra equivocada). Soft-delete: nunca se borra la fila,
    solo se desactiva -- el saldo pendiente del documento y el disponible
    del movimiento se recalculan solos al quedar excluida de las vistas."""
    err = _requiere_mssql()
    if err:
        return err
    conn = db.get_conn()
    try:
        existente = db.fetch_one_dict(
            conn, "SELECT id_aplicacion FROM tbl_aplicaciones_pago WHERE id_aplicacion = ? AND estado_activo = 1",
            (id_aplicacion,),
        )
        if not existente:
            raise ValueError("La aplicación no existe o ya estaba desactivada.")
        conn.execute(
            "UPDATE tbl_aplicaciones_pago SET estado_activo = 0 WHERE id_aplicacion = ?", (id_aplicacion,)
        )
        conn.commit()
    except Exception as exc:
        try:
            conn.rollback()
        except Exception:
            pass
        conn.close()
        return error(f"No se pudo desvincular la aplicación: {exc}")
    conn.close()
    return jsonify({"ok": True})


# --- Fase B: Compromisos recurrentes (plantilla de documento recurrente) --
# Patrón estándar de ERP (Odoo/SAP/QuickBooks "recurring vendor bill"): no
# se inventa un motor de conciliación nuevo -- este catálogo solo GENERA
# documentos reales de Compras y Gastos con fecha de vencimiento futura,
# que de ahí en adelante son compras normales (Cuentas por Pagar, aplicación
# de pagos parcial/total, todo el motor de la Fase A sin cambios).

_MESES_POR_PERIODICIDAD = {"MENSUAL": 1, "BIMESTRAL": 2, "TRIMESTRAL": 3, "SEMESTRAL": 6, "ANUAL": 12}


def _sumar_meses(fecha, meses):
    total_mes = fecha.month - 1 + meses
    anio = fecha.year + total_mes // 12
    mes = total_mes % 12 + 1
    dia = min(fecha.day, calendar.monthrange(anio, mes)[1])
    return date(anio, mes, dia)


@app.route("/api/compromisos-recurrentes", methods=["GET"])
def listar_compromisos_recurrentes():
    err = _requiere_mssql()
    if err:
        return err
    conn = db.get_conn()
    rows = db.fetch_dicts(
        conn,
        """SELECT cr.id_compromiso, cr.descripcion, cr.id_tercero, t.razon_social AS tercero,
                  cr.id_item, p.nombre AS item, cr.monto_estimado, cr.periodicidad, cr.dias_plazo_pago,
                  cr.fecha_proxima_generacion, cr.fecha_termino, cr.meses_anticipacion,
                  cr.id_centro_costo, cc.nombre_cc AS centro_costo, cr.activo
           FROM tbl_compromisos_recurrentes cr
           LEFT JOIN tbl_terceros t ON t.id_tercero = cr.id_tercero
           LEFT JOIN tbl_productos_servicios p ON p.id_item = cr.id_item
           LEFT JOIN tbl_centros_costo cc ON cc.id_centro_costo = cr.id_centro_costo
           ORDER BY cr.activo DESC, cr.descripcion""",
    )
    conn.close()
    return jsonify(rows)


@app.route("/api/compromisos-recurrentes", methods=["POST"])
def crear_compromiso_recurrente():
    err = _requiere_mssql()
    if err:
        return err
    payload = request.get_json(force=True)
    missing = require_fields(
        payload, ["descripcion", "id_tercero", "id_item", "monto_estimado", "periodicidad", "fecha_proxima_generacion"]
    )
    if missing:
        return error(missing)
    if payload["periodicidad"] not in _MESES_POR_PERIODICIDAD:
        return error("periodicidad debe ser una de: " + ", ".join(_MESES_POR_PERIODICIDAD))
    conn = db.get_conn()
    try:
        cur = conn.execute(
            """INSERT INTO tbl_compromisos_recurrentes
               (descripcion, id_tercero, id_item, monto_estimado, periodicidad, dias_plazo_pago,
                fecha_proxima_generacion, fecha_termino, meses_anticipacion, id_centro_costo)
               OUTPUT INSERTED.id_compromiso
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                payload["descripcion"], payload["id_tercero"], payload["id_item"],
                float(payload["monto_estimado"]), payload["periodicidad"],
                int(payload.get("dias_plazo_pago", 0)), payload["fecha_proxima_generacion"],
                payload.get("fecha_termino"), int(payload.get("meses_anticipacion", 3)),
                payload.get("id_centro_costo"),
            ),
        )
        id_compromiso = cur.fetchone()[0]
        conn.commit()
    except Exception as exc:
        try:
            conn.rollback()
        except Exception:
            pass
        conn.close()
        return error(f"No se pudo crear el compromiso: {exc}")
    conn.close()
    return jsonify({"id_compromiso": id_compromiso}), 201


@app.route("/api/compromisos-recurrentes/<int:id_compromiso>", methods=["PUT"])
def editar_compromiso_recurrente(id_compromiso):
    err = _requiere_mssql()
    if err:
        return err
    payload = request.get_json(force=True)
    campos_editables = (
        "descripcion", "id_tercero", "id_item", "monto_estimado", "periodicidad", "dias_plazo_pago",
        "fecha_proxima_generacion", "fecha_termino", "meses_anticipacion", "id_centro_costo", "activo",
    )
    conn = db.get_conn()
    try:
        existente = db.fetch_one_dict(
            conn, "SELECT id_compromiso FROM tbl_compromisos_recurrentes WHERE id_compromiso = ?", (id_compromiso,)
        )
        if not existente:
            raise ValueError("El compromiso no existe.")
        sets, valores = [], []
        for campo in campos_editables:
            if campo in payload:
                sets.append(f"{campo} = ?")
                valores.append(payload[campo])
        if sets:
            valores.append(id_compromiso)
            conn.execute(f"UPDATE tbl_compromisos_recurrentes SET {', '.join(sets)} WHERE id_compromiso = ?", tuple(valores))
        conn.commit()
    except Exception as exc:
        try:
            conn.rollback()
        except Exception:
            pass
        conn.close()
        return error(f"No se pudo editar el compromiso: {exc}")
    conn.close()
    return jsonify({"ok": True})


_COLUMNAS_PLANTILLA_COMPROMISOS = [
    ("Descripción", "descripcion", None),
    ("Proveedor/Acreedor", "proveedor", None),
    ("Ítem/Servicio", "item", None),
    ("Monto Estimado", "monto_estimado", excel_export.FORMATO_MONEDA),
    ("Periodicidad", "periodicidad", None),
    ("Días Plazo Pago", "dias_plazo_pago", "#,##0"),
    ("Próxima Fecha a Generar", "fecha_proxima_generacion", None),
    ("Fecha Término", "fecha_termino", None),
    ("Meses Anticipación", "meses_anticipacion", "#,##0"),
    ("Centro de Costo", "centro_costo", None),
]
_EJEMPLO_COMPROMISOS = {
    "descripcion": "BORRAR ESTA FILA - EJEMPLO",
    "proveedor": "(debe existir en Terceros)",
    "item": "(debe existir en Productos y Servicios)",
    "monto_estimado": 500000,
    "periodicidad": "MENSUAL",
    "dias_plazo_pago": 0,
    "fecha_proxima_generacion": "2027-01-01",
    "fecha_termino": "(opcional, vacío = indefinido)",
    "meses_anticipacion": 3,
    "centro_costo": "(opcional)",
}
_INSTRUCTIVO_COMPROMISOS = {
    "titulo": "Instructivo de carga masiva — Compromisos Recurrentes",
    "secciones": [
        ("Antes de empezar", [
            "Esta plantilla carga plantillas de compromiso recurrente (arriendos, servicios, "
            "sueldos), NO documentos de Compra ya emitidos. Cada compromiso cargado queda "
            "'Activo' y recién genera su primer documento de Compra/Gasto cuando se aprieta "
            "'Generar documentos pendientes' en la pantalla.",
            "La carga es TODO O NADA: si una sola fila tiene un error, no se carga ningún "
            "compromiso del archivo.",
            "Borra la fila de ejemplo antes de cargar.",
        ]),
        ("Requisitos por columna", [
            "Descripción: obligatoria (texto libre, solo identifica el compromiso en pantalla).",
            "Proveedor/Acreedor: obligatorio. Debe coincidir EXACTAMENTE con la Razón Social de "
            "un tercero ya cargado.",
            "Ítem/Servicio: obligatorio. Debe coincidir EXACTAMENTE con el Nombre de un ítem ya "
            "cargado en Productos y Servicios — ese ítem es el que decide si el compromiso cae "
            "en Costos o en Gastos dentro del Flujo de Caja.",
            "Monto Estimado: obligatorio, mayor a cero.",
            "Periodicidad: obligatoria. Valores válidos: MENSUAL, BIMESTRAL, TRIMESTRAL, "
            "SEMESTRAL, ANUAL.",
            "Días Plazo Pago: opcional (si se deja vacío, 0 — vence el mismo día de la emisión).",
            "Próxima Fecha a Generar: obligatoria, formato AAAA-MM-DD — la fecha de emisión del "
            "primer documento que se generará.",
            "Fecha Término: opcional, formato AAAA-MM-DD. Vacío = contrato indefinido.",
            "Meses Anticipación: opcional (si se deja vacío, 3) — cuántos meses hacia adelante "
            "se mantienen generados los documentos pendientes.",
            "Centro de Costo: opcional. Si se informa, debe coincidir con uno ya cargado.",
        ]),
    ],
}


@app.route("/api/compromisos-recurrentes/plantilla-carga", methods=["GET"])
def plantilla_compromisos_recurrentes():
    contenido = carga_masiva.generar_plantilla(
        "Compromisos", _COLUMNAS_PLANTILLA_COMPROMISOS, _EJEMPLO_COMPROMISOS, _INSTRUCTIVO_COMPROMISOS
    )
    return send_file(
        contenido, as_attachment=True,
        download_name="plantilla_compromisos_recurrentes.xlsx",
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


def _fila_a_datos_compromiso(valores):
    return {
        "descripcion": carga_masiva.valor_texto(valores, "Descripción"),
        "proveedor": carga_masiva.valor_texto(valores, "Proveedor/Acreedor"),
        "item": carga_masiva.valor_texto(valores, "Ítem/Servicio"),
        "monto_estimado": carga_masiva.valor_numero(valores, "Monto Estimado"),
        "periodicidad": (carga_masiva.valor_texto(valores, "Periodicidad") or "").upper(),
        "dias_plazo_pago": carga_masiva.valor_numero(valores, "Días Plazo Pago") or 0,
        "fecha_proxima_generacion": carga_masiva.valor_texto(valores, "Próxima Fecha a Generar"),
        "fecha_termino": carga_masiva.valor_texto(valores, "Fecha Término"),
        "meses_anticipacion": carga_masiva.valor_numero(valores, "Meses Anticipación") or 3,
        "centro_costo": carga_masiva.valor_texto(valores, "Centro de Costo"),
    }


def _validar_fila_compromiso(conn, datos, vistos):
    if datos["periodicidad"] not in _MESES_POR_PERIODICIDAD:
        return f"Periodicidad '{datos['periodicidad']}' inválida (debe ser una de: {', '.join(_MESES_POR_PERIODICIDAD)})"
    if datos["monto_estimado"] is None or datos["monto_estimado"] <= 0:
        return "Monto Estimado debe ser un número mayor a cero"
    try:
        date.fromisoformat(str(datos["fecha_proxima_generacion"])[:10])
    except ValueError:
        return f"Próxima Fecha a Generar '{datos['fecha_proxima_generacion']}' no es una fecha válida (formato AAAA-MM-DD)"
    if datos.get("fecha_termino"):
        try:
            date.fromisoformat(str(datos["fecha_termino"])[:10])
        except ValueError:
            return f"Fecha Término '{datos['fecha_termino']}' no es una fecha válida (formato AAAA-MM-DD)"

    tercero = db.fetch_one_dict(conn, "SELECT id_tercero FROM tbl_terceros WHERE razon_social = ?", (datos["proveedor"],))
    if not tercero:
        return f"Proveedor/Acreedor '{datos['proveedor']}' no está registrado en Terceros"
    datos["_id_tercero"] = tercero["id_tercero"]

    item = db.fetch_one_dict(conn, "SELECT id_item FROM tbl_productos_servicios WHERE nombre = ?", (datos["item"],))
    if not item:
        return f"Ítem/Servicio '{datos['item']}' no está registrado en Productos y Servicios"
    datos["_id_item"] = item["id_item"]

    datos["_id_centro_costo"] = None
    if datos.get("centro_costo"):
        cc = db.fetch_one_dict(conn, "SELECT id_centro_costo FROM tbl_centros_costo WHERE nombre_cc = ?", (datos["centro_costo"],))
        if not cc:
            return f"Centro de Costo '{datos['centro_costo']}' no existe"
        datos["_id_centro_costo"] = cc["id_centro_costo"]
    return None


@app.route("/api/compromisos-recurrentes/carga-masiva", methods=["POST"])
def carga_masiva_compromisos_recurrentes():
    err = _requiere_mssql()
    if err:
        return err
    archivo = request.files.get("archivo")
    if not archivo:
        return error("Debes adjuntar un archivo .xlsx")

    def registrar_fn(conn, datos):
        conn.execute(
            """INSERT INTO tbl_compromisos_recurrentes
               (descripcion, id_tercero, id_item, monto_estimado, periodicidad, dias_plazo_pago,
                fecha_proxima_generacion, fecha_termino, meses_anticipacion, id_centro_costo)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                datos["descripcion"], datos["_id_tercero"], datos["_id_item"], float(datos["monto_estimado"]),
                datos["periodicidad"], int(datos["dias_plazo_pago"]), datos["fecha_proxima_generacion"],
                datos.get("fecha_termino"), int(datos["meses_anticipacion"]), datos["_id_centro_costo"],
            ),
        )

    conn = db.get_conn()
    try:
        reporte = carga_masiva.procesar_carga(
            archivo, _COLUMNAS_PLANTILLA_COMPROMISOS,
            ["descripcion", "proveedor", "item", "monto_estimado", "periodicidad", "fecha_proxima_generacion"],
            _fila_a_datos_compromiso, registrar_fn, conn, validar_fn=_validar_fila_compromiso,
        )
    finally:
        conn.close()
    return jsonify(reporte)


@app.route("/api/compromisos-recurrentes/generar", methods=["POST"])
def generar_compromisos_recurrentes():
    """Genera (si falta) los próximos documentos de Compra/Gasto pendientes
    de cada compromiso activo, hasta cubrir sus meses_anticipacion hacia
    adelante. Idempotente: nunca repite un folio ya generado
    (tbl_compromisos_generados) aunque se apriete el botón varias veces."""
    err = _requiere_mssql()
    if err:
        return err
    conn = db.get_conn()
    generados = []
    try:
        compromisos = db.fetch_dicts(
            conn,
            """SELECT cr.id_compromiso, cr.descripcion, t.razon_social AS tercero, p.nombre AS item,
                      cr.monto_estimado, cr.periodicidad, cr.dias_plazo_pago, cr.fecha_proxima_generacion,
                      cr.fecha_termino, cr.meses_anticipacion, cr.id_centro_costo
               FROM tbl_compromisos_recurrentes cr
               INNER JOIN tbl_terceros t ON t.id_tercero = cr.id_tercero
               INNER JOIN tbl_productos_servicios p ON p.id_item = cr.id_item
               WHERE cr.activo = 1""",
        )
        hoy = date.today()
        for c in compromisos:
            paso_meses = _MESES_POR_PERIODICIDAD[c["periodicidad"]]
            limite = _sumar_meses(hoy, c["meses_anticipacion"])
            fecha_emision = _a_date(c["fecha_proxima_generacion"])
            fecha_termino = _a_date(c["fecha_termino"]) if c["fecha_termino"] else None
            while fecha_emision <= limite and (fecha_termino is None or fecha_emision <= fecha_termino):
                folio_oc = f"COMP-{c['id_compromiso']}-{fecha_emision:%Y%m}"
                ya_generado = db.fetch_one_dict(conn, "SELECT 1 FROM tbl_compromisos_generados WHERE folio_oc = ?", (folio_oc,))
                if not ya_generado:
                    _ejecutar_linea_compra_mssql(
                        conn, folio_oc, fecha_emision.isoformat(), c["tercero"], c["item"],
                        1, float(c["monto_estimado"]), "RECIBIDA", c["id_centro_costo"], None,
                    )
                    fecha_vencimiento_pago = fecha_emision + timedelta(days=int(c["dias_plazo_pago"] or 0))
                    conn.execute(
                        "UPDATE tbl_ordenes_compra SET fecha_vencimiento_pago = ? WHERE folio_oc = ?",
                        (fecha_vencimiento_pago.isoformat(), folio_oc),
                    )
                    conn.execute(
                        "INSERT INTO tbl_compromisos_generados (id_compromiso, folio_oc, fecha_emision_generada) VALUES (?, ?, ?)",
                        (c["id_compromiso"], folio_oc, fecha_emision.isoformat()),
                    )
                    generados.append({"compromiso": c["descripcion"], "folio_oc": folio_oc, "fecha_emision": fecha_emision.isoformat()})
                fecha_emision = _sumar_meses(fecha_emision, paso_meses)
            conn.execute(
                "UPDATE tbl_compromisos_recurrentes SET fecha_proxima_generacion = ? WHERE id_compromiso = ?",
                (fecha_emision.isoformat(), c["id_compromiso"]),
            )
        conn.commit()
    except Exception as exc:
        try:
            conn.rollback()
        except Exception:
            pass
        conn.close()
        return error(f"No se pudieron generar los compromisos: {exc}")
    conn.close()
    return jsonify({"generados": generados, "total": len(generados)})


# --- Fase B: Créditos / Préstamos + tabla de amortización -----------------
# Una cuota mezcla Capital (reduce un Pasivo) e Interés (Gasto Financiero
# real) -- por eso NO se generan como Compra/Gasto (eso distorsionaría el
# Estado de Resultados cargando todo el monto a una cuenta de gasto). Tienen
# su propia tabla de "documento pendiente" (tbl_credito_cuotas) y se pagan
# con el mismo motor de aplicación de pagos de la Fase A (tipo_documento =
# 'CUOTA_CREDITO').

def _calcular_cuotas_frances(monto, tasa_mensual, plazo, fecha_primera_cuota,
                              tasa_seguro_mensual=0, monto_comision_fija=0):
    """Sistema francés: cuota fija, interés decreciente sobre saldo
    insoluto. Devuelve una lista de dicts (numero_cuota, fecha_vencimiento,
    monto_capital, monto_interes, monto_seguro, monto_comision, saldo_despues).

    Fase B2 (2026-12-05): tasa_seguro_mensual y monto_comision_fija son
    opcionales (default 0). El seguro de desgravamen se calcula con la MISMA
    mecánica que el interés -- % mensual sobre el saldo insoluto ANTES de
    amortizar esa cuota -- porque así lo cobran los bancos (baja con el
    tiempo). La comisión de administración es un monto fijo que se repite
    igual en cada cuota. Ninguno de los dos afecta el cálculo de la cuota
    fija de capital+interés (son cargos adicionales, no parte de la
    anualidad)."""
    if tasa_mensual == 0:
        cuota_fija = round(monto / plazo, 2)
    else:
        factor = (1 + tasa_mensual) ** plazo
        cuota_fija = round(monto * (tasa_mensual * factor) / (factor - 1), 2)
    saldo = monto
    cuotas = []
    fecha = fecha_primera_cuota
    for n in range(1, plazo + 1):
        interes = round(saldo * tasa_mensual, 2)
        seguro = round(saldo * tasa_seguro_mensual, 2)
        comision = round(monto_comision_fija, 2)
        capital = cuota_fija - interes if n < plazo else saldo  # última cuota ajusta redondeos
        saldo = round(saldo - capital, 2)
        cuotas.append({
            "numero_cuota": n, "fecha_vencimiento": fecha.isoformat(),
            "monto_capital": round(capital, 2), "monto_interes": round(interes, 2),
            "monto_seguro": seguro, "monto_comision": comision,
            "saldo_despues": saldo,
        })
        fecha = _sumar_meses(fecha, 1)
    return cuotas


@app.route("/api/creditos", methods=["GET"])
def listar_creditos():
    err = _requiere_mssql()
    if err:
        return err
    conn = db.get_conn()
    rows = db.fetch_dicts(
        conn,
        """SELECT cr.id_credito, cr.descripcion, cr.id_tercero, t.razon_social AS tercero,
                  cr.monto_original, cr.saldo_insoluto_inicial, cr.tasa_interes_mensual, cr.plazo_cuotas,
                  cr.fecha_primera_cuota, cr.tipo_amortizacion, cr.id_cuenta_gasto_financiero,
                  cr.id_cuenta_pasivo, cr.tasa_seguro_mensual, cr.monto_comision_fija,
                  cr.id_cuenta_seguro, cr.id_cuenta_comision, cr.id_centro_costo, cr.activo,
                  ISNULL(p.pendientes, 0) AS cuotas_pendientes, ISNULL(p.saldo_pendiente_total, 0) AS saldo_pendiente_total
           FROM tbl_creditos_prestamos cr
           LEFT JOIN tbl_terceros t ON t.id_tercero = cr.id_tercero
           LEFT JOIN (
               SELECT id_credito, COUNT(*) AS pendientes, SUM(saldo_pendiente) AS saldo_pendiente_total
               FROM vw_credito_cuotas_pendientes
               WHERE saldo_pendiente > 0
               GROUP BY id_credito
           ) p ON p.id_credito = cr.id_credito
           ORDER BY cr.activo DESC, cr.descripcion""",
    )
    conn.close()
    return jsonify(rows)


@app.route("/api/creditos", methods=["POST"])
def crear_credito():
    """Crea el crédito y calcula/inserta toda su tabla de amortización de
    una vez (sistema francés automático, o cuotas manuales si
    tipo_amortizacion = 'MANUAL' y se envía payload['cuotas'])."""
    err = _requiere_mssql()
    if err:
        return err
    payload = request.get_json(force=True)
    missing = require_fields(
        payload,
        ["descripcion", "id_tercero", "monto_original", "saldo_insoluto_inicial", "tasa_interes_mensual",
         "plazo_cuotas", "fecha_primera_cuota", "tipo_amortizacion", "id_cuenta_gasto_financiero", "id_cuenta_pasivo"],
    )
    if missing:
        return error(missing)
    if payload["tipo_amortizacion"] not in ("FRANCES", "MANUAL"):
        return error("tipo_amortizacion debe ser 'FRANCES' o 'MANUAL'.")
    if payload["tipo_amortizacion"] == "MANUAL" and not payload.get("cuotas"):
        return error("Falta 'cuotas' (lista) para tipo_amortizacion MANUAL.")
    tasa_seguro_mensual = float(payload.get("tasa_seguro_mensual") or 0)
    monto_comision_fija = float(payload.get("monto_comision_fija") or 0)
    if tasa_seguro_mensual > 0 and not payload.get("id_cuenta_seguro"):
        return error("Informaste una tasa de seguro > 0: falta la cuenta de Gasto para el Seguro.")
    if monto_comision_fija > 0 and not payload.get("id_cuenta_comision"):
        return error("Informaste una comisión fija > 0: falta la cuenta de Gasto para la Comisión.")

    conn = db.get_conn()
    try:
        cur = conn.execute(
            """INSERT INTO tbl_creditos_prestamos
               (descripcion, id_tercero, monto_original, saldo_insoluto_inicial, tasa_interes_mensual,
                plazo_cuotas, fecha_primera_cuota, tipo_amortizacion, id_cuenta_gasto_financiero,
                id_cuenta_pasivo, tasa_seguro_mensual, monto_comision_fija, id_cuenta_seguro,
                id_cuenta_comision, id_centro_costo)
               OUTPUT INSERTED.id_credito
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (
                payload["descripcion"], payload["id_tercero"], float(payload["monto_original"]),
                float(payload["saldo_insoluto_inicial"]), float(payload["tasa_interes_mensual"]),
                int(payload["plazo_cuotas"]), payload["fecha_primera_cuota"], payload["tipo_amortizacion"],
                payload["id_cuenta_gasto_financiero"], payload["id_cuenta_pasivo"],
                tasa_seguro_mensual, monto_comision_fija, payload.get("id_cuenta_seguro"),
                payload.get("id_cuenta_comision"), payload.get("id_centro_costo"),
            ),
        )
        id_credito = cur.fetchone()[0]

        if payload["tipo_amortizacion"] == "FRANCES":
            fecha_primera = date.fromisoformat(payload["fecha_primera_cuota"])
            cuotas = _calcular_cuotas_frances(
                float(payload["saldo_insoluto_inicial"]), float(payload["tasa_interes_mensual"]),
                int(payload["plazo_cuotas"]), fecha_primera,
                tasa_seguro_mensual, monto_comision_fija,
            )
        else:
            cuotas = payload["cuotas"]

        for cuota in cuotas:
            conn.execute(
                """INSERT INTO tbl_credito_cuotas
                   (id_credito, numero_cuota, fecha_vencimiento, monto_capital, monto_interes,
                    monto_seguro, monto_comision, saldo_despues)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    id_credito, cuota["numero_cuota"], cuota["fecha_vencimiento"],
                    float(cuota["monto_capital"]), float(cuota["monto_interes"]),
                    float(cuota.get("monto_seguro") or 0), float(cuota.get("monto_comision") or 0),
                    float(cuota["saldo_despues"]),
                ),
            )
        conn.commit()
    except Exception as exc:
        try:
            conn.rollback()
        except Exception:
            pass
        conn.close()
        return error(f"No se pudo crear el crédito: {exc}")
    conn.close()
    return jsonify({"id_credito": id_credito, "cuotas_generadas": len(cuotas)}), 201


@app.route("/api/creditos/simular-amortizacion", methods=["POST"])
def simular_amortizacion():
    """Devuelve la tabla de amortización SIN guardar nada -- para
    previsualizar en pantalla antes de confirmar la creación del crédito."""
    payload = request.get_json(force=True)
    missing = require_fields(payload, ["monto_original", "tasa_interes_mensual", "plazo_cuotas", "fecha_primera_cuota"])
    if missing:
        return error(missing)
    try:
        fecha_primera = date.fromisoformat(payload["fecha_primera_cuota"])
        cuotas = _calcular_cuotas_frances(
            float(payload["monto_original"]), float(payload["tasa_interes_mensual"]),
            int(payload["plazo_cuotas"]), fecha_primera,
            float(payload.get("tasa_seguro_mensual") or 0), float(payload.get("monto_comision_fija") or 0),
        )
    except Exception as exc:
        return error(f"No se pudo simular la amortización: {exc}")
    return jsonify({"cuotas": cuotas})


@app.route("/api/creditos/<int:id_credito>/cuotas", methods=["GET"])
def listar_cuotas_credito(id_credito):
    err = _requiere_mssql()
    if err:
        return err
    conn = db.get_conn()
    rows = db.fetch_dicts(
        conn,
        """SELECT id_cuota, numero_cuota, fecha_vencimiento, monto_capital, monto_interes,
                  monto_seguro, monto_comision, monto_cuota,
                  monto_aplicado, saldo_pendiente, estado_pago
           FROM vw_credito_cuotas_pendientes
           WHERE id_credito = ?
           ORDER BY numero_cuota""",
        (id_credito,),
    )
    conn.close()
    return jsonify(rows)


_COLUMNAS_PLANTILLA_CREDITOS = [
    ("Descripción", "descripcion", None),
    ("Acreedor", "acreedor", None),
    ("Monto Original", "monto_original", excel_export.FORMATO_MONEDA),
    ("Saldo Insoluto Inicial", "saldo_insoluto_inicial", excel_export.FORMATO_MONEDA),
    ("Tasa Interés Mensual", "tasa_interes_mensual", "0.000000"),
    ("Plazo Cuotas", "plazo_cuotas", "#,##0"),
    ("Fecha Primera Cuota", "fecha_primera_cuota", None),
    ("Código Cuenta Gasto Financiero", "codigo_cuenta_gasto_financiero", None),
    ("Código Cuenta Pasivo", "codigo_cuenta_pasivo", None),
    ("Tasa Seguro Mensual", "tasa_seguro_mensual", "0.000000"),
    ("Código Cuenta Seguro", "codigo_cuenta_seguro", None),
    ("Comisión Fija por Cuota", "monto_comision_fija", excel_export.FORMATO_MONEDA),
    ("Código Cuenta Comisión", "codigo_cuenta_comision", None),
    ("Centro de Costo", "centro_costo", None),
]
_EJEMPLO_CREDITOS = {
    "descripcion": "BORRAR ESTA FILA - EJEMPLO",
    "acreedor": "(debe existir en Terceros)",
    "monto_original": 10000000,
    "saldo_insoluto_inicial": 10000000,
    "tasa_interes_mensual": 0.012,
    "plazo_cuotas": 24,
    "fecha_primera_cuota": "2027-02-01",
    "codigo_cuenta_gasto_financiero": "(código del Plan de Cuentas, ej: 6.5.01.001)",
    "codigo_cuenta_pasivo": "(código del Plan de Cuentas, ej: 2.1.03.001)",
    "tasa_seguro_mensual": "(opcional, ej: 0.0008 = 0,08% mensual sobre saldo insoluto)",
    "codigo_cuenta_seguro": "(opcional, obligatoria si informas Tasa Seguro Mensual)",
    "monto_comision_fija": "(opcional, monto fijo que se repite en cada cuota)",
    "codigo_cuenta_comision": "(opcional, obligatoria si informas Comisión Fija por Cuota)",
    "centro_costo": "(opcional)",
}
_INSTRUCTIVO_CREDITOS = {
    "titulo": "Instructivo de carga masiva — Créditos y Préstamos",
    "secciones": [
        ("Antes de empezar", [
            "Esta plantilla carga SOLO créditos con amortización francesa (cuota fija, interés "
            "decreciente) — el caso de prácticamente todo crédito bancario o leasing. El sistema "
            "calcula y guarda automáticamente la tabla completa de cuotas; tú no la cargas.",
            "Si tienes un crédito con tabla de cuotas irregular/manual (no sigue una fórmula "
            "estándar), NO lo cargues aquí: créalo uno por uno en la pantalla 'Compromisos y "
            "Créditos', eligiendo tipo de amortización 'Manual'.",
            "La carga es TODO O NADA: si una sola fila tiene un error, no se carga ningún "
            "crédito del archivo.",
            "Borra la fila de ejemplo antes de cargar.",
        ]),
        ("Requisitos por columna", [
            "Descripción: obligatoria (texto libre).",
            "Acreedor: obligatorio. Debe coincidir EXACTAMENTE con la Razón Social de un "
            "tercero ya cargado (el banco o entidad que otorgó el crédito).",
            "Monto Original: obligatorio, mayor a cero — el monto original del crédito.",
            "Saldo Insoluto Inicial: obligatorio. Si el crédito es nuevo, igual al Monto "
            "Original; si vienes migrando un crédito que ya se estaba pagando, el saldo que "
            "queda por pagar a la fecha de corte.",
            "Tasa Interés Mensual: obligatoria, como decimal (ej: 0.012 = 1,2% mensual, NO 1.2).",
            "Plazo Cuotas: obligatorio, número de cuotas restantes a generar.",
            "Fecha Primera Cuota: obligatoria, formato AAAA-MM-DD — la fecha de vencimiento de "
            "la primera cuota a generar (si migras un crédito en curso, la próxima cuota "
            "pendiente, no la primera histórica).",
            "Código Cuenta Gasto Financiero: obligatorio. Debe ser un código de cuenta "
            "imputable ya existente en el Plan de Cuentas (el gasto por interés de este crédito).",
            "Código Cuenta Pasivo: obligatorio. Debe ser un código de cuenta imputable ya "
            "existente en el Plan de Cuentas (el pasivo/deuda de este crédito).",
            "Tasa Seguro Mensual: opcional (ej: 0,0008 = 0,08% mensual), si el crédito cobra "
            "seguro de desgravamen. Se calcula sobre el saldo insoluto, igual mecánica que el "
            "interés. Si se informa, es obligatorio informar también Código Cuenta Seguro.",
            "Código Cuenta Seguro: obligatorio solo si informaste Tasa Seguro Mensual. Debe ser "
            "un código de cuenta imputable de Gasto, DISTINTA de la cuenta de Gasto Financiero.",
            "Comisión Fija por Cuota: opcional, si el crédito cobra una comisión de "
            "administración fija (igual monto en cada cuota). Si se informa, es obligatorio "
            "informar también Código Cuenta Comisión.",
            "Código Cuenta Comisión: obligatorio solo si informaste Comisión Fija por Cuota. "
            "Debe ser un código de cuenta imputable de Gasto.",
            "Centro de Costo: opcional. Si se informa, debe coincidir con uno ya cargado.",
        ]),
    ],
}


@app.route("/api/creditos/plantilla-carga", methods=["GET"])
def plantilla_creditos():
    contenido = carga_masiva.generar_plantilla(
        "Créditos", _COLUMNAS_PLANTILLA_CREDITOS, _EJEMPLO_CREDITOS, _INSTRUCTIVO_CREDITOS
    )
    return send_file(
        contenido, as_attachment=True,
        download_name="plantilla_creditos.xlsx",
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


def _fila_a_datos_credito(valores):
    return {
        "descripcion": carga_masiva.valor_texto(valores, "Descripción"),
        "acreedor": carga_masiva.valor_texto(valores, "Acreedor"),
        "monto_original": carga_masiva.valor_numero(valores, "Monto Original"),
        "saldo_insoluto_inicial": carga_masiva.valor_numero(valores, "Saldo Insoluto Inicial"),
        "tasa_interes_mensual": carga_masiva.valor_numero(valores, "Tasa Interés Mensual"),
        "plazo_cuotas": carga_masiva.valor_numero(valores, "Plazo Cuotas"),
        "fecha_primera_cuota": carga_masiva.valor_texto(valores, "Fecha Primera Cuota"),
        "codigo_cuenta_gasto_financiero": carga_masiva.valor_texto(valores, "Código Cuenta Gasto Financiero"),
        "codigo_cuenta_pasivo": carga_masiva.valor_texto(valores, "Código Cuenta Pasivo"),
        "tasa_seguro_mensual": carga_masiva.valor_numero(valores, "Tasa Seguro Mensual") or 0,
        "codigo_cuenta_seguro": carga_masiva.valor_texto(valores, "Código Cuenta Seguro"),
        "monto_comision_fija": carga_masiva.valor_numero(valores, "Comisión Fija por Cuota") or 0,
        "codigo_cuenta_comision": carga_masiva.valor_texto(valores, "Código Cuenta Comisión"),
        "centro_costo": carga_masiva.valor_texto(valores, "Centro de Costo"),
    }


def _validar_fila_credito(conn, datos, vistos):
    if datos["monto_original"] is None or datos["monto_original"] <= 0:
        return "Monto Original debe ser un número mayor a cero"
    if datos["saldo_insoluto_inicial"] is None or datos["saldo_insoluto_inicial"] <= 0:
        return "Saldo Insoluto Inicial debe ser un número mayor a cero"
    if datos["tasa_interes_mensual"] is None or datos["tasa_interes_mensual"] < 0:
        return "Tasa Interés Mensual debe ser un número mayor o igual a cero"
    if not datos["plazo_cuotas"] or int(datos["plazo_cuotas"]) <= 0:
        return "Plazo Cuotas debe ser un número entero mayor a cero"
    try:
        date.fromisoformat(str(datos["fecha_primera_cuota"])[:10])
    except ValueError:
        return f"Fecha Primera Cuota '{datos['fecha_primera_cuota']}' no es una fecha válida (formato AAAA-MM-DD)"

    tercero = db.fetch_one_dict(conn, "SELECT id_tercero FROM tbl_terceros WHERE razon_social = ?", (datos["acreedor"],))
    if not tercero:
        return f"Acreedor '{datos['acreedor']}' no está registrado en Terceros"
    datos["_id_tercero"] = tercero["id_tercero"]

    cuenta_gf = db.fetch_one_dict(
        conn, "SELECT id_cuenta FROM cat_plan_cuentas WHERE codigo_cuenta = ? AND es_imputable = 1",
        (datos["codigo_cuenta_gasto_financiero"],),
    )
    if not cuenta_gf:
        return f"La cuenta de Gasto Financiero '{datos['codigo_cuenta_gasto_financiero']}' no existe o no es imputable"
    datos["_id_cuenta_gasto_financiero"] = cuenta_gf["id_cuenta"]

    cuenta_pasivo = db.fetch_one_dict(
        conn, "SELECT id_cuenta FROM cat_plan_cuentas WHERE codigo_cuenta = ? AND es_imputable = 1",
        (datos["codigo_cuenta_pasivo"],),
    )
    if not cuenta_pasivo:
        return f"La cuenta de Pasivo '{datos['codigo_cuenta_pasivo']}' no existe o no es imputable"
    datos["_id_cuenta_pasivo"] = cuenta_pasivo["id_cuenta"]

    datos["_id_cuenta_seguro"] = None
    if datos["tasa_seguro_mensual"]:
        if not datos.get("codigo_cuenta_seguro"):
            return "Informaste Tasa Seguro Mensual: falta el Código Cuenta Seguro"
        cuenta_seguro = db.fetch_one_dict(
            conn, "SELECT id_cuenta FROM cat_plan_cuentas WHERE codigo_cuenta = ? AND es_imputable = 1",
            (datos["codigo_cuenta_seguro"],),
        )
        if not cuenta_seguro:
            return f"La cuenta de Seguro '{datos['codigo_cuenta_seguro']}' no existe o no es imputable"
        datos["_id_cuenta_seguro"] = cuenta_seguro["id_cuenta"]

    datos["_id_cuenta_comision"] = None
    if datos["monto_comision_fija"]:
        if not datos.get("codigo_cuenta_comision"):
            return "Informaste Comisión Fija por Cuota: falta el Código Cuenta Comisión"
        cuenta_comision = db.fetch_one_dict(
            conn, "SELECT id_cuenta FROM cat_plan_cuentas WHERE codigo_cuenta = ? AND es_imputable = 1",
            (datos["codigo_cuenta_comision"],),
        )
        if not cuenta_comision:
            return f"La cuenta de Comisión '{datos['codigo_cuenta_comision']}' no existe o no es imputable"
        datos["_id_cuenta_comision"] = cuenta_comision["id_cuenta"]

    datos["_id_centro_costo"] = None
    if datos.get("centro_costo"):
        cc = db.fetch_one_dict(conn, "SELECT id_centro_costo FROM tbl_centros_costo WHERE nombre_cc = ?", (datos["centro_costo"],))
        if not cc:
            return f"Centro de Costo '{datos['centro_costo']}' no existe"
        datos["_id_centro_costo"] = cc["id_centro_costo"]
    return None


@app.route("/api/creditos/carga-masiva", methods=["POST"])
def carga_masiva_creditos():
    err = _requiere_mssql()
    if err:
        return err
    archivo = request.files.get("archivo")
    if not archivo:
        return error("Debes adjuntar un archivo .xlsx")

    def registrar_fn(conn, datos):
        cur = conn.execute(
            """INSERT INTO tbl_creditos_prestamos
               (descripcion, id_tercero, monto_original, saldo_insoluto_inicial, tasa_interes_mensual,
                plazo_cuotas, fecha_primera_cuota, tipo_amortizacion, id_cuenta_gasto_financiero,
                id_cuenta_pasivo, tasa_seguro_mensual, monto_comision_fija, id_cuenta_seguro,
                id_cuenta_comision, id_centro_costo)
               OUTPUT INSERTED.id_credito
               VALUES (?, ?, ?, ?, ?, ?, ?, 'FRANCES', ?, ?, ?, ?, ?, ?, ?)""",
            (
                datos["descripcion"], datos["_id_tercero"], float(datos["monto_original"]),
                float(datos["saldo_insoluto_inicial"]), float(datos["tasa_interes_mensual"]),
                int(datos["plazo_cuotas"]), datos["fecha_primera_cuota"],
                datos["_id_cuenta_gasto_financiero"], datos["_id_cuenta_pasivo"],
                float(datos["tasa_seguro_mensual"]), float(datos["monto_comision_fija"]),
                datos["_id_cuenta_seguro"], datos["_id_cuenta_comision"], datos["_id_centro_costo"],
            ),
        )
        id_credito = cur.fetchone()[0]
        fecha_primera = date.fromisoformat(str(datos["fecha_primera_cuota"])[:10])
        cuotas = _calcular_cuotas_frances(
            float(datos["saldo_insoluto_inicial"]), float(datos["tasa_interes_mensual"]),
            int(datos["plazo_cuotas"]), fecha_primera,
            float(datos["tasa_seguro_mensual"]), float(datos["monto_comision_fija"]),
        )
        for cuota in cuotas:
            conn.execute(
                """INSERT INTO tbl_credito_cuotas
                   (id_credito, numero_cuota, fecha_vencimiento, monto_capital, monto_interes,
                    monto_seguro, monto_comision, saldo_despues)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
                (
                    id_credito, cuota["numero_cuota"], cuota["fecha_vencimiento"],
                    float(cuota["monto_capital"]), float(cuota["monto_interes"]),
                    float(cuota["monto_seguro"]), float(cuota["monto_comision"]), float(cuota["saldo_despues"]),
                ),
            )

    conn = db.get_conn()
    try:
        reporte = carga_masiva.procesar_carga(
            archivo, _COLUMNAS_PLANTILLA_CREDITOS,
            ["descripcion", "acreedor", "monto_original", "saldo_insoluto_inicial", "tasa_interes_mensual",
             "plazo_cuotas", "fecha_primera_cuota", "codigo_cuenta_gasto_financiero", "codigo_cuenta_pasivo"],
            _fila_a_datos_credito, registrar_fn, conn, validar_fn=_validar_fila_credito,
        )
    finally:
        conn.close()
    return jsonify(reporte)


# --- Flujo de Caja Proyectado -- cascada por cuenta contable --------------
# Rediseño 2026-11-25 a pedido del usuario: no quiere filas=fechas, quiere
# una cascada tipo Estado de Resultados (Ingresos -> Costos -> Gastos ->
# Compromisos), con una columna por periodo (día/mes/año) y la liquidez de
# cada periodo como la SUMA VERTICAL de esa columna (arrastrando el saldo
# final de un periodo como saldo inicial del siguiente).
#
# La cuenta contable de cada peso de caja (real o proyectado) se obtiene
# así:
# - Ventas: cada línea (tbl_ventas_detalle.id_item) ya declara su
#   id_cuenta_ingreso en tbl_productos_servicios (default 4.1.01.003 si es
#   NULL).
# - Compras con id_item: id_cuenta_costo_gasto del ítem (default 6.2.01.005
#   si es NULL). La SECCIÓN (Costos o Gastos) la decide el tipo_cuenta real
#   de esa cuenta -- no el tipo de documento --, igual que el Estado de
#   Resultados ya existente (vw_estado_resultados).
# - Compras con id_insumo (materia prima -- aún sin cuenta propia mapeada,
#   van a inventario): fila genérica "Materia Prima / Insumos (sin cuenta
#   mapeada)" dentro de Costos (decisión del usuario, 2026-11-25).
# - El monto de cada línea se prorratea según su peso dentro del neto del
#   documento, aplicado sobre el monto REAL cobrado/pagado (vía
#   tbl_aplicaciones_pago) o sobre el saldo PENDIENTE (proyectado). El IVA
#   se prorratea igual pero NO se reparte por cuenta -- va a una fila "IVA"
#   aparte (IVA cobrado de clientes menos IVA pagado a proveedores), para
#   que la suma vertical cuadre con la caja real.
# - Movimientos de Caja que NO vienen de una Venta/Compra (aportes,
#   préstamos, reembolsos -- confirmado con el usuario que sí ocurre):
#   usan la cuenta manual tbl_movimientos_caja.id_cuenta_contable
#   (sql/flujo_caja_cuenta_manual_movimiento.sql), en la sección "Otros
#   movimientos (financiamiento / patrimonio)". Sin esa cuenta asignada,
#   caen en "Sin clasificar" (alerta de dato a corregir).
#
# Fase B (2026-12-05) -- Compromisos recurrentes y Creditos/Prestamos:
# - Compromisos recurrentes (arriendos, servicios, sueldos): se modelan
#   como una "plantilla de documento recurrente" (tbl_compromisos_
#   recurrentes) que GENERA documentos reales de Compras y Gastos (ver
#   /api/compromisos-recurrentes/generar). No necesitan logica nueva aca --
#   ya aparecen solos en Costos o Gastos (segun su cuenta real mapeada) a
#   traves del mismo bloque de vw_cuentas_por_pagar de arriba. Ya no existe
#   una seccion "Compromisos" separada en la cascada.
# - Creditos/Prestamos: una cuota mezcla Capital (reduce un Pasivo, no es
#   Gasto) e Interes (si es Gasto Financiero). Por eso NO se generan como
#   Compra/Gasto -- tienen su propia tabla de pendientes
#   (vw_credito_cuotas_pendientes) y se reparten en 2 cada una: el interes
#   va a Gastos (cuenta de Gasto Financiero del credito) y el capital va a
#   "Otros movimientos (financiamiento)" (cuenta de Pasivo del credito).

_CUENTA_DEFAULT_INGRESO_CODIGO = "4.1.01.003"
_CUENTA_DEFAULT_COSTO_GASTO_CODIGO = "6.2.01.005"
_CLAVE_INSUMOS_SIN_CUENTA = "INSUMOS_SIN_CUENTA"
_CLAVE_SIN_CLASIFICAR = "SIN_CLASIFICAR"


def _saldo_real_antes_de(conn, fecha_corte):
    """Saldo real consolidado de Caja (todas las cuentas, sin traspasos)
    acumulado hasta ANTES de fecha_corte (no incluye ese día) -- es el
    saldo de apertura para proyectar hacia adelante desde esa fecha."""
    row = db.fetch_one_dict(
        conn,
        """SELECT ISNULL(SUM(CASE WHEN tipo_flujo = 'INGRESO' THEN monto_absoluto
                                   WHEN tipo_flujo = 'EGRESO' THEN -monto_absoluto
                                   ELSE 0 END), 0) AS saldo
           FROM tbl_movimientos_caja
           WHERE tipo_flujo IN ('INGRESO', 'EGRESO') AND fecha_movimiento < ?""",
        (fecha_corte,),
    )
    return float(row["saldo"])


def _siguiente_mes(anio, mes):
    return (anio + 1, 1) if mes == 12 else (anio, mes + 1)


def _a_date(valor):
    """Normaliza un valor de columna DATE/DATETIME devuelto por pyodbc a
    datetime.date (algunos drivers devuelven datetime.datetime incluso
    para columnas DATE)."""
    return valor.date() if hasattr(valor, "date") else valor


def _periodo_clave(fecha, modo):
    fecha = _a_date(fecha)
    if modo == "anual":
        return fecha.year
    if modo == "mensual":
        return (fecha.year, fecha.month)
    return fecha


def _periodo_etiqueta(clave, modo):
    if modo == "anual":
        return str(clave)
    if modo == "mensual":
        return f"{clave[0]}-{clave[1]:02d}"
    return clave.isoformat()


def _rango_periodos(fecha_inicio, fecha_fin, modo):
    claves = []
    if modo == "diario":
        cur = fecha_inicio
        while cur <= fecha_fin:
            claves.append(cur)
            cur += timedelta(days=1)
    elif modo == "mensual":
        anio, mes = fecha_inicio.year, fecha_inicio.month
        anio_fin, mes_fin = fecha_fin.year, fecha_fin.month
        while (anio, mes) <= (anio_fin, mes_fin):
            claves.append((anio, mes))
            anio, mes = _siguiente_mes(anio, mes)
    else:
        for anio in range(fecha_inicio.year, fecha_fin.year + 1):
            claves.append(anio)
    return claves


class _CascadaAcumulador:
    """Acumula montos por (sección, clave_fila) x periodo. `clave_fila` es
    un id_cuenta real o una de las claves sintéticas (_CLAVE_*)."""

    def __init__(self, periodos):
        self.periodos = periodos
        self.datos = {}
        self.nombres_fila = {}

    def sumar(self, seccion, clave_fila, nombre_fila, periodo, monto):
        if periodo not in self.periodos or not monto:
            return
        llave = (seccion, clave_fila)
        if llave not in self.datos:
            self.datos[llave] = {p: 0.0 for p in self.periodos}
            self.nombres_fila[llave] = nombre_fila
        self.datos[llave][periodo] += monto


def _cargar_cuentas(conn):
    rows = db.fetch_dicts(conn, "SELECT id_cuenta, codigo_cuenta, nombre_cuenta, tipo_cuenta FROM cat_plan_cuentas")
    return {r["id_cuenta"]: r for r in rows}


def _cargar_cuenta_default(conn, codigo):
    row = db.fetch_one_dict(conn, "SELECT id_cuenta FROM cat_plan_cuentas WHERE codigo_cuenta = ?", (codigo,))
    return row["id_cuenta"] if row else None


# ----------------------------------------------------------------------
# Flujo de Caja Proyectado -- Fase C: Costos variables proyectados +
# Forecast Accuracy (2026-12-08). Ver sql/flujo_caja_fase_c_costos_
# variables.sql para el diseño completo. A diferencia de las Fases A/B
# (que reparten DOCUMENTOS reales ya existentes), la Fase C estima el
# costo variable de ventas futuras que todavía no existen como
# documento -- por eso usa sus propios helpers de agregación mensual en
# vez de reutilizar `_construir_cascada_flujo_caja`.
# ----------------------------------------------------------------------

def _meses_anteriores(anio, mes, n):
    """Lista de n tuplas (anio, mes) estrictamente anteriores a (anio, mes),
    en orden cronológico ascendente."""
    out = []
    a, m = anio, mes
    for _ in range(n):
        a, m = (a - 1, 12) if m == 1 else (a, m - 1)
        out.append((a, m))
    out.reverse()
    return out


def _mes_anterior_tupla(anio, mes):
    """Como `_mes_anterior` (más abajo en este archivo) pero operando sobre
    (anio, mes) como enteros separados en vez de un string 'YYYY-MM' --
    nombre distinto a propósito para no chocar con esa otra función
    (ya existente, usada por el módulo de Comparación entre Periodos),
    que de lo contrario quedaría silenciosamente sobrescrita."""
    return (anio - 1, 12) if mes == 1 else (anio, mes - 1)


def _ventas_reales_mes(conn, anio, mes):
    row = db.fetch_one_dict(
        conn,
        """SELECT SUM(monto_neto) AS total
           FROM tbl_ventas_devengadas
           WHERE estado_venta <> 'ANULADO'
             AND YEAR(fecha_emision) = ? AND MONTH(fecha_emision) = ?""",
        (anio, mes),
    )
    return float(row["total"]) if row and row["total"] is not None else 0.0


def _mapa_items_costo_variable(conn):
    """id_item -> True/False según si su cuenta de Costo/Gasto mapeada
    (o la cuenta por defecto, si el ítem no tiene override) está marcada
    como es_costo_variable = 1 en cat_plan_cuentas."""
    id_cuenta_costo_gasto_default = _cargar_cuenta_default(conn, _CUENTA_DEFAULT_COSTO_GASTO_CODIGO)
    es_variable = {
        r["id_cuenta"]: bool(r["es_costo_variable"])
        for r in db.fetch_dicts(conn, "SELECT id_cuenta, es_costo_variable FROM cat_plan_cuentas")
    }
    mapa = {}
    for it in db.fetch_dicts(conn, "SELECT id_item, id_cuenta_costo_gasto FROM tbl_productos_servicios"):
        id_cuenta = it["id_cuenta_costo_gasto"] or id_cuenta_costo_gasto_default
        mapa[it["id_item"]] = es_variable.get(id_cuenta, False)
    return mapa


def _costo_variable_real_mes(conn, anio, mes, mapa_items_variable):
    """Suma de tbl_compras_detalle del mes cuya cuenta (vía ítem) está
    marcada como variable. Las líneas de materia prima/insumos
    (id_insumo, sin cuenta contable mapeada todavía -- ver Backlog Tarea
    #48) se asumen variables por defecto: es la lectura razonable para
    materia prima directa, y de lo contrario quedarían siempre fuera del
    cálculo sin ninguna forma de incluirlas."""
    total = 0.0
    for r in db.fetch_dicts(
        conn,
        """SELECT cd.subtotal_neto, cd.id_item, cd.id_insumo
           FROM tbl_compras_detalle cd
           INNER JOIN tbl_ordenes_compra oc ON oc.id_orden_compra = cd.id_orden_compra
           WHERE oc.estado_oc <> 'ANULADA'
             AND YEAR(oc.fecha_emision) = ? AND MONTH(oc.fecha_emision) = ?""",
        (anio, mes),
    ):
        if r["id_insumo"] is not None:
            total += float(r["subtotal_neto"])
        elif mapa_items_variable.get(r["id_item"]):
            total += float(r["subtotal_neto"])
    return total


def _pct_costo_variable_historico(conn, anio_ref, mes_ref, mapa_items_variable, meses_historial=6):
    """% de costo variable sobre venta, calculado SOLO con los
    `meses_historial` meses CERRADOS anteriores a (anio_ref, mes_ref) --
    no incluye ese mes. Usado tanto para proyectar hacia adelante como
    para el forecast accuracy retroactivo (de ahí el parámetro
    `anio_ref, mes_ref` en vez de usar siempre "hoy")."""
    total_ventas = 0.0
    total_costo_var = 0.0
    for (a, m) in _meses_anteriores(anio_ref, mes_ref, meses_historial):
        total_ventas += _ventas_reales_mes(conn, a, m)
        total_costo_var += _costo_variable_real_mes(conn, a, m, mapa_items_variable)
    return (total_costo_var / total_ventas) if total_ventas > 0 else 0.0


def _venta_proyectada_mes(conn, anio, mes, overrides, meses_historial=6):
    """Venta estimada para (anio, mes): el override manual del usuario si
    existe (tbl_ventas_proyectadas_manual), si no, el promedio móvil de
    ventas reales de los `meses_historial` meses anteriores."""
    anio_mes = f"{anio}-{mes:02d}"
    if anio_mes in overrides:
        return overrides[anio_mes]
    meses = _meses_anteriores(anio, mes, meses_historial)
    if not meses:
        return 0.0
    total = sum(_ventas_reales_mes(conn, a, m) for (a, m) in meses)
    return total / len(meses)


def _cargar_overrides_ventas_proyectadas(conn):
    return {
        r["anio_mes"]: float(r["monto_proyectado"])
        for r in db.fetch_dicts(conn, "SELECT anio_mes, monto_proyectado FROM tbl_ventas_proyectadas_manual")
    }


def _construir_cascada_flujo_caja(conn, fecha_inicio, fecha_fin, modo):
    periodos = _rango_periodos(fecha_inicio, fecha_fin, modo)
    acc = _CascadaAcumulador(periodos)
    iva_por_periodo = {p: 0.0 for p in periodos}

    cuentas = _cargar_cuentas(conn)
    id_cuenta_ingreso_default = _cargar_cuenta_default(conn, _CUENTA_DEFAULT_INGRESO_CODIGO)
    id_cuenta_costo_gasto_default = _cargar_cuenta_default(conn, _CUENTA_DEFAULT_COSTO_GASTO_CODIGO)
    items_cuentas = {
        r["id_item"]: r
        for r in db.fetch_dicts(conn, "SELECT id_item, id_cuenta_ingreso, id_cuenta_costo_gasto FROM tbl_productos_servicios")
    }

    def seccion_de_cuenta(id_cuenta):
        tipo = cuentas.get(id_cuenta, {}).get("tipo_cuenta")
        if tipo == "GASTO":
            return "GASTOS"
        return "COSTOS"  # default razonable si la cuenta mapeada no es ni INGRESO ni GASTO

    def nombre_de_cuenta(id_cuenta):
        c = cuentas.get(id_cuenta)
        return f"{c['codigo_cuenta']} {c['nombre_cuenta']}" if c else f"Cuenta #{id_cuenta}"

    ventas_detalle = {}
    for row in db.fetch_dicts(conn, "SELECT id_venta_devengada, id_item, subtotal_neto FROM tbl_ventas_detalle"):
        ventas_detalle.setdefault(row["id_venta_devengada"], []).append(row)
    compras_detalle = {}
    for row in db.fetch_dicts(conn, "SELECT id_orden_compra, id_item, id_insumo, subtotal_neto FROM tbl_compras_detalle"):
        compras_detalle.setdefault(row["id_orden_compra"], []).append(row)

    hoy = date.today()

    def repartir_venta(id_doc, monto_neto_doc, monto_iva_doc, monto_total_doc, monto_relevante, fecha_evento):
        monto_total_doc = float(monto_total_doc or 0)
        if monto_total_doc <= 0 or monto_relevante <= 0:
            return
        frac = monto_relevante / monto_total_doc
        neto_relevante = float(monto_neto_doc or 0) * frac
        iva_relevante = float(monto_iva_doc or 0) * frac
        periodo = _periodo_clave(fecha_evento, modo)
        iva_por_periodo[periodo] = iva_por_periodo.get(periodo, 0.0) + iva_relevante
        lineas = ventas_detalle.get(id_doc, [])
        total_lineas = sum(float(l["subtotal_neto"]) for l in lineas) or 1.0
        for linea in lineas:
            peso = float(linea["subtotal_neto"]) / total_lineas
            monto_linea = neto_relevante * peso
            item = items_cuentas.get(linea["id_item"], {})
            id_cuenta = item.get("id_cuenta_ingreso") or id_cuenta_ingreso_default
            acc.sumar("INGRESOS", id_cuenta, nombre_de_cuenta(id_cuenta), periodo, monto_linea)

    def repartir_compra(id_doc, monto_neto_doc, monto_iva_doc, monto_total_doc, monto_relevante, fecha_evento):
        monto_total_doc = float(monto_total_doc or 0)
        if monto_total_doc <= 0 or monto_relevante <= 0:
            return
        frac = monto_relevante / monto_total_doc
        neto_relevante = float(monto_neto_doc or 0) * frac
        iva_relevante = float(monto_iva_doc or 0) * frac
        periodo = _periodo_clave(fecha_evento, modo)
        iva_por_periodo[periodo] = iva_por_periodo.get(periodo, 0.0) - iva_relevante
        lineas = compras_detalle.get(id_doc, [])
        total_lineas = sum(float(l["subtotal_neto"]) for l in lineas) or 1.0
        for linea in lineas:
            peso = float(linea["subtotal_neto"]) / total_lineas
            monto_linea = neto_relevante * peso
            if linea["id_item"] is not None:
                item = items_cuentas.get(linea["id_item"], {})
                id_cuenta = item.get("id_cuenta_costo_gasto") or id_cuenta_costo_gasto_default
                acc.sumar(seccion_de_cuenta(id_cuenta), id_cuenta, nombre_de_cuenta(id_cuenta), periodo, -monto_linea)
            else:
                acc.sumar("COSTOS", _CLAVE_INSUMOS_SIN_CUENTA, "Materia Prima / Insumos (sin cuenta mapeada)", periodo, -monto_linea)

    # vw_cuentas_por_cobrar/por_pagar (Fase A) solo exponen monto_total (no
    # monto_neto/monto_iva) -- se completan con un join a la tabla base en
    # vez de tocar esas vistas.
    for v in db.fetch_dicts(
        conn,
        """SELECT v.id_venta_devengada, t.monto_neto, t.monto_iva, v.monto_total, v.saldo_pendiente, v.fecha_vencimiento
           FROM vw_cuentas_por_cobrar v
           INNER JOIN tbl_ventas_devengadas t ON t.id_venta_devengada = v.id_venta_devengada
           WHERE v.saldo_pendiente > 0""",
    ):
        fv = _a_date(v["fecha_vencimiento"])
        fecha_evento = fv if fv and fv >= hoy else hoy
        repartir_venta(v["id_venta_devengada"], v["monto_neto"], v["monto_iva"], v["monto_total"], float(v["saldo_pendiente"]), fecha_evento)

    for c in db.fetch_dicts(
        conn,
        """SELECT c.id_orden_compra, o.monto_neto, o.monto_iva, c.monto_total, c.saldo_pendiente, c.fecha_vencimiento_pago
           FROM vw_cuentas_por_pagar c
           INNER JOIN tbl_ordenes_compra o ON o.id_orden_compra = c.id_orden_compra
           WHERE c.saldo_pendiente > 0""",
    ):
        fvp = _a_date(c["fecha_vencimiento_pago"])
        fecha_evento = fvp if fvp and fvp >= hoy else hoy
        repartir_compra(c["id_orden_compra"], c["monto_neto"], c["monto_iva"], c["monto_total"], float(c["saldo_pendiente"]), fecha_evento)

    for a in db.fetch_dicts(
        conn,
        """SELECT ap.id_venta_devengada, ap.monto_aplicado, m.fecha_movimiento,
                  v.monto_neto, v.monto_iva, v.monto_total
           FROM tbl_aplicaciones_pago ap
           INNER JOIN tbl_movimientos_caja m ON m.id_movimiento = ap.id_movimiento
           INNER JOIN tbl_ventas_devengadas v ON v.id_venta_devengada = ap.id_venta_devengada
           WHERE ap.estado_activo = 1 AND ap.tipo_documento = 'VENTA'""",
    ):
        repartir_venta(a["id_venta_devengada"], a["monto_neto"], a["monto_iva"], a["monto_total"], float(a["monto_aplicado"]), a["fecha_movimiento"])

    for a in db.fetch_dicts(
        conn,
        """SELECT ap.id_orden_compra, ap.monto_aplicado, m.fecha_movimiento,
                  c.monto_neto, c.monto_iva, c.monto_total
           FROM tbl_aplicaciones_pago ap
           INNER JOIN tbl_movimientos_caja m ON m.id_movimiento = ap.id_movimiento
           INNER JOIN tbl_ordenes_compra c ON c.id_orden_compra = ap.id_orden_compra
           WHERE ap.estado_activo = 1 AND ap.tipo_documento = 'COMPRA'""",
    ):
        repartir_compra(a["id_orden_compra"], a["monto_neto"], a["monto_iva"], a["monto_total"], float(a["monto_aplicado"]), a["fecha_movimiento"])

    for r in db.fetch_dicts(
        conn,
        """SELECT s.id_movimiento, s.fecha_movimiento, s.tipo_flujo, s.monto_disponible, m.id_cuenta_contable
           FROM vw_movimientos_caja_saldo_aplicacion s
           INNER JOIN tbl_movimientos_caja m ON m.id_movimiento = s.id_movimiento
           WHERE s.monto_disponible > 0""",
    ):
        monto = float(r["monto_disponible"])
        signo = 1 if r["tipo_flujo"] == "INGRESO" else -1
        periodo = _periodo_clave(r["fecha_movimiento"], modo)
        if r["id_cuenta_contable"]:
            id_cuenta = r["id_cuenta_contable"]
            acc.sumar("OTROS_FINANCIAMIENTO", id_cuenta, nombre_de_cuenta(id_cuenta), periodo, signo * monto)
        else:
            acc.sumar("SIN_CLASIFICAR", _CLAVE_SIN_CLASIFICAR, "Movimientos de Caja sin documento ni cuenta asignada", periodo, signo * monto)

    # Fase B -- Créditos/Préstamos: cada cuota pendiente (o aplicación real)
    # se reparte en interés + seguro + comisión (Gastos, cada uno a su propia
    # cuenta) + capital (Otros financiamiento), proporcional al monto
    # relevante, igual patrón que ventas/compras. Seguro y comisión son
    # opcionales -- Fase B2 (2026-12-05): si el crédito no tiene cuenta de
    # seguro/comisión asignada (créditos cargados antes de B2, o que no
    # aplican), simplemente no suman nada.
    def repartir_cuota_credito(monto_capital_doc, monto_interes_doc, monto_seguro_doc, monto_comision_doc,
                                monto_cuota_doc, monto_relevante, fecha_evento,
                                id_cuenta_gasto_financiero, id_cuenta_pasivo, id_cuenta_seguro, id_cuenta_comision):
        monto_cuota_doc = float(monto_cuota_doc or 0)
        if monto_cuota_doc <= 0 or monto_relevante <= 0:
            return
        frac = monto_relevante / monto_cuota_doc
        periodo = _periodo_clave(fecha_evento, modo)
        interes_relevante = float(monto_interes_doc or 0) * frac
        capital_relevante = float(monto_capital_doc or 0) * frac
        seguro_relevante = float(monto_seguro_doc or 0) * frac
        comision_relevante = float(monto_comision_doc or 0) * frac
        if interes_relevante:
            acc.sumar("GASTOS", id_cuenta_gasto_financiero, nombre_de_cuenta(id_cuenta_gasto_financiero), periodo, -interes_relevante)
        if capital_relevante:
            acc.sumar("OTROS_FINANCIAMIENTO", id_cuenta_pasivo, nombre_de_cuenta(id_cuenta_pasivo), periodo, -capital_relevante)
        if seguro_relevante and id_cuenta_seguro:
            acc.sumar("GASTOS", id_cuenta_seguro, nombre_de_cuenta(id_cuenta_seguro), periodo, -seguro_relevante)
        if comision_relevante and id_cuenta_comision:
            acc.sumar("GASTOS", id_cuenta_comision, nombre_de_cuenta(id_cuenta_comision), periodo, -comision_relevante)

    for cu in db.fetch_dicts(
        conn,
        """SELECT id_cuota, monto_capital, monto_interes, monto_seguro, monto_comision, monto_cuota,
                  saldo_pendiente, fecha_vencimiento,
                  id_cuenta_gasto_financiero, id_cuenta_pasivo, id_cuenta_seguro, id_cuenta_comision
           FROM vw_credito_cuotas_pendientes
           WHERE saldo_pendiente > 0""",
    ):
        fv = _a_date(cu["fecha_vencimiento"])
        fecha_evento = fv if fv and fv >= hoy else hoy
        repartir_cuota_credito(
            cu["monto_capital"], cu["monto_interes"], cu["monto_seguro"], cu["monto_comision"],
            cu["monto_cuota"], float(cu["saldo_pendiente"]), fecha_evento,
            cu["id_cuenta_gasto_financiero"], cu["id_cuenta_pasivo"], cu["id_cuenta_seguro"], cu["id_cuenta_comision"],
        )

    for a in db.fetch_dicts(
        conn,
        """SELECT ap.monto_aplicado, m.fecha_movimiento, cu.monto_capital, cu.monto_interes,
                  cu.monto_seguro, cu.monto_comision, cu.monto_cuota,
                  cr.id_cuenta_gasto_financiero, cr.id_cuenta_pasivo, cr.id_cuenta_seguro, cr.id_cuenta_comision
           FROM tbl_aplicaciones_pago ap
           INNER JOIN tbl_movimientos_caja m ON m.id_movimiento = ap.id_movimiento
           INNER JOIN tbl_credito_cuotas cu ON cu.id_cuota = ap.id_cuota_credito
           INNER JOIN tbl_creditos_prestamos cr ON cr.id_credito = cu.id_credito
           WHERE ap.estado_activo = 1 AND ap.tipo_documento = 'CUOTA_CREDITO'""",
    ):
        repartir_cuota_credito(
            a["monto_capital"], a["monto_interes"], a["monto_seguro"], a["monto_comision"],
            a["monto_cuota"], float(a["monto_aplicado"]), a["fecha_movimiento"],
            a["id_cuenta_gasto_financiero"], a["id_cuenta_pasivo"], a["id_cuenta_seguro"], a["id_cuenta_comision"],
        )

    # Fase C (2026-12-08) -- Costos variables proyectados: a diferencia de
    # todo lo anterior (documentos reales), esto es una ESTIMACIÓN para
    # meses futuros que todavía no tienen ninguna venta real. Se agrega
    # como sección aparte, puramente informativa -- a propósito NO se
    # suma a Margen Bruto/Liquidez en _serializar_cascada (ver diseño en
    # sql/flujo_caja_fase_c_costos_variables.sql): proyectar solo el
    # costo sin proyectar también el ingreso de la venta que lo origina
    # distorsionaría la liquidez. Solo tiene sentido en modo "mensual"
    # (es la granularidad natural de este tipo de estimación).
    if modo == "mensual":
        mapa_items_variable = _mapa_items_costo_variable(conn)
        overrides = _cargar_overrides_ventas_proyectadas(conn)
        hoy_periodo = (hoy.year, hoy.month)
        # El % histórico y la venta promedio se calculan UNA SOLA VEZ,
        # anclados en los últimos `meses_historial` meses REALES cerrados
        # respecto a hoy -- y se aplican igual a TODOS los meses futuros
        # (salvo override manual puntual). Si en vez de esto se recalculara
        # por cada mes futuro `p` usando (p, 6 meses antes de p) como
        # ventana, esa ventana terminaría "comiéndose" otros meses futuros
        # sin venta real (cuentan como $0), diluyendo el promedio hasta
        # $0 a medida que `p` se aleja de hoy -- bug real encontrado el
        # 2026-12-08 al revisar la vista Mensual con datos de ejemplo
        # (el costo proyectado caía a $0 desde ~6 meses adelante y se
        # quedaba ahí para siempre). Ver Hallazgo #41.
        pct = _pct_costo_variable_historico(conn, hoy.year, hoy.month, mapa_items_variable)
        venta_promedio_fija = _venta_proyectada_mes(conn, hoy.year, hoy.month, {})
        for p in periodos:
            if p <= hoy_periodo:
                continue  # solo meses estrictamente futuros al mes en curso
            anio_mes_p = f"{p[0]}-{p[1]:02d}"
            venta_proy = overrides.get(anio_mes_p, venta_promedio_fija)
            costo_var_proy = venta_proy * pct
            # Fila informativa de la venta proyectada misma (2026-12-08,
            # a pedido del usuario): se muestra junto al costo variable
            # proyectado, puramente de referencia -- NO se suma a Ingresos
            # ni a Liquidez (ver _serializar_cascada, que solo integra
            # INGRESOS/COSTOS/GASTOS/OTROS_FINANCIAMIENTO/SIN_CLASIFICAR/IVA
            # a Margen Bruto y Liquidez). Mantener esa asimetría a
            # propósito: sumar también la venta proyectada inflaría la
            # Liquidez futura con un ingreso que todavía no es un
            # documento real -- ver Hallazgo #38. Ver Hallazgo #41.1.
            if venta_proy:
                acc.sumar(
                    "VENTAS_PROYECTADAS",
                    "venta_proyectada",
                    "Venta proyectada (estimado -- no afecta Liquidez)",
                    p,
                    venta_proy,
                )
            if costo_var_proy:
                acc.sumar(
                    "COSTOS_VARIABLES_PROYECTADOS",
                    "costo_variable_proyectado",
                    "Costo variable proyectado (estimado -- no afecta Liquidez)",
                    p,
                    -costo_var_proy,
                )

    return periodos, acc, iva_por_periodo


def _secciones_orden(modo):
    # Fase B (2026-12-05): ya no existe una sección "Compromisos" separada
    # -- los compromisos recurrentes (arriendos, servicios, sueldos) se
    # generan como Compras/Gastos reales y aparecen solos en Costos/Gastos;
    # el capital de los créditos aparece en "Otros movimientos".
    secciones = [
        ("INGRESOS", "Ingresos"),
        ("COSTOS", "Costos"),
        ("GASTOS", "Gastos"),
        ("OTROS_FINANCIAMIENTO", "Otros movimientos (financiamiento / patrimonio / capital de créditos)"),
        ("SIN_CLASIFICAR", "Sin clasificar"),
    ]
    # Fase C (2026-12-08): solo se agrega -y solo tiene datos- en modo
    # mensual (ver _construir_cascada_flujo_caja). Se mantiene fuera de
    # la lista en diario/anual para no mostrar una sección vacía.
    if modo == "mensual":
        secciones.append((
            "VENTAS_PROYECTADAS",
            "Venta proyectada (estimado -- informativo, no afecta Liquidez)",
        ))
        secciones.append((
            "COSTOS_VARIABLES_PROYECTADOS",
            "Costos variables proyectados (estimado -- informativo, no afecta Liquidez)",
        ))
    return secciones


def _serializar_cascada(periodos, acc, iva_por_periodo, modo, saldo_apertura_ventana):
    etiquetas = [_periodo_etiqueta(p, modo) for p in periodos]

    secciones_resp = []
    subtotales_seccion = {}
    for clave_seccion, nombre_seccion in _secciones_orden(modo):
        filas = []
        subtotal = {p: 0.0 for p in periodos}
        for (seccion, clave_fila), valores in acc.datos.items():
            if seccion != clave_seccion:
                continue
            filas.append({
                "clave": str(clave_fila),
                "nombre": acc.nombres_fila[(seccion, clave_fila)],
                "valores": [round(valores[p], 2) for p in periodos],
            })
            for p in periodos:
                subtotal[p] += valores[p]
        filas.sort(key=lambda f: f["nombre"])
        subtotales_seccion[clave_seccion] = subtotal
        secciones_resp.append({
            "clave": clave_seccion,
            "nombre": nombre_seccion,
            "filas": filas,
            "subtotal": [round(subtotal[p], 2) for p in periodos],
        })

    margen_bruto = {p: subtotales_seccion["INGRESOS"][p] + subtotales_seccion["COSTOS"][p] for p in periodos}
    resultado_antes_compromisos = {p: margen_bruto[p] + subtotales_seccion["GASTOS"][p] for p in periodos}

    liquidez = []
    saldo_inicial_por_columna = []
    saldo = saldo_apertura_ventana
    for p in periodos:
        saldo_inicial_por_columna.append(round(saldo, 2))
        neto_periodo = (
            subtotales_seccion["INGRESOS"][p]
            + subtotales_seccion["COSTOS"][p]
            + subtotales_seccion["GASTOS"][p]
            + subtotales_seccion["OTROS_FINANCIAMIENTO"][p]
            + subtotales_seccion["SIN_CLASIFICAR"][p]
            + iva_por_periodo.get(p, 0.0)
        )
        saldo += neto_periodo
        liquidez.append(round(saldo, 2))

    return {
        "periodos": etiquetas,
        "saldo_inicial": saldo_inicial_por_columna,
        "secciones": secciones_resp,
        "margen_bruto": [round(margen_bruto[p], 2) for p in periodos],
        "resultado_antes_compromisos": [round(resultado_antes_compromisos[p], 2) for p in periodos],
        "iva": [round(iva_por_periodo.get(p, 0.0), 2) for p in periodos],
        "liquidez": liquidez,
    }


@app.route("/api/flujo-caja/cascada/diario", methods=["GET"])
def flujo_caja_cascada_diario():
    err = _requiere_mssql()
    if err:
        return err
    try:
        dias_atras = int(request.args.get("dias_atras", 14))
        dias_adelante = int(request.args.get("dias_adelante", 45))
    except ValueError:
        return error("dias_atras y dias_adelante deben ser enteros.")
    hoy = date.today()
    fecha_inicio = hoy - timedelta(days=dias_atras)
    fecha_fin = hoy + timedelta(days=dias_adelante)
    conn = db.get_conn()
    saldo_apertura = _saldo_real_antes_de(conn, fecha_inicio)
    periodos, acc, iva_por_periodo = _construir_cascada_flujo_caja(conn, fecha_inicio, fecha_fin, "diario")
    conn.close()
    resp = _serializar_cascada(periodos, acc, iva_por_periodo, "diario", saldo_apertura)
    resp["hoy"] = hoy.isoformat()
    return jsonify(resp)


@app.route("/api/flujo-caja/cascada/mensual", methods=["GET"])
def flujo_caja_cascada_mensual():
    err = _requiere_mssql()
    if err:
        return err
    try:
        meses_atras = int(request.args.get("meses_atras", 3))
        meses_adelante = int(request.args.get("meses_adelante", 12))
    except ValueError:
        return error("meses_atras y meses_adelante deben ser enteros.")
    hoy = date.today()
    anio_ini, mes_ini = hoy.year, hoy.month
    for _ in range(meses_atras):
        anio_ini, mes_ini = (anio_ini - 1, 12) if mes_ini == 1 else (anio_ini, mes_ini - 1)
    anio_fin, mes_fin = hoy.year, hoy.month
    for _ in range(meses_adelante):
        anio_fin, mes_fin = _siguiente_mes(anio_fin, mes_fin)
    fecha_inicio = date(anio_ini, mes_ini, 1)
    anio_fin_sig, mes_fin_sig = _siguiente_mes(anio_fin, mes_fin)
    fecha_fin = date(anio_fin_sig, mes_fin_sig, 1) - timedelta(days=1)
    conn = db.get_conn()
    saldo_apertura = _saldo_real_antes_de(conn, fecha_inicio)
    periodos, acc, iva_por_periodo = _construir_cascada_flujo_caja(conn, fecha_inicio, fecha_fin, "mensual")
    conn.close()
    resp = _serializar_cascada(periodos, acc, iva_por_periodo, "mensual", saldo_apertura)
    resp["hoy"] = hoy.isoformat()
    return jsonify(resp)


@app.route("/api/flujo-caja/cascada/anual", methods=["GET"])
def flujo_caja_cascada_anual():
    """Histórico real año contra año (método directo aplicado en
    retrospectiva) + lo proyectado pendiente del año en curso."""
    err = _requiere_mssql()
    if err:
        return err
    conn = db.get_conn()
    primer_anio = db.fetch_one_dict(conn, "SELECT MIN(YEAR(fecha_movimiento)) AS anio FROM tbl_movimientos_caja")
    hoy = date.today()
    anio_inicio = (primer_anio["anio"] if primer_anio and primer_anio["anio"] else hoy.year)
    fecha_inicio = date(anio_inicio, 1, 1)
    fecha_fin = date(hoy.year, 12, 31)
    saldo_apertura = _saldo_real_antes_de(conn, fecha_inicio)
    periodos, acc, iva_por_periodo = _construir_cascada_flujo_caja(conn, fecha_inicio, fecha_fin, "anual")
    conn.close()
    resp = _serializar_cascada(periodos, acc, iva_por_periodo, "anual", saldo_apertura)
    resp["hoy"] = hoy.isoformat()
    return jsonify(resp)


# --- Flujo de Caja Proyectado -- Fase C: ventas proyectadas (override manual)
# y Forecast Accuracy (2026-12-08). Ver sql/flujo_caja_fase_c_costos_
# variables.sql para el diseño completo. -----------------------------------

@app.route("/api/flujo-caja/ventas-proyectadas", methods=["GET"])
def listar_ventas_proyectadas_manual():
    err = _requiere_mssql()
    if err:
        return err
    conn = db.get_conn()
    rows = db.fetch_dicts(
        conn, "SELECT anio_mes, monto_proyectado FROM tbl_ventas_proyectadas_manual ORDER BY anio_mes"
    )
    conn.close()
    return jsonify(rows)


@app.route("/api/flujo-caja/ventas-proyectadas", methods=["POST"])
def guardar_venta_proyectada_manual():
    """Crea o reemplaza el override manual de venta proyectada de un mes
    puntual (ej. un contrato ya firmado). Si el usuario quiere volver a
    confiar en el promedio móvil automático, debe eliminar el override
    (DELETE) -- no existe un valor "vacío" que signifique eso."""
    err = _requiere_mssql()
    if err:
        return err
    data = request.get_json(force=True) or {}
    anio_mes = str(data.get("anio_mes") or "").strip()
    partes = anio_mes.split("-")
    if len(partes) != 2 or len(partes[0]) != 4 or len(partes[1]) != 2 or not anio_mes.replace("-", "").isdigit():
        return error("anio_mes debe tener formato YYYY-MM.")
    try:
        monto = float(data.get("monto_proyectado"))
    except (TypeError, ValueError):
        return error("monto_proyectado debe ser numérico.")
    if monto < 0:
        return error("monto_proyectado no puede ser negativo.")
    conn = db.get_conn()
    existe = db.fetch_one_dict(conn, "SELECT 1 FROM tbl_ventas_proyectadas_manual WHERE anio_mes = ?", (anio_mes,))
    if existe:
        conn.execute(
            "UPDATE tbl_ventas_proyectadas_manual SET monto_proyectado = ? WHERE anio_mes = ?", (monto, anio_mes)
        )
    else:
        conn.execute(
            "INSERT INTO tbl_ventas_proyectadas_manual (anio_mes, monto_proyectado) VALUES (?, ?)",
            (anio_mes, monto),
        )
    conn.commit()
    conn.close()
    return jsonify({"ok": True})


@app.route("/api/flujo-caja/ventas-proyectadas/<anio_mes>", methods=["DELETE"])
def eliminar_venta_proyectada_manual(anio_mes):
    err = _requiere_mssql()
    if err:
        return err
    conn = db.get_conn()
    conn.execute("DELETE FROM tbl_ventas_proyectadas_manual WHERE anio_mes = ?", (anio_mes,))
    conn.commit()
    conn.close()
    return jsonify({"ok": True})


@app.route("/api/flujo-caja/forecast-accuracy", methods=["GET"])
def flujo_caja_forecast_accuracy():
    """Para cada uno de los últimos `meses` meses ya CERRADOS, compara lo
    que se habría proyectado en ese momento (% histórico + venta
    proyectada, calculados solo con datos anteriores a ese mes, para que
    la comparación sea justa / no usar información que en su momento no
    existía) contra el costo variable y la venta reales de ese mes."""
    err = _requiere_mssql()
    if err:
        return err
    try:
        meses = int(request.args.get("meses", 6))
    except ValueError:
        return error("meses debe ser un entero.")
    conn = db.get_conn()
    overrides = _cargar_overrides_ventas_proyectadas(conn)
    mapa_items_variable = _mapa_items_costo_variable(conn)
    hoy = date.today()
    anio, mes = _mes_anterior_tupla(hoy.year, hoy.month)  # el mes en curso no está cerrado
    filas = []
    for _ in range(meses):
        pct = _pct_costo_variable_historico(conn, anio, mes, mapa_items_variable)
        venta_proyectada = _venta_proyectada_mes(conn, anio, mes, overrides)
        costo_proyectado = venta_proyectada * pct
        venta_real = _ventas_reales_mes(conn, anio, mes)
        costo_real = _costo_variable_real_mes(conn, anio, mes, mapa_items_variable)
        diferencia = costo_real - costo_proyectado
        pct_desvio = (diferencia / costo_proyectado * 100) if costo_proyectado else None
        filas.append({
            "anio_mes": f"{anio}-{mes:02d}",
            "venta_proyectada": round(venta_proyectada, 2),
            "venta_real": round(venta_real, 2),
            "pct_costo_variable_usado": round(pct * 100, 2),
            "costo_variable_proyectado": round(costo_proyectado, 2),
            "costo_variable_real": round(costo_real, 2),
            "diferencia": round(diferencia, 2),
            "pct_desvio": round(pct_desvio, 2) if pct_desvio is not None else None,
        })
        anio, mes = _mes_anterior_tupla(anio, mes)
    conn.close()
    filas.reverse()
    return jsonify({"filas": filas})


# --- Carga masiva de Caja (Fase 5) -----------------------------------------
# A diferencia de Ventas/Compras, un movimiento de Caja es siempre una fila
# independiente (no hay folio que agrupe varias filas en un documento), así
# que esta carga reutiliza TAL CUAL el motor genérico de carga_masiva
# (el mismo que usan los catálogos de Fase 4) -- no hace falta ningún
# encadenado de estado entre filas.

_COLUMNAS_PLANTILLA_CAJA = [
    ("Fecha", "fecha_movimiento", None),
    ("Tipo", "tipo_flujo", None),
    ("Monto", "monto_absoluto", excel_export.FORMATO_MONEDA),
    ("Glosa", "glosa_movimiento", None),
    ("Cuenta Tesorería Origen", "codigo_cuenta_origen", None),
    ("Cuenta Tesorería Destino", "codigo_cuenta_destino", None),
    ("Tercero", "tercero", None),
    ("Centro de Costo", "centro_costo", None),
]
_EJEMPLO_CAJA = {
    "fecha_movimiento": "2026-11-01",
    "tipo_flujo": "INGRESO",
    "monto_absoluto": 10000,
    "glosa_movimiento": "BORRAR ESTA FILA - EJEMPLO",
    "codigo_cuenta_origen": "(código del plan de cuentas, ej. 1.1.01.002)",
    "codigo_cuenta_destino": "(solo si Tipo = TRASPASO)",
    "tercero": "(opcional)",
    "centro_costo": "(opcional)",
}
_INSTRUCTIVO_CAJA = {
    "titulo": "Instructivo de carga masiva — Movimientos de Caja",
    "secciones": [
        ("Antes de empezar", [
            "Cada fila es un movimiento de Caja/Banco independiente (a diferencia de Ventas y "
            "Compras, aquí no hay folio ni líneas: una fila = un movimiento).",
            "La carga es TODO O NADA: si una sola fila tiene un error, no se carga ningún "
            "movimiento del archivo. El reporte muestra todas las filas con error de una sola vez.",
            "Borra la fila de ejemplo antes de cargar.",
        ]),
        ("Requisitos por columna", [
            "Fecha: obligatoria, formato AAAA-MM-DD.",
            "Tipo: obligatorio. Valores válidos: INGRESO, EGRESO, TRASPASO.",
            "Monto: obligatorio, mayor a cero.",
            "Glosa: obligatoria (descripción del movimiento).",
            "Cuenta Tesorería Origen: obligatoria. Debe ser el código de una cuenta imputable "
            "de Caja/Banco del plan de cuentas (ver pestaña Catálogos > Plan de Cuentas).",
            "Cuenta Tesorería Destino: obligatoria SOLO si Tipo = TRASPASO (cuenta a la que "
            "llega el dinero). Debe ser distinta de la cuenta de Origen.",
            "Tercero: opcional (cliente o proveedor asociado al movimiento, ej. quién pagó o a "
            "quién se le pagó). Si se informa, debe coincidir EXACTAMENTE con una Razón Social "
            "ya cargada en Terceros.",
            "Centro de Costo: opcional. Si se informa, debe coincidir con uno ya cargado.",
        ]),
    ],
}


@app.route("/api/caja/plantilla-carga", methods=["GET"])
def plantilla_caja():
    contenido = carga_masiva.generar_plantilla(
        "Caja", _COLUMNAS_PLANTILLA_CAJA, _EJEMPLO_CAJA, _INSTRUCTIVO_CAJA
    )
    return send_file(
        contenido, as_attachment=True,
        download_name="plantilla_caja.xlsx",
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


def _fila_a_datos_caja(valores):
    return {
        "fecha_movimiento": carga_masiva.valor_texto(valores, "Fecha"),
        "tipo_flujo": carga_masiva.valor_texto(valores, "Tipo"),
        "monto_absoluto": carga_masiva.valor_numero(valores, "Monto"),
        "glosa_movimiento": carga_masiva.valor_texto(valores, "Glosa"),
        "codigo_cuenta_origen": carga_masiva.valor_texto(valores, "Cuenta Tesorería Origen"),
        "codigo_cuenta_destino": carga_masiva.valor_texto(valores, "Cuenta Tesorería Destino"),
        "tercero": carga_masiva.valor_texto(valores, "Tercero"),
        "centro_costo": carga_masiva.valor_texto(valores, "Centro de Costo"),
    }


def _validar_fila_caja(conn, datos, vistos):
    if datos["tipo_flujo"] not in ("INGRESO", "EGRESO", "TRASPASO"):
        return f"Tipo '{datos['tipo_flujo']}' inválido (debe ser INGRESO, EGRESO o TRASPASO)"
    if datos["monto_absoluto"] is None or datos["monto_absoluto"] <= 0:
        return "Monto debe ser un número mayor a cero"
    try:
        date.fromisoformat(str(datos["fecha_movimiento"])[:10])
    except ValueError:
        return f"Fecha '{datos['fecha_movimiento']}' no es una fecha válida (formato AAAA-MM-DD)"

    id_centro_costo = None
    if datos.get("centro_costo"):
        if db.DB_ENGINE == "mssql":
            cc = db.fetch_one_dict(conn, "SELECT id_centro_costo FROM tbl_centros_costo WHERE nombre_cc = ?", (datos["centro_costo"],))
        else:
            cc = db.fetch_one_dict(conn, "SELECT id_centro_costo FROM tbl_centros_costo WHERE nombre = ?", (datos["centro_costo"],))
        if not cc:
            return f"Centro de Costo '{datos['centro_costo']}' no existe"
        id_centro_costo = cc["id_centro_costo"]
    datos["_id_centro_costo"] = id_centro_costo

    datos["_id_tercero"] = None
    if datos.get("tercero"):
        if db.DB_ENGINE == "mssql":
            if not db.fetch_one_dict(conn, "SELECT 1 FROM map_clientes WHERE nombre_informal_excel = ?", (datos["tercero"],)):
                return f"Tercero '{datos['tercero']}' no está registrado en Terceros"
        else:
            tercero = db.fetch_one_dict(conn, "SELECT id_tercero FROM tbl_terceros WHERE razon_social = ?", (datos["tercero"],))
            if not tercero:
                return f"Tercero '{datos['tercero']}' no está registrado en Terceros"
            datos["_id_tercero"] = tercero["id_tercero"]

    if db.DB_ENGINE == "mssql":
        if not datos.get("codigo_cuenta_origen"):
            return "Cuenta Tesorería Origen es obligatoria"
        if not db.fetch_one_dict(
            conn, "SELECT 1 FROM cat_plan_cuentas WHERE codigo_cuenta = ? AND es_imputable = 1",
            (datos["codigo_cuenta_origen"],),
        ):
            return f"La cuenta de tesorería '{datos['codigo_cuenta_origen']}' no existe o no es imputable"
        if datos["tipo_flujo"] == "TRASPASO":
            if not datos.get("codigo_cuenta_destino"):
                return "Un TRASPASO requiere informar la Cuenta Tesorería Destino"
            if not db.fetch_one_dict(
                conn, "SELECT 1 FROM cat_plan_cuentas WHERE codigo_cuenta = ? AND es_imputable = 1",
                (datos["codigo_cuenta_destino"],),
            ):
                return f"La cuenta de tesorería destino '{datos['codigo_cuenta_destino']}' no existe o no es imputable"
            if datos["codigo_cuenta_destino"] == datos["codigo_cuenta_origen"]:
                return "La cuenta de Origen y Destino de un traspaso no pueden ser la misma"
    return None


def _registrar_fila_caja(conn, datos):
    if db.DB_ENGINE == "mssql":
        # El id_movimiento/id_asiento no se necesitan en la carga masiva
        # (no hay id_cuenta_contable que aplicar línea a línea aquí), pero
        # _ejecutar_movimiento_caja_mssql ya deja id_asiento persistido en
        # tbl_movimientos_caja por su cuenta.
        _ejecutar_movimiento_caja_mssql(
            conn, datos["fecha_movimiento"], datos["tipo_flujo"], datos["monto_absoluto"],
            datos["glosa_movimiento"], datos["codigo_cuenta_origen"], datos.get("codigo_cuenta_destino"),
            datos.get("tercero"), datos.get("_id_centro_costo"),
        )
        return

    conn.execute(
        """INSERT INTO tbl_movimientos_caja
           (fecha_movimiento, tipo_flujo, monto_absoluto, glosa_movimiento, id_tercero, id_centro_costo)
           VALUES (?, ?, ?, ?, ?, ?)""",
        (
            datos["fecha_movimiento"], datos["tipo_flujo"], datos["monto_absoluto"],
            datos["glosa_movimiento"], datos.get("_id_tercero"), datos.get("_id_centro_costo"),
        ),
    )


@app.route("/api/caja/carga-masiva", methods=["POST"])
def carga_masiva_caja():
    archivo = request.files.get("archivo")
    if not archivo:
        return error("Debes adjuntar un archivo .xlsx")

    conn = db.get_conn()
    try:
        reporte = carga_masiva.procesar_carga(
            archivo, _COLUMNAS_PLANTILLA_CAJA,
            ["fecha_movimiento", "tipo_flujo", "monto_absoluto", "glosa_movimiento"],
            _fila_a_datos_caja, _registrar_fila_caja, conn, validar_fn=_validar_fila_caja,
        )
    finally:
        conn.close()
    return jsonify(reporte)


# ---------------------------------------------------------------------------
# Dashboard: agregados (equivalente simplificado de vw_balance_general /
# vw_estado_resultados, calculado directo sobre las tablas operativas en
# vez de sobre dw.fact_* — ver nota de alcance en schema_sqlite.sql)
# ---------------------------------------------------------------------------

@app.route("/api/dashboard", methods=["GET"])
def dashboard():
    conn = db.get_conn()

    if db.DB_ENGINE == "mssql":
        # Estado de Resultados real (acumulado, todos los periodos), calculado
        # por el motor contable a partir de los asientos (vw_estado_resultados).
        er_rows = db.fetch_dicts(
            conn,
            """SELECT tipo_cuenta, COALESCE(SUM(monto_periodo), 0) AS total
               FROM vw_estado_resultados
               GROUP BY tipo_cuenta""",
        )
        er_por_tipo = {r["tipo_cuenta"]: r["total"] for r in er_rows}
        ingresos_total = float(er_por_tipo.get("INGRESO", 0) or 0)
        costos_gastos_total = float(er_por_tipo.get("COSTO", 0) or 0) + float(er_por_tipo.get("GASTO", 0) or 0)

        # Balance General real (saldo acumulado a la fecha, vw_balance_general).
        bg_rows = db.fetch_dicts(
            conn,
            """SELECT tipo_cuenta, COALESCE(SUM(saldo), 0) AS total
               FROM vw_balance_general
               GROUP BY tipo_cuenta""",
        )
        bg_por_tipo = {r["tipo_cuenta"]: r["total"] for r in bg_rows}
        total_activo = float(bg_por_tipo.get("ACTIVO", 0) or 0)
        total_pasivo = float(bg_por_tipo.get("PASIVO", 0) or 0)
        total_patrimonio = float(bg_por_tipo.get("PATRIMONIO", 0) or 0)

        # Saldo de caja real: suma de las cuentas imputables bajo "Disponible y
        # Equivalentes de Efectivo" (mismo filtro que /catalogos/cuentas-tesoreria).
        saldo_caja_row = db.fetch_one_dict(
            conn,
            """SELECT COALESCE(SUM(vbg.saldo), 0) AS saldo
               FROM vw_balance_general vbg
               JOIN cat_plan_cuentas cp ON cp.id_cuenta = vbg.id_cuenta
               WHERE cp.id_cuenta_padre = 111""",
        )
        saldo_caja = float(saldo_caja_row["saldo"]) if saldo_caja_row and saldo_caja_row["saldo"] is not None else 0.0

        ventas_count_row = db.fetch_one_dict(
            conn,
            "SELECT COUNT(*) AS n FROM tbl_ventas_devengadas WHERE estado_venta != 'ANULADO'",
        )
        compras_count_row = db.fetch_one_dict(
            conn,
            "SELECT COUNT(*) AS n FROM tbl_ordenes_compra WHERE estado_oc != 'ANULADA'",
        )

        # Ingresos vs. Costos+Gastos por periodo contable, para el gráfico
        # mensual (mismo formato 'YYYY-MM' que usa el modo demo sqlite).
        ingresos_por_mes = db.fetch_dicts(
            conn,
            """SELECT periodo_contable AS mes, COALESCE(SUM(monto_periodo), 0) AS neto
               FROM vw_estado_resultados
               WHERE tipo_cuenta = 'INGRESO'
               GROUP BY periodo_contable
               ORDER BY periodo_contable""",
        )
        costos_gastos_por_mes = db.fetch_dicts(
            conn,
            """SELECT periodo_contable AS mes, COALESCE(SUM(monto_periodo), 0) AS neto
               FROM vw_estado_resultados
               WHERE tipo_cuenta IN ('COSTO', 'GASTO')
               GROUP BY periodo_contable
               ORDER BY periodo_contable""",
        )

        conn.close()

        return jsonify(
            {
                "ventas_neto": ingresos_total,
                "ventas_count": ventas_count_row["n"] if ventas_count_row else 0,
                "compras_neto": costos_gastos_total,
                "compras_count": compras_count_row["n"] if compras_count_row else 0,
                "margen_bruto": ingresos_total - costos_gastos_total,
                "saldo_caja": saldo_caja,
                "ventas_por_mes": ingresos_por_mes,
                "compras_por_mes": costos_gastos_por_mes,
                # Balance General real: no consumido todavía por el frontend
                # actual (solo tiene tarjetas de ventas/compras/margen/caja),
                # se expone ya en la API para la próxima iteración del Dashboard.
                "total_activo": total_activo,
                "total_pasivo": total_pasivo,
                "total_patrimonio": total_patrimonio,
            }
        )

    # ---- Modo demo (sqlite): sin motor contable real, se aproxima el
    # Dashboard sumando directo sobre las tablas operativas. ----
    ventas = conn.execute(
        "SELECT COALESCE(SUM(monto_neto),0) AS neto, COUNT(*) AS n "
        "FROM tbl_ventas_devengadas WHERE estado_venta != 'ANULADO'"
    ).fetchone()
    compras = conn.execute(
        "SELECT COALESCE(SUM(monto_neto),0) AS neto, COUNT(*) AS n "
        "FROM tbl_compras_gastos WHERE estado_compra != 'ANULADA'"
    ).fetchone()

    caja_rows = conn.execute(
        "SELECT tipo_flujo, COALESCE(SUM(monto_absoluto),0) AS total "
        "FROM tbl_movimientos_caja GROUP BY tipo_flujo"
    ).fetchall()
    caja_por_tipo = {r["tipo_flujo"]: r["total"] for r in caja_rows}
    saldo_caja = (
        caja_por_tipo.get("INGRESO", 0)
        + caja_por_tipo.get("TRASPASO_HASTA", 0)
        - caja_por_tipo.get("EGRESO", 0)
        - caja_por_tipo.get("TRASPASO_DESDE", 0)
    )

    ventas_por_mes = conn.execute(
        """SELECT substr(fecha_emision,1,7) AS mes, COALESCE(SUM(monto_neto),0) AS neto
           FROM tbl_ventas_devengadas WHERE estado_venta != 'ANULADO'
           GROUP BY mes ORDER BY mes"""
    ).fetchall()
    compras_por_mes = conn.execute(
        """SELECT substr(fecha_emision,1,7) AS mes, COALESCE(SUM(monto_neto),0) AS neto
           FROM tbl_compras_gastos WHERE estado_compra != 'ANULADA'
           GROUP BY mes ORDER BY mes"""
    ).fetchall()

    conn.close()

    margen_bruto = ventas["neto"] - compras["neto"]

    return jsonify(
        {
            "ventas_neto": ventas["neto"],
            "ventas_count": ventas["n"],
            "compras_neto": compras["neto"],
            "compras_count": compras["n"],
            "margen_bruto": margen_bruto,
            "saldo_caja": saldo_caja,
            "ventas_por_mes": rows_to_dicts(ventas_por_mes),
            "compras_por_mes": rows_to_dicts(compras_por_mes),
        }
    )



# ---------------------------------------------------------------------------
# Informes Financieros Avanzados (Controller): Balance de 8 Columnas y
# Comparación entre Periodos. Solo tienen sentido en modo mssql, porque
# dependen de un plan de cuentas real (cat_plan_cuentas) que el prototipo
# SQLite no modela.
# ---------------------------------------------------------------------------

def _obtener_balance_ocho_columnas():
    """Devuelve (cuentas, totales) desde vw_balance_ocho_columnas. Factorizado
    para que lo use tanto el endpoint JSON como el de exportación a Excel,
    sin duplicar la consulta ni la suma de totales."""
    conn = db.get_conn()
    cuentas = db.fetch_dicts(
        conn,
        """SELECT codigo_cuenta, nombre_cuenta, tipo_cuenta, naturaleza,
                  suma_debe, suma_haber, saldo_deudor, saldo_acreedor,
                  inventario_activo, inventario_pasivo, inventario_patrimonio,
                  perdida, ganancia
           FROM vw_balance_ocho_columnas
           ORDER BY codigo_cuenta""",
    )
    conn.close()

    totales = {
        "suma_debe": 0.0, "suma_haber": 0.0,
        "saldo_deudor": 0.0, "saldo_acreedor": 0.0,
        "inventario_activo": 0.0, "inventario_pasivo": 0.0, "inventario_patrimonio": 0.0,
        "perdida": 0.0, "ganancia": 0.0,
    }
    for c in cuentas:
        for clave in totales:
            totales[clave] += float(c[clave] or 0)
    return cuentas, totales


@app.route("/api/informes/balance-8-columnas", methods=["GET"])
def informe_balance_ocho_columnas():
    if db.DB_ENGINE != "mssql":
        return jsonify({"modo_demo": True, "cuentas": []})

    cuentas, totales = _obtener_balance_ocho_columnas()
    return jsonify({"modo_demo": False, "cuentas": cuentas, "totales": totales})


@app.route("/api/informes/balance-8-columnas/export", methods=["GET"])
def exportar_balance_ocho_columnas():
    if db.DB_ENGINE != "mssql":
        return error("La exportación a Excel requiere el motor contable real (DB_ENGINE=mssql).", 400)

    cuentas, totales = _obtener_balance_ocho_columnas()
    wb = excel_export.libro_nuevo()
    excel_export.agregar_hoja_balance_ocho_columnas(wb, cuentas, totales)
    return send_file(
        excel_export.a_bytes(wb),
        as_attachment=True,
        download_name=excel_export.nombre_archivo("balance_8_columnas"),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


def _mes_anterior(periodo):
    """'YYYY-MM' -> 'YYYY-MM' del mes calendario inmediatamente anterior."""
    anio, mes = int(periodo[:4]), int(periodo[5:7])
    if mes == 1:
        anio, mes = anio - 1, 12
    else:
        mes -= 1
    return f"{anio:04d}-{mes:02d}"


def _mismo_mes_anio_anterior(periodo):
    """'YYYY-MM' -> mismo mes, un año antes."""
    anio, mes = int(periodo[:4]), int(periodo[5:7])
    return f"{anio - 1:04d}-{mes:02d}"


def _variacion(actual, base):
    """Variación absoluta y porcentual de 'actual' respecto a 'base'.
    Devuelve None en ambos campos si no hay dato base con que comparar
    (periodo inexistente), y porcentual None si la base es 0 (evita
    división por cero cuando se parte de cero)."""
    if base is None:
        return {"absoluta": None, "porcentual": None}
    absoluta = actual - base
    porcentual = (absoluta / base * 100.0) if base != 0 else None
    return {"absoluta": absoluta, "porcentual": porcentual}


def calcular_comparacion_periodos(filas):
    """Recibe una lista de dicts {mes, ingresos, costos_gastos, resultado}
    (uno por periodo 'YYYY-MM', ya agregados) y agrega, a cada uno, sus
    variaciones mes-a-mes (MoM) y respecto al mismo mes del año anterior
    (YoY). También arma el acumulado año-a-la-fecha (YTD) por año,
    comparado contra el mismo rango del año anterior. Es una función pura
    (sin acceso a BD) para poder testearla directo con datos de ejemplo.
    """
    por_mes = {f["mes"]: f for f in filas}

    periodos = []
    for fila in sorted(filas, key=lambda f: f["mes"]):
        mes = fila["mes"]
        anterior = por_mes.get(_mes_anterior(mes))
        mismo_anio_anterior = por_mes.get(_mismo_mes_anio_anterior(mes))

        entrada = dict(fila)
        entrada["var_mom"] = {
            "ingresos": _variacion(fila["ingresos"], anterior["ingresos"] if anterior else None),
            "costos_gastos": _variacion(fila["costos_gastos"], anterior["costos_gastos"] if anterior else None),
            "resultado": _variacion(fila["resultado"], anterior["resultado"] if anterior else None),
        }
        entrada["var_yoy"] = {
            "ingresos": _variacion(fila["ingresos"], mismo_anio_anterior["ingresos"] if mismo_anio_anterior else None),
            "costos_gastos": _variacion(fila["costos_gastos"], mismo_anio_anterior["costos_gastos"] if mismo_anio_anterior else None),
            "resultado": _variacion(fila["resultado"], mismo_anio_anterior["resultado"] if mismo_anio_anterior else None),
        }
        periodos.append(entrada)

    # Acumulado Año a la Fecha (YTD): para cada año presente, se acumula
    # Enero..mes_X y se compara contra el mismo rango (Enero..mes_X) del
    # año anterior, mes a mes (no contra el año completo anterior).
    anios = sorted({int(f["mes"][:4]) for f in filas})
    ytd = []
    for anio in anios:
        meses_anio = sorted(m for m in por_mes if m.startswith(f"{anio:04d}-"))
        acumulado = {"ingresos": 0.0, "costos_gastos": 0.0, "resultado": 0.0}
        acumulado_anio_anterior = {"ingresos": 0.0, "costos_gastos": 0.0, "resultado": 0.0}
        hay_anio_anterior = True
        for m in meses_anio:
            for clave in acumulado:
                acumulado[clave] += por_mes[m][clave]
            previo = por_mes.get(_mismo_mes_anio_anterior(m))
            if previo is None:
                hay_anio_anterior = False
                continue
            for clave in acumulado_anio_anterior:
                acumulado_anio_anterior[clave] += previo[clave]

        ultimo_mes = meses_anio[-1][5:7] if meses_anio else None
        entrada_ytd = {
            "anio": anio,
            "hasta_mes": ultimo_mes,
            "ingresos_ytd": acumulado["ingresos"],
            "costos_gastos_ytd": acumulado["costos_gastos"],
            "resultado_ytd": acumulado["resultado"],
        }
        if hay_anio_anterior and meses_anio:
            entrada_ytd["var_yoy_ytd"] = {
                "ingresos": _variacion(acumulado["ingresos"], acumulado_anio_anterior["ingresos"]),
                "costos_gastos": _variacion(acumulado["costos_gastos"], acumulado_anio_anterior["costos_gastos"]),
                "resultado": _variacion(acumulado["resultado"], acumulado_anio_anterior["resultado"]),
            }
        else:
            entrada_ytd["var_yoy_ytd"] = {
                "ingresos": {"absoluta": None, "porcentual": None},
                "costos_gastos": {"absoluta": None, "porcentual": None},
                "resultado": {"absoluta": None, "porcentual": None},
            }
        ytd.append(entrada_ytd)

    return {"periodos": periodos, "ytd": ytd}


def _obtener_comparacion_periodos():
    """Devuelve {'periodos':.., 'ytd':..} desde vw_estado_resultados. Factorizado
    para que lo use tanto el endpoint JSON como el de exportación a Excel."""
    conn = db.get_conn()
    filas_er = db.fetch_dicts(
        conn,
        """SELECT periodo_contable AS mes, tipo_cuenta, COALESCE(SUM(monto_periodo), 0) AS total
           FROM vw_estado_resultados
           GROUP BY periodo_contable, tipo_cuenta""",
    )
    conn.close()

    por_mes = {}
    for f in filas_er:
        fila = por_mes.setdefault(f["mes"], {"mes": f["mes"], "ingresos": 0.0, "costos_gastos": 0.0})
        if f["tipo_cuenta"] == "INGRESO":
            fila["ingresos"] += float(f["total"] or 0)
        elif f["tipo_cuenta"] in ("COSTO", "GASTO"):
            fila["costos_gastos"] += float(f["total"] or 0)
    for fila in por_mes.values():
        fila["resultado"] = fila["ingresos"] - fila["costos_gastos"]

    return calcular_comparacion_periodos(list(por_mes.values()))


@app.route("/api/informes/comparacion-periodos", methods=["GET"])
def informe_comparacion_periodos():
    if db.DB_ENGINE != "mssql":
        return jsonify({"modo_demo": True, "periodos": [], "ytd": []})

    resultado = _obtener_comparacion_periodos()
    return jsonify({"modo_demo": False, **resultado})


@app.route("/api/informes/comparacion-periodos/export", methods=["GET"])
def exportar_comparacion_periodos():
    if db.DB_ENGINE != "mssql":
        return error("La exportación a Excel requiere el motor contable real (DB_ENGINE=mssql).", 400)

    resultado = _obtener_comparacion_periodos()
    wb = excel_export.libro_nuevo()
    excel_export.agregar_hojas_comparacion_periodos(wb, resultado["periodos"], resultado["ytd"])
    return send_file(
        excel_export.a_bytes(wb),
        as_attachment=True,
        download_name=excel_export.nombre_archivo("comparacion_periodos"),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )



# ---------------------------------------------------------------------------
# Informes Financieros Avanzados: KPIs de Liquidez, Apalancamiento y
# Rentabilidad. Requiere cat_plan_cuentas.clasificacion_corriente
# (sql/agregar_clasificacion_corriente.sql) para la parte de Liquidez.
# ---------------------------------------------------------------------------

def _razon(numerador, denominador):
    """Division segura: None si el denominador es 0 (ratio no definido),
    en vez de reventar o devolver infinito."""
    if not denominador:
        return None
    return numerador / denominador


def _pct(numerador, denominador):
    r = _razon(numerador, denominador)
    return None if r is None else r * 100.0


def calcular_kpis(cuentas_balance, totales_resultado):
    """KPIs estandar de controller (formulas de finanzas corporativas, no
    criterios propios). cuentas_balance: lista de dicts {codigo_cuenta,
    tipo_cuenta, clasificacion_corriente, saldo} (una fila por cuenta
    imputable de Balance, ej. desde vw_balance_general). totales_resultado:
    dict {'INGRESO':..,'COSTO':..,'GASTO':..} ya agregados (ej. desde
    vw_estado_resultados). Funcion pura, testeable sin DB.

    'Inventario', para la Prueba Acida, se identifica por el codigo_cuenta
    del grupo 'Existencias e Inventarios' (1.1.04.*) del plan de cuentas
    estandar cargado -- una convencion de ESTE plan de cuentas, no un
    estandar universal, documentada aqui por si el plan de cuentas cambia.
    """
    activo_total = sum(c["saldo"] for c in cuentas_balance if c["tipo_cuenta"] == "ACTIVO")
    pasivo_total = sum(c["saldo"] for c in cuentas_balance if c["tipo_cuenta"] == "PASIVO")
    patrimonio_total = sum(c["saldo"] for c in cuentas_balance if c["tipo_cuenta"] == "PATRIMONIO")
    activo_corriente = sum(
        c["saldo"] for c in cuentas_balance
        if c["tipo_cuenta"] == "ACTIVO" and c.get("clasificacion_corriente") is True
    )
    pasivo_corriente = sum(
        c["saldo"] for c in cuentas_balance
        if c["tipo_cuenta"] == "PASIVO" and c.get("clasificacion_corriente") is True
    )
    inventario = sum(
        c["saldo"] for c in cuentas_balance
        if str(c.get("codigo_cuenta") or "").startswith("1.1.04.")
    )

    ingresos = totales_resultado.get("INGRESO", 0.0)
    costo = totales_resultado.get("COSTO", 0.0)
    gasto = totales_resultado.get("GASTO", 0.0)
    resultado_neto = ingresos - costo - gasto

    return {
        "liquidez": {
            "activo_corriente": activo_corriente,
            "pasivo_corriente": pasivo_corriente,
            "inventario": inventario,
            "capital_trabajo": activo_corriente - pasivo_corriente,
            "razon_corriente": _razon(activo_corriente, pasivo_corriente),
            "prueba_acida": _razon(activo_corriente - inventario, pasivo_corriente),
        },
        "apalancamiento": {
            "activo_total": activo_total,
            "pasivo_total": pasivo_total,
            "patrimonio_total": patrimonio_total,
            "endeudamiento": _razon(pasivo_total, activo_total),
            "deuda_patrimonio": _razon(pasivo_total, patrimonio_total),
        },
        "rentabilidad": {
            "ingresos": ingresos,
            "costo": costo,
            "gasto": gasto,
            "resultado_neto": resultado_neto,
            "margen_bruto_pct": _pct(ingresos - costo, ingresos),
            "margen_neto_pct": _pct(resultado_neto, ingresos),
            "roe_pct": _pct(resultado_neto, patrimonio_total),
            "roa_pct": _pct(resultado_neto, activo_total),
        },
    }


def _obtener_kpis():
    """Devuelve el dict de KPIs (liquidez/apalancamiento/rentabilidad).
    Factorizado para que lo use tanto el endpoint JSON como el de
    exportación a Excel."""
    conn = db.get_conn()
    cuentas_balance = db.fetch_dicts(
        conn,
        """SELECT codigo_cuenta, tipo_cuenta, clasificacion_corriente, saldo
           FROM vw_balance_general""",
    )
    filas_resultado = db.fetch_dicts(
        conn,
        """SELECT tipo_cuenta, COALESCE(SUM(monto_periodo), 0) AS total
           FROM vw_estado_resultados
           GROUP BY tipo_cuenta""",
    )
    conn.close()

    for c in cuentas_balance:
        valor = c.get("clasificacion_corriente")
        c["clasificacion_corriente"] = None if valor is None else bool(valor)
        c["saldo"] = float(c["saldo"] or 0)

    totales_resultado = {f["tipo_cuenta"]: float(f["total"] or 0) for f in filas_resultado}

    return calcular_kpis(cuentas_balance, totales_resultado)


@app.route("/api/informes/kpis", methods=["GET"])
def informe_kpis():
    if db.DB_ENGINE != "mssql":
        return jsonify({"modo_demo": True})

    kpis = _obtener_kpis()
    return jsonify({"modo_demo": False, **kpis})


@app.route("/api/informes/kpis/export", methods=["GET"])
def exportar_kpis():
    if db.DB_ENGINE != "mssql":
        return error("La exportación a Excel requiere el motor contable real (DB_ENGINE=mssql).", 400)

    kpis = _obtener_kpis()
    wb = excel_export.libro_nuevo()
    excel_export.agregar_hoja_kpis(wb, kpis)
    return send_file(
        excel_export.a_bytes(wb),
        as_attachment=True,
        download_name=excel_export.nombre_archivo("kpis"),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )



# ---------------------------------------------------------------------------
# Informes Financieros Avanzados: EBITDA y Estado de Resultados en
# formato cascada estándar. Requiere cat_plan_cuentas.subclasificacion_resultado
# (sql/agregar_subclasificacion_resultado.sql).
# ---------------------------------------------------------------------------

def calcular_cascada_resultados(filas):
    """filas: list of dicts {subclasificacion_resultado, tipo_cuenta,
    total} -- una fila por combinación subclasificacion/tipo_cuenta ya
    agregada en SQL (ej. desde vw_estado_resultados cruzada con
    cat_plan_cuentas). Funcion pura, testeable sin DB.

    'sin_clasificar' acumula cualquier cuenta de tipo COSTO/GASTO sin
    subclasificacion_resultado asignada (ej. una cuenta nueva agregada
    al plan sin declarar este valor -- ver sql/agregar_subclasificacion_resultado.sql).
    Se resta en la última línea antes de Resultado Neto para que el
    total de la cascada NUNCA se desvíe del resultado_neto ya validado
    en el Dashboard/KPIs, aunque quede una cuenta por clasificar.
    """
    def total_por(pred):
        return sum(float(f.get("total") or 0) for f in filas if pred(f))

    ingresos = total_por(lambda f: f["tipo_cuenta"] == "INGRESO")
    costo_venta = total_por(lambda f: f.get("subclasificacion_resultado") == "COSTO_VENTA")
    gav = total_por(lambda f: f.get("subclasificacion_resultado") == "GAV")
    dep_amort = total_por(lambda f: f.get("subclasificacion_resultado") == "DEPRECIACION_AMORTIZACION")
    financiero = total_por(lambda f: f.get("subclasificacion_resultado") == "FINANCIERO")
    impuesto = total_por(lambda f: f.get("subclasificacion_resultado") == "IMPUESTO")
    sin_clasificar = total_por(
        lambda f: f["tipo_cuenta"] in ("COSTO", "GASTO") and not f.get("subclasificacion_resultado")
    )

    resultado_bruto = ingresos - costo_venta
    ebitda = resultado_bruto - gav
    ebit = ebitda - dep_amort
    ebt = ebit - financiero
    resultado_neto = ebt - impuesto - sin_clasificar

    return {
        "ingresos": ingresos,
        "costo_venta": costo_venta,
        "resultado_bruto": resultado_bruto,
        "gav": gav,
        "ebitda": ebitda,
        "depreciacion_amortizacion": dep_amort,
        "ebit": ebit,
        "resultado_financiero": financiero,
        "ebt": ebt,
        "impuesto_renta": impuesto,
        "sin_clasificar": sin_clasificar,
        "resultado_neto": resultado_neto,
    }


def _obtener_cascada_resultados():
    """Factorizado para que lo use tanto el endpoint JSON como el de
    exportación a Excel (mismo patrón que _obtener_kpis)."""
    conn = db.get_conn()
    filas = db.fetch_dicts(
        conn,
        """SELECT cp.subclasificacion_resultado, er.tipo_cuenta,
                  COALESCE(SUM(er.monto_periodo), 0) AS total
           FROM vw_estado_resultados er
           INNER JOIN cat_plan_cuentas cp ON cp.id_cuenta = er.id_cuenta
           GROUP BY cp.subclasificacion_resultado, er.tipo_cuenta""",
    )
    conn.close()

    for f in filas:
        f["total"] = float(f["total"] or 0)

    return calcular_cascada_resultados(filas)


@app.route("/api/informes/estado-resultados-cascada", methods=["GET"])
def informe_cascada_resultados():
    if db.DB_ENGINE != "mssql":
        return jsonify({"modo_demo": True})

    cascada = _obtener_cascada_resultados()
    return jsonify({"modo_demo": False, **cascada})


@app.route("/api/informes/estado-resultados-cascada/export", methods=["GET"])
def exportar_cascada_resultados():
    if db.DB_ENGINE != "mssql":
        return error("La exportación a Excel requiere el motor contable real (DB_ENGINE=mssql).", 400)

    cascada = _obtener_cascada_resultados()
    wb = excel_export.libro_nuevo()
    excel_export.agregar_hoja_cascada_resultados(wb, cascada)
    return send_file(
        excel_export.a_bytes(wb),
        as_attachment=True,
        download_name=excel_export.nombre_archivo("estado_resultados_cascada"),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


# ---------------------------------------------------------------------------
# Fase 6: Regularización de costeo estándar vs. real para Honorarios
# Subcontratados (ítems SERVICIO), al cierre del periodo. Requiere
# cat_plan_cuentas 5115 (sql/agregar_variacion_costeo_honorarios.sql) y el
# stored procedure sp_cerrar_variacion_honorarios (sql/sp_cerrar_variacion_
# honorarios.sql). Ver Hallazgo #21 del plan del proyecto para el detalle
# del problema que resuelve (doble conteo de honorarios: una vez al
# vender el Servicio a costo estándar, otra vez al comprar el honorario
# real) y la convención de catálogo que requiere: para que la compra de
# un honorario real "regularice" lo aplicado en vez de duplicar el gasto,
# el Producto/Servicio que representa ese honorario real debe tener su
# id_cuenta_clearing_compra (sql/agregar_cuenta_clearing_compra_productos.sql)
# apuntando a la cuenta 2125 (Honorarios Profesionales por Pagar). NO usar
# id_cuenta_costo_gasto para esto -- ese campo también lo lee
# sp_procesar_venta_externa (rama SERVICIO) para el costo estándar de la
# propia venta, y apuntarlo a 2125 anula ese efecto (ver corrección en
# Hallazgo #21).
# ---------------------------------------------------------------------------

@app.route("/api/cierre/variacion-honorarios/saldo-pendiente", methods=["GET"])
def saldo_pendiente_variacion_honorarios():
    if db.DB_ENGINE != "mssql":
        return jsonify({"modo_demo": True})

    conn = db.get_conn()
    fila = db.fetch_one_dict(
        conn,
        """SELECT ISNULL(SUM(haber), 0) - ISNULL(SUM(debe), 0) AS saldo
           FROM tbl_asientos_detalle WHERE id_cuenta = 2125""",
    )
    conn.close()
    saldo = float((fila or {}).get("saldo") or 0)
    return jsonify({"modo_demo": False, "saldo_pendiente": saldo})


@app.route("/api/cierre/variacion-honorarios", methods=["POST"])
def cerrar_variacion_honorarios():
    if db.DB_ENGINE != "mssql":
        return error("El cierre de variación requiere el motor contable real (DB_ENGINE=mssql).", 400)

    payload = request.get_json(force=True) or {}
    missing = require_fields(payload, ["periodo_contable", "fecha_asiento"])
    if missing:
        return error(missing)

    conn = db.get_conn()
    try:
        cur = conn.execute(
            "EXEC dbo.sp_cerrar_variacion_honorarios @periodo_contable = ?, @fecha_asiento = ?",
            (payload["periodo_contable"], payload["fecha_asiento"]),
        )
        fila = cur.fetchone()
        conn.commit()
    except Exception as exc:
        try:
            conn.rollback()
        except Exception:
            pass
        conn.close()
        return error(f"No se pudo cerrar la variación: {exc}")
    conn.close()

    id_asiento = fila[0] if fila else None
    monto = float(fila[1]) if fila and fila[1] is not None else 0.0
    return jsonify({
        "id_asiento": id_asiento,
        "monto_regularizado": monto,
        "regularizado": id_asiento is not None,
    })


if __name__ == "__main__":
    db.init_db()
    port = int(os.environ.get("PORT", 5000))
    app.run(host="0.0.0.0", port=port, debug=True)
