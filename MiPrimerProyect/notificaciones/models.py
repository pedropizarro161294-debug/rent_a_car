"""Parcial N.º 2 - Módulo de notificaciones y alertas.

notificacion: cada alerta que dispara una regla de negocio, dirigida a un perfil.
configuracion: los umbrales y parámetros de las reglas (nada queda escrito en el código).
"""
from decimal import Decimal, InvalidOperation

from django.db import models
from django.utils import timezone


class Notificacion(models.Model):
    TIPO = [
        ("ALQUILER_VENCIDO", "Alquiler vencido sin devolver"),
        ("SALDO_PENDIENTE", "Saldo pendiente próximo al retiro"),
        ("MANTENIMIENTO_DEMORADO", "Vehículo demorado en mantenimiento"),
        ("PAGO_INUSUAL", "Pago de monto inusual"),
        ("VEHICULO_A_MANTENIMIENTO", "Vehículo enviado a mantenimiento"),
    ]

    id_notificacion = models.AutoField(db_column="ID_NOTIFICACION", primary_key=True)
    fecha = models.DateTimeField(db_column="FECHA", default=timezone.now)
    tipo = models.CharField(db_column="TIPO", max_length=30, choices=TIPO)
    mensaje = models.CharField(db_column="MENSAJE", max_length=255)
    destino_perfil = models.ForeignKey(
        "usuarios.Perfil", models.CASCADE, db_column="DESTINO_PERFIL", related_name="notificaciones"
    )
    leida = models.BooleanField(db_column="LEIDA", default=False)
    fecha_lectura = models.DateTimeField(db_column="FECHA_LECTURA", blank=True, null=True)
    id_empleado_lectura = models.ForeignKey(
        "miprimerapp.Empleado", models.SET_NULL, db_column="ID_EMPLEADO_LECTURA",
        related_name="notificaciones_leidas", blank=True, null=True,
    )
    # Qué la originó (p. ej. "contrato:12"). Junto con tipo y perfil es única:
    # así una misma situación nunca genera dos notificaciones.
    referencia = models.CharField(db_column="REFERENCIA", max_length=60)
    enlace = models.CharField(db_column="ENLACE", max_length=200, blank=True, null=True)
    enviada_correo = models.BooleanField(db_column="ENVIADA_CORREO", default=False)

    class Meta:
        managed = True
        db_table = "notificacion"
        ordering = ["leida", "-fecha", "-id_notificacion"]
        verbose_name = "notificación"
        verbose_name_plural = "notificaciones"
        constraints = [
            models.UniqueConstraint(fields=["tipo", "referencia", "destino_perfil"], name="uq_notificacion_evento_perfil"),
        ]

    def __str__(self):
        return f"{self.get_tipo_display()}: {self.mensaje}"

    def marcar_leida(self, usuario):
        if not self.leida:
            self.leida = True
            self.fecha_lectura = timezone.now()
            self.id_empleado_lectura = usuario
            self.save(update_fields=["leida", "fecha_lectura", "id_empleado_lectura"])


class Configuracion(models.Model):
    TIPO_VALOR = [
        ("ENTERO", "Número entero"),
        ("DECIMAL", "Número decimal"),
        ("TEXTO", "Texto"),
        ("SI_NO", "Sí / No"),
    ]

    id_configuracion = models.AutoField(db_column="ID_CONFIGURACION", primary_key=True)
    clave = models.CharField(db_column="CLAVE", max_length=60, unique=True)
    valor = models.CharField(db_column="VALOR", max_length=255, blank=True, default="")
    tipo_valor = models.CharField(db_column="TIPO_VALOR", max_length=10, choices=TIPO_VALOR, default="TEXTO")
    descripcion = models.CharField(db_column="DESCRIPCION", max_length=255)
    fecha_modificacion = models.DateTimeField(db_column="FECHA_MODIFICACION", auto_now=True)

    class Meta:
        managed = True
        db_table = "configuracion"
        ordering = ["clave"]
        verbose_name = "parámetro de configuración"
        verbose_name_plural = "configuración"

    def __str__(self):
        return f"{self.clave} = {self.valor}"

    @classmethod
    def obtener(cls, clave, por_defecto=None):
        """Valor del parámetro ya convertido a su tipo (int, Decimal, bool, str)."""
        fila = cls.objects.filter(clave=clave).first()
        if fila is None:
            return por_defecto
        return fila.valor_tipado(por_defecto)

    def valor_tipado(self, por_defecto=None):
        texto = (self.valor or "").strip()
        try:
            if self.tipo_valor == "ENTERO":
                return int(texto)
            if self.tipo_valor == "DECIMAL":
                return Decimal(texto.replace(",", "."))
            if self.tipo_valor == "SI_NO":
                return texto.upper() in ("SI", "SÍ", "S", "1", "TRUE")
        except (ValueError, InvalidOperation):
            return por_defecto
        return texto
