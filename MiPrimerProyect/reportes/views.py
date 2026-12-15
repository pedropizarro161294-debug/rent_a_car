"""Reportes de gestión: toman los datos que generan todos los procesos
(alquiler, pagos, entrega/recepción y mantenimiento) para un período."""
from django.db.models import Count, Q, Sum
from django.core.paginator import Paginator
from django.shortcuts import render
from django.utils import timezone

from miprimerapp.models import CargoContrato, ContratoAlquiler, DetalleContrato, Mantenimiento, Pago, Vehiculo
from alquileres.servicios import anotar_saldo
from miprimerapp.fechas import entre_fechas
from usuarios.seguridad import permiso_requerido

from . import consolidados
from .forms import CargosAdicionalesForm, DeudoresForm, PeriodoForm, RankingClientesForm, RentabilidadForm


def _barras(items):
    """[(texto, valor, detalle)] -> filas para dibujar barras horizontales (ancho en % del mayor)."""
    mayor = max((valor or 0 for _, valor, _ in items), default=0) or 1
    return [
        {"texto": texto, "valor": valor or 0, "detalle": detalle, "ancho": round(100 * (valor or 0) / mayor)}
        for texto, valor, detalle in items
    ]


@permiso_requerido("reportes.consultar")
def tablero(request):
    """Resumen visual del período: 4 números grandes, barras y los primeros 5 de cada lista."""
    form = PeriodoForm(request.GET or None)
    desde, hasta = form.periodo()

    contratos = ContratoAlquiler.objects.filter(**entre_fechas("fecha_contrato", desde, hasta))
    validos = contratos.exclude(estado="ANULADO")
    alquileres = validos.aggregate(cantidad=Count("pk"), total=Sum("monto_total"))
    # Los tres importes se calculan sobre los MISMOS alquileres (los registrados en el período,
    # sin anulados), así siempre se cumple: Facturado − Cobrado = Falta cobrar.
    #   Facturado = alquiler + sus cargos extra (demora, combustible, mantenimiento cobrado)
    #   Cobrado   = pagos registrados de esos alquileres (aunque se hayan pagado después)
    cargos = CargoContrato.objects.filter(id_contrato__in=validos)
    recargos = cargos.aggregate(total=Sum("importe"))["total"] or 0
    nombres_cargo = dict(CargoContrato.TIPO_CARGO)
    cargos_por_tipo = _barras([
        (nombres_cargo[f["tipo_cargo"]], f["total"], f"{f['cantidad']} cargo{'s' if f['cantidad'] != 1 else ''}")
        for f in cargos.values("tipo_cargo").annotate(cantidad=Count("pk"), total=Sum("importe")).order_by("-total")
    ])
    por_estado = _barras([
        (texto, contratos.filter(estado=valor).count(), "") for valor, texto in ContratoAlquiler.ESTADO_CONTRATO
    ])

    pagos = Pago.objects.filter(estado="REGISTRADO", id_contrato__in=validos)
    medios = dict(Pago.MEDIO_PAGO)
    cobros = _barras([
        (medios.get(c["medio_pago"], c["medio_pago"]), c["total"], f"{c['cantidad']} pago{'s' if c['cantidad'] != 1 else ''}")
        for c in pagos.values("medio_pago").annotate(cantidad=Count("pk"), total=Sum("importe")).order_by("-total")
    ])
    total_cobrado = pagos.aggregate(total=Sum("importe"))["total"] or 0

    vehiculos = (
        DetalleContrato.objects.filter(id_contrato__in=validos)
        .values("id_vehiculo", "id_vehiculo__patente", "id_vehiculo__marca", "id_vehiculo__modelo")
        .annotate(alquileres=Count("id_contrato"), dias=Sum("cantidad_dias"), ingresos=Sum("subtotal"))
        .order_by("-alquileres", "-ingresos")[:5]
    )
    clientes = (
        validos.values("id_cliente", "id_cliente__apellido", "id_cliente__nombre")
        .annotate(alquileres=Count("pk"), total=Sum("monto_total"))
        .order_by("-total")[:5]
    )

    # Alquileres del período que todavía deben algo (se muestran los 5 mayores).
    con_saldo = [
        (c, c.saldo_a_cobrar)
        for c in anotar_saldo(validos).filter(saldo_a_cobrar__gt=0).select_related("id_cliente").order_by("-saldo_a_cobrar")
    ]
    facturado = (alquileres["total"] or 0) + recargos
    total_pendiente = facturado - total_cobrado

    flota = _barras([
        (texto, Vehiculo.objects.filter(estado="ACTIVO", estado_operativo=valor).count(), "")
        for valor, texto in Vehiculo.ESTADO_OPERATIVO
    ])
    total_flota = sum(f["valor"] for f in flota)

    resumen_mant = Mantenimiento.objects.filter(fecha_mantenimiento__range=(desde, hasta)).aggregate(
        cantidad=Count("pk"),
        desde_devolucion=Count("pk", filter=Q(id_recepcion__isnull=False)),
        pendientes=Count("pk", filter=Q(estado="PENDIENTE")),
        costo=Sum("costo", filter=Q(estado="FINALIZADO")),
    )

    return render(
        request,
        "reportes/tablero.html",
        {
            "form": form,
            "desde": desde,
            "hasta": hasta,
            "alquileres": alquileres,
            "recargos": recargos,
            "cargos_por_tipo": cargos_por_tipo,
            "facturado": facturado,
            "por_estado": por_estado,
            "cobros": cobros,
            "total_cobrado": total_cobrado,
            "vehiculos": vehiculos,
            "clientes": clientes,
            "con_saldo": con_saldo[:5],
            "cantidad_con_saldo": len(con_saldo),
            "total_pendiente": total_pendiente,
            "flota": flota,
            "total_flota": total_flota,
            "resumen_mant": resumen_mant,
        },
    )


# ---------------------------------------------------------------- Parcial 2: reportes consolidados
FILAS_POR_PAGINA = 10


def _consolidado(request, form, reporte, nombre_url):
    """Muestra el reporte en una grilla paginada con totales al pie, o la versión para
    exportar a PDF (?exportar=pdf) con encabezado institucional y pie con filtros,
    usuario, fecha y hora."""
    filtros = request.GET.copy()
    filtros.pop("pagina", None)
    filtros.pop("exportar", None)
    contexto = {
        "form": form,
        "reporte": reporte,
        "nombre_url": nombre_url,
        "filtros": filtros.urlencode(),
        "filtros_texto": form.filtros_aplicados(),
        "generado": timezone.localtime(),
    }
    if request.GET.get("exportar") == "pdf":
        return render(request, "reportes/consolidado_pdf.html", contexto)
    contexto["pagina"] = Paginator(reporte.filas, FILAS_POR_PAGINA).get_page(request.GET.get("pagina"))
    return render(request, "reportes/consolidado.html", contexto)


def _filtro(form, nombre):
    return form.cleaned_data.get(nombre) if form.is_valid() else None


@permiso_requerido("reportes.consolidados")
def ranking_clientes(request):
    form = RankingClientesForm(request.GET or None)
    desde, hasta = form.periodo()
    reporte = consolidados.ranking_clientes(desde, hasta, _filtro(form, "estado") or "")
    return _consolidado(request, form, reporte, "reportes:ranking_clientes")


@permiso_requerido("reportes.consolidados")
def deudores(request):
    form = DeudoresForm(request.GET or None)
    desde, hasta = form.periodo()
    reporte = consolidados.deudores(desde, hasta, _filtro(form, "tramo") or "")
    return _consolidado(request, form, reporte, "reportes:deudores")


# Reporte sensible (costos y márgenes): solo perfiles con reportes.rentabilidad (Administrador).
@permiso_requerido("reportes.rentabilidad")
def rentabilidad(request):
    form = RentabilidadForm(request.GET or None)
    desde, hasta = form.periodo()
    reporte = consolidados.rentabilidad_vehiculos(desde, hasta, _filtro(form, "categoria"))
    return _consolidado(request, form, reporte, "reportes:rentabilidad")


@permiso_requerido("reportes.consolidados")
def cargos_adicionales(request):
    form = CargosAdicionalesForm(request.GET or None)
    desde, hasta = form.periodo()
    reporte = consolidados.cargos_adicionales(desde, hasta, _filtro(form, "tipo") or "")
    return _consolidado(request, form, reporte, "reportes:cargos_adicionales")


# ---------------------------------------------------------------- Parcial 2 (M1): gráficos de analitica.py
import subprocess  # noqa: E402
from datetime import datetime  # noqa: E402
import sys  # noqa: E402
from pathlib import Path  # noqa: E402

from django.conf import settings  # noqa: E402
from django.contrib import messages  # noqa: E402
from django.http import FileResponse, Http404  # noqa: E402
from django.shortcuts import redirect  # noqa: E402
from django.views.decorators.http import require_POST  # noqa: E402

CARPETA_ANALITICA = Path(settings.BASE_DIR).parent / "analitica"
GRAFICOS = [
    ("5_dashboard_ejecutivo.png", "Tablero general", "Indicadores y gráficos combinados con GridSpec."),
    ("1_barras_alquileres_por_categoria.png", "Alquileres por mes y categoría", "Barras agrupadas."),
    ("2_donut_medios_de_pago.png", "Cobros por medio de pago", "Gráfico de dona."),
    ("3_lineas_facturacion_vs_objetivo.png", "Facturación mensual vs. objetivo", "Líneas con tendencia y media móvil."),
    ("4_heatmap_dia_hora.png", "Alquileres por día y hora", "Mapa de calor."),
    ("6_barras_cargos_adicionales.png", "Cargos adicionales por mes", "Demora, combustible faltante y mantenimiento cobrado al cliente (barras apiladas)."),
    ("7_mantenimiento_por_motivo.png", "Pagos de mantenimiento por motivo", "En qué se gasta y quién lo paga: empresa o cliente."),
]


def _argumentos_conexion():
    """Pasa a analitica.py la misma base de datos que usa el sistema."""
    db = settings.DATABASES["default"]
    if "sqlite" in db["ENGINE"]:
        return ["--sqlite", str(db["NAME"])]
    return [
        "--host", db.get("HOST") or "127.0.0.1", "--puerto", str(db.get("PORT") or 3306),
        "--usuario", db.get("USER") or "root", "--clave", db.get("PASSWORD") or "", "--base", db["NAME"],
    ]


@permiso_requerido("reportes.consultar")
def graficos(request):
    form = RentabilidadForm()  # desde / hasta / categoría para regenerar
    carpeta = CARPETA_ANALITICA / "graficos"
    lista = []
    for archivo, titulo, detalle in GRAFICOS:
        ruta = carpeta / archivo
        if ruta.exists():
            lista.append({
                "archivo": archivo, "titulo": titulo, "detalle": detalle, "version": int(ruta.stat().st_mtime),
                # Los gráficos 1 a 4 ya están dentro del tablero (5): se muestran aparte solo a pedido.
                "en_tablero": archivo[0] in "1234",
            })
    generado = max((carpeta / g["archivo"]).stat().st_mtime for g in lista) if lista else None
    return render(request, "reportes/graficos.html", {
        "form": form, "graficos": lista,
        "generado": datetime.fromtimestamp(generado, tz=timezone.get_current_timezone()) if generado else None,
    })


@require_POST
@permiso_requerido("reportes.consultar")
def generar_graficos(request):
    """Ejecuta analitica/analitica.py con el Python del sistema y vuelve a la galería."""
    form = RentabilidadForm(request.POST)
    comando = [sys.executable, str(CARPETA_ANALITICA / "analitica.py"), *_argumentos_conexion()]
    if form.is_valid():
        d = form.cleaned_data
        if d.get("fecha_desde"):
            comando += ["--desde", d["fecha_desde"].isoformat()]
        if d.get("fecha_hasta"):
            comando += ["--hasta", d["fecha_hasta"].isoformat()]
        if d.get("categoria"):
            comando += ["--categoria", d["categoria"].nombre_categoria]
    try:
        r = subprocess.run(comando, capture_output=True, text=True, timeout=180, cwd=CARPETA_ANALITICA.parent)
    except (OSError, subprocess.TimeoutExpired) as e:
        messages.error(request, f"No se pudo ejecutar analitica.py: {e}")
        return redirect("reportes:graficos")
    if r.returncode == 0:
        messages.success(request, "Gráficos generados de nuevo con los datos actuales.")
    else:
        salida = (r.stderr or r.stdout).strip().splitlines()
        detalle = salida[-1] if salida else f"código {r.returncode}"
        if "No module named" in detalle:
            detalle += " (instalá las librerías con: python -m pip install numpy pandas matplotlib mysqlclient)"
        messages.error(request, f"analitica.py terminó con error: {detalle}")
    return redirect("reportes:graficos")


@permiso_requerido("reportes.consultar")
def grafico_imagen(request, archivo):
    if archivo not in {g[0] for g in GRAFICOS}:
        raise Http404
    ruta = CARPETA_ANALITICA / "graficos" / archivo
    if not ruta.exists():
        raise Http404
    return FileResponse(open(ruta, "rb"), content_type="image/png")
