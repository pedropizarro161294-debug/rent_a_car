"""Mantenimiento de vehículos: registrar, consultar, finalizar e historial por vehículo."""
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db.models import Sum
from django.shortcuts import get_object_or_404, redirect, render

from alquileres.servicios import ultimo_kilometraje
from miprimerapp.models import Mantenimiento, Vehiculo
from usuarios.seguridad import permiso_requerido

from . import servicios
from .forms import ConsultaMantenimientoForm, FinalizarMantenimientoForm, MantenimientoForm


@permiso_requerido("mantenimiento.gestionar")
def consulta(request):
    form = ConsultaMantenimientoForm(request.GET or None)
    lista = Mantenimiento.objects.select_related("id_vehiculo", "id_empleado", "id_recepcion__id_contrato")
    if form.is_valid():
        d = form.cleaned_data
        if d["estado"]:
            lista = lista.filter(estado=d["estado"])
        if d["tipo"]:
            lista = lista.filter(tipo_mantenimiento=d["tipo"])
        if d["vehiculo"]:
            lista = lista.filter(id_vehiculo=d["vehiculo"])
    return render(
        request,
        "mantenimiento/consulta.html",
        {
            "form": form,
            "mantenimientos": lista,
            "pendientes": lista.filter(estado="PENDIENTE").count(),
            "costo_total": lista.filter(estado="FINALIZADO").aggregate(t=Sum("costo"))["t"] or 0,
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
    historial = vehiculo.historial.select_related("id_mantenimiento__id_empleado").order_by("-fecha", "-id_historial")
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
