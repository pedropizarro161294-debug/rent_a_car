-- =====================================================================
-- Devolución del profesor sobre el circuito completo
--   1) Cargo por combustible: al recibir el vehículo se registra el nivel del
--      tanque y, si vuelve con menos del que salió (normalmente lleno), el
--      sistema calcula solo los litros faltantes x el precio por litro que fija
--      la empresa (no el del surtidor; por defecto $3.500, configurable).
--   2) Motivo de cada pago/cargo: "Pago por luz de giro quemada", "Cargo por
--      combustible: 25 L faltantes", etc. Se ve en el detalle, el comprobante y
--      los reportes.
-- Base: alquiler_autos_y_camionetas (MySQL / MariaDB)
--
-- Ejecutar DESPUÉS de parcial2_notificaciones_reportes.sql.
-- Este script deja la base igual que las migraciones de Django:
--   miprimerapp/migrations/0007_cargo_combustible_y_concepto_de_pagos.py
--   notificaciones/migrations/0003_precio_litro_combustible.py
-- Si usás `python manage.py migrate` NO hace falta ejecutarlo.
--
-- Litros faltantes = CAPACIDAD_TANQUE x (fracción al entregar - fracción al recibir)
--   LLENO = 1 · 3/4 = 0,75 · 1/2 = 0,5 · 1/4 = 0,25 · RESERVA = 0,125
--   Ej.: tanque de 50 L, sale lleno y vuelve con 1/2 -> 25 L x $3.500 = $87.500
-- =====================================================================
USE alquiler_autos_y_camionetas;

START TRANSACTION;

-- ---------------------------------------------------------------------
-- 1) VEHICULO: capacidad del tanque (litros)
-- ---------------------------------------------------------------------
ALTER TABLE `vehiculo`
  ADD COLUMN `CAPACIDAD_TANQUE` smallint unsigned NOT NULL DEFAULT 50;

-- ---------------------------------------------------------------------
-- 2) RECEPCION: litros faltantes, precio por litro aplicado e importe del combustible.
--    IMPORTE_RECARGO sigue siendo el total de la devolución (demora + combustible + otros).
-- ---------------------------------------------------------------------
ALTER TABLE `recepcion`
  ADD COLUMN `LITROS_FALTANTES`    decimal(6,2)  NOT NULL DEFAULT 0 AFTER `DIAS_DEMORA`,
  ADD COLUMN `PRECIO_LITRO`        decimal(10,2) NOT NULL DEFAULT 0 AFTER `LITROS_FALTANTES`,
  ADD COLUMN `IMPORTE_COMBUSTIBLE` decimal(12,2) NOT NULL DEFAULT 0 AFTER `PRECIO_LITRO`;

-- ---------------------------------------------------------------------
-- 3) PAGO: concepto (qué se pagó)  /  MANTENIMIENTO: motivo del pago
-- ---------------------------------------------------------------------
ALTER TABLE `pago`          ADD COLUMN `CONCEPTO`      varchar(255) NULL;
ALTER TABLE `mantenimiento` ADD COLUMN `CONCEPTO_PAGO` varchar(255) NULL AFTER `COSTO`;

-- ---------------------------------------------------------------------
-- 4) CARGO_CONTRATO: cargos adicionales de cada contrato con su concepto.
--    TIPO_CARGO: DEMORA / COMBUSTIBLE / MANTENIMIENTO / OTRO.
--    Total a pagar del contrato = MONTO_TOTAL + SUM(cargo_contrato.IMPORTE).
-- ---------------------------------------------------------------------
CREATE TABLE `cargo_contrato` (
  `ID_CARGO`         int(11)       NOT NULL AUTO_INCREMENT,
  `ID_CONTRATO`      int(11)       NOT NULL,
  `ID_VEHICULO`      int(11)       NULL,
  `ID_RECEPCION`     int(11)       NULL,
  `ID_MANTENIMIENTO` int(11)       NULL,
  `ID_EMPLEADO`      int(11)       NOT NULL,
  `TIPO_CARGO`       varchar(15)   NOT NULL,
  `CONCEPTO`         varchar(255)  NOT NULL,
  `CANTIDAD`         decimal(10,2) NOT NULL DEFAULT 1,   -- días de demora, litros, 1
  `PRECIO_UNITARIO`  decimal(12,2) NOT NULL,
  `IMPORTE`          decimal(12,2) NOT NULL,
  `FECHA_CARGO`      datetime(6)   NOT NULL,
  PRIMARY KEY (`ID_CARGO`),
  CONSTRAINT `cargo_contrato_ID_CONTRATO_fk`      FOREIGN KEY (`ID_CONTRATO`)      REFERENCES `contrato_alquiler` (`ID_CONTRATO`),
  CONSTRAINT `cargo_contrato_ID_VEHICULO_fk`      FOREIGN KEY (`ID_VEHICULO`)      REFERENCES `vehiculo` (`ID_VEHICULO`),
  CONSTRAINT `cargo_contrato_ID_RECEPCION_fk`     FOREIGN KEY (`ID_RECEPCION`)     REFERENCES `recepcion` (`ID_RECEPCION`),
  CONSTRAINT `cargo_contrato_ID_MANTENIMIENTO_fk` FOREIGN KEY (`ID_MANTENIMIENTO`) REFERENCES `mantenimiento` (`ID_MANTENIMIENTO`),
  CONSTRAINT `cargo_contrato_ID_EMPLEADO_fk`      FOREIGN KEY (`ID_EMPLEADO`)      REFERENCES `empleados` (`ID_EMPLEADO`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

-- Recargos de devoluciones ya registradas: la demora (tarifa diaria x días + IVA)...
INSERT INTO `cargo_contrato`
  (`ID_CONTRATO`, `ID_VEHICULO`, `ID_RECEPCION`, `ID_EMPLEADO`, `TIPO_CARGO`, `CONCEPTO`, `CANTIDAD`, `PRECIO_UNITARIO`, `IMPORTE`, `FECHA_CARGO`)
SELECT r.`ID_CONTRATO`, r.`ID_VEHICULO`, r.`ID_RECEPCION`, r.`ID_EMPLEADO`, 'DEMORA',
       CONCAT('Recargo por ', r.`DIAS_DEMORA`, ' día(s) de demora'), r.`DIAS_DEMORA`,
       ROUND(d.`TARIFA_DIARIA` * 1.21, 2),
       LEAST(r.`IMPORTE_RECARGO`, ROUND(ROUND(d.`TARIFA_DIARIA` * r.`DIAS_DEMORA`, 2) * 1.21, 2)),
       r.`FECHA_RECEPCION`
  FROM `recepcion` r
  JOIN `detalle_contrato` d ON d.`ID_CONTRATO` = r.`ID_CONTRATO` AND d.`ID_VEHICULO` = r.`ID_VEHICULO`
 WHERE r.`DIAS_DEMORA` > 0 AND r.`IMPORTE_RECARGO` > 0;

-- ...y el resto como "Otros cargos de la devolución".
INSERT INTO `cargo_contrato`
  (`ID_CONTRATO`, `ID_VEHICULO`, `ID_RECEPCION`, `ID_EMPLEADO`, `TIPO_CARGO`, `CONCEPTO`, `CANTIDAD`, `PRECIO_UNITARIO`, `IMPORTE`, `FECHA_CARGO`)
SELECT r.`ID_CONTRATO`, r.`ID_VEHICULO`, r.`ID_RECEPCION`, r.`ID_EMPLEADO`, 'OTRO', 'Otros cargos de la devolución', 1,
       r.`IMPORTE_RECARGO` - COALESCE(c.`IMPORTE`, 0), r.`IMPORTE_RECARGO` - COALESCE(c.`IMPORTE`, 0), r.`FECHA_RECEPCION`
  FROM `recepcion` r
  LEFT JOIN `cargo_contrato` c ON c.`ID_RECEPCION` = r.`ID_RECEPCION` AND c.`TIPO_CARGO` = 'DEMORA'
 WHERE r.`IMPORTE_RECARGO` - COALESCE(c.`IMPORTE`, 0) > 0;

-- Pagos ya registrados: concepto genérico; mantenimientos con costo: "Pago por <trabajo>".
UPDATE `pago` p JOIN `contrato_alquiler` c ON c.`ID_CONTRATO` = p.`ID_CONTRATO`
   SET p.`CONCEPTO` = CONCAT('Alquiler ', c.`NUMERO_CONTRATO`)
 WHERE p.`CONCEPTO` IS NULL;
UPDATE `mantenimiento`
   SET `CONCEPTO_PAGO` = LEFT(CONCAT('Pago por ', COALESCE(`DESCRIPCION`, 'mantenimiento')), 255)
 WHERE `ESTADO` = 'FINALIZADO' AND `COSTO` > 0 AND `CONCEPTO_PAGO` IS NULL;

-- ---------------------------------------------------------------------
-- 5) CONFIGURACION: precio por litro que cobra la empresa (Notificaciones > Configuración)
-- ---------------------------------------------------------------------
INSERT IGNORE INTO `configuracion` (`CLAVE`, `VALOR`, `TIPO_VALOR`, `DESCRIPCION`, `FECHA_MODIFICACION`) VALUES
  ('combustible.precio_litro', '3500', 'DECIMAL',
   'Devolución - Precio por litro de combustible faltante que cobra la empresa (IVA incluido)', NOW(6));

-- Registra las migraciones para que Django no intente aplicarlas otra vez.
INSERT IGNORE INTO `django_migrations` (`app`, `name`, `applied`) VALUES
  ('miprimerapp', '0007_cargo_combustible_y_concepto_de_pagos', NOW(6)),
  ('notificaciones', '0003_precio_litro_combustible', NOW(6));

COMMIT;

-- ---------------------------------------------------------------------
-- 6) Consultas de ejemplo
-- ---------------------------------------------------------------------
-- Detalle de cargos de un contrato (lo que muestra el comprobante):
-- SELECT TIPO_CARGO, CONCEPTO, CANTIDAD, PRECIO_UNITARIO, IMPORTE
--   FROM cargo_contrato WHERE ID_CONTRATO = 1 ORDER BY FECHA_CARGO;
--
-- Total a pagar y saldo de un contrato:
-- SELECT c.NUMERO_CONTRATO, c.MONTO_TOTAL,
--        COALESCE((SELECT SUM(IMPORTE) FROM cargo_contrato WHERE ID_CONTRATO = c.ID_CONTRATO), 0) AS CARGOS,
--        COALESCE((SELECT SUM(IMPORTE) FROM pago WHERE ID_CONTRATO = c.ID_CONTRATO AND ESTADO = 'REGISTRADO'), 0) AS PAGADO
--   FROM contrato_alquiler c WHERE c.ID_CONTRATO = 1;
--
-- Combustible cobrado por mes:
-- SELECT DATE_FORMAT(FECHA_CARGO, '%Y-%m') AS MES, SUM(CANTIDAD) AS LITROS, SUM(IMPORTE) AS IMPORTE
--   FROM cargo_contrato WHERE TIPO_CARGO = 'COMBUSTIBLE' GROUP BY MES;
