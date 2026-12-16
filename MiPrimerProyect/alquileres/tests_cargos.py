"""Devolución del profesor: cargo por combustible faltante y motivo de cada pago/cargo."""
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.core.exceptions import ValidationError
from django.urls import reverse

from mantenimiento import servicios as mant
from miprimerapp.models import CargoContrato, ContratoAlquiler, HistorialMantenimiento, Mantenimiento
from notificaciones.models import Configuracion
from usuarios.tests import ingresar

from . import servicios
from .tests_circuito import ESTADO, CircuitoBase


class CalculoCombustibleTests(CircuitoBase):
    def test_litros_faltantes_por_nivel(self):
        precio = Decimal("3500")
        self.assertEqual(servicios.calcular_cargo_combustible(50, "LLENO", "1/2", precio), (Decimal("25.00"), Decimal("87500.00")))
        self.assertEqual(servicios.calcular_cargo_combustible(60, "LLENO", "3/4", precio), (Decimal("15.00"), Decimal("52500.00")))
        self.assertEqual(servicios.calcular_cargo_combustible(80, "LLENO", "RESERVA", precio), (Decimal("70.00"), Decimal("245000.00")))
        # Vuelve igual o con más de lo que salió: no se cobra.
        self.assertEqual(servicios.calcular_cargo_combustible(50, "LLENO", "LLENO", precio), (Decimal("0.00"), Decimal("0.00")))
        self.assertEqual(servicios.calcular_cargo_combustible(50, "1/2", "3/4", precio), (Decimal("0.00"), Decimal("0.00")))

    def test_precio_por_litro_configurable(self):
        self.assertEqual(servicios.precio_litro_combustible(), Decimal("3500.00"))  # cargado por la migración
        Configuracion.objects.filter(clave="combustible.precio_litro").update(valor="4200")
        self.assertEqual(servicios.precio_litro_combustible(), Decimal("4200.00"))


class DiferenciaCombustibleTests(CircuitoBase):
    """Salió / volvió / diferencia. Si vuelve con más, no se cobra ni se devuelve dinero."""

    def setUp(self):
        super().setUp()
        type(self.v1).objects.filter(pk=self.v1.pk).update(capacidad_tanque=80)
        type(self.v2).objects.filter(pk=self.v2.pk).update(capacidad_tanque=80)
        self.pagar()
        servicios.registrar_entrega(self.contrato, self.v1, usuario=self.empleado, **{**ESTADO, "nivel_combustible": "1/4"})
        self.entregar(self.v2)

    def test_vuelve_con_mas_sin_cargo_y_con_menos_se_cobra(self):
        self.recibir(self.v1, nivel_combustible="LLENO")  # 1/4 -> lleno: sobran 60 L
        self.recibir(self.v2, nivel_combustible="1/4")  # lleno -> 1/4: faltan 60 L x 3500
        self.assertEqual(CargoContrato.objects.get().importe, Decimal("210000.00"))
        self.assertEqual(self.contrato.saldo(), Decimal("210000.00"))
        filas = {r["vehiculo"].pk: r["combustible"] for r in servicios.vehiculos_del_contrato(self.contrato)}
        self.assertEqual(
            (filas[self.v1.pk]["salio"], filas[self.v1.pk]["volvio"], filas[self.v1.pk]["texto"], filas[self.v1.pk]["cargo"]),
            ("1/4", "Lleno", "Sobran 60 L", None),
        )
        self.assertEqual((filas[self.v2.pk]["texto"], filas[self.v2.pk]["cargo"]), ("Faltan 60 L", Decimal("210000.00")))
        ingresar(self.client, self.admin.nombre_usuario)
        r = self.client.get(reverse("alquileres:detalle", args=[self.contrato.pk]))
        self.assertContains(r, "Sobran 60 L")
        self.assertContains(r, "Faltan 60 L")
        # El comprobante muestra el combustible solo como cargo adicional.
        r = self.client.get(reverse("alquileres:comprobante", args=[self.contrato.pk]))
        self.assertNotContains(r, "Faltan 60 L")
        self.assertContains(r, "Cargo por combustible")

    def test_mismo_nivel_sin_diferencia(self):
        self.recibir(self.v1, nivel_combustible="1/4")
        fila = servicios.vehiculos_del_contrato(self.contrato)[0]["combustible"]
        self.assertEqual((fila["texto"], fila["cargo"]), ("Igual", None))
        self.assertIsNone(servicios.vehiculos_del_contrato(self.contrato)[1]["combustible"])  # todavía no volvió


class CargoCombustibleTests(CircuitoBase):
    def setUp(self):
        super().setUp()
        type(self.v1).objects.filter(pk=self.v1.pk).update(capacidad_tanque=50)
        self.pagar()
        self.entregar(self.v1)
        self.entregar(self.v2)

    def test_vuelve_con_medio_tanque_y_demora(self):
        un_dia_tarde = self.contrato.fecha_fin + timedelta(days=1)
        with mock.patch("django.utils.timezone.localdate", return_value=un_dia_tarde):
            recepcion = self.recibir(self.v1, nivel_combustible="1/2")
        # Demora: 10000 + IVA = 12100. Combustible: 25 L x 3500 = 87500.
        self.assertEqual((recepcion.litros_faltantes, recepcion.precio_litro), (Decimal("25.00"), Decimal("3500.00")))
        self.assertEqual(recepcion.importe_combustible, Decimal("87500.00"))
        self.assertEqual(recepcion.importe_recargo, Decimal("99600.00"))
        self.assertEqual(self.contrato.total_recargos(), Decimal("99600.00"))
        self.assertEqual(self.contrato.saldo(), Decimal("99600.00"))
        tipos = list(CargoContrato.objects.values_list("tipo_cargo", "importe"))
        self.assertEqual(tipos, [("DEMORA", Decimal("12100.00")), ("COMBUSTIBLE", Decimal("87500.00"))])
        combustible = CargoContrato.objects.get(tipo_cargo="COMBUSTIBLE")
        # Concepto corto: los litros y el precio van en cantidad y precio unitario.
        self.assertEqual(combustible.concepto, "Cargo por combustible")
        self.assertEqual((combustible.cantidad, combustible.precio_unitario), (Decimal("25.00"), Decimal("3500.00")))
        self.assertEqual(CargoContrato.objects.get(tipo_cargo="DEMORA").concepto, "Recargo por demora")

    def test_vuelve_lleno_no_hay_cargo(self):
        recepcion = self.recibir(self.v1)
        self.assertEqual(recepcion.importe_combustible, 0)
        self.assertFalse(CargoContrato.objects.exists())
        self.assertEqual(self.contrato.saldo(), 0)

    def test_otros_cargos_llevan_su_concepto(self):
        self.recibir(self.v1, otros_cargos=Decimal("8000"), concepto_otros_cargos="Limpieza de tapizado")
        cargo = CargoContrato.objects.get()
        self.assertEqual((cargo.tipo_cargo, cargo.importe), ("OTRO", Decimal("8000.00")))
        self.assertTrue(cargo.concepto.startswith("Limpieza de tapizado"))

    def test_pago_toma_el_concepto_de_lo_pendiente(self):
        self.recibir(self.v1, nivel_combustible="3/4")
        self.assertEqual(servicios.concepto_sugerido(self.contrato), "Cargos adicionales")
        pago = self.pagar()
        self.assertEqual(pago.concepto, "Cargos adicionales")
        self.assertEqual(self.contrato.saldo(), 0)
        # El primer pago fue el del alquiler.
        self.assertEqual(self.contrato.pagos.first().concepto, f"Alquiler {self.contrato.numero_contrato}")

    def test_aparece_en_detalle_comprobante_y_reportes(self):
        self.recibir(self.v1, nivel_combustible="1/4")  # 37,5 L x 3500 = 131250
        self.pagar(medio_pago="EFECTIVO")
        ingresar(self.client, self.admin.nombre_usuario)
        for url in (
            reverse("alquileres:detalle", args=[self.contrato.pk]),
            reverse("alquileres:comprobante", args=[self.contrato.pk]),
            reverse("reportes:cargos_adicionales"),  # el resumen de reportes solo muestra totales
        ):
            r = self.client.get(url)
            self.assertContains(r, "Cargo por combustible", msg_prefix=url)
            self.assertNotContains(r, "AB123CD)", msg_prefix=url)
            self.assertContains(r, "131.250,00", msg_prefix=url)
        r = self.client.get(reverse("reportes:cargos_adicionales") + "?tipo=COMBUSTIBLE&exportar=pdf")
        self.assertContains(r, "Cargos adicionales por concepto")
        self.assertContains(r, "Cobrado")

    def test_pantalla_de_recepcion_muestra_el_precio_por_litro(self):
        ingresar(self.client, self.empleado.nombre_usuario)
        url = reverse("alquileres:recibir", args=[self.contrato.pk, self.v1.pk])
        r = self.client.get(url)
        self.assertContains(r, "Combustible volvió")
        r = self.client.post(url, {**ESTADO, "kilometraje": 1300, "nivel_combustible": "1/2", "otros_cargos": "0"})
        self.assertRedirects(r, reverse("alquileres:detalle", args=[self.contrato.pk]))
        self.assertEqual(self.contrato.saldo(), Decimal("87500.00"))
        # Otros cargos sin concepto: la pantalla lo pide.
        url2 = reverse("alquileres:recibir", args=[self.contrato.pk, self.v2.pk])
        r = self.client.post(url2, {**ESTADO, "kilometraje": 1300, "otros_cargos": "5000"})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, "Indicá por qué se cobran los otros cargos.")


class MotivoPagoMantenimientoTests(CircuitoBase):
    def setUp(self):
        super().setUp()
        self.pagar()
        self.entregar(self.v1)
        self.recepcion = self.recibir(self.v1, informe_devolucion="Luz de giro izquierda quemada", requiere_mantenimiento=True)
        self.m = Mantenimiento.objects.get()

    def test_motivo_por_defecto_y_cobro_al_cliente(self):
        self.assertEqual(mant.concepto_por_defecto(self.m), "Luz de giro izquierda quemada")
        mant.finalizar_mantenimiento(
            self.m, descripcion="Cambio de lámpara", costo=Decimal("15000"), usuario=self.admin, cobrar_al_cliente=True,
        )
        self.m.refresh_from_db()
        self.assertEqual(self.m.concepto_pago, "Luz de giro izquierda quemada")
        cargo = CargoContrato.objects.get()
        self.assertEqual((cargo.tipo_cargo, cargo.importe, cargo.id_mantenimiento), ("MANTENIMIENTO", Decimal("15000.00"), self.m))
        self.assertEqual(self.contrato.saldo(), Decimal("15000.00"))
        self.assertIn("Luz de giro izquierda quemada", HistorialMantenimiento.objects.get().detalle)
        pago = self.pagar()
        self.assertEqual(pago.concepto, "Cargos adicionales")

    def test_cargo_de_mantenimiento_reabre_un_alquiler_finalizado(self):
        self.entregar(self.v2)
        self.recibir(self.v2)
        self.contrato.refresh_from_db()
        self.assertEqual(self.contrato.estado, "FINALIZADO")
        mant.finalizar_mantenimiento(
            self.m, descripcion="Cambio de lámpara", costo=Decimal("15000"), usuario=self.admin, cobrar_al_cliente=True,
        )
        self.contrato.refresh_from_db()
        self.assertEqual(self.contrato.estado, "EN_CURSO")
        self.pagar()
        self.contrato.refresh_from_db()
        self.assertEqual(self.contrato.estado, "FINALIZADO")

    def test_sin_cobrar_al_cliente_es_costo_de_la_empresa(self):
        mant.finalizar_mantenimiento(
            self.m, descripcion="Cambio de lámpara", costo=Decimal("15000"), usuario=self.admin,
            concepto_pago="Pago por luz de giro quemada",
        )
        self.assertFalse(CargoContrato.objects.exists())
        self.assertEqual(self.contrato.saldo(), 0)
        ingresar(self.client, self.admin.nombre_usuario)
        self.assertContains(self.client.get(reverse("mantenimiento:detalle", args=[self.m.pk])), "Pago por luz de giro quemada")
        # En el listado se muestra sin el "Pago por" del principio y dice quién lo pagó.
        consulta = self.client.get(reverse("mantenimiento:consulta"))
        self.assertContains(consulta, "Luz de giro quemada")
        self.assertContains(consulta, "Empresa")

    def test_por_pantalla_aparece_en_comprobante_y_reportes(self):
        ingresar(self.client, self.admin.nombre_usuario)
        url = reverse("mantenimiento:detalle", args=[self.m.pk])
        r = self.client.get(url)
        self.assertContains(r, "Luz de giro izquierda quemada")  # motivo sugerido
        self.assertContains(r, "Cobrar al cliente")
        r = self.client.post(url, {
            "descripcion": "Cambio de lámpara de giro", "costo": "15000",
            "concepto_pago": "Pago por luz de giro quemada", "cobrar_al_cliente": "on",
        })
        self.assertRedirects(r, url)
        self.pagar()
        for destino in (
            reverse("alquileres:detalle", args=[self.contrato.pk]),
            reverse("alquileres:comprobante", args=[self.contrato.pk]),
            reverse("reportes:cargos_adicionales") + "?tipo=MANTENIMIENTO",
        ):
            self.assertContains(self.client.get(destino), "Pago por luz de giro quemada", msg_prefix=destino)

    def test_preventivo_no_ofrece_cobrar_al_cliente(self):
        mant.finalizar_mantenimiento(self.m, descripcion="Cambio de lámpara", costo=Decimal("0"), usuario=self.admin)
        self.v2.refresh_from_db()
        otro = mant.registrar_mantenimiento(
            self.v1, tipo="PREVENTIVO", fecha=self.hoy, reporte_falla="", plan="Service 10.000 km", usuario=self.admin,
        )
        ingresar(self.client, self.admin.nombre_usuario)
        r = self.client.get(reverse("mantenimiento:detalle", args=[otro.pk]))
        self.assertNotContains(r, "Cobrar al cliente")
        self.assertContains(r, "Service 10.000 km")


class PanelesTests(CircuitoBase):
    def setUp(self):
        super().setUp()
        self.pagar()
        self.entregar(self.v1)
        self.entregar(self.v2)
        self.recibir(self.v1, nivel_combustible="1/2")
        self.recibir(self.v2, informe_devolucion="Luz de giro izquierda quemada", requiere_mantenimiento=True)
        self.m = Mantenimiento.objects.get()
        mant.finalizar_mantenimiento(
            self.m, descripcion="Cambio de lámpara", costo=Decimal("15000"), usuario=self.admin,
            concepto_pago="Pago por luz de giro quemada", cobrar_al_cliente=True,
        )

    def test_panel_de_combustible(self):
        ingresar(self.client, self.empleado.nombre_usuario)
        r = self.client.get(reverse("alquileres:combustible"))
        self.assertContains(r, "AB123CD")
        self.assertContains(r, "87.500,00")
        self.assertEqual(r.context["totales"]["litros"], Decimal("25.00"))
        self.assertNotContains(r, "Cambiar precio")  # el empleado no configura el precio
        r = self.client.get(reverse("alquileres:combustible"), {"vehiculo": self.v2.pk})
        self.assertEqual(r.context["totales"]["cargos"], 0)
        self.client.post(reverse("alquileres:combustible_precio"), {"precio": "1"})
        self.assertEqual(servicios.precio_litro_combustible(), Decimal("3500.00"))

    def test_admin_cambia_el_precio_por_litro(self):
        ingresar(self.client, self.admin.nombre_usuario)
        self.assertContains(self.client.get(reverse("alquileres:combustible")), "Cambiar precio")
        r = self.client.post(reverse("alquileres:combustible_precio"), {"precio": "4000"})
        self.assertRedirects(r, reverse("alquileres:combustible"))
        self.assertEqual(servicios.precio_litro_combustible(), Decimal("4000.00"))

    def test_pagos_de_mantenimiento_en_el_listado(self):
        ingresar(self.client, self.admin.nombre_usuario)
        self.assertRedirects(self.client.get(reverse("mantenimiento:pagos")), reverse("mantenimiento:consulta"))
        r = self.client.get(reverse("mantenimiento:consulta"))
        self.assertContains(r, "Luz de giro quemada")
        self.assertEqual((r.context["gastado"], r.context["cobrado_clientes"]), (Decimal("15000.00"), Decimal("15000.00")))
        r = self.client.get(reverse("mantenimiento:consulta"), {"paga": "EMPRESA"})
        self.assertEqual(len(r.context["mantenimientos"]), 0)
        r = self.client.get(reverse("mantenimiento:consulta"), {"paga": "CLIENTE", "buscar": "giro"})
        self.assertEqual(len(r.context["mantenimientos"]), 1)

    def test_historial_de_mantenimiento_de_cada_auto(self):
        ingresar(self.client, self.admin.nombre_usuario)
        r = self.client.get(reverse("mantenimiento:por_vehiculo"))
        filas = {v.patente: (v.cantidad, costo, cobrado) for v, costo, cobrado in r.context["filas"]}
        self.assertEqual(filas["AC456EF"], (1, Decimal("15000.00"), Decimal("15000.00")))
        self.assertEqual(filas["AB123CD"][0], 0)
        r = self.client.get(reverse("mantenimiento:por_vehiculo"), {"solo_con_mantenimientos": "on"})
        self.assertEqual([v.patente for v, _, _ in r.context["filas"]], ["AC456EF"])
        r = self.client.get(reverse("mantenimiento:historial", args=[self.v2.pk]))
        self.assertContains(r, "Pago por luz de giro quemada")
        self.assertContains(r, self.contrato.numero_contrato)


class ComandoDatosCargosTests(CircuitoBase):
    def test_carga_casos_sin_borrar_nada_y_una_sola_vez(self):
        from io import StringIO

        from django.core.management import CommandError, call_command

        antes = ContratoAlquiler.objects.count()
        salida = StringIO()
        call_command("cargar_datos_cargos", stdout=salida)
        self.assertEqual(ContratoAlquiler.objects.count(), antes + 10)
        from alquileres.management.commands.cargar_datos_cargos import MARCA

        cargos = CargoContrato.objects.filter(id_contrato__condiciones=MARCA)
        self.assertEqual(cargos.filter(tipo_cargo="COMBUSTIBLE").count(), 7)
        self.assertEqual(cargos.filter(tipo_cargo="MANTENIMIENTO").count(), 2)
        self.assertTrue(Mantenimiento.objects.filter(concepto_pago="Luz de giro izquierda quemada").exists())
        self.assertTrue(Mantenimiento.objects.filter(estado="PENDIENTE", reporte_falla="Luz de stop trasera quemada").exists())
        self.assertIn("venció ayer", salida.getvalue())
        with self.assertRaises(CommandError):
            call_command("cargar_datos_cargos", stdout=StringIO())


class SaldoACobrarEnListadosTests(CircuitoBase):
    """Los alquileres que quedan con saldo a cobrar se distinguen en el listado y se pueden filtrar."""

    def setUp(self):
        super().setUp()
        self.pagar()
        self.entregar(self.v1)
        self.entregar(self.v2)
        self.recibir(self.v1, otros_cargos=Decimal("8000"), concepto_otros_cargos="Limpieza de tapizado")
        self.recibir(self.v2)
        # Un segundo alquiler sin saldo (pagado completo).
        self.pagado = servicios.registrar_alquiler(
            cliente=self.cliente, vehiculos=[self.v2], fecha_inicio=self.hoy + timedelta(days=10),
            fecha_fin=self.hoy + timedelta(days=11), porcentaje_descuento=Decimal("0"), condiciones="", usuario=self.empleado,
        )
        servicios.registrar_pago(self.pagado, importe=self.pagado.saldo(), medio_pago="EFECTIVO", datos_tarjeta="",
                                 comprobante_bancario="", usuario=self.empleado)

    def test_anotacion_coincide_con_el_saldo_del_modelo(self):
        for c in servicios.anotar_saldo(ContratoAlquiler.objects.all()):
            self.assertEqual(c.saldo_a_cobrar, c.saldo())
        self.assertEqual(servicios.anotar_saldo(ContratoAlquiler.objects.filter(pk=self.contrato.pk)).get().saldo_a_cobrar, Decimal("8000.00"))

    def test_listado_marca_y_filtra_los_que_tienen_saldo(self):
        ingresar(self.client, self.empleado.nombre_usuario)
        r = self.client.get(reverse("alquileres:consulta"))
        self.assertContains(r, "A cobrar $8.000,00")
        self.assertContains(r, "1 con saldo a cobrar")
        r = self.client.get(reverse("alquileres:consulta"), {"saldo": "CON_SALDO"})
        self.assertEqual([c.pk for c in r.context["contratos"]], [self.contrato.pk])
        r = self.client.get(reverse("alquileres:consulta"), {"saldo": "SIN_SALDO"})
        self.assertEqual([c.pk for c in r.context["contratos"]], [self.pagado.pk])

    def test_detalle_y_cliente_muestran_el_saldo(self):
        ingresar(self.client, self.empleado.nombre_usuario)
        r = self.client.get(reverse("alquileres:detalle", args=[self.contrato.pk]))
        self.assertContains(r, "Saldo a cobrar $8.000,00")
        r = self.client.get(reverse("alquileres:cliente_reservas", args=[self.cliente.pk]))
        self.assertEqual(r.context["total_a_cobrar"], Decimal("8000.00"))
        self.assertContains(r, "A cobrar $8.000,00")


class ComandoQuitarTextosPruebaTests(CircuitoBase):
    def test_corrige_los_textos_viejos_sin_borrar_registros(self):
        from io import StringIO

        from django.core.management import call_command

        from alquileres.management.commands.cargar_datos_cargos import MARCA
        from miprimerapp.models import Vehiculo

        call_command("cargar_datos_cargos", stdout=StringIO())
        contratos = ContratoAlquiler.objects.filter(condiciones=MARCA)
        cantidad = contratos.count()
        contratos.update(condiciones="Datos de prueba: cargos adicionales")
        vehiculo = Vehiculo.objects.order_by("pk").first()
        Vehiculo.objects.filter(pk=vehiculo.pk).update(modelo="Cronos 1.3 (prueba)")

        salida = StringIO()
        call_command("quitar_textos_prueba", stdout=salida)
        self.assertEqual(ContratoAlquiler.objects.filter(condiciones=MARCA).count(), cantidad)
        self.assertFalse(ContratoAlquiler.objects.filter(condiciones__icontains="prueba").exists())
        vehiculo.refresh_from_db()
        self.assertEqual(vehiculo.modelo, "Cronos 1.3")
        self.assertIn('No queda ningún texto "prueba"', salida.getvalue())


class PagoDespuesDeLaDevolucionTests(CircuitoBase):
    """Cuando el vehículo ya se devolvió, la pantalla de pago explica que se cobran los cargos posteriores."""

    def test_antes_de_la_entrega_se_paga_por_adelantado(self):
        ingresar(self.client, self.empleado.nombre_usuario)
        r = self.client.get(reverse("alquileres:registrar_pago", args=[self.contrato.pk]))
        self.assertContains(r, "Se puede pagar en partes")
        self.assertNotContains(r, "cargos posteriores a la devolución")

    def test_despues_de_la_devolucion_cobra_los_cargos(self):
        self.pagar()
        self.entregar(self.v1)
        self.entregar(self.v2)
        self.recibir(self.v1, otros_cargos=Decimal("50000"), concepto_otros_cargos="Limpieza")
        self.recibir(self.v2)
        ingresar(self.client, self.empleado.nombre_usuario)
        r = self.client.get(reverse("alquileres:registrar_pago", args=[self.contrato.pk]))
        self.assertNotContains(r, "Se puede pagar en partes")
        self.assertContains(r, "se pagan completos, en un solo pago")
        self.assertContains(r, "Cargos a cobrar por la devolución")
        self.assertContains(r, "Total cargos adicionales: <b>$50.000,00</b>")


class CargosSinPagosEnPartesTests(CircuitoBase):
    """Los cargos posteriores a la devolución se cobran completos: no se aceptan pagos en partes."""

    def setUp(self):
        super().setUp()
        self.pagar()
        self.entregar(self.v1)
        self.entregar(self.v2)
        self.recibir(self.v1, otros_cargos=Decimal("50000"), concepto_otros_cargos="Limpieza")
        self.recibir(self.v2)

    def test_rechaza_un_pago_parcial_de_los_cargos(self):
        with self.assertRaisesMessage(ValidationError, "en un solo pago"):
            self.pagar(Decimal("20000"))
        self.assertEqual(self.contrato.saldo(), Decimal("50000.00"))
        self.pagar()
        self.assertEqual(self.contrato.saldo(), 0)

    def test_pantalla_importe_fijo(self):
        ingresar(self.client, self.empleado.nombre_usuario)
        url = reverse("alquileres:registrar_pago", args=[self.contrato.pk])
        r = self.client.get(url)
        self.assertContains(r, "no se aceptan pagos en partes")
        self.assertNotContains(r, "Se puede pagar en partes")
        self.assertIn("readonly", str(r.context["form"]["importe"]))
        r = self.client.post(url, {"importe": "20000", "medio_pago": "EFECTIVO"})
        self.assertContains(r, "en un solo pago")
        self.assertEqual(self.contrato.saldo(), Decimal("50000.00"))

    def test_antes_de_la_entrega_se_sigue_aceptando_la_sena(self):
        otro = servicios.registrar_alquiler(
            cliente=self.cliente, vehiculos=[self.v1], fecha_inicio=self.hoy + timedelta(days=10),
            fecha_fin=self.hoy + timedelta(days=11), porcentaje_descuento=Decimal("0"), condiciones="", usuario=self.empleado,
        )
        servicios.registrar_pago(otro, importe=Decimal("1000"), medio_pago="EFECTIVO", datos_tarjeta="",
                                 comprobante_bancario="", usuario=self.empleado)
        self.assertEqual(otro.saldo(), otro.monto_total - 1000)


class CombustibleFueraDelMenuTests(CircuitoBase):
    """La solapa Combustible ya no está en el menú; el precio por litro se sigue cambiando en Configurar reglas."""

    def test_menu_sin_combustible_y_precio_en_configuracion(self):
        ingresar(self.client, self.admin.nombre_usuario)
        r = self.client.get(reverse("alquileres:consulta"))
        self.assertNotContains(r, f'href="{reverse("alquileres:combustible")}"')
        r = self.client.get(reverse("notificaciones:configuracion"))
        self.assertContains(r, "combustible.precio_litro")


class FallaSinRepararTests(CircuitoBase):
    """Si se anota una falla al devolver, el vehículo va sí o sí a mantenimiento correctivo."""

    def setUp(self):
        super().setUp()
        self.pagar()
        self.entregar(self.v1)
        self.entregar(self.v2)

    def test_falla_al_devolver_va_a_mantenimiento(self):
        recepcion = self.recibir(self.v1, informe_devolucion="Luz de posición derecha quemada")
        mantenimiento = recepcion.mantenimientos.get()
        self.assertEqual((mantenimiento.tipo_mantenimiento, mantenimiento.estado), ("CORRECTIVO", "PENDIENTE"))
        self.v1.refresh_from_db()
        self.assertEqual(self.v1.estado_operativo, "EN_MANTENIMIENTO")
        self.assertIsNone(servicios.falla_sin_reparar(self.v1))

    def test_sin_falla_queda_disponible(self):
        recepcion = self.recibir(self.v2)
        self.assertFalse(recepcion.mantenimientos.exists())
        self.v2.refresh_from_db()
        self.assertEqual(self.v2.estado_operativo, "DISPONIBLE")

    def test_pantalla_sin_casilla(self):
        ingresar(self.client, self.empleado.nombre_usuario)
        url = reverse("alquileres:recibir", args=[self.contrato.pk, self.v1.pk])
        r = self.client.get(url)
        self.assertNotContains(r, "requiere_mantenimiento")
        self.assertContains(r, "Falla detectada")
        r = self.client.post(url, {**ESTADO, "kilometraje": 1300, "informe_devolucion": "Espejo roto", "otros_cargos": "0"})
        self.assertRedirects(r, reverse("alquileres:detalle", args=[self.contrato.pk]))
        self.v1.refresh_from_db()
        self.assertEqual(self.v1.estado_operativo, "EN_MANTENIMIENTO")


class ReparacionAlDevolverTests(CircuitoBase):
    """La reparación se cobra al devolver, junto con combustible y otros cargos: un solo pago."""

    def setUp(self):
        super().setUp()
        type(self.v1).objects.filter(pk=self.v1.pk).update(capacidad_tanque=50)
        self.pagar()
        self.entregar(self.v1)
        self.entregar(self.v2)
        self.recibir(self.v2)

    def test_un_solo_pago_y_no_se_cobra_dos_veces(self):
        recepcion = self.recibir(
            self.v1, nivel_combustible="1/2", informe_devolucion="Luces de posición quemadas",
            costo_reparacion=Decimal("30000"), otros_cargos=Decimal("10000"), concepto_otros_cargos="Limpieza",
        )
        # 87500 combustible + 10000 limpieza + 30000 reparación
        self.assertEqual(self.contrato.saldo(), Decimal("127500.00"))
        self.assertEqual(recepcion.importe_recargo, Decimal("127500.00"))
        cargo = CargoContrato.objects.get(tipo_cargo="MANTENIMIENTO")
        self.assertEqual(cargo.concepto, "Luces de posición quemadas")
        mantenimiento = recepcion.mantenimientos.get()
        self.assertEqual(cargo.id_mantenimiento, mantenimiento)
        self.pagar()
        self.contrato.refresh_from_db()
        self.assertEqual(self.contrato.estado, "FINALIZADO")
        with self.assertRaises(ValidationError):
            mant.finalizar_mantenimiento(mantenimiento, descripcion="Cambio de lámparas", costo=30000,
                                         usuario=self.admin, cobrar_al_cliente=True)
        # En la pantalla del taller no se vuelve a pedir el costo: se toma lo cobrado.
        ingresar(self.client, self.admin.nombre_usuario)
        url = reverse("mantenimiento:detalle", args=[mantenimiento.pk])
        r = self.client.get(url)
        self.assertNotContains(r, 'name="costo"')
        self.client.post(url, {"descripcion": "Cambio de lámparas"})
        mantenimiento.refresh_from_db()
        self.assertEqual((mantenimiento.estado, mantenimiento.costo), ("FINALIZADO", Decimal("30000.00")))
        self.assertEqual(mantenimiento.concepto_pago, "Luces de posición quemadas")
        self.assertEqual(self.contrato.saldo(), 0)

    def test_reparacion_sin_falla_no_se_acepta(self):
        with self.assertRaises(ValidationError):
            self.recibir(self.v1, costo_reparacion=Decimal("5000"))


class ComprobantePagosTests(CircuitoBase):
    """El comprobante muestra cómo pagó el cliente: cada pago con su medio."""

    def test_pagos_por_medio(self):
        mitad = (self.contrato.saldo() / 2).quantize(Decimal("0.01"))
        self.pagar(importe=mitad, medio_pago="TRANSFERENCIA", comprobante_bancario="TRF-1")
        self.pagar(medio_pago="TARJETA", datos_tarjeta="4321")
        ingresar(self.client, self.admin.nombre_usuario)
        r = self.client.get(reverse("alquileres:comprobante", args=[self.contrato.pk]))
        self.assertContains(r, "Pagos")
        self.assertContains(r, "Transferencia")
        self.assertContains(r, "Tarjeta")
        self.assertContains(r, "Total pagado")
