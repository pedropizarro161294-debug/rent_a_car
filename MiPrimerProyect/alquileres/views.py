"""Proceso de alquiler: registrar, consultar, ver detalle, anular y comprobante;
y los pasos que siguen al contrato: pagos, entrega y recepción de vehículos."""
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db.models import Count, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.template.defaultfilters import floatformat
from django.utils import timezone

from miprimerapp.models import Cliente, ContratoAlquiler, Pago, Vehiculo
from miprimerapp.fechas import entre_fechas
from usuarios.seguridad import permiso_requerido

from . import servicios
from .forms import AlquilerForm, AnulacionForm, ConsultaAlquilerForm, EntregaForm, PagoForm, RecepcionForm


@permiso_requerido("alquileres.registrar")
def registrar(request):
    form = AlquilerForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        datos = form.cleaned_data
        try:
            contrato = servicios.registrar_alquiler(
                cliente=datos["id_cliente"],
                vehiculos=datos["vehiculos"],
                fecha_inicio=datos["fecha_inicio"],
                fecha_fin=datos["fecha_fin"],
                porcentaje_descuento=datos["porcentaje_descuento"],
                condiciones=datos["condiciones"],
                usuario=request.usuario,
            )
        except ValidationError as error:
            form.add_error(None, error)
        else:
            messages.success(request, f"Se registró el alquiler {contrato.numero_contrato} por un total de ${floatformat(contrato.monto_total, '2g')}.")
            return redirect("alquileres:detalle", pk=contrato.pk)
    # Tarifas para el cálculo en pantalla (el cálculo que vale es el del servidor).
    tarifas = {str(v.pk): str(v.id_categoria.tarifa) for v in form.fields["vehiculos"].queryset}
    return render(
        request,
        "alquileres/registrar.html",
        {
            "form": form,
            "tarifas": tarifas,
            "vehiculos_disponibles": form.fields["vehiculos"].queryset,
            "categorias_disponibles": sorted({v.id_categoria.nombre_categoria for v in form.fields["vehiculos"].queryset}),
            "tasa_iva": servicios.TASA_IVA,
        },
    )


@permiso_requerido("alquileres.consultar")
def consulta(request):
    form = ConsultaAlquilerForm(request.GET or None)
    contratos = servicios.anotar_saldo(
        ContratoAlquiler.objects.select_related("id_cliente", "id_empleado")
        .annotate(total_vehiculos=Count("detalles"))
        .order_by("-fecha_contrato")
    )
    if form.is_valid():
        d = form.cleaned_data
        if d["fecha_desde"]:
            contratos = contratos.filter(**entre_fechas("fecha_contrato", desde=d["fecha_desde"]))
        if d["fecha_hasta"]:
            contratos = contratos.filter(**entre_fechas("fecha_contrato", hasta=d["fecha_hasta"]))
        if d["estado"]:
            contratos = contratos.filter(estado=d["estado"])
        if d["cliente"]:
            contratos = contratos.filter(id_cliente=d["cliente"])
        if d["vehiculo"]:
            contratos = contratos.filter(detalles__id_vehiculo=d["vehiculo"]).distinct()
        if d["saldo"] == "CON_SALDO":
            contratos = contratos.filter(saldo_a_cobrar__gt=0)
        elif d["saldo"] == "SIN_SALDO":
            contratos = contratos.filter(saldo_a_cobrar__lte=0)
    elif form.is_bound:
        contratos = contratos.none()
    totales = contratos.exclude(estado="ANULADO").aggregate(total=Sum("monto_total"))
    con_saldo = [c for c in contratos if c.saldo_a_cobrar > 0]
    return render(
        request,
        "alquileres/consulta.html",
        {
            "form": form,
            "contratos": contratos,
            "total_facturado": totales["total"] or 0,
            "filtrado": bool(request.GET),
            "cantidad_con_saldo": len(con_saldo),
            "total_a_cobrar": sum((c.saldo_a_cobrar for c in con_saldo), 0),
        },
    )


def _contrato(pk):
    return get_object_or_404(
        ContratoAlquiler.objects.select_related("id_cliente", "id_empleado", "id_empleado_anulacion"),
        pk=pk,
    )


@permiso_requerido("alquileres.consultar")
def detalle(request, pk):
    contrato = _contrato(pk)
    renglones = servicios.vehiculos_del_contrato(contrato)
    return render(
        request,
        "alquileres/detalle.html",
        {
            "contrato": contrato,
            "detalles": contrato.detalles.select_related("id_vehiculo__id_categoria"),
            "renglones": renglones,
            "combustible": [r for r in renglones if r["combustible"]],
            "pagos": contrato.pagos.select_related("id_empleado"),
            "cargos": contrato.cargos.select_related("id_empleado"),
            "form_anulacion": AnulacionForm(),
        },
    )


@permiso_requerido("alquileres.anular")
def anular(request, pk):
    contrato = _contrato(pk)
    form = AnulacionForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            servicios.anular_alquiler(contrato, motivo=form.cleaned_data["motivo"], usuario=request.usuario)
        except ValidationError as error:
            messages.error(request, " ".join(error.messages))
        else:
            messages.success(request, f"Se anuló el alquiler {contrato.numero_contrato}. Los vehículos volvieron a estar disponibles.")
        return redirect("alquileres:detalle", pk=contrato.pk)
    if contrato.estado != "CONFIRMADO":
        messages.error(request, "Solo se puede anular un alquiler confirmado.")
        return redirect("alquileres:detalle", pk=contrato.pk)
    return render(request, "alquileres/anular.html", {"contrato": contrato, "form": form})


# ---------------------------------------------------------------- Pagos
@permiso_requerido("pagos.registrar")
def registrar_pago(request, pk):
    contrato = _contrato(pk)
    saldo = contrato.saldo()
    if contrato.estado == "ANULADO" or saldo <= 0:
        messages.error(request, "Este alquiler no tiene saldo pendiente.")
        return redirect("alquileres:detalle", pk=contrato.pk)
    form = PagoForm(request.POST or None, initial={"importe": saldo, "concepto": servicios.concepto_sugerido(contrato)})
    if contrato.estado != "CONFIRMADO":
        # Cargos de la devolución: se cobra el saldo completo, sin pagos en partes.
        form.fields["importe"].widget.attrs["readonly"] = True
        form.fields["importe"].help_text = "Se cobra el saldo completo: no se aceptan pagos en partes."
    if request.method == "POST" and form.is_valid():
        d = form.cleaned_data
        try:
            pago = servicios.registrar_pago(
                contrato,
                importe=d["importe"],
                medio_pago=d["medio_pago"],
                datos_tarjeta=d["datos_tarjeta"],
                comprobante_bancario=d["comprobante_bancario"],
                usuario=request.usuario,
                concepto=d["concepto"],
            )
        except ValidationError as error:
            form.add_error(None, error)
        else:
            messages.success(
                request,
                f"Se registró el pago de ${floatformat(pago.importe, '2g')} ({pago.concepto}). Saldo pendiente: ${floatformat(contrato.saldo(), '2g')}.",
            )
            contrato.refresh_from_db()
            if contrato.estado == "FINALIZADO":
                messages.success(request, "El cliente no debe nada y ya devolvió todo: el alquiler quedó finalizado.")
            return redirect("alquileres:detalle", pk=contrato.pk)
    return render(
        request,
        "alquileres/pago.html",
        {"contrato": contrato, "form": form, "saldo": saldo, "cargos": contrato.cargos.select_related("id_vehiculo")},
    )


@permiso_requerido("pagos.anular")
def anular_pago(request, pk):
    pago = get_object_or_404(Pago.objects.select_related("id_contrato__id_cliente"), pk=pk)
    contrato = pago.id_contrato
    if pago.estado != "REGISTRADO":
        messages.error(request, "El pago ya está anulado.")
        return redirect("alquileres:detalle", pk=contrato.pk)
    form = AnulacionForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        try:
            servicios.anular_pago(pago, motivo=form.cleaned_data["motivo"], usuario=request.usuario)
        except ValidationError as error:
            messages.error(request, " ".join(error.messages))
        else:
            messages.success(request, f"Se anuló el pago de ${floatformat(pago.importe, '2g')}.")
        return redirect("alquileres:detalle", pk=contrato.pk)
    return render(request, "alquileres/anular_pago.html", {"pago": pago, "contrato": contrato, "form": form})


# ---------------------------------------------------------------- Entrega y recepción
def _vehiculo_del_contrato(contrato, vehiculo_pk):
    return get_object_or_404(Vehiculo.objects.select_related("id_categoria"), pk=vehiculo_pk, detalles_contrato__id_contrato=contrato)


@permiso_requerido("alquileres.entregar")
def entregar(request, pk, vehiculo_pk):
    contrato = _contrato(pk)
    vehiculo = _vehiculo_del_contrato(contrato, vehiculo_pk)
    ultimo_km = servicios.ultimo_kilometraje(vehiculo)
    form = EntregaForm(request.POST or None, initial={"kilometraje": ultimo_km})
    if request.method == "POST" and form.is_valid():
        try:
            servicios.registrar_entrega(contrato, vehiculo, usuario=request.usuario, **form.cleaned_data)
        except ValidationError as error:
            form.add_error(None, error)
        else:
            messages.success(request, f"Se registró la entrega de {vehiculo.patente} al cliente.")
            return redirect("alquileres:detalle", pk=contrato.pk)
    return render(
        request,
        "alquileres/entrega.html",
        {"contrato": contrato, "vehiculo": vehiculo, "form": form, "ultimo_km": ultimo_km, "saldo": contrato.saldo()},
    )


@permiso_requerido("alquileres.finalizar")
def recibir(request, pk, vehiculo_pk):
    contrato = _contrato(pk)
    vehiculo = _vehiculo_del_contrato(contrato, vehiculo_pk)
    entrega = contrato.entregas.filter(id_vehiculo=vehiculo).first()
    if entrega is None:
        messages.error(request, f"El vehículo {vehiculo.patente} todavía no fue entregado.")
        return redirect("alquileres:detalle", pk=contrato.pk)
    detalle = contrato.detalles.get(id_vehiculo=vehiculo)
    dias_demora = max((timezone.localdate() - contrato.fecha_fin).days, 0)
    form = RecepcionForm(request.POST or None, initial={"kilometraje": entrega.kilometraje, "nivel_combustible": entrega.nivel_combustible})
    if request.method == "POST" and form.is_valid():
        try:
            recepcion = servicios.registrar_recepcion(contrato, vehiculo, usuario=request.usuario, **form.cleaned_data)
        except ValidationError as error:
            form.add_error(None, error)
        else:
            texto = f"Se registró la devolución de {vehiculo.patente}."
            if recepcion.importe_recargo:
                detalle = ", ".join(f"{c.concepto} ${floatformat(c.importe, '2g')}" for c in recepcion.cargos.all())
                texto += f" Cargos: {detalle} (queda como saldo a cobrar)."
            if form.cleaned_data["requiere_mantenimiento"]:
                texto += " El vehículo quedó en mantenimiento."
            contrato.refresh_from_db()
            if contrato.estado == "FINALIZADO":
                texto += " Se recibieron todos los vehículos: el alquiler quedó finalizado."
            elif contrato.todos_recibidos():
                texto += " Se recibieron todos los vehículos, pero el cliente tiene saldo: el alquiler se finaliza cuando lo pague."
            messages.success(request, texto)
            return redirect("alquileres:detalle", pk=contrato.pk)
    return render(
        request,
        "alquileres/recepcion.html",
        {
            "contrato": contrato,
            "vehiculo": vehiculo,
            "entrega": entrega,
            "form": form,
            "dias_demora": dias_demora,
            "recargo_demora": servicios.calcular_recargo_demora(detalle.tarifa_diaria, dias_demora),
            "precio_litro": servicios.precio_litro_combustible(),
            "niveles_js": {k: float(v) for k, v in servicios.FRACCION_COMBUSTIBLE.items()},
        },
    )


@permiso_requerido("alquileres.comprobante")
def comprobante(request, pk):
    contrato = _contrato(pk)
    return render(
        request,
        "alquileres/comprobante.html",
        {
            "contrato": contrato,
            "detalles": contrato.detalles.select_related("id_vehiculo__id_categoria"),
            "cargos": contrato.cargos.select_related("id_vehiculo"),
            "combustible": [r for r in servicios.vehiculos_del_contrato(contrato) if r["combustible"]],
            "pagos": contrato.pagos.filter(estado="REGISTRADO"),
            "tasa_iva": servicios.TASA_IVA,
        },
    )


@permiso_requerido("alquileres.consultar")
def cliente_reservas(request, pk):
    """Historial de un cliente: todos sus alquileres (y reservas, si tiene) en una sola pantalla."""
    cliente = get_object_or_404(Cliente.objects.prefetch_related("telefonos"), pk=pk)
    contratos = servicios.anotar_saldo(
        cliente.contratos.select_related("id_empleado")
        .annotate(total_vehiculos=Count("detalles"))
        .order_by("-fecha_contrato")
    )
    estado = request.GET.get("estado", "")
    if estado in dict(ContratoAlquiler.ESTADO_CONTRATO):
        contratos = contratos.filter(estado=estado)
    else:
        estado = ""
    reservas = cliente.reservas.select_related("id_categoria").order_by("-fecha_reserva")
    totales = cliente.contratos.exclude(estado="ANULADO").aggregate(total=Sum("monto_total"), cantidad=Count("pk"))
    return render(
        request,
        "alquileres/cliente_reservas.html",
        {
            "cliente": cliente,
            "contratos": contratos,
            "reservas": reservas,
            "estado": estado,
            "estados": ContratoAlquiler.ESTADO_CONTRATO,
            "total_gastado": totales["total"] or 0,
            "cantidad_validos": totales["cantidad"],
            "total_a_cobrar": sum((c.saldo_a_cobrar for c in servicios.anotar_saldo(cliente.contratos.all()) if c.saldo_a_cobrar > 0), 0),
        },
    )
