# Uso: python manage.py evaluar_alertas
# Job programado (al menos una vez por día) de las reglas de notificación que dependen
# de la fecha. En Windows: Programador de tareas -> "python manage.py evaluar_alertas"
# todos los días a las 8:00. En Linux: cron "0 8 * * * python manage.py evaluar_alertas".
from django.core.management.base import BaseCommand

from notificaciones.models import Notificacion
from notificaciones.reglas import evaluar_reglas_diarias


class Command(BaseCommand):
    help = "Evalúa las reglas de notificación diarias (vencimientos, saldos, mantenimientos)."

    def handle(self, *args, **options):
        resumen = evaluar_reglas_diarias()
        tipos = dict(Notificacion.TIPO)
        if not resumen:
            self.stdout.write("Sin situaciones nuevas para notificar.")
        for tipo, cantidad in resumen.items():
            self.stdout.write(f"{tipos[tipo]}: {cantidad} notificación(es) nueva(s)")
        self.stdout.write(self.style.SUCCESS("Reglas evaluadas."))
