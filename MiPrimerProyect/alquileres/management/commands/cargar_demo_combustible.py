# Uso: python manage.py cargar_demo_combustible
#
# Deja dos alquileres de camioneta EN CURSO, pagados y con devolución hoy, listos para
# "Recibir" y mostrar la diferencia de combustible (no borra nada):
#   1. Sale con 1/4 de tanque: si vuelve LLENO -> sobran litros, sin cargo (no se reintegra).
#   2. Sale LLENO: si vuelve con 1/4 -> faltan litros y se cobra la diferencia.
from datetime import timedelta

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from alquileres.management.commands.cargar_datos_cargos import Command as CargosCommand
from alquileres.servicios import pesos, precio_litro_combustible, ultimo_kilometraje
from miprimerapp.models import (
    CategoriaVehiculo, Cliente, ContratoAlquiler, DetalleContrato, Empleado, Entrega, Vehiculo,
)

CATEGORIA = "Camioneta 4x4"
TANQUE = 80
# (DNI, apellido, nombre, nivel con que sale)
CASOS = [
    ("90100005", "Gómez", "Leandro", "1/4"),
    ("90100006", "Herrera", "Silvina", "LLENO"),
]


class Command(CargosCommand):
    help = "Deja dos camionetas en curso para mostrar la diferencia de combustible al recibirlas."

    def handle(self, *args, **options):
        dnis = [c[0] for c in CASOS]
        en_curso = ContratoAlquiler.objects.filter(
            id_cliente__dni__in=dnis, estado="EN_CURSO", recepciones__isnull=True
        ).distinct()
        if en_curso.exists():
            numeros = ", ".join(en_curso.values_list("numero_contrato", flat=True))
            raise CommandError(f"Ya están cargados y sin recibir: {numeros}.")
        if not Vehiculo.objects.filter(estado="ACTIVO").exists():
            call_command("cargar_datos_ejemplo", stdout=self.stdout)
        self.empleado = (
            Empleado.objects.filter(activo="SI", id_perfil__nombre_perfil="Administrador").order_by("pk").first()
            or Empleado.objects.order_by("pk").first()
        )
        if self.empleado is None:
            raise CommandError("No hay empleados: creá uno antes (python manage.py crear_admin).")
        self.hoy = timezone.localdate()
        self.precio = precio_litro_combustible()
        inicio = self.hoy - timedelta(days=3)
        usados = set()
        with transaction.atomic():
            for dni, apellido, nombre, nivel in CASOS:
                cliente = Cliente.objects.get_or_create(
                    dni=dni, defaults={"apellido": apellido, "nombre": nombre, "estado": "ACTIVO"}
                )[0]
                vehiculo = self.camioneta_libre(inicio, self.hoy, usados)
                contrato = self.contrato(vehiculo, cliente, inicio, self.hoy, "EN_CURSO")
                contrato.condiciones = None
                contrato.save(update_fields=["condiciones"])
                Entrega.objects.create(
                    id_contrato=contrato, id_vehiculo=vehiculo, id_empleado=self.empleado,
                    fecha_entrega=self.momento(inicio, 9), kilometraje=ultimo_kilometraje(vehiculo) or 30000,
                    nivel_combustible=nivel, estado_vehiculo="Sin daños",
                )
                Vehiculo.objects.filter(pk=vehiculo.pk).update(estado_operativo="ALQUILADO")
                self.stdout.write(
                    f"{contrato.numero_contrato}: {vehiculo.patente} ({vehiculo.marca} {vehiculo.modelo}, "
                    f"{vehiculo.capacidad_tanque} L) salió con {nivel}. Cliente {apellido}, {nombre}."
                )
        self.stdout.write(self.style.SUCCESS(
            f"Listo. Precio por litro: ${pesos(self.precio)}. Abrí cada alquiler y tocá \"Recibir\"."
        ))

    def camioneta_libre(self, inicio, fin, usados):
        ocupados = DetalleContrato.objects.exclude(id_contrato__estado="ANULADO").filter(
            Q(id_contrato__fecha_inicio__lte=fin) & Q(id_contrato__fecha_fin__gte=inicio)
        ).values_list("id_vehiculo", flat=True)
        vehiculo = (
            Vehiculo.objects.select_related("id_categoria")
            .filter(estado="ACTIVO", estado_operativo="DISPONIBLE", id_categoria__nombre_categoria=CATEGORIA)
            .exclude(pk__in=ocupados).exclude(pk__in=usados).exclude(mantenimientos__estado="PENDIENTE")
            .order_by("pk").first()
        )
        if vehiculo is None:
            categoria = CategoriaVehiculo.objects.filter(nombre_categoria=CATEGORIA).first()
            if categoria is None:
                raise CommandError(f"No existe la categoría {CATEGORIA}.")
            n = Vehiculo.objects.filter(patente__startswith="AH").count() + 1
            vehiculo = Vehiculo.objects.create(
                patente=f"AH{n:03d}CM", marca="Toyota", modelo="Hilux 2.8 4x4", id_categoria=categoria,
                capacidad_tanque=TANQUE,
            )
        elif vehiculo.capacidad_tanque == 50:
            Vehiculo.objects.filter(pk=vehiculo.pk).update(capacidad_tanque=TANQUE)
            vehiculo.capacidad_tanque = TANQUE
        usados.add(vehiculo.pk)
        return vehiculo
