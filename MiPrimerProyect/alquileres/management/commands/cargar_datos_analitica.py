# Uso: python manage.py cargar_datos_analitica [--meses 12] [--semilla 7]
#
# Parcial N.º 2: carga un historial de ejemplo para los reportes consolidados (M2), las
# alertas (M3) y el script de analítica (M1): clientes, más vehículos, y meses de
# alquileres con sus pagos, entregas, recepciones (algunas con demora y recargo) y
# mantenimientos con costo.
#
# Los datos respetan las reglas del sistema (un vehículo no se alquila dos veces a la
# vez, la entrega exige el saldo en cero, etc.) y dejan situaciones para las alertas:
# un alquiler vencido sin devolver, alquileres por retirar con saldo y un vehículo
# demorado en mantenimiento. Es carga de ejemplo: no pasa por el log de auditoría.
# Solo se puede ejecutar una vez (los clientes de ejemplo tienen DNI 90000001 en adelante).
import random
from datetime import datetime, time, timedelta
from decimal import Decimal

from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from alquileres.servicios import (
    reabrir_finalizados_con_saldo,
    PRECIO_LITRO_POR_DEFECTO, calcular_cargo_combustible, calcular_importes, calcular_recargo_demora, litros, redondear,
)
from miprimerapp.models import (
    CargoContrato, CategoriaVehiculo, Cliente, ContratoAlquiler, DetalleContrato, Empleado, Entrega, HistorialMantenimiento,
    Mantenimiento, Pago, Recepcion, Vehiculo,
)
from usuarios.models import Perfil
from usuarios.seguridad import generar_clave_temporal

NOMBRES = ["Lucía", "Martín", "Sofía", "Juan", "Valentina", "Diego", "Camila", "Santiago", "Florencia", "Matías",
           "Julieta", "Nicolás", "Agustina", "Facundo", "Micaela", "Tomás", "Rocío", "Gonzalo", "Carla", "Federico",
           "Paula", "Joaquín", "Brenda", "Lautaro", "Daniela"]
APELLIDOS = ["González", "Rodríguez", "Gómez", "Fernández", "López", "Díaz", "Martínez", "Pérez", "García", "Sánchez",
             "Romero", "Sosa", "Álvarez", "Torres", "Ruiz", "Ramírez", "Flores", "Acosta", "Benítez", "Medina",
             "Herrera", "Suárez", "Aguirre", "Giménez", "Gutiérrez"]
VEHICULOS = [
    ("AA101BC", "Fiat", "Cronos 1.3", "Económico"), ("AB202CD", "Volkswagen", "Gol Trend", "Económico"),
    ("AC303DE", "Renault", "Kwid", "Económico"), ("AD404EF", "Toyota", "Corolla 2.0 CVT", "Sedán"),
    ("AE505FG", "Peugeot", "408 1.6", "Sedán"), ("AF606GH", "Chevrolet", "Cruze 1.4T", "Sedán"),
    ("AG707HJ", "Ford", "Ranger 3.2 4x4", "Camioneta 4x4"), ("AH808JK", "Volkswagen", "Amarok V6 4x4", "Camioneta 4x4"),
    ("AJ909KL", "Nissan", "Frontier 2.3 4x4", "Camioneta 4x4"),
]
# Temporada alta (vacaciones de verano e invierno): más alquileres y más largos.
TEMPORADA = {1: 1.7, 2: 1.5, 3: 1.0, 4: 0.9, 5: 0.8, 6: 0.9, 7: 1.5, 8: 0.9, 9: 0.9, 10: 1.0, 11: 1.0, 12: 1.3}
FALLAS = ["Ruido en el tren delantero", "Golpe en paragolpes trasero", "Testigo de motor encendido",
          "Pinchadura y llanta dañada", "Frenos con desgaste irregular", "Falla del aire acondicionado"]


class Command(BaseCommand):
    help = "Carga un historial de alquileres, pagos y mantenimientos de ejemplo para reportes, alertas y analítica."

    def add_arguments(self, parser):
        parser.add_argument("--meses", type=int, default=12, help="Meses de historial (por defecto 12)")
        parser.add_argument("--semilla", type=int, default=7, help="Semilla aleatoria (mismos datos en cada carga)")

    def handle(self, *args, meses, semilla, **options):
        if Cliente.objects.filter(dni="90000001").exists():
            raise CommandError("Los datos de ejemplo ya están cargados (existe el cliente DNI 90000001).")
        self.rnd = random.Random(semilla)
        call_command("cargar_datos_ejemplo", stdout=self.stdout)
        with transaction.atomic():
            self.preparar(meses)
            for vehiculo in self.vehiculos:
                self.historial_vehiculo(vehiculo)
            self.situaciones_para_alertas()
            # Regla: no queda finalizado un alquiler con saldo deudor.
            reabrir_finalizados_con_saldo()
        self.stdout.write(self.style.SUCCESS(
            f"Listo: {ContratoAlquiler.objects.count()} alquileres, {Pago.objects.count()} pagos, "
            f"{Recepcion.objects.count()} devoluciones y {Mantenimiento.objects.count()} mantenimientos en la base."
        ))

    # ------------------------------------------------------------ preparación
    def preparar(self, meses):
        self.hoy = timezone.localdate()
        self.inicio = self.hoy - timedelta(days=int(meses * 30.5))
        categorias = {c.nombre_categoria: c for c in CategoriaVehiculo.objects.all()}
        for patente, marca, modelo, categoria in VEHICULOS:
            Vehiculo.objects.get_or_create(
                patente=patente, defaults={"marca": marca, "modelo": modelo, "id_categoria": categorias[categoria]}
            )
        self.vehiculos = list(
            Vehiculo.objects.filter(estado="ACTIVO", estado_operativo="DISPONIBLE").select_related("id_categoria").order_by("pk")
        )
        self.clientes = []
        for i, (nombre, apellido) in enumerate(zip(NOMBRES, APELLIDOS), start=1):
            self.clientes.append(Cliente.objects.create(
                dni=f"{90000000 + i}", nombre=nombre, apellido=apellido, domicilio=f"Calle {100 + i * 7}, Salta",
                correo_electronico=f"cliente{i}@ejemplo.com",
            ))
        # Algunos clientes alquilan mucho más que otros (para el ranking y la concentración).
        self.peso_clientes = [self.rnd.lognormvariate(0, 0.7) for _ in self.clientes]
        self.empleados = list(Empleado.objects.filter(activo="SI", id_perfil__isnull=False))
        if not self.empleados:
            perfil = Perfil.objects.get(nombre_perfil="Empleado")
            demo = Empleado(dni="90999999", nombre="Operador", apellido="Demo", fecha_alta=self.hoy, id_perfil=perfil)
            clave = generar_clave_temporal()
            demo.set_clave(clave, debe_cambiar=True)
            demo.save()
            self.stdout.write(f"Se creó el empleado {demo.nombre_usuario} (clave temporal {clave}).")
            self.empleados = [demo]
        self.km = {v.pk: self.rnd.randint(8000, 45000) for v in self.vehiculos}

    def momento(self, dia, *, horas=None):
        """Fecha y hora de una operación: más movimiento a la mañana y a la tarde, sábados a la mañana."""
        if horas is None:
            if dia.weekday() == 6:
                horas = [10, 11, 12]
            elif dia.weekday() == 5:
                horas = [9, 9, 10, 10, 11, 11, 12, 13]
            else:
                horas = [8, 9, 9, 10, 10, 10, 11, 11, 12, 13, 15, 16, 17, 17, 18, 18, 19]
        hora = self.rnd.choice(horas)
        return timezone.make_aware(datetime.combine(dia, time(hora, self.rnd.randint(0, 59))))

    def empleado(self):
        return self.rnd.choice(self.empleados)

    # ------------------------------------------------------------ alta de operaciones
    def crear_contrato(self, vehiculo, inicio, fin, estado):
        dias = max((fin - inicio).days, 1)
        descuento = self.rnd.choice([0, 0, 0, 0, 5, 10]) if dias < 7 else self.rnd.choice([5, 10, 15])
        importes = calcular_importes([vehiculo.id_categoria.tarifa], dias, descuento)
        anticipacion = self.rnd.choice([0, 1, 1, 2, 3, 5, 7, 10, 15])
        dia = max(inicio - timedelta(days=anticipacion), self.inicio)
        if dia.weekday() == 6 and self.rnd.random() < 0.8:
            # Los domingos la oficina atiende poco: la mayoría reserva el sábado o el lunes.
            dia += timedelta(days=-1 if self.rnd.random() < 0.4 else 1)
        fecha = min(self.momento(dia), timezone.now())
        contrato = ContratoAlquiler.objects.create(
            id_cliente=self.rnd.choices(self.clientes, weights=self.peso_clientes)[0], id_empleado=self.empleado(),
            fecha_contrato=fecha, fecha_inicio=inicio, fecha_fin=fin, cantidad_dias=dias,
            subtotal=importes["subtotal"], porcentaje_descuento=descuento, importe_descuento=importes["importe_descuento"],
            importe_iva=importes["importe_iva"], monto_total=importes["monto_total"], estado=estado,
        )
        contrato.numero_contrato = f"A-{contrato.pk:08d}"
        contrato.save(update_fields=["numero_contrato"])
        DetalleContrato.objects.create(
            id_contrato=contrato, id_vehiculo=vehiculo, tarifa_diaria=vehiculo.id_categoria.tarifa,
            cantidad_dias=dias, subtotal=importes["renglones"][0],
        )
        return contrato

    def pagar(self, contrato, importe, cuando, estado="REGISTRADO", concepto=None):
        medio = self.rnd.choices(["EFECTIVO", "TARJETA", "TRANSFERENCIA"], weights=[3, 5, 4])[0]
        return Pago.objects.create(
            id_contrato=contrato, id_empleado=self.empleado(), importe=redondear(importe), medio_pago=medio,
            datos_tarjeta=f"{self.rnd.randint(0, 9999):04d}" if medio == "TARJETA" else None,
            comprobante_bancario=f"TRF-{self.rnd.randint(100000, 999999)}" if medio == "TRANSFERENCIA" else None,
            fecha_pago=cuando, estado=estado, concepto=concepto or f"Alquiler {contrato.numero_contrato}",
        )

    def pagar_alquiler(self, contrato, completo=True):
        """Seña al registrar y saldo antes del retiro (o pago total de una vez)."""
        total = contrato.monto_total
        if self.rnd.random() < 0.45 and contrato.fecha_contrato.date() < contrato.fecha_inicio:
            sena = redondear(total * Decimal(self.rnd.choice([20, 30, 50])) / 100)
            self.pagar(contrato, sena, contrato.fecha_contrato + timedelta(minutes=5))
            if completo:
                self.pagar(contrato, total - sena, self.momento(contrato.fecha_inicio, horas=[8, 9, 10]))
        elif completo:
            self.pagar(contrato, total, contrato.fecha_contrato + timedelta(minutes=5))

    def entregar(self, contrato, vehiculo):
        Entrega.objects.create(
            id_contrato=contrato, id_vehiculo=vehiculo, id_empleado=self.empleado(),
            fecha_entrega=self.momento(contrato.fecha_inicio, horas=[9, 10, 11]), kilometraje=self.km[vehiculo.pk],
            nivel_combustible="LLENO", estado_vehiculo="Sin observaciones",
        )

    def recibir(self, contrato, vehiculo, dia, falla=None):
        demora = max((dia - contrato.fecha_fin).days, 0)
        self.km[vehiculo.pk] += (contrato.cantidad_dias + demora) * self.rnd.randint(90, 320)
        demora_importe = calcular_recargo_demora(vehiculo.id_categoria.tarifa, demora) if demora else Decimal("0")
        # La mayoría vuelve con el tanque lleno; algunos con menos y se cobra el combustible faltante.
        nivel = self.rnd.choices(["LLENO", "3/4", "1/2", "1/4"], weights=[88, 6, 4, 2])[0]
        litros_faltantes, combustible = calcular_cargo_combustible(vehiculo.capacidad_tanque, "LLENO", nivel, PRECIO_LITRO_POR_DEFECTO)
        recargo = demora_importe + combustible
        recepcion = Recepcion.objects.create(
            id_contrato=contrato, id_vehiculo=vehiculo, id_empleado=self.empleado(),
            fecha_recepcion=self.momento(dia, horas=[10, 12, 16, 17, 18, 19]), kilometraje=self.km[vehiculo.pk],
            nivel_combustible=nivel,
            estado_vehiculo="Con observaciones" if falla else "Sin observaciones", informe_devolucion=falla,
            dias_demora=demora, litros_faltantes=litros_faltantes, precio_litro=PRECIO_LITRO_POR_DEFECTO,
            importe_combustible=combustible, importe_recargo=recargo,
        )
        conceptos = []
        if demora_importe:
            conceptos.append(self.cargo(recepcion, "DEMORA", f"Recargo por {demora} día(s) de demora ({vehiculo.patente})",
                                        demora, calcular_recargo_demora(vehiculo.id_categoria.tarifa, 1), demora_importe))
        if combustible:
            conceptos.append(self.cargo(recepcion, "COMBUSTIBLE",
                                        f"Cargo por combustible: {litros(litros_faltantes)} L faltantes (devuelto {nivel}) ({vehiculo.patente})",
                                        litros_faltantes, PRECIO_LITRO_POR_DEFECTO, combustible))
        contrato.estado = "FINALIZADO"
        contrato.fecha_finalizacion = recepcion.fecha_recepcion
        contrato.save(update_fields=["estado", "fecha_finalizacion"])
        if recargo and (self.rnd.random() < 0.85 or dia < self.hoy - timedelta(days=200)):
            self.pagar(contrato, recargo, recepcion.fecha_recepcion + timedelta(minutes=10), concepto=" + ".join(conceptos))
        return recepcion

    def cargo(self, recepcion, tipo, concepto, cantidad, precio, importe):
        CargoContrato.objects.create(
            id_contrato=recepcion.id_contrato, id_vehiculo=recepcion.id_vehiculo, id_recepcion=recepcion,
            id_empleado=recepcion.id_empleado, tipo_cargo=tipo, concepto=concepto, cantidad=cantidad,
            precio_unitario=precio, importe=importe, fecha_cargo=recepcion.fecha_recepcion,
        )
        return concepto

    def mantenimiento(self, vehiculo, tipo, dia, dias_taller, recepcion=None, falla=None):
        mant = Mantenimiento.objects.create(
            id_vehiculo=vehiculo, id_empleado=self.empleado(), id_recepcion=recepcion, tipo_mantenimiento=tipo,
            fecha_mantenimiento=dia, reporte_falla=falla,
            plan_mantenimiento="Service de 10.000 km: aceite, filtros y revisión general" if tipo == "PREVENTIVO" else None,
        )
        fin = dia + timedelta(days=dias_taller)
        if fin < self.hoy:
            costo = self.rnd.randint(60, 160) * 1000 if tipo == "PREVENTIVO" else self.rnd.randint(90, 650) * 1000
            if vehiculo.id_categoria.nombre_categoria == "Camioneta 4x4":
                costo = int(costo * 1.6)
            mant.descripcion = "Service completo realizado" if tipo == "PREVENTIVO" else f"Reparación: {falla}"
            mant.costo = Decimal(costo)
            mant.concepto_pago = "Pago por service de 10.000 km" if tipo == "PREVENTIVO" else f"Pago por {falla[:1].lower()}{falla[1:]}"
            mant.estado = "FINALIZADO"
            mant.fecha_finalizacion = self.momento(fin, horas=[16, 17, 18])
            mant.save()
            # Parte de las fallas detectadas en la devolución se le cobran al cliente.
            if recepcion is not None and self.rnd.random() < 0.4:
                CargoContrato.objects.create(
                    id_contrato=recepcion.id_contrato, id_vehiculo=vehiculo, id_recepcion=recepcion, id_mantenimiento=mant,
                    id_empleado=mant.id_empleado, tipo_cargo="MANTENIMIENTO", concepto=f"{mant.concepto_pago} ({vehiculo.patente})",
                    cantidad=1, precio_unitario=mant.costo, importe=mant.costo, fecha_cargo=mant.fecha_finalizacion,
                )
                if self.rnd.random() < 0.85:
                    self.pagar(recepcion.id_contrato, mant.costo, mant.fecha_finalizacion + timedelta(hours=2), concepto=mant.concepto_pago)
            HistorialMantenimiento.objects.create(
                id_vehiculo=vehiculo, id_mantenimiento=mant, fecha=fin,
                detalle=f"{mant.get_tipo_mantenimiento_display()}: {mant.descripcion} - {mant.concepto_pago}: ${costo:,}".replace(",", "."),
            )
        return fin

    # ------------------------------------------------------------ historial por vehículo
    def historial_vehiculo(self, vehiculo):
        cursor = self.inicio + timedelta(days=self.rnd.randint(0, 6))
        es_4x4 = vehiculo.id_categoria.nombre_categoria == "Camioneta 4x4"
        ultimo_service = cursor
        while True:
            factor = TEMPORADA[cursor.month]
            cursor += timedelta(days=int(self.rnd.expovariate(factor / 3.2)))
            if cursor - ultimo_service > timedelta(days=self.rnd.randint(80, 110)) and cursor < self.hoy - timedelta(days=3):
                cursor = self.mantenimiento(vehiculo, "PREVENTIVO", cursor, self.rnd.randint(1, 2)) + timedelta(days=1)
                ultimo_service = cursor
                continue
            dias = max(1, int(self.rnd.gauss(6 if es_4x4 else 4, 2.5) * (1.3 if factor > 1.2 else 1)))
            inicio, fin = cursor, cursor + timedelta(days=dias)
            if fin >= self.hoy - timedelta(days=1):
                self.vehiculo_actual(vehiculo, inicio)
                return
            if self.rnd.random() < 0.06:  # anulado antes del retiro: se devuelve la seña
                contrato = self.crear_contrato(vehiculo, inicio, fin, "ANULADO")
                pago = self.pagar(contrato, contrato.monto_total * Decimal("0.3"), contrato.fecha_contrato + timedelta(minutes=5), estado="ANULADO")
                contrato.fecha_anulacion = pago.fecha_pago + timedelta(hours=self.rnd.randint(2, 48))
                contrato.motivo_anulacion = "El cliente canceló el viaje"
                contrato.id_empleado_anulacion = self.empleado()
                contrato.save()
                continue
            contrato = self.crear_contrato(vehiculo, inicio, fin, "CONFIRMADO")
            self.pagar_alquiler(contrato)
            self.entregar(contrato, vehiculo)
            devolucion = fin + timedelta(days=self.rnd.choice([1, 2, 3]) if self.rnd.random() < 0.1 else 0)
            falla = self.rnd.choice(FALLAS) if self.rnd.random() < 0.08 else None
            recepcion = self.recibir(contrato, vehiculo, devolucion, falla)
            cursor = devolucion
            if falla:
                cursor = self.mantenimiento(vehiculo, "CORRECTIVO", devolucion, self.rnd.randint(1, 5), recepcion, falla)

    def vehiculo_actual(self, vehiculo, inicio):
        """Cierra el historial dejando el vehículo como está hoy (alquilado o disponible)."""
        inicio = max(inicio, self.hoy - timedelta(days=2))
        if self.rnd.random() < 0.45:
            dias = self.rnd.randint(2, 7)
            estado = "EN_CURSO" if inicio <= self.hoy else "CONFIRMADO"  # ya retirado o por retirar
            contrato = self.crear_contrato(vehiculo, inicio, inicio + timedelta(days=dias), estado)
            self.pagar_alquiler(contrato)
            if estado == "EN_CURSO":
                self.entregar(contrato, vehiculo)
            vehiculo.estado_operativo = "ALQUILADO"
            vehiculo.save(update_fields=["estado_operativo"])

    # ------------------------------------------------------------ situaciones para las alertas
    def situaciones_para_alertas(self):
        libres = [v for v in Vehiculo.objects.filter(estado="ACTIVO", estado_operativo="DISPONIBLE").select_related("id_categoria").order_by("pk")]
        if len(libres) < 4:
            return
        # 1) Alquiler en curso que debía devolverse hace 3 días (regla "alquiler vencido").
        vencido = libres.pop(0)
        contrato = self.crear_contrato(vencido, self.hoy - timedelta(days=8), self.hoy - timedelta(days=3), "EN_CURSO")
        self.pagar_alquiler(contrato)
        self.entregar(contrato, vencido)
        # 2) y 3) Alquileres por retirar con saldo pendiente (regla "saldo pendiente").
        for dias_para_retiro in (1, 6):
            vehiculo = libres.pop(0)
            contrato = self.crear_contrato(
                vehiculo, self.hoy + timedelta(days=dias_para_retiro), self.hoy + timedelta(days=dias_para_retiro + 4), "CONFIRMADO"
            )
            contrato.fecha_contrato = self.momento(self.hoy - timedelta(days=1))
            contrato.save(update_fields=["fecha_contrato"])
            self.pagar(contrato, redondear(contrato.monto_total * Decimal("0.3")), contrato.fecha_contrato + timedelta(minutes=5))
        # Los vehículos de alquileres confirmados o en curso quedan alquilados (como al registrarlos).
        for detalle in DetalleContrato.objects.filter(id_contrato__estado__in=["CONFIRMADO", "EN_CURSO"]).select_related("id_vehiculo"):
            Vehiculo.objects.filter(pk=detalle.id_vehiculo_id).update(estado_operativo="ALQUILADO")
        # 4) Vehículo en mantenimiento correctivo hace 8 días (regla "mantenimiento demorado").
        taller = libres.pop(0)
        Mantenimiento.objects.create(
            id_vehiculo=taller, id_empleado=self.empleado(), tipo_mantenimiento="CORRECTIVO",
            fecha_mantenimiento=self.hoy - timedelta(days=8), reporte_falla="Caja de cambios: espera de repuesto",
        )
        taller.estado_operativo = "EN_MANTENIMIENTO"
        taller.save(update_fields=["estado_operativo"])
