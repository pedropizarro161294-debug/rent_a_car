"""Parcial 2 (M2): reportes consolidados (cruce de procesos, filtros, totales, PDF y permisos)."""
from datetime import timedelta
from decimal import Decimal

from django.urls import reverse

from alquileres import servicios
from alquileres.tests import BaseAlquiler
from mantenimiento import servicios as mant
from usuarios.tests import ingresar

from . import consolidados

ESTADO = dict(kilometraje=1000, nivel_combustible="LLENO", estado_vehiculo="Sin daños")


class ConsolidadosTests(BaseAlquiler):
    def setUp(self):
        super().setUp()
        # Alquiler de 2 vehículos por 2 días (40.000), pagado, entregado y devuelto
        # con 5.000 de otros cargos impagos; el v2 vuelve con falla y se repara por 7.000.
        self.contrato = servicios.registrar_alquiler(
            cliente=self.cliente, vehiculos=[self.v1, self.v2], fecha_inicio=self.hoy, fecha_fin=self.hoy + timedelta(days=2),
            porcentaje_descuento=Decimal("0"), condiciones="", usuario=self.empleado,
        )
        servicios.registrar_pago(self.contrato, importe=self.contrato.saldo(), medio_pago="EFECTIVO", datos_tarjeta="",
                                 comprobante_bancario="", usuario=self.empleado)
        for v in (self.v1, self.v2):
            servicios.registrar_entrega(self.contrato, v, usuario=self.empleado, **ESTADO)
        servicios.registrar_recepcion(self.contrato, self.v1, **dict(ESTADO, kilometraje=1200), informe_devolucion="",
                                      otros_cargos=Decimal("5000"), requiere_mantenimiento=False, usuario=self.empleado)
        servicios.registrar_recepcion(self.contrato, self.v2, **dict(ESTADO, kilometraje=1200), informe_devolucion="Ruido",
                                      otros_cargos=0, requiere_mantenimiento=True, usuario=self.empleado)
        mant.finalizar_mantenimiento(self.v2.mantenimientos.get(), descripcion="Cambio de rulemán", costo=Decimal("7000"), usuario=self.admin)
        self.desde, self.hasta = self.hoy - timedelta(days=1), self.hoy

    def test_ranking_cruza_alquiler_pagos_y_recargos(self):
        r = consolidados.ranking_clientes(self.desde, self.hasta)
        fila = r.filas[0]
        self.assertEqual(fila[1]["t"], "López, Ana")
        self.assertEqual(fila[3]["t"], "$45.000,00")  # 40.000 + 5.000 de recargo
        self.assertEqual(fila[4]["t"], "$5.000,00")  # saldo: se cobraron 40.000
        self.assertEqual(r.totales[3]["t"], "$45.000,00")

    def test_ranking_filtra_por_estado(self):
        self.assertEqual(consolidados.ranking_clientes(self.desde, self.hasta, "CONFIRMADO").filas, [])

    def test_deudores_con_antiguedad(self):
        r = consolidados.deudores(self.desde, self.hasta)
        self.assertEqual(len(r.filas), 1)
        self.assertEqual(r.filas[0][3]["t"], "0 a 30 días")
        self.assertEqual(r.filas[0][4]["t"], "$5.000,00")
        self.assertEqual(consolidados.deudores(self.desde, self.hasta, "MAS_60").filas, [])

    def test_rentabilidad_resta_costo_de_mantenimiento(self):
        r = consolidados.rentabilidad_vehiculos(self.desde, self.hasta)
        por_patente = {f[0]["t"]: f for f in r.filas}
        self.assertEqual(por_patente["AC456EF"][4]["t"], "$20.000,00")  # 2 días x 10.000
        self.assertEqual(por_patente["AC456EF"][5]["t"], "$7.000,00")
        self.assertEqual(por_patente["AC456EF"][6]["t"], "$13.000,00")
        self.assertEqual(por_patente["AB123CD"][4]["t"], "$25.000,00")  # 20.000 + 5.000 de recargo
        self.assertEqual(por_patente["AB123CD"][6]["t"], "$25.000,00")
        self.assertEqual(r.totales[6]["t"], "$38.000,00")

    def test_pantalla_paginada_y_pdf_con_pie(self):
        ingresar(self.client, self.empleado.nombre_usuario)
        url = reverse("reportes:ranking_clientes")
        r = self.client.get(url, {"fecha_desde": self.desde.isoformat(), "fecha_hasta": self.hasta.isoformat()})
        self.assertContains(r, "<tfoot>")
        self.assertContains(r, "López, Ana")
        pdf = self.client.get(url, {"fecha_desde": self.desde.isoformat(), "exportar": "pdf"})
        self.assertTemplateUsed(pdf, "reportes/consolidado_pdf.html")
        self.assertContains(pdf, "Filtros aplicados:")
        self.assertContains(pdf, self.empleado.nombre_usuario)
        self.assertContains(pdf, f"Período: {self.desde:%d/%m/%Y}")

    def test_resumen_con_numeros_y_barras(self):
        ingresar(self.client, self.admin.nombre_usuario)
        r = self.client.get(reverse("reportes:tablero"), {"fecha_desde": self.desde.isoformat(), "fecha_hasta": self.hasta.isoformat()})
        self.assertContains(r, "Falta cobrar")
        self.assertContains(r, "$5.000")  # cargo de 5.000 impago
        # Los tres números cierran: Facturado − Cobrado = Falta cobrar.
        self.assertEqual(r.context["facturado"], Decimal("45000.00"))
        self.assertEqual(r.context["total_cobrado"], Decimal("40000.00"))
        self.assertEqual(r.context["total_pendiente"], Decimal("5000.00"))
        self.assertEqual(r.context["cantidad_con_saldo"], 1)
        self.assertContains(r, 'class="lista-datos"')
        self.assertContains(r, "López, Ana")

    def test_mantenimiento_muestra_quien_paga(self):
        ingresar(self.client, self.admin.nombre_usuario)
        r = self.client.get(reverse("mantenimiento:consulta"))
        self.assertContains(r, "Daño al devolver")
        self.assertContains(r, "Empresa")  # los 7.000 del rulemán no se cobraron al cliente
        self.assertNotContains(r, "Pago por")

    def test_arreglo_sin_costo_lo_paga_la_empresa(self):
        self.v2.mantenimientos.update(costo=0)
        ingresar(self.client, self.admin.nombre_usuario)
        for filtro in ({}, {"paga": "EMPRESA"}):
            r = self.client.get(reverse("mantenimiento:consulta"), filtro)
            self.assertContains(r, "Sin costo")
            self.assertContains(r, "<td>Empresa</td>", html=True)
        r = self.client.get(reverse("mantenimiento:consulta"), {"paga": "CLIENTE"})
        self.assertNotContains(r, "Sin costo")

    def test_rentabilidad_restringida_al_administrador(self):
        ingresar(self.client, self.empleado.nombre_usuario)
        r = self.client.get(reverse("reportes:rentabilidad"))
        self.assertRedirects(r, reverse("inicio"), fetch_redirect_response=False)
        self.client.get(reverse("logout"))
        ingresar(self.client, self.admin.nombre_usuario)
        self.assertEqual(self.client.get(reverse("reportes:rentabilidad")).status_code, 200)


class GraficosTests(BaseAlquiler):
    """La galería de gráficos (M1) ejecuta analitica.py con la base del sistema."""

    def test_generar_ejecuta_analitica_con_filtros(self):
        from unittest import mock

        ingresar(self.client, self.admin.nombre_usuario)
        self.assertEqual(self.client.get(reverse("reportes:graficos")).status_code, 200)
        with mock.patch("reportes.views.subprocess.run") as run:
            run.return_value = mock.Mock(returncode=0, stdout="ok", stderr="")
            r = self.client.post(reverse("reportes:generar_graficos"), {"fecha_desde": "2026-01-01", "fecha_hasta": "2026-06-30"})
        self.assertRedirects(r, reverse("reportes:graficos"))
        comando = run.call_args.args[0]
        self.assertTrue(comando[1].endswith("analitica.py"))
        # Le pasa la misma base que usa el sistema (SQLite en las pruebas, MySQL en la PC).
        self.assertTrue("--sqlite" in comando or "--host" in comando)
        self.assertEqual(comando[comando.index("--desde") + 1], "2026-01-01")

    def test_imagen_solo_de_la_lista(self):
        ingresar(self.client, self.admin.nombre_usuario)
        self.assertEqual(self.client.get(reverse("reportes:grafico_imagen", args=["settings.py"])).status_code, 404)

    def test_empleado_sin_permiso(self):
        ingresar(self.client, self.empleado.nombre_usuario)
        self.assertNotEqual(self.client.get(reverse("reportes:graficos")).status_code, 200)
