# Precio por litro que cobra la empresa por el combustible faltante en la devolución
# (no es el precio del surtidor: incluye el tiempo de ir a cargar). Se cambia desde
# Notificaciones > Configuración sin tocar el código.
from django.db import migrations

CLAVE = "combustible.precio_litro"


def cargar(apps, schema_editor):
    apps.get_model("notificaciones", "Configuracion").objects.get_or_create(
        clave=CLAVE,
        defaults={
            "valor": "3500",
            "tipo_valor": "DECIMAL",
            "descripcion": "Devolución - Precio por litro de combustible faltante que cobra la empresa (IVA incluido)",
        },
    )


def borrar(apps, schema_editor):
    apps.get_model("notificaciones", "Configuracion").objects.filter(clave=CLAVE).delete()


class Migration(migrations.Migration):
    dependencies = [("notificaciones", "0002_parametros_reglas")]
    operations = [migrations.RunPython(cargar, borrar)]
