"""Context processor: {{ notificaciones_no_leidas }} para el badge del encabezado."""
import logging

from .models import Notificacion
from .reglas import evaluar_si_corresponde

log = logging.getLogger(__name__)


def notificaciones(request):
    usuario = getattr(request, "usuario", None)
    if usuario is None or usuario.debe_cambiar_clave or not usuario.id_perfil_id:
        return {}
    try:
        # Evaluación diaria automática (si hoy todavía no corrió el job).
        evaluar_si_corresponde()
    except Exception:  # noqa: BLE001 - una falla de las reglas no debe impedir usar el sistema
        log.exception("No se pudieron evaluar las reglas de notificación")
    cantidad = Notificacion.objects.filter(destino_perfil_id=usuario.id_perfil_id, leida=False).count()
    return {"notificaciones_no_leidas": cantidad}
