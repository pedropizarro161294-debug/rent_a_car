"""Registro en log_auditoria.

Uso típico en una vista o servicio:

    antes = instantanea(objeto)          # ANTES de modificarlo (y antes de form.is_valid())
    ... se modifica y se guarda ...
    registrar(usuario, objeto, antes, "MODIFICACION")

Se guardan solo los campos que cambiaron. Las claves nunca se guardan: si
cambiaron se anota "(modificada)".
"""
import json
from datetime import date, datetime
from decimal import Decimal

from django.db import models
from django.utils import timezone

from .models import LogAuditoria

CAMPOS_SECRETOS = {"clave"}
OCULTO = "(modificada)"


def _texto(valor):
    if valor is None:
        return None
    if isinstance(valor, datetime):
        if timezone.is_aware(valor):
            valor = timezone.localtime(valor)
        return valor.strftime("%d/%m/%Y %H:%M:%S")
    if isinstance(valor, date):
        return valor.strftime("%d/%m/%Y")
    if isinstance(valor, Decimal):
        return f"{valor:.2f}"
    if isinstance(valor, bool):
        return "Sí" if valor else "No"
    return str(valor)


def instantanea(objeto, **extra):
    """Foto de los campos del objeto (columna -> valor como texto).
    `extra` permite sumar datos de tablas hijas (ej.: telefono del cliente)."""
    datos = {}
    for campo in objeto._meta.concrete_fields:
        if isinstance(campo, models.AutoField) or campo.primary_key:
            continue
        valor = getattr(objeto, campo.attname)
        if campo.is_relation and valor is not None:
            # Para las claves foráneas se guarda el ID y a quién corresponde: "3 - Pizarro, Pedro".
            valor = f"{valor} - {getattr(objeto, campo.name)}"
        datos[campo.column] = _texto(valor)
    for nombre, valor in extra.items():
        datos[nombre.upper()] = _texto(valor)
    return datos


def registrar_valores(usuario, *, tabla, id_registro, accion, antes, ahora, descripcion=""):
    """Graba un registro solo con los campos que cambiaron. Devuelve el log o None si no cambió nada."""
    cambiados = [c for c in dict.fromkeys([*antes, *ahora]) if antes.get(c) != ahora.get(c)]
    if not cambiados:
        return None
    anteriores, actuales = {}, {}
    for campo in cambiados:
        secreto = campo.lower() in CAMPOS_SECRETOS
        anteriores[campo] = OCULTO if secreto and antes.get(campo) else antes.get(campo)
        actuales[campo] = OCULTO if secreto and ahora.get(campo) else ahora.get(campo)
    return LogAuditoria.objects.create(
        id_empleado=usuario,
        tabla=tabla,
        id_registro=str(id_registro),
        accion=accion,
        descripcion=(descripcion or "")[:255] or None,
        valores_anteriores=json.dumps(anteriores, ensure_ascii=False),
        valores_actuales=json.dumps(actuales, ensure_ascii=False),
    )


def registrar(usuario, objeto, antes, accion="MODIFICACION", descripcion="", **extra):
    """Compara la foto `antes` con el estado actual del objeto y graba el cambio."""
    return registrar_valores(
        usuario,
        tabla=objeto._meta.db_table,
        id_registro=objeto.pk,
        accion=accion,
        antes=antes,
        ahora=instantanea(objeto, **extra),
        descripcion=descripcion,
    )
