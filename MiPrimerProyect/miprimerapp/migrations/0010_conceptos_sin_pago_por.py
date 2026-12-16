"""Los conceptos de mantenimiento dicen solo la falla: "Rayadura del tablero" en vez de
"Pago por rayadura del tablero"."""
from django.db import migrations

PREFIJO = "Pago por "


def sin_prefijo(texto):
    if not texto or not texto.startswith(PREFIJO):
        return texto
    resto = texto[len(PREFIJO):]
    return resto[:1].upper() + resto[1:]


def aplicar(apps, schema_editor):
    for modelo, campo in (("CargoContrato", "concepto"), ("Mantenimiento", "concepto_pago"), ("Pago", "concepto")):
        Modelo = apps.get_model("miprimerapp", modelo)
        for fila in Modelo.objects.filter(**{f"{campo}__startswith": PREFIJO}):
            setattr(fila, campo, sin_prefijo(getattr(fila, campo)))
            fila.save(update_fields=[campo])


class Migration(migrations.Migration):
    dependencies = [("miprimerapp", "0009_conceptos_cortos")]
    operations = [migrations.RunPython(aplicar, migrations.RunPython.noop)]
