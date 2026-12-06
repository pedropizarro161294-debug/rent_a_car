# Hito 4: log de auditoría.
# Cada modificación o anulación de cualquier entidad deja un registro con los
# valores anteriores, los valores actuales, la fecha y hora, y el usuario.
import json

from django.db import models
from django.utils import timezone


class LogAuditoria(models.Model):
    ACCIONES = [
        ("MODIFICACION", "Modificación"),
        ("ANULACION", "Anulación"),
        ("FINALIZACION", "Finalización"),
        ("BAJA", "Baja"),
        ("REACTIVACION", "Reactivación"),
    ]

    id_log = models.AutoField(db_column="ID_LOG", primary_key=True)
    fecha_hora = models.DateTimeField(db_column="FECHA_HORA", default=timezone.now, db_index=True)
    id_empleado = models.ForeignKey(
        "miprimerapp.Empleado",
        models.PROTECT,
        db_column="ID_EMPLEADO",
        related_name="acciones_auditadas",
        blank=True,
        null=True,
    )
    tabla = models.CharField(db_column="TABLA", max_length=50, db_index=True)
    id_registro = models.CharField(db_column="ID_REGISTRO", max_length=20)
    accion = models.CharField(db_column="ACCION", max_length=15, choices=ACCIONES)
    descripcion = models.CharField(db_column="DESCRIPCION", max_length=255, blank=True, null=True)
    valores_anteriores = models.TextField(db_column="VALORES_ANTERIORES")
    valores_actuales = models.TextField(db_column="VALORES_ACTUALES")

    class Meta:
        managed = True
        db_table = "log_auditoria"
        ordering = ["-fecha_hora", "-id_log"]
        verbose_name = "registro de auditoría"
        verbose_name_plural = "log de auditoría"

    def __str__(self):
        return f"{self.fecha_hora:%d/%m/%Y %H:%M} {self.accion} {self.tabla} #{self.id_registro}"

    def cambios(self):
        """Lista de (campo, valor anterior, valor actual) para mostrar en pantalla."""
        antes = json.loads(self.valores_anteriores or "{}")
        ahora = json.loads(self.valores_actuales or "{}")
        campos = list(dict.fromkeys([*antes, *ahora]))
        return [(campo, antes.get(campo), ahora.get(campo)) for campo in campos]
