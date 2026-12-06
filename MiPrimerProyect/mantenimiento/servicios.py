"""Proceso de mantenimiento de vehículos.

    1. Registrar el mantenimiento (preventivo, o correctivo desde una devolución con fallas)
       -> el vehículo queda EN_MANTENIMIENTO y no se puede alquilar.
    2. Finalizarlo con el trabajo realizado y su costo
       -> pasa al historial del vehículo y, si no tiene otro pendiente, vuelve a DISPONIBLE.
"""
from django.core.exceptions import ValidationError
from django.db import transaction
from django.utils import timezone

from alquileres.servicios import cambiar_estado_operativo, pesos, redondear
from auditoria.servicios import instantanea, registrar
from miprimerapp.models import HistorialMantenimiento, Mantenimiento, Vehiculo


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
    return mantenimiento


def finalizar_mantenimiento(mantenimiento, *, descripcion, costo, usuario):
    with transaction.atomic():
        mantenimiento = Mantenimiento.objects.select_for_update().select_related("id_vehiculo").get(pk=mantenimiento.pk)
        if mantenimiento.estado != "PENDIENTE":
            raise ValidationError("El mantenimiento ya está finalizado.")
        descripcion = (descripcion or "").strip()
        if len(descripcion) < 5:
            raise ValidationError("Describí el trabajo realizado (al menos 5 caracteres).")
        costo = redondear(costo or 0)
        if costo < 0:
            raise ValidationError("El costo no puede ser negativo.")
        antes = instantanea(mantenimiento)
        mantenimiento.descripcion = descripcion
        mantenimiento.costo = costo
        mantenimiento.estado = "FINALIZADO"
        mantenimiento.fecha_finalizacion = timezone.now()
        mantenimiento.save(update_fields=["descripcion", "costo", "estado", "fecha_finalizacion"])
        registrar(usuario, mantenimiento, antes, "FINALIZACION", f"Finalización del mantenimiento {mantenimiento.pk} de {mantenimiento.id_vehiculo.patente}")

        HistorialMantenimiento.objects.create(
            id_vehiculo=mantenimiento.id_vehiculo,
            id_mantenimiento=mantenimiento,
            fecha=timezone.localdate(),
            detalle=f"{mantenimiento.get_tipo_mantenimiento_display()}: {descripcion} (costo ${pesos(costo)})",
        )

        vehiculo = Vehiculo.objects.select_for_update().get(pk=mantenimiento.id_vehiculo_id)
        otros_pendientes = vehiculo.mantenimientos.filter(estado="PENDIENTE").exists()
        if not otros_pendientes and vehiculo.estado_operativo == "EN_MANTENIMIENTO":
            cambiar_estado_operativo(vehiculo, "DISPONIBLE", usuario, f"Fin del mantenimiento {mantenimiento.pk}")
    return mantenimiento


def tiene_mantenimiento_pendiente(vehiculo):
    return vehiculo.pk is not None and vehiculo.mantenimientos.filter(estado="PENDIENTE").exists()
