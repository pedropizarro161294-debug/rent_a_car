"""
Rent a Car - Módulo de Analítica y Visualización (Parcial N.º 2, módulo M1)
===========================================================================

Lee las tablas transaccionales de la MISMA base de datos del sistema (MySQL, con el
conector nativo mysqlclient / MySQLdb que ya usa Django) y genera visualizaciones
ejecutivas con numpy + pandas + matplotlib. Cada gráfico responde a una pregunta de
negocio y se exporta como PNG para el informe.

  1. Barras agrupadas  ¿Cuántos alquileres tuvo cada categoría de vehículo mes a mes?
  2. Donut             ¿Con qué medios de pago se cobra (participación en lo cobrado)?
  3. Líneas            ¿Se cumple el objetivo de facturación mensual? ¿Cuál es la tendencia?
  4. Heatmap           ¿Qué días y en qué horarios se concentran los alquileres?
  5. Dashboard         Tablero ejecutivo con KPIs y 4 gráficos (GridSpec).
  6. Barras apiladas   ¿Cuánto se cobra por mes en cargos adicionales y por qué concepto
                       (demora, combustible faltante, mantenimiento cobrado al cliente)?
  7. Barras horiz.     ¿En qué se gasta el mantenimiento (motivo del pago) y quién lo paga?

Uso (desde la carpeta del proyecto, con la base levantada):

    pip install -r analitica/requirements-analitica.txt
    python analitica/analitica.py                                  # últimos 12 meses
    python analitica/analitica.py --desde 2026-01-01 --hasta 2026-06-30
    python analitica/analitica.py --categoria "Camioneta 4x4" --salida informe/
    python analitica/analitica.py --sqlite MiPrimerProyect/db.sqlite3   # base SQLite de prueba

Los datos de conexión por defecto son los de MiPrimerProyect/settings.py y se pueden
cambiar con parámetros (--host, --puerto, --usuario, --clave, --base) o con las
variables de entorno DB_HOST, DB_PORT, DB_USER, DB_PASSWORD, DB_NAME.

Es reproducible: mismos datos + mismos parámetros = mismos gráficos.
"""
import argparse
import os
import sqlite3
import sys
from datetime import date, timedelta
from pathlib import Path

import matplotlib

matplotlib.use("Agg")  # genera los PNG sin abrir ventanas (sirve también en un servidor)
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.gridspec import GridSpec  # noqa: E402
from matplotlib.ticker import FuncFormatter  # noqa: E402

# ----------------------------------------------------------------------------- estilo
# Paleta categórica en orden fijo (cada categoría conserva siempre su color) validada
# para daltonismo; secuencial de un solo tono para el heatmap.
COLORES = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#6a4ce2"]
TINTA, TINTA_SUAVE, GRILLA = "#191919", "#666666", "#e6e6e6"
BIEN, MAL = "#008a17", "#ec4647"
DIAS_SEMANA = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]
MESES = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]

plt.rcParams.update({
    "font.family": "DejaVu Sans",
    "font.size": 10,
    "axes.edgecolor": GRILLA,
    "axes.labelcolor": TINTA_SUAVE,
    "axes.titleweight": "bold",
    "axes.titlesize": 13,
    "axes.titlelocation": "left",
    "axes.spines.top": False,
    "axes.spines.right": False,
    "axes.grid": True,
    "axes.grid.axis": "y",
    "grid.color": GRILLA,
    "grid.linewidth": 0.8,
    "xtick.color": TINTA_SUAVE,
    "ytick.color": TINTA_SUAVE,
    "legend.frameon": False,
    "figure.facecolor": "white",
    "savefig.dpi": 150,
    "savefig.bbox": "tight",
})


def pesos(valor, decimales=0):
    """Formato argentino: 1234567.8 -> $1.234.568"""
    texto = f"{valor:,.{decimales}f}".replace(",", "X").replace(".", ",").replace("X", ".")
    return f"${texto}"


def millones(valor, _pos=None):
    return f"${valor / 1e6:,.1f} M".replace(".", ",")



# ----------------------------------------------------------------------------- conexión
def conectar(args):
    """Conexión con el conector nativo de la base del proyecto."""
    if args.sqlite:
        return sqlite3.connect(args.sqlite)
    try:
        import MySQLdb  # mysqlclient: el mismo conector que usa Django (settings.py)
    except ImportError:
        sys.exit("Falta el conector de MySQL: pip install mysqlclient")
    return MySQLdb.connect(
        host=args.host, port=args.puerto, user=args.usuario, passwd=args.clave, db=args.base, charset="utf8mb4"
    )


def consultar(conexion, sql):
    """Ejecuta un SELECT y devuelve un DataFrame (columnas en minúscula)."""
    cursor = conexion.cursor()
    cursor.execute(sql)
    columnas = [c[0].lower() for c in cursor.description]
    filas = cursor.fetchall()
    cursor.close()
    return pd.DataFrame(list(filas), columns=columnas)


def a_hora_local(serie, zona):
    """Django guarda las fechas y horas en UTC (USE_TZ = True): se pasan a hora argentina."""
    return pd.to_datetime(serie, utc=True, format="mixed").dt.tz_convert(zona).dt.tz_localize(None)


def leer_datos(conexion, zona):
    """Lee las tablas transaccionales. Las uniones y cálculos se hacen después con pandas."""
    contratos = consultar(conexion, """
        SELECT c.ID_CONTRATO, c.NUMERO_CONTRATO, c.FECHA_CONTRATO, c.ID_CLIENTE, c.FECHA_INICIO, c.FECHA_FIN,
               c.CANTIDAD_DIAS, c.PORCENTAJE_DESCUENTO, c.MONTO_TOTAL, c.ESTADO,
               cl.APELLIDO, cl.NOMBRE
        FROM contrato_alquiler c
        JOIN cliente cl ON cl.ID_CLIENTE = c.ID_CLIENTE
    """)
    detalles = consultar(conexion, """
        SELECT d.ID_CONTRATO, d.ID_VEHICULO, d.CANTIDAD_DIAS AS DIAS_VEHICULO, d.SUBTOTAL,
               v.PATENTE, cat.NOMBRE_CATEGORIA AS CATEGORIA
        FROM detalle_contrato d
        JOIN vehiculo v ON v.ID_VEHICULO = d.ID_VEHICULO
        JOIN categoria_vehiculo cat ON cat.ID_CATEGORIA = v.ID_CATEGORIA
    """)
    pagos = consultar(conexion, "SELECT ID_PAGO, ID_CONTRATO, IMPORTE, MEDIO_PAGO, FECHA_PAGO, ESTADO FROM pago")
    # Cargos adicionales (demora, combustible, mantenimiento cobrado al cliente, otros) de cargo_contrato.
    recepciones = consultar(conexion, """
        SELECT ID_CONTRATO, ID_MANTENIMIENTO, FECHA_CARGO AS FECHA_RECEPCION, TIPO_CARGO, CANTIDAD,
               IMPORTE AS IMPORTE_RECARGO
        FROM cargo_contrato
    """)
    mantenimientos = consultar(conexion, """
        SELECT m.ID_MANTENIMIENTO, m.ID_VEHICULO, m.FECHA_MANTENIMIENTO, m.TIPO_MANTENIMIENTO, m.COSTO, m.ESTADO,
               m.CONCEPTO_PAGO, m.DESCRIPCION
        FROM mantenimiento m
    """)
    vehiculos = consultar(conexion, """
        SELECT v.ID_VEHICULO, v.PATENTE, cat.NOMBRE_CATEGORIA AS CATEGORIA
        FROM vehiculo v JOIN categoria_vehiculo cat ON cat.ID_CATEGORIA = v.ID_CATEGORIA
        WHERE v.ESTADO = 'ACTIVO'
    """)
    try:
        objetivo = consultar(conexion, "SELECT VALOR FROM configuracion WHERE CLAVE = 'analitica.objetivo_facturacion_mensual'")
        objetivo = float(str(objetivo.iloc[0, 0]).replace(",", ".")) if len(objetivo) else None
    except Exception:  # noqa: BLE001 - base sin la tabla configuracion (antes del Parcial 2)
        objetivo = None

    # Tipos: importes a float (numpy), fechas a datetime local.
    for df, cols in [(contratos, ["monto_total", "porcentaje_descuento"]), (detalles, ["subtotal"]),
                     (pagos, ["importe"]), (recepciones, ["importe_recargo", "cantidad"]), (mantenimientos, ["costo"])]:
        for c in cols:
            df[c] = pd.to_numeric(df[c]).astype(float)
    contratos["fecha_contrato"] = a_hora_local(contratos["fecha_contrato"], zona)
    contratos["fecha_inicio"] = pd.to_datetime(contratos["fecha_inicio"])
    pagos["fecha_pago"] = a_hora_local(pagos["fecha_pago"], zona)
    recepciones["fecha_recepcion"] = a_hora_local(recepciones["fecha_recepcion"], zona)
    mantenimientos["fecha_mantenimiento"] = pd.to_datetime(mantenimientos["fecha_mantenimiento"])
    return contratos, detalles, pagos, recepciones, mantenimientos, vehiculos, objetivo


# ----------------------------------------------------------------------------- transformación
def preparar(datos, desde, hasta, categoria):
    """Filtra por período y categoría y arma las tablas que usan los gráficos."""
    contratos, detalles, pagos, recepciones, mantenimientos, vehiculos, objetivo = datos
    en_rango = lambda s: (s >= pd.Timestamp(desde)) & (s < pd.Timestamp(hasta) + pd.Timedelta(days=1))  # noqa: E731

    validos = contratos[(contratos.estado != "ANULADO") & en_rango(contratos.fecha_contrato)].copy()
    # merge: cada renglón del contrato con su vehículo y categoría.
    renglones = detalles.merge(validos, on="id_contrato", how="inner")
    renglones["ingreso_neto"] = renglones.subtotal * (1 - renglones.porcentaje_descuento / 100)
    if categoria:
        renglones = renglones[renglones.categoria == categoria]
        validos = validos[validos.id_contrato.isin(renglones.id_contrato)]
        vehiculos = vehiculos[vehiculos.categoria == categoria]
    ids = set(validos.id_contrato)

    cobros = pagos[(pagos.estado == "REGISTRADO") & en_rango(pagos.fecha_pago) & pagos.id_contrato.isin(ids if categoria else pagos.id_contrato)]
    recargos = recepciones[en_rango(recepciones.fecha_recepcion) & recepciones.id_contrato.isin(ids if categoria else recepciones.id_contrato)]
    mant = mantenimientos[en_rango(mantenimientos.fecha_mantenimiento) & mantenimientos.id_vehiculo.isin(vehiculos.id_vehiculo)]
    return {
        "contratos": validos, "renglones": renglones, "cobros": cobros, "recargos": recargos,
        "mantenimientos": mant, "vehiculos": vehiculos, "objetivo": objetivo,
        "anulados": int(((contratos.estado == "ANULADO") & en_rango(contratos.fecha_contrato)).sum()),
    }


def facturacion_mensual(t, desde, hasta):
    """Serie mensual de facturación = alquileres (por mes de registro) + recargos (por mes de devolución).
    resample('MS') completa con 0 los meses sin movimiento."""
    alquileres = t["contratos"].set_index("fecha_contrato")["monto_total"].resample("MS").sum()
    recargos = t["recargos"].set_index("fecha_recepcion")["importe_recargo"].resample("MS").sum()
    meses = pd.date_range(pd.Timestamp(desde).replace(day=1), pd.Timestamp(hasta).replace(day=1), freq="MS")
    serie = alquileres.reindex(meses, fill_value=0) + recargos.reindex(meses, fill_value=0)
    return serie.rename("facturacion")


def kpis(t, desde, hasta):
    """Indicadores con numpy: sumas, medias, percentiles y desvíos."""
    montos = t["contratos"].monto_total.to_numpy()
    dias = t["contratos"].cantidad_dias.to_numpy()
    cobrado = t["cobros"].importe.to_numpy()
    dias_periodo = (hasta - desde).days + 1
    capacidad = max(len(t["vehiculos"]), 1) * dias_periodo
    facturado = np.sum(montos) + np.sum(t["recargos"].importe_recargo.to_numpy())
    return {
        "alquileres": int(montos.size),
        "facturado": float(facturado),
        "cobrado": float(np.sum(cobrado)),
        "ticket_medio": float(np.mean(montos)) if montos.size else 0.0,
        "ticket_desvio": float(np.std(montos)) if montos.size else 0.0,
        "ticket_p90": float(np.percentile(montos, 90)) if montos.size else 0.0,
        "dias_mediana": float(np.median(dias)) if dias.size else 0.0,
        "dias_p90": float(np.percentile(dias, 90)) if dias.size else 0.0,
        "ocupacion": float(np.clip(np.sum(t["renglones"].dias_vehiculo.to_numpy()) / capacidad * 100, 0, 100)),
        "costo_mantenimiento": float(np.sum(t["mantenimientos"].loc[t["mantenimientos"].estado == "FINALIZADO", "costo"].to_numpy())),
        "anulados": t["anulados"],
    }


# ----------------------------------------------------------------------------- gráficos
def eje_meses(ax, indice):
    ax.set_xticks(range(len(indice)))
    ax.set_xticklabels([f"{MESES[p.month - 1]}\n{p.year}" if (i == 0 or p.month == 1) else MESES[p.month - 1] for i, p in enumerate(indice)])


def colores_categoria(categorias):
    """Color fijo por categoría (orden alfabético), aunque el filtro deje una sola."""
    return {c: COLORES[i % len(COLORES)] for i, c in enumerate(sorted(categorias))}


def g1_barras_categoria(t, desde, hasta, ax, todas_las_categorias, compacto=False):
    """Pregunta 1: ¿cuántos alquileres tuvo cada categoría, mes a mes? (barras agrupadas)"""
    r = t["renglones"].copy()
    r["mes"] = r.fecha_contrato.dt.to_period("M")
    # pivot_table: filas = mes, columnas = categoría, valores = cantidad de alquileres.
    tabla = r.pivot_table(index="mes", columns="categoria", values="id_contrato", aggfunc="count", fill_value=0)
    meses = pd.period_range(pd.Timestamp(desde), pd.Timestamp(hasta), freq="M")
    tabla = tabla.reindex(meses, fill_value=0)
    colores = colores_categoria(todas_las_categorias)
    n = max(len(tabla.columns), 1)
    ancho = 0.8 / n
    x = np.arange(len(tabla))
    for i, categoria in enumerate(tabla.columns):
        ax.bar(x + (i - (n - 1) / 2) * ancho, tabla[categoria], width=ancho * 0.9, color=colores[categoria], label=categoria)
    eje_meses(ax, tabla.index.to_timestamp())
    ax.set_ylabel("Alquileres registrados")
    ax.set_ylim(top=tabla.to_numpy().max() * 1.18 if tabla.size else 1)
    ax.legend(ncol=n, loc="upper left")
    if not compacto:
        total = tabla.sum()
        lider = total.idxmax() if len(total) else "-"
        ax.set_title("1. Alquileres por mes y categoría de vehículo", pad=26)
        ax.text(0, 1.03, f"{int(total.sum())} alquileres en el período · categoría con más alquileres: {lider}",
                transform=ax.transAxes, color=TINTA_SUAVE)
    else:
        ax.set_title("Alquileres por mes y categoría")
    return tabla


def g2_donut_medios(t, ax, compacto=False):
    """Pregunta 2: ¿con qué medios de pago se cobra? (participación de cada medio en lo cobrado)"""
    nombres = {"EFECTIVO": "Efectivo", "TARJETA": "Tarjeta", "TRANSFERENCIA": "Transferencia"}
    por_medio = t["cobros"].groupby("medio_pago")["importe"].sum().sort_values(ascending=False)
    orden = ["TARJETA", "TRANSFERENCIA", "EFECTIVO"]  # color fijo por medio
    por_medio = por_medio.reindex([m for m in orden if m in por_medio.index])
    total = por_medio.sum()
    if total == 0:
        ax.text(0.5, 0.5, "Sin cobros en el período", ha="center", va="center", transform=ax.transAxes)
        ax.axis("off")
        return por_medio
    colores = [COLORES[orden.index(m)] for m in por_medio.index]
    porcentajes = por_medio / total * 100
    cunas, _ = ax.pie(por_medio, colors=colores, startangle=90, counterclock=False,
                      wedgeprops={"width": 0.38, "edgecolor": "white", "linewidth": 2})
    for cuna, medio, pct, valor in zip(cunas, por_medio.index, porcentajes, por_medio):
        angulo = np.deg2rad((cuna.theta1 + cuna.theta2) / 2)
        x, y = np.cos(angulo), np.sin(angulo)
        texto = f"{nombres[medio]}\n{pct:.1f} %".replace(".", ",") if compacto else f"{nombres[medio]}\n{pct:.1f} % · {millones(valor)}".replace(".", ",", 1)
        ax.annotate(texto, xy=(0.81 * x, 0.81 * y), xytext=(1.25 * x, 1.18 * y), ha="center", va="center",
                    color=TINTA, fontsize=9 if compacto else 10,
                    arrowprops={"arrowstyle": "-", "color": TINTA_SUAVE, "linewidth": 0.8})
    ax.text(0, 0.06, millones(total), ha="center", va="center", fontsize=13 if compacto else 17, fontweight="bold", color=TINTA)
    ax.text(0, -0.16, "cobrado", ha="center", va="center", color=TINTA_SUAVE)
    ax.set_aspect("equal")
    ax.set_title("Cobros por medio de pago" if compacto else "2. Participación de cada medio de pago en lo cobrado")
    return por_medio


def g3_lineas_objetivo(serie, objetivo, ax, hasta, compacto=False):
    """Pregunta 3: ¿se cumple el objetivo mensual de facturación? ¿cuál es la tendencia?
    Si el período termina antes de fin de mes, el último mes está incompleto: se muestra
    con un punto hueco y no entra en la tendencia ni en el cumplimiento del objetivo."""
    x = np.arange(len(serie))
    y = serie.to_numpy()
    parcial = (pd.Timestamp(hasta) + pd.Timedelta(days=1)).month == pd.Timestamp(hasta).month
    cerrados = len(y) - 1 if parcial and len(y) > 1 else len(y)
    y_cerrados = y[:cerrados]
    ax.plot(x[:cerrados], y_cerrados, color=COLORES[0], linewidth=2, marker="o", markersize=5, label="Facturación real", zorder=3)
    if cerrados < len(y):
        ax.plot(x[cerrados - 1:], y[cerrados - 1:], color=COLORES[0], linewidth=1.5, linestyle=":", zorder=3)
        ax.plot(x[-1], y[-1], marker="o", markersize=7, markerfacecolor="white", markeredgecolor=COLORES[0], zorder=4,
                linestyle="none", label="Mes en curso (parcial)")
    if objetivo:
        meta = np.full_like(y, objetivo, dtype=float)
        ax.plot(x, meta, color=TINTA_SUAVE, linewidth=1.5, linestyle="--", label=f"Objetivo ({millones(objetivo)})")
        # fill_between: verde = sobrecumplimiento, rojo = déficit.
        xc, mc = x[:cerrados], meta[:cerrados]
        ax.fill_between(xc, y_cerrados, mc, where=y_cerrados >= mc, interpolate=True, color=BIEN, alpha=0.15, label="Sobre el objetivo")
        ax.fill_between(xc, y_cerrados, mc, where=y_cerrados < mc, interpolate=True, color=MAL, alpha=0.15, label="Debajo del objetivo")
    if cerrados >= 3:
        # Tendencia lineal por mínimos cuadrados (numpy.polyfit) y media móvil de 3 meses (pandas.rolling).
        xc = x[:cerrados]
        pendiente, ordenada = np.polyfit(xc, y_cerrados, 1)
        signo = "+" if pendiente >= 0 else "−"
        ax.plot(xc, pendiente * xc + ordenada, color=COLORES[1], linewidth=1.5,
                label=f"Tendencia ({signo}{millones(abs(pendiente))} por mes)")
        if not compacto:
            ax.plot(xc, serie.iloc[:cerrados].rolling(3, min_periods=1).mean().to_numpy(), color=COLORES[2], linewidth=1.5,
                    linestyle=(0, (1, 2)), label="Media móvil 3 meses")
    eje_meses(ax, serie.index)
    ax.yaxis.set_major_formatter(FuncFormatter(millones))
    ax.set_ylim(bottom=0)
    ax.legend(loc="lower left", ncol=3 if not compacto else 2, fontsize=8.5 if compacto else 9)
    if compacto:
        ax.set_title("Facturación mensual vs. objetivo")
    else:
        ax.set_title("3. Facturación mensual vs. objetivo", pad=26)
        if objetivo:
            cumplidos = int((y_cerrados >= objetivo).sum())
            ax.text(0, 1.03, f"Se cumplió el objetivo en {cumplidos} de {len(y_cerrados)} meses cerrados · "
                    f"promedio mensual {millones(np.mean(y_cerrados))}", transform=ax.transAxes, color=TINTA_SUAVE)


def g4_heatmap(t, ax, fig=None, compacto=False):
    """Pregunta 4: ¿qué días y en qué horarios se concentran los alquileres?"""
    c = t["contratos"].copy()
    c["dia"] = c.fecha_contrato.dt.day_of_week
    c["hora"] = c.fecha_contrato.dt.hour
    horas = list(range(8, 21))
    matriz = (c.pivot_table(index="dia", columns="hora", values="id_contrato", aggfunc="count")
              .reindex(index=range(7), columns=horas).fillna(0))
    valores = matriz.to_numpy()
    imagen = ax.imshow(valores, cmap="Blues", aspect="auto", vmin=0)
    ax.set_xticks(range(len(horas)))
    ax.set_xticklabels([f"{h}h" for h in horas])
    ax.set_yticks(range(7))
    ax.set_yticklabels([d[:3] if compacto else d for d in DIAS_SEMANA])
    ax.grid(False)
    for s in ax.spines.values():
        s.set_visible(False)
    if not compacto:
        limite = valores.max() * 0.6 if valores.size else 0
        for i in range(valores.shape[0]):
            for j in range(valores.shape[1]):
                if valores[i, j]:
                    ax.text(j, i, int(valores[i, j]), ha="center", va="center", fontsize=8.5,
                            color="white" if valores[i, j] > limite else TINTA)
        barra = (fig or plt.gcf()).colorbar(imagen, ax=ax, fraction=0.03, pad=0.02)
        barra.set_label("Alquileres registrados")
        barra.outline.set_visible(False)
        i, j = np.unravel_index(np.argmax(valores), valores.shape)
        ax.set_title("4. Alquileres registrados por día de la semana y hora", pad=26)
        ax.text(0, 1.03, f"Pico: {DIAS_SEMANA[i].lower()} a las {horas[j]} h · {int(valores[i, j])} alquileres",
                transform=ax.transAxes, color=TINTA_SUAVE)
    else:
        ax.set_title("Alquileres por día y hora")
    return matriz


TIPOS_CARGO = [("DEMORA", "Recargo por demora"), ("COMBUSTIBLE", "Combustible faltante"),
               ("MANTENIMIENTO", "Mantenimiento cobrado al cliente"), ("OTRO", "Otros cargos")]


def g6_cargos_adicionales(t, desde, hasta, ax):
    """Pregunta 6: ¿cuánto se cobra por mes en cargos adicionales y por qué concepto?
    (barras apiladas por tipo: demora, combustible, mantenimiento cobrado, otros)"""
    c = t["recargos"].copy()
    c["mes"] = c.fecha_recepcion.dt.to_period("M")
    tabla = c.pivot_table(index="mes", columns="tipo_cargo", values="importe_recargo", aggfunc="sum", fill_value=0)
    meses = pd.period_range(pd.Timestamp(desde), pd.Timestamp(hasta), freq="M")
    tabla = tabla.reindex(meses, fill_value=0)
    x = np.arange(len(tabla))
    base = np.zeros(len(tabla))
    for i, (tipo, nombre) in enumerate(TIPOS_CARGO):  # color fijo por tipo
        valores = tabla[tipo].to_numpy() if tipo in tabla else np.zeros(len(tabla))
        if not valores.any():
            continue
        ax.bar(x, valores, bottom=base, width=0.62, color=COLORES[i], label=nombre, edgecolor="white", linewidth=2)
        base += valores
    eje_meses(ax, tabla.index.to_timestamp())
    ax.yaxis.set_major_formatter(FuncFormatter(millones))
    ax.set_ylabel("Pesos")
    ax.set_ylim(top=base.max() * 1.2 if base.max() else 1)
    ax.legend(ncol=4, loc="upper left")
    combustible = c[c.tipo_cargo == "COMBUSTIBLE"]
    ax.set_title("6. Cargos adicionales por mes y concepto", pad=26)
    litros = f"{combustible.cantidad.sum():,.1f}".replace(",", "X").replace(".", ",").replace("X", ".")
    subtitulo = (f"Total {pesos(c.importe_recargo.sum())} · combustible: {litros} L faltantes = "
                 f"{pesos(combustible.importe_recargo.sum())} · demora: {pesos(c.loc[c.tipo_cargo == 'DEMORA', 'importe_recargo'].sum())}")
    ax.text(0, 1.03, subtitulo.replace("$", r"\$"), transform=ax.transAxes, color=TINTA_SUAVE)
    return tabla


def motivo_corto(texto):
    texto = (texto or "Mantenimiento sin motivo").strip()
    return texto if len(texto) <= 48 else texto[:46] + "…"


def g7_mantenimiento_por_motivo(t, todos_los_cargos, ax, maximo=10):
    """Pregunta 7: ¿en qué se gasta el mantenimiento y quién lo paga? (motivo del pago,
    barras horizontales apiladas: pagado por la empresa / cobrado al cliente)"""
    m = t["mantenimientos"]
    m = m[(m.estado == "FINALIZADO") & (m.costo > 0)].copy()
    if m.empty:
        ax.text(0.5, 0.5, "Sin pagos de mantenimiento en el período", ha="center", va="center", transform=ax.transAxes)
        ax.axis("off")
        return m
    cobrado = todos_los_cargos[todos_los_cargos.tipo_cargo == "MANTENIMIENTO"].groupby("id_mantenimiento")["importe_recargo"].sum()
    m["cliente"] = m.id_mantenimiento.map(cobrado).fillna(0).clip(upper=m.costo)
    m["empresa"] = m.costo - m.cliente
    m["motivo"] = m.concepto_pago.fillna(m.descripcion).map(motivo_corto)
    tabla = m.groupby("motivo")[["empresa", "cliente", "costo"]].sum().sort_values("costo", ascending=False)
    resto = tabla.iloc[maximo:]
    tabla = tabla.iloc[:maximo]
    if len(resto):
        tabla.loc[f"Otros ({len(resto)} motivos)"] = resto.sum()
    tabla = tabla.iloc[::-1]  # el de mayor costo arriba
    y = np.arange(len(tabla))
    ax.barh(y, tabla.empresa, color=COLORES[0], label="Pagado por la empresa", height=0.62, edgecolor="white", linewidth=2)
    ax.barh(y, tabla.cliente, left=tabla.empresa, color=COLORES[1], label="Cobrado al cliente", height=0.62, edgecolor="white", linewidth=2)
    ax.set_yticks(y)
    ax.set_yticklabels(tabla.index)
    ax.grid(axis="x")
    ax.grid(axis="y", visible=False)
    ax.xaxis.set_major_formatter(FuncFormatter(millones))
    for yi, total in zip(y, tabla.costo):
        ax.text(total, yi, f"  {pesos(total)}", va="center", color=TINTA, fontsize=9)
    ax.set_xlim(right=tabla.costo.max() * 1.22)
    ax.legend(loc="lower right")
    ax.set_title("7. Pagos de mantenimiento por motivo", pad=26)
    subtitulo = f"{len(m)} pagos · costo {pesos(m.costo.sum())} · cobrado a clientes {pesos(m.cliente.sum())}"
    ax.text(0, 1.03, subtitulo.replace("$", r"\$"), transform=ax.transAxes, color=TINTA_SUAVE)
    return tabla


def g5_dashboard(t, serie, indicadores, desde, hasta, todas_las_categorias, salida):
    """Tablero ejecutivo: fila de KPIs + 4 gráficos en una sola figura (GridSpec)."""
    fig = plt.figure(figsize=(16, 10))
    grid = GridSpec(3, 4, figure=fig, height_ratios=[0.3, 1, 1], hspace=0.45, wspace=0.35, top=0.9)
    fig.suptitle(f"Rent a Car · Tablero ejecutivo · {desde:%d/%m/%Y} al {hasta:%d/%m/%Y}", x=0.06, ha="left",
                 fontsize=17, fontweight="bold", color=TINTA)
    tarjetas = [
        ("Facturado", millones(indicadores["facturado"]), f"{indicadores['alquileres']} alquileres"),
        ("Cobrado", millones(indicadores["cobrado"]),
         f"{indicadores['cobrado'] / indicadores['facturado'] * 100:.0f} % de lo facturado".replace(".", ",") if indicadores["facturado"] else ""),
        ("Ticket promedio", pesos(indicadores["ticket_medio"]), f"P90 {pesos(indicadores['ticket_p90'])}"),
        ("Ocupación de la flota", f"{indicadores['ocupacion']:.1f} %".replace(".", ","),
         f"Mediana {indicadores['dias_mediana']:.0f} días por alquiler"),
    ]
    for i, (titulo, valor, detalle) in enumerate(tarjetas):
        ax = fig.add_subplot(grid[0, i])
        ax.axis("off")
        ax.add_patch(plt.Rectangle((0, 0), 1, 1, transform=ax.transAxes, facecolor="#f5f7f5", edgecolor=GRILLA, linewidth=1))
        ax.text(0.06, 0.74, titulo, transform=ax.transAxes, color=TINTA_SUAVE, fontsize=11)
        ax.text(0.06, 0.36, valor, transform=ax.transAxes, color=TINTA, fontsize=21, fontweight="bold")
        ax.text(0.06, 0.1, detalle, transform=ax.transAxes, color=TINTA_SUAVE, fontsize=9.5)
    g3_lineas_objetivo(serie, t["objetivo"], fig.add_subplot(grid[1, :3]), hasta, compacto=True)
    g2_donut_medios(t, fig.add_subplot(grid[1, 3]), compacto=True)
    g1_barras_categoria(t, desde, hasta, fig.add_subplot(grid[2, :2]), todas_las_categorias, compacto=True)
    g4_heatmap(t, fig.add_subplot(grid[2, 2:]), fig, compacto=True)
    fig.text(0.06, 0.02, "Fuente: base de datos del sistema Rent a Car (contratos, pagos, recepciones y mantenimientos). "
             "Generado con numpy + pandas + matplotlib.", color=TINTA_SUAVE, fontsize=9)
    ruta = salida / "5_dashboard_ejecutivo.png"
    fig.savefig(ruta)
    plt.close(fig)
    return ruta


def guardar(fig, salida, nombre):
    ruta = salida / nombre
    fig.savefig(ruta)
    plt.close(fig)
    return ruta


# ----------------------------------------------------------------------------- programa
def parametros(argv=None):
    hoy = date.today()
    p = argparse.ArgumentParser(description="Analítica de Rent a Car: genera gráficos PNG desde la base del sistema.")
    p.add_argument("--desde", type=date.fromisoformat, default=(hoy.replace(day=1) - timedelta(days=330)).replace(day=1),
                   help="Fecha inicial AAAA-MM-DD (por defecto, hace 12 meses)")
    p.add_argument("--hasta", type=date.fromisoformat, default=hoy, help="Fecha final AAAA-MM-DD (por defecto, hoy)")
    p.add_argument("--categoria", default="", help='Filtrar una categoría de vehículo, p. ej. "Camioneta 4x4"')
    p.add_argument("--objetivo", type=float, help="Objetivo de facturación mensual (por defecto, el de la tabla configuracion)")
    p.add_argument("--salida", type=Path, default=Path(__file__).resolve().parent / "graficos", help="Carpeta de los PNG")
    p.add_argument("--zona", default="America/Argentina/Buenos_Aires", help="Zona horaria de los datos")
    p.add_argument("--host", default=os.environ.get("DB_HOST", "127.0.0.1"))
    p.add_argument("--puerto", type=int, default=int(os.environ.get("DB_PORT", "3307")))
    p.add_argument("--usuario", default=os.environ.get("DB_USER", "root"))
    p.add_argument("--clave", default=os.environ.get("DB_PASSWORD", "admin"))
    p.add_argument("--base", default=os.environ.get("DB_NAME", "alquiler_autos_y_camionetas"))
    p.add_argument("--sqlite", help="Usar un archivo SQLite en lugar de MySQL (pruebas)")
    args = p.parse_args(argv)
    if args.hasta < args.desde:
        p.error("--hasta no puede ser anterior a --desde")
    return args


def main(argv=None):
    args = parametros(argv)
    args.salida.mkdir(parents=True, exist_ok=True)
    conexion = conectar(args)
    try:
        datos = leer_datos(conexion, args.zona)
    finally:
        conexion.close()
    todas_las_categorias = sorted(set(datos[5].categoria) | set(datos[1].categoria))
    t = preparar(datos, args.desde, args.hasta, args.categoria)
    if args.objetivo:
        t["objetivo"] = args.objetivo
    if t["contratos"].empty:
        sys.exit("No hay alquileres en el período/categoría elegidos: no se generan gráficos.")

    serie = facturacion_mensual(t, args.desde, args.hasta)
    indicadores = kpis(t, args.desde, args.hasta)
    rutas = []

    fig, ax = plt.subplots(figsize=(12, 5.2))
    g1_barras_categoria(t, args.desde, args.hasta, ax, todas_las_categorias)
    rutas.append(guardar(fig, args.salida, "1_barras_alquileres_por_categoria.png"))

    fig, ax = plt.subplots(figsize=(8, 6.2))
    g2_donut_medios(t, ax)
    rutas.append(guardar(fig, args.salida, "2_donut_medios_de_pago.png"))

    fig, ax = plt.subplots(figsize=(12, 5.4))
    g3_lineas_objetivo(serie, t["objetivo"], ax, args.hasta)
    rutas.append(guardar(fig, args.salida, "3_lineas_facturacion_vs_objetivo.png"))

    fig, ax = plt.subplots(figsize=(12, 4.8))
    g4_heatmap(t, ax, fig)
    rutas.append(guardar(fig, args.salida, "4_heatmap_dia_hora.png"))

    rutas.append(g5_dashboard(t, serie, indicadores, args.desde, args.hasta, todas_las_categorias, args.salida))

    fig, ax = plt.subplots(figsize=(12, 5.2))
    g6_cargos_adicionales(t, args.desde, args.hasta, ax)
    rutas.append(guardar(fig, args.salida, "6_barras_cargos_adicionales.png"))

    fig, ax = plt.subplots(figsize=(12, 6))
    g7_mantenimiento_por_motivo(t, datos[3], ax)
    rutas.append(guardar(fig, args.salida, "7_mantenimiento_por_motivo.png"))

    # Resumen numérico (también en CSV para el informe).
    resumen = pd.Series(indicadores, name="valor")
    resumen.to_csv(args.salida / "kpis.csv", header=True)
    serie.to_frame().assign(objetivo=t["objetivo"]).to_csv(args.salida / "facturacion_mensual.csv")

    filtro = f" · categoría {args.categoria}" if args.categoria else ""
    print(f"Período {args.desde:%d/%m/%Y} al {args.hasta:%d/%m/%Y}{filtro}")
    print(f"  Alquileres: {indicadores['alquileres']}  (anulados: {indicadores['anulados']})")
    print(f"  Facturado: {pesos(indicadores['facturado'])}   Cobrado: {pesos(indicadores['cobrado'])}")
    print(f"  Ticket medio: {pesos(indicadores['ticket_medio'])} ± {pesos(indicadores['ticket_desvio'])}   P90: {pesos(indicadores['ticket_p90'])}")
    print(f"  Días por alquiler: mediana {indicadores['dias_mediana']:.0f}, P90 {indicadores['dias_p90']:.0f}   Ocupación: {indicadores['ocupacion']:.1f} %")
    print(f"  Costo de mantenimiento: {pesos(indicadores['costo_mantenimiento'])}")
    print("Gráficos generados:")
    for ruta in rutas:
        print(f"  {ruta}")
    return rutas


if __name__ == "__main__":
    main()
