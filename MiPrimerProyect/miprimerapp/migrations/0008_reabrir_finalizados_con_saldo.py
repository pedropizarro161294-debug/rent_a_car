"""Regla nueva: un alquiler no puede quedar finalizado si el cliente debe dinero.
Los alquileres que ya estaban FINALIZADO con saldo a cobrar vuelven a EN_CURSO;
se finalizan solos cuando se registra el pago que deja el saldo en cero."""
from django.db import migrations
from django.db.models import Sum


def reabrir(apps, schema_editor):
    ContratoAlquiler = apps.get_model("miprimerapp", "ContratoAlquiler")
    for contrato in ContratoAlquiler.objects.filter(estado="FINALIZADO"):
        cargos = contrato.cargos.aggregate(t=Sum("importe"))["t"] or 0
        pagado = contrato.pagos.filter(estado="REGISTRADO").aggregate(t=Sum("importe"))["t"] or 0
        if contrato.monto_total + cargos - pagado > 0:
            contrato.estado = "EN_CURSO"
            contrato.fecha_finalizacion = None
            contrato.save(update_fields=["estado", "fecha_finalizacion"])


class Migration(migrations.Migration):
    dependencies = [("miprimerapp", "0007_cargo_combustible_y_concepto_de_pagos")]
    operations = [migrations.RunPython(reabrir, migrations.RunPython.noop)]
