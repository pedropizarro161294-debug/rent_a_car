# Parcial N.º 2: permisos de los reportes consolidados y de la configuración de alertas.
# El reporte de rentabilidad (sensible: muestra costos y márgenes) y la configuración
# de las reglas quedan solo para el Administrador.
from django.db import migrations

PERMISOS = [
    ("reportes.consolidados", "Ver los reportes consolidados de clientes y deudores"),
    ("reportes.rentabilidad", "Ver el reporte de rentabilidad por vehículo (costos y márgenes)"),
    ("notificaciones.configurar", "Configurar los umbrales de las alertas y evaluarlas a demanda"),
]

ASIGNACION = {
    "Administrador": [p for p, _ in PERMISOS],
    "Empleado": ["reportes.consolidados"],
}


def cargar(apps, schema_editor):
    Permiso = apps.get_model("usuarios", "Permiso")
    Perfil = apps.get_model("usuarios", "Perfil")
    PerfilPermiso = apps.get_model("usuarios", "PerfilPermiso")
    for nombre, descripcion in PERMISOS:
        Permiso.objects.get_or_create(nombre_permiso=nombre, defaults={"descripcion": descripcion})
    for nombre_perfil, permisos in ASIGNACION.items():
        perfil = Perfil.objects.filter(nombre_perfil=nombre_perfil).first()
        if perfil is None:
            continue
        for nombre in permisos:
            permiso = Permiso.objects.get(nombre_permiso=nombre)
            if not PerfilPermiso.objects.filter(id_perfil=perfil, id_permiso=permiso).exists():
                PerfilPermiso.objects.create(id_perfil=perfil, id_permiso=permiso)


def borrar(apps, schema_editor):
    apps.get_model("usuarios", "Permiso").objects.filter(nombre_permiso__in=[p for p, _ in PERMISOS]).delete()


class Migration(migrations.Migration):
    dependencies = [("usuarios", "0005_permisos_procesos_operativos")]
    operations = [migrations.RunPython(cargar, borrar)]
