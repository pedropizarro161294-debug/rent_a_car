# Parcial N.º 2: parámetros iniciales de las reglas de notificación (tabla configuracion).
# Se pueden cambiar desde Notificaciones > Configuración sin tocar el código.
from django.db import migrations

PARAMETROS = [
    # clave, valor, tipo, descripción
    ("alquiler_vencido.activa", "SI", "SI_NO", "Regla 1 - Alquiler vencido sin devolver: activa"),
    ("alquiler_vencido.dias_tolerancia", "0", "ENTERO", "Regla 1 - Días de tolerancia después de la fecha de devolución"),
    ("alquiler_vencido.perfiles", "Administrador,Empleado", "TEXTO", "Regla 1 - Perfiles que reciben la alerta (separados por coma)"),
    ("alquiler_vencido.enviar_correo", "SI", "SI_NO", "Regla 1 - Enviar también un correo electrónico"),
    ("saldo_pendiente.activa", "SI", "SI_NO", "Regla 2 - Saldo pendiente próximo al retiro: activa"),
    ("saldo_pendiente.dias_antes_retiro", "2", "ENTERO", "Regla 2 - Avisar cuando faltan estos días o menos para el retiro"),
    ("saldo_pendiente.monto_minimo", "0", "DECIMAL", "Regla 2 - Avisar solo si el saldo supera este importe"),
    ("saldo_pendiente.perfiles", "Empleado,Administrador", "TEXTO", "Regla 2 - Perfiles que reciben la alerta (separados por coma)"),
    ("saldo_pendiente.enviar_correo", "NO", "SI_NO", "Regla 2 - Enviar también un correo electrónico"),
    ("mantenimiento_demorado.activa", "SI", "SI_NO", "Regla 3 - Vehículo demorado en mantenimiento: activa"),
    ("mantenimiento_demorado.dias", "5", "ENTERO", "Regla 3 - Días máximos de un vehículo en mantenimiento"),
    ("mantenimiento_demorado.perfiles", "Administrador", "TEXTO", "Regla 3 - Perfiles que reciben la alerta (separados por coma)"),
    ("mantenimiento_demorado.enviar_correo", "NO", "SI_NO", "Regla 3 - Enviar también un correo electrónico"),
    ("pago_inusual.activa", "SI", "SI_NO", "Regla 4 - Pago de monto inusual (tiempo real): activa"),
    ("pago_inusual.desvios", "3", "DECIMAL", "Regla 4 - Cantidad de desvíos estándar sobre la media (k)"),
    ("pago_inusual.minimo_pagos", "10", "ENTERO", "Regla 4 - Pagos previos necesarios para calcular media y desvío"),
    ("pago_inusual.perfiles", "Administrador", "TEXTO", "Regla 4 - Perfiles que reciben la alerta (separados por coma)"),
    ("pago_inusual.enviar_correo", "SI", "SI_NO", "Regla 4 - Enviar también un correo electrónico"),
    ("correo.destinatarios", "", "TEXTO", "Correos que reciben las alertas (separados por coma). Vacío = correo de los empleados del perfil"),
    ("analitica.objetivo_facturacion_mensual", "24000000", "DECIMAL", "Analítica (M1) - Objetivo de facturación mensual en pesos"),
]


def cargar(apps, schema_editor):
    Configuracion = apps.get_model("notificaciones", "Configuracion")
    for clave, valor, tipo, descripcion in PARAMETROS:
        Configuracion.objects.get_or_create(
            clave=clave, defaults={"valor": valor, "tipo_valor": tipo, "descripcion": descripcion}
        )


def borrar(apps, schema_editor):
    apps.get_model("notificaciones", "Configuracion").objects.filter(clave__in=[p[0] for p in PARAMETROS]).delete()


class Migration(migrations.Migration):
    dependencies = [("notificaciones", "0001_initial")]
    operations = [migrations.RunPython(cargar, borrar)]
