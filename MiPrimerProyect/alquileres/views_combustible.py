"""Panel de combustible: cargos por combustible faltante en las devoluciones y precio por
litro que cobra la empresa (no el del surtidor)."""
from decimal import Decimal

from django.contrib import messages
from django.db.models import Count, Q, Sum
from django.shortcuts import redirect, render
from django.views.decorators.http import require_POST

from auditoria.servicios import instantanea, registrar
from miprimerapp.fechas import entre_fechas
from miprimerapp.models import CargoContrato
from notificaciones.models import Configuracion
from usuarios.seguridad import permiso_requerido

from . import servicios
from .forms import FiltroCargosForm, PrecioLitroForm

EJEMPLOS = ["3/4", "1/2", "1/4", "RESERVA"]


def filtrar_cargos(tipo, form):
    """Cargos de un tipo con los filtros del panel (fechas, vehículo, cliente)."""
    cargos = (
        CargoContrato.objects.filter(tipo_cargo=tipo)
        .exclude(id_contrato__estado="ANULADO")
        .select_related("id_contrato__id_cliente", "id_vehiculo", "id_empleado", "id_recepcion", "id_mantenimiento")
        .prefetch_related("id_contrato__entregas")
        .order_by("-fecha_cargo", "-id_cargo")
    )
    if form.is_valid():
        d = form.cleaned_data
        if d["fecha_desde"] or d["fecha_hasta"]:
            cargos = cargos.filter(**entre_fechas("fecha_cargo", d["fecha_desde"], d["fecha_hasta"]))
        if d["vehiculo"]:
            cargos = cargos.filter(id_vehiculo=d["vehiculo"])
        if d["cliente"]:
            q = d["cliente"].strip()
            cargos = cargos.filter(Q(id_contrato__id_cliente__apellido__icontains=q) | Q(id_contrato__id_cliente__dni__icontains=q))
    return cargos


@permiso_requerido("alquileres.consultar")
def panel(request):
    form = FiltroCargosForm(request.GET or None)
    cargos = filtrar_cargos("COMBUSTIBLE", form)
    totales = cargos.aggregate(cargos=Count("pk"), litros=Sum("cantidad"), importe=Sum("importe"))
    por_vehiculo = (
        cargos.values("id_vehiculo", "id_vehiculo__patente", "id_vehiculo__marca", "id_vehiculo__modelo")
        .annotate(cargos=Count("pk"), litros=Sum("cantidad"), importe=Sum("importe"))
        .order_by("-importe")[:10]
    )
    precio = servicios.precio_litro_combustible()
    puede_configurar = request.usuario.tiene_permiso("notificaciones.configurar")
    ejemplos = [
        (nivel, *servicios.calcular_cargo_combustible(50, "LLENO", nivel, precio)) for nivel in EJEMPLOS
    ]
    return render(request, "alquileres/combustible.html", {
        "form": form,
        "cargos": cargos,
        "totales": totales,
        "por_vehiculo": por_vehiculo,
        "precio": precio,
        "ejemplos": ejemplos,
        "puede_configurar": puede_configurar,
        "form_precio": PrecioLitroForm(initial={"precio": precio}) if puede_configurar else None,
        "filtrado": bool(request.GET),
    })


@require_POST
@permiso_requerido("notificaciones.configurar")
def cambiar_precio(request):
    form = PrecioLitroForm(request.POST)
    if not form.is_valid():
        messages.error(request, "Ingresá un precio por litro válido (mayor a cero).")
        return redirect("alquileres:combustible")
    fila, _ = Configuracion.objects.get_or_create(
        clave=servicios.CLAVE_PRECIO_LITRO,
        defaults={
            "valor": str(servicios.PRECIO_LITRO_POR_DEFECTO), "tipo_valor": "DECIMAL",
            "descripcion": "Devolución - Precio por litro de combustible faltante que cobra la empresa (IVA incluido)",
        },
    )
    antes = instantanea(fila)
    fila.valor = str(form.cleaned_data["precio"].quantize(Decimal("0.01")))
    fila.save(update_fields=["valor", "fecha_modificacion"])
    registrar(request.usuario, fila, antes, "MODIFICACION", "Cambio del precio por litro de combustible")
    messages.success(
        request,
        f"Nuevo precio por litro: ${servicios.pesos(fila.valor)}. Se aplica a las próximas devoluciones; los cargos ya registrados no cambian.",
    )
    return redirect("alquileres:combustible")
