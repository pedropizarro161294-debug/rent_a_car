"""Parcial N.º 2 - Módulo M2: reportes consolidados.

Cada reporte cruza datos de dos o más procesos transaccionales:

  1. Ranking de clientes por facturación ... Alquiler + Pagos + Recepción (recargos)
  2. Deudores con antigüedad de la deuda .... Alquiler + Pagos + Recepción (recargos)
  3. Rentabilidad por vehículo ............. Alquiler + Recepción + Mantenimiento (costos)
  4. Cargos adicionales por concepto ....... Recepción (demora, combustible) + Mantenimiento + Pagos

Cada función recibe los filtros ya validados y devuelve un `Reporte` con columnas,
filas y totales listos para mostrar en pantalla (grilla paginada) o exportar a PDF.
"""
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import timedelta
from decimal import Decimal

from django.db.models import Count, Max, Q, Sum
from django.template.defaultfilters import floatformat
from django.urls import reverse
from django.utils import timezone

from miprimerapp.models import CargoContrato, ContratoAlquiler, DetalleContrato, Mantenimiento, Pago, Vehiculo
from miprimerapp.fechas import entre_fechas

CERO = Decimal("0")


def pesos(valor):
    return f"${floatformat(valor or 0, '2g')}"


def porcentaje(valor):
    return f"{floatformat(valor or 0, '1g')} %"


def celda(texto, *, num=False, url=None, cls=""):
    return {"t": texto, "num": num, "url": url, "cls": cls}


@dataclass
class Reporte:
    titulo: str
    procesos: str
    columnas: list
    filas: list = field(default_factory=list)
    totales: list = field(default_factory=list)
    resumen: list = field(default_factory=list)  # tarjetas (título, valor, detalle) sobre la grilla
    nota: str = ""


def _columnas(*definiciones):
    """'Texto' -> columna de texto; '#Texto' -> columna numérica (alineada a la derecha)."""
    return [{"titulo": d.lstrip("#"), "num": d.startswith("#")} for d in definiciones]


def _recargos_por_contrato(ids):
    """Cargos adicionales (demora, combustible, mantenimiento, otros) de cada contrato."""
    filas = CargoContrato.objects.filter(id_contrato__in=ids).values("id_contrato").annotate(t=Sum("importe"))
    return {f["id_contrato"]: f["t"] or CERO for f in filas}


def _pagado_por_contrato(ids):
    filas = Pago.objects.filter(id_contrato__in=ids, estado="REGISTRADO").values("id_contrato").annotate(t=Sum("importe"))
    return {f["id_contrato"]: f["t"] or CERO for f in filas}


# ---------------------------------------------------------------- 1. Ranking de clientes
def ranking_clientes(desde, hasta, estado=""):
    contratos = ContratoAlquiler.objects.filter(**entre_fechas("fecha_contrato", desde, hasta)).exclude(estado="ANULADO")
    if estado:
        contratos = contratos.filter(estado=estado)
    contratos = list(contratos.select_related("id_cliente"))
    ids = [c.pk for c in contratos]
    recargos, pagado = _recargos_por_contrato(ids), _pagado_por_contrato(ids)

    por_cliente = {}
    for c in contratos:
        fila = por_cliente.setdefault(
            c.id_cliente_id,
            {"cliente": c.id_cliente, "alquileres": 0, "dias": 0, "facturado": CERO, "cobrado": CERO, "ultimo": None},
        )
        fila["alquileres"] += 1
        fila["dias"] += c.cantidad_dias
        fila["facturado"] += c.monto_total + recargos.get(c.pk, CERO)
        fila["cobrado"] += pagado.get(c.pk, CERO)
        fila["ultimo"] = max(filter(None, [fila["ultimo"], c.fecha_contrato]))

    ordenadas = sorted(por_cliente.values(), key=lambda f: f["facturado"], reverse=True)
    total = sum((f["facturado"] for f in ordenadas), CERO)
    reporte = Reporte(
        titulo="Ranking de clientes por facturación",
        procesos="Alquiler + Pagos + Recepción y Mantenimiento (cargos adicionales)",
        columnas=_columnas("#Puesto", "Cliente", "DNI", "#Alquileres", "#Días", "#Facturado", "#Cobrado", "#Saldo", "#% del total", "Último alquiler"),
        nota="Facturado = total de los alquileres no anulados registrados en el período + sus cargos adicionales (demora, combustible, mantenimiento).",
    )
    acumulado = CERO
    for puesto, f in enumerate(ordenadas, start=1):
        cliente = f["cliente"]
        saldo = f["facturado"] - f["cobrado"]
        acumulado += f["facturado"]
        reporte.filas.append([
            celda(str(puesto), num=True),
            celda(f"{cliente.apellido}, {cliente.nombre}", url=reverse("alquileres:cliente_reservas", args=[cliente.pk])),
            celda(cliente.dni),
            celda(str(f["alquileres"]), num=True),
            celda(str(f["dias"]), num=True),
            celda(pesos(f["facturado"]), num=True),
            celda(pesos(f["cobrado"]), num=True),
            celda(pesos(saldo), num=True, cls="resultado-negativo" if saldo > 0 else ""),
            celda(porcentaje(f["facturado"] * 100 / total if total else 0), num=True),
            celda(timezone.localtime(f["ultimo"]).strftime("%d/%m/%Y")),
        ])
    cobrado = sum((f["cobrado"] for f in ordenadas), CERO)
    reporte.totales = [
        celda("Totales"), celda(f"{len(ordenadas)} clientes"), celda(""),
        celda(str(sum(f["alquileres"] for f in ordenadas)), num=True),
        celda(str(sum(f["dias"] for f in ordenadas)), num=True),
        celda(pesos(total), num=True), celda(pesos(cobrado), num=True), celda(pesos(total - cobrado), num=True),
        celda("100 %" if total else "0 %", num=True), celda(""),
    ]
    top = ordenadas[: max(1, round(len(ordenadas) * 0.2))] if ordenadas else []
    top_total = sum((f["facturado"] for f in top), CERO)
    reporte.resumen = [
        ("Clientes con alquileres", str(len(ordenadas)), "En el período"),
        ("Facturación", pesos(total), f"Cobrado {pesos(cobrado)}"),
        ("Ticket promedio por cliente", pesos(total / len(ordenadas) if ordenadas else 0), "Facturado / clientes"),
        ("Concentración (20 % top)", porcentaje(top_total * 100 / total if total else 0), f"{len(top)} cliente(s) del ranking"),
    ]
    return reporte


# ---------------------------------------------------------------- 2. Deudores con antigüedad
TRAMOS = [
    ("POR_VENCER", "Por vencer"),
    ("0_30", "0 a 30 días"),
    ("31_60", "31 a 60 días"),
    ("MAS_60", "Más de 60 días"),
]


def _tramo(dias):
    if dias < 0:
        return "POR_VENCER"
    if dias <= 30:
        return "0_30"
    if dias <= 60:
        return "31_60"
    return "MAS_60"


def deudores(desde, hasta, tramo=""):
    hoy = timezone.localdate()
    contratos = list(
        ContratoAlquiler.objects.filter(**entre_fechas("fecha_contrato", desde, hasta))
        .exclude(estado="ANULADO")
        .select_related("id_cliente")
    )
    ids = [c.pk for c in contratos]
    recargos, pagado = _recargos_por_contrato(ids), _pagado_por_contrato(ids)
    ultimo_cargo = {
        f["id_contrato"]: f["u"]
        for f in CargoContrato.objects.filter(id_contrato__in=ids).values("id_contrato").annotate(u=Max("fecha_cargo"))
    }

    filas_datos = []
    for c in contratos:
        total = c.monto_total + recargos.get(c.pk, CERO)
        cobrado = pagado.get(c.pk, CERO)
        saldo = total - cobrado
        if saldo <= 0:
            continue
        # El alquiler se paga antes del retiro; lo que queda después son cargos adicionales.
        vence = c.fecha_inicio
        if c.pk in ultimo_cargo and c.estado != "CONFIRMADO":
            vence = timezone.localtime(ultimo_cargo[c.pk]).date()
        dias = (hoy - vence).days
        filas_datos.append({"c": c, "total": total, "cobrado": cobrado, "saldo": saldo, "vence": vence, "dias": dias, "tramo": _tramo(dias)})

    por_tramo = defaultdict(lambda: [0, CERO])
    for f in filas_datos:
        por_tramo[f["tramo"]][0] += 1
        por_tramo[f["tramo"]][1] += f["saldo"]
    if tramo:
        filas_datos = [f for f in filas_datos if f["tramo"] == tramo]
    filas_datos.sort(key=lambda f: (-f["dias"], -f["saldo"]))

    nombres = dict(TRAMOS)
    reporte = Reporte(
        titulo="Deudores con antigüedad de la deuda",
        procesos="Alquiler + Pagos + Recepción y Mantenimiento (cargos adicionales)",
        columnas=_columnas("Contrato", "Cliente", "Estado", "Vence", "#Días", "Tramo", "#Total a pagar", "#Pagado", "#Saldo"),
        nota="Vence: fecha de retiro (el alquiler se paga antes de la entrega) o, si quedó un cargo adicional, la fecha del último cargo. Días = días transcurridos desde el vencimiento al día de hoy.",
    )
    for f in filas_datos:
        c = f["c"]
        reporte.filas.append([
            celda(c.numero_contrato, url=reverse("alquileres:detalle", args=[c.pk])),
            celda(f"{c.id_cliente.apellido}, {c.id_cliente.nombre}"),
            celda(c.get_estado_display()),
            celda(f["vence"].strftime("%d/%m/%Y")),
            celda(str(f["dias"]), num=True, cls="resultado-negativo" if f["dias"] > 30 else ""),
            celda(nombres[f["tramo"]]),
            celda(pesos(f["total"]), num=True),
            celda(pesos(f["cobrado"]), num=True),
            celda(pesos(f["saldo"]), num=True, cls="resultado-negativo"),
        ])
    reporte.totales = [
        celda("Totales"), celda(f"{len(filas_datos)} deudas"), celda(""), celda(""), celda(""), celda(""),
        celda(pesos(sum((f["total"] for f in filas_datos), CERO)), num=True),
        celda(pesos(sum((f["cobrado"] for f in filas_datos), CERO)), num=True),
        celda(pesos(sum((f["saldo"] for f in filas_datos), CERO)), num=True),
    ]
    reporte.resumen = [(nombres[t], pesos(por_tramo[t][1]), f"{por_tramo[t][0]} alquiler(es)") for t, _ in TRAMOS]
    return reporte


# ---------------------------------------------------------------- 3. Rentabilidad por vehículo
def rentabilidad_vehiculos(desde, hasta, categoria=None):
    vehiculos = Vehiculo.objects.select_related("id_categoria").order_by("patente")
    if categoria:
        vehiculos = vehiculos.filter(id_categoria=categoria)
    vehiculos = list(vehiculos)
    ids = [v.pk for v in vehiculos]
    dias_periodo = (hasta - desde).days + 1

    # Ingresos: renglones de contratos no anulados del período, netos del descuento (sin IVA).
    ingresos, dias, alquileres = defaultdict(lambda: CERO), defaultdict(int), defaultdict(int)
    detalles = (
        DetalleContrato.objects.filter(id_vehiculo__in=ids, **entre_fechas("id_contrato__fecha_contrato", desde, hasta))
        .exclude(id_contrato__estado="ANULADO")
        .values("id_vehiculo", "subtotal", "cantidad_dias", "id_contrato__porcentaje_descuento")
    )
    for d in detalles:
        neto = d["subtotal"] * (100 - d["id_contrato__porcentaje_descuento"]) / 100
        ingresos[d["id_vehiculo"]] += neto
        dias[d["id_vehiculo"]] += d["cantidad_dias"]
        alquileres[d["id_vehiculo"]] += 1
    recargos = {
        f["id_vehiculo"]: f["t"] or CERO
        for f in CargoContrato.objects.filter(id_vehiculo__in=ids, **entre_fechas("fecha_cargo", desde, hasta))
        .exclude(id_contrato__estado="ANULADO")
        .values("id_vehiculo").annotate(t=Sum("importe"))
    }
    mant = {
        f["id_vehiculo"]: f
        for f in Mantenimiento.objects.filter(id_vehiculo__in=ids, fecha_mantenimiento__range=(desde, hasta))
        .values("id_vehiculo")
        .annotate(cantidad=Count("pk"), costo=Sum("costo", filter=Q(estado="FINALIZADO")))
    }

    datos = []
    for v in vehiculos:
        costo = (mant.get(v.pk) or {}).get("costo") or CERO
        ingreso_total = ingresos[v.pk] + recargos.get(v.pk, CERO)
        resultado = ingreso_total - costo
        if v.estado != "ACTIVO" and not ingreso_total and not costo:
            continue  # vehículos dados de baja sin movimientos en el período
        datos.append({
            "v": v, "alquileres": alquileres[v.pk], "dias": dias[v.pk], "ingresos": ingresos[v.pk],
            "recargos": recargos.get(v.pk, CERO), "mantenimientos": (mant.get(v.pk) or {}).get("cantidad", 0),
            "costo": costo, "resultado": resultado,
            "margen": resultado * 100 / ingreso_total if ingreso_total else None,
            "ocupacion": min(dias[v.pk] * 100 / dias_periodo, 100),
        })
    datos.sort(key=lambda f: f["resultado"], reverse=True)

    reporte = Reporte(
        titulo="Rentabilidad por vehículo",
        procesos="Alquiler + Recepción y Mantenimiento (cargos adicionales) + Mantenimiento (costos)",
        columnas=_columnas("Patente", "Vehículo", "Categoría", "#Alquileres", "#Días", "#Ocupación", "#Ingresos alquiler", "#Cargos adic.", "#Mant.", "#Costo mant.", "#Resultado", "#Margen"),
        nota=f"Ingresos netos de descuento y sin IVA. Costo: mantenimientos finalizados del período. Ocupación = días alquilados / {dias_periodo} días del período.",
    )
    for f in datos:
        v = f["v"]
        reporte.filas.append([
            celda(v.patente, url=reverse("mantenimiento:historial", args=[v.pk])),
            celda(f"{v.marca} {v.modelo}"),
            celda(v.id_categoria.nombre_categoria),
            celda(str(f["alquileres"]), num=True),
            celda(str(f["dias"]), num=True),
            celda(porcentaje(f["ocupacion"]), num=True),
            celda(pesos(f["ingresos"]), num=True),
            celda(pesos(f["recargos"]), num=True),
            celda(str(f["mantenimientos"]), num=True),
            celda(pesos(f["costo"]), num=True),
            celda(pesos(f["resultado"]), num=True, cls="resultado-negativo" if f["resultado"] < 0 else "resultado-positivo"),
            celda(porcentaje(f["margen"]) if f["margen"] is not None else "—", num=True),
        ])
    ing = sum((f["ingresos"] for f in datos), CERO)
    rec = sum((f["recargos"] for f in datos), CERO)
    cos = sum((f["costo"] for f in datos), CERO)
    res = ing + rec - cos
    dias_total = sum(f["dias"] for f in datos)
    ocupacion = min(dias_total * 100 / (dias_periodo * len(datos)), 100) if datos else 0
    reporte.totales = [
        celda("Totales"), celda(f"{len(datos)} vehículos"), celda(""),
        celda(str(sum(f["alquileres"] for f in datos)), num=True), celda(str(dias_total), num=True),
        celda(porcentaje(ocupacion), num=True), celda(pesos(ing), num=True), celda(pesos(rec), num=True),
        celda(str(sum(f["mantenimientos"] for f in datos)), num=True), celda(pesos(cos), num=True),
        celda(pesos(res), num=True), celda(porcentaje(res * 100 / (ing + rec)) if ing + rec else "—", num=True),
    ]
    mejor = datos[0]["v"].patente if datos else "—"
    reporte.resumen = [
        ("Ingresos (alquiler + cargos adicionales)", pesos(ing + rec), f"{len(datos)} vehículos"),
        ("Costo de mantenimiento", pesos(cos), "Órdenes finalizadas"),
        ("Resultado", pesos(res), f"Margen {porcentaje(res * 100 / (ing + rec)) if ing + rec else '—'}"),
        ("Ocupación media de la flota", porcentaje(ocupacion), f"Más rentable: {mejor}"),
    ]
    return reporte


# ---------------------------------------------------------------- 4. Cargos adicionales por concepto
def cargos_adicionales(desde, hasta, tipo=""):
    """Cada cargo extra con su concepto (p. ej. "Cargo por combustible: 25 L faltantes",
    "Pago por luz de giro quemada"), cuánto ya se cobró de su contrato y el saldo."""
    cargos = (
        CargoContrato.objects.filter(**entre_fechas("fecha_cargo", desde, hasta))
        .exclude(id_contrato__estado="ANULADO")
        .select_related("id_contrato__id_cliente", "id_vehiculo")
        .order_by("fecha_cargo", "id_cargo")
    )
    if tipo:
        cargos = cargos.filter(tipo_cargo=tipo)
    cargos = list(cargos)
    nombres = dict(CargoContrato.TIPO_CARGO)
    reporte = Reporte(
        titulo="Cargos adicionales por concepto",
        procesos="Recepción (demora, combustible) + Mantenimiento (cobrado al cliente) + Pagos",
        columnas=_columnas("Fecha", "Contrato", "Cliente", "Patente", "Tipo", "Concepto", "#Cantidad", "#Precio unit.", "#Importe", "Estado del cobro"),
        nota="Cargos que se suman al alquiler al recibir el vehículo o al finalizar un mantenimiento cobrado al cliente. "
             "Estado del cobro: Cobrado si los pagos del contrato ya cubren el alquiler y sus cargos hasta este.",
    )
    contratos = {c.id_contrato_id for c in cargos}
    pagado = _pagado_por_contrato(contratos)
    # Un cargo está cobrado si los pagos del contrato cubren el alquiler y todos los cargos hasta él.
    acumulado, cobrado = {}, {}
    todos = CargoContrato.objects.filter(id_contrato__in=contratos).select_related("id_contrato").order_by("fecha_cargo", "id_cargo")
    for cargo in todos:
        acumulado[cargo.id_contrato_id] = acumulado.get(cargo.id_contrato_id, cargo.id_contrato.monto_total) + cargo.importe
        cobrado[cargo.pk] = pagado.get(cargo.id_contrato_id, CERO) >= acumulado[cargo.id_contrato_id]
    por_tipo = defaultdict(lambda: [0, CERO])
    for c in cargos:
        por_tipo[c.tipo_cargo][0] += 1
        por_tipo[c.tipo_cargo][1] += c.importe
        unidad = " L" if c.tipo_cargo == "COMBUSTIBLE" else " días" if c.tipo_cargo == "DEMORA" else ""
        reporte.filas.append([
            celda(timezone.localtime(c.fecha_cargo).strftime("%d/%m/%Y")),
            celda(c.id_contrato.numero_contrato, url=reverse("alquileres:detalle", args=[c.id_contrato_id])),
            celda(f"{c.id_contrato.id_cliente.apellido}, {c.id_contrato.id_cliente.nombre}"),
            celda(c.id_vehiculo.patente if c.id_vehiculo else "—"),
            celda(nombres.get(c.tipo_cargo, c.tipo_cargo)),
            celda(c.concepto),
            celda(f"{floatformat(c.cantidad, '-2g')}{unidad}", num=True),
            celda(pesos(c.precio_unitario), num=True),
            celda(pesos(c.importe), num=True),
            celda("Cobrado" if cobrado.get(c.pk) else "Pendiente", cls="" if cobrado.get(c.pk) else "resultado-negativo"),
        ])
    total = sum((c.importe for c in cargos), CERO)
    reporte.totales = [
        celda("Totales"), celda(f"{len(cargos)} cargos"), celda(""), celda(""), celda(""), celda(""), celda(""), celda(""),
        celda(pesos(total), num=True), celda(""),
    ]
    reporte.resumen = [
        (nombres[t], pesos(por_tipo[t][1]), f"{por_tipo[t][0]} cargo(s)") for t, _ in CargoContrato.TIPO_CARGO
    ]
    return reporte


def periodo_por_defecto():
    """Del 1 de enero al día de hoy (o los últimos 30 días en enero)."""
    hoy = timezone.localdate()
    desde = hoy.replace(month=1, day=1)
    if (hoy - desde).days < 30:
        desde = hoy - timedelta(days=30)
    return desde, hoy
