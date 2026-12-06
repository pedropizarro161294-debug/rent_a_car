# Permisos de los procesos que completan el circuito del alquiler:
# pagos, entrega y recepción de vehículos, mantenimiento y reportes.
# El perfil Empleado cobra, entrega y recibe vehículos; anular pagos,
# gestionar el mantenimiento y ver los reportes queda para el Administrador.
from django.db import migrations

PERMISOS = [
    ("pagos.registrar", "Registrar pagos de un alquiler"),
    ("pagos.anular", "Anular un pago"),
    ("alquileres.entregar", "Registrar la entrega de vehículos al cliente"),
    ("mantenimiento.gestionar", "Registrar y finalizar mantenimientos; ver el historial"),
    ("reportes.consultar", "Consultar los reportes de gestión"),
]

# El permiso de Hito 3 "alquileres.finalizar" pasa a ser el de la recepción:
# el alquiler se finaliza solo cuando se reciben todos sus vehículos.
FINALIZAR = ("alquileres.finalizar", "Registrar la recepción (devolución) de vehículos")
FINALIZAR_ANTERIOR = "Finalizar un alquiler (devolución de vehículos)"

ASIGNACION = {
    "Administrador": [p for p, _ in PERMISOS],
    "Empleado": ["pagos.registrar", "alquileres.entregar"],
}

DESCRIPCION_EMPLEADO = "Consulta empleados; registra alquileres, cobra, entrega y recibe vehículos (no puede anular)"
DESCRIPCION_EMPLEADO_ANTERIOR = "Consulta empleados; registra y consulta alquileres (no puede anular)"


def cargar(apps, schema_editor):
    Permiso = apps.get_model("usuarios", "Permiso")
    Perfil = apps.get_model("usuarios", "Perfil")
    PerfilPermiso = apps.get_model("usuarios", "PerfilPermiso")
    for nombre, descripcion in PERMISOS:
        Permiso.objects.get_or_create(nombre_permiso=nombre, defaults={"descripcion": descripcion})
    Permiso.objects.filter(nombre_permiso=FINALIZAR[0]).update(descripcion=FINALIZAR[1])
    for nombre_perfil, permisos in ASIGNACION.items():
        perfil = Perfil.objects.filter(nombre_perfil=nombre_perfil).first()
        if perfil is None:
            continue
        if nombre_perfil == "Empleado":
            perfil.descripcion = DESCRIPCION_EMPLEADO
            perfil.save()
        for nombre in permisos:
            permiso = Permiso.objects.get(nombre_permiso=nombre)
            if not PerfilPermiso.objects.filter(id_perfil=perfil, id_permiso=permiso).exists():
                PerfilPermiso.objects.create(id_perfil=perfil, id_permiso=permiso)


def borrar(apps, schema_editor):
    Permiso = apps.get_model("usuarios", "Permiso")
    Permiso.objects.filter(nombre_permiso__in=[p for p, _ in PERMISOS]).delete()
    Permiso.objects.filter(nombre_permiso=FINALIZAR[0]).update(descripcion=FINALIZAR_ANTERIOR)
    apps.get_model("usuarios", "Perfil").objects.filter(nombre_perfil="Empleado").update(descripcion=DESCRIPCION_EMPLEADO_ANTERIOR)


class Migration(migrations.Migration):
    dependencies = [("usuarios", "0004_permisos_proceso_alquiler")]
    operations = [migrations.RunPython(cargar, borrar)]
