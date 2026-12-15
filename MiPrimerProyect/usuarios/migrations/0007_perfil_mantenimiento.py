# Perfil Mantenimiento: el encargado del taller. Registra y finaliza los
# mantenimientos, consulta los alquileres y recibe el aviso cuando un vehículo
# entra al taller. Al entrar al sistema va directo a Mantenimiento.
from django.db import migrations

NOMBRE = "Mantenimiento"
DESCRIPCION = "Encargado del taller: registra y finaliza mantenimientos y recibe sus avisos"
# Ve los alquileres (para saber de qué devolución viene una falla) pero no los modifica.
PERMISOS = ["mantenimiento.gestionar", "alquileres.consultar"]


def cargar(apps, schema_editor):
    Perfil = apps.get_model("usuarios", "Perfil")
    Permiso = apps.get_model("usuarios", "Permiso")
    PerfilPermiso = apps.get_model("usuarios", "PerfilPermiso")
    perfil, _ = Perfil.objects.get_or_create(nombre_perfil=NOMBRE, defaults={"descripcion": DESCRIPCION})
    for nombre in PERMISOS:
        permiso = Permiso.objects.filter(nombre_permiso=nombre).first()
        if permiso and not PerfilPermiso.objects.filter(id_perfil=perfil, id_permiso=permiso).exists():
            PerfilPermiso.objects.create(id_perfil=perfil, id_permiso=permiso)


def borrar(apps, schema_editor):
    Perfil = apps.get_model("usuarios", "Perfil")
    perfil = Perfil.objects.filter(nombre_perfil=NOMBRE).first()
    if perfil and not perfil.empleados.exists():
        apps.get_model("usuarios", "PerfilPermiso").objects.filter(id_perfil=perfil).delete()
        perfil.delete()


class Migration(migrations.Migration):
    dependencies = [("usuarios", "0006_permisos_parcial2")]
    operations = [migrations.RunPython(cargar, borrar)]
