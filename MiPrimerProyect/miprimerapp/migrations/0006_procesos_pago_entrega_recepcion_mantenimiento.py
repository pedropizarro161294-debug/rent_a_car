# Procesos que completan el circuito del alquiler:
#   pago (ahora ligado al contrato, ya no a la reserva), entrega y recepción por
#   vehículo del contrato, recargos por demora, y mantenimiento con su historial.
# Los pagos que existieran ligados a una reserva pasan al contrato de esa reserva.

import django.db.models.deletion
import django.utils.timezone
from django.db import migrations, models


def pasar_pagos_al_contrato(apps, schema_editor):
    Pago = apps.get_model("miprimerapp", "Pago")
    ContratoAlquiler = apps.get_model("miprimerapp", "ContratoAlquiler")
    sin_contrato = []
    for pago in Pago.objects.all():
        contrato = ContratoAlquiler.objects.filter(id_reserva_id=pago.id_reserva_id).order_by("pk").first()
        if contrato is None:
            sin_contrato.append(str(pago.pk))
            continue
        pago.id_contrato_id = contrato.pk
        pago.save(update_fields=["id_contrato"])
    if sin_contrato:
        raise RuntimeError(
            "Hay pagos de reservas que no tienen contrato (ID_PAGO: " + ", ".join(sin_contrato) + "). "
            "Asignales un contrato o borralos antes de migrar."
        )


class Migration(migrations.Migration):

    dependencies = [
        ("miprimerapp", "0005_proceso_alquiler"),
    ]

    operations = [
        migrations.AlterModelOptions(
            name="mantenimiento",
            options={
                "managed": True,
                "ordering": ["-fecha_mantenimiento", "-id_mantenimiento"],
            },
        ),
        migrations.AlterModelOptions(
            name="pago",
            options={"managed": True, "ordering": ["fecha_pago", "id_pago"]},
        ),
        migrations.RemoveField(
            model_name="entrega",
            name="id_cliente",
        ),
        migrations.AddField(
            model_name="mantenimiento",
            name="costo",
            field=models.DecimalField(
                db_column="COSTO", decimal_places=2, default=0, max_digits=12
            ),
        ),
        migrations.AddField(
            model_name="mantenimiento",
            name="fecha_finalizacion",
            field=models.DateTimeField(
                blank=True, db_column="FECHA_FINALIZACION", null=True
            ),
        ),
        migrations.AddField(
            model_name="mantenimiento",
            name="id_recepcion",
            field=models.ForeignKey(
                blank=True,
                db_column="ID_RECEPCION",
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="mantenimientos",
                to="miprimerapp.recepcion",
            ),
        ),
        migrations.AddField(
            model_name="pago",
            name="id_contrato",
            field=models.ForeignKey(
                db_column="ID_CONTRATO",
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="pagos",
                to="miprimerapp.contratoalquiler",
            ),
        ),
        migrations.RunPython(pasar_pagos_al_contrato, migrations.RunPython.noop),
        migrations.RemoveField(
            model_name="pago",
            name="id_reserva",
        ),
        migrations.AlterField(
            model_name="pago",
            name="id_contrato",
            field=models.ForeignKey(
                db_column="ID_CONTRATO",
                on_delete=django.db.models.deletion.PROTECT,
                related_name="pagos",
                to="miprimerapp.contratoalquiler",
            ),
        ),
        migrations.AddField(
            model_name="recepcion",
            name="dias_demora",
            field=models.PositiveIntegerField(db_column="DIAS_DEMORA", default=0),
        ),
        migrations.AddField(
            model_name="recepcion",
            name="importe_recargo",
            field=models.DecimalField(
                db_column="IMPORTE_RECARGO", decimal_places=2, default=0, max_digits=12
            ),
        ),
        migrations.AlterField(
            model_name="contratoalquiler",
            name="estado",
            field=models.CharField(
                choices=[
                    ("CONFIRMADO", "Confirmado"),
                    ("EN_CURSO", "En curso"),
                    ("FINALIZADO", "Finalizado"),
                    ("ANULADO", "Anulado"),
                ],
                db_column="ESTADO",
                default="CONFIRMADO",
                max_length=15,
            ),
        ),
        migrations.AlterField(
            model_name="entrega",
            name="fecha_entrega",
            field=models.DateTimeField(
                db_column="FECHA_ENTREGA", default=django.utils.timezone.now
            ),
        ),
        migrations.AlterField(
            model_name="entrega",
            name="id_contrato",
            field=models.ForeignKey(
                db_column="ID_CONTRATO",
                on_delete=django.db.models.deletion.PROTECT,
                related_name="entregas",
                to="miprimerapp.contratoalquiler",
            ),
        ),
        migrations.AlterField(
            model_name="entrega",
            name="nivel_combustible",
            field=models.CharField(
                choices=[
                    ("LLENO", "Lleno"),
                    ("3/4", "3/4"),
                    ("1/2", "1/2"),
                    ("1/4", "1/4"),
                    ("RESERVA", "Reserva"),
                ],
                db_column="NIVEL_COMBUSTIBLE",
                max_length=20,
            ),
        ),
        migrations.AlterField(
            model_name="mantenimiento",
            name="estado",
            field=models.CharField(
                choices=[("PENDIENTE", "Pendiente"), ("FINALIZADO", "Finalizado")],
                db_column="ESTADO",
                default="PENDIENTE",
                max_length=15,
            ),
        ),
        migrations.AlterField(
            model_name="pago",
            name="estado",
            field=models.CharField(
                choices=[("REGISTRADO", "Registrado"), ("ANULADO", "Anulado")],
                db_column="ESTADO",
                default="REGISTRADO",
                max_length=15,
            ),
        ),
        migrations.AlterField(
            model_name="pago",
            name="fecha_pago",
            field=models.DateTimeField(
                db_column="FECHA_PAGO", default=django.utils.timezone.now
            ),
        ),
        migrations.AlterField(
            model_name="recepcion",
            name="fecha_recepcion",
            field=models.DateTimeField(
                db_column="FECHA_RECEPCION", default=django.utils.timezone.now
            ),
        ),
        migrations.AlterField(
            model_name="recepcion",
            name="id_contrato",
            field=models.ForeignKey(
                db_column="ID_CONTRATO",
                on_delete=django.db.models.deletion.PROTECT,
                related_name="recepciones",
                to="miprimerapp.contratoalquiler",
            ),
        ),
        migrations.AlterField(
            model_name="recepcion",
            name="nivel_combustible",
            field=models.CharField(
                choices=[
                    ("LLENO", "Lleno"),
                    ("3/4", "3/4"),
                    ("1/2", "1/2"),
                    ("1/4", "1/4"),
                    ("RESERVA", "Reserva"),
                ],
                db_column="NIVEL_COMBUSTIBLE",
                max_length=20,
            ),
        ),
        migrations.AddConstraint(
            model_name="entrega",
            constraint=models.UniqueConstraint(
                fields=("id_contrato", "id_vehiculo"),
                name="uq_entrega_contrato_vehiculo",
            ),
        ),
        migrations.AddConstraint(
            model_name="recepcion",
            constraint=models.UniqueConstraint(
                fields=("id_contrato", "id_vehiculo"),
                name="uq_recepcion_contrato_vehiculo",
            ),
        ),
    ]
