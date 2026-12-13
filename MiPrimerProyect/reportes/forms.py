from django import forms
from django.utils import timezone


class PeriodoForm(forms.Form):
    fecha_desde = forms.DateField(label="Desde", required=False, widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    fecha_hasta = forms.DateField(label="Hasta", required=False, widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))

    def periodo(self):
        """Período elegido; por defecto, el mes en curso."""
        hoy = timezone.localdate()
        desde, hasta = hoy.replace(day=1), hoy
        if self.is_valid():
            desde = self.cleaned_data["fecha_desde"] or desde
            hasta = self.cleaned_data["fecha_hasta"] or hasta
        return desde, hasta

    def clean(self):
        datos = super().clean()
        desde, hasta = datos.get("fecha_desde"), datos.get("fecha_hasta")
        if desde and hasta and hasta < desde:
            self.add_error("fecha_hasta", "La fecha \"hasta\" no puede ser anterior a \"desde\".")
        return datos


# ---------------------------------------------------------------- Parcial 2: reportes consolidados
from miprimerapp.models import CargoContrato, CategoriaVehiculo, ContratoAlquiler  # noqa: E402

from .consolidados import TRAMOS, periodo_por_defecto  # noqa: E402


class ConsolidadoForm(PeriodoForm):
    """Rango de fechas (por defecto, del 1 de enero a hoy) + un filtro del dominio."""

    def periodo(self):
        desde, hasta = periodo_por_defecto()
        if self.is_valid():
            desde = self.cleaned_data["fecha_desde"] or desde
            hasta = self.cleaned_data["fecha_hasta"] or hasta
        return desde, hasta

    def filtros_aplicados(self):
        """Texto de los filtros para el pie del PDF."""
        desde, hasta = self.periodo()
        partes = [f"Período: {desde:%d/%m/%Y} al {hasta:%d/%m/%Y}"]
        if self.is_valid():
            for nombre, campo in self.fields.items():
                if nombre in ("fecha_desde", "fecha_hasta"):
                    continue
                valor = self.cleaned_data.get(nombre)
                if hasattr(campo, "choices") and not hasattr(campo, "queryset"):
                    valor = dict(campo.choices).get(valor or "", valor)
                partes.append(f"{campo.label}: {valor or 'Todos'}")
        return " · ".join(partes)


class RankingClientesForm(ConsolidadoForm):
    estado = forms.ChoiceField(
        label="Estado del alquiler",
        required=False,
        choices=[("", "Todos (sin anulados)")] + [e for e in ContratoAlquiler.ESTADO_CONTRATO if e[0] != "ANULADO"],
    )


class DeudoresForm(ConsolidadoForm):
    tramo = forms.ChoiceField(label="Antigüedad", required=False, choices=[("", "Todas")] + TRAMOS)


class RentabilidadForm(ConsolidadoForm):
    categoria = forms.ModelChoiceField(
        label="Categoría", required=False, empty_label="Todas", queryset=CategoriaVehiculo.objects.order_by("nombre_categoria")
    )


class CargosAdicionalesForm(ConsolidadoForm):
    tipo = forms.ChoiceField(label="Tipo de cargo", required=False, choices=[("", "Todos")] + CargoContrato.TIPO_CARGO)
