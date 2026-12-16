"""Proceso de mantenimiento de vehículos.

    1. Registrar el mantenimiento (preventivo, o correctivo desde una devolución con fallas)
       -> el vehículo queda EN_MANTENIMIENTO y no se puede alquilar.
    2. Finalizarlo con el trabajo realizado, su costo y el motivo del pago
       ("Pago por luz de giro quemada") -> pasa al historial del vehículo y, si no tiene
       otro pendiente, vuelve a DISPONIBLE. Si la falla viene de una devolución, el costo se
       puede cobrar al cliente: queda como cargo del contrato con ese mismo concepto.
"""
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from alquileres.servicios import actualizar_finalizacion, cambiar_estado_operativo, pesos, redondear
from auditoria.servicios import instantanea, registrar
from miprimerapp.models import CargoContrato, HistorialMantenimiento, Mantenimiento, Vehiculo
from notificaciones.reglas import regla_vehiculo_a_mantenimiento


def registrar_mantenimiento(vehiculo, *, tipo, fecha, reporte_falla, plan, usuario, recepcion=None):
    with transaction.atomic():
        vehiculo = Vehiculo.objects.select_for_update().get(pk=vehiculo.pk)
        if vehiculo.estado != "ACTIVO":
            raise ValidationError(f"El vehículo {vehiculo.patente} está dado de baja.")
        # Un vehículo alquilado solo entra a mantenimiento cuando se lo recibe (devolución).
        if vehiculo.estado_operativo == "ALQUILADO" and recepcion is None:
            raise ValidationError(f"El vehículo {vehiculo.patente} está alquilado: el mantenimiento se registra al recibirlo.")
        if tipo == "CORRECTIVO" and not (reporte_falla or "").strip():
            raise ValidationError("Para un mantenimiento correctivo describí la falla.")
        mantenimiento = Mantenimiento.objects.create(
            id_vehiculo=vehiculo,
            id_empleado=usuario,
            id_recepcion=recepcion,
            tipo_mantenimiento=tipo,
            fecha_mantenimiento=fecha,
            reporte_falla=(reporte_falla or "").strip() or None,
            plan_mantenimiento=(plan or "").strip() or None,
            estado="PENDIENTE",
        )
        if vehiculo.estado_operativo != "EN_MANTENIMIENTO":
            origen = f"devolución del contrato {recepcion.id_contrato.numero_contrato}" if recepcion else "orden de mantenimiento"
            cambiar_estado_operativo(
                vehiculo, "EN_MANTENIMIENTO", usuario, f"Mantenimiento {mantenimiento.pk} ({origen})"
            )
        # Aviso en tiempo real al Administrador y al perfil Mantenimiento.
        transaction.on_commit(lambda: regla_vehiculo_a_mantenimiento(mantenimiento))
    return mantenimiento


def concepto_por_defecto(mantenimiento, descripcion=""):
    """"Pago por <falla o trabajo>", p. ej. "Pago por luz de giro izquierda quemada"."""
    texto = (mantenimiento.reporte_falla or descripcion or mantenimiento.plan_mantenimiento or "mantenimiento").strip()
    texto = texto.splitlines()[0].rstrip(".")
    return f"Pago por {texto[:1].lower()}{texto[1:]}"[:255]


def finalizar_mantenimiento(mantenimiento, *, descripcion, costo, usuario, concepto_pago="", cobrar_al_cliente=False):
    with transaction.atomic():
        mantenimiento = (
            Mantenimiento.objects.select_for_update()
            .select_related("id_vehiculo", "id_recepcion__id_contrato")
            .get(pk=mantenimiento.pk)
        )
        if mantenimiento.estado != "PENDIENTE":
            raise ValidationError("El mantenimiento ya está finalizado.")
        descripcion = (descripcion or "").strip()
        if len(descripcion) < 5:
            raise ValidationError("Describí el trabajo realizado (al menos 5 caracteres).")
        costo = redondear(costo or 0)
        if costo < 0:
            raise ValidationError("El costo no puede ser negativo.")
        concepto_pago = (concepto_pago or "").strip()
        if costo > 0 and not concepto_pago:
            concepto_pago = concepto_por_defecto(mantenimiento, descripcion)
        contrato = mantenimiento.id_recepcion.id_contrato if mantenimiento.id_recepcion_id else None
        if cobrar_al_cliente:
            if contrato is None:
                raise ValidationError("Solo se cobra al cliente un mantenimiento que viene de una devolución con fallas.")
            if costo <= 0:
                raise ValidationError("Para cobrarle al cliente indicá el costo del mantenimiento.")
            if mantenimiento.cargos.exists():
                raise ValidationError("La reparación ya se le cobró al cliente en la devolución.")
        antes = instantanea(mantenimiento)
        mantenimiento.descripcion = descripcion
        mantenimiento.costo = costo
        mantenimiento.concepto_pago = concepto_pago[:255] or None
        mantenimiento.estado = "FINALIZADO"
        mantenimiento.fecha_finalizacion = timezone.now()
        mantenimiento.save(update_fields=["descripcion", "costo", "concepto_pago", "estado", "fecha_finalizacion"])
        registrar(usuario, mantenimiento, antes, "FINALIZACION", f"Finalización del mantenimiento {mantenimiento.pk} de {mantenimiento.id_vehiculo.patente}")

        detalle = f"{mantenimiento.get_tipo_mantenimiento_display()}: {descripcion}"
        if costo > 0:
            detalle += f" - {concepto_pago}: ${pesos(costo)}"
        if cobrar_al_cliente:
            detalle += f" (cobrado al cliente en el contrato {contrato.numero_contrato})"
            CargoContrato.objects.create(
                id_contrato=contrato,
                id_vehiculo=mantenimiento.id_vehiculo,
                id_recepcion=mantenimiento.id_recepcion,
                id_mantenimiento=mantenimiento,
                id_empleado=usuario,
                tipo_cargo="MANTENIMIENTO",
                concepto=concepto_pago[:255],
                cantidad=1,
                precio_unitario=costo,
                importe=costo,
            )
            # Si el alquiler ya estaba finalizado, vuelve a "en curso" hasta que el cliente pague.
            actualizar_finalizacion(contrato, usuario)
        HistorialMantenimiento.objects.create(
            id_vehiculo=mantenimiento.id_vehiculo,
            id_mantenimiento=mantenimiento,
            fecha=timezone.localdate(),
            detalle=detalle,
        )

        vehiculo = Vehiculo.objects.select_for_update().get(pk=mantenimiento.id_vehiculo_id)
        otros_pendientes = vehiculo.mantenimientos.filter(estado="PENDIENTE").exists()
        if not otros_pendientes and vehiculo.estado_operativo == "EN_MANTENIMIENTO":
            cambiar_estado_operativo(vehiculo, "DISPONIBLE", usuario, f"Fin del mantenimiento {mantenimiento.pk}")
    return mantenimiento


def tiene_mantenimiento_pendiente(vehiculo):
    return vehiculo.pk is not None and vehiculo.mantenimientos.filter(estado="PENDIENTE").exists()
