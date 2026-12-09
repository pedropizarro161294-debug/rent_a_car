-- =====================================================================
-- Parcial N.º 2 - Módulo de notificaciones y alertas (M3) y permisos de
-- los reportes consolidados (M2)
-- Base: alquiler_autos_y_camionetas (MySQL / MariaDB)
--
-- Ejecutar DESPUÉS de procesos_pago_entrega_mantenimiento.sql.
-- Deja la base igual que las migraciones de Django:
--   notificaciones/migrations/0001_initial.py
--   notificaciones/migrations/0002_parametros_reglas.py
--   usuarios/migrations/0006_permisos_parcial2.py
-- Si usás `python manage.py migrate` NO hace falta ejecutarlo.
--
-- notificacion: cada alerta que dispara una regla, dirigida a un perfil.
--   La clave única (TIPO, REFERENCIA, DESTINO_PERFIL) impide que la misma
--   situación (p. ej. el contrato 12 vencido) se notifique dos veces.
-- configuracion: umbrales y parámetros de las reglas (no se hard-codean).
-- =====================================================================
USE alquiler_autos_y_camionetas;

START TRANSACTION;

-- ---------------------------------------------------------------------
-- 1) Tabla CONFIGURACION
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS `configuracion` (
  `ID_CONFIGURACION`   int(11)      NOT NULL AUTO_INCREMENT,
  `CLAVE`              varchar(60)  NOT NULL,
  `VALOR`              varchar(255) NOT NULL DEFAULT '',
  `TIPO_VALOR`         varchar(10)  NOT NULL,  -- ENTERO / DECIMAL / TEXTO / SI_NO
  `DESCRIPCION`        varchar(255) NOT NULL,
  `FECHA_MODIFICACION` datetime(6)  NOT NULL,
  PRIMARY KEY (`ID_CONFIGURACION`),
  UNIQUE KEY `configuracion_CLAVE_uniq` (`CLAVE`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

-- ---------------------------------------------------------------------
-- 2) Tabla NOTIFICACION
-- ---------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS `notificacion` (
  `ID_NOTIFICACION`     int(11)      NOT NULL AUTO_INCREMENT,
  `FECHA`               datetime(6)  NOT NULL,
  `TIPO`                varchar(30)  NOT NULL,  -- ALQUILER_VENCIDO / SALDO_PENDIENTE / MANTENIMIENTO_DEMORADO / PAGO_INUSUAL
  `MENSAJE`             varchar(255) NOT NULL,
  `DESTINO_PERFIL`      int(11)      NOT NULL,
  `LEIDA`               tinyint(1)   NOT NULL DEFAULT 0,
  `FECHA_LECTURA`       datetime(6)  NULL,
  `ID_EMPLEADO_LECTURA` int(11)      NULL,
  `REFERENCIA`          varchar(60)  NOT NULL,  -- origen: contrato:12, pago:40, mantenimiento:7
  `ENLACE`              varchar(200) NULL,
  `ENVIADA_CORREO`      tinyint(1)   NOT NULL DEFAULT 0,
  PRIMARY KEY (`ID_NOTIFICACION`),
  UNIQUE KEY `uq_notificacion_evento_perfil` (`TIPO`, `REFERENCIA`, `DESTINO_PERFIL`),
  KEY `notificacion_DESTINO_PERFIL_fk_perfil` (`DESTINO_PERFIL`),
  KEY `notificacion_ID_EMPLEADO_LECTURA_fk_empleados` (`ID_EMPLEADO_LECTURA`),
  CONSTRAINT `notificacion_DESTINO_PERFIL_fk_perfil`
      FOREIGN KEY (`DESTINO_PERFIL`) REFERENCES `perfil` (`ID_PERFIL`) ON DELETE CASCADE,
  CONSTRAINT `notificacion_ID_EMPLEADO_LECTURA_fk_empleados`
      FOREIGN KEY (`ID_EMPLEADO_LECTURA`) REFERENCES `empleados` (`ID_EMPLEADO`) ON DELETE SET NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

-- ---------------------------------------------------------------------
-- 3) Parámetros iniciales de las reglas
-- ---------------------------------------------------------------------
INSERT IGNORE INTO `configuracion` (`CLAVE`, `VALOR`, `TIPO_VALOR`, `DESCRIPCION`, `FECHA_MODIFICACION`) VALUES
  ('alquiler_vencido.activa', 'SI', 'SI_NO', 'Regla 1 - Alquiler vencido sin devolver: activa', NOW(6)),
  ('alquiler_vencido.dias_tolerancia', '0', 'ENTERO', 'Regla 1 - Días de tolerancia después de la fecha de devolución', NOW(6)),
  ('alquiler_vencido.perfiles', 'Administrador,Empleado', 'TEXTO', 'Regla 1 - Perfiles que reciben la alerta (separados por coma)', NOW(6)),
  ('alquiler_vencido.enviar_correo', 'SI', 'SI_NO', 'Regla 1 - Enviar también un correo electrónico', NOW(6)),
  ('saldo_pendiente.activa', 'SI', 'SI_NO', 'Regla 2 - Saldo pendiente próximo al retiro: activa', NOW(6)),
  ('saldo_pendiente.dias_antes_retiro', '2', 'ENTERO', 'Regla 2 - Avisar cuando faltan estos días o menos para el retiro', NOW(6)),
  ('saldo_pendiente.monto_minimo', '0', 'DECIMAL', 'Regla 2 - Avisar solo si el saldo supera este importe', NOW(6)),
  ('saldo_pendiente.perfiles', 'Empleado,Administrador', 'TEXTO', 'Regla 2 - Perfiles que reciben la alerta (separados por coma)', NOW(6)),
  ('saldo_pendiente.enviar_correo', 'NO', 'SI_NO', 'Regla 2 - Enviar también un correo electrónico', NOW(6)),
  ('mantenimiento_demorado.activa', 'SI', 'SI_NO', 'Regla 3 - Vehículo demorado en mantenimiento: activa', NOW(6)),
  ('mantenimiento_demorado.dias', '5', 'ENTERO', 'Regla 3 - Días máximos de un vehículo en mantenimiento', NOW(6)),
  ('mantenimiento_demorado.perfiles', 'Administrador', 'TEXTO', 'Regla 3 - Perfiles que reciben la alerta (separados por coma)', NOW(6)),
  ('mantenimiento_demorado.enviar_correo', 'NO', 'SI_NO', 'Regla 3 - Enviar también un correo electrónico', NOW(6)),
  ('pago_inusual.activa', 'SI', 'SI_NO', 'Regla 4 - Pago de monto inusual (tiempo real): activa', NOW(6)),
  ('pago_inusual.desvios', '3', 'DECIMAL', 'Regla 4 - Cantidad de desvíos estándar sobre la media (k)', NOW(6)),
  ('pago_inusual.minimo_pagos', '10', 'ENTERO', 'Regla 4 - Pagos previos necesarios para calcular media y desvío', NOW(6)),
  ('pago_inusual.perfiles', 'Administrador', 'TEXTO', 'Regla 4 - Perfiles que reciben la alerta (separados por coma)', NOW(6)),
  ('pago_inusual.enviar_correo', 'SI', 'SI_NO', 'Regla 4 - Enviar también un correo electrónico', NOW(6)),
  ('correo.destinatarios', '', 'TEXTO', 'Correos que reciben las alertas (separados por coma). Vacío = correo de los empleados del perfil', NOW(6)),
  ('analitica.objetivo_facturacion_mensual', '24000000', 'DECIMAL', 'Analítica (M1) - Objetivo de facturación mensual en pesos', NOW(6));

-- ---------------------------------------------------------------------
-- 4) Permisos: reportes consolidados (Administrador y Empleado);
--    rentabilidad (sensible) y configuración de alertas solo Administrador
-- ---------------------------------------------------------------------
INSERT INTO `permiso` (`NOMBRE_PERMISO`, `DESCRIPCION`) VALUES
  ('reportes.consolidados', 'Ver los reportes consolidados de clientes y deudores'),
  ('reportes.rentabilidad', 'Ver el reporte de rentabilidad por vehículo (costos y márgenes)'),
  ('notificaciones.configurar', 'Configurar los umbrales de las alertas y evaluarlas a demanda')
ON DUPLICATE KEY UPDATE `DESCRIPCION` = VALUES(`DESCRIPCION`);

INSERT IGNORE INTO `perfil_permiso` (`ID_PERFIL`, `ID_PERMISO`)
SELECT pf.`ID_PERFIL`, pm.`ID_PERMISO`
  FROM `perfil` pf
  JOIN `permiso` pm ON pm.`NOMBRE_PERMISO` IN ('reportes.consolidados', 'reportes.rentabilidad', 'notificaciones.configurar')
 WHERE pf.`NOMBRE_PERFIL` = 'Administrador';

INSERT IGNORE INTO `perfil_permiso` (`ID_PERFIL`, `ID_PERMISO`)
SELECT pf.`ID_PERFIL`, pm.`ID_PERMISO`
  FROM `perfil` pf
  JOIN `permiso` pm ON pm.`NOMBRE_PERMISO` = 'reportes.consolidados'
 WHERE pf.`NOMBRE_PERFIL` = 'Empleado';

-- Registra las migraciones para que Django no intente crear las tablas otra vez.
INSERT IGNORE INTO `django_migrations` (`app`, `name`, `applied`) VALUES
  ('notificaciones', '0001_initial', NOW(6)),
  ('notificaciones', '0002_parametros_reglas', NOW(6)),
  ('usuarios', '0006_permisos_parcial2', NOW(6));

COMMIT;

-- ---------------------------------------------------------------------
-- 5) Consultas de ejemplo
-- ---------------------------------------------------------------------
-- Badge: notificaciones sin leer del perfil del usuario logueado
-- SELECT COUNT(*) FROM notificacion WHERE DESTINO_PERFIL = 1 AND LEIDA = 0;
--
-- Regla 1 (alquiler vencido): contratos en curso cuya devolución ya pasó
-- SELECT c.NUMERO_CONTRATO, c.FECHA_FIN, DATEDIFF(CURDATE(), c.FECHA_FIN) AS DIAS_DEMORA
--   FROM contrato_alquiler c
--  WHERE c.ESTADO = 'EN_CURSO'
--    AND c.FECHA_FIN < CURDATE() - INTERVAL (SELECT VALOR FROM configuracion WHERE CLAVE = 'alquiler_vencido.dias_tolerancia') DAY;
