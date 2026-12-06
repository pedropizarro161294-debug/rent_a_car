from django import forms
from django.utils import timezone

from miprimerapp.models import Mantenimiento, Vehiculo


class VehiculoField(forms.ModelChoiceField):
    def label_from_instance(self, obj):
        return f"{obj.patente} - {obj.marca} {obj.modelo} ({obj.get_estado_operativo_display()})"


class MantenimientoForm(forms.Form):
    id_vehiculo = VehiculoField(label="Vehículo", queryset=Vehiculo.objects.none(), empty_label="Elegí un vehículo")
    tipo_mantenimiento = forms.ChoiceField(label="Tipo", choices=Mantenimiento.TIPO_MANTENIMIENTO)
    fecha_mantenimiento = forms.DateField(label="Fecha", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    reporte_falla = forms.CharField(
        label="Reporte de falla", required=False, widget=forms.Textarea(attrs={"rows": 3}), help_text="Obligatorio si es correctivo."
    )
    plan_mantenimiento = forms.CharField(
        label="Plan de mantenimiento", required=False, widget=forms.Textarea(attrs={"rows": 3}), help_text="Tareas a realizar (service, cambio de aceite, etc.)."
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # Un vehículo alquilado entra a mantenimiento recién cuando se lo recibe.
        self.fields["id_vehiculo"].queryset = (
            Vehiculo.objects.filter(estado="ACTIVO").exclude(estado_operativo="ALQUILADO").order_by("patente")
        )
        self.fields["fecha_mantenimiento"].initial = timezone.localdate()

    def clean(self):
        datos = super().clean()
        if datos.get("tipo_mantenimiento") == "CORRECTIVO" and not (datos.get("reporte_falla") or "").strip():
            self.add_error("reporte_falla", "Para un mantenimiento correctivo describí la falla.")
        return datos


class FinalizarMantenimientoForm(forms.Form):
    descripcion = forms.CharField(label="Trabajo realizado", min_length=5, widget=forms.Textarea(attrs={"rows": 3}))
    costo = forms.DecimalField(label="Costo ($)", min_value=0, max_digits=12, decimal_places=2, initial=0)


class ConsultaMantenimientoForm(forms.Form):
    estado = forms.ChoiceField(label="Estado", required=False, choices=[("", "Todos"), *Mantenimiento.ESTADO_MANTENIMIENTO])
    tipo = forms.ChoiceField(label="Tipo", required=False, choices=[("", "Todos"), *Mantenimiento.TIPO_MANTENIMIENTO])
    vehiculo = forms.ModelChoiceField(label="Vehículo", required=False, queryset=Vehiculo.objects.none(), empty_label="Todos")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["vehiculo"].queryset = Vehiculo.objects.order_by("patente")
