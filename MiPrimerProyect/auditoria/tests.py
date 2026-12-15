import json
from datetime import timedelta
from decimal import Decimal

from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from alquileres import servicios as alquileres
from miprimerapp.models import CategoriaVehiculo, Cliente, Vehiculo
from usuarios.tests import crear_usuario, ingresar

from .models import LogAuditoria


class AuditoriaTests(TestCase):
    def setUp(self):
        self.admin = crear_usuario(20111222, "Admin", "Test", "Administrador")
        self.empleado = crear_usuario(30111222, "Empleado", "Test", "Empleado")
        self.categoria = CategoriaVehiculo.objects.create(
            nombre_categoria="SUV", tarifa=Decimal("10000"), tamanio="Grande", precio=Decimal("0")
        )
        self.vehiculo = Vehiculo.objects.create(patente="AB123CD", marca="Toyota", modelo="Hilux", id_categoria=self.categoria)
        self.cliente = Cliente.objects.create(dni="35111222", nombre="Ana", apellido="López")

    def alquilar(self):
        hoy = timezone.localdate()
        return alquileres.registrar_alquiler(
            cliente=self.cliente, vehiculos=[self.vehiculo], fecha_inicio=hoy, fecha_fin=hoy + timedelta(days=2),
            porcentaje_descuento=Decimal("0"), condiciones="", usuario=self.empleado,
        )

    def test_registrar_alquiler_audita_cambio_de_disponibilidad(self):
        contrato = self.alquilar()
        log = LogAuditoria.objects.get(tabla="vehiculo")
        self.assertEqual(log.id_empleado, self.empleado)
        self.assertEqual(json.loads(log.valores_anteriores), {"ESTADO_OPERATIVO": "DISPONIBLE"})
        self.assertEqual(json.loads(log.valores_actuales), {"ESTADO_OPERATIVO": "ALQUILADO"})
        self.assertIn(contrato.numero_contrato, log.descripcion)

    def test_anulacion_audita_contrato_y_vehiculos(self):
        contrato = self.alquilar()
        alquileres.anular_alquiler(contrato, motivo="Cliente desistió", usuario=self.admin)
        log = LogAuditoria.objects.get(tabla="contrato_alquiler")
        self.assertEqual(log.accion, "ANULACION")
        self.assertEqual(log.id_empleado, self.admin)
        antes, ahora = json.loads(log.valores_anteriores), json.loads(log.valores_actuales)
        self.assertEqual((antes["ESTADO"], ahora["ESTADO"]), ("CONFIRMADO", "ANULADO"))
        self.assertEqual(ahora["MOTIVO_ANULACION"], "Cliente desistió")
        self.assertEqual(ahora["ID_EMPLEADO_ANULACION"], f"{self.admin.pk} - {self.admin}")
        self.assertEqual(LogAuditoria.objects.filter(tabla="vehiculo", id_empleado=self.admin).count(), 1)

    def test_finalizacion_queda_auditada(self):
        contrato = self.alquilar()
        alquileres.registrar_pago(
            contrato, importe=contrato.monto_total, medio_pago="EFECTIVO", datos_tarjeta="", comprobante_bancario="", usuario=self.empleado
        )
        estado = dict(kilometraje=1000, nivel_combustible="LLENO", estado_vehiculo="Sin daños")
        alquileres.registrar_entrega(contrato, self.vehiculo, usuario=self.empleado, **estado)
        alquileres.registrar_recepcion(
            contrato, self.vehiculo, usuario=self.empleado, informe_devolucion="", otros_cargos=0,
            requiere_mantenimiento=False, **estado,
        )
        self.assertTrue(LogAuditoria.objects.filter(tabla="contrato_alquiler", accion="FINALIZACION").exists())

    def test_modificacion_de_cliente_por_pantalla(self):
        ingresar(self.client, self.empleado.nombre_usuario)
        self.client.post(
            reverse("alquileres:cliente_editar", args=[self.cliente.pk]),
            {"dni": "35111222", "apellido": "López", "nombre": "Ana María", "correo_electronico": "", "domicilio": "", "telefono": "381-555"},
        )
        log = LogAuditoria.objects.get(tabla="cliente")
        self.assertEqual(log.accion, "MODIFICACION")
        self.assertEqual(json.loads(log.valores_anteriores), {"NOMBRE": "Ana", "TELEFONO": None})
        self.assertEqual(json.loads(log.valores_actuales), {"NOMBRE": "Ana María", "TELEFONO": "381-555"})

    def test_guardar_sin_cambios_no_genera_registro(self):
        ingresar(self.client, self.admin.nombre_usuario)
        self.client.post(
            reverse("alquileres:vehiculo_editar", args=[self.vehiculo.pk]),
            {"patente": "AB123CD", "marca": "Toyota", "modelo": "Hilux", "id_categoria": self.categoria.pk, "estado_operativo": "DISPONIBLE"},
        )
        self.assertFalse(LogAuditoria.objects.exists())

    def test_baja_logica_de_vehiculo(self):
        ingresar(self.client, self.admin.nombre_usuario)
        self.client.post(reverse("alquileres:vehiculo_estado", args=[self.vehiculo.pk]))
        log = LogAuditoria.objects.get()
        self.assertEqual((log.accion, log.tabla), ("BAJA", "vehiculo"))
        self.assertEqual(json.loads(log.valores_actuales), {"ESTADO": "INACTIVO"})

    def test_baja_de_empleado_y_clave_no_se_guarda(self):
        ingresar(self.client, self.admin.nombre_usuario)
        self.client.post(reverse("empleados:baja", args=[self.empleado.pk]))
        self.assertEqual(LogAuditoria.objects.get(tabla="empleados").accion, "BAJA")
        self.client.post(reverse("restablecer_clave"), {"usuario": self.admin.nombre_usuario})
        logs = LogAuditoria.objects.filter(descripcion="Restablecimiento de clave")
        for log in logs:
            self.assertNotIn("pbkdf2", log.valores_anteriores + log.valores_actuales)

    def test_consulta_solo_para_administrador(self):
        self.alquilar()
        ingresar(self.client, self.empleado.nombre_usuario)
        self.assertRedirects(self.client.get(reverse("auditoria:consulta")), reverse("inicio"), fetch_redirect_response=False)
        self.client.logout()
        ingresar(self.client, self.admin.nombre_usuario)
        respuesta = self.client.get(reverse("auditoria:consulta"), {"tabla": "vehiculo", "accion": "MODIFICACION"})
        # Se muestra con nombres legibles, no con los de la base.
        self.assertContains(respuesta, "Estado del vehículo")
        self.assertContains(respuesta, "Alquilado")
        self.assertNotContains(respuesta, "ESTADO_OPERATIVO")
        vacia = self.client.get(reverse("auditoria:consulta"), {"tabla": "cliente"})
        self.assertContains(vacia, "No hay registros de auditoría")
