"""Bandeja de notificaciones (cada usuario ve las de su perfil) y configuración de las reglas."""
from django.contrib import messages
from django.core.paginator import Paginator
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from usuarios.seguridad import permiso_requerido

from .forms import BandejaForm, ConfiguracionFormSet
from .models import Configuracion, Notificacion
from .reglas import CLAVE_ULTIMA_EVALUACION, evaluar_reglas_diarias


def _mias(request):
    return Notificacion.objects.filter(destino_perfil_id=request.usuario.id_perfil_id)


@permiso_requerido()
def bandeja(request):
    form = BandejaForm(request.GET or None)
    notificaciones = _mias(request)
    if form.is_valid():
        d = form.cleaned_data
        if d["estado"] == "NO_LEIDAS":
            notificaciones = notificaciones.filter(leida=False)
        elif d["estado"] == "LEIDAS":
            notificaciones = notificaciones.filter(leida=True)
        if d["tipo"]:
            notificaciones = notificaciones.filter(tipo=d["tipo"])
    pagina = Paginator(notificaciones.select_related("id_empleado_lectura"), 15).get_page(request.GET.get("pagina"))
    filtros = request.GET.copy()
    filtros.pop("pagina", None)
    return render(
        request,
        "notificaciones/bandeja.html",
        {"form": form, "pagina": pagina, "filtros": filtros.urlencode(), "filtrado": bool(filtros)},
    )


@require_POST
@permiso_requerido()
def marcar_leida(request, pk):
    notificacion = get_object_or_404(_mias(request), pk=pk)
    notificacion.marcar_leida(request.usuario)
    destino = request.POST.get("ir")
    if destino == "enlace" and notificacion.enlace and url_has_allowed_host_and_scheme(notificacion.enlace, None):
        return redirect(notificacion.enlace)
    return redirect("notificaciones:bandeja")


@require_POST
@permiso_requerido()
def marcar_todas(request):
    for notificacion in _mias(request).filter(leida=False):
        notificacion.marcar_leida(request.usuario)
    messages.success(request, "Marcaste todas las notificaciones como leídas.")
    return redirect("notificaciones:bandeja")


@permiso_requerido("notificaciones.configurar")
def configuracion(request):
    parametros = Configuracion.objects.exclude(clave=CLAVE_ULTIMA_EVALUACION)
    formset = ConfiguracionFormSet(request.POST or None, queryset=parametros)
    if request.method == "POST" and formset.is_valid():
        formset.save()
        messages.success(request, "Se guardaron los parámetros de las reglas.")
        return redirect("notificaciones:configuracion")
    return render(
        request,
        "notificaciones/configuracion.html",
        {"formset": formset, "ultima": Configuracion.obtener(CLAVE_ULTIMA_EVALUACION, "")},
    )


@require_POST
@permiso_requerido("notificaciones.configurar")
def evaluar_ahora(request):
    resumen = evaluar_reglas_diarias()
    total = sum(resumen.values())
    if total:
        tipos = dict(Notificacion.TIPO)
        detalle = ", ".join(f"{tipos[t].lower()}: {c}" for t, c in resumen.items())
        messages.success(request, f"Se generaron {total} notificaciones nuevas ({detalle}).")
    else:
        messages.info(request, "Se evaluaron las reglas: no hay situaciones nuevas para notificar.")
    return redirect("notificaciones:configuracion")
