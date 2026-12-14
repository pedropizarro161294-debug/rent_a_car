"""Traduce los registros del log de auditoría a un texto fácil de leer.

En la base se guardan los nombres técnicos (tabla "contrato_alquiler", columna
"ESTADO_OPERATIVO", valor "EN_MANTENIMIENTO"). En pantalla se muestran como
"Alquiler", "Estado del vehículo" y "En mantenimiento".
"""
import re

from django.apps import apps
from django.utils import timezone

ENTIDADES = {
    "contrato_alquiler": "Alquiler",
    "pago": "Pago",
    "mantenimiento": "Mantenimiento",
    "vehiculo": "Vehículo",
    "categoria_vehiculo": "Categoría",
    "cliente": "Cliente",
    "empleados": "Empleado",
    "configuracion": "Configuración",
}

VERBOS = {
    "MODIFICACION": "Modificó",
    "ANULACION": "Anuló",
    "FINALIZACION": "Finalizó",
    "BAJA": "Dio de baja",
    "REACTIVACION": "Reactivó",
}

# Nombres de columnas que no se entienden solo con quitar el guion bajo.
CAMPOS = {
    "ESTADO_OPERATIVO": "Estado del vehículo",
    "CORREO_ELECTRONICO": "Correo",
    "ID_CATEGORIA": "Categoría",
    "ID_CLIENTE": "Cliente",
    "ID_VEHICULO": "Vehículo",
    "ID_PERFIL": "Perfil",
    "ID_EMPLEADO": "Empleado",
    "ID_EMPLEADO_ANULACION": "Anulado por",
    "MOTIVO_ANULACION": "Motivo",
    "CAPACIDAD_TANQUE": "Tanque (litros)",
    "NOMBRE_USUARIO": "Usuario",
    "DEBE_CAMBIAR_CLAVE": "Debe cambiar la clave",
    "PORCENTAJE_DESCUENTO": "Descuento (%)",
    "MONTO_TOTAL": "Total",
    "TOTAL_A_PAGAR": "Total a pagar",
}

ACENTOS = {
    "anulacion": "anulación", "numero": "número", "telefono": "teléfono", "descripcion": "descripción",
    "categoria": "categoría", "devolucion": "devolución", "recepcion": "recepción", "direccion": "dirección",
    "tamanio": "tamaño", "dias": "días", "vehiculo": "vehículo", "finalizacion": "finalización",
}

_FK = re.compile(r"^\d+ - ")


def _humanizar(columna):
    palabras = columna.lower().split("_")
    if palabras and palabras[0] == "id" and len(palabras) > 1:
        palabras = palabras[1:]
    texto = " ".join(ACENTOS.get(p, p) for p in palabras)
    return texto[:1].upper() + texto[1:]


def _opciones():
    """{(tabla, COLUMNA): {"VALOR": "Texto"}} con los choices de los modelos."""
    if not hasattr(_opciones, "cache"):
        mapa = {}
        for modelo in apps.get_models():
            for campo in modelo._meta.concrete_fields:
                if campo.choices:
                    mapa[(modelo._meta.db_table, campo.column)] = {str(k): str(v) for k, v in campo.flatchoices}
        _opciones.cache = mapa
    return _opciones.cache


def _valor(tabla, columna, valor):
    if valor in (None, ""):
        return ""
    valor = str(valor)
    texto = _opciones().get((tabla, columna), {}).get(valor)
    if texto:
        return texto
    return _FK.sub("", valor)  # "3 - Pizarro, Pedro" -> "Pizarro, Pedro"


def entidad(tabla):
    return ENTIDADES.get(tabla, _humanizar(tabla))


def para_mostrar(log):
    """Datos listos para la plantilla: quién, qué hizo, sobre qué y qué cambió."""
    return {
        "log": log,
        "dia": timezone.localtime(log.fecha_hora).date(),
        "verbo": VERBOS.get(log.accion, log.get_accion_display()),
        "entidad": entidad(log.tabla),
        "detalle": log.descripcion or "",
        "cambios": [
            {
                "campo": CAMPOS.get(columna, _humanizar(columna)),
                "antes": _valor(log.tabla, columna, antes),
                "ahora": _valor(log.tabla, columna, ahora),
            }
            for columna, antes, ahora in log.cambios()
        ],
    }
