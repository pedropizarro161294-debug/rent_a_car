from decimal import Decimal
import unicodedata

from django.contrib.auth.hashers import check_password, make_password
from django.db import models
from django.utils import timezone


ESTADO_REGISTRO = [
    ("ACTIVO", "Activo"),
    ("INACTIVO", "Inactivo"),
]

OPCIONES_ACTIVO = [
    ("SI", "Sí"),
    ("NO", "No"),
]


class CategoriaVehiculo(models.Model):
    id_categoria = models.AutoField(db_column="ID_CATEGORIA", primary_key=True)
    nombre_categoria = models.CharField(db_column="NOMBRE_CATEGORIA", max_length=50, unique=True)
    tarifa = models.DecimalField(db_column="TARIFA", max_digits=10, decimal_places=2)
    tamanio = models.CharField(db_column="TAMANIO", max_length=30)
    equipamiento = models.CharField(db_column="EQUIPAMIENTO", max_length=255, blank=True, null=True)
    precio = models.DecimalField(db_column="PRECIO", max_digits=10, decimal_places=2)
    estado = models.CharField(db_column="ESTADO", max_length=10, choices=ESTADO_REGISTRO, default="ACTIVO")
    fecha_alta = models.DateField(db_column="FECHA_ALTA", auto_now_add=True)

    class Meta:
        managed = True
        db_table = "categoria_vehiculo"
        verbose_name = "categoría de vehículo"
        verbose_name_plural = "categorías de vehículo"

    def __str__(self):
        return self.nombre_categoria


class Cliente(models.Model):
    id_cliente = models.AutoField(db_column="ID_CLIENTE", primary_key=True)
    dni = models.CharField(db_column="DNI", max_length=15, unique=True)  # clave candidata
    nombre = models.CharField(db_column="NOMBRE", max_length=50)
    apellido = models.CharField(db_column="APELLIDO", max_length=50)
    correo_electronico = models.EmailField(db_column="CORREO_ELECTRONICO", max_length=100, blank=True, null=True)
    domicilio = models.CharField(db_column="DOMICILIO", max_length=150, blank=True, null=True)
    fecha_alta_cliente = models.DateField(db_column="FECHA_ALTA_CLIENTE", auto_now_add=True)
    estado = models.CharField(db_column="ESTADO", max_length=10, choices=ESTADO_REGISTRO, default="ACTIVO")

    class Meta:
        managed = True
        db_table = "cliente"

    def __str__(self):
        return f"{self.apellido}, {self.nombre} ({self.dni})"


class TelefonoCliente(models.Model):
    pk = models.CompositePrimaryKey("id_cliente", "telefono")
    id_cliente = models.ForeignKey(Cliente, models.CASCADE, db_column="ID_CLIENTE", related_name="telefonos")
    telefono = models.CharField(db_column="TELEFONO", max_length=20)

    class Meta:
        managed = True
        db_table = "telefono_cliente"
        verbose_name = "teléfono de cliente"
        verbose_name_plural = "teléfonos de cliente"

    def __str__(self):
        return self.telefono


class Empleado(models.Model):
    id_empleado = models.AutoField(db_column="ID_EMPLEADO", primary_key=True)
    nombre = models.CharField(db_column="NOMBRE", max_length=50)
    apellido = models.CharField(db_column="APELLIDO", max_length=50)
    dni = models.CharField(db_column="DNI", max_length=15, unique=True)  # clave candidata
    fecha_alta = models.DateField(db_column="FECHA_ALTA")
    activo = models.CharField(db_column="ACTIVO", max_length=2, choices=OPCIONES_ACTIVO, default="SI")
    correo = models.EmailField(db_column="CORREO", max_length=100, unique=True, blank=True, null=True)
    nombre_usuario = models.CharField(db_column="NOMBRE_USUARIO", max_length=60, unique=True, blank=True, null=True, editable=False)
    clave = models.CharField(db_column="CLAVE", max_length=128, blank=True, null=True)
    debe_cambiar_clave = models.BooleanField(db_column="DEBE_CAMBIAR_CLAVE", default=False)
    fecha_ultima_modificacion = models.DateTimeField(db_column="FECHA_ULTIMA_MODIFICACION", auto_now=True, blank=True, null=True)
    fecha_baja = models.DateTimeField(db_column="FECHA_BAJA", blank=True, null=True)
    id_perfil = models.ForeignKey(
        "usuarios.Perfil",
        models.PROTECT,
        db_column="ID_PERFIL",
        related_name="empleados",
        blank=True,
        null=True,
    )

    class Meta:
        managed = True
        db_table = "empleados"
        ordering = ["apellido", "nombre"]

    def __str__(self):
        return f"{self.apellido}, {self.nombre}"

    def save(self, *args, **kwargs):
        if not self.nombre_usuario and self.id_perfil_id:
            base = _limpiar(self.apellido) + _limpiar(self.nombre.split()[0])[:1]
            candidato, numero = base, 1
            while Empleado.objects.filter(nombre_usuario=candidato).exclude(pk=self.pk).exists():
                numero += 1
                candidato = f"{base}{numero}"
            self.nombre_usuario = candidato
        super().save(*args, **kwargs)

    def set_clave(self, clave_plana, debe_cambiar):
        self.clave = make_password(clave_plana)
        self.debe_cambiar_clave = debe_cambiar

    def verificar_clave(self, clave_plana):
        return bool(self.clave) and check_password(clave_plana, self.clave)

    def dar_de_baja(self):
        self.activo = "NO"
        self.fecha_baja = timezone.now()
        self.save(update_fields=["activo", "fecha_baja", "fecha_ultima_modificacion"])

    def reactivar(self):
        self.activo = "SI"
        self.fecha_baja = None
        self.save(update_fields=["activo", "fecha_baja", "fecha_ultima_modificacion"])

    def permisos(self):
        if not self.id_perfil_id:
            return set()
        from usuarios.models import Permiso

        return set(
            Permiso.objects.filter(perfil_permisos__id_perfil=self.id_perfil)
            .values_list("nombre_permiso", flat=True)
        )

    def tiene_permiso(self, nombre_permiso):
        return nombre_permiso in self.permisos()


def _limpiar(texto):
    sin_tildes = unicodedata.normalize("NFKD", texto).encode("ascii", "ignore").decode()
    return "".join(caracter for caracter in sin_tildes.lower() if caracter.isalnum())


class Vehiculo(models.Model):
    ESTADO_OPERATIVO = [
        ("DISPONIBLE", "Disponible"),
        ("ALQUILADO", "Alquilado"),
        ("EN_MANTENIMIENTO", "En mantenimiento"),
        ("FUERA_DE_SERVICIO", "Fuera de servicio"),
    ]

    id_vehiculo = models.AutoField(db_column="ID_VEHICULO", primary_key=True)
    patente = models.CharField(db_column="PATENTE", max_length=10, unique=True)  # clave candidata
    marca = models.CharField(db_column="MARCA", max_length=50)
    modelo = models.CharField(db_column="MODELO", max_length=50)
    estado_operativo = models.CharField(db_column="ESTADO_OPERATIVO", max_length=20, choices=ESTADO_OPERATIVO, default="DISPONIBLE")
    id_categoria = models.ForeignKey(CategoriaVehiculo, models.PROTECT, db_column="ID_CATEGORIA", related_name="vehiculos")
    fecha_alta = models.DateField(db_column="FECHA_ALTA", auto_now_add=True)
    estado = models.CharField(db_column="ESTADO", max_length=10, choices=ESTADO_REGISTRO, default="ACTIVO")
    # Litros del tanque lleno: se usa para calcular el cargo por combustible faltante en la devolución.
    capacidad_tanque = models.PositiveSmallIntegerField(db_column="CAPACIDAD_TANQUE", default=50)

    class Meta:
        managed = True
        db_table = "vehiculo"

    def __str__(self):
        return f"{self.patente} - {self.marca} {self.modelo}"


class Reserva(models.Model):
    ESTADO_RESERVA = [
        ("PENDIENTE", "Pendiente"),
        ("CONFIRMADA", "Confirmada"),
        ("CANCELADA", "Cancelada"),
        ("FINALIZADA", "Finalizada"),
    ]

    id_reserva = models.AutoField(db_column="ID_RESERVA", primary_key=True)
    id_cliente = models.ForeignKey(Cliente, models.PROTECT, db_column="ID_CLIENTE", related_name="reservas")
    id_categoria = models.ForeignKey(CategoriaVehiculo, models.PROTECT, db_column="ID_CATEGORIA", related_name="reservas")
    id_empleado = models.ForeignKey(Empleado, models.PROTECT, db_column="ID_EMPLEADO", related_name="reservas")
    fecha_reserva = models.DateField(db_column="FECHA_RESERVA")
    fecha_retiro = models.DateField(db_column="FECHA_RETIRO")
    fecha_devolucion = models.DateField(db_column="FECHA_DEVOLUCION")
    lugar_retiro = models.CharField(db_column="LUGAR_RETIRO", max_length=100)
    costo_estimado = models.DecimalField(db_column="COSTO_ESTIMADO", max_digits=12, decimal_places=2)  # atributo derivado
    estado = models.CharField(db_column="ESTADO", max_length=15, choices=ESTADO_RESERVA, default="PENDIENTE")

    class Meta:
        managed = True
        db_table = "reserva"

    def __str__(self):
        return f"Reserva {self.id_reserva}"


class Pago(models.Model):
    """Pagos de un contrato de alquiler. Un contrato puede tener varios (seña, saldo, recargos).
    El alquiler se paga por adelantado: la entrega del vehículo exige el saldo en cero."""

    MEDIO_PAGO = [
        ("EFECTIVO", "Efectivo"),
        ("TARJETA", "Tarjeta"),
        ("TRANSFERENCIA", "Transferencia"),
    ]
    ESTADO_PAGO = [
        ("REGISTRADO", "Registrado"),
        ("ANULADO", "Anulado"),
    ]

    id_pago = models.AutoField(db_column="ID_PAGO", primary_key=True)
    id_contrato = models.ForeignKey("ContratoAlquiler", models.PROTECT, db_column="ID_CONTRATO", related_name="pagos")
    # Usuario logueado que registra el cobro.
    id_empleado = models.ForeignKey(Empleado, models.PROTECT, db_column="ID_EMPLEADO", related_name="pagos")
    importe = models.DecimalField(db_column="IMPORTE", max_digits=12, decimal_places=2)
    medio_pago = models.CharField(db_column="MEDIO_PAGO", max_length=15, choices=MEDIO_PAGO)
    # Solo los últimos 4 dígitos: nunca se guarda el número completo de la tarjeta.
    datos_tarjeta = models.CharField(db_column="DATOS_TARJETA", max_length=100, blank=True, null=True)
    comprobante_bancario = models.CharField(db_column="COMPROBANTE_BANCARIO", max_length=100, blank=True, null=True)
    fecha_pago = models.DateTimeField(db_column="FECHA_PAGO", default=timezone.now)
    estado = models.CharField(db_column="ESTADO", max_length=15, choices=ESTADO_PAGO, default="REGISTRADO")
    # Qué se está pagando: "Alquiler A-00000012", "Cargo por combustible", "Pago por luz de giro quemada"...
    concepto = models.CharField(db_column="CONCEPTO", max_length=255, blank=True, null=True)

    class Meta:
        managed = True
        db_table = "pago"
        ordering = ["fecha_pago", "id_pago"]

    def __str__(self):
        return f"Pago {self.id_pago} - ${self.importe}"


class ContratoAlquiler(models.Model):
    """Cabecera del proceso de alquiler (Hito 3). El detalle está en DetalleContrato."""

    ESTADO_CONTRATO = [
        ("CONFIRMADO", "Confirmado"),
        ("EN_CURSO", "En curso"),
        ("FINALIZADO", "Finalizado"),
        ("ANULADO", "Anulado"),
    ]

    id_contrato = models.AutoField(db_column="ID_CONTRATO", primary_key=True)
    numero_contrato = models.CharField(db_column="NUMERO_CONTRATO", max_length=20, unique=True, blank=True, null=True, editable=False)
    fecha_contrato = models.DateTimeField(db_column="FECHA_CONTRATO", default=timezone.now, editable=False)
    id_reserva = models.ForeignKey(Reserva, models.PROTECT, db_column="ID_RESERVA", related_name="contratos", blank=True, null=True)
    id_cliente = models.ForeignKey(Cliente, models.PROTECT, db_column="ID_CLIENTE", related_name="contratos")
    # Usuario logueado que registra la operación.
    id_empleado = models.ForeignKey(Empleado, models.PROTECT, db_column="ID_EMPLEADO", related_name="contratos")
    fecha_inicio = models.DateField(db_column="FECHA_INICIO")
    fecha_fin = models.DateField(db_column="FECHA_FIN")
    cantidad_dias = models.PositiveIntegerField(db_column="CANTIDAD_DIAS", default=1)
    subtotal = models.DecimalField(db_column="SUBTOTAL", max_digits=12, decimal_places=2, default=0)
    porcentaje_descuento = models.DecimalField(db_column="PORCENTAJE_DESCUENTO", max_digits=5, decimal_places=2, default=0)
    importe_descuento = models.DecimalField(db_column="IMPORTE_DESCUENTO", max_digits=12, decimal_places=2, default=0)
    importe_iva = models.DecimalField(db_column="IMPORTE_IVA", max_digits=12, decimal_places=2, default=0)
    monto_total = models.DecimalField(db_column="MONTO_TOTAL", max_digits=12, decimal_places=2, default=0)
    condiciones = models.TextField(db_column="CONDICIONES", blank=True, null=True)
    estado = models.CharField(db_column="ESTADO", max_length=15, choices=ESTADO_CONTRATO, default="CONFIRMADO")
    fecha_alta = models.DateField(db_column="FECHA_ALTA", auto_now_add=True)
    fecha_finalizacion = models.DateTimeField(db_column="FECHA_FINALIZACION", blank=True, null=True)
    # Datos de anulación: no se borra nada, se cambia el estado y se registra quién, cuándo y por qué.
    fecha_anulacion = models.DateTimeField(db_column="FECHA_ANULACION", blank=True, null=True)
    motivo_anulacion = models.CharField(db_column="MOTIVO_ANULACION", max_length=255, blank=True, null=True)
    id_empleado_anulacion = models.ForeignKey(
        Empleado,
        models.PROTECT,
        db_column="ID_EMPLEADO_ANULACION",
        related_name="contratos_anulados",
        blank=True,
        null=True,
    )

    class Meta:
        managed = True
        db_table = "contrato_alquiler"
        ordering = ["-id_contrato"]
        verbose_name = "contrato de alquiler"
        verbose_name_plural = "contratos de alquiler"

    def __str__(self):
        return f"Contrato {self.numero_contrato or self.id_contrato}"

    # ---- Importes derivados (no se guardan: se calculan desde pagos y recepciones)
    def total_recargos(self):
        """Cargos extra del contrato: demora, combustible, mantenimiento cobrado al cliente y otros."""
        return self.cargos.aggregate(t=models.Sum("importe"))["t"] or 0

    def total_a_pagar(self):
        return self.monto_total + self.total_recargos()

    def total_pagado(self):
        return self.pagos.filter(estado="REGISTRADO").aggregate(t=models.Sum("importe"))["t"] or 0

    def saldo(self):
        if self.estado == "ANULADO":
            return 0
        return self.total_a_pagar() - self.total_pagado()

    def todos_recibidos(self):
        """True si ya se devolvieron todos los vehículos del contrato."""
        return self.detalles.exists() and self.recepciones.count() == self.detalles.count()


class DetalleContrato(models.Model):
    """Detalle del contrato: un renglón por cada vehículo alquilado."""

    id_detalle = models.AutoField(db_column="ID_DETALLE", primary_key=True)
    id_contrato = models.ForeignKey(ContratoAlquiler, models.PROTECT, db_column="ID_CONTRATO", related_name="detalles")
    id_vehiculo = models.ForeignKey(Vehiculo, models.PROTECT, db_column="ID_VEHICULO", related_name="detalles_contrato")
    tarifa_diaria = models.DecimalField(db_column="TARIFA_DIARIA", max_digits=10, decimal_places=2)
    cantidad_dias = models.PositiveIntegerField(db_column="CANTIDAD_DIAS")
    subtotal = models.DecimalField(db_column="SUBTOTAL", max_digits=12, decimal_places=2)

    class Meta:
        managed = True
        db_table = "detalle_contrato"
        constraints = [
            models.UniqueConstraint(fields=["id_contrato", "id_vehiculo"], name="uq_detalle_contrato_vehiculo"),
        ]

    def __str__(self):
        return f"{self.id_contrato} - {self.id_vehiculo}"


NIVELES_COMBUSTIBLE = [
    ("LLENO", "Lleno"),
    ("3/4", "3/4"),
    ("1/2", "1/2"),
    ("1/4", "1/4"),
    ("RESERVA", "Reserva"),
]
# Fracción del tanque que representa cada nivel (la reserva se toma como 1/8 de tanque).
FRACCION_COMBUSTIBLE = {
    "LLENO": Decimal("1"),
    "3/4": Decimal("0.75"),
    "1/2": Decimal("0.5"),
    "1/4": Decimal("0.25"),
    "RESERVA": Decimal("0.125"),
}


class Entrega(models.Model):
    """Entrega de un vehículo del contrato al cliente (salida). Un registro por vehículo:
    un contrato con 2 vehículos tiene 2 entregas. El cliente es el del contrato."""

    id_entrega = models.AutoField(db_column="ID_ENTREGA", primary_key=True)
    id_contrato = models.ForeignKey(ContratoAlquiler, models.PROTECT, db_column="ID_CONTRATO", related_name="entregas")
    id_vehiculo = models.ForeignKey(Vehiculo, models.PROTECT, db_column="ID_VEHICULO", related_name="entregas")
    id_empleado = models.ForeignKey(Empleado, models.PROTECT, db_column="ID_EMPLEADO", related_name="entregas")
    fecha_entrega = models.DateTimeField(db_column="FECHA_ENTREGA", default=timezone.now)
    kilometraje = models.PositiveIntegerField(db_column="KILOMETRAJE")
    nivel_combustible = models.CharField(db_column="NIVEL_COMBUSTIBLE", max_length=20, choices=NIVELES_COMBUSTIBLE)
    estado_vehiculo = models.CharField(db_column="ESTADO_VEHICULO", max_length=255)
    estado = models.CharField(db_column="ESTADO", max_length=15, default="REALIZADA")

    class Meta:
        managed = True
        db_table = "entrega"
        constraints = [
            models.UniqueConstraint(fields=["id_contrato", "id_vehiculo"], name="uq_entrega_contrato_vehiculo"),
        ]

    def __str__(self):
        return f"Entrega {self.id_entrega}"


class Recepcion(models.Model):
    """Recepción (devolución) de un vehículo entregado. Cuando se reciben todos los
    vehículos del contrato, el contrato pasa a Finalizado."""

    id_recepcion = models.AutoField(db_column="ID_RECEPCION", primary_key=True)
    id_contrato = models.ForeignKey(ContratoAlquiler, models.PROTECT, db_column="ID_CONTRATO", related_name="recepciones")
    id_vehiculo = models.ForeignKey(Vehiculo, models.PROTECT, db_column="ID_VEHICULO", related_name="recepciones")
    id_empleado = models.ForeignKey(Empleado, models.PROTECT, db_column="ID_EMPLEADO", related_name="recepciones")
    fecha_recepcion = models.DateTimeField(db_column="FECHA_RECEPCION", default=timezone.now)
    kilometraje = models.PositiveIntegerField(db_column="KILOMETRAJE")
    nivel_combustible = models.CharField(db_column="NIVEL_COMBUSTIBLE", max_length=20, choices=NIVELES_COMBUSTIBLE)
    estado_vehiculo = models.CharField(db_column="ESTADO_VEHICULO", max_length=255)
    informe_devolucion = models.TextField(db_column="INFORME_DEVOLUCION", blank=True, null=True)
    # Recargos de la devolución. IMPORTE_RECARGO = demora + combustible + otros cargos; el detalle
    # de cada uno (con su concepto) queda en cargo_contrato y suma al saldo del contrato.
    dias_demora = models.PositiveIntegerField(db_column="DIAS_DEMORA", default=0)
    litros_faltantes = models.DecimalField(db_column="LITROS_FALTANTES", max_digits=6, decimal_places=2, default=0)
    precio_litro = models.DecimalField(db_column="PRECIO_LITRO", max_digits=10, decimal_places=2, default=0)
    importe_combustible = models.DecimalField(db_column="IMPORTE_COMBUSTIBLE", max_digits=12, decimal_places=2, default=0)
    importe_recargo = models.DecimalField(db_column="IMPORTE_RECARGO", max_digits=12, decimal_places=2, default=0)
    estado = models.CharField(db_column="ESTADO", max_length=15, default="REALIZADA")

    class Meta:
        managed = True
        db_table = "recepcion"
        verbose_name = "recepción"
        verbose_name_plural = "recepciones"
        constraints = [
            models.UniqueConstraint(fields=["id_contrato", "id_vehiculo"], name="uq_recepcion_contrato_vehiculo"),
        ]

    def __str__(self):
        return f"Recepción {self.id_recepcion}"


class Mantenimiento(models.Model):
    """Orden de mantenimiento de un vehículo. Mientras está Pendiente el vehículo queda
    En mantenimiento (no se puede alquilar). Al finalizarla pasa al historial."""

    TIPO_MANTENIMIENTO = [
        ("PREVENTIVO", "Preventivo"),
        ("CORRECTIVO", "Correctivo"),
    ]
    ESTADO_MANTENIMIENTO = [
        ("PENDIENTE", "Pendiente"),
        ("FINALIZADO", "Finalizado"),
    ]

    id_mantenimiento = models.AutoField(db_column="ID_MANTENIMIENTO", primary_key=True)
    id_vehiculo = models.ForeignKey(Vehiculo, models.PROTECT, db_column="ID_VEHICULO", related_name="mantenimientos")
    id_empleado = models.ForeignKey(Empleado, models.PROTECT, db_column="ID_EMPLEADO", related_name="mantenimientos")
    # Si nace de una devolución con fallas, queda ligado a esa recepción.
    id_recepcion = models.ForeignKey(
        Recepcion, models.PROTECT, db_column="ID_RECEPCION", related_name="mantenimientos", blank=True, null=True
    )
    tipo_mantenimiento = models.CharField(db_column="TIPO_MANTENIMIENTO", max_length=15, choices=TIPO_MANTENIMIENTO)
    fecha_mantenimiento = models.DateField(db_column="FECHA_MANTENIMIENTO")
    reporte_falla = models.TextField(db_column="REPORTE_FALLA", blank=True, null=True)
    plan_mantenimiento = models.TextField(db_column="PLAN_MANTENIMIENTO", blank=True, null=True)
    descripcion = models.TextField(db_column="DESCRIPCION", blank=True, null=True)
    costo = models.DecimalField(db_column="COSTO", max_digits=12, decimal_places=2, default=0)
    # Motivo del pago del mantenimiento, p. ej. "Pago por luz de giro quemada".
    concepto_pago = models.CharField(db_column="CONCEPTO_PAGO", max_length=255, blank=True, null=True)
    fecha_finalizacion = models.DateTimeField(db_column="FECHA_FINALIZACION", blank=True, null=True)
    estado = models.CharField(db_column="ESTADO", max_length=15, choices=ESTADO_MANTENIMIENTO, default="PENDIENTE")

    class Meta:
        managed = True
        db_table = "mantenimiento"
        ordering = ["-fecha_mantenimiento", "-id_mantenimiento"]

    def __str__(self):
        return f"Mantenimiento {self.id_mantenimiento} - {self.id_vehiculo}"


class HistorialMantenimiento(models.Model):
    id_historial = models.AutoField(db_column="ID_HISTORIAL", primary_key=True)
    id_vehiculo = models.ForeignKey(Vehiculo, models.PROTECT, db_column="ID_VEHICULO", related_name="historial")
    # Relación 1:1: cada mantenimiento se registra una vez en el historial.
    id_mantenimiento = models.OneToOneField(Mantenimiento, models.PROTECT, db_column="ID_MANTENIMIENTO", related_name="historial")
    fecha = models.DateField(db_column="FECHA")
    detalle = models.TextField(db_column="DETALLE", blank=True, null=True)

    class Meta:
        managed = True
        db_table = "historial_mantenimiento"
        verbose_name = "historial de mantenimiento"
        verbose_name_plural = "historial de mantenimiento"

    def __str__(self):
        return f"Historial {self.id_historial}"


class CargoContrato(models.Model):
    """Cargo extra de un contrato, con su concepto: recargo por demora, combustible faltante,
    mantenimiento cobrado al cliente (p. ej. "Pago por luz de giro quemada") u otros.
    Suma al total a pagar y al saldo del contrato, y se muestra en el detalle, el comprobante y los reportes."""

    TIPO_CARGO = [
        ("DEMORA", "Recargo por demora"),
        ("COMBUSTIBLE", "Combustible faltante"),
        ("MANTENIMIENTO", "Mantenimiento"),
        ("OTRO", "Otros cargos"),
    ]

    id_cargo = models.AutoField(db_column="ID_CARGO", primary_key=True)
    id_contrato = models.ForeignKey(ContratoAlquiler, models.PROTECT, db_column="ID_CONTRATO", related_name="cargos")
    id_vehiculo = models.ForeignKey(Vehiculo, models.PROTECT, db_column="ID_VEHICULO", related_name="cargos", blank=True, null=True)
    id_recepcion = models.ForeignKey(Recepcion, models.PROTECT, db_column="ID_RECEPCION", related_name="cargos", blank=True, null=True)
    id_mantenimiento = models.ForeignKey(
        Mantenimiento, models.PROTECT, db_column="ID_MANTENIMIENTO", related_name="cargos", blank=True, null=True
    )
    id_empleado = models.ForeignKey(Empleado, models.PROTECT, db_column="ID_EMPLEADO", related_name="cargos")
    tipo_cargo = models.CharField(db_column="TIPO_CARGO", max_length=15, choices=TIPO_CARGO)
    concepto = models.CharField(db_column="CONCEPTO", max_length=255)
    cantidad = models.DecimalField(db_column="CANTIDAD", max_digits=10, decimal_places=2, default=1)
    precio_unitario = models.DecimalField(db_column="PRECIO_UNITARIO", max_digits=12, decimal_places=2)
    importe = models.DecimalField(db_column="IMPORTE", max_digits=12, decimal_places=2)
    fecha_cargo = models.DateTimeField(db_column="FECHA_CARGO", default=timezone.now)

    class Meta:
        managed = True
        db_table = "cargo_contrato"
        ordering = ["fecha_cargo", "id_cargo"]
        verbose_name = "cargo del contrato"
        verbose_name_plural = "cargos del contrato"

    def __str__(self):
        return f"{self.concepto} - ${self.importe}"
