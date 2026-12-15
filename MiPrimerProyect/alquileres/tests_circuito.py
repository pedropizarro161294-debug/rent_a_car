"""Circuito completo: alquiler -> pago -> entrega -> recepción -> mantenimiento -> reportes."""
from datetime import timedelta
from decimal import Decimal
from unittest import mock

from django.core.exceptions import ValidationError
from django.urls import reverse

from auditoria.models import LogAuditoria
from mantenimiento import servicios as mant
from miprimerapp.models import HistorialMantenimiento, Mantenimiento, Pago, Vehiculo
from usuarios.tests import ingresar

from . import servicios
from .tests import BaseAlquiler

ESTADO = dict(kilometraje=1000, nivel_combustible="LLENO", estado_vehiculo="Sin daños")


class CircuitoBase(BaseAlquiler):
    def setUp(self):
        super().setUp()
        self.contrato = servicios.registrar_alquiler(
            cliente=self.cliente, vehiculos=[self.v1, self.v2], fecha_inicio=self.hoy,
            fecha_fin=self.hoy + timedelta(days=2), porcentaje_descuento=Decimal("0"), condiciones="", usuario=self.empleado,
        )

    def pagar(self, importe=None, **extra):
        datos = dict(medio_pago="EFECTIVO", datos_tarjeta="", comprobante_bancario="", usuario=self.empleado)
        datos.update(extra)
        return servicios.registrar_pago(self.contrato, importe=importe or self.contrato.saldo(), **datos)

    def entregar(self, vehiculo):
        return servicios.registrar_entrega(self.contrato, vehiculo, usuario=self.empleado, **ESTADO)

    def recibir(self, vehiculo, **extra):
        datos = dict(ESTADO, kilometraje=1500, informe_devolucion="", otros_cargos=0, requiere_mantenimiento=False, usuario=self.empleado)
        datos.update(extra)
        return servicios.registrar_recepcion(self.contrato, vehiculo, **datos)

    def refrescar(self):
        self.contrato.refresh_from_db()
        self.v1.refresh_from_db()
        self.v2.refresh_from_db()


class PagosTests(CircuitoBase):
    def test_pago_en_partes_baja_el_saldo(self):
        total = self.contrato.monto_total  # 2 vehículos x 2 días x 10000 + IVA = 48400
        self.assertEqual(total, Decimal("48400.00"))
        self.pagar(Decimal("10000"))
        self.assertEqual(self.contrato.saldo(), Decimal("38400.00"))
        self.pagar(medio_pago="TRANSFERENCIA", comprobante_bancario="TRF-991")
        self.assertEqual(self.contrato.saldo(), 0)

    def test_no_se_puede_pagar_de_mas(self):
        with self.assertRaises(ValidationError):
            self.pagar(self.contrato.monto_total + 1)

    def test_tarjeta_pide_ultimos_4_digitos(self):
        with self.assertRaises(ValidationError):
            self.pagar(medio_pago="TARJETA", datos_tarjeta="12")
        pago = self.pagar(medio_pago="TARJETA", datos_tarjeta="4321")
        self.assertEqual(pago.datos_tarjeta, "4321")

    def test_pantalla_registrar_y_anular_pago(self):
        ingresar(self.client, self.empleado.nombre_usuario)
        r = self.client.post(reverse("alquileres:registrar_pago", args=[self.contrato.pk]), {"importe": "20000", "medio_pago": "EFECTIVO"})
        self.assertRedirects(r, reverse("alquileres:detalle", args=[self.contrato.pk]))
        pago = Pago.objects.get()
        self.assertEqual(pago.id_empleado, self.empleado)
        # El empleado no puede anular pagos; el administrador sí, y queda auditado.
        r = self.client.post(reverse("alquileres:anular_pago", args=[pago.pk]), {"motivo": "Error de carga"})
        self.assertRedirects(r, reverse("inicio"))
        ingresar(self.client, self.admin.nombre_usuario)
        self.client.post(reverse("alquileres:anular_pago", args=[pago.pk]), {"motivo": "Error de carga"})
        pago.refresh_from_db()
        self.assertEqual(pago.estado, "ANULADO")
        self.assertEqual(self.contrato.saldo(), self.contrato.monto_total)
        log = LogAuditoria.objects.get(tabla="pago")
        self.assertEqual((log.accion, log.id_empleado), ("ANULACION", self.admin))

    def test_anular_alquiler_anula_sus_pagos(self):
        self.pagar(Decimal("5000"))
        servicios.anular_alquiler(self.contrato, motivo="Cliente desistió", usuario=self.admin)
        self.assertEqual(Pago.objects.get().estado, "ANULADO")
        self.refrescar()
        self.assertEqual(self.contrato.saldo(), 0)


class EntregaRecepcionTests(CircuitoBase):
    def test_no_se_entrega_con_saldo_pendiente(self):
        with self.assertRaisesMessage(ValidationError, "saldo pendiente"):
            self.entregar(self.v1)

    def test_no_se_entrega_antes_de_la_fecha_de_retiro(self):
        self.pagar()
        with mock.patch("django.utils.timezone.localdate", return_value=self.hoy - timedelta(days=1)):
            with self.assertRaisesMessage(ValidationError, "desde la fecha de retiro"):
                self.entregar(self.v1)

    def test_circuito_completo_finaliza_el_contrato(self):
        self.pagar()
        self.entregar(self.v1)
        self.refrescar()
        self.assertEqual(self.contrato.estado, "EN_CURSO")
        # Con un vehículo entregado ya no se puede anular.
        with self.assertRaises(ValidationError):
            servicios.anular_alquiler(self.contrato, motivo="Cliente desistió", usuario=self.admin)
        self.entregar(self.v2)
        self.recibir(self.v1)
        self.refrescar()
        self.assertEqual(self.contrato.estado, "EN_CURSO")
        self.assertEqual(self.v1.estado_operativo, "DISPONIBLE")
        self.assertEqual(self.v2.estado_operativo, "ALQUILADO")
        self.recibir(self.v2)
        self.refrescar()
        self.assertEqual(self.contrato.estado, "FINALIZADO")
        self.assertIsNotNone(self.contrato.fecha_finalizacion)
        self.assertEqual(self.contrato.saldo(), 0)

    def test_kilometraje_no_puede_bajar(self):
        self.pagar()
        self.entregar(self.v1)
        with self.assertRaisesMessage(ValidationError, "kilometraje"):
            self.recibir(self.v1, kilometraje=900)

    def test_no_se_recibe_lo_no_entregado(self):
        self.pagar()
        self.entregar(self.v1)
        with self.assertRaises(ValidationError):
            self.recibir(self.v2)

    def test_demora_y_otros_cargos_generan_saldo(self):
        self.pagar()
        self.entregar(self.v1)
        self.entregar(self.v2)
        tres_dias_tarde = self.contrato.fecha_fin + timedelta(days=3)
        with mock.patch("django.utils.timezone.localdate", return_value=tres_dias_tarde):
            recepcion = self.recibir(self.v1, otros_cargos=Decimal("5000"))
        # 3 días x 10000 + 21 % IVA = 36300, más 5000 de otros cargos.
        self.assertEqual(recepcion.dias_demora, 3)
        self.assertEqual(recepcion.importe_recargo, Decimal("41300.00"))
        self.assertEqual(self.contrato.saldo(), Decimal("41300.00"))
        self.recibir(self.v2)
        self.refrescar()
        # Devolvió todo pero debe el recargo: no se puede finalizar con saldo deudor.
        self.assertEqual(self.contrato.estado, "EN_CURSO")
        self.assertIsNone(self.contrato.fecha_finalizacion)
        # Al pagar el saldo completo, el alquiler se finaliza solo.
        self.pagar()
        self.refrescar()
        self.assertEqual(self.contrato.saldo(), 0)
        self.assertEqual(self.contrato.estado, "FINALIZADO")
        self.assertIsNotNone(self.contrato.fecha_finalizacion)
        # Si se anula ese pago, vuelve a tener deuda y el alquiler se reabre.
        servicios.anular_pago(self.contrato.pagos.order_by("-pk").first(), motivo="Pago mal cargado", usuario=self.empleado)
        self.refrescar()
        self.assertEqual(self.contrato.estado, "EN_CURSO")

    def test_pantallas_de_entrega_y_recepcion(self):
        self.pagar()
        ingresar(self.client, self.empleado.nombre_usuario)
        r = self.client.post(reverse("alquileres:entregar", args=[self.contrato.pk, self.v1.pk]), {**ESTADO})
        self.assertRedirects(r, reverse("alquileres:detalle", args=[self.contrato.pk]))
        r = self.client.post(
            reverse("alquileres:recibir", args=[self.contrato.pk, self.v1.pk]),
            {**ESTADO, "kilometraje": 1200, "otros_cargos": "0"},
        )
        self.assertRedirects(r, reverse("alquileres:detalle", args=[self.contrato.pk]))
        r = self.client.get(reverse("alquileres:detalle", args=[self.contrato.pk]))
        self.assertContains(r, "1200 km")
        self.assertContains(r, "Entregar")  # el segundo vehículo sigue pendiente


class MantenimientoTests(CircuitoBase):
    def test_devolucion_con_falla_abre_correctivo_y_al_finalizar_vuelve_disponible(self):
        self.pagar()
        self.entregar(self.v1)
        recepcion = self.recibir(self.v1, informe_devolucion="Ruido en el tren delantero", requiere_mantenimiento=True)
        self.refrescar()
        self.assertEqual(self.v1.estado_operativo, "EN_MANTENIMIENTO")
        m = Mantenimiento.objects.get()
        self.assertEqual((m.tipo_mantenimiento, m.estado, m.id_recepcion), ("CORRECTIVO", "PENDIENTE", recepcion))
        # Mientras está en mantenimiento no se ofrece para alquilar.
        from .forms import AlquilerForm
        self.assertNotIn(self.v1, AlquilerForm().fields["vehiculos"].queryset)
        mant.finalizar_mantenimiento(m, descripcion="Cambio de rótulas", costo=Decimal("85000"), usuario=self.admin)
        self.refrescar()
        self.assertEqual(self.v1.estado_operativo, "DISPONIBLE")
        historial = HistorialMantenimiento.objects.get()
        self.assertEqual(historial.id_vehiculo, self.v1)
        self.assertIn("Cambio de rótulas", historial.detalle)
        self.assertTrue(LogAuditoria.objects.filter(tabla="mantenimiento", accion="FINALIZACION").exists())

    def test_no_se_puede_mandar_a_mantenimiento_un_vehiculo_alquilado(self):
        with self.assertRaisesMessage(ValidationError, "alquilado"):
            mant.registrar_mantenimiento(self.v1, tipo="PREVENTIVO", fecha=self.hoy, reporte_falla="", plan="Service", usuario=self.admin)

    def test_preventivo_por_pantalla_y_permisos(self):
        libre = Vehiculo.objects.create(patente="AD789GH", marca="VW", modelo="Amarok", id_categoria=self.categoria)
        ingresar(self.client, self.empleado.nombre_usuario)
        self.assertRedirects(self.client.get(reverse("mantenimiento:consulta")), reverse("inicio"))
        ingresar(self.client, self.admin.nombre_usuario)
        r = self.client.post(
            reverse("mantenimiento:registrar"),
            {"id_vehiculo": libre.pk, "tipo_mantenimiento": "PREVENTIVO", "fecha_mantenimiento": self.hoy.isoformat(), "plan_mantenimiento": "Service 10.000 km"},
        )
        m = Mantenimiento.objects.get()
        self.assertRedirects(r, reverse("mantenimiento:detalle", args=[m.pk]))
        libre.refresh_from_db()
        self.assertEqual(libre.estado_operativo, "EN_MANTENIMIENTO")
        # Con un mantenimiento abierto no se puede dar de baja ni cambiar su estado a mano.
        self.client.post(reverse("alquileres:vehiculo_estado", args=[libre.pk]))
        libre.refresh_from_db()
        self.assertEqual(libre.estado, "ACTIVO")
        self.client.post(reverse("mantenimiento:detalle", args=[m.pk]), {"descripcion": "Aceite y filtros", "costo": "60000"})
        libre.refresh_from_db()
        self.assertEqual(libre.estado_operativo, "DISPONIBLE")
        r = self.client.get(reverse("mantenimiento:historial", args=[libre.pk]))
        self.assertContains(r, "Aceite y filtros")


class ReportesTests(CircuitoBase):
    def test_reporte_reune_todos_los_procesos(self):
        self.pagar(Decimal("10000"), medio_pago="TARJETA", datos_tarjeta="1111")
        ingresar(self.client, self.empleado.nombre_usuario)
        self.assertRedirects(self.client.get(reverse("reportes:tablero")), reverse("inicio"))
        ingresar(self.client, self.admin.nombre_usuario)
        r = self.client.get(reverse("reportes:tablero"))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context["total_cobrado"], Decimal("10000.00"))
        self.assertEqual(r.context["total_pendiente"], Decimal("38400.00"))
        self.assertEqual(r.context["alquileres"]["cantidad"], 1)
        self.assertContains(r, self.contrato.numero_contrato)  # en saldos pendientes
        self.assertContains(r, "Tarjeta")
