from django import forms

from .models import Configuracion, Notificacion


class BandejaForm(forms.Form):
    ESTADOS = [("", "Todas"), ("NO_LEIDAS", "No leídas"), ("LEIDAS", "Leídas")]
    estado = forms.ChoiceField(label="Estado", choices=ESTADOS, required=False)
    tipo = forms.ChoiceField(label="Tipo", choices=[("", "Todos")] + Notificacion.TIPO, required=False)


class ConfiguracionForm(forms.ModelForm):
    class Meta:
        model = Configuracion
        fields = ["valor"]

    def clean_valor(self):
        valor = (self.cleaned_data["valor"] or "").strip()
        tipo = self.instance.tipo_valor
        if tipo == "ENTERO":
            if not valor.lstrip("-").isdigit() or int(valor) < 0:
                raise forms.ValidationError("Ingresá un número entero mayor o igual a 0.")
        elif tipo == "DECIMAL":
            try:
                if float(valor.replace(",", ".")) < 0:
                    raise ValueError
            except ValueError:
                raise forms.ValidationError("Ingresá un número mayor o igual a 0.") from None
            valor = valor.replace(",", ".")
        elif tipo == "SI_NO":
            valor = valor.upper().replace("SÍ", "SI")
            if valor not in ("SI", "NO"):
                raise forms.ValidationError("Escribí SI o NO.")
        return valor


ConfiguracionFormSet = forms.modelformset_factory(Configuracion, form=ConfiguracionForm, extra=0)
