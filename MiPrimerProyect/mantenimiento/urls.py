from django.urls import path

from . import views

app_name = "mantenimiento"

urlpatterns = [
    path("mantenimiento/", views.consulta, name="consulta"),
    path("mantenimiento/nuevo/", views.registrar, name="registrar"),
    path("mantenimiento/pagos/", views.pagos, name="pagos"),
    path("mantenimiento/vehiculos/", views.por_vehiculo, name="por_vehiculo"),
    path("mantenimiento/<int:pk>/", views.detalle, name="detalle"),
    path("vehiculos/<int:pk>/historial/", views.historial, name="historial"),
]
