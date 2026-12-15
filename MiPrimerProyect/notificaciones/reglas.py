"""Reglas de negocio que disparan notificaciones (Parcial N.º 2, módulo M3).

Cada regla lee sus umbrales de la tabla `configuracion` (nada está escrito en el código)
y, si la condición se cumple, crea una notificación para cada perfil destino.

Cuándo se evalúan:
  * Tiempo real: PAGO_INUSUAL se evalúa al registrar cada pago y
    VEHICULO_A_MANTENIMIENTO cuando un vehículo entra al taller.
  * Job diario: ALQUILER_VENCIDO, SALDO_PENDIENTE y MANTENIMIENTO_DEMORADO dependen del
    paso del tiempo. Se evalúan con `python manage.py evaluar_alertas` (Programador de
    tareas de Windows / cron) y, por si el job no corre, automáticamente con el primer
    pedido de cada día de un usuario logueado.

Para que una notificación no se dispare dos veces, la tabla tiene una clave única
(tipo, referencia, destino_perfil): la misma situación (p. ej. el contrato 12 vencido)
se notifica una sola vez a cada perfil, aunque la regla se evalúe muchas veces.
"""
import statistics
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.core.mail import send_mail
from django.db import IntegrityError, transaction
from django.template.defaultfilters import floatformat
from django.urls import reverse
from django.utils import timezone

from miprimerapp.models import ContratoAlquiler, Empleado, Mantenimiento, Pago
from usuarios.models import Perfil

from .models import Configuracion, Notificacion

CLAVE_ULTIMA_EVALUACION = "job.ultima_evaluacion"


def _pesos(valor):
    return floatformat(valor, "2g")


def _perfiles(regla):
    nombres = [n.strip() for n in (Configuracion.obtener(f"{regla}.perfiles", "") or "").split(",") if n.strip()]
    return list(Perfil.objects.filter(nombre_perfil__in=nombres))


def _activa(regla):
    return Configuracion.obtener(f"{regla}.activa", True)


def _destinatarios_correo(perfiles):
    """Direcciones de la configuración; si no hay, los correos de los empleados activos de esos perfiles."""
    configurados = Configuracion.obtener("correo.destinatarios", "") or ""
    direcciones = [d.strip() for d in configurados.replace(";", ",").split(",") if d.strip()]
    if direcciones:
        return direcciones
    return list(
        Empleado.objects.filter(id_perfil__in=perfiles, activo="SI", correo__isnull=False)
        .exclude(correo="")
        .values_list("correo", flat=True)
    )


def notificar(tipo, referencia, mensaje, *, regla, enlace=None):
    """Crea la notificación para cada perfil destino de la regla. Devuelve las creadas
    (las que ya existían no se repiten). Si la regla tiene enviar_correo = SI, manda un
    correo por evento nuevo."""
    perfiles = _perfiles(regla)
    creadas = []
    for perfil in perfiles:
        if Notificacion.objects.filter(tipo=tipo, referencia=referencia, destino_perfil=perfil).exists():
            continue
        try:
            with transaction.atomic():
                creadas.append(
                    Notificacion.objects.create(
                        tipo=tipo, referencia=referencia, mensaje=mensaje[:255], destino_perfil=perfil, enlace=enlace
                    )
                )
        except IntegrityError:
            # Otro proceso la creó al mismo tiempo: la clave única evita el duplicado.
            continue
    if creadas and Configuracion.obtener(f"{regla}.enviar_correo", False):
        destinatarios = _destinatarios_correo(perfiles)
        if destinatarios:
            asunto = f"[Rent a Car] {dict(Notificacion.TIPO)[tipo]}"
            sitio = getattr(settings, "SITIO_URL", "").rstrip("/")
            cuerpo = f"{mensaje}\n\nIngresá al sistema para ver el detalle: {sitio}{enlace or '/notificaciones/'}\n\n-- Aviso automático de Rent a Car"
            try:
                send_mail(asunto, cuerpo, getattr(settings, "DEFAULT_FROM_EMAIL", None), destinatarios)
            except Exception:  # noqa: BLE001 - si el correo falla, la notificación igual queda en la bandeja
                pass
            else:
                Notificacion.objects.filter(pk__in=[n.pk for n in creadas]).update(enviada_correo=True)
    return creadas


# ---------------------------------------------------------------- Reglas por job diario
def regla_alquiler_vencido(hoy):
    """Alquiler en curso cuya fecha de devolución ya pasó (más la tolerancia) y todavía
    tiene vehículos sin recibir."""
    regla = "alquiler_vencido"
    if not _activa(regla):
        return []
    tolerancia = Configuracion.obtener(f"{regla}.dias_tolerancia", 0)
    limite = hoy - timedelta(days=tolerancia)
    creadas = []
    for contrato in ContratoAlquiler.objects.filter(estado="EN_CURSO", fecha_fin__lt=limite).select_related("id_cliente"):
        if contrato.todos_recibidos():
            continue  # ya devolvió todo; solo le falta pagar
        demora = (hoy - contrato.fecha_fin).days
        cliente = contrato.id_cliente
        mensaje = (
            f"El alquiler {contrato.numero_contrato} de {cliente.apellido}, {cliente.nombre} debía devolverse el "
            f"{contrato.fecha_fin:%d/%m/%Y} y lleva {demora} día{'s' if demora != 1 else ''} de demora."
        )
        creadas += notificar(
            "ALQUILER_VENCIDO", f"contrato:{contrato.pk}", mensaje, regla=regla,
            enlace=reverse("alquileres:detalle", args=[contrato.pk]),
        )
    return creadas


def regla_saldo_pendiente(hoy):
    """Alquiler confirmado con saldo impago cuando faltan N días o menos para el retiro
    (la entrega del vehículo exige el saldo en cero)."""
    regla = "saldo_pendiente"
    if not _activa(regla):
        return []
    dias = Configuracion.obtener(f"{regla}.dias_antes_retiro", 2)
    minimo = Configuracion.obtener(f"{regla}.monto_minimo", Decimal("0"))
    creadas = []
    for contrato in ContratoAlquiler.objects.filter(estado="CONFIRMADO", fecha_inicio__lte=hoy + timedelta(days=dias)).select_related("id_cliente"):
        saldo = contrato.saldo()
        if saldo <= minimo:
            continue
        faltan = (contrato.fecha_inicio - hoy).days
        cuando = "hoy" if faltan == 0 else (f"en {faltan} día{'s' if faltan != 1 else ''}" if faltan > 0 else f"hace {-faltan} día{'s' if faltan != -1 else ''}")
        cliente = contrato.id_cliente
        mensaje = (
            f"El alquiler {contrato.numero_contrato} de {cliente.apellido}, {cliente.nombre} tiene un saldo de "
            f"${_pesos(saldo)} y el retiro es {cuando} ({contrato.fecha_inicio:%d/%m/%Y})."
        )
        creadas += notificar(
            "SALDO_PENDIENTE", f"contrato:{contrato.pk}", mensaje, regla=regla,
            enlace=reverse("alquileres:detalle", args=[contrato.pk]),
        )
    return creadas


def regla_mantenimiento_demorado(hoy):
    """Vehículo que sigue en mantenimiento (orden pendiente) hace más de N días."""
    regla = "mantenimiento_demorado"
    if not _activa(regla):
        return []
    dias = Configuracion.obtener(f"{regla}.dias", 5)
    creadas = []
    pendientes = Mantenimiento.objects.filter(estado="PENDIENTE", fecha_mantenimiento__lt=hoy - timedelta(days=dias))
    for mant in pendientes.select_related("id_vehiculo"):
        transcurridos = (hoy - mant.fecha_mantenimiento).days
        mensaje = (
            f"El vehículo {mant.id_vehiculo.patente} ({mant.id_vehiculo.marca} {mant.id_vehiculo.modelo}) está en "
            f"mantenimiento {mant.get_tipo_mantenimiento_display().lower()} hace {transcurridos} días "
            f"(desde el {mant.fecha_mantenimiento:%d/%m/%Y}); el límite es {dias}."
        )
        creadas += notificar(
            "MANTENIMIENTO_DEMORADO", f"mantenimiento:{mant.pk}", mensaje, regla=regla,
            enlace=reverse("mantenimiento:detalle", args=[mant.pk]),
        )
    return creadas


REGLAS_DIARIAS = [regla_alquiler_vencido, regla_saldo_pendiente, regla_mantenimiento_demorado]


def evaluar_reglas_diarias(hoy=None):
    """Evalúa las reglas que dependen de la fecha. Devuelve {tipo: cantidad creada}."""
    hoy = hoy or timezone.localdate()
    resumen = {}
    for regla in REGLAS_DIARIAS:
        for n in regla(hoy):
            resumen[n.tipo] = resumen.get(n.tipo, 0) + 1
    Configuracion.objects.update_or_create(
        clave=CLAVE_ULTIMA_EVALUACION,
        defaults={"valor": hoy.isoformat(), "tipo_valor": "TEXTO", "descripcion": "Última evaluación de las reglas diarias (la escribe el sistema)"},
    )
    return resumen


def evaluar_si_corresponde():
    """Garantiza al menos una evaluación diaria aunque no esté programado el job."""
    hoy = timezone.localdate().isoformat()
    if Configuracion.obtener(CLAVE_ULTIMA_EVALUACION, "") != hoy:
        evaluar_reglas_diarias()


# ---------------------------------------------------------------- Regla en tiempo real
def regla_pago_inusual(pago):
    """Pago cuyo importe supera la media + k desvíos estándar de los pagos anteriores."""
    regla = "pago_inusual"
    if not _activa(regla) or pago.estado != "REGISTRADO":
        return []
    k = Configuracion.obtener(f"{regla}.desvios", Decimal("3"))
    minimo = Configuracion.obtener(f"{regla}.minimo_pagos", 10)
    anteriores = [
        float(i) for i in Pago.objects.filter(estado="REGISTRADO").exclude(pk=pago.pk).values_list("importe", flat=True)
    ]
    if len(anteriores) < max(minimo, 2):
        return []  # con pocos pagos la media y el desvío no son representativos
    media = statistics.fmean(anteriores)
    desvio = statistics.pstdev(anteriores)
    umbral = media + float(k) * desvio
    if float(pago.importe) <= umbral:
        return []
    contrato = pago.id_contrato
    mensaje = (
        f"Se registró un pago de ${_pesos(pago.importe)} en el alquiler {contrato.numero_contrato}: supera el "
        f"umbral de ${_pesos(umbral)} (media ${_pesos(media)} + {floatformat(k, -2)} desvíos de ${_pesos(desvio)})."
    )
    return notificar(
        "PAGO_INUSUAL", f"pago:{pago.pk}", mensaje, regla=regla,
        enlace=reverse("alquileres:detalle", args=[contrato.pk]),
    )


def regla_vehiculo_a_mantenimiento(mantenimiento):
    """Un vehículo entró a mantenimiento (orden nueva o devolución con fallas):
    se avisa al Administrador y al perfil Mantenimiento."""
    regla = "vehiculo_a_mantenimiento"
    if not _activa(regla):
        return []
    vehiculo = mantenimiento.id_vehiculo
    motivo = mantenimiento.reporte_falla or mantenimiento.plan_mantenimiento or ""
    origen = ""
    if mantenimiento.id_recepcion_id:
        origen = f" al devolverse el alquiler {mantenimiento.id_recepcion.id_contrato.numero_contrato}"
    mensaje = (
        f"El vehículo {vehiculo.patente} ({vehiculo.marca} {vehiculo.modelo}) entró a mantenimiento "
        f"{mantenimiento.get_tipo_mantenimiento_display().lower()}{origen}."
        + (f" Motivo: {motivo}" if motivo else "")
    )
    return notificar(
        "VEHICULO_A_MANTENIMIENTO", f"mantenimiento:{mantenimiento.pk}", mensaje, regla=regla,
        enlace=reverse("mantenimiento:detalle", args=[mantenimiento.pk]),
    )
