"""Mantenimiento de vehículos: registrar, consultar, finalizar e historial por vehículo."""
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db.models import Count, Max, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render

from alquileres.servicios import ultimo_kilometraje
from miprimerapp.fechas import entre_fechas
from miprimerapp.models import CargoContrato, Mantenimiento, Vehiculo
from usuarios.seguridad import permiso_requerido

from . import servicios
from .forms import (
    ConsultaMantenimientoForm, FinalizarMantenimientoForm, FlotaForm, MantenimientoForm, PagosMantenimientoForm,
)


def _trabajo(m):
    """Qué se hizo, en pocas palabras: el motivo del pago sin el "Pago por" del principio,
    o la descripción / la falla reportada si todavía no tiene motivo."""
    texto = (m.concepto_pago or m.descripcion or m.reporte_falla or "").strip()
    if texto.lower().startswith("pago por "):
        texto = texto[len("pago por "):]
    return texto[:1].upper() + texto[1:]


@permiso_requerido("mantenimiento.gestionar")
def consulta(request):
    form = ConsultaMantenimientoForm(request.GET or None)
    lista = Mantenimiento.objects.select_related("id_vehiculo", "id_empleado", "id_recepcion__id_contrato").prefetch_related("cargos")
    if form.is_valid():
        d = form.cleaned_data
        if d["estado"]:
            lista = lista.filter(estado=d["estado"])
        if d["tipo"]:
            lista = lista.filter(tipo_mantenimiento=d["tipo"])
        if d["vehiculo"]:
            lista = lista.filter(id_vehiculo=d["vehiculo"])
    mantenimientos = list(lista)
    for m in mantenimientos:
        m.trabajo = _trabajo(m)
        m.cobrado_al_cliente = bool(m.cargos.all())
        # Vino de una devolución con daño, ya se finalizó y quedó sin costo: conviene revisarlo.
        m.falta_costo = m.estado == "FINALIZADO" and m.id_recepcion_id is not None and not m.costo
    finalizados = [m for m in mantenimientos if m.estado == "FINALIZADO"]
    return render(
        request,
        "mantenimiento/consulta.html",
        {
            "form": form,
            "mantenimientos": mantenimientos,
            "pendientes": len(mantenimientos) - len(finalizados),
            "finalizados": len(finalizados),
            "gastado": sum((m.costo or 0 for m in finalizados), 0),
            "cobrado_clientes": sum((m.costo or 0 for m in finalizados if m.cobrado_al_cliente), 0),
            "filtrado": bool(request.GET),
        },
    )


@permiso_requerido("mantenimiento.gestionar")
def registrar(request):
    inicial = {}
    if request.GET.get("vehiculo", "").isdigit():
        inicial["id_vehiculo"] = request.GET["vehiculo"]
    form = MantenimientoForm(request.POST or None, initial=inicial)
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        try:
            mantenimiento = servicios.registrar_mantenimiento(
                d["id_vehiculo"],
                tipo=d["tipo_mantenimiento"],
                fecha=d["fecha_mantenimiento"],
                reporte_falla=d["reporte_falla"],
                plan=d["plan_mantenimiento"],
                usuario=request.usuario,
            )
        except ValidationError as error:
            form.add_error(None, error)
        else:
            messages.success(request, f"Se registró el mantenimiento {mantenimiento.pk}. El vehículo {mantenimiento.id_vehiculo.patente} quedó en mantenimiento.")
            return redirect("mantenimiento:detalle", pk=mantenimiento.pk)
    return render(request, "mantenimiento/registrar.html", {"form": form})


def _mantenimiento(pk):
    return get_object_or_404(
        Mantenimiento.objects.select_related("id_vehiculo__id_categoria", "id_empleado", "id_recepcion__id_contrato__id_cliente"),
        pk=pk,
    )


@permiso_requerido("mantenimiento.gestionar")
def detalle(request, pk):
    mantenimiento = _mantenimiento(pk)
    form = FinalizarMantenimientoForm(request.POST or None, mantenimiento=mantenimiento)
    if request.method == "POST" and form.is_valid():
        try:
            servicios.finalizar_mantenimiento(mantenimiento, usuario=request.usuario, **form.cleaned_data)
        except ValidationError as error:
            form.add_error(None, error)
        else:
            mantenimiento.refresh_from_db()
            vehiculo = Vehiculo.objects.get(pk=mantenimiento.id_vehiculo_id)
            messages.success(
                request,
                f"Se finalizó el mantenimiento {mantenimiento.pk}. {vehiculo.patente} quedó {vehiculo.get_estado_operativo_display().lower()}.",
            )
            return redirect("mantenimiento:detalle", pk=mantenimiento.pk)
    return render(request, "mantenimiento/detalle.html", {"m": mantenimiento, "form": form})


@permiso_requerido("mantenimiento.gestionar")
def historial(request, pk):
    """Ficha del vehículo: mantenimientos (historial) y alquileres en los que participó."""
    vehiculo = get_object_or_404(Vehiculo.objects.select_related("id_categoria"), pk=pk)
    historial = (
        vehiculo.historial.select_related("id_mantenimiento__id_empleado")
        .prefetch_related("id_mantenimiento__cargos__id_contrato")
        .order_by("-fecha", "-id_historial")
    )
    pendientes = vehiculo.mantenimientos.filter(estado="PENDIENTE").select_related("id_empleado")
    alquileres = (
        vehiculo.detalles_contrato.select_related("id_contrato__id_cliente")
        .order_by("-id_contrato__fecha_contrato")
    )
    return render(
        request,
        "mantenimiento/historial.html",
        {
            "vehiculo": vehiculo,
            "historial": historial,
            "pendientes": pendientes,
            "alquileres": alquileres,
            "ultimo_km": ultimo_kilometraje(vehiculo),
            "costo_total": vehiculo.mantenimientos.filter(estado="FINALIZADO").aggregate(t=Sum("costo"))["t"] or 0,
        },
    )


@permiso_requerido("mantenimiento.gestionar")
def pagos(request):
    """Panel de pagos de mantenimiento: cada trabajo con su costo y el motivo del pago
    ("Pago por luz de giro quemada"), y si se le cobró al cliente o lo pagó la empresa."""
    form = PagosMantenimientoForm(request.GET or None)
    lista = (
        Mantenimiento.objects.filter(estado="FINALIZADO", costo__gt=0)
        .select_related("id_vehiculo", "id_empleado", "id_recepcion__id_contrato")
        .prefetch_related("cargos__id_contrato__id_cliente")
        .order_by("-fecha_finalizacion", "-id_mantenimiento")
    )
    if form.is_valid():
        d = form.cleaned_data
        if d["fecha_desde"] or d["fecha_hasta"]:
            lista = lista.filter(**entre_fechas("fecha_finalizacion", d["fecha_desde"], d["fecha_hasta"]))
        if d["vehiculo"]:
            lista = lista.filter(id_vehiculo=d["vehiculo"])
        if d["tipo"]:
            lista = lista.filter(tipo_mantenimiento=d["tipo"])
        if d["cobrado"] == "SI":
            lista = lista.filter(cargos__isnull=False).distinct()
        elif d["cobrado"] == "NO":
            lista = lista.filter(cargos__isnull=True)
        if d["motivo"]:
            lista = lista.filter(Q(concepto_pago__icontains=d["motivo"]) | Q(descripcion__icontains=d["motivo"]))
    total = lista.aggregate(t=Sum("costo"))["t"] or 0
    cobrado = (
        CargoContrato.objects.filter(tipo_cargo="MANTENIMIENTO", id_mantenimiento__in=lista).aggregate(t=Sum("importe"))["t"] or 0
    )
    return render(request, "mantenimiento/pagos.html", {
        "form": form, "pagos": lista, "total": total, "cobrado": cobrado, "empresa": total - cobrado,
        "filtrado": bool(request.GET),
    })


@permiso_requerido("mantenimiento.gestionar")
def por_vehiculo(request):
    """Historial de mantenimiento de toda la flota: un renglón por auto con sus totales
    y el acceso a su historial completo."""
    form = FlotaForm(request.GET or None)
    vehiculos = Vehiculo.objects.select_related("id_categoria").order_by("patente")
    if form.is_valid():
        d = form.cleaned_data
        if d["buscar"]:
            q = d["buscar"].strip()
            vehiculos = vehiculos.filter(Q(patente__icontains=q) | Q(marca__icontains=q) | Q(modelo__icontains=q))
        if d["categoria"]:
            vehiculos = vehiculos.filter(id_categoria=d["categoria"])
        if d["solo_con_mantenimientos"]:
            vehiculos = vehiculos.filter(mantenimientos__isnull=False).distinct()
    vehiculos = vehiculos.annotate(
        cantidad=Count("mantenimientos", distinct=True),
        preventivos=Count("mantenimientos", filter=Q(mantenimientos__tipo_mantenimiento="PREVENTIVO"), distinct=True),
        correctivos=Count("mantenimientos", filter=Q(mantenimientos__tipo_mantenimiento="CORRECTIVO"), distinct=True),
        pendientes=Count("mantenimientos", filter=Q(mantenimientos__estado="PENDIENTE"), distinct=True),
        ultimo=Max("mantenimientos__fecha_mantenimiento"),
    )
    costos = {
        f["id_vehiculo"]: f["t"]
        for f in Mantenimiento.objects.filter(estado="FINALIZADO").values("id_vehiculo").annotate(t=Sum("costo"))
    }
    cobrados = {
        f["id_vehiculo"]: f["t"]
        for f in CargoContrato.objects.filter(tipo_cargo="MANTENIMIENTO").values("id_vehiculo").annotate(t=Sum("importe"))
    }
    filas = [(v, costos.get(v.pk) or 0, cobrados.get(v.pk) or 0) for v in vehiculos]
    return render(request, "mantenimiento/por_vehiculo.html", {
        "form": form, "filas": filas, "filtrado": bool(request.GET),
        "total_costo": sum(c for _, c, _ in filas), "total_cobrado": sum(c for _, _, c in filas),
        "total_ordenes": sum(v.cantidad for v, _, _ in filas),
    })
