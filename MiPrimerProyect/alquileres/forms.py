from datetime import timedelta
from decimal import Decimal

from django import forms
from django.utils import timezone

from miprimerapp.models import NIVELES_COMBUSTIBLE, CategoriaVehiculo, Cliente, ContratoAlquiler, Pago, TelefonoCliente, Vehiculo

MAX_DIAS = 90
MAX_DESCUENTO = Decimal("30")


# ---------------------------------------------------------------- ABM
class ClienteForm(forms.ModelForm):
    telefono = forms.CharField(label="Teléfono", max_length=20, required=False)

    class Meta:
        model = Cliente
        fields = ["dni", "apellido", "nombre", "correo_electronico", "domicilio"]
        labels = {
            "dni": "DNI",
            "apellido": "Apellido",
            "nombre": "Nombre",
            "correo_electronico": "Correo electrónico",
            "domicilio": "Domicilio",
        }
        help_texts = {"dni": "7 u 8 dígitos, sin puntos. No puede repetirse."}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        if self.instance.pk:
            primero = self.instance.telefonos.first()
            self.fields["telefono"].initial = primero.telefono if primero else ""

    def clean_dni(self):
        dni = self.cleaned_data["dni"].strip()
        if not dni.isdigit() or not 1000000 <= int(dni) <= 99999999:
            raise forms.ValidationError("El DNI debe tener 7 u 8 dígitos.")
        return dni

    def clean_telefono(self):
        telefono = self.cleaned_data["telefono"].strip()
        if telefono and not telefono.replace(" ", "").replace("-", "").replace("+", "").isdigit():
            raise forms.ValidationError("El teléfono solo puede tener números, espacios, guiones o +.")
        return telefono

    def save(self, commit=True):
        cliente = super().save(commit=commit)
        if commit:
            TelefonoCliente.objects.filter(id_cliente=cliente).delete()
            if self.cleaned_data.get("telefono"):
                TelefonoCliente.objects.create(id_cliente=cliente, telefono=self.cleaned_data["telefono"])
        return cliente


class CategoriaForm(forms.ModelForm):
    class Meta:
        model = CategoriaVehiculo
        fields = ["nombre_categoria", "tamanio", "tarifa", "precio", "equipamiento"]
        labels = {
            "nombre_categoria": "Nombre de la categoría",
            "tamanio": "Tamaño",
            "tarifa": "Tarifa diaria ($)",
            "precio": "Precio de referencia ($)",
            "equipamiento": "Equipamiento",
        }
        help_texts = {"tarifa": "Es el importe por día que se cobra en el alquiler."}

    def clean_tarifa(self):
        tarifa = self.cleaned_data["tarifa"]
        if tarifa <= 0:
            raise forms.ValidationError("La tarifa debe ser mayor que cero.")
        return tarifa

    def clean_precio(self):
        precio = self.cleaned_data["precio"]
        if precio < 0:
            raise forms.ValidationError("El precio no puede ser negativo.")
        return precio


class VehiculoForm(forms.ModelForm):
    # "Alquilado" lo manejan el alquiler y la recepción; "En mantenimiento", el proceso de mantenimiento.
    ESTADOS_MANUALES = [e for e in Vehiculo.ESTADO_OPERATIVO if e[0] in ("DISPONIBLE", "FUERA_DE_SERVICIO")]

    class Meta:
        model = Vehiculo
        fields = ["patente", "marca", "modelo", "id_categoria", "capacidad_tanque", "estado_operativo"]
        labels = {
            "capacidad_tanque": "Capacidad del tanque (litros)",
            "patente": "Patente",
            "marca": "Marca",
            "modelo": "Modelo",
            "id_categoria": "Categoría",
            "estado_operativo": "Estado operativo",
        }
        help_texts = {
            "capacidad_tanque": "Se usa para cobrar el combustible faltante cuando el vehículo vuelve con menos nivel.",
            "estado_operativo": "\"Alquilado\" lo asigna el proceso de alquiler y \"En mantenimiento\" el de mantenimiento."
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["id_categoria"].queryset = CategoriaVehiculo.objects.filter(estado="ACTIVO").order_by("nombre_categoria")
        self.fields["id_categoria"].empty_label = "Elegí una categoría"
        self.fields["capacidad_tanque"].required = False
        self.fields["capacidad_tanque"].min_value = 1
        en_proceso = self.instance.pk and (
            self.instance.estado_operativo == "ALQUILADO"
            or self.instance.mantenimientos.filter(estado="PENDIENTE").exists()
        )
        if en_proceso:
            # Mientras esté alquilado o en un mantenimiento abierto no se puede cambiar su estado a mano.
            self.fields["estado_operativo"].disabled = True
        else:
            opciones = list(self.ESTADOS_MANUALES)
            if self.instance.pk and self.instance.estado_operativo not in dict(opciones):
                # Datos anteriores (ej.: "En mantenimiento" sin orden): se muestra para poder corregirlo.
                opciones.append((self.instance.estado_operativo, self.instance.get_estado_operativo_display()))
            self.fields["estado_operativo"].choices = opciones

    def clean_capacidad_tanque(self):
        capacidad = self.cleaned_data.get("capacidad_tanque")
        if capacidad in (None, ""):
            return self.instance.capacidad_tanque if self.instance.pk else 50
        if capacidad < 1:
            raise forms.ValidationError("La capacidad del tanque debe ser de al menos 1 litro.")
        return capacidad

    def clean_patente(self):
        patente = self.cleaned_data["patente"].upper().replace(" ", "")
        if not 6 <= len(patente) <= 7 or not patente.isalnum():
            raise forms.ValidationError("La patente debe tener 6 o 7 letras y números (ej.: AB123CD).")
        return patente


# ---------------------------------------------------------------- Proceso
class VehiculosDisponiblesField(forms.ModelMultipleChoiceField):
    def label_from_instance(self, obj):
        return f"{obj.patente} - {obj.marca} {obj.modelo} ({obj.id_categoria.nombre_categoria})"


class AlquilerForm(forms.Form):
    id_cliente = forms.ModelChoiceField(
        label="Cliente",
        queryset=Cliente.objects.none(),
        empty_label="Elegí un cliente",
        # Se muestra como campo con autocompletar (static/js/autocompletar.js).
        widget=forms.Select(attrs={"data-autocompletar": "Escribí apellido, nombre o DNI"}),
    )
    fecha_inicio = forms.DateField(label="Fecha de retiro", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    fecha_fin = forms.DateField(label="Fecha de devolución", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    porcentaje_descuento = forms.DecimalField(
        label="Descuento (%)",
        min_value=0,
        max_value=MAX_DESCUENTO,
        max_digits=5,
        decimal_places=2,
        initial=0,
        help_text=f"Entre 0 y {MAX_DESCUENTO:.0f} %.",
    )
    vehiculos = VehiculosDisponiblesField(
        label="Vehículos a alquilar",
        queryset=Vehiculo.objects.none(),
        widget=forms.CheckboxSelectMultiple,
        error_messages={"required": "Elegí al menos un vehículo."},
    )
    condiciones = forms.CharField(label="Observaciones / condiciones", required=False, widget=forms.Textarea(attrs={"rows": 3}))

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["id_cliente"].queryset = Cliente.objects.filter(estado="ACTIVO").order_by("apellido", "nombre")
        self.fields["vehiculos"].queryset = (
            Vehiculo.objects.filter(estado="ACTIVO", estado_operativo="DISPONIBLE")
            .select_related("id_categoria")
            .order_by("id_categoria__nombre_categoria", "patente")
        )

    def clean(self):
        datos = super().clean()
        inicio, fin = datos.get("fecha_inicio"), datos.get("fecha_fin")
        hoy = timezone.localdate()
        if inicio and inicio < hoy:
            self.add_error("fecha_inicio", "La fecha de retiro no puede ser anterior a hoy.")
        if inicio and fin:
            if fin < inicio:
                self.add_error("fecha_fin", "La devolución no puede ser anterior al retiro.")
            elif fin - inicio > timedelta(days=MAX_DIAS):
                self.add_error("fecha_fin", f"El alquiler no puede superar {MAX_DIAS} días.")
        return datos


class AnulacionForm(forms.Form):
    motivo = forms.CharField(
        label="Motivo de la anulación",
        min_length=5,
        max_length=255,
        widget=forms.Textarea(attrs={"rows": 3}),
    )


class ConsultaAlquilerForm(forms.Form):
    fecha_desde = forms.DateField(label="Desde", required=False, widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    fecha_hasta = forms.DateField(label="Hasta", required=False, widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    estado = forms.ChoiceField(label="Estado", required=False, choices=[("", "Todos")] + ContratoAlquiler.ESTADO_CONTRATO)
    cliente = forms.ModelChoiceField(label="Cliente", required=False, queryset=Cliente.objects.none(), empty_label="Todos")
    vehiculo = forms.ModelChoiceField(label="Vehículo", required=False, queryset=Vehiculo.objects.none(), empty_label="Todos")
    saldo = forms.ChoiceField(
        label="Saldo",
        required=False,
        choices=[("", "Todos"), ("CON_SALDO", "Con saldo a cobrar"), ("SIN_SALDO", "Sin saldo")],
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["cliente"].queryset = Cliente.objects.order_by("apellido", "nombre")
        self.fields["vehiculo"].queryset = Vehiculo.objects.order_by("patente")

    def clean(self):
        datos = super().clean()
        desde, hasta = datos.get("fecha_desde"), datos.get("fecha_hasta")
        if desde and hasta and hasta < desde:
            self.add_error("fecha_hasta", "La fecha \"hasta\" no puede ser anterior a \"desde\".")
        return datos


# ---------------------------------------------------------------- Pagos, entrega y recepción
class PagoForm(forms.Form):
    concepto = forms.CharField(
        label="Concepto del pago",
        required=False,
        max_length=255,
        help_text="Qué se paga. Se completa solo con lo pendiente (alquiler, combustible, mantenimiento...).",
        widget=forms.TextInput(attrs={"size": 60}),
    )
    importe = forms.DecimalField(label="Importe ($)", min_value=Decimal("0.01"), max_digits=12, decimal_places=2)
    medio_pago = forms.ChoiceField(label="Medio de pago", choices=Pago.MEDIO_PAGO)
    datos_tarjeta = forms.CharField(
        label="Tarjeta: últimos 4 dígitos",
        required=False,
        max_length=4,
        help_text="Solo con tarjeta. Nunca se guarda el número completo.",
    )
    comprobante_bancario = forms.CharField(
        label="N.º de comprobante bancario",
        required=False,
        max_length=100,
        help_text="Solo con transferencia.",
    )

    def clean(self):
        datos = super().clean()
        medio = datos.get("medio_pago")
        tarjeta = (datos.get("datos_tarjeta") or "").strip()
        if medio == "TARJETA" and not (len(tarjeta) == 4 and tarjeta.isdigit()):
            self.add_error("datos_tarjeta", "Indicá los últimos 4 dígitos de la tarjeta.")
        if medio == "TRANSFERENCIA" and not (datos.get("comprobante_bancario") or "").strip():
            self.add_error("comprobante_bancario", "Indicá el número de comprobante de la transferencia.")
        datos["datos_tarjeta"] = tarjeta
        return datos


class EntregaForm(forms.Form):
    kilometraje = forms.IntegerField(label="Kilometraje", min_value=0)
    nivel_combustible = forms.ChoiceField(label="Nivel de combustible", choices=NIVELES_COMBUSTIBLE, initial="LLENO")
    estado_vehiculo = forms.CharField(
        label="Estado del vehículo",
        max_length=255,
        initial="Sin daños",
        help_text="Daños o detalles que el cliente acepta al retirar.",
    )


class RecepcionForm(forms.Form):
    kilometraje = forms.IntegerField(label="Kilometraje", min_value=0)
    nivel_combustible = forms.ChoiceField(label="Nivel de combustible", choices=NIVELES_COMBUSTIBLE, initial="LLENO")
    estado_vehiculo = forms.CharField(label="Estado del vehículo", max_length=255, initial="Sin daños")
    informe_devolucion = forms.CharField(
        label="Falla detectada",
        required=False,
        widget=forms.Textarea(attrs={"rows": 3, "placeholder": "Si tiene una falla, va a mantenimiento correctivo"}),
    )
    costo_reparacion = forms.DecimalField(
        label="Reparación a cobrar ($)",
        required=False,
        min_value=0,
        max_digits=12,
        decimal_places=2,
        initial=0,
    )
    otros_cargos = forms.DecimalField(
        label="Otros cargos ($, IVA incluido)",
        required=False,
        min_value=0,
        max_digits=12,
        decimal_places=2,
        initial=0,
        help_text="Daños, limpieza, etc. La demora y el combustible faltante se calculan solos.",
    )
    concepto_otros_cargos = forms.CharField(
        label="Concepto de los otros cargos",
        required=False,
        max_length=200,
        help_text="Obligatorio si hay otros cargos. Ej.: Limpieza de tapizado.",
    )
    field_order = [
        "kilometraje", "nivel_combustible", "estado_vehiculo", "informe_devolucion",
        "concepto_otros_cargos", "costo_reparacion", "otros_cargos",
    ]

    def clean(self):
        datos = super().clean()
        if datos.get("costo_reparacion") and not (datos.get("informe_devolucion") or "").strip():
            self.add_error("informe_devolucion", "Describí la falla que se cobra.")
        if datos.get("otros_cargos") and len((datos.get("concepto_otros_cargos") or "").strip()) < 3:
            self.add_error("concepto_otros_cargos", "Indicá por qué se cobran los otros cargos.")
        return datos


# ---------------------------------------------------------------- Paneles de cargos (combustible / mantenimiento)
class FiltroCargosForm(forms.Form):
    fecha_desde = forms.DateField(label="Desde", required=False, widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    fecha_hasta = forms.DateField(label="Hasta", required=False, widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    vehiculo = forms.ModelChoiceField(label="Vehículo", required=False, queryset=Vehiculo.objects.none(), empty_label="Todos")
    cliente = forms.CharField(label="Cliente (apellido o DNI)", required=False, max_length=50)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["vehiculo"].queryset = Vehiculo.objects.order_by("patente")

    def clean(self):
        datos = super().clean()
        desde, hasta = datos.get("fecha_desde"), datos.get("fecha_hasta")
        if desde and hasta and hasta < desde:
            self.add_error("fecha_hasta", "La fecha \"hasta\" no puede ser anterior a \"desde\".")
        return datos


class PrecioLitroForm(forms.Form):
    precio = forms.DecimalField(label="Precio por litro ($)", min_value=Decimal("0.01"), max_digits=10, decimal_places=2)
