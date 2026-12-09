from django.contrib import admin

from .models import Configuracion, Notificacion


@admin.register(Notificacion)
class NotificacionAdmin(admin.ModelAdmin):
    list_display = ("fecha", "tipo", "destino_perfil", "leida", "enviada_correo", "mensaje")
    list_filter = ("tipo", "leida", "destino_perfil")


@admin.register(Configuracion)
class ConfiguracionAdmin(admin.ModelAdmin):
    list_display = ("clave", "valor", "tipo_valor", "descripcion")
