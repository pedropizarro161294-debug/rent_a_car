# Regla 5: aviso en tiempo real cuando un vehículo entra a mantenimiento.
# Lo reciben el Administrador y el perfil Mantenimiento (encargado del taller).
from django.db import migrations, models

PARAMETROS = [
    ("vehiculo_a_mantenimiento.activa", "SI", "SI_NO", "Regla 5 - Vehículo enviado a mantenimiento (tiempo real): activa"),
    ("vehiculo_a_mantenimiento.perfiles", "Administrador,Mantenimiento", "TEXTO", "Regla 5 - Perfiles que reciben el aviso (separados por coma)"),
    ("vehiculo_a_mantenimiento.enviar_correo", "NO", "SI_NO", "Regla 5 - Enviar también un correo electrónico"),
]


def cargar(apps, schema_editor):
    Configuracion = apps.get_model("notificaciones", "Configuracion")
    for clave, valor, tipo, descripcion in PARAMETROS:
        Configuracion.objects.get_or_create(clave=clave, defaults={"valor": valor, "tipo_valor": tipo, "descripcion": descripcion})
    # Si el perfil de mantenimiento existe, también recibe la regla del vehículo demorado en el taller.
    fila = Configuracion.objects.filter(clave="mantenimiento_demorado.perfiles", valor="Administrador").first()
    if fila:
        fila.valor = "Administrador,Mantenimiento"
        fila.save(update_fields=["valor"])


def borrar(apps, schema_editor):
    apps.get_model("notificaciones", "Configuracion").objects.filter(clave__in=[p[0] for p in PARAMETROS]).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("notificaciones", "0003_precio_litro_combustible"),
        ("usuarios", "0007_perfil_mantenimiento"),
    ]
    operations = [
        migrations.AlterField(
            model_name="notificacion",
            name="tipo",
            field=models.CharField(
                choices=[
                    ("ALQUILER_VENCIDO", "Alquiler vencido sin devolver"),
                    ("SALDO_PENDIENTE", "Saldo pendiente próximo al retiro"),
                    ("MANTENIMIENTO_DEMORADO", "Vehículo demorado en mantenimiento"),
                    ("PAGO_INUSUAL", "Pago de monto inusual"),
                    ("VEHICULO_A_MANTENIMIENTO", "Vehículo enviado a mantenimiento"),
                ],
                db_column="TIPO", max_length=30,
            ),
        ),
        migrations.RunPython(cargar, borrar),
    ]
