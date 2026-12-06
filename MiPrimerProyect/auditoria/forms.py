from django import forms

from miprimerapp.models import Empleado

from .models import LogAuditoria

TABLAS = [
    ("", "Todas"),
    ("contrato_alquiler", "Alquileres (contrato_alquiler)"),
    ("pago", "Pagos"),
    ("mantenimiento", "Mantenimientos"),
    ("vehiculo", "Vehículos"),
    ("categoria_vehiculo", "Categorías de vehículo"),
    ("cliente", "Clientes"),
    ("empleados", "Empleados"),
]


class ConsultaAuditoriaForm(forms.Form):
    fecha_desde = forms.DateField(label="Desde", required=False, widget=forms.DateInput(attrs={"type": "date"}))
    fecha_hasta = forms.DateField(label="Hasta", required=False, widget=forms.DateInput(attrs={"type": "date"}))
    tabla = forms.ChoiceField(label="Entidad", choices=TABLAS, required=False)
    accion = forms.ChoiceField(label="Acción", choices=[("", "Todas"), *LogAuditoria.ACCIONES], required=False)
    usuario = forms.ModelChoiceField(
        label="Usuario",
        queryset=Empleado.objects.filter(nombre_usuario__isnull=False).order_by("nombre_usuario"),
        required=False,
        empty_label="Todos",
    )
    registro = forms.CharField(label="ID registro", required=False, max_length=20)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["usuario"].label_from_instance = lambda e: f"{e.nombre_usuario} ({e.apellido}, {e.nombre})"

    def clean(self):
        datos = super().clean()
        desde, hasta = datos.get("fecha_desde"), datos.get("fecha_hasta")
        if desde and hasta and desde > hasta:
            self.add_error("fecha_hasta", "La fecha hasta no puede ser anterior a la fecha desde.")
        return datos
