"""Consulta del log de auditoría (solo perfiles con el permiso auditoria.consultar)."""
from django.core.paginator import Paginator
from django.shortcuts import render

from usuarios.seguridad import permiso_requerido

from .forms import ConsultaAuditoriaForm
from .models import LogAuditoria
from .presentacion import para_mostrar
from miprimerapp.fechas import entre_fechas


@permiso_requerido("auditoria.consultar")
def consulta(request):
    form = ConsultaAuditoriaForm(request.GET or None)
    registros = LogAuditoria.objects.select_related("id_empleado")
    if form.is_valid():
        d = form.cleaned_data
        if d["fecha_desde"]:
            registros = registros.filter(**entre_fechas("fecha_hora", desde=d["fecha_desde"]))
        if d["fecha_hasta"]:
            registros = registros.filter(**entre_fechas("fecha_hora", hasta=d["fecha_hasta"]))
        if d["tabla"]:
            registros = registros.filter(tabla=d["tabla"])
        if d["accion"]:
            registros = registros.filter(accion=d["accion"])
        if d["usuario"]:
            registros = registros.filter(id_empleado=d["usuario"])
        if d["registro"].strip():
            registros = registros.filter(id_registro=d["registro"].strip())
    elif form.is_bound:
        registros = registros.none()
    pagina = Paginator(registros, 30).get_page(request.GET.get("pagina"))
    filtros = request.GET.copy()
    filtros.pop("pagina", None)
    return render(
        request,
        "auditoria/consulta.html",
        {
            "form": form,
            "pagina": pagina,
            "registros": [para_mostrar(r) for r in pagina.object_list],
            "filtrado": bool(filtros),
            "filtros": filtros.urlencode(),
        },
    )
