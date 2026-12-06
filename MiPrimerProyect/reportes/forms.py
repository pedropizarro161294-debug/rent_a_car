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
