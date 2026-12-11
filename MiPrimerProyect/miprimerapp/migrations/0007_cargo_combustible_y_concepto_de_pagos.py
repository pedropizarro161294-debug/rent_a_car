# Devolución del profesor:
#   1. Cargo por combustible: al recibir el vehículo se calcula solo el cargo por los litros
#      faltantes (capacidad del tanque x diferencia de nivel) al precio por litro de la empresa.
#   2. Cada pago/cargo dice por qué se cobró (p. ej. "Pago por luz de giro quemada").
# Nueva tabla cargo_contrato con el detalle de los cargos extra de cada contrato. Los recargos
# de las devoluciones ya registradas se pasan a esa tabla (demora + otros cargos).
from decimal import ROUND_HALF_UP, Decimal

import django.db.models.deletion
import django.utils.timezone
from django.db import migrations, models

CENTAVOS = Decimal("0.01")


def pasar_recargos_a_cargos(apps, schema_editor):
    Recepcion = apps.get_model("miprimerapp", "Recepcion")
    DetalleContrato = apps.get_model("miprimerapp", "DetalleContrato")
    CargoContrato = apps.get_model("miprimerapp", "CargoContrato")
    for r in Recepcion.objects.filter(importe_recargo__gt=0).select_related("id_contrato"):
        restante = r.importe_recargo
        comunes = {
            "id_contrato_id": r.id_contrato_id, "id_vehiculo_id": r.id_vehiculo_id, "id_recepcion_id": r.pk,
            "id_empleado_id": r.id_empleado_id, "fecha_cargo": r.fecha_recepcion,
        }
        if r.dias_demora:
            detalle = DetalleContrato.objects.filter(id_contrato_id=r.id_contrato_id, id_vehiculo_id=r.id_vehiculo_id).first()
            tarifa = detalle.tarifa_diaria if detalle else Decimal("0")
            neto = (tarifa * r.dias_demora).quantize(CENTAVOS, ROUND_HALF_UP)
            demora = min((neto + neto * Decimal("21") / 100).quantize(CENTAVOS, ROUND_HALF_UP), restante)
            if demora > 0:
                CargoContrato.objects.create(
                    tipo_cargo="DEMORA", concepto=f"Recargo por {r.dias_demora} día(s) de demora",
                    cantidad=r.dias_demora, precio_unitario=(demora / r.dias_demora).quantize(CENTAVOS, ROUND_HALF_UP),
                    importe=demora, **comunes,
                )
                restante -= demora
        if restante > 0:
            CargoContrato.objects.create(
                tipo_cargo="OTRO", concepto="Otros cargos de la devolución", cantidad=1,
                precio_unitario=restante, importe=restante, **comunes,
            )


def completar_conceptos(apps, schema_editor):
    """Pagos ya registrados: lo que cubre el total del alquiler es "Alquiler", el resto, recargos."""
    ContratoAlquiler = apps.get_model("miprimerapp", "ContratoAlquiler")
    Pago = apps.get_model("miprimerapp", "Pago")
    for contrato in ContratoAlquiler.objects.all():
        acumulado = Decimal("0")
        for pago in Pago.objects.filter(id_contrato=contrato, concepto__isnull=True).order_by("fecha_pago", "id_pago"):
            if acumulado + pago.importe <= contrato.monto_total:
                concepto = f"Alquiler {contrato.numero_contrato}"
            elif acumulado >= contrato.monto_total:
                concepto = f"Recargos del alquiler {contrato.numero_contrato}"
            else:
                concepto = f"Alquiler {contrato.numero_contrato} + recargos"
            if pago.estado == "REGISTRADO":
                acumulado += pago.importe
            pago.concepto = concepto
            pago.save(update_fields=["concepto"])
    Mantenimiento = apps.get_model("miprimerapp", "Mantenimiento")
    for m in Mantenimiento.objects.filter(estado="FINALIZADO", costo__gt=0, concepto_pago__isnull=True):
        m.concepto_pago = f"Pago por {(m.descripcion or 'mantenimiento').strip()}"[:255]
        m.save(update_fields=["concepto_pago"])


class Migration(migrations.Migration):

    dependencies = [
        ("miprimerapp", "0006_procesos_pago_entrega_recepcion_mantenimiento"),
    ]

    operations = [
        migrations.AddField(
            model_name="mantenimiento",
            name="concepto_pago",
            field=models.CharField(
                blank=True, db_column="CONCEPTO_PAGO", max_length=255, null=True
            ),
        ),
        migrations.AddField(
            model_name="pago",
            name="concepto",
            field=models.CharField(
                blank=True, db_column="CONCEPTO", max_length=255, null=True
            ),
        ),
        migrations.AddField(
            model_name="recepcion",
            name="importe_combustible",
            field=models.DecimalField(
                db_column="IMPORTE_COMBUSTIBLE",
                decimal_places=2,
                default=0,
                max_digits=12,
            ),
        ),
        migrations.AddField(
            model_name="recepcion",
            name="litros_faltantes",
            field=models.DecimalField(
                db_column="LITROS_FALTANTES", decimal_places=2, default=0, max_digits=6
            ),
        ),
        migrations.AddField(
            model_name="recepcion",
            name="precio_litro",
            field=models.DecimalField(
                db_column="PRECIO_LITRO", decimal_places=2, default=0, max_digits=10
            ),
        ),
        migrations.AddField(
            model_name="vehiculo",
            name="capacidad_tanque",
            field=models.PositiveSmallIntegerField(
                db_column="CAPACIDAD_TANQUE", default=50
            ),
        ),
        migrations.CreateModel(
            name="CargoContrato",
            fields=[
                (
                    "id_cargo",
                    models.AutoField(
                        db_column="ID_CARGO", primary_key=True, serialize=False
                    ),
                ),
                (
                    "tipo_cargo",
                    models.CharField(
                        choices=[
                            ("DEMORA", "Recargo por demora"),
                            ("COMBUSTIBLE", "Combustible faltante"),
                            ("MANTENIMIENTO", "Mantenimiento"),
                            ("OTRO", "Otros cargos"),
                        ],
                        db_column="TIPO_CARGO",
                        max_length=15,
                    ),
                ),
                ("concepto", models.CharField(db_column="CONCEPTO", max_length=255)),
                (
                    "cantidad",
                    models.DecimalField(
                        db_column="CANTIDAD", decimal_places=2, default=1, max_digits=10
                    ),
                ),
                (
                    "precio_unitario",
                    models.DecimalField(
                        db_column="PRECIO_UNITARIO", decimal_places=2, max_digits=12
                    ),
                ),
                (
                    "importe",
                    models.DecimalField(
                        db_column="IMPORTE", decimal_places=2, max_digits=12
                    ),
                ),
                (
                    "fecha_cargo",
                    models.DateTimeField(
                        db_column="FECHA_CARGO", default=django.utils.timezone.now
                    ),
                ),
                (
                    "id_contrato",
                    models.ForeignKey(
                        db_column="ID_CONTRATO",
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="cargos",
                        to="miprimerapp.contratoalquiler",
                    ),
                ),
                (
                    "id_empleado",
                    models.ForeignKey(
                        db_column="ID_EMPLEADO",
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="cargos",
                        to="miprimerapp.empleado",
                    ),
                ),
                (
                    "id_mantenimiento",
                    models.ForeignKey(
                        blank=True,
                        db_column="ID_MANTENIMIENTO",
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="cargos",
                        to="miprimerapp.mantenimiento",
                    ),
                ),
                (
                    "id_recepcion",
                    models.ForeignKey(
                        blank=True,
                        db_column="ID_RECEPCION",
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="cargos",
                        to="miprimerapp.recepcion",
                    ),
                ),
                (
                    "id_vehiculo",
                    models.ForeignKey(
                        blank=True,
                        db_column="ID_VEHICULO",
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="cargos",
                        to="miprimerapp.vehiculo",
                    ),
                ),
            ],
            options={
                "verbose_name": "cargo del contrato",
                "verbose_name_plural": "cargos del contrato",
                "db_table": "cargo_contrato",
                "ordering": ["fecha_cargo", "id_cargo"],
                "managed": True,
            },
        ),
        migrations.RunPython(pasar_recargos_a_cargos, migrations.RunPython.noop),
        migrations.RunPython(completar_conceptos, migrations.RunPython.noop),
    ]
