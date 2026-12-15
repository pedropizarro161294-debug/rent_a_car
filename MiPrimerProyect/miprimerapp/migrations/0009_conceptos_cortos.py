"""Conceptos de cargos y pagos más cortos: "Cargo por combustible" en vez de
"Cargo por combustible: 37,5 L faltantes (entregado lleno, devuelto 1/4) a $3.500,00/L (PLD828)".
Los días, litros y precios ya figuran en las columnas Cantidad y Precio unitario.
Los pagos de cargos dicen "Cargos adicionales" en vez de repetir cada concepto."""
import re

from django.db import migrations

DEMORA = re.compile(r"Recargo por \d+ d[ií]as?(\(s\))? de demora")
COMBUSTIBLE = re.compile(r"Cargo por combustible:[^+]*?(?=\s*\+|$)")


def acortar(texto, patentes):
    texto = DEMORA.sub("Recargo por demora", texto)
    texto = COMBUSTIBLE.sub("Cargo por combustible", texto)
    for patente in patentes:
        texto = texto.replace(f" ({patente})", "")
    return texto.strip()


def aplicar(apps, schema_editor):
    CargoContrato = apps.get_model("miprimerapp", "CargoContrato")
    Pago = apps.get_model("miprimerapp", "Pago")
    DetalleContrato = apps.get_model("miprimerapp", "DetalleContrato")
    patentes, conceptos = {}, {}
    for contrato_id, patente in DetalleContrato.objects.values_list("id_contrato_id", "id_vehiculo__patente"):
        patentes.setdefault(contrato_id, []).append(patente)
    for contrato_id, concepto in CargoContrato.objects.values_list("id_contrato_id", "concepto"):
        conceptos.setdefault(contrato_id, set()).add(concepto)
    # Primero los pagos, comparando con los conceptos tal como estaban.
    for pago in Pago.objects.exclude(concepto__isnull=True).exclude(concepto="").select_related("id_contrato"):
        nuevo = concepto_de_pago(pago.concepto, pago.id_contrato.numero_contrato, conceptos.get(pago.id_contrato_id, set()))
        if nuevo != pago.concepto:
            pago.concepto = nuevo
            pago.save(update_fields=["concepto"])
    for cargo in CargoContrato.objects.all():
        nuevo = acortar(cargo.concepto, patentes.get(cargo.id_contrato_id, []))
        if nuevo != cargo.concepto:
            cargo.concepto = nuevo
            cargo.save(update_fields=["concepto"])


def concepto_de_pago(texto, numero, conceptos_cargos):
    """Si el pago repetía los conceptos de los cargos, queda "Cargos adicionales"."""
    partes = [p.strip() for p in texto.split(" + ")]
    alquiler = f"Alquiler {numero}"
    otras = [p for p in partes if p != alquiler]
    if not otras:
        return texto
    es_de_cargos = all(
        p in conceptos_cargos or acortar(p, []) in {"Recargo por demora", "Cargo por combustible"} for p in otras
    )
    if not es_de_cargos:
        return texto
    return f"{alquiler} + cargos adicionales" if alquiler in partes else "Cargos adicionales"


class Migration(migrations.Migration):
    dependencies = [("miprimerapp", "0008_reabrir_finalizados_con_saldo")]
    operations = [migrations.RunPython(aplicar, migrations.RunPython.noop)]
