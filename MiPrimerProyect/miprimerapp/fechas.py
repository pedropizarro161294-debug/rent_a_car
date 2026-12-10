"""Filtros por fecha sobre campos DateTimeField.

Con USE_TZ = True, los lookups `__date` hacen que Django use CONVERT_TZ() en MySQL.
Si el servidor MySQL no tiene cargadas las tablas de zonas horarias (algo muy común
en Windows), CONVERT_TZ devuelve NULL y el filtro no encuentra ninguna fila.
Por eso convertimos las fechas a un rango de datetimes con zona horaria y
comparamos con >= y <, que funciona igual en cualquier motor.
"""
from datetime import datetime, time, timedelta

from django.utils import timezone


def inicio_dia(fecha):
    """Medianoche (hora local) del día `fecha`, como datetime con zona."""
    return timezone.make_aware(datetime.combine(fecha, time.min))


def entre_fechas(campo, desde=None, hasta=None):
    """Kwargs para .filter(): `campo` entre los días desde y hasta, inclusive."""
    filtro = {}
    if desde:
        filtro[f"{campo}__gte"] = inicio_dia(desde)
    if hasta:
        filtro[f"{campo}__lt"] = inicio_dia(hasta + timedelta(days=1))
    return filtro
