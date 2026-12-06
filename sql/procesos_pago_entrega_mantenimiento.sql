-- =====================================================================
-- Procesos que completan el circuito del alquiler
--   Pagos, entrega y recepción de vehículos, mantenimiento con historial
--   y reportes.
-- Base: alquiler_autos_y_camionetas (MySQL / MariaDB)
--
-- Ejecutar DESPUÉS de hito4_log_auditoria.sql.
-- Este script deja la base igual que las migraciones de Django:
--   miprimerapp/migrations/0006_procesos_pago_entrega_recepcion_mantenimiento.py
--   usuarios/migrations/0005_permisos_procesos_operativos.py
-- Si usás `python manage.py migrate` NO hace falta ejecutarlo:
-- sirve como documentación o para actualizar la base a mano.
--
-- Circuito de un contrato (cada paso usa la salida del anterior):
--   contrato_alquiler (CONFIRMADO, vehículos ALQUILADO)
--     -> pago            (uno o varios; la entrega exige saldo en cero)
--     -> entrega         (una por vehículo; contrato EN_CURSO)
--     -> recepcion       (una por vehículo; recargo por demora u otros cargos;
--                         con todos recibidos el contrato pasa a FINALIZADO)
--     -> mantenimiento   (correctivo si el vehículo vuelve con fallas, o preventivo)
--     -> historial_mantenimiento (al finalizar el mantenimiento)
--   Los reportes leen todas estas tablas; no tienen tabla propia.
-- =====================================================================
USE alquiler_autos_y_camionetas;

START TRANSACTION;

-- ---------------------------------------------------------------------
-- 1) CONTRATO_ALQUILER: nuevo estado EN_CURSO
--    (CONFIRMADO / EN_CURSO / FINALIZADO / ANULADO). La columna ya es varchar(15).
-- ---------------------------------------------------------------------

-- ---------------------------------------------------------------------
-- 2) PAGO: pasa a colgar del contrato (la reserva quedó fuera del alcance)
-- ---------------------------------------------------------------------
ALTER TABLE `pago` ADD COLUMN `ID_CONTRATO` int(11) NULL AFTER `ID_PAGO`;

-- Los pagos que hubiera, ligados a una reserva, pasan al contrato de esa reserva.
UPDATE `pago` p
  JOIN `contrato_alquiler` c ON c.`ID_RESERVA` = p.`ID_RESERVA`
   SET p.`ID_CONTRATO` = c.`ID_CONTRATO`;

ALTER TABLE `pago`
  DROP FOREIGN KEY `pago_ID_RESERVA_7058ce72_fk_reserva_ID_RESERVA`,
  DROP COLUMN `ID_RESERVA`,
  MODIFY COLUMN `ID_CONTRATO` int(11) NOT NULL,
  MODIFY COLUMN `FECHA_PAGO` datetime(6) NOT NULL,
  ADD CONSTRAINT `pago_ID_CONTRATO_fk_contrato_alquiler_ID_CONTRATO`
      FOREIGN KEY (`ID_CONTRATO`) REFERENCES `contrato_alquiler` (`ID_CONTRATO`);
-- ESTADO: REGISTRADO / ANULADO. DATOS_TARJETA guarda solo los últimos 4 dígitos.

-- ---------------------------------------------------------------------
-- 3) ENTREGA: una por vehículo del contrato (antes 1 por contrato).
--    Se quita ID_CLIENTE: el cliente es el del contrato (dato repetido).
-- ---------------------------------------------------------------------
ALTER TABLE `entrega`
  DROP FOREIGN KEY `entrega_ID_CLIENTE_cf57d7af_fk_cliente_ID_CLIENTE`,
  DROP COLUMN `ID_CLIENTE`,
  ADD KEY `entrega_ID_CONTRATO_idx` (`ID_CONTRATO`),
  DROP INDEX `ID_CONTRATO`,
  ADD CONSTRAINT `uq_entrega_contrato_vehiculo` UNIQUE (`ID_CONTRATO`, `ID_VEHICULO`);
-- NIVEL_COMBUSTIBLE: LLENO / 3/4 / 1/2 / 1/4 / RESERVA

-- ---------------------------------------------------------------------
-- 4) RECEPCION: una por vehículo entregado, con recargo
-- ---------------------------------------------------------------------
ALTER TABLE `recepcion`
  ADD COLUMN `DIAS_DEMORA`     int unsigned  NOT NULL DEFAULT 0 AFTER `INFORME_DEVOLUCION`,
  ADD COLUMN `IMPORTE_RECARGO` decimal(12,2) NOT NULL DEFAULT 0 AFTER `DIAS_DEMORA`,
  ADD KEY `recepcion_ID_CONTRATO_idx` (`ID_CONTRATO`),
  DROP INDEX `ID_CONTRATO`,
  ADD CONSTRAINT `uq_recepcion_contrato_vehiculo` UNIQUE (`ID_CONTRATO`, `ID_VEHICULO`);

-- ---------------------------------------------------------------------
-- 5) MANTENIMIENTO: origen (recepción), costo y fecha de finalización
-- ---------------------------------------------------------------------
ALTER TABLE `mantenimiento`
  ADD COLUMN `ID_RECEPCION`       int(11)       NULL,
  ADD COLUMN `COSTO`              decimal(12,2) NOT NULL DEFAULT 0,
  ADD COLUMN `FECHA_FINALIZACION` datetime(6)   NULL,         -- ESTADO: PENDIENTE / FINALIZADO
  ADD CONSTRAINT `mantenimiento_ID_RECEPCION_fk_recepcion_ID_RECEPCION`
      FOREIGN KEY (`ID_RECEPCION`) REFERENCES `recepcion` (`ID_RECEPCION`);
-- HISTORIAL_MANTENIMIENTO no cambia: se da de alta un registro al finalizar cada mantenimiento.

-- ---------------------------------------------------------------------
-- 6) Permisos nuevos y su asignación a los perfiles
-- ---------------------------------------------------------------------
INSERT INTO `permiso` (`NOMBRE_PERMISO`, `DESCRIPCION`) VALUES
  ('pagos.registrar',         'Registrar pagos de un alquiler'),
  ('pagos.anular',            'Anular un pago'),
  ('alquileres.entregar',     'Registrar la entrega de vehículos al cliente'),
  ('mantenimiento.gestionar', 'Registrar y finalizar mantenimientos; ver el historial'),
  ('reportes.consultar',      'Consultar los reportes de gestión')
ON DUPLICATE KEY UPDATE `DESCRIPCION` = VALUES(`DESCRIPCION`);

-- "Finalizar" pasa a ser la recepción: el contrato se finaliza al recibir todos los vehículos.
UPDATE `permiso` SET `DESCRIPCION` = 'Registrar la recepción (devolución) de vehículos'
 WHERE `NOMBRE_PERMISO` = 'alquileres.finalizar';

-- Administrador: todos los permisos nuevos.
INSERT IGNORE INTO `perfil_permiso` (`ID_PERFIL`, `ID_PERMISO`)
SELECT pf.`ID_PERFIL`, pm.`ID_PERMISO`
  FROM `perfil` pf
  JOIN `permiso` pm ON pm.`NOMBRE_PERMISO` IN
       ('pagos.registrar', 'pagos.anular', 'alquileres.entregar', 'mantenimiento.gestionar', 'reportes.consultar')
 WHERE pf.`NOMBRE_PERFIL` = 'Administrador';

-- Empleado: cobra y entrega (recibir ya lo tenía con alquileres.finalizar).
INSERT IGNORE INTO `perfil_permiso` (`ID_PERFIL`, `ID_PERMISO`)
SELECT pf.`ID_PERFIL`, pm.`ID_PERMISO`
  FROM `perfil` pf
  JOIN `permiso` pm ON pm.`NOMBRE_PERMISO` IN ('pagos.registrar', 'alquileres.entregar')
 WHERE pf.`NOMBRE_PERFIL` = 'Empleado';

UPDATE `perfil`
   SET `DESCRIPCION` = 'Consulta empleados; registra alquileres, cobra, entrega y recibe vehículos (no puede anular)'
 WHERE `NOMBRE_PERFIL` = 'Empleado';

-- Registra las migraciones para que Django no intente aplicarlas otra vez.
INSERT IGNORE INTO `django_migrations` (`app`, `name`, `applied`) VALUES
  ('miprimerapp', '0006_procesos_pago_entrega_recepcion_mantenimiento', NOW(6)),
  ('usuarios',    '0005_permisos_procesos_operativos',                  NOW(6));

COMMIT;
