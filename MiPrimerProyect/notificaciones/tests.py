"""Parcial 2 (M3): reglas de notificación, deduplicación, badge, bandeja y configuración."""
from datetime import timedelta
from decimal import Decimal

from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from alquileres import servicios
from alquileres.tests import BaseAlquiler
from miprimerapp.models import ContratoAlquiler, Mantenimiento, Pago
from usuarios.tests import ingresar

from .models import Configuracion, Notificacion
from .reglas import evaluar_reglas_diarias, regla_pago_inusual

LOCMEM = {"default": {"BACKEND": "django.core.mail.backends.locmem.EmailBackend"}}


@override_settings(MAILERS=LOCMEM)
class ReglasTests(BaseAlquiler):
    def alquilar(self, inicio, fin, vehiculos=None):
        return servicios.registrar_alquiler(
            cliente=self.cliente, vehiculos=vehiculos or [self.v1], fecha_inicio=inicio, fecha_fin=fin,
            porcentaje_descuento=Decimal("0"), condiciones="", usuario=self.empleado,
        )

    def test_alquiler_vencido_notifica_una_sola_vez_y_manda_correo(self):
        contrato = self.alquilar(self.hoy - timedelta(days=5), self.hoy - timedelta(days=2))
        ContratoAlquiler.objects.filter(pk=contrato.pk).update(estado="EN_CURSO")
        self.admin.correo = "admin@ejemplo.com"
        self.admin.save()
        evaluar_reglas_diarias()
        evaluar_reglas_diarias()  # segunda evaluación: no duplica
        avisos = Notificacion.objects.filter(tipo="ALQUILER_VENCIDO")
        self.assertEqual(avisos.count(), 2)  # Administrador y Empleado
        self.assertTrue(all(n.enviada_correo for n in avisos))
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("2 días de demora", mail.outbox[0].body)

    def test_tolerancia_configurable(self):
        contrato = self.alquilar(self.hoy - timedelta(days=5), self.hoy - timedelta(days=2))
        ContratoAlquiler.objects.filter(pk=contrato.pk).update(estado="EN_CURSO")
        Configuracion.objects.filter(clave="alquiler_vencido.dias_tolerancia").update(valor="3")
        evaluar_reglas_diarias()
        self.assertFalse(Notificacion.objects.filter(tipo="ALQUILER_VENCIDO").exists())

    def test_saldo_pendiente_cerca_del_retiro(self):
        cerca = self.alquilar(self.hoy + timedelta(days=1), self.hoy + timedelta(days=3))
        self.alquilar(self.hoy + timedelta(days=10), self.hoy + timedelta(days=12), vehiculos=[self.v2])
        evaluar_reglas_diarias()
        avisos = Notificacion.objects.filter(tipo="SALDO_PENDIENTE")
        self.assertEqual({n.referencia for n in avisos}, {f"contrato:{cerca.pk}"})

    def test_saldo_pagado_no_notifica(self):
        contrato = self.alquilar(self.hoy + timedelta(days=1), self.hoy + timedelta(days=3))
        servicios.registrar_pago(contrato, importe=contrato.saldo(), medio_pago="EFECTIVO", datos_tarjeta="",
                                 comprobante_bancario="", usuario=self.empleado)
        evaluar_reglas_diarias()
        self.assertFalse(Notificacion.objects.filter(tipo="SALDO_PENDIENTE").exists())

    def test_mantenimiento_demorado_para_administrador_y_taller(self):
        Mantenimiento.objects.create(id_vehiculo=self.v1, id_empleado=self.admin, tipo_mantenimiento="CORRECTIVO",
                                     fecha_mantenimiento=self.hoy - timedelta(days=9), reporte_falla="Frenos")
        evaluar_reglas_diarias()
        avisos = Notificacion.objects.filter(tipo="MANTENIMIENTO_DEMORADO")
        self.assertEqual(sorted(n.destino_perfil.nombre_perfil for n in avisos), ["Administrador", "Mantenimiento"])

    def test_vehiculo_a_mantenimiento_avisa_al_admin_y_al_taller(self):
        from mantenimiento.servicios import registrar_mantenimiento

        with self.captureOnCommitCallbacks(execute=True):
            m = registrar_mantenimiento(self.v1, tipo="CORRECTIVO", fecha=self.hoy, reporte_falla="Ruido en los frenos",
                                        plan="", usuario=self.empleado)
        avisos = Notificacion.objects.filter(tipo="VEHICULO_A_MANTENIMIENTO", referencia=f"mantenimiento:{m.pk}")
        self.assertEqual(sorted(n.destino_perfil.nombre_perfil for n in avisos), ["Administrador", "Mantenimiento"])
        self.assertIn(self.v1.patente, avisos[0].mensaje)
        self.assertIn("Ruido en los frenos", avisos[0].mensaje)

    def test_alquiler_devuelto_con_deuda_no_se_avisa_como_vencido(self):
        contrato = self.alquilar(self.hoy - timedelta(days=5), self.hoy - timedelta(days=2))
        servicios.registrar_pago(contrato, importe=contrato.saldo(), medio_pago="EFECTIVO", datos_tarjeta="",
                                 comprobante_bancario="", usuario=self.empleado)
        estado = dict(estado_vehiculo="Sin daños", nivel_combustible="LLENO")
        servicios.registrar_entrega(contrato, self.v1, usuario=self.empleado, kilometraje=1000, **estado)
        servicios.registrar_recepcion(contrato, self.v1, usuario=self.empleado, kilometraje=1100, otros_cargos=0,
                                      informe_devolucion="", requiere_mantenimiento=False, **estado)
        contrato.refresh_from_db()
        self.assertEqual(contrato.estado, "EN_CURSO")  # debe la demora: no se finaliza
        evaluar_reglas_diarias()
        self.assertFalse(Notificacion.objects.filter(tipo="ALQUILER_VENCIDO").exists())

    def test_regla_desactivada(self):
        Mantenimiento.objects.create(id_vehiculo=self.v1, id_empleado=self.admin, tipo_mantenimiento="CORRECTIVO",
                                     fecha_mantenimiento=self.hoy - timedelta(days=9), reporte_falla="Frenos")
        Configuracion.objects.filter(clave="mantenimiento_demorado.activa").update(valor="NO")
        evaluar_reglas_diarias()
        self.assertFalse(Notificacion.objects.exists())

    def test_pago_inusual_en_tiempo_real(self):
        contrato = self.alquilar(self.hoy, self.hoy + timedelta(days=30))
        for _ in range(10):
            Pago.objects.create(id_contrato=contrato, id_empleado=self.empleado, importe=Decimal("1000"), medio_pago="EFECTIVO")
        Pago.objects.create(id_contrato=contrato, id_empleado=self.empleado, importe=Decimal("1200"), medio_pago="EFECTIVO")
        with self.captureOnCommitCallbacks(execute=True):
            servicios.registrar_pago(contrato, importe=Decimal("50000"), medio_pago="EFECTIVO", datos_tarjeta="",
                                     comprobante_bancario="", usuario=self.empleado)
        aviso = Notificacion.objects.get(tipo="PAGO_INUSUAL")
        self.assertEqual(aviso.destino_perfil.nombre_perfil, "Administrador")
        self.assertIn("50.000", aviso.mensaje)

    def test_pago_normal_no_es_inusual(self):
        contrato = self.alquilar(self.hoy, self.hoy + timedelta(days=30))
        pagos = [Pago.objects.create(id_contrato=contrato, id_empleado=self.empleado, importe=Decimal(1000 + i * 50), medio_pago="EFECTIVO") for i in range(12)]
        self.assertEqual(regla_pago_inusual(pagos[-1]), [])


@override_settings(MAILERS=LOCMEM)
class PantallasTests(BaseAlquiler):
    def setUp(self):
        super().setUp()
        Configuracion.objects.filter(clave="job.ultima_evaluacion").delete()
        perfil_emp = self.empleado.id_perfil
        self.aviso = Notificacion.objects.create(tipo="SALDO_PENDIENTE", referencia="contrato:1", mensaje="Saldo pendiente de prueba",
                                                 destino_perfil=perfil_emp, enlace="/alquileres/")

    def test_badge_y_bandeja_del_perfil(self):
        ingresar(self.client, self.empleado.nombre_usuario)
        r = self.client.get(reverse("notificaciones:bandeja"))
        self.assertContains(r, 'class="contador"')
        self.assertContains(r, "Saldo pendiente de prueba")
        # El administrador no ve las notificaciones dirigidas al perfil Empleado.
        self.client.get(reverse("logout"))
        ingresar(self.client, self.admin.nombre_usuario)
        self.assertNotContains(self.client.get(reverse("notificaciones:bandeja")), "Saldo pendiente de prueba")

    def test_marcar_leida_registra_fecha_y_usuario(self):
        ingresar(self.client, self.empleado.nombre_usuario)
        r = self.client.post(reverse("notificaciones:marcar_leida", args=[self.aviso.pk]), {"ir": "enlace"})
        self.assertRedirects(r, "/alquileres/", fetch_redirect_response=False)
        self.aviso.refresh_from_db()
        self.assertTrue(self.aviso.leida)
        self.assertIsNotNone(self.aviso.fecha_lectura)
        self.assertEqual(self.aviso.id_empleado_lectura, self.empleado)

    def test_evaluacion_diaria_automatica_al_navegar(self):
        ingresar(self.client, self.empleado.nombre_usuario)
        self.client.get(reverse("notificaciones:bandeja"))
        self.assertEqual(Configuracion.obtener("job.ultima_evaluacion"), timezone.localdate().isoformat())

    def test_configuracion_solo_administrador_y_valida_tipos(self):
        ingresar(self.client, self.empleado.nombre_usuario)
        self.assertRedirects(self.client.get(reverse("notificaciones:configuracion")), reverse("inicio"), fetch_redirect_response=False)
        self.client.get(reverse("logout"))
        ingresar(self.client, self.admin.nombre_usuario)
        r = self.client.get(reverse("notificaciones:configuracion"))
        self.assertEqual(r.status_code, 200)
        formset = r.context["formset"]
        datos = {"form-TOTAL_FORMS": str(len(formset.forms)), "form-INITIAL_FORMS": str(len(formset.forms))}
        for i, f in enumerate(formset.forms):
            datos[f"form-{i}-id_configuracion"] = f.instance.pk
            datos[f"form-{i}-valor"] = f.instance.valor
        indice = next(i for i, f in enumerate(formset.forms) if f.instance.clave == "mantenimiento_demorado.dias")
        datos[f"form-{indice}-valor"] = "abc"
        self.assertEqual(self.client.post(reverse("notificaciones:configuracion"), datos).status_code, 200)
        datos[f"form-{indice}-valor"] = "7"
        self.assertRedirects(self.client.post(reverse("notificaciones:configuracion"), datos), reverse("notificaciones:configuracion"))
        self.assertEqual(Configuracion.obtener("mantenimiento_demorado.dias"), 7)
