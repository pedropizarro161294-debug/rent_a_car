# Hito 4: permiso para consultar el log de auditoría. Solo lo tiene el perfil Administrador.
from django.db import migrations

PERMISO = ("auditoria.consultar", "Consultar el log de auditoría")


def cargar(apps, schema_editor):
    Permiso = apps.get_model("usuarios", "Permiso")
    Perfil = apps.get_model("usuarios", "Perfil")
    PerfilPermiso = apps.get_model("usuarios", "PerfilPermiso")
    permiso, _ = Permiso.objects.get_or_create(nombre_permiso=PERMISO[0], defaults={"descripcion": PERMISO[1]})
    perfil = Perfil.objects.filter(nombre_perfil="Administrador").first()
    if perfil and not PerfilPermiso.objects.filter(id_perfil=perfil, id_permiso=permiso).exists():
        PerfilPermiso.objects.create(id_perfil=perfil, id_permiso=permiso)


def borrar(apps, schema_editor):
    apps.get_model("usuarios", "Permiso").objects.filter(nombre_permiso=PERMISO[0]).delete()


class Migration(migrations.Migration):
    dependencies = [
        ("auditoria", "0001_initial"),
        ("usuarios", "0004_permisos_proceso_alquiler"),
    ]
    operations = [migrations.RunPython(cargar, borrar)]
