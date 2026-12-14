# Uso: python manage.py quitar_textos_prueba
#
# Limpia de la base los textos "prueba" que dejaron versiones anteriores de los comandos
# de carga de datos (cargar_datos_cargos): la observación "Datos de prueba: cargos
# adicionales" de los alquileres y el "(prueba)" del modelo del vehículo agregado.
# Recorre todos los campos de texto de las tablas del sistema, reemplaza esos textos y
# al final lista cualquier otro registro que todavía diga "prueba" para revisarlo a mano.
# No borra registros. Se puede ejecutar las veces que haga falta.
from django.apps import apps
from django.core.management.base import BaseCommand
from django.db import models, transaction
from django.db.models import Value
from django.db.models.functions import Replace

from alquileres.management.commands.cargar_datos_cargos import MARCA

APPS = ["miprimerapp", "usuarios", "alquileres", "auditoria", "mantenimiento", "reportes", "notificaciones"]
REEMPLAZOS = [
    ("Datos de prueba: cargos adicionales", MARCA),
    (" (prueba)", ""),
]


class Command(BaseCommand):
    help = 'Quita de la base los textos "prueba" de los datos de ejemplo (no borra registros).'

    def campos_de_texto(self):
        for etiqueta in APPS:
            try:
                config = apps.get_app_config(etiqueta)
            except LookupError:
                continue
            for modelo in config.get_models():
                for campo in modelo._meta.concrete_fields:
                    if isinstance(campo, (models.CharField, models.TextField)) and not campo.primary_key:
                        yield modelo, campo.name

    def handle(self, *args, **options):
        total = 0
        with transaction.atomic():
            for modelo, campo in self.campos_de_texto():
                for viejo, nuevo in REEMPLAZOS:
                    cambiados = modelo.objects.filter(**{f"{campo}__contains": viejo}).update(
                        **{campo: Replace(campo, Value(viejo), Value(nuevo))}
                    )
                    if cambiados:
                        total += cambiados
                        self.stdout.write(f"{modelo._meta.db_table}.{campo}: {cambiados} registro(s) corregido(s).")
        self.stdout.write(self.style.SUCCESS(f"Listo: {total} texto(s) corregido(s)."))

        quedan = []
        for modelo, campo in self.campos_de_texto():
            for fila in modelo.objects.filter(**{f"{campo}__icontains": "prueba"}).values("pk", campo)[:20]:
                quedan.append(f"  {modelo._meta.db_table} id {fila['pk']} ({campo}): {fila[campo]}")
        if quedan:
            self.stdout.write(self.style.WARNING('Todavía dicen "prueba" (cargados a mano, revisalos desde el sistema):'))
            for linea in quedan:
                self.stdout.write(linea)
        else:
            self.stdout.write('No queda ningún texto "prueba" en la base.')
