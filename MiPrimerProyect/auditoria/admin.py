from django.contrib import admin

from .models import LogAuditoria


@admin.register(LogAuditoria)
class LogAuditoriaAdmin(admin.ModelAdmin):
    list_display = ("fecha_hora", "id_empleado", "tabla", "id_registro", "accion", "descripcion")
    list_filter = ("tabla", "accion")

    # El log no se puede tocar: ni alta, ni modificación, ni borrado.
    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
