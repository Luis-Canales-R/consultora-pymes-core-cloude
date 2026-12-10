// app.js — Plataforma de Control de Gestión (MVP)
// Lógica de navegación + llamadas a la API REST (ver backend/app.py).

const API = "/api";

// ---------------------------------------------------------------------------
// Utilidades
// ---------------------------------------------------------------------------

function fmtMoney(n) {
  const v = Number(n || 0);
  return v.toLocaleString("es-CL", { style: "currency", currency: "CLP", maximumFractionDigits: 0 });
}

function fmtFecha(f) {
  if (!f) return "";
  return f.slice(0, 10);
}

async function apiGet(path) {
  const res = await fetch(`${API}${path}`);
  if (!res.ok) throw new Error((await res.json()).error || "Error al consultar");
  return res.json();
}

async function apiPost(path, payload) {
  const res = await fetch(`${API}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || "Error al guardar");
  return data;
}

async function apiPut(path, payload) {
  const res = await fetch(`${API}${path}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(payload),
  });
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || "Error al guardar los cambios");
  return data;
}

async function apiDelete(path) {
  const res = await fetch(`${API}${path}`, { method: "DELETE" });
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || "Error al desactivar");
  return data;
}

function showMsg(elId, text, ok = true) {
  const el = document.getElementById(elId);
  if (!el) return;
  el.textContent = text;
  el.className = "form-msg " + (ok ? "ok" : "err");
  setTimeout(() => {
    el.textContent = "";
    el.className = "form-msg";
  }, 4000);
}

function formToPayload(form) {
  const data = new FormData(form);
  const payload = {};
  for (const el of form.elements) {
    if (!el.name) continue;
    if (el.type === "checkbox") {
      payload[el.name] = el.checked;
    } else if (data.has(el.name)) {
      const v = data.get(el.name);
      payload[el.name] = v === "" ? null : v;
    }
  }
  return payload;
}

// ---------------------------------------------------------------------------
// Navegación entre vistas
// ---------------------------------------------------------------------------

function initNav() {
  const buttons = document.querySelectorAll(".nav-btn");
  buttons.forEach((btn) => {
    btn.addEventListener("click", () => {
      buttons.forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      document.querySelectorAll(".view").forEach((v) => v.classList.remove("active"));
      document.getElementById(`view-${btn.dataset.view}`).classList.add("active");

      if (btn.dataset.view === "dashboard") loadDashboard();
      if (btn.dataset.view === "ventas") loadVentas();
      if (btn.dataset.view === "compras") loadCompras();
      if (btn.dataset.view === "caja") loadCaja();
      if (btn.dataset.view === "cobros-pagos") loadCobrosYPagos();
      if (btn.dataset.view === "flujo-caja") loadFlujoCaja();
      if (btn.dataset.view === "compromisos-creditos") loadCompromisosYCreditos();
      if (btn.dataset.view === "catalogos") loadCatalogos();
      if (btn.dataset.view === "informes") loadInformes();
    });
  });
}

// ---------------------------------------------------------------------------
// Catálogos compartidos (selects de tercero / centro de costo)
// ---------------------------------------------------------------------------

let CACHE_TERCEROS = [];
let CACHE_CENTROS = [];
let CACHE_PRODUCTOS = [];
let CACHE_CUENTAS_TESORERIA = [];
let CACHE_PLAN_CUENTAS = [];

async function refreshCatalogCaches() {
  [CACHE_TERCEROS, CACHE_CENTROS, CACHE_PRODUCTOS, CACHE_CUENTAS_TESORERIA, CACHE_PLAN_CUENTAS] = await Promise.all([
    apiGet("/terceros"),
    apiGet("/centros_costo"),
    apiGet("/productos"),
    apiGet("/catalogos/cuentas-tesoreria"),
    apiGet("/catalogos/plan-cuentas"),
  ]);
}

function fillTerceroSelects(role) {
  const selects = document.querySelectorAll(`select[data-role="${role}"], select[name="id_tercero"]`);
  selects.forEach((sel) => {
    const current = sel.value;
    const roleFilter = sel.dataset.role;
    const opts = CACHE_TERCEROS.filter((t) => {
      if (roleFilter === "cliente") return !!t.es_cliente;
      if (roleFilter === "proveedor") return !!t.es_proveedor;
      return true;
    });
    const placeholder = sel.querySelector('option[value=""]');
    sel.innerHTML = "";
    if (placeholder) sel.appendChild(placeholder);
    else if (!sel.hasAttribute("required")) {
      const o = document.createElement("option");
      o.value = "";
      o.textContent = "(ninguno)";
      sel.appendChild(o);
    }
    opts.forEach((t) => {
      const o = document.createElement("option");
      o.value = t.id_tercero;
      o.textContent = `${t.razon_social} (${t.codigo_tercero})`;
      sel.appendChild(o);
    });
    if (current) sel.value = current;
  });
}

function fillCentroSelects() {
  document.querySelectorAll('select[name="id_centro_costo"]').forEach((sel) => {
    const current = sel.value;
    const placeholder = sel.querySelector('option[value=""]');
    sel.innerHTML = "";
    if (placeholder) sel.appendChild(placeholder);
    CACHE_CENTROS.forEach((c) => {
      const o = document.createElement("option");
      o.value = c.id_centro_costo;
      o.textContent = c.nombre;
      sel.appendChild(o);
    });
    if (current) sel.value = current;
  });
}

function fillProductoSelects() {
  document.querySelectorAll('select[name="id_item"], select.producto-select').forEach((sel) => {
    const current = sel.value;
    const placeholder = sel.querySelector('option[value=""]');
    sel.innerHTML = "";
    if (placeholder) sel.appendChild(placeholder);
    CACHE_PRODUCTOS.forEach((p) => {
      const o = document.createElement("option");
      o.value = p.id_item;
      o.textContent = `${p.nombre} (${p.sku_codigo})`;
      sel.appendChild(o);
    });
    if (current) sel.value = current;
  });
}

function fillCuentaTesoreriaSelects() {
  document.querySelectorAll("select.cuenta-tesoreria-select").forEach((sel) => {
    const current = sel.value;
    sel.innerHTML = "";
    CACHE_CUENTAS_TESORERIA.forEach((c) => {
      const o = document.createElement("option");
      o.value = c.codigo_cuenta;
      o.textContent = c.nombre_cuenta;
      sel.appendChild(o);
    });
    if (current) sel.value = current;
  });
}

function fillPlanCuentasSelects() {
  document.querySelectorAll("select#caja-cuenta-contable, select.plan-cuentas-select").forEach((sel) => {
    const current = sel.value;
    const placeholder = sel.querySelector('option[value=""]');
    sel.innerHTML = "";
    if (placeholder) sel.appendChild(placeholder);
    CACHE_PLAN_CUENTAS.forEach((c) => {
      const o = document.createElement("option");
      o.value = c.id_cuenta;
      o.textContent = `${c.codigo_cuenta} ${c.nombre_cuenta}`;
      sel.appendChild(o);
    });
    if (current) sel.value = current;
  });
}

async function refreshAllSelects() {
  await refreshCatalogCaches();
  fillTerceroSelects("cliente");
  fillTerceroSelects("proveedor");
  fillCentroSelects();
  fillProductoSelects();
  fillCuentaTesoreriaSelects();
  fillPlanCuentasSelects();
}

// ---------------------------------------------------------------------------
// Dashboard
// ---------------------------------------------------------------------------

async function loadDashboard() {
  try {
    const d = await apiGet("/dashboard");
    document.getElementById("kpi-ventas").textContent = fmtMoney(d.ventas_neto);
    document.getElementById("kpi-ventas-n").textContent = `${d.ventas_count} ventas`;
    document.getElementById("kpi-compras").textContent = fmtMoney(d.compras_neto);
    document.getElementById("kpi-compras-n").textContent = `${d.compras_count} documentos`;
    document.getElementById("kpi-margen").textContent = fmtMoney(d.margen_bruto);
    document.getElementById("kpi-caja").textContent = fmtMoney(d.saldo_caja);

    const panelBG = document.getElementById("panel-balance-general");
    const tieneBalanceReal = d.total_activo !== undefined;
    panelBG.style.display = tieneBalanceReal ? "" : "none";
    if (tieneBalanceReal) {
      document.getElementById("kpi-activo").textContent = fmtMoney(d.total_activo);
      document.getElementById("kpi-pasivo").textContent = fmtMoney(d.total_pasivo);
      document.getElementById("kpi-patrimonio").textContent = fmtMoney(d.total_patrimonio);
      document.getElementById("kpi-cuadratura").textContent = fmtMoney(
        d.total_activo - d.total_pasivo - d.total_patrimonio
      );
    }

    const meses = new Map();
    d.ventas_por_mes.forEach((r) => meses.set(r.mes, { mes: r.mes, ventas: r.neto, compras: 0 }));
    d.compras_por_mes.forEach((r) => {
      const row = meses.get(r.mes) || { mes: r.mes, ventas: 0, compras: 0 };
      row.compras = r.neto;
      meses.set(r.mes, row);
    });
    const tbody = document.querySelector("#tabla-meses tbody");
    tbody.innerHTML = "";
    [...meses.values()]
      .sort((a, b) => a.mes.localeCompare(b.mes))
      .forEach((r) => {
        const tr = document.createElement("tr");
        tr.innerHTML = `<td>${r.mes}</td><td>${fmtMoney(r.ventas)}</td><td>${fmtMoney(r.compras)}</td>`;
        tbody.appendChild(tr);
      });
  } catch (e) {
    console.error(e);
  }
}

// ---------------------------------------------------------------------------
// Ventas
// ---------------------------------------------------------------------------

async function loadVentas() {
  await refreshAllSelects();
  const rows = await apiGet("/ventas");
  const tbody = document.querySelector("#tabla-ventas tbody");
  tbody.innerHTML = "";
  rows.forEach((v) => {
    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td>${v.folio_factura}</td>
      <td>${v.cliente}</td>
      <td>${v.centro_costo || "—"}</td>
      <td>${fmtFecha(v.fecha_emision)}</td>
      <td>${v.fecha_vencimiento ? fmtFecha(v.fecha_vencimiento) : "—"}</td>
      <td>${fmtMoney(v.monto_neto)}</td>
      <td>${fmtMoney(v.monto_iva)}</td>
      <td>${fmtMoney(v.monto_total)}</td>
      <td>${v.estado_venta}</td>`;
    tbody.appendChild(tr);
  });
}

// Constructor de líneas reutilizable por Ventas y Compras: un documento
// (folio) puede traer varios ítems distintos, igual que en un ERP real
// (encabezado una vez + tabla de líneas + un solo envío atómico). `prefix`
// es "venta" o "compra"; se espera encontrar en el DOM:
//   #{prefix}-linea-item (select.producto-select), #{prefix}-linea-cantidad,
//   #{prefix}-linea-precio, #{prefix}-linea-subtotal (solo lectura),
//   #{prefix}-agregar-linea (botón), #{prefix}-lineas-tabla (tabla),
//   #{prefix}-total-neto (texto totalizador)
function crearConstructorLineas(prefix) {
  const selProducto = document.getElementById(`${prefix}-linea-item`);
  const inputCantidad = document.getElementById(`${prefix}-linea-cantidad`);
  const inputPrecio = document.getElementById(`${prefix}-linea-precio`);
  const inputSubtotal = document.getElementById(`${prefix}-linea-subtotal`);
  const btnAgregar = document.getElementById(`${prefix}-agregar-linea`);
  const tbody = document.querySelector(`#${prefix}-lineas-tabla tbody`);
  const totalNetoEl = document.getElementById(`${prefix}-total-neto`);

  let lineas = [];

  function recalcularPreview() {
    const cantidad = parseFloat(inputCantidad.value);
    const precio = parseFloat(inputPrecio.value);
    inputSubtotal.value = !isNaN(cantidad) && !isNaN(precio) ? fmtMoney(cantidad * precio) : "";
  }

  function render() {
    tbody.innerHTML = "";
    lineas.forEach((l, i) => {
      const tr = document.createElement("tr");
      tr.innerHTML = `
        <td>${l.nombre}</td>
        <td>${l.cantidad}</td>
        <td>${fmtMoney(l.precio_unitario)}</td>
        <td>${fmtMoney(l.cantidad * l.precio_unitario)}</td>
        <td><button type="button" class="btn-quitar-linea" data-idx="${i}">Quitar</button></td>`;
      tbody.appendChild(tr);
    });
    const totalNeto = lineas.reduce((acc, l) => acc + l.cantidad * l.precio_unitario, 0);
    totalNetoEl.textContent = fmtMoney(totalNeto);
    tbody.querySelectorAll(".btn-quitar-linea").forEach((btn) => {
      btn.addEventListener("click", () => {
        lineas.splice(Number(btn.dataset.idx), 1);
        render();
      });
    });
  }

  selProducto.addEventListener("change", () => {
    const p = CACHE_PRODUCTOS.find((x) => String(x.id_item) === selProducto.value);
    if (p && p.precio_venta_base != null) inputPrecio.value = p.precio_venta_base;
    recalcularPreview();
  });
  inputCantidad.addEventListener("input", recalcularPreview);
  inputPrecio.addEventListener("input", recalcularPreview);

  btnAgregar.addEventListener("click", () => {
    const idItem = selProducto.value;
    const cantidad = parseFloat(inputCantidad.value);
    const precio = parseFloat(inputPrecio.value);
    if (!idItem) return alert("Elige un producto/servicio para agregarlo como ítem.");
    if (isNaN(cantidad) || cantidad <= 0) return alert("La cantidad debe ser mayor a cero.");
    if (isNaN(precio) || precio < 0) return alert("El precio unitario no puede ser negativo.");

    const p = CACHE_PRODUCTOS.find((x) => String(x.id_item) === idItem);
    lineas.push({
      id_item: idItem,
      nombre: p ? `${p.nombre} (${p.sku_codigo})` : idItem,
      cantidad,
      precio_unitario: precio,
    });
    render();

    // Deja el constructor listo para el siguiente ítem.
    selProducto.value = "";
    inputCantidad.value = "1";
    inputPrecio.value = "";
    inputSubtotal.value = "";
  });

  return {
    getLineas: () => lineas.map((l) => ({ id_item: l.id_item, cantidad: l.cantidad, precio_unitario: l.precio_unitario })),
    reset: () => {
      lineas = [];
      render();
    },
  };
}

function initFormVenta() {
  const form = document.getElementById("form-venta");
  const constructor = crearConstructorLineas("venta");

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const lineas = constructor.getLineas();
    if (lineas.length === 0) {
      return showMsg("msg-venta", "Agrega al menos un ítem antes de registrar la venta.", false);
    }
    const payload = formToPayload(form);
    payload.lineas = lineas;
    try {
      await apiPost("/ventas", payload);
      showMsg("msg-venta", "Venta registrada.");
      form.reset();
      constructor.reset();
      loadVentas();
      loadDashboard();
    } catch (err) {
      showMsg("msg-venta", err.message, false);
    }
  });
}

// ---------------------------------------------------------------------------
// Compras
// ---------------------------------------------------------------------------

async function loadCompras() {
  await refreshAllSelects();
  const rows = await apiGet("/compras");
  const tbody = document.querySelector("#tabla-compras tbody");
  tbody.innerHTML = "";
  rows.forEach((c) => {
    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td>${c.folio_oc || c.folio_documento || ""}</td>
      <td>${c.proveedor}</td>
      <td>${c.centro_costo || "—"}</td>
      <td>${fmtFecha(c.fecha_emision)}</td>
      <td>${c.fecha_vencimiento_pago ? fmtFecha(c.fecha_vencimiento_pago) : "—"}</td>
      <td>${fmtMoney(c.monto_neto)}</td>
      <td>${fmtMoney(c.monto_iva)}</td>
      <td>${fmtMoney(c.monto_total)}</td>
      <td>${c.estado_oc || c.estado_compra || ""}</td>`;
    tbody.appendChild(tr);
  });
}

function initFormCompra() {
  const form = document.getElementById("form-compra");
  const constructor = crearConstructorLineas("compra");

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const lineas = constructor.getLineas();
    if (lineas.length === 0) {
      return showMsg("msg-compra", "Agrega al menos un ítem antes de registrar la compra.", false);
    }
    const payload = formToPayload(form);
    payload.lineas = lineas;
    try {
      await apiPost("/compras", payload);
      showMsg("msg-compra", "Compra/gasto registrado.");
      form.reset();
      constructor.reset();
      loadCompras();
      loadDashboard();
    } catch (err) {
      showMsg("msg-compra", err.message, false);
    }
  });
}

// ---------------------------------------------------------------------------
// Caja
// ---------------------------------------------------------------------------

const TIPO_FLUJO_LABEL = {
  INGRESO: "Ingreso",
  EGRESO: "Egreso",
  TRASPASO: "Traspaso",
  TRASPASO_HASTA: "Traspaso (hacia)",
  TRASPASO_DESDE: "Traspaso (desde)",
};

async function loadCaja() {
  await refreshAllSelects();
  const rows = await apiGet("/caja");
  const tbody = document.querySelector("#tabla-caja tbody");
  tbody.innerHTML = "";
  rows.forEach((m) => {
    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td>${fmtFecha(m.fecha_movimiento)}</td>
      <td>${TIPO_FLUJO_LABEL[m.tipo_flujo] || m.tipo_flujo}</td>
      <td>${m.cuenta_tesoreria || "—"}</td>
      <td>${fmtMoney(m.monto_absoluto)}</td>
      <td>${m.glosa_movimiento}</td>
      <td>${m.tercero || "—"}</td>
      <td>${m.centro_costo || "—"}</td>`;
    tbody.appendChild(tr);
  });
}

function initFormCaja() {
  const form = document.getElementById("form-caja");
  const selTipo = document.getElementById("caja-tipo-flujo");
  const campoDestino = document.getElementById("caja-campo-destino");
  const selDestino = document.getElementById("caja-cuenta-destino");
  const labelOrigen = document.getElementById("caja-label-origen");

  function actualizarVisibilidadDestino() {
    const esTraspaso = selTipo.value === "TRASPASO";
    campoDestino.style.display = esTraspaso ? "" : "none";
    selDestino.required = esTraspaso;
    labelOrigen.firstChild.textContent = esTraspaso ? "Cuenta origen (traspaso) " : "Cuenta de tesorería ";
  }
  selTipo.addEventListener("change", actualizarVisibilidadDestino);
  actualizarVisibilidadDestino();

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    try {
      await apiPost("/caja", formToPayload(form));
      showMsg("msg-caja", "Movimiento registrado.");
      form.reset();
      actualizarVisibilidadDestino();
      loadCaja();
      loadDashboard();
    } catch (err) {
      showMsg("msg-caja", err.message, false);
    }
  });
}

// ---------------------------------------------------------------------------
// Cobros y Pagos (Flujo de Caja Proyectado -- Fase A)
// ---------------------------------------------------------------------------
// Cuentas por Cobrar (Ventas) / Cuentas por Pagar (Compras), con aplicación
// de pagos (parcial o total) contra movimientos de Caja reales. Ver backend
// app.py (/api/cuentas-por-cobrar, /api/cuentas-por-pagar,
// /api/caja/aplicables, /api/aplicaciones-pago) y el plan del proyecto
// (Hallazgo del Flujo de Caja Proyectado, Fase A).

async function loadCobrosYPagos() {
  const cxc = await apiGet("/cuentas-por-cobrar");
  const tbodyCxc = document.querySelector("#tabla-cuentas-por-cobrar tbody");
  tbodyCxc.innerHTML = "";
  cxc.forEach((v) => {
    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td>${v.folio_factura}</td>
      <td>${v.tercero}</td>
      <td>${fmtFecha(v.fecha_emision)}</td>
      <td>${v.fecha_vencimiento ? fmtFecha(v.fecha_vencimiento) : "—"}</td>
      <td>${fmtMoney(v.monto_total)}</td>
      <td>${fmtMoney(v.monto_aplicado)}</td>
      <td>${fmtMoney(v.saldo_pendiente)}</td>
      <td>${v.estado_pago}</td>
      <td>
        <button type="button" class="btn-link" data-accion="aplicar" data-tipo="VENTA" data-id="${v.id_venta_devengada}" data-saldo="${v.saldo_pendiente}" data-doc="Factura ${v.folio_factura} — ${v.tercero}">Aplicar</button>
        <button type="button" class="btn-link" data-accion="ver-aplicaciones" data-tipo="VENTA" data-id="${v.id_venta_devengada}">Ver aplicaciones</button>
      </td>`;
    tbodyCxc.appendChild(tr);
  });

  const cxp = await apiGet("/cuentas-por-pagar");
  const tbodyCxp = document.querySelector("#tabla-cuentas-por-pagar tbody");
  tbodyCxp.innerHTML = "";
  cxp.forEach((c) => {
    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td>${c.folio_oc}</td>
      <td>${c.tercero}</td>
      <td>${fmtFecha(c.fecha_emision)}</td>
      <td>${c.fecha_vencimiento_pago ? fmtFecha(c.fecha_vencimiento_pago) : "—"}</td>
      <td>${fmtMoney(c.monto_total)}</td>
      <td>${fmtMoney(c.monto_aplicado)}</td>
      <td>${fmtMoney(c.saldo_pendiente)}</td>
      <td>${c.estado_pago}</td>
      <td>
        <button type="button" class="btn-link" data-accion="aplicar" data-tipo="COMPRA" data-id="${c.id_orden_compra}" data-saldo="${c.saldo_pendiente}" data-doc="OC ${c.folio_oc} — ${c.tercero}">Aplicar</button>
        <button type="button" class="btn-link" data-accion="ver-aplicaciones" data-tipo="COMPRA" data-id="${c.id_orden_compra}">Ver aplicaciones</button>
      </td>`;
    tbodyCxp.appendChild(tr);
  });
}

function initCobrosYPagos() {
  const panelAplicar = document.getElementById("panel-aplicar-pago");
  const panelVer = document.getElementById("panel-ver-aplicaciones");
  const selectMovimiento = document.getElementById("aplicar-pago-movimiento");
  const inputMonto = document.getElementById("aplicar-pago-monto");
  let contextoAplicar = null; // { tipo, id }
  let contextoVer = null; // { tipo, id }

  async function abrirPanelAplicar(tipo, id, saldo, docLabel) {
    contextoAplicar = { tipo, id, saldo: Number(saldo) };
    document.getElementById("aplicar-pago-doc-info").textContent =
      `${docLabel} — Saldo pendiente: ${fmtMoney(saldo)}`;

    const tipoFlujo = tipo === "VENTA" ? "INGRESO" : "EGRESO";
    const movimientos = await apiGet(`/caja/aplicables?tipo_flujo=${tipoFlujo}`);
    selectMovimiento.innerHTML = movimientos
      .map((m) => {
        const label = `#${m.id_movimiento} · ${fmtFecha(m.fecha_movimiento)} · ${m.tercero || "(sin tercero)"} · disponible ${fmtMoney(m.monto_disponible)}`;
        return `<option value="${m.id_movimiento}" data-disponible="${m.monto_disponible}">${label}</option>`;
      })
      .join("");

    if (movimientos.length === 0) {
      showMsg("msg-aplicar-pago", `No hay movimientos de Caja de tipo ${tipoFlujo} con saldo disponible.`, false);
    }

    const actualizarMontoSugerido = () => {
      const opt = selectMovimiento.selectedOptions[0];
      const disponible = opt ? Number(opt.dataset.disponible) : 0;
      inputMonto.value = Math.min(disponible, contextoAplicar.saldo).toFixed(2);
    };
    selectMovimiento.onchange = actualizarMontoSugerido;
    actualizarMontoSugerido();

    panelAplicar.style.display = "block";
    panelVer.style.display = "none";
  }

  document.getElementById("aplicar-pago-cancelar").addEventListener("click", () => {
    panelAplicar.style.display = "none";
  });

  document.getElementById("aplicar-pago-confirmar").addEventListener("click", async () => {
    if (!contextoAplicar || !selectMovimiento.value) {
      return showMsg("msg-aplicar-pago", "Selecciona un movimiento de Caja.", false);
    }
    const payload = {
      id_movimiento: Number(selectMovimiento.value),
      tipo_documento: contextoAplicar.tipo,
      monto_aplicado: Number(inputMonto.value),
    };
    if (contextoAplicar.tipo === "VENTA") payload.id_venta_devengada = contextoAplicar.id;
    else payload.id_orden_compra = contextoAplicar.id;

    try {
      await apiPost("/aplicaciones-pago", payload);
      showMsg("msg-aplicar-pago", "Pago aplicado.");
      panelAplicar.style.display = "none";
      loadCobrosYPagos();
      loadCaja();
    } catch (err) {
      showMsg("msg-aplicar-pago", err.message, false);
    }
  });

  async function abrirPanelVer(tipo, id) {
    contextoVer = { tipo, id };
    const query = tipo === "VENTA" ? `id_venta_devengada=${id}` : `id_orden_compra=${id}`;
    const aplicaciones = await apiGet(`/aplicaciones-pago?${query}`);
    const tbody = document.querySelector("#tabla-aplicaciones tbody");
    tbody.innerHTML = "";
    aplicaciones.forEach((a) => {
      const tr = document.createElement("tr");
      tr.innerHTML = `
        <td>${fmtFecha(a.fecha_aplicacion)}</td>
        <td>#${a.id_movimiento}</td>
        <td>${fmtMoney(a.monto_aplicado)}</td>
        <td><button type="button" class="btn-link btn-link-danger" data-accion="desvincular" data-id="${a.id_aplicacion}">Desvincular</button></td>`;
      tbody.appendChild(tr);
    });
    panelVer.style.display = "block";
    panelAplicar.style.display = "none";
  }

  document.getElementById("ver-aplicaciones-cerrar").addEventListener("click", () => {
    panelVer.style.display = "none";
  });

  document.querySelector("#tabla-aplicaciones tbody").addEventListener("click", async (e) => {
    const btn = e.target.closest("button[data-accion='desvincular']");
    if (!btn) return;
    if (!confirm("¿Desvincular esta aplicación? El documento vuelve a quedar pendiente por ese monto.")) return;
    await apiPost(`/aplicaciones-pago/${btn.dataset.id}/desactivar`, {});
    abrirPanelVer(contextoVer.tipo, contextoVer.id);
    loadCobrosYPagos();
  });

  ["#tabla-cuentas-por-cobrar tbody", "#tabla-cuentas-por-pagar tbody"].forEach((sel) => {
    document.querySelector(sel).addEventListener("click", (e) => {
      const btnAplicar = e.target.closest("button[data-accion='aplicar']");
      if (btnAplicar) {
        abrirPanelAplicar(btnAplicar.dataset.tipo, btnAplicar.dataset.id, btnAplicar.dataset.saldo, btnAplicar.dataset.doc);
        return;
      }
      const btnVer = e.target.closest("button[data-accion='ver-aplicaciones']");
      if (btnVer) {
        abrirPanelVer(btnVer.dataset.tipo, btnVer.dataset.id);
      }
    });
  });
}

// ---------------------------------------------------------------------------
// Flujo de Caja Proyectado -- cascada por cuenta contable (diaria/mensual/anual)
// ---------------------------------------------------------------------------

let FC_SUBVISTA_ACTUAL = "diario";

function fmtMoneySigned(n) {
  const v = Number(n || 0);
  return v < 0 ? `(${fmtMoney(Math.abs(v))})` : fmtMoney(v);
}

function fcFilaHtml(nombre, valores, opts) {
  opts = opts || {};
  const celdas = valores.map((v) => `<td>${fmtMoneySigned(v)}</td>`).join("");
  return `<tr class="${opts.claseFila || ""}"><td>${nombre}</td>${celdas}</tr>`;
}

function renderCascadaFlujoCaja(data) {
  const thead = document.querySelector("#tabla-flujo-caja-cascada thead");
  const tbody = document.querySelector("#tabla-flujo-caja-cascada tbody");

  const headCeldas = data.periodos.map((p) => `<th>${p}${p === data.hoy ? " (hoy)" : ""}</th>`).join("");
  thead.innerHTML = `<tr><th>Cuenta</th>${headCeldas}</tr>`;

  let html = "";
  html += fcFilaHtml("Saldo Inicial", data.saldo_inicial, { claseFila: "fila-subtotal" });

  // Ingresos/Costos/Gastos son la columna vertebral de la cascada: se
  // muestran siempre (con "Total" en $0 si no hay cuentas con movimiento
  // en el periodo), para que Margen Bruto y Resultado antes de
  // Compromisos también se muestren siempre, sin "saltarse" secciones.
  // Otros movimientos / Sin clasificar son excepcionales: se ocultan si
  // no tienen nada que mostrar.
  const SECCIONES_SIEMPRE_VISIBLES = new Set(["INGRESOS", "COSTOS", "GASTOS"]);

  data.secciones.forEach((seccion) => {
    const sinFilas = seccion.filas.length === 0;
    if (seccion.clave === "COMPROMISOS" && sinFilas) {
      html += `<tr class="fila-seccion"><td colspan="${data.periodos.length + 1}">${seccion.nombre}</td></tr>`;
      html += `<tr class="fila-cuenta"><td>(sin compromisos recurrentes registrados todavía)</td>${data.periodos.map(() => "<td>—</td>").join("")}</tr>`;
      return;
    }
    if (sinFilas && !SECCIONES_SIEMPRE_VISIBLES.has(seccion.clave)) return; // Otros / Sin clasificar: ocultar si no hay nada
    html += `<tr class="fila-seccion"><td colspan="${data.periodos.length + 1}">${seccion.nombre}</td></tr>`;
    seccion.filas.forEach((fila) => {
      html += fcFilaHtml(fila.nombre, fila.valores, { claseFila: "fila-cuenta" });
    });
    html += fcFilaHtml(`Total ${seccion.nombre}`, seccion.subtotal, { claseFila: "fila-subtotal" });
    if (seccion.clave === "COSTOS") {
      html += fcFilaHtml("Margen Bruto", data.margen_bruto, { claseFila: "fila-subtotal" });
    }
    if (seccion.clave === "GASTOS") {
      html += fcFilaHtml("Resultado antes de Compromisos", data.resultado_antes_compromisos, { claseFila: "fila-subtotal" });
    }
  });

  html += fcFilaHtml("IVA (cobrado - pagado)", data.iva, { claseFila: "fila-subtotal" });
  html += fcFilaHtml("Liquidez (Saldo Final)", data.liquidez, { claseFila: "fila-liquidez" });

  tbody.innerHTML = html;
}

async function loadFlujoCaja() {
  const thead = document.querySelector("#tabla-flujo-caja-cascada thead");
  const tbody = document.querySelector("#tabla-flujo-caja-cascada tbody");
  thead.innerHTML = "";
  tbody.innerHTML = "<tr><td>Cargando…</td></tr>";
  try {
    const data = await apiGet(`/flujo-caja/cascada/${FC_SUBVISTA_ACTUAL}`);
    renderCascadaFlujoCaja(data);
  } catch (err) {
    tbody.innerHTML = `<tr><td style="color:#b42318;">Error al cargar el Flujo de Caja: ${err.message}</td></tr>`;
  }
}

// --- Fase C (2026-12-08): ventas proyectadas (override manual) + Forecast Accuracy ---

async function loadVentasProyectadas() {
  const tbody = document.querySelector("#tabla-ventas-proyectadas tbody");
  tbody.innerHTML = "<tr><td colspan='3'>Cargando…</td></tr>";
  try {
    const rows = await apiGet("/flujo-caja/ventas-proyectadas");
    tbody.innerHTML = rows.length
      ? rows
          .map(
            (r) => `<tr>
              <td>${r.anio_mes}</td>
              <td>${fmtMoney(r.monto_proyectado)}</td>
              <td><button type="button" class="btn-eliminar-venta-proy" data-mes="${r.anio_mes}">Quitar</button></td>
            </tr>`
          )
          .join("")
      : `<tr><td colspan="3">(sin overrides manuales — se usa el promedio móvil automático en todos los meses futuros)</td></tr>`;
    tbody.querySelectorAll(".btn-eliminar-venta-proy").forEach((btn) => {
      btn.addEventListener("click", async () => {
        if (!confirm(`¿Quitar el override de ${btn.dataset.mes}? Ese mes volverá a usar el promedio móvil automático.`)) return;
        await apiDelete(`/flujo-caja/ventas-proyectadas/${btn.dataset.mes}`);
        loadVentasProyectadas();
        loadFlujoCaja();
      });
    });
  } catch (err) {
    tbody.innerHTML = `<tr><td colspan="3" style="color:#b42318;">${err.message}</td></tr>`;
  }
}

async function loadForecastAccuracy() {
  const tbody = document.querySelector("#tabla-forecast-accuracy tbody");
  tbody.innerHTML = "<tr><td colspan='8'>Cargando…</td></tr>";
  try {
    const data = await apiGet("/flujo-caja/forecast-accuracy?meses=6");
    tbody.innerHTML = data.filas.length
      ? data.filas
          .map(
            (f) => `<tr>
              <td>${f.anio_mes}</td>
              <td>${f.pct_costo_variable_usado}%</td>
              <td>${fmtMoney(f.venta_proyectada)}</td>
              <td>${fmtMoney(f.venta_real)}</td>
              <td>${fmtMoney(f.costo_variable_proyectado)}</td>
              <td>${fmtMoney(f.costo_variable_real)}</td>
              <td>${fmtMoneySigned(f.diferencia)}</td>
              <td>${f.pct_desvio === null ? "—" : f.pct_desvio + "%"}</td>
            </tr>`
          )
          .join("")
      : `<tr><td colspan="8">(todavía no hay meses cerrados con suficiente histórico)</td></tr>`;
  } catch (err) {
    tbody.innerHTML = `<tr><td colspan="8" style="color:#b42318;">${err.message}</td></tr>`;
  }
}

function initFlujoCajaFaseC() {
  const form = document.getElementById("form-venta-proyectada");
  if (!form) return;
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const msg = document.getElementById("msg-venta-proyectada");
    msg.textContent = "";
    const anio_mes = document.getElementById("fc-venta-proy-mes").value; // input[type=month] -> "YYYY-MM"
    const monto_proyectado = Number(document.getElementById("fc-venta-proy-monto").value);
    try {
      await apiPost("/flujo-caja/ventas-proyectadas", { anio_mes, monto_proyectado });
      msg.textContent = "Override guardado.";
      msg.style.color = "#1a7f37";
      form.reset();
      loadVentasProyectadas();
      loadFlujoCaja();
    } catch (err) {
      msg.textContent = err.message;
      msg.style.color = "#b42318";
    }
  });
  loadVentasProyectadas();
  loadForecastAccuracy();
}

function initFlujoCaja() {
  initFlujoCajaFaseC();
  document.querySelectorAll(".subnav-btn[data-subvista-fc]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".subnav-btn[data-subvista-fc]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      FC_SUBVISTA_ACTUAL = btn.dataset.subvistaFc;
      loadFlujoCaja();
    });
  });
}

// ---------------------------------------------------------------------------
// Fase B -- Compromisos recurrentes + Créditos/Préstamos
// ---------------------------------------------------------------------------

async function loadCompromisosYCreditos() {
  // Las otras vistas llaman refreshAllSelects() al cargarse -- esta vista
  // nueva se había quedado sin esa llamada, por eso Proveedor/Acreedor,
  // Ítem/Servicio y Centro de Costo aparecían vacíos si el usuario entraba
  // directo a esta pantalla sin pasar antes por Ventas/Compras/Caja.
  await refreshAllSelects();
  // await + try/catch explícitos: sin esto, un error del backend al listar
  // (ej. una consulta SQL rota) se perdía en silencio -- la tabla quedaba
  // vacía y el usuario no veía ningún mensaje de error.
  try {
    await loadCompromisos();
  } catch (err) {
    showMsg("msg-compromiso", `No se pudo cargar Compromisos: ${err.message}`, false);
  }
  try {
    await loadCreditos();
  } catch (err) {
    showMsg("msg-credito", `No se pudo cargar Créditos: ${err.message}`, false);
  }
}

async function loadCompromisos() {
  const compromisos = await apiGet("/compromisos-recurrentes");
  const tbody = document.querySelector("#tabla-compromisos tbody");
  tbody.innerHTML = "";
  compromisos.forEach((c) => {
    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td>${c.descripcion}</td>
      <td>${c.tercero || "—"}</td>
      <td>${c.item || "—"}</td>
      <td>${fmtMoney(c.monto_estimado)}</td>
      <td>${c.periodicidad}</td>
      <td>${fmtFecha(c.fecha_proxima_generacion)}</td>
      <td>${c.fecha_termino ? fmtFecha(c.fecha_termino) : "Indefinido"}</td>
      <td>${c.activo ? "Sí" : "No"}</td>
      <td><button type="button" class="btn-link" data-accion="toggle-compromiso" data-id="${c.id_compromiso}" data-activo="${c.activo ? 1 : 0}">${c.activo ? "Desactivar" : "Activar"}</button></td>`;
    tbody.appendChild(tr);
  });
}

async function loadCreditos() {
  const creditos = await apiGet("/creditos");
  const tbody = document.querySelector("#tabla-creditos tbody");
  tbody.innerHTML = "";
  creditos.forEach((c) => {
    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td>${c.descripcion}</td>
      <td>${c.tercero || "—"}</td>
      <td>${fmtMoney(c.monto_original)}</td>
      <td>${c.cuotas_pendientes}</td>
      <td>${fmtMoney(c.saldo_pendiente_total)}</td>
      <td><button type="button" class="btn-link" data-accion="ver-cuotas" data-id="${c.id_credito}" data-desc="${c.descripcion}">Ver cuotas</button></td>`;
    tbody.appendChild(tr);
  });
}

function fmtMontoInput(n) {
  return Number(n || 0).toFixed(2);
}

function construirFilaAmortizacion(cuota, editable) {
  if (editable) {
    return `<tr>
      <td>${cuota.numero_cuota}</td>
      <td><input type="date" class="cuota-fecha" value="${cuota.fecha_vencimiento}"></td>
      <td><input type="number" step="0.01" class="cuota-capital" value="${fmtMontoInput(cuota.monto_capital)}"></td>
      <td><input type="number" step="0.01" class="cuota-interes" value="${fmtMontoInput(cuota.monto_interes)}"></td>
      <td><input type="number" step="0.01" class="cuota-seguro" value="${fmtMontoInput(cuota.monto_seguro)}"></td>
      <td><input type="number" step="0.01" class="cuota-comision" value="${fmtMontoInput(cuota.monto_comision)}"></td>
      <td>—</td>
      <td><input type="number" step="0.01" class="cuota-saldo" value="${fmtMontoInput(cuota.saldo_despues)}"></td>
    </tr>`;
  }
  return `<tr>
    <td>${cuota.numero_cuota}</td>
    <td>${fmtFecha(cuota.fecha_vencimiento)}</td>
    <td>${fmtMoney(cuota.monto_capital)}</td>
    <td>${fmtMoney(cuota.monto_interes)}</td>
    <td>${fmtMoney(cuota.monto_seguro || 0)}</td>
    <td>${fmtMoney(cuota.monto_comision || 0)}</td>
    <td>${fmtMoney(Number(cuota.monto_capital) + Number(cuota.monto_interes) + Number(cuota.monto_seguro || 0) + Number(cuota.monto_comision || 0))}</td>
    <td>${fmtMoney(cuota.saldo_despues)}</td>
  </tr>`;
}

let CONTEXTO_CUOTA_APLICAR = null; // { id_cuota, saldo }

async function abrirPanelCuotasCredito(idCredito, descripcion) {
  document.getElementById("cuotas-credito-titulo").textContent = `Cuotas de: ${descripcion}`;
  const cuotas = await apiGet(`/creditos/${idCredito}/cuotas`);
  const tbody = document.querySelector("#tabla-cuotas-credito tbody");
  tbody.innerHTML = "";
  cuotas.forEach((cu) => {
    const tr = document.createElement("tr");
    const puedeAplicar = Number(cu.saldo_pendiente) > 0;
    tr.innerHTML = `
      <td>${cu.numero_cuota}</td>
      <td>${fmtFecha(cu.fecha_vencimiento)}</td>
      <td>${fmtMoney(cu.monto_capital)}</td>
      <td>${fmtMoney(cu.monto_interes)}</td>
      <td>${fmtMoney(cu.monto_seguro || 0)}</td>
      <td>${fmtMoney(cu.monto_comision || 0)}</td>
      <td>${fmtMoney(cu.monto_cuota)}</td>
      <td>${fmtMoney(cu.monto_aplicado)}</td>
      <td>${fmtMoney(cu.saldo_pendiente)}</td>
      <td>${cu.estado_pago}</td>
      <td>${puedeAplicar ? `<button type="button" class="btn-link" data-accion="aplicar-cuota" data-id="${cu.id_cuota}" data-saldo="${cu.saldo_pendiente}" data-doc="Cuota #${cu.numero_cuota}">Aplicar pago</button>` : ""}</td>`;
    tbody.appendChild(tr);
  });
  document.getElementById("panel-cuotas-credito").style.display = "block";
  document.getElementById("panel-aplicar-cuota").style.display = "none";
}

async function abrirPanelAplicarCuota(idCuota, saldo, docLabel) {
  CONTEXTO_CUOTA_APLICAR = { id_cuota: Number(idCuota), saldo: Number(saldo) };
  document.getElementById("aplicar-cuota-doc-info").textContent = `${docLabel} — Saldo pendiente: ${fmtMoney(saldo)}`;
  const movimientos = await apiGet("/caja/aplicables?tipo_flujo=EGRESO");
  const select = document.getElementById("aplicar-cuota-movimiento");
  select.innerHTML = movimientos
    .map((m) => {
      const label = `#${m.id_movimiento} · ${fmtFecha(m.fecha_movimiento)} · ${m.tercero || "(sin tercero)"} · disponible ${fmtMoney(m.monto_disponible)}`;
      return `<option value="${m.id_movimiento}" data-disponible="${m.monto_disponible}">${label}</option>`;
    })
    .join("");
  if (movimientos.length === 0) {
    showMsg("msg-aplicar-cuota", "No hay movimientos de Caja de tipo EGRESO con saldo disponible.", false);
  }
  const inputMonto = document.getElementById("aplicar-cuota-monto");
  const actualizarMontoSugerido = () => {
    const opt = select.selectedOptions[0];
    const disponible = opt ? Number(opt.dataset.disponible) : 0;
    inputMonto.value = Math.min(disponible, CONTEXTO_CUOTA_APLICAR.saldo).toFixed(2);
  };
  select.onchange = actualizarMontoSugerido;
  actualizarMontoSugerido();
  document.getElementById("panel-aplicar-cuota").style.display = "block";
}

function initCompromisosYCreditos() {
  document.querySelectorAll(".subnav-btn[data-subvista-cc]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll(".subnav-btn[data-subvista-cc]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      document.querySelectorAll(".subvista-cc").forEach((v) => (v.style.display = "none"));
      document.getElementById(`subvista-cc-${btn.dataset.subvistaCc}`).style.display = "block";
    });
  });

  // --- Compromisos recurrentes ---
  document.getElementById("form-compromiso").addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    const payload = {
      descripcion: fd.get("descripcion"),
      id_tercero: Number(fd.get("id_tercero")),
      id_item: Number(fd.get("id_item")),
      monto_estimado: Number(fd.get("monto_estimado")),
      periodicidad: fd.get("periodicidad"),
      dias_plazo_pago: Number(fd.get("dias_plazo_pago") || 0),
      fecha_proxima_generacion: fd.get("fecha_proxima_generacion"),
      fecha_termino: fd.get("fecha_termino") || null,
      meses_anticipacion: Number(fd.get("meses_anticipacion") || 3),
      id_centro_costo: fd.get("id_centro_costo") || null,
    };
    try {
      await apiPost("/compromisos-recurrentes", payload);
      showMsg("msg-compromiso", "Compromiso guardado.");
      e.target.reset();
      loadCompromisos();
    } catch (err) {
      showMsg("msg-compromiso", err.message, false);
    }
  });

  document.querySelector("#tabla-compromisos tbody").addEventListener("click", async (e) => {
    const btn = e.target.closest("button[data-accion='toggle-compromiso']");
    if (!btn) return;
    const estaActivo = btn.dataset.activo === "1";
    await apiPut(`/compromisos-recurrentes/${btn.dataset.id}`, { activo: estaActivo ? 0 : 1 });
    loadCompromisos();
  });

  document.getElementById("btn-generar-compromisos").addEventListener("click", async () => {
    try {
      const resp = await apiPost("/compromisos-recurrentes/generar", {});
      showMsg("msg-generar-compromisos", `Se generaron ${resp.total} documento(s) nuevo(s) de Compras y Gastos.`);
      loadCompromisos();
    } catch (err) {
      showMsg("msg-generar-compromisos", err.message, false);
    }
  });

  // --- Créditos / Préstamos ---
  document.getElementById("btn-simular-amortizacion").addEventListener("click", async () => {
    const form = document.getElementById("form-credito");
    const fd = new FormData(form);
    const tipo = fd.get("tipo_amortizacion");
    const tbody = document.querySelector("#tabla-preview-amortizacion tbody");
    document.getElementById("panel-preview-amortizacion").style.display = "block";
    const plazo = Number(fd.get("plazo_cuotas")) || 0;
    if (!plazo || !fd.get("fecha_primera_cuota")) {
      return showMsg("msg-credito", "Completa cuotas restantes y fecha primera cuota antes de previsualizar.", false);
    }
    if (tipo === "FRANCES") {
      try {
        const resp = await apiPost("/creditos/simular-amortizacion", {
          monto_original: Number(fd.get("saldo_insoluto_inicial")),
          tasa_interes_mensual: Number(fd.get("tasa_interes_mensual")),
          plazo_cuotas: plazo,
          fecha_primera_cuota: fd.get("fecha_primera_cuota"),
          tasa_seguro_mensual: Number(fd.get("tasa_seguro_mensual") || 0),
          monto_comision_fija: Number(fd.get("monto_comision_fija") || 0),
        });
        tbody.innerHTML = resp.cuotas.map((c) => construirFilaAmortizacion(c, false)).join("");
      } catch (err) {
        showMsg("msg-credito", err.message, false);
      }
    } else {
      let fecha = new Date(`${fd.get("fecha_primera_cuota")}T00:00:00`);
      const filas = [];
      for (let n = 1; n <= plazo; n++) {
        filas.push(
          construirFilaAmortizacion(
            { numero_cuota: n, fecha_vencimiento: fecha.toISOString().slice(0, 10), monto_capital: 0, monto_interes: 0, monto_seguro: 0, monto_comision: 0, saldo_despues: 0 },
            true
          )
        );
        fecha.setMonth(fecha.getMonth() + 1);
      }
      tbody.innerHTML = filas.join("");
      showMsg("msg-credito", "Completa manualmente el capital, interés y saldo de cada cuota antes de guardar.");
    }
  });

  document.getElementById("form-credito").addEventListener("submit", async (e) => {
    e.preventDefault();
    const fd = new FormData(e.target);
    const tipo = fd.get("tipo_amortizacion");
    const payload = {
      descripcion: fd.get("descripcion"),
      id_tercero: Number(fd.get("id_tercero")),
      monto_original: Number(fd.get("monto_original")),
      saldo_insoluto_inicial: Number(fd.get("saldo_insoluto_inicial")),
      tasa_interes_mensual: Number(fd.get("tasa_interes_mensual")),
      plazo_cuotas: Number(fd.get("plazo_cuotas")),
      fecha_primera_cuota: fd.get("fecha_primera_cuota"),
      tipo_amortizacion: tipo,
      id_cuenta_gasto_financiero: Number(fd.get("id_cuenta_gasto_financiero")),
      id_cuenta_pasivo: Number(fd.get("id_cuenta_pasivo")),
      tasa_seguro_mensual: Number(fd.get("tasa_seguro_mensual") || 0),
      id_cuenta_seguro: fd.get("id_cuenta_seguro") || null,
      monto_comision_fija: Number(fd.get("monto_comision_fija") || 0),
      id_cuenta_comision: fd.get("id_cuenta_comision") || null,
      id_centro_costo: fd.get("id_centro_costo") || null,
    };
    if (tipo === "MANUAL") {
      const filas = document.querySelectorAll("#tabla-preview-amortizacion tbody tr");
      if (filas.length === 0) {
        return showMsg("msg-credito", "Primero genera y completa las cuotas manuales (botón Previsualizar).", false);
      }
      payload.cuotas = Array.from(filas).map((tr, i) => ({
        numero_cuota: i + 1,
        fecha_vencimiento: tr.querySelector(".cuota-fecha").value,
        monto_capital: Number(tr.querySelector(".cuota-capital").value),
        monto_interes: Number(tr.querySelector(".cuota-interes").value),
        monto_seguro: Number(tr.querySelector(".cuota-seguro").value || 0),
        monto_comision: Number(tr.querySelector(".cuota-comision").value || 0),
        saldo_despues: Number(tr.querySelector(".cuota-saldo").value),
      }));
    }
    try {
      await apiPost("/creditos", payload);
      e.target.reset();
      document.getElementById("panel-preview-amortizacion").style.display = "none";
      await loadCreditos();
      showMsg("msg-credito", "Crédito guardado.");
    } catch (err) {
      showMsg("msg-credito", err.message, false);
    }
  });

  document.querySelector("#tabla-creditos tbody").addEventListener("click", async (e) => {
    const btn = e.target.closest("button[data-accion='ver-cuotas']");
    if (!btn) return;
    try {
      await abrirPanelCuotasCredito(btn.dataset.id, btn.dataset.desc);
    } catch (err) {
      showMsg("msg-credito", `No se pudo abrir el detalle de cuotas: ${err.message}`, false);
    }
  });

  document.getElementById("cuotas-credito-cerrar").addEventListener("click", () => {
    document.getElementById("panel-cuotas-credito").style.display = "none";
  });

  document.querySelector("#tabla-cuotas-credito tbody").addEventListener("click", async (e) => {
    const btn = e.target.closest("button[data-accion='aplicar-cuota']");
    if (!btn) return;
    try {
      await abrirPanelAplicarCuota(btn.dataset.id, btn.dataset.saldo, btn.dataset.doc);
    } catch (err) {
      showMsg("msg-credito", `No se pudo abrir el panel de pago: ${err.message}`, false);
    }
  });

  document.getElementById("aplicar-cuota-cancelar").addEventListener("click", () => {
    document.getElementById("panel-aplicar-cuota").style.display = "none";
  });

  document.getElementById("aplicar-cuota-confirmar").addEventListener("click", async () => {
    const select = document.getElementById("aplicar-cuota-movimiento");
    if (!CONTEXTO_CUOTA_APLICAR || !select.value) {
      return showMsg("msg-aplicar-cuota", "Selecciona un movimiento de Caja.", false);
    }
    const payload = {
      id_movimiento: Number(select.value),
      tipo_documento: "CUOTA_CREDITO",
      id_cuota_credito: CONTEXTO_CUOTA_APLICAR.id_cuota,
      monto_aplicado: Number(document.getElementById("aplicar-cuota-monto").value),
    };
    try {
      const resp = await apiPost("/aplicaciones-pago", payload);
      if (resp.advertencia_contable) {
        showMsg("msg-aplicar-cuota", `Pago aplicado, pero el asiento contable no se pudo autocorregir: ${resp.advertencia_contable}`, false);
      } else {
        showMsg("msg-aplicar-cuota", "Pago aplicado (asiento contable corregido: capital/interés/seguro/comisión del crédito).");
      }
      document.getElementById("panel-aplicar-cuota").style.display = "none";
      loadCreditos();
      loadCaja();
    } catch (err) {
      showMsg("msg-aplicar-cuota", err.message, false);
    }
  });
}

// ---------------------------------------------------------------------------
// Catálogos (terceros, productos, centros de costo)
// ---------------------------------------------------------------------------

// Cache de la última carga de cada catálogo (para poblar el formulario al
// editar sin tener que volver a pedir el registro al backend).
const _catalogos = { terceros: [], productos: [], centros: [], planCuentas: [] };

// Funciones de reseteo visual de la selección masiva de cada tabla (una por
// catálogo); loadCatalogos() las llama después de reconstruir las filas,
// porque reconstruir el <tbody> pierde el estado de los checkboxes.
const _resetSeleccionesMasivas = [];

// Checkboxes de selección + "Desactivar seleccionados" en la tabla de un
// catálogo. tablaSelector: selector CSS de la <table>. endpointBase: ruta
// de la API del catálogo (ej. "/terceros") -- se le agrega
// "/desactivar-masivo". msgElId: id del <span class="form-msg"> del
// catálogo, para mostrar un eventual error.
function initAccionesMasivas(modulo, tablaSelector, endpointBase, msgElId) {
  const barra = document.querySelector(`.acciones-masivas[data-modulo="${modulo}"]`);
  const tabla = document.querySelector(tablaSelector);
  if (!barra || !tabla) return;
  const btnTodos = tabla.querySelector('thead input[data-accion="seleccionar-todos"]');
  const btnDesactivar = barra.querySelector('button[data-accion="desactivar-seleccionados"]');
  const contador = barra.querySelector(".contador-seleccion");

  function filasCheckbox() {
    // Solo las filas VISIBLES (offsetParent es null en una fila con
    // display:none) -- así "seleccionar todos" y el contador respetan el
    // filtro de búsqueda en vez de contar filas escondidas por el buscador.
    return Array.from(tabla.querySelectorAll('tbody input[data-accion="seleccionar-fila"]'))
      .filter((c) => c.offsetParent !== null);
  }

  function actualizar() {
    const todas = filasCheckbox();
    const seleccionadas = todas.filter((c) => c.checked);
    contador.textContent = seleccionadas.length ? `${seleccionadas.length} seleccionado(s)` : "";
    btnDesactivar.disabled = seleccionadas.length === 0;
    if (btnTodos) {
      btnTodos.checked = todas.length > 0 && seleccionadas.length === todas.length;
      btnTodos.indeterminate = seleccionadas.length > 0 && seleccionadas.length < todas.length;
    }
  }

  tabla.addEventListener("change", (e) => {
    if (e.target.matches('input[data-accion="seleccionar-fila"]')) actualizar();
  });

  if (btnTodos) {
    btnTodos.addEventListener("change", () => {
      filasCheckbox().forEach((c) => (c.checked = btnTodos.checked));
      actualizar();
    });
  }

  btnDesactivar.addEventListener("click", async () => {
    const ids = filasCheckbox().filter((c) => c.checked).map((c) => Number(c.dataset.id));
    if (!ids.length) return;
    const plural = ids.length > 1 ? "s" : "";
    if (!confirm(
      `¿Desactivar ${ids.length} registro${plural} seleccionado${plural}? Dejan de aparecer en ` +
      `listados y selectores, pero no se borran ni afectan a movimientos ya registrados.`
    )) return;
    try {
      await apiPost(`${endpointBase}/desactivar-masivo`, { ids });
      loadCatalogos();
      refreshCatalogCaches();
    } catch (err) {
      showMsg(msgElId, err.message, false);
    }
  });

  _resetSeleccionesMasivas.push(actualizar);
}

function quitarAcentos(s) {
  return s.normalize("NFD").replace(/[̀-ͯ]/g, "");
}

// Funciones de filtrado de cada tabla (una por catálogo); loadCatalogos()
// las vuelve a aplicar después de reconstruir las filas, para que el texto
// ya escrito en el buscador siga filtrando la tabla recién actualizada (ej.
// después de editar o desactivar un registro).
const _filtrosTabla = [];

// Buscador en vivo sobre una tabla de catálogo: filtra filas por texto (sin
// distinguir mayúsculas/minúsculas ni tildes) contra todo el contenido de la
// fila, sin tener que ir a una pantalla de búsqueda aparte.
function initBusquedaTabla(inputId, tablaSelector) {
  const input = document.getElementById(inputId);
  const tabla = document.querySelector(tablaSelector);
  if (!input || !tabla) return;

  const aplicar = () => {
    const q = quitarAcentos(input.value.trim().toLowerCase());
    tabla.querySelectorAll("tbody tr").forEach((tr) => {
      const texto = quitarAcentos(tr.textContent.toLowerCase());
      tr.style.display = !q || texto.includes(q) ? "" : "none";
    });
    // El filtro puede esconder filas seleccionadas -- el contador y
    // "seleccionar todos" de las acciones masivas deben reflejarlo.
    _resetSeleccionesMasivas.forEach((fn) => fn());
  };

  input.addEventListener("input", aplicar);
  _filtrosTabla.push(aplicar);
}

async function loadCatalogos() {
  // Igual que el bug del Hallazgo #31 (Compromisos y Créditos): si el usuario
  // entra directo a esta pantalla sin pasar antes por otra vista, los selects
  // compartidos (Plan de Cuentas, Centro de Costo, etc.) quedan vacíos.
  await refreshAllSelects();
  const [terceros, productos, centros, planCuentas] = await Promise.all([
    apiGet("/terceros"),
    apiGet("/productos"),
    apiGet("/centros_costo"),
    apiGet("/plan-cuentas"),
  ]);
  _catalogos.terceros = terceros;
  _catalogos.productos = productos;
  _catalogos.centros = centros;
  _catalogos.planCuentas = planCuentas;

  // El Plan de Cuentas solo existe en modo mssql (ver _obtener_plan_cuentas
  // en app.py) -- en modo demo SQLite el endpoint devuelve siempre []. No
  // hay un flag "modo_demo" explícito aquí (a diferencia de los Informes
  // Financieros), así que se infiere de la lista vacía: en la práctica un
  // cliente real siempre tiene al menos el plan de cuentas base cargado.
  document.getElementById("plan-cuentas-modo-demo").style.display = planCuentas.length ? "none" : "";

  const tTerceros = document.querySelector("#tabla-terceros tbody");
  tTerceros.innerHTML = "";
  terceros.forEach((t) => {
    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td><input type="checkbox" data-accion="seleccionar-fila" data-id="${t.id_tercero}"></td>
      <td>${t.codigo_tercero}</td>
      <td>${t.razon_social}</td>
      <td>${t.rut_dni}</td>
      <td>${t.es_cliente ? "✓" : "—"}</td>
      <td>${t.es_proveedor ? "✓" : "—"}</td>
      <td class="acciones">
        <button type="button" class="btn-link" data-accion="editar" data-id="${t.id_tercero}">Editar</button>
        <button type="button" class="btn-link btn-link-danger" data-accion="desactivar" data-id="${t.id_tercero}">Desactivar</button>
      </td>`;
    tTerceros.appendChild(tr);
  });

  const tProductos = document.querySelector("#tabla-productos tbody");
  tProductos.innerHTML = "";
  productos.forEach((p) => {
    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td><input type="checkbox" data-accion="seleccionar-fila" data-id="${p.id_item}"></td>
      <td>${p.sku_codigo}</td>
      <td>${p.nombre}</td>
      <td>${fmtMoney(p.precio_venta_base)}</td>
      <td>${p.modo_obtencion || "(sin clasificar)"}</td>
      <td>${p.aplica_iva === false || p.aplica_iva === 0 ? "Exento" : "Afecto"}</td>
      <td class="acciones">
        <button type="button" class="btn-link" data-accion="editar" data-id="${p.id_item}">Editar</button>
        <button type="button" class="btn-link btn-link-danger" data-accion="desactivar" data-id="${p.id_item}">Desactivar</button>
      </td>`;
    tProductos.appendChild(tr);
  });

  const tCentros = document.querySelector("#tabla-centros tbody");
  tCentros.innerHTML = "";
  centros.forEach((c) => {
    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td><input type="checkbox" data-accion="seleccionar-fila" data-id="${c.id_centro_costo}"></td>
      <td>${c.nombre}</td>
      <td class="acciones">
        <button type="button" class="btn-link" data-accion="editar" data-id="${c.id_centro_costo}">Editar</button>
        <button type="button" class="btn-link btn-link-danger" data-accion="desactivar" data-id="${c.id_centro_costo}">Desactivar</button>
      </td>`;
    tCentros.appendChild(tr);
  });

  const tPlanCuentas = document.querySelector("#tabla-plan-cuentas tbody");
  tPlanCuentas.innerHTML = "";
  planCuentas.forEach((c) => {
    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td><input type="checkbox" data-accion="seleccionar-fila" data-id="${c.id_cuenta}"></td>
      <td>${c.codigo_cuenta}</td>
      <td>${c.nombre_cuenta}</td>
      <td>${c.tipo_cuenta}</td>
      <td>${c.es_imputable ? "✓" : "—"}</td>
      <td>${c.estado_activo ? "✓" : "—"}</td>
      <td>${c.subclasificacion_resultado || "—"}</td>
      <td>${c.es_costo_variable ? "✓" : "—"}</td>
      <td class="acciones">
        <button type="button" class="btn-link" data-accion="editar" data-id="${c.id_cuenta}">Editar</button>
        <button type="button" class="btn-link btn-link-danger" data-accion="desactivar" data-id="${c.id_cuenta}">Desactivar</button>
      </td>`;
    tPlanCuentas.appendChild(tr);
  });

  // Reconstruir las filas (arriba) pierde el estado de los checkboxes Y el
  // filtro de búsqueda (todas las filas nuevas empiezan visibles) -- se
  // reaplica el texto que ya estaba escrito en el buscador de cada tabla
  // (esto también dispara el reseteo de la selección masiva, ver _filtrosTabla).
  if (_filtrosTabla.length) {
    _filtrosTabla.forEach((fn) => fn());
  } else {
    _resetSeleccionesMasivas.forEach((fn) => fn());
  }
}

// Pone un formulario de alta en "modo edición": cambia el texto del botón,
// agrega un botón "Cancelar" y recuerda qué id se está editando (en
// form.dataset.editingId) para que el submit decida POST (alta) vs.
// PUT (edición).
function entrarModoEdicion(form, id, boton, onCancelar) {
  form.dataset.editingId = id;
  boton.textContent = "Guardar cambios";
  let btnCancelar = form.querySelector(".btn-cancelar-edicion");
  if (!btnCancelar) {
    btnCancelar = document.createElement("button");
    btnCancelar.type = "button";
    btnCancelar.className = "btn-cancelar-edicion";
    btnCancelar.textContent = "Cancelar";
    boton.insertAdjacentElement("afterend", btnCancelar);
  }
  btnCancelar.onclick = () => {
    delete form.dataset.editingId;
    form.reset();
    boton.textContent = boton.dataset.textoAlta;
    btnCancelar.remove();
    if (onCancelar) onCancelar();
  };
}

function initFormTercero() {
  const form = document.getElementById("form-tercero");
  const boton = form.querySelector("button[type=submit]");
  boton.dataset.textoAlta = boton.textContent;

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const payload = formToPayload(form);
    const editingId = form.dataset.editingId;
    try {
      if (editingId) {
        await apiPut(`/terceros/${editingId}`, payload);
        showMsg("msg-tercero", "Tercero actualizado.");
      } else {
        await apiPost("/terceros", payload);
        showMsg("msg-tercero", "Tercero agregado.");
      }
      delete form.dataset.editingId;
      boton.textContent = boton.dataset.textoAlta;
      const btnCancelar = form.querySelector(".btn-cancelar-edicion");
      if (btnCancelar) btnCancelar.remove();
      form.reset();
      loadCatalogos();
      refreshCatalogCaches();
    } catch (err) {
      showMsg("msg-tercero", err.message, false);
    }
  });

  document.querySelector("#tabla-terceros tbody").addEventListener("click", async (e) => {
    const btn = e.target.closest("button[data-accion]");
    if (!btn) return;
    const id = Number(btn.dataset.id);
    if (btn.dataset.accion === "editar") {
      const t = _catalogos.terceros.find((x) => x.id_tercero === id);
      if (!t) return;
      form.codigo_tercero.value = t.codigo_tercero || "";
      form.razon_social.value = t.razon_social || "";
      form.rut_dni.value = t.rut_dni || "";
      form.contacto_email.value = t.contacto_email || "";
      form.es_cliente.checked = !!t.es_cliente;
      form.es_proveedor.checked = !!t.es_proveedor;
      entrarModoEdicion(form, id, boton);
      form.scrollIntoView({ behavior: "smooth", block: "center" });
    } else if (btn.dataset.accion === "desactivar") {
      if (!confirm("¿Desactivar este tercero? Deja de aparecer en listados y selectores, pero no se borra ni afecta a sus movimientos ya registrados.")) return;
      try {
        await apiDelete(`/terceros/${id}`);
        loadCatalogos();
        refreshCatalogCaches();
      } catch (err) {
        showMsg("msg-tercero", err.message, false);
      }
    }
  });
}

function initFormProducto() {
  const form = document.getElementById("form-producto");
  const boton = form.querySelector("button[type=submit]");
  boton.dataset.textoAlta = boton.textContent;

  // El checkbox "Subcontrato" (Fase 6) solo tiene efecto real para ítems en
  // modo SERVICIO (ver sp_procesar_venta_externa) -- se oculta para los
  // demás modos para no confundir, y se desmarca al ocultarse para no
  // enviar un valor "true" invisible por error. Al elegir Servicio se marca
  // por defecto (caso más común: servicio prestado por un tercero), pero
  // sigue siendo desmarcable a mano para servicios con personal interno.
  const campoHonorario = document.getElementById("campo-honorario-clearing");
  const checkHonorario = form.es_honorario_clearing;
  const actualizarVisibilidadHonorario = () => {
    const esServicio = form.modo_obtencion.value === "SERVICIO";
    campoHonorario.style.display = esServicio ? "" : "none";
    if (esServicio) {
      checkHonorario.checked = true;
    } else {
      checkHonorario.checked = false;
    }
  };
  form.modo_obtencion.addEventListener("change", actualizarVisibilidadHonorario);

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const payload = formToPayload(form);
    const editingId = form.dataset.editingId;
    try {
      if (editingId) {
        await apiPut(`/productos/${editingId}`, payload);
        showMsg("msg-producto", "Producto actualizado.");
      } else {
        await apiPost("/productos", payload);
        showMsg("msg-producto", "Producto agregado.");
      }
      delete form.dataset.editingId;
      boton.textContent = boton.dataset.textoAlta;
      const btnCancelar = form.querySelector(".btn-cancelar-edicion");
      if (btnCancelar) btnCancelar.remove();
      form.reset();
      actualizarVisibilidadHonorario();
      loadCatalogos();
      refreshCatalogCaches();
    } catch (err) {
      showMsg("msg-producto", err.message, false);
    }
  });

  document.querySelector("#tabla-productos tbody").addEventListener("click", async (e) => {
    const btn = e.target.closest("button[data-accion]");
    if (!btn) return;
    const id = Number(btn.dataset.id);
    if (btn.dataset.accion === "editar") {
      const p = _catalogos.productos.find((x) => x.id_item === id);
      if (!p) return;
      form.sku_codigo.value = p.sku_codigo || "";
      form.nombre.value = p.nombre || "";
      form.precio_venta_base.value = p.precio_venta_base || "";
      form.modo_obtencion.value = p.modo_obtencion || "";
      form.aplica_iva.checked = !(p.aplica_iva === false || p.aplica_iva === 0);
      actualizarVisibilidadHonorario();
      form.es_honorario_clearing.checked = !!p.id_cuenta_clearing_compra;
      form.id_cuenta_ingreso.value = p.id_cuenta_ingreso || "";
      form.id_cuenta_costo_gasto.value = p.id_cuenta_costo_gasto || "";
      entrarModoEdicion(form, id, boton);
      form.scrollIntoView({ behavior: "smooth", block: "center" });
    } else if (btn.dataset.accion === "desactivar") {
      if (!confirm("¿Desactivar este producto/servicio? Deja de aparecer en listados y selectores, pero no se borra ni afecta a ventas/compras ya registradas.")) return;
      try {
        await apiDelete(`/productos/${id}`);
        loadCatalogos();
        refreshCatalogCaches();
      } catch (err) {
        showMsg("msg-producto", err.message, false);
      }
    }
  });
}

function initFormCentro() {
  const form = document.getElementById("form-centro");
  const boton = form.querySelector("button[type=submit]");
  boton.dataset.textoAlta = boton.textContent;

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const payload = formToPayload(form);
    const editingId = form.dataset.editingId;
    try {
      if (editingId) {
        await apiPut(`/centros_costo/${editingId}`, payload);
        showMsg("msg-centro", "Centro de costo actualizado.");
      } else {
        await apiPost("/centros_costo", payload);
        showMsg("msg-centro", "Centro de costo agregado.");
      }
      delete form.dataset.editingId;
      boton.textContent = boton.dataset.textoAlta;
      const btnCancelar = form.querySelector(".btn-cancelar-edicion");
      if (btnCancelar) btnCancelar.remove();
      form.reset();
      loadCatalogos();
      refreshCatalogCaches();
    } catch (err) {
      showMsg("msg-centro", err.message, false);
    }
  });

  document.querySelector("#tabla-centros tbody").addEventListener("click", async (e) => {
    const btn = e.target.closest("button[data-accion]");
    if (!btn) return;
    const id = Number(btn.dataset.id);
    if (btn.dataset.accion === "editar") {
      const c = _catalogos.centros.find((x) => x.id_centro_costo === id);
      if (!c) return;
      form.nombre.value = c.nombre || "";
      entrarModoEdicion(form, id, boton);
      form.scrollIntoView({ behavior: "smooth", block: "center" });
    } else if (btn.dataset.accion === "desactivar") {
      if (!confirm("¿Desactivar este centro de costo? Deja de aparecer en listados y selectores, pero no se borra ni afecta a movimientos ya registrados.")) return;
      try {
        await apiDelete(`/centros_costo/${id}`);
        loadCatalogos();
        refreshCatalogCaches();
      } catch (err) {
        showMsg("msg-centro", err.message, false);
      }
    }
  });
}

function initFormPlanCuenta() {
  const form = document.getElementById("form-plan-cuenta");
  const boton = form.querySelector("button[type=submit]");
  boton.dataset.textoAlta = boton.textContent;

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const payload = formToPayload(form);
    const editingId = form.dataset.editingId;
    try {
      if (editingId) {
        await apiPut(`/plan-cuentas/${editingId}`, payload);
        showMsg("msg-plan-cuenta", "Cuenta actualizada.");
      } else {
        await apiPost("/plan-cuentas", payload);
        showMsg("msg-plan-cuenta", "Cuenta agregada.");
      }
      delete form.dataset.editingId;
      boton.textContent = boton.dataset.textoAlta;
      const btnCancelar = form.querySelector(".btn-cancelar-edicion");
      if (btnCancelar) btnCancelar.remove();
      form.reset();
      form.codigo_cuenta.readOnly = false;
      form.es_imputable.checked = true;
      form.estado_activo.checked = true;
      loadCatalogos();
      refreshCatalogCaches();
    } catch (err) {
      showMsg("msg-plan-cuenta", err.message, false);
    }
  });

  document.querySelector("#tabla-plan-cuentas tbody").addEventListener("click", async (e) => {
    const btn = e.target.closest("button[data-accion]");
    if (!btn) return;
    const id = Number(btn.dataset.id);
    if (btn.dataset.accion === "editar") {
      const c = _catalogos.planCuentas.find((x) => x.id_cuenta === id);
      if (!c) return;
      form.codigo_cuenta.value = c.codigo_cuenta || "";
      // El Código es la clave de homologación (upsert) de la carga masiva y
      // el backend de edición ni siquiera lo recibe -- se deja de solo
      // lectura mientras se edita para no sugerir que cambiarlo haría algo.
      form.codigo_cuenta.readOnly = true;
      form.nombre_cuenta.value = c.nombre_cuenta || "";
      form.codigo_cuenta_padre.value = c.codigo_cuenta_padre || "";
      form.tipo_cuenta.value = c.tipo_cuenta || "";
      form.subclasificacion_resultado.value = c.subclasificacion_resultado || "";
      form.es_imputable.checked = !!c.es_imputable;
      form.estado_activo.checked = !!c.estado_activo;
      form.es_costo_variable.checked = !!c.es_costo_variable;
      entrarModoEdicion(form, id, boton, () => { form.codigo_cuenta.readOnly = false; });
      form.scrollIntoView({ behavior: "smooth", block: "center" });
    } else if (btn.dataset.accion === "desactivar") {
      if (!confirm("¿Desactivar esta cuenta? Si no tiene movimientos ni cuentas hijas se elimina directamente; si tiene historia, solo se desactiva (deja de aparecer en listados y selectores, pero no se borra ni afecta a sus movimientos ya registrados).")) return;
      try {
        await apiDelete(`/plan-cuentas/${id}`);
        loadCatalogos();
        refreshCatalogCaches();
      } catch (err) {
        showMsg("msg-plan-cuenta", err.message, false);
      }
    }
  });
}

// ---------------------------------------------------------------------------
// Carga masiva de catálogos (Fase 4 de la meta de Exportación/Carga Masiva)
// ---------------------------------------------------------------------------

function renderReporteCarga(contenedor, reporte) {
  const filas = reporte.errores
    .map((e) => `<tr><td>${e.fila}</td><td>${e.motivo}</td></tr>`)
    .join("");
  // "bloqueada": todo o nada -- si hubo cualquier error, no se cargó NADA
  // (ver carga_masiva.procesar_carga). El mensaje debe dejarlo clarísimo
  // para que el usuario no tenga que adivinar qué quedó cargado.
  const mensaje = reporte.bloqueada
    ? `Carga bloqueada: no se cargó ningún dato. Corrige ${reporte.errores.length === 1 ? "la fila indicada" : "las filas indicadas"} abajo y vuelve a subir el archivo.`
    : `${reporte.cargados} de ${reporte.total_filas} fila(s) cargadas correctamente.`;
  contenedor.innerHTML = `
    <p class="${reporte.bloqueada ? "err" : "ok"}">${mensaje}</p>
    ${filas ? `<table class="data-table"><thead><tr><th>Fila</th><th>Motivo</th></tr></thead><tbody>${filas}</tbody></table>` : ""}
  `;
}

function initCargaMasiva(modulo, onCargaOk) {
  const bloque = document.getElementById(`carga-masiva-${modulo}`);
  if (!bloque) return;
  const form = bloque.querySelector(".form-carga-masiva");
  const input = form.querySelector("input[type=file]");
  const contenedor = bloque.querySelector(".reporte-carga");

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const archivo = input.files[0];
    if (!archivo) return;
    contenedor.innerHTML = "<p>Cargando…</p>";
    try {
      const fd = new FormData();
      fd.append("archivo", archivo);
      const res = await fetch(`${API}/${modulo}/carga-masiva`, { method: "POST", body: fd });
      const data = await res.json();
      if (!res.ok) throw new Error(data.error || "Error al cargar el archivo");
      renderReporteCarga(contenedor, data);
      form.reset();
      if (onCargaOk) onCargaOk();
    } catch (err) {
      contenedor.innerHTML = `<p class="err">${err.message}</p>`;
    }
  });
}

// ---------------------------------------------------------------------------
// Informes Financieros Avanzados (Controller)
// ---------------------------------------------------------------------------

function fmtPct(n) {
  if (n === null || n === undefined) return "—";
  return `${n >= 0 ? "+" : ""}${n.toFixed(1)}%`;
}

function fmtVarCelda(variacion) {
  if (!variacion || variacion.absoluta === null || variacion.absoluta === undefined) {
    return `<span class="var-sindata">Sin dato previo</span>`;
  }
  const clase = variacion.absoluta > 0 ? "var-positiva" : variacion.absoluta < 0 ? "var-negativa" : "";
  return `<span class="${clase}">${fmtMoney(variacion.absoluta)} (${fmtPct(variacion.porcentual)})</span>`;
}

function fmtRatio(n) {
  return n === null || n === undefined ? "N/D" : n.toFixed(2);
}

function fmtPctKpi(n) {
  return n === null || n === undefined ? "N/D" : `${n.toFixed(1)}%`;
}

function mostrarErrorInforme(panel, mensaje) {
  let p = panel.querySelector(".informe-error");
  if (!p) {
    p = document.createElement("p");
    p.className = "informe-error";
    panel.querySelector(".panel-header").insertAdjacentElement("afterend", p);
  }
  p.textContent = `No se pudo cargar este informe: ${mensaje}`;
}

function limpiarErrorInforme(panel) {
  const p = panel.querySelector(".informe-error");
  if (p) p.remove();
}

function renderCascadaResultados(cascada) {
  const filasCascada = [
    ["Ventas Netas (Ingresos)", cascada.ingresos, false],
    ["(-) Costo de Ventas", -cascada.costo_venta, false],
    ["= Resultado Bruto", cascada.resultado_bruto, true],
    ["(-) Gastos de Administración y Ventas (GAV)", -cascada.gav, false],
    ["= EBITDA", cascada.ebitda, true],
    ["(-) Depreciación y Amortización", -cascada.depreciacion_amortizacion, false],
    ["= EBIT (Resultado Operacional)", cascada.ebit, true],
    ["(-/+) Resultado Financiero", -cascada.resultado_financiero, false],
    ["= EBT (Resultado antes de Impuesto)", cascada.ebt, true],
    ["(-) Impuesto a la Renta", -cascada.impuesto_renta, false],
  ];
  if (cascada.sin_clasificar) {
    filasCascada.push([
      "(-) Gastos/Costos sin sub-clasificar (pendiente en el plan de cuentas)",
      -cascada.sin_clasificar,
      false,
    ]);
  }
  filasCascada.push(["= Resultado Neto", cascada.resultado_neto, true]);

  const tbodyCascada = document.querySelector("#tabla-cascada-resultados tbody");
  tbodyCascada.innerHTML = "";
  filasCascada.forEach(([etiqueta, monto, negrita]) => {
    const tr = document.createElement("tr");
    if (negrita) tr.style.fontWeight = "600";
    tr.innerHTML = `<td>${etiqueta}</td><td style="text-align:right">${fmtMoney(monto)}</td>`;
    tbodyCascada.appendChild(tr);
  });
}

function renderKpis(kpis) {
  document.getElementById("kpi-razon-corriente").textContent = fmtRatio(kpis.liquidez.razon_corriente);
  document.getElementById("kpi-prueba-acida").textContent = fmtRatio(kpis.liquidez.prueba_acida);
  document.getElementById("kpi-capital-trabajo").textContent = fmtMoney(kpis.liquidez.capital_trabajo);
  document.getElementById("kpi-endeudamiento").textContent = fmtRatio(kpis.apalancamiento.endeudamiento);
  document.getElementById("kpi-deuda-patrimonio").textContent = fmtRatio(kpis.apalancamiento.deuda_patrimonio);
  document.getElementById("kpi-margen-bruto").textContent = fmtPctKpi(kpis.rentabilidad.margen_bruto_pct);
  document.getElementById("kpi-margen-neto").textContent = fmtPctKpi(kpis.rentabilidad.margen_neto_pct);
  document.getElementById("kpi-roe").textContent = fmtPctKpi(kpis.rentabilidad.roe_pct);
  document.getElementById("kpi-roa").textContent = fmtPctKpi(kpis.rentabilidad.roa_pct);
}

function renderComparacionPeriodos(comparacion) {
  const tbodyMensual = document.querySelector("#tabla-comparacion-mensual tbody");
  tbodyMensual.innerHTML = "";
  comparacion.periodos.forEach((p) => {
    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td>${p.mes}</td>
      <td>${fmtMoney(p.ingresos)}</td>
      <td>${fmtMoney(p.costos_gastos)}</td>
      <td>${fmtMoney(p.resultado)}</td>
      <td>${fmtVarCelda(p.var_mom.resultado)}</td>
      <td>${fmtVarCelda(p.var_yoy.resultado)}</td>
    `;
    tbodyMensual.appendChild(tr);
  });

  const tbodyYtd = document.querySelector("#tabla-comparacion-ytd tbody");
  tbodyYtd.innerHTML = "";
  comparacion.ytd.forEach((y) => {
    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td>${y.anio} (hasta ${y.hasta_mes})</td>
      <td>${fmtMoney(y.ingresos_ytd)}</td>
      <td>${fmtMoney(y.costos_gastos_ytd)}</td>
      <td>${fmtMoney(y.resultado_ytd)}</td>
      <td>${fmtVarCelda(y.var_yoy_ytd.resultado)}</td>
    `;
    tbodyYtd.appendChild(tr);
  });
}

function renderBalanceOchoColumnas(balance) {
  const tbodyBalance = document.querySelector("#tabla-balance-8-columnas tbody");
  tbodyBalance.innerHTML = "";
  balance.cuentas.forEach((c) => {
    const tr = document.createElement("tr");
    tr.innerHTML = `
      <td>${c.codigo_cuenta}</td>
      <td>${c.nombre_cuenta}</td>
      <td>${fmtMoney(c.suma_debe)}</td>
      <td>${fmtMoney(c.suma_haber)}</td>
      <td>${fmtMoney(c.saldo_deudor)}</td>
      <td>${fmtMoney(c.saldo_acreedor)}</td>
      <td>${fmtMoney(c.inventario_activo)}</td>
      <td>${fmtMoney(c.inventario_pasivo)}</td>
      <td>${fmtMoney(c.inventario_patrimonio)}</td>
      <td>${fmtMoney(c.perdida)}</td>
      <td>${fmtMoney(c.ganancia)}</td>
    `;
    tbodyBalance.appendChild(tr);
  });

  const t = balance.totales;
  const tfoot = document.querySelector("#tabla-balance-8-columnas tfoot");
  tfoot.innerHTML = `
    <tr style="font-weight:600">
      <td colspan="2">Totales</td>
      <td>${fmtMoney(t.suma_debe)}</td>
      <td>${fmtMoney(t.suma_haber)}</td>
      <td>${fmtMoney(t.saldo_deudor)}</td>
      <td>${fmtMoney(t.saldo_acreedor)}</td>
      <td>${fmtMoney(t.inventario_activo)}</td>
      <td>${fmtMoney(t.inventario_pasivo)}</td>
      <td>${fmtMoney(t.inventario_patrimonio)}</td>
      <td>${fmtMoney(t.perdida)}</td>
      <td>${fmtMoney(t.ganancia)}</td>
    </tr>
  `;
}

async function loadInformes() {
  // Promise.allSettled (no Promise.all): si UN informe falla (ej. falta
  // correr una migración SQL nueva, como sql/agregar_subclasificacion_resultado.sql,
  // y la tabla/columna todavía no existe en el SQL Server del usuario),
  // los otros tres NO deben quedar en blanco -- cada panel se resuelve de
  // forma independiente. Bug corregido 2026-11-22: antes esto usaba
  // Promise.all, así que un solo informe nuevo que fallara (típicamente
  // porque `git pull` trae el código pero no corre las migraciones SQL
  // nuevas contra la base real) dejaba TODA la página de Informes vacía,
  // incluso los paneles que ya funcionaban antes.
  const [balanceR, comparacionR, kpisR, cascadaR, saldoHonorariosR] = await Promise.allSettled([
    apiGet("/informes/balance-8-columnas"),
    apiGet("/informes/comparacion-periodos"),
    apiGet("/informes/kpis"),
    apiGet("/informes/estado-resultados-cascada"),
    apiGet("/cierre/variacion-honorarios/saldo-pendiente"),
  ]);

  const panelBalance = document.getElementById("panel-balance-8-columnas");
  const panelComparacion = document.getElementById("panel-comparacion-periodos");
  const panelKpis = document.getElementById("panel-kpis");
  const panelCascada = document.getElementById("panel-cascada-resultados");
  const panelCierreHonorarios = document.getElementById("panel-cierre-honorarios");

  // El modo demo (SQLite, sin plan de cuentas real) lo decide el primer
  // informe de los 3 "clásicos" que haya respondido bien -- los 4 corren
  // sobre el mismo DB_ENGINE, así que alcanza con uno. Si ese también
  // falló (error real, no demo), se trata cada panel por separado más
  // abajo en vez de asumir nada.
  const primerOk = [balanceR, comparacionR, kpisR].find((r) => r.status === "fulfilled");
  const modoDemo = primerOk ? primerOk.value.modo_demo : false;
  document.getElementById("informes-modo-demo").style.display = modoDemo ? "" : "none";

  panelBalance.style.display = modoDemo ? "none" : "";
  panelComparacion.style.display = modoDemo ? "none" : "";
  panelKpis.style.display = modoDemo ? "none" : "";
  panelCascada.style.display = modoDemo ? "none" : "";
  panelCierreHonorarios.style.display = modoDemo ? "none" : "";
  if (modoDemo) return;

  if (balanceR.status === "fulfilled") {
    limpiarErrorInforme(panelBalance);
    renderBalanceOchoColumnas(balanceR.value);
  } else {
    mostrarErrorInforme(panelBalance, balanceR.reason.message);
  }

  if (comparacionR.status === "fulfilled") {
    limpiarErrorInforme(panelComparacion);
    renderComparacionPeriodos(comparacionR.value);
  } else {
    mostrarErrorInforme(panelComparacion, comparacionR.reason.message);
  }

  if (kpisR.status === "fulfilled") {
    limpiarErrorInforme(panelKpis);
    renderKpis(kpisR.value);
  } else {
    mostrarErrorInforme(panelKpis, kpisR.reason.message);
  }

  if (cascadaR.status === "fulfilled") {
    limpiarErrorInforme(panelCascada);
    renderCascadaResultados(cascadaR.value);
  } else {
    mostrarErrorInforme(
      panelCascada,
      `${cascadaR.reason.message} (¿corriste sql/agregar_subclasificacion_resultado.sql contra tu SQL Server?)`
    );
  }

  if (saldoHonorariosR.status === "fulfilled") {
    limpiarErrorInforme(panelCierreHonorarios);
    document.getElementById("saldo-variacion-honorarios").textContent = fmtMoney(saldoHonorariosR.value.saldo_pendiente);
  } else {
    mostrarErrorInforme(
      panelCierreHonorarios,
      `${saldoHonorariosR.reason.message} (¿corriste sql/agregar_variacion_costeo_honorarios.sql contra tu SQL Server?)`
    );
  }
}

function initCierreHonorarios() {
  const form = document.getElementById("form-cierre-honorarios");
  const contenedor = document.getElementById("reporte-cierre-honorarios");
  if (!form) return;

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const periodoInput = document.getElementById("cierre-periodo").value; // "AAAA-MM"
    const fechaAsiento = document.getElementById("cierre-fecha").value; // "AAAA-MM-DD"
    if (!periodoInput || !fechaAsiento) return;

    contenedor.innerHTML = "<p>Cerrando…</p>";
    try {
      const data = await apiPost("/cierre/variacion-honorarios", {
        periodo_contable: periodoInput,
        fecha_asiento: fechaAsiento,
      });
      if (data.regularizado) {
        contenedor.innerHTML = `<p class="ok">Variación regularizada: ${fmtMoney(data.monto_regularizado)} (asiento #${data.id_asiento}).</p>`;
      } else {
        contenedor.innerHTML = `<p class="ok">Sin diferencia que regularizar: la cuenta 2125 ya estaba en cero.</p>`;
      }
      document.getElementById("saldo-variacion-honorarios").textContent = fmtMoney(0);
    } catch (err) {
      contenedor.innerHTML = `<p class="err">${err.message}</p>`;
    }
  });
}

// ---------------------------------------------------------------------------
// Arranque
// ---------------------------------------------------------------------------

document.addEventListener("DOMContentLoaded", () => {
  initNav();
  initFormVenta();
  initFormCompra();
  initFormCaja();
  initCobrosYPagos();
  initFlujoCaja();
  initCompromisosYCreditos();
  initFormTercero();
  initFormProducto();
  initFormCentro();
  initFormPlanCuenta();
  initAccionesMasivas("terceros", "#tabla-terceros", "/terceros", "msg-tercero");
  initAccionesMasivas("productos", "#tabla-productos", "/productos", "msg-producto");
  initAccionesMasivas("centros_costo", "#tabla-centros", "/centros_costo", "msg-centro");
  initAccionesMasivas("plan_cuentas", "#tabla-plan-cuentas", "/plan-cuentas", "msg-plan-cuenta");
  initBusquedaTabla("buscar-terceros", "#tabla-terceros");
  initBusquedaTabla("buscar-productos", "#tabla-productos");
  initBusquedaTabla("buscar-centros", "#tabla-centros");
  initBusquedaTabla("buscar-plan-cuentas", "#tabla-plan-cuentas");
  const onCargaMasivaOk = () => {
    loadCatalogos();
    refreshCatalogCaches();
  };
  initCargaMasiva("terceros", onCargaMasivaOk);
  initCargaMasiva("productos", onCargaMasivaOk);
  initCargaMasiva("centros_costo", onCargaMasivaOk);
  initCargaMasiva("plan-cuentas", onCargaMasivaOk);
  initCargaMasiva("ventas", loadVentas);
  initCargaMasiva("compras", loadCompras);
  initCargaMasiva("caja", loadCaja);
  initCargaMasiva("compromisos-recurrentes", loadCompromisos);
  initCargaMasiva("creditos", loadCreditos);
  initCierreHonorarios();

  // Carga inicial (vista por defecto: dashboard)
  loadDashboard();
});
