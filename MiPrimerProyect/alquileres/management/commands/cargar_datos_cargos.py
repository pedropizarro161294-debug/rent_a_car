# Uso: python manage.py cargar_datos_cargos
#
# Devolución del profesor: carga casos de ejemplo para ver funcionando el cargo por
# combustible y el motivo de los pagos de mantenimiento, SIN borrar nada de la base:
#   - capacidad del tanque de cada vehículo según su categoría (si sigue en 50 L);
#   - alquileres ya devueltos con distintos niveles de tanque (3/4, 1/2, 1/4, reserva),
#     uno con demora y uno que vuelve lleno (sin cargo);
#   - mantenimientos con su motivo: "Pago por luz de giro izquierda quemada" (cobrado al
#     cliente y pagado), "Pago por espejo retrovisor derecho roto" (cobrado, pendiente de
#     pago), y otros pagados por la empresa;
#   - para mostrar en vivo: un alquiler vencido ayer listo para "Recibir" (con demora y
#     combustible) y un mantenimiento pendiente de una devolución listo para finalizar y
#     cobrarle al cliente.
# Usa los mismos cálculos que el sistema (calcular_cargo_combustible, precio por litro de
# configuracion, recargo por demora). Se puede ejecutar una sola vez.
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from alquileres.servicios import (
    reabrir_finalizados_con_saldo,
    calcular_cargo_combustible, calcular_importes, calcular_recargo_demora, litros, pesos, precio_litro_combustible,
    redondear, ultimo_kilometraje,
)
from mantenimiento.servicios import concepto_por_defecto
from miprimerapp.models import (
    CargoContrato, Cliente, ContratoAlquiler, DetalleContrato, Empleado, Entrega, HistorialMantenimiento,
    Mantenimiento, Pago, Recepcion, Vehiculo,
)

# Observación de los alquileres que carga este comando (se ve en el detalle y el comprobante).
MARCA = "Devolver el vehículo con el mismo nivel de combustible con que se retiró."
TANQUE_POR_CATEGORIA = {"Económico": 45, "Sedán": 55, "Camioneta 4x4": 80}
CLIENTES = [
    ("90100001", "Ríos", "Marcelo"), ("90100002", "Sosa", "Valeria"), ("90100003", "Medina", "Hernán"),
    ("90100004", "Luna", "Paula"),
]

# (días atrás que se retiró, días de alquiler, días de demora, nivel al volver, falla, costo, motivo, ¿cobrar?, ¿pagado?)
HISTORIA = [
    (80, 3, 0, "1/2", None, None, None, False, True),
    (70, 4, 2, "1/4", None, None, None, False, True),
    (60, 2, 0, "3/4", None, None, None, False, True),
    (50, 3, 0, "LLENO", None, None, None, False, True),
    (42, 5, 0, "RESERVA", None, None, None, False, True),
    (35, 3, 0, "LLENO", "Luz de giro izquierda quemada", 15000, "Pago por luz de giro izquierda quemada", True, True),
    (28, 2, 1, "1/2", "Espejo retrovisor derecho roto", 42000, "Pago por espejo retrovisor derecho roto", True, False),
    (21, 3, 0, "3/4", "Ruido en los frenos delanteros", 68000, "Pago por cambio de pastillas de freno", False, True),
]


class Command(BaseCommand):
    help = "Carga casos de ejemplo de cargo por combustible y motivo de los pagos de mantenimiento (no borra nada)."

    def handle(self, *args, **options):
        if self.cargados().exists():
            raise CommandError("Los datos de ejemplo de cargos ya están cargados.")
        if not Vehiculo.objects.filter(estado="ACTIVO").exists():
            call_command("cargar_datos_ejemplo", stdout=self.stdout)
        self.empleado = (
            Empleado.objects.filter(activo="SI", id_perfil__nombre_perfil="Administrador").order_by("pk").first()
            or Empleado.objects.order_by("pk").first()
        )
        if self.empleado is None:
            raise CommandError("No hay empleados: creá uno antes (python manage.py crear_admin o desde el sistema).")
        self.hoy = timezone.localdate()
        self.precio = precio_litro_combustible()
        with transaction.atomic():
            self.capacidades()
            self.clientes = [
                Cliente.objects.get_or_create(dni=dni, defaults={"apellido": ape, "nombre": nom, "estado": "ACTIVO"})[0]
                for dni, ape, nom in CLIENTES
            ]
            usados = set()
            for i, caso in enumerate(HISTORIA):
                self.caso_historico(i, *caso, usados=usados)
            self.para_recibir_en_vivo(usados)
            self.para_finalizar_en_vivo(usados)
            # Regla: no queda finalizado un alquiler con saldo deudor.
            reabrir_finalizados_con_saldo()
        cargos = CargoContrato.objects.filter(id_contrato__in=self.cargados())
        self.stdout.write(self.style.SUCCESS(
            f"Listo: {self.cargados().count()} alquileres de ejemplo, "
            f"{cargos.filter(tipo_cargo='COMBUSTIBLE').count()} cargos por combustible, "
            f"{cargos.filter(tipo_cargo='MANTENIMIENTO').count()} mantenimientos cobrados al cliente. "
            f"Precio por litro usado: ${pesos(self.precio)}."
        ))

    # ------------------------------------------------------------ preparación
    def cargados(self):
        """Alquileres que cargó este comando: los de sus clientes con su observación."""
        return ContratoAlquiler.objects.filter(condiciones=MARCA, id_cliente__dni__in=[dni for dni, _, _ in CLIENTES])

    def capacidades(self):
        for vehiculo in Vehiculo.objects.select_related("id_categoria").filter(capacidad_tanque=50):
            litros_tanque = TANQUE_POR_CATEGORIA.get(vehiculo.id_categoria.nombre_categoria)
            if litros_tanque:
                Vehiculo.objects.filter(pk=vehiculo.pk).update(capacidad_tanque=litros_tanque)

    def momento(self, dia, hora):
        return timezone.make_aware(datetime.combine(dia, time(hora, 15)))

    def vehiculo_libre(self, inicio, fin, usados, disponible_hoy=False):
        """Vehículo activo sin otro alquiler que se superponga con el período."""
        ocupados = DetalleContrato.objects.exclude(id_contrato__estado="ANULADO").filter(
            Q(id_contrato__fecha_inicio__lte=fin) & Q(id_contrato__fecha_fin__gte=inicio)
        ).values_list("id_vehiculo", flat=True)
        candidatos = Vehiculo.objects.select_related("id_categoria").filter(estado="ACTIVO").exclude(pk__in=ocupados).exclude(pk__in=usados)
        if disponible_hoy:
            candidatos = candidatos.filter(estado_operativo="DISPONIBLE").exclude(mantenimientos__estado="PENDIENTE")
        vehiculo = candidatos.order_by("pk").first()
        if vehiculo is None:
            vehiculo = self.vehiculo_nuevo()
        usados.add(vehiculo.pk)
        return vehiculo

    def vehiculo_nuevo(self):
        """Si toda la flota está ocupada, se agrega un vehículo más."""
        from miprimerapp.models import CategoriaVehiculo

        categoria = CategoriaVehiculo.objects.filter(estado="ACTIVO").order_by("tarifa").first()
        n = Vehiculo.objects.filter(patente__startswith="PR").count() + 1
        return Vehiculo.objects.create(
            patente=f"PR{n:03d}XX", marca="Fiat", modelo="Cronos 1.3", id_categoria=categoria,
            capacidad_tanque=TANQUE_POR_CATEGORIA.get(categoria.nombre_categoria, 50),
        )

    # ------------------------------------------------------------ operaciones
    def contrato(self, vehiculo, cliente, inicio, fin, estado):
        dias = max((fin - inicio).days, 1)
        importes = calcular_importes([vehiculo.id_categoria.tarifa], dias, 0)
        contrato = ContratoAlquiler.objects.create(
            id_cliente=cliente, id_empleado=self.empleado, fecha_contrato=self.momento(inicio - timedelta(days=2), 11),
            fecha_inicio=inicio, fecha_fin=fin, cantidad_dias=dias, subtotal=importes["subtotal"], porcentaje_descuento=0,
            importe_descuento=importes["importe_descuento"], importe_iva=importes["importe_iva"],
            monto_total=importes["monto_total"], estado=estado, condiciones=MARCA,
        )
        contrato.numero_contrato = f"A-{contrato.pk:08d}"
        contrato.save(update_fields=["numero_contrato"])
        DetalleContrato.objects.create(
            id_contrato=contrato, id_vehiculo=vehiculo, tarifa_diaria=vehiculo.id_categoria.tarifa,
            cantidad_dias=dias, subtotal=importes["renglones"][0],
        )
        self.pagar(contrato, contrato.monto_total, contrato.fecha_contrato + timedelta(minutes=10), f"Alquiler {contrato.numero_contrato}")
        return contrato

    def pagar(self, contrato, importe, cuando, concepto):
        Pago.objects.create(
            id_contrato=contrato, id_empleado=self.empleado, importe=redondear(importe), medio_pago="EFECTIVO",
            fecha_pago=cuando, estado="REGISTRADO", concepto=concepto[:255],
        )

    def entregar(self, contrato, vehiculo):
        km = ultimo_kilometraje(vehiculo) or 20000
        Entrega.objects.create(
            id_contrato=contrato, id_vehiculo=vehiculo, id_empleado=self.empleado,
            fecha_entrega=self.momento(contrato.fecha_inicio, 9), kilometraje=km, nivel_combustible="LLENO",
            estado_vehiculo="Sin daños",
        )
        return km

    def cargo(self, recepcion, tipo, concepto, cantidad, precio, importe, mantenimiento=None, cuando=None):
        return CargoContrato.objects.create(
            id_contrato=recepcion.id_contrato, id_vehiculo=recepcion.id_vehiculo, id_recepcion=recepcion,
            id_mantenimiento=mantenimiento, id_empleado=self.empleado, tipo_cargo=tipo, concepto=concepto[:255],
            cantidad=cantidad, precio_unitario=precio, importe=importe, fecha_cargo=cuando or recepcion.fecha_recepcion,
        )

    def recibir(self, contrato, vehiculo, km_salida, dia, nivel, falla):
        detalle = contrato.detalles.get()
        demora = max((dia - contrato.fecha_fin).days, 0)
        importe_demora = calcular_recargo_demora(detalle.tarifa_diaria, demora)
        faltan, combustible = calcular_cargo_combustible(vehiculo.capacidad_tanque, "LLENO", nivel, self.precio)
        recepcion = Recepcion.objects.create(
            id_contrato=contrato, id_vehiculo=vehiculo, id_empleado=self.empleado, fecha_recepcion=self.momento(dia, 17),
            kilometraje=km_salida + 180 * contrato.cantidad_dias, nivel_combustible=nivel,
            estado_vehiculo="Con observaciones" if falla else "Sin daños", informe_devolucion=falla,
            dias_demora=demora, litros_faltantes=faltan, precio_litro=self.precio,
            importe_combustible=combustible, importe_recargo=importe_demora + combustible,
        )
        conceptos = []
        if importe_demora:
            conceptos.append(self.cargo(
                recepcion, "DEMORA", f"Recargo por {demora} día{'s' if demora != 1 else ''} de demora ({vehiculo.patente})",
                demora, calcular_recargo_demora(detalle.tarifa_diaria, 1), importe_demora).concepto)
        if combustible:
            conceptos.append(self.cargo(
                recepcion, "COMBUSTIBLE",
                f"Cargo por combustible: {litros(faltan)} L faltantes (entregado lleno, devuelto {recepcion.get_nivel_combustible_display().lower()}) "
                f"a ${pesos(self.precio)}/L ({vehiculo.patente})", faltan, self.precio, combustible).concepto)
        return recepcion, conceptos

    def finalizar_mantenimiento(self, mantenimiento, dia, descripcion, costo, motivo, cobrar):
        mantenimiento.descripcion = descripcion
        mantenimiento.costo = Decimal(costo)
        mantenimiento.concepto_pago = motivo
        mantenimiento.estado = "FINALIZADO"
        mantenimiento.fecha_finalizacion = self.momento(dia, 16)
        mantenimiento.save()
        detalle = f"{mantenimiento.get_tipo_mantenimiento_display()}: {descripcion} - {motivo}: ${pesos(costo)}"
        cargo = None
        if cobrar:
            contrato = mantenimiento.id_recepcion.id_contrato
            detalle += f" (cobrado al cliente en el contrato {contrato.numero_contrato})"
            cargo = self.cargo(
                mantenimiento.id_recepcion, "MANTENIMIENTO", f"{motivo} ({mantenimiento.id_vehiculo.patente})", 1,
                Decimal(costo), Decimal(costo), mantenimiento=mantenimiento, cuando=mantenimiento.fecha_finalizacion,
            )
        HistorialMantenimiento.objects.create(
            id_vehiculo=mantenimiento.id_vehiculo, id_mantenimiento=mantenimiento, fecha=dia, detalle=detalle,
        )
        return cargo

    # ------------------------------------------------------------ casos
    def caso_historico(self, i, atras, dias, demora, nivel, falla, costo, motivo, cobrar, pagado, usados):
        inicio = self.hoy - timedelta(days=atras)
        fin = inicio + timedelta(days=dias)
        devolucion = fin + timedelta(days=demora)
        vehiculo = self.vehiculo_libre(inicio, devolucion, usados)
        contrato = self.contrato(vehiculo, self.clientes[i % len(self.clientes)], inicio, fin, "FINALIZADO")
        km = self.entregar(contrato, vehiculo)
        recepcion, conceptos = self.recibir(contrato, vehiculo, km, devolucion, nivel, falla)
        contrato.fecha_finalizacion = recepcion.fecha_recepcion
        contrato.save(update_fields=["fecha_finalizacion"])
        if conceptos:  # los cargos de la devolución se cobran en el momento
            self.pagar(contrato, recepcion.importe_recargo, recepcion.fecha_recepcion + timedelta(minutes=15), " + ".join(conceptos))
        if falla:
            mantenimiento = Mantenimiento.objects.create(
                id_vehiculo=vehiculo, id_empleado=self.empleado, id_recepcion=recepcion, tipo_mantenimiento="CORRECTIVO",
                fecha_mantenimiento=devolucion, reporte_falla=falla,
            )
            cargo = self.finalizar_mantenimiento(mantenimiento, devolucion + timedelta(days=2), f"Reparación: {falla.lower()}", costo, motivo, cobrar)
            if cargo and pagado:
                self.pagar(contrato, cargo.importe, cargo.fecha_cargo + timedelta(hours=1), motivo)
        # Un preventivo pagado por la empresa, para comparar en el panel de pagos.
        if i == 3:
            dia = devolucion + timedelta(days=1)
            mantenimiento = Mantenimiento.objects.create(
                id_vehiculo=vehiculo, id_empleado=self.empleado, tipo_mantenimiento="PREVENTIVO", fecha_mantenimiento=dia,
                plan_mantenimiento="Cambio de aceite y filtros",
            )
            self.finalizar_mantenimiento(mantenimiento, dia, "Cambio de aceite y filtros realizado", 95000,
                                         "Pago por cambio de aceite y filtros", False)

    def para_recibir_en_vivo(self, usados):
        """Alquiler en curso que venció ayer: al recibirlo se ven la demora y el combustible."""
        inicio, fin = self.hoy - timedelta(days=4), self.hoy - timedelta(days=1)
        vehiculo = self.vehiculo_libre(inicio, self.hoy, usados, disponible_hoy=True)
        contrato = self.contrato(vehiculo, self.clientes[0], inicio, fin, "EN_CURSO")
        self.entregar(contrato, vehiculo)
        Vehiculo.objects.filter(pk=vehiculo.pk).update(estado_operativo="ALQUILADO")
        self.stdout.write(f"Para mostrar la recepción: alquiler {contrato.numero_contrato}, vehículo {vehiculo.patente} (venció ayer).")

    def para_finalizar_en_vivo(self, usados):
        """Devolución de hoy con una falla: el mantenimiento queda pendiente para finalizarlo y cobrarlo."""
        inicio, fin = self.hoy - timedelta(days=3), self.hoy
        vehiculo = self.vehiculo_libre(inicio, fin, usados, disponible_hoy=True)
        contrato = self.contrato(vehiculo, self.clientes[1], inicio, fin, "FINALIZADO")
        km = self.entregar(contrato, vehiculo)
        recepcion, conceptos = self.recibir(contrato, vehiculo, km, self.hoy, "1/2", "Luz de stop trasera quemada")
        contrato.fecha_finalizacion = recepcion.fecha_recepcion
        contrato.save(update_fields=["fecha_finalizacion"])
        mantenimiento = Mantenimiento.objects.create(
            id_vehiculo=vehiculo, id_empleado=self.empleado, id_recepcion=recepcion, tipo_mantenimiento="CORRECTIVO",
            fecha_mantenimiento=self.hoy, reporte_falla="Luz de stop trasera quemada",
        )
        Vehiculo.objects.filter(pk=vehiculo.pk).update(estado_operativo="EN_MANTENIMIENTO")
        self.stdout.write(
            f"Para mostrar el cobro de un mantenimiento: orden {mantenimiento.pk} ({vehiculo.patente}), "
            f"motivo sugerido \"{concepto_por_defecto(mantenimiento)}\"."
        )
