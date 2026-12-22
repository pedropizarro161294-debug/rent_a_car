"""Lógica del proceso de alquiler y de los pasos que lo siguen.

Circuito completo de un contrato:
    1. Registrar el alquiler  -> contrato CONFIRMADO, vehículos ALQUILADO (reservados).
    2. Registrar pagos        -> el saldo baja; la entrega exige saldo en cero.
    3. Entregar cada vehículo -> contrato EN_CURSO.
    4. Recibir cada vehículo  -> recargo por demora, cargo por combustible faltante y otros
                                 cargos, cada uno con su concepto en cargo_contrato (suma al saldo);
                                 el vehículo queda DISPONIBLE o EN_MANTENIMIENTO.
       Cuando se reciben todos y el saldo queda en cero, el contrato pasa a FINALIZADO.
       Si el cliente debe algo, sigue EN_CURSO hasta que pague (no se finaliza con deuda).
    El alquiler solo se puede anular mientras está CONFIRMADO (nada entregado);
    al anularlo se anulan sus pagos y se liberan los vehículos.

Todas las operaciones que modifican varias tablas se hacen dentro de
transaction.atomic(): si algo falla, no queda nada a medias (se revierte todo).
"""
from decimal import ROUND_HALF_UP, Decimal

from django.core.exceptions import ValidationError
from django.db import models, transaction
from django.db.models import Case, F, OuterRef, Subquery, Sum, Value, When
from django.db.models.functions import Coalesce
from django.utils import timezone

from auditoria.servicios import instantanea, registrar
from notificaciones.reglas import regla_pago_inusual
from miprimerapp.models import (
    FRACCION_COMBUSTIBLE, CargoContrato, ContratoAlquiler, DetalleContrato, Entrega, Pago, Recepcion, Vehiculo,
)

TASA_IVA = Decimal("21")
CENTAVOS = Decimal("0.01")


def _suma_por_contrato(modelo, **filtros):
    """Subconsulta con la suma de importes de un contrato (pagos o cargos)."""
    importes = (
        modelo.objects.filter(id_contrato=OuterRef("pk"), **filtros)
        .order_by()
        .values("id_contrato")
        .annotate(t=Sum("importe"))
        .values("t")
    )
    decimal = models.DecimalField(max_digits=14, decimal_places=2)
    return Coalesce(Subquery(importes, output_field=decimal), Value(Decimal("0")), output_field=decimal)


def anotar_saldo(contratos):
    """Agrega `saldo_a_cobrar` a cada contrato del queryset, calculado en la base de datos
    (mismo cálculo que ContratoAlquiler.saldo(): total + cargos - pagos registrados; 0 si está anulado).
    Así los listados pueden mostrar y filtrar los alquileres con saldo a cobrar."""
    decimal = models.DecimalField(max_digits=14, decimal_places=2)
    return contratos.annotate(
        saldo_a_cobrar=Case(
            When(estado="ANULADO", then=Value(Decimal("0"))),
            default=F("monto_total") + _suma_por_contrato(CargoContrato) - _suma_por_contrato(Pago, estado="REGISTRADO"),
            output_field=decimal,
        )
    )
# Precio por litro de combustible faltante si no está cargado en configuracion.
CLAVE_PRECIO_LITRO = "combustible.precio_litro"
PRECIO_LITRO_POR_DEFECTO = Decimal("3500")


def redondear(valor):
    return Decimal(valor).quantize(CENTAVOS, rounding=ROUND_HALF_UP)


def pesos(valor):
    """Importe con formato argentino: 1234.5 -> "1.234,50"."""
    return f"{Decimal(valor):,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def miles(valor):
    return f"{valor:,}".replace(",", ".")


def calcular_dias(fecha_inicio, fecha_fin):
    """Días a cobrar: diferencia entre fechas; retirar y devolver el mismo día cuenta 1 día."""
    return max((fecha_fin - fecha_inicio).days, 1)


def calcular_importes(tarifas, dias, porcentaje_descuento):
    """Devuelve los subtotales por renglón y los totales del comprobante.

    Las tarifas ya tienen el IVA incluido: no se suma encima del total. En
    importe_iva queda solo la parte del total que corresponde al impuesto.
    """
    renglones = [redondear(Decimal(t) * dias) for t in tarifas]
    subtotal = redondear(sum(renglones, Decimal("0")))
    descuento = redondear(subtotal * Decimal(porcentaje_descuento) / 100)
    total = subtotal - descuento
    iva = redondear(total * TASA_IVA / (100 + TASA_IVA))
    return {
        "renglones": renglones,
        "subtotal": subtotal,
        "importe_descuento": descuento,
        "importe_iva": iva,
        "monto_total": total,
    }


def importes_con_iva(contrato, detalles):
    """Importes del comprobante con el IVA ya incluido en cada precio.

    Los alquileres viejos se guardaron con el IVA sumado aparte: ahí se reparte
    en los renglones para respetar el total que se le cobró al cliente.
    El total es siempre el monto_total guardado: si al redondear sobra o falta
    un centavo, se ajusta en el último renglón para que la suma cierre.
    """
    iva_aparte = contrato.monto_total > contrato.subtotal - contrato.importe_descuento
    tasa = TASA_IVA if iva_aparte and contrato.importe_iva else Decimal("0")

    def con_iva(valor):
        return redondear(valor + valor * tasa / 100)

    detalles = list(detalles)
    subtotal = con_iva(contrato.subtotal) if contrato.importe_descuento else contrato.monto_total
    renglones = [
        {"detalle": d, "tarifa_diaria": con_iva(d.tarifa_diaria), "subtotal": con_iva(d.subtotal)} for d in detalles
    ]
    if renglones:
        renglones[-1]["subtotal"] += subtotal - sum(r["subtotal"] for r in renglones)
    return {"renglones": renglones, "subtotal": subtotal, "descuento": subtotal - contrato.monto_total}


def registrar_alquiler(*, cliente, vehiculos, fecha_inicio, fecha_fin, porcentaje_descuento, condiciones, usuario):
    ids = sorted(v.pk for v in vehiculos)
    with transaction.atomic():
        # Bloquea los vehículos elegidos para que otro usuario no los alquile al mismo tiempo.
        bloqueados = list(
            Vehiculo.objects.select_for_update().select_related("id_categoria").filter(pk__in=ids).order_by("pk")
        )
        no_disponibles = [v for v in bloqueados if v.estado_operativo != "DISPONIBLE" or v.estado != "ACTIVO"]
        if len(bloqueados) != len(ids) or no_disponibles:
            nombres = ", ".join(v.patente for v in no_disponibles) or "uno de los vehículos"
            raise ValidationError(f"Ya no está disponible: {nombres}. Volvé a elegir los vehículos.")

        dias = calcular_dias(fecha_inicio, fecha_fin)
        importes = calcular_importes([v.id_categoria.tarifa for v in bloqueados], dias, porcentaje_descuento)

        contrato = ContratoAlquiler.objects.create(
            id_cliente=cliente,
            id_empleado=usuario,
            fecha_inicio=fecha_inicio,
            fecha_fin=fecha_fin,
            cantidad_dias=dias,
            subtotal=importes["subtotal"],
            porcentaje_descuento=porcentaje_descuento,
            importe_descuento=importes["importe_descuento"],
            importe_iva=importes["importe_iva"],
            monto_total=importes["monto_total"],
            condiciones=condiciones or None,
            estado="CONFIRMADO",
        )
        # Número de comprobante automático a partir del ID.
        contrato.numero_contrato = f"A-{contrato.id_contrato:08d}"
        contrato.save(update_fields=["numero_contrato"])

        for vehiculo, subtotal in zip(bloqueados, importes["renglones"]):
            DetalleContrato.objects.create(
                id_contrato=contrato,
                id_vehiculo=vehiculo,
                tarifa_diaria=vehiculo.id_categoria.tarifa,
                cantidad_dias=dias,
                subtotal=subtotal,
            )
        # Actualiza la disponibilidad de los vehículos (y lo deja en el log de auditoría).
        for vehiculo in bloqueados:
            cambiar_estado_operativo(vehiculo, "ALQUILADO", usuario, f"Alquilado en el contrato {contrato.numero_contrato}")
    return contrato


def cambiar_estado_operativo(vehiculo, nuevo, usuario, descripcion):
    """Cambia la disponibilidad del vehículo y lo deja en el log de auditoría."""
    antes = instantanea(vehiculo)
    vehiculo.estado_operativo = nuevo
    vehiculo.save(update_fields=["estado_operativo"])
    registrar(usuario, vehiculo, antes, "MODIFICACION", descripcion)


def _liberar_vehiculos(contrato, usuario, motivo):
    ids = list(contrato.detalles.values_list("id_vehiculo", flat=True))
    vehiculos = Vehiculo.objects.select_for_update().filter(pk__in=ids, estado_operativo="ALQUILADO").order_by("pk")
    for vehiculo in vehiculos:
        cambiar_estado_operativo(vehiculo, "DISPONIBLE", usuario, f"{motivo} del contrato {contrato.numero_contrato}")


def _bloquear_contrato(contrato):
    return ContratoAlquiler.objects.select_for_update().get(pk=contrato.pk)


def anular_alquiler(contrato, *, motivo, usuario):
    with transaction.atomic():
        contrato = _bloquear_contrato(contrato)
        if contrato.estado != "CONFIRMADO":
            raise ValidationError("Solo se puede anular un alquiler confirmado (sin vehículos entregados).")
        motivo = (motivo or "").strip()
        if len(motivo) < 5:
            raise ValidationError("Indicá el motivo de la anulación (al menos 5 caracteres).")
        antes = instantanea(contrato)
        contrato.estado = "ANULADO"
        contrato.fecha_anulacion = timezone.now()
        contrato.motivo_anulacion = motivo
        contrato.id_empleado_anulacion = usuario
        contrato.save(update_fields=["estado", "fecha_anulacion", "motivo_anulacion", "id_empleado_anulacion"])
        registrar(usuario, contrato, antes, "ANULACION", f"Anulación del contrato {contrato.numero_contrato}: {motivo}")
        # Los pagos del contrato también se anulan (se devuelve el dinero al cliente).
        for pago in contrato.pagos.select_for_update().filter(estado="REGISTRADO"):
            _anular_pago(pago, usuario, f"Anulación del contrato {contrato.numero_contrato}")
        # Revierte el movimiento: los vehículos vuelven a estar disponibles.
        _liberar_vehiculos(contrato, usuario, "Anulación")
    return contrato


# ---------------------------------------------------------------- Pagos
def concepto_sugerido(contrato):
    """Qué se está pagando: "Alquiler A-00000009", "Cargos adicionales" o los dos.
    El detalle de cada cargo ya figura en la tabla de cargos adicionales."""
    pagado = Decimal(contrato.total_pagado())
    partes = []
    if pagado < contrato.monto_total:
        partes.append(f"Alquiler {contrato.numero_contrato}")
    if Decimal(contrato.total_a_pagar()) > max(pagado, Decimal(contrato.monto_total)):
        partes.append("cargos adicionales" if partes else "Cargos adicionales")
    return " + ".join(partes) or f"Alquiler {contrato.numero_contrato}"


def registrar_pago(contrato, *, importe, medio_pago, datos_tarjeta, comprobante_bancario, usuario, concepto=""):
    with transaction.atomic():
        contrato = _bloquear_contrato(contrato)
        if contrato.estado == "ANULADO":
            raise ValidationError("No se pueden registrar pagos en un alquiler anulado.")
        importe = redondear(importe)
        saldo = redondear(contrato.saldo())
        if importe <= 0:
            raise ValidationError("El importe debe ser mayor que cero.")
        if importe > saldo:
            raise ValidationError(f"El importe supera el saldo pendiente (${pesos(saldo)}).")
        if contrato.estado != "CONFIRMADO" and importe != saldo:
            # Cargos posteriores a la entrega/devolución (demora, combustible, mantenimiento, otros):
            # no se aceptan pagos en partes, se cobran completos en un solo pago.
            raise ValidationError(
                f"Los cargos posteriores a la devolución se pagan completos, en un solo pago: el importe debe ser ${pesos(saldo)}."
            )
        if medio_pago == "TARJETA" and not (datos_tarjeta and len(datos_tarjeta) == 4 and datos_tarjeta.isdigit()):
            raise ValidationError("Para pagos con tarjeta indicá los últimos 4 dígitos.")
        if medio_pago == "TRANSFERENCIA" and not (comprobante_bancario or "").strip():
            raise ValidationError("Para transferencias indicá el número de comprobante bancario.")
        pago = Pago.objects.create(
            id_contrato=contrato,
            id_empleado=usuario,
            importe=importe,
            medio_pago=medio_pago,
            datos_tarjeta=datos_tarjeta if medio_pago == "TARJETA" else None,
            comprobante_bancario=comprobante_bancario.strip() if medio_pago == "TRANSFERENCIA" else None,
            estado="REGISTRADO",
            concepto=((concepto or "").strip() or concepto_sugerido(contrato))[:255],
        )
        # Parcial 2 (M3): regla en tiempo real "pago inusual", una vez confirmado el pago.
        transaction.on_commit(lambda: regla_pago_inusual(pago))
        # Si con este pago se saldó la deuda y ya se devolvió todo, el alquiler termina.
        actualizar_finalizacion(contrato, usuario)
        return pago


def _anular_pago(pago, usuario, motivo):
    antes = instantanea(pago)
    pago.estado = "ANULADO"
    pago.save(update_fields=["estado"])
    registrar(usuario, pago, antes, "ANULACION", f"Anulación del pago {pago.pk} del contrato {pago.id_contrato.numero_contrato}: {motivo}")


def anular_pago(pago, *, motivo, usuario):
    with transaction.atomic():
        pago = Pago.objects.select_for_update().select_related("id_contrato").get(pk=pago.pk)
        if pago.estado != "REGISTRADO":
            raise ValidationError("El pago ya está anulado.")
        motivo = (motivo or "").strip()
        if len(motivo) < 5:
            raise ValidationError("Indicá el motivo de la anulación (al menos 5 caracteres).")
        _anular_pago(pago, usuario, motivo)
        # Si el alquiler estaba finalizado y ahora vuelve a tener saldo, se reabre.
        actualizar_finalizacion(pago.id_contrato, usuario)
    return pago


# ---------------------------------------------------------------- Entrega y recepción
def ultimo_kilometraje(vehiculo):
    """Último kilometraje registrado del vehículo (en una entrega o una recepción)."""
    valores = [
        Entrega.objects.filter(id_vehiculo=vehiculo).order_by("-fecha_entrega").values_list("kilometraje", flat=True).first(),
        Recepcion.objects.filter(id_vehiculo=vehiculo).order_by("-fecha_recepcion").values_list("kilometraje", flat=True).first(),
    ]
    return max([v for v in valores if v is not None], default=0)


def vehiculos_del_contrato(contrato):
    """Renglones del contrato con su entrega y su recepción (si ya ocurrieron)."""
    entregas = {e.id_vehiculo_id: e for e in contrato.entregas.select_related("id_empleado")}
    recepciones = {r.id_vehiculo_id: r for r in contrato.recepciones.select_related("id_empleado")}
    renglones = []
    for detalle in contrato.detalles.select_related("id_vehiculo__id_categoria"):
        renglones.append({
            "detalle": detalle,
            "vehiculo": detalle.id_vehiculo,
            "entrega": entregas.get(detalle.id_vehiculo_id),
            "recepcion": recepciones.get(detalle.id_vehiculo_id),
        })
    for r in renglones:
        r["combustible"] = diferencia_combustible(r["vehiculo"], r["entrega"], r["recepcion"])
    return renglones


def _detalle_del_contrato(contrato, vehiculo):
    detalle = contrato.detalles.filter(id_vehiculo=vehiculo).first()
    if detalle is None:
        raise ValidationError("El vehículo no pertenece a este alquiler.")
    return detalle


def registrar_entrega(contrato, vehiculo, *, kilometraje, nivel_combustible, estado_vehiculo, usuario):
    with transaction.atomic():
        contrato = _bloquear_contrato(contrato)
        vehiculo = Vehiculo.objects.select_for_update().get(pk=vehiculo.pk)
        if contrato.estado not in ("CONFIRMADO", "EN_CURSO"):
            raise ValidationError("Solo se pueden entregar vehículos de un alquiler confirmado o en curso.")
        _detalle_del_contrato(contrato, vehiculo)
        if contrato.entregas.filter(id_vehiculo=vehiculo).exists():
            raise ValidationError(f"El vehículo {vehiculo.patente} ya fue entregado.")
        if timezone.localdate() < contrato.fecha_inicio:
            raise ValidationError(f"La entrega se puede registrar desde la fecha de retiro ({contrato.fecha_inicio:%d/%m/%Y}).")
        if redondear(contrato.saldo()) > 0:
            raise ValidationError(f"El alquiler tiene saldo pendiente (${pesos(contrato.saldo())}). Registrá el pago antes de entregar.")
        if vehiculo.estado_operativo != "ALQUILADO":
            raise ValidationError(f"El vehículo {vehiculo.patente} no está reservado para este alquiler.")
        minimo = ultimo_kilometraje(vehiculo)
        if kilometraje < minimo:
            raise ValidationError(f"El kilometraje no puede ser menor al último registrado ({miles(minimo)} km).")
        entrega = Entrega.objects.create(
            id_contrato=contrato,
            id_vehiculo=vehiculo,
            id_empleado=usuario,
            kilometraje=kilometraje,
            nivel_combustible=nivel_combustible,
            estado_vehiculo=estado_vehiculo,
        )
        if contrato.estado == "CONFIRMADO":
            antes = instantanea(contrato)
            contrato.estado = "EN_CURSO"
            contrato.save(update_fields=["estado"])
            registrar(usuario, contrato, antes, "MODIFICACION", f"Entrega de {vehiculo.patente}: el contrato {contrato.numero_contrato} queda en curso")
    return entrega


def calcular_recargo_demora(tarifa_diaria, dias_demora):
    """Cada día de demora se cobra a la tarifa diaria del contrato (IVA incluido, sin descuento)."""
    return redondear(Decimal(tarifa_diaria) * dias_demora)


def precio_litro_combustible():
    """Precio por litro que fija la empresa (Notificaciones > Configuración). No es el del
    surtidor: incluye el tiempo de ir a cargar. IVA incluido."""
    from notificaciones.models import Configuracion

    precio = Configuracion.obtener(CLAVE_PRECIO_LITRO, PRECIO_LITRO_POR_DEFECTO)
    return redondear(precio if precio is not None and precio >= 0 else PRECIO_LITRO_POR_DEFECTO)


def calcular_cargo_combustible(capacidad_tanque, nivel_entrega, nivel_recepcion, precio_litro):
    """Litros faltantes = capacidad del tanque x (nivel con que se entregó - nivel con que volvió).
    Devuelve (litros, importe). Si vuelve con el mismo nivel o más, no hay cargo."""
    diferencia = FRACCION_COMBUSTIBLE.get(nivel_entrega, Decimal("1")) - FRACCION_COMBUSTIBLE.get(nivel_recepcion, Decimal("1"))
    if diferencia <= 0:
        return Decimal("0.00"), Decimal("0.00")
    litros = redondear(Decimal(capacidad_tanque) * diferencia)
    return litros, redondear(litros * Decimal(precio_litro))


def falla_sin_reparar(vehiculo):
    """Falla anotada en la última devolución del vehículo que no fue a mantenimiento
    (ni tuvo un mantenimiento después). None si no hay."""
    recepcion = Recepcion.objects.filter(id_vehiculo=vehiculo).order_by("-fecha_recepcion", "-pk").first()
    if recepcion is None or not (recepcion.informe_devolucion or "").strip():
        return None
    if recepcion.mantenimientos.exists():
        return None
    if vehiculo.mantenimientos.filter(fecha_mantenimiento__gte=timezone.localtime(recepcion.fecha_recepcion).date()).exists():
        return None
    return recepcion


def diferencia_combustible(vehiculo, entrega, recepcion):
    """Salió / volvió / diferencia de un vehículo ya devuelto (None si todavía no volvió).
    Si vuelve con menos se cobra lo que falta; si vuelve con más no se devuelve dinero."""
    if entrega is None or recepcion is None:
        return None
    fraccion = (
        FRACCION_COMBUSTIBLE.get(entrega.nivel_combustible, Decimal("1"))
        - FRACCION_COMBUSTIBLE.get(recepcion.nivel_combustible, Decimal("1"))
    )
    cantidad = redondear(Decimal(vehiculo.capacidad_tanque) * abs(fraccion))
    if fraccion > 0:
        texto, cargo = f"Faltan {litros(cantidad)} L", recepcion.importe_combustible
    elif fraccion < 0:
        texto, cargo = f"Sobran {litros(cantidad)} L", None
    else:
        texto, cargo = "Igual", None
    return {
        "salio": entrega.get_nivel_combustible_display(),
        "volvio": recepcion.get_nivel_combustible_display(),
        "texto": texto,
        "cargo": cargo,
        "falta": fraccion > 0,
    }


def litros(valor):
    """25.00 -> "25"; 12.50 -> "12,5"."""
    return f"{Decimal(valor).normalize():f}".replace(".", ",")


def registrar_recepcion(
    contrato, vehiculo, *, kilometraje, nivel_combustible, estado_vehiculo, informe_devolucion,
    otros_cargos, usuario, concepto_otros_cargos="", requiere_mantenimiento=False, costo_reparacion=0,
):
    # Import local para evitar dependencia circular (mantenimiento usa cambiar_estado_operativo).
    from mantenimiento.servicios import registrar_mantenimiento

    with transaction.atomic():
        contrato = _bloquear_contrato(contrato)
        vehiculo = Vehiculo.objects.select_for_update().get(pk=vehiculo.pk)
        detalle = _detalle_del_contrato(contrato, vehiculo)
        entrega = contrato.entregas.filter(id_vehiculo=vehiculo).first()
        if contrato.estado != "EN_CURSO" or entrega is None:
            raise ValidationError(f"El vehículo {vehiculo.patente} todavía no fue entregado.")
        if contrato.recepciones.filter(id_vehiculo=vehiculo).exists():
            raise ValidationError(f"El vehículo {vehiculo.patente} ya fue recibido.")
        if kilometraje < entrega.kilometraje:
            raise ValidationError(f"El kilometraje no puede ser menor al de la entrega ({miles(entrega.kilometraje)} km).")
        otros_cargos = redondear(otros_cargos or 0)
        if otros_cargos < 0:
            raise ValidationError("Los otros cargos no pueden ser negativos.")
        # Regla: si se anota una falla al devolver, el vehículo va sí o sí a mantenimiento correctivo.
        requiere_mantenimiento = requiere_mantenimiento or bool((informe_devolucion or "").strip())
        costo_reparacion = redondear(costo_reparacion or 0)
        if costo_reparacion < 0:
            raise ValidationError("La reparación a cobrar no puede ser negativa.")
        if costo_reparacion > 0 and not (informe_devolucion or "").strip():
            raise ValidationError("Describí la falla que se cobra.")
        if requiere_mantenimiento and not (informe_devolucion or "").strip():
            raise ValidationError("Describí la falla en el informe para enviar el vehículo a mantenimiento.")

        concepto_otros_cargos = (concepto_otros_cargos or "").strip() or "Otros cargos de la devolución"

        dias_demora = max((timezone.localdate() - contrato.fecha_fin).days, 0)
        recargo_demora = calcular_recargo_demora(detalle.tarifa_diaria, dias_demora)
        precio_litro = precio_litro_combustible()
        litros_faltantes, importe_combustible = calcular_cargo_combustible(
            vehiculo.capacidad_tanque, entrega.nivel_combustible, nivel_combustible, precio_litro
        )
        recargo = recargo_demora + importe_combustible + otros_cargos
        recepcion = Recepcion.objects.create(
            id_contrato=contrato,
            id_vehiculo=vehiculo,
            id_empleado=usuario,
            kilometraje=kilometraje,
            nivel_combustible=nivel_combustible,
            estado_vehiculo=estado_vehiculo,
            informe_devolucion=(informe_devolucion or "").strip() or None,
            dias_demora=dias_demora,
            litros_faltantes=litros_faltantes,
            precio_litro=precio_litro,
            importe_combustible=importe_combustible,
            importe_recargo=recargo,
        )
        # Cada cargo queda con un concepto corto; los días, litros y precios van en cantidad y precio unitario.
        if recargo_demora > 0:
            _agregar_cargo(
                recepcion, "DEMORA", "Recargo por demora",
                dias_demora, calcular_recargo_demora(detalle.tarifa_diaria, 1), recargo_demora, usuario,
            )
        if importe_combustible > 0:
            _agregar_cargo(
                recepcion, "COMBUSTIBLE", "Cargo por combustible",
                litros_faltantes, precio_litro, importe_combustible, usuario,
            )
        if otros_cargos > 0:
            _agregar_cargo(recepcion, "OTRO", concepto_otros_cargos, 1, otros_cargos, otros_cargos, usuario)

        if requiere_mantenimiento:
            mantenimiento = registrar_mantenimiento(
                vehiculo,
                tipo="CORRECTIVO",
                fecha=timezone.localdate(),
                reporte_falla=recepcion.informe_devolucion,
                plan="",
                usuario=usuario,
                recepcion=recepcion,
            )
            # La reparación se cobra junto con los otros cargos de la devolución (un solo pago).
            if costo_reparacion > 0:
                from mantenimiento.servicios import concepto_por_defecto

                cargo = _agregar_cargo(
                    recepcion, "MANTENIMIENTO", concepto_por_defecto(mantenimiento),
                    1, costo_reparacion, costo_reparacion, usuario,
                )
                cargo.id_mantenimiento = mantenimiento
                cargo.save(update_fields=["id_mantenimiento"])
                Recepcion.objects.filter(pk=recepcion.pk).update(importe_recargo=recargo + costo_reparacion)
                recepcion.importe_recargo = recargo + costo_reparacion
        else:
            cambiar_estado_operativo(vehiculo, "DISPONIBLE", usuario, f"Devolución del contrato {contrato.numero_contrato}")

        # Si ya se recibieron todos los vehículos y no queda deuda, el alquiler termina.
        actualizar_finalizacion(contrato, usuario)
    return recepcion


def actualizar_finalizacion(contrato, usuario):
    """Regla: un alquiler solo queda FINALIZADO si se devolvieron todos los vehículos
    y el cliente no debe nada. Si después aparece un saldo (cargo de mantenimiento,
    pago anulado), vuelve a EN_CURSO hasta que se cobre."""
    if contrato.estado not in ("EN_CURSO", "FINALIZADO") or not contrato.todos_recibidos():
        return
    sin_deuda = redondear(contrato.saldo()) <= 0
    if contrato.estado == "EN_CURSO" and sin_deuda:
        antes = instantanea(contrato)
        contrato.estado = "FINALIZADO"
        contrato.fecha_finalizacion = timezone.now()
        contrato.save(update_fields=["estado", "fecha_finalizacion"])
        registrar(usuario, contrato, antes, "FINALIZACION", f"Alquiler {contrato.numero_contrato} finalizado: vehículos devueltos y saldo en cero")
    elif contrato.estado == "FINALIZADO" and not sin_deuda:
        antes = instantanea(contrato)
        contrato.estado = "EN_CURSO"
        contrato.fecha_finalizacion = None
        contrato.save(update_fields=["estado", "fecha_finalizacion"])
        registrar(usuario, contrato, antes, "MODIFICACION", f"Alquiler {contrato.numero_contrato} reabierto: el cliente tiene saldo a cobrar")


def reabrir_finalizados_con_saldo(contratos=None):
    """Deja EN_CURSO los alquileres FINALIZADO que todavía tienen saldo a cobrar
    (lo usan los comandos de datos de ejemplo para respetar la regla)."""
    contratos = ContratoAlquiler.objects.all() if contratos is None else contratos
    ids = list(anotar_saldo(contratos.filter(estado="FINALIZADO")).filter(saldo_a_cobrar__gt=0).values_list("pk", flat=True))
    return ContratoAlquiler.objects.filter(pk__in=ids).update(estado="EN_CURSO", fecha_finalizacion=None)


def _agregar_cargo(recepcion, tipo, concepto, cantidad, precio_unitario, importe, usuario):
    return CargoContrato.objects.create(
        id_contrato=recepcion.id_contrato,
        id_vehiculo=recepcion.id_vehiculo,
        id_recepcion=recepcion,
        id_empleado=usuario,
        tipo_cargo=tipo,
        concepto=concepto[:255],
        cantidad=cantidad,
        precio_unitario=precio_unitario,
        importe=importe,
        fecha_cargo=recepcion.fecha_recepcion,
    )
