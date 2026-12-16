from django import forms
from django.utils import timezone

from miprimerapp.models import CategoriaVehiculo, Mantenimiento, Vehiculo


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
    concepto_pago = forms.CharField(
        label="Motivo del pago",
        required=False,
        max_length=200,
        help_text="Por qué se pagó. Ej.: Luz de giro quemada. Se muestra en el comprobante y los reportes.",
    )
    cobrar_al_cliente = forms.BooleanField(
        label="Cobrar al cliente",
        required=False,
        help_text="La falla viene de la devolución: el costo se suma al saldo del alquiler con este motivo.",
    )

    def __init__(self, *args, mantenimiento=None, **kwargs):
        super().__init__(*args, **kwargs)
        if mantenimiento is not None:
            from .servicios import concepto_por_defecto

            self.fields["concepto_pago"].initial = concepto_por_defecto(mantenimiento)
            # Ya cobrado al cliente al recibir el vehículo: el costo es ese y no se vuelve a pedir.
            self.cobrado = mantenimiento.cargos.first()
            if self.cobrado:
                for campo in ("costo", "concepto_pago", "cobrar_al_cliente"):
                    del self.fields[campo]
            elif not mantenimiento.id_recepcion_id:
                del self.fields["cobrar_al_cliente"]

    def clean(self):
        datos = super().clean()
        if getattr(self, "cobrado", None):
            datos["costo"] = self.cobrado.importe
            datos["concepto_pago"] = self.cobrado.concepto
        if datos.get("cobrar_al_cliente") and not datos.get("costo"):
            self.add_error("costo", "Para cobrarle al cliente indicá el costo.")
        return datos


class ConsultaMantenimientoForm(forms.Form):
    estado = forms.ChoiceField(label="Estado", required=False, choices=[("", "Todos"), ("PENDIENTE", "En taller"), ("FINALIZADO", "Terminado")])
    paga = forms.ChoiceField(label="Lo paga", required=False, choices=[("", "Todos"), ("CLIENTE", "Cliente"), ("EMPRESA", "Empresa")])
    vehiculo = forms.ModelChoiceField(label="Vehículo", required=False, queryset=Vehiculo.objects.none(), empty_label="Todos")
    buscar = forms.CharField(label="Buscar", required=False, max_length=60, widget=forms.TextInput(attrs={"placeholder": "ej.: luz, frenos"}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["vehiculo"].queryset = Vehiculo.objects.order_by("patente")


class FlotaForm(forms.Form):
    buscar = forms.CharField(label="Patente, marca o modelo", required=False, max_length=50)
    categoria = forms.ModelChoiceField(label="Categoría", required=False, queryset=CategoriaVehiculo.objects.none(), empty_label="Todas")
    solo_con_mantenimientos = forms.BooleanField(label="Solo con mantenimientos", required=False)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["categoria"].queryset = CategoriaVehiculo.objects.order_by("nombre_categoria")
