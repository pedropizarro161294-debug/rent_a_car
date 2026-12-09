from django.urls import path

from . import views

app_name = "reportes"

urlpatterns = [
    path("reportes/", views.tablero, name="tablero"),
    path("reportes/ranking-clientes/", views.ranking_clientes, name="ranking_clientes"),
    path("reportes/deudores/", views.deudores, name="deudores"),
    path("reportes/rentabilidad/", views.rentabilidad, name="rentabilidad"),
]
