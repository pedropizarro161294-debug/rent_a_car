from django.urls import path

from . import views

app_name = "reportes"

urlpatterns = [
    path("reportes/", views.tablero, name="tablero"),
    path("reportes/ranking-clientes/", views.ranking_clientes, name="ranking_clientes"),
    path("reportes/deudores/", views.deudores, name="deudores"),
    path("reportes/cargos-adicionales/", views.cargos_adicionales, name="cargos_adicionales"),
    path("reportes/rentabilidad/", views.rentabilidad, name="rentabilidad"),
    path("reportes/graficos/", views.graficos, name="graficos"),
    path("reportes/graficos/generar/", views.generar_graficos, name="generar_graficos"),
    path("reportes/graficos/<str:archivo>", views.grafico_imagen, name="grafico_imagen"),
]
