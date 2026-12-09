from django.urls import path

from . import views

app_name = "notificaciones"

urlpatterns = [
    path("notificaciones/", views.bandeja, name="bandeja"),
    path("notificaciones/<int:pk>/leida/", views.marcar_leida, name="marcar_leida"),
    path("notificaciones/marcar-todas/", views.marcar_todas, name="marcar_todas"),
    path("notificaciones/configuracion/", views.configuracion, name="configuracion"),
    path("notificaciones/evaluar/", views.evaluar_ahora, name="evaluar"),
]
