-- =====================================================================
-- Hito 4 - Log de auditoría (log_auditoria)
-- Base: alquiler_autos_y_camionetas (MySQL / MariaDB)
--
-- Ejecutar DESPUÉS de hito3_proceso_alquiler.sql.
-- Este script deja la base igual que las migraciones de Django:
--   auditoria/migrations/0001_initial.py
--   auditoria/migrations/0002_permiso_auditoria.py
-- Si usás `python manage.py migrate` NO hace falta ejecutarlo:
-- sirve como documentación o para actualizar la base a mano.
--
-- Cada modificación, baja, reactivación, finalización o anulación de
-- cualquier entidad (contrato_alquiler, vehiculo, categoria_vehiculo,
-- cliente, empleados) da de alta un registro con:
--   * VALORES_ANTERIORES y VALORES_ACTUALES (JSON, solo los campos que cambiaron)
--   * FECHA_HORA de la operación
--   * ID_EMPLEADO: usuario logueado que la realizó
-- Las claves nunca se guardan: si cambian se anota "(modificada)".
-- El log no se modifica ni se borra desde el sistema.
-- =====================================================================
USE alquiler_autos_y_camionetas;

START TRANSACTION;

-- ---------------------------------------------------------------------
-- 1) Tabla LOG_AUDITORIA
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS `log_auditoria` (
  `ID_LOG`             int(11)      NOT NULL AUTO_INCREMENT,
  `FECHA_HORA`         datetime(6)  NOT NULL,
  `ID_EMPLEADO`        int(11)      NULL,
  `TABLA`              varchar(50)  NOT NULL,
  `ID_REGISTRO`        varchar(20)  NOT NULL,
  `ACCION`             varchar(15)  NOT NULL,  -- MODIFICACION / ANULACION / FINALIZACION / BAJA / REACTIVACION
  `DESCRIPCION`        varchar(255) NULL,
  `VALORES_ANTERIORES` longtext     NOT NULL,
  `VALORES_ACTUALES`   longtext     NOT NULL,
  PRIMARY KEY (`ID_LOG`),
  KEY `log_auditoria_FECHA_HORA_idx` (`FECHA_HORA`),
  KEY `log_auditoria_TABLA_idx` (`TABLA`),
  KEY `log_auditoria_ID_EMPLEADO_fk_empleados` (`ID_EMPLEADO`),
  CONSTRAINT `log_auditoria_ID_EMPLEADO_fk_empleados`
      FOREIGN KEY (`ID_EMPLEADO`) REFERENCES `empleados` (`ID_EMPLEADO`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

-- ---------------------------------------------------------------------
-- 2) Permiso para consultar la auditoría: solo el perfil Administrador
-- ---------------------------------------------------------------------
INSERT INTO `permiso` (`NOMBRE_PERMISO`, `DESCRIPCION`)
VALUES ('auditoria.consultar', 'Consultar el log de auditoría')
ON DUPLICATE KEY UPDATE `DESCRIPCION` = VALUES(`DESCRIPCION`);

INSERT IGNORE INTO `perfil_permiso` (`ID_PERFIL`, `ID_PERMISO`)
SELECT pf.`ID_PERFIL`, pm.`ID_PERMISO`
  FROM `perfil` pf
  JOIN `permiso` pm ON pm.`NOMBRE_PERMISO` = 'auditoria.consultar'
 WHERE pf.`NOMBRE_PERFIL` = 'Administrador';

-- Registra las migraciones para que Django no intente crear la tabla otra vez.
INSERT IGNORE INTO `django_migrations` (`app`, `name`, `applied`) VALUES
  ('auditoria', '0001_initial', NOW(6)),
  ('auditoria', '0002_permiso_auditoria', NOW(6));

COMMIT;

-- ---------------------------------------------------------------------
-- 3) Consulta de ejemplo: últimos cambios con el usuario que los hizo
-- ---------------------------------------------------------------------
-- SELECT l.FECHA_HORA, e.NOMBRE_USUARIO, l.TABLA, l.ID_REGISTRO, l.ACCION,
--        l.VALORES_ANTERIORES, l.VALORES_ACTUALES
--   FROM log_auditoria l LEFT JOIN empleados e ON e.ID_EMPLEADO = l.ID_EMPLEADO
--  ORDER BY l.FECHA_HORA DESC LIMIT 50;
