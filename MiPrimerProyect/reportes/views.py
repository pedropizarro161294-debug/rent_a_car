"""Reportes de gestión: toman los datos que generan todos los procesos
(alquiler, pagos, entrega/recepción y mantenimiento) para un período."""
from django.db.models import Count, Q, Sum
from django.core.paginator import Paginator
from django.shortcuts import render
from django.utils import timezone

from miprimerapp.models import ContratoAlquiler, DetalleContrato, Mantenimiento, Pago, Recepcion, Vehiculo
from usuarios.seguridad import permiso_requerido

from . import consolidados
from .forms import DeudoresForm, PeriodoForm, RankingClientesForm, RentabilidadForm


@permiso_requerido("reportes.consultar")
def tablero(request):
    form = PeriodoForm(request.GET or None)
    desde, hasta = form.periodo()

    contratos = ContratoAlquiler.objects.filter(fecha_contrato__date__range=(desde, hasta))
    validos = contratos.exclude(estado="ANULADO")
    alquileres = validos.aggregate(cantidad=Count("pk"), total=Sum("monto_total"))
    recargos = (
        Recepcion.objects.filter(fecha_recepcion__date__range=(desde, hasta)).aggregate(total=Sum("importe_recargo"))["total"] or 0
    )
    por_estado = [
        (texto, contratos.filter(estado=valor).count()) for valor, texto in ContratoAlquiler.ESTADO_CONTRATO
    ]

    pagos = Pago.objects.filter(estado="REGISTRADO", fecha_pago__date__range=(desde, hasta))
    cobros = pagos.values("medio_pago").annotate(cantidad=Count("pk"), total=Sum("importe")).order_by("-total")
    medios = dict(Pago.MEDIO_PAGO)
    cobros = [{"medio": medios.get(c["medio_pago"], c["medio_pago"]), **c} for c in cobros]
    total_cobrado = pagos.aggregate(total=Sum("importe"))["total"] or 0

    vehiculos = (
        DetalleContrato.objects.filter(id_contrato__in=validos)
        .values("id_vehiculo", "id_vehiculo__patente", "id_vehiculo__marca", "id_vehiculo__modelo")
        .annotate(alquileres=Count("id_contrato"), dias=Sum("cantidad_dias"), ingresos=Sum("subtotal"))
        .order_by("-alquileres", "-ingresos")[:10]
    )
    clientes = (
        validos.values("id_cliente", "id_cliente__apellido", "id_cliente__nombre")
        .annotate(alquileres=Count("pk"), total=Sum("monto_total"))
        .order_by("-total")[:10]
    )

    # Saldos pendientes de cualquier fecha: lo que falta cobrar hoy.
    con_saldo = []
    for contrato in ContratoAlquiler.objects.exclude(estado="ANULADO").select_related("id_cliente"):
        saldo = contrato.saldo()
        if saldo > 0:
            con_saldo.append((contrato, saldo))
    total_pendiente = sum((s for _, s in con_saldo), 0)

    flota = [
        (texto, Vehiculo.objects.filter(estado="ACTIVO", estado_operativo=valor).count())
        for valor, texto in Vehiculo.ESTADO_OPERATIVO
    ]
    total_flota = sum(c for _, c in flota)

    mantenimientos = Mantenimiento.objects.filter(fecha_mantenimiento__range=(desde, hasta))
    resumen_mant = mantenimientos.aggregate(
        cantidad=Count("pk"),
        preventivos=Count("pk", filter=Q(tipo_mantenimiento="PREVENTIVO")),
        correctivos=Count("pk", filter=Q(tipo_mantenimiento="CORRECTIVO")),
        desde_devolucion=Count("pk", filter=Q(id_recepcion__isnull=False)),
        pendientes=Count("pk", filter=Q(estado="PENDIENTE")),
        costo=Sum("costo", filter=Q(estado="FINALIZADO")),
    )
    mant_vehiculo = (
        mantenimientos.values("id_vehiculo", "id_vehiculo__patente")
        .annotate(cantidad=Count("pk"), costo=Sum("costo", filter=Q(estado="FINALIZADO")))
        .order_by("-cantidad")[:10]
    )

    return render(
        request,
        "reportes/tablero.html",
        {
            "form": form,
            "desde": desde,
            "hasta": hasta,
            "alquileres": alquileres,
            "recargos": recargos,
            "facturado": (alquileres["total"] or 0) + recargos,
            "por_estado": por_estado,
            "cobros": cobros,
            "total_cobrado": total_cobrado,
            "vehiculos": vehiculos,
            "clientes": clientes,
            "con_saldo": con_saldo,
            "total_pendiente": total_pendiente,
            "flota": flota,
            "total_flota": total_flota,
            "resumen_mant": resumen_mant,
            "mant_vehiculo": mant_vehiculo,
        },
    )


# ---------------------------------------------------------------- Parcial 2: reportes consolidados
FILAS_POR_PAGINA = 10


def _consolidado(request, form, reporte, nombre_url):
    """Muestra el reporte en una grilla paginada con totales al pie, o la versión para
    exportar a PDF (?exportar=pdf) con encabezado institucional y pie con filtros,
    usuario, fecha y hora."""
    filtros = request.GET.copy()
    filtros.pop("pagina", None)
    filtros.pop("exportar", None)
    contexto = {
        "form": form,
        "reporte": reporte,
        "nombre_url": nombre_url,
        "filtros": filtros.urlencode(),
        "filtros_texto": form.filtros_aplicados(),
        "generado": timezone.localtime(),
    }
    if request.GET.get("exportar") == "pdf":
        return render(request, "reportes/consolidado_pdf.html", contexto)
    contexto["pagina"] = Paginator(reporte.filas, FILAS_POR_PAGINA).get_page(request.GET.get("pagina"))
    return render(request, "reportes/consolidado.html", contexto)


def _filtro(form, nombre):
    return form.cleaned_data.get(nombre) if form.is_valid() else None


@permiso_requerido("reportes.consolidados")
def ranking_clientes(request):
    form = RankingClientesForm(request.GET or None)
    desde, hasta = form.periodo()
    reporte = consolidados.ranking_clientes(desde, hasta, _filtro(form, "estado") or "")
    return _consolidado(request, form, reporte, "reportes:ranking_clientes")


@permiso_requerido("reportes.consolidados")
def deudores(request):
    form = DeudoresForm(request.GET or None)
    desde, hasta = form.periodo()
    reporte = consolidados.deudores(desde, hasta, _filtro(form, "tramo") or "")
    return _consolidado(request, form, reporte, "reportes:deudores")


# Reporte sensible (costos y márgenes): solo perfiles con reportes.rentabilidad (Administrador).
@permiso_requerido("reportes.rentabilidad")
def rentabilidad(request):
    form = RentabilidadForm(request.GET or None)
    desde, hasta = form.periodo()
    reporte = consolidados.rentabilidad_vehiculos(desde, hasta, _filtro(form, "categoria"))
    return _consolidado(request, form, reporte, "reportes:rentabilidad")
