# Equipment Loan (`equipment_loan`) - Odoo 19 Community

Módulo para **Odoo 19.0 Community** que centraliza el préstamo de equipos internos (laptops, herramientas y accesorios) a empleados, reemplazando hojas de cálculo manuales por un flujo con control de disponibilidad, bloqueo de asignaciones simultáneas y detección de atrasos en tiempo real.

## Funcionalidades principales

- **Inventario identificable (`equipment.item`):** registro por código interno único (normalizado a mayúsculas), número de serie opcional (único cuando se informa), tipo de equipo, marca/modelo, estado de mantenimiento e historial completo de préstamos.
- **Ciclo de préstamo controlado (`equipment.loan`):** secuencia automática (`PREST/AAAA/0001`) y transiciones claras mediante botones: `Borrador` -> `Reservado` -> `Prestado` -> `Devuelto` (más `Cancelado`).
- **Prevención de conflictos:** un equipo no puede reservarse ni entregarse a dos personas al mismo tiempo, ni prestarse si está archivado o en mantenimiento. Validado tanto en el ORM (con mensaje detallado indicando qué préstamo y empleado lo tiene) como en PostgreSQL mediante un índice único parcial (`models.UniqueIndex`).
- **Detección de atrasos sin cron:** cálculo dinámico de `is_overdue` y `overdue_days` con método `_search_is_overdue`, resaltado en rojo en listas, alerta en el formulario, filtro rápido **Vencidos (Con Atraso)** y acceso directo en el menú **Préstamos Vencidos**.
- **Dos niveles de permisos (arquitectura `res.groups.privilege` de Odoo 19):**
  - **Usuario: Consulta y solicitud:** consulta el catálogo de equipos y todos los préstamos, y puede crear o cancelar sus propias solicitudes en `Borrador`.
  - **Responsable: Gestión completa:** administra el catálogo de equipos y ejecuta reservas, entregas, devoluciones y cancelaciones.

---

## Cómo instalar el módulo

### Requisitos previos

- **Odoo 19.0 Community** funcionando con Python 3.10 - 3.13 (probado con Python `3.12.3`).
- **PostgreSQL 13+** (probado con PostgreSQL `16.16`) con un usuario propio con permiso `CREATEDB`.
- Módulos estándar de Odoo Community: `base`, `mail`, `hr`.

### Pasos de instalación

1. Clona este repositorio dentro de tu carpeta de módulos personalizados, por ejemplo en `~/odoo-dev/custom/equipment-loan-repo`:

   ```bash
   cd ~/odoo-dev/custom
   git clone https://github.com/hendersonrive/odoo-equipment-loan.git equipment-loan-repo
   ```

2. Agrega la ruta del repositorio a `addons_path` en tu archivo `odoo.conf` (mantenlo siempre fuera del repositorio):

   ```ini
   [options]
   addons_path = /home/<TU_USUARIO>/odoo-dev/odoo/addons,/home/<TU_USUARIO>/odoo-dev/custom/equipment-loan-repo
   db_host = localhost
   db_port = 5432
   db_user = odoo_dev
   db_password = <TU_CONTRASENA>
   db_name = odoo19_dev
   http_interface = 127.0.0.1
   http_port = 8069
   ```

3. Instala el módulo desde terminal en una base de datos limpia:

   ```bash
   ~/odoo-dev/venv/bin/python ~/odoo-dev/odoo/odoo-bin -c ~/odoo-dev/odoo.conf -d prueba_limpia -i equipment_loan --stop-after-init
   ```

   También puedes iniciar el servidor normalmente (`odoo-bin -c odoo.conf`), abrir `http://localhost:8069`, activar el **Modo Desarrollador**, ir a **Aplicaciones -> Actualizar lista de aplicaciones**, buscar `equipment_loan` (*Préstamo de Equipos*) y pulsar **Activar**.

4. *(Opcional)* Ejecuta la batería de pruebas automatizadas del módulo:

   ```bash
   ~/odoo-dev/venv/bin/python ~/odoo-dev/odoo/odoo-bin -c ~/odoo-dev/odoo.conf -d test_equipment_loan -i equipment_loan --test-enable --test-tags /equipment_loan --stop-after-init
   ```

---

## Notas de la Etapa 1: Despliegue local de Odoo 19

El entorno se desplegó sobre **Windows con WSL2 ejecutando Ubuntu 24.04.5 LTS**, almacenando todo el proyecto dentro del sistema de archivos nativo de Linux (`~/odoo-dev`) en lugar de `/mnt/c` para evitar penalizaciones de lectura/escritura.

### Pasos ejecutados

1. **PostgreSQL local y usuario dedicado:**
   - Instalación de `postgresql` (`16.16`) y herramientas de compilación mediante `apt`.
   - Arranque del servicio (`service postgresql start` y verificación con `pg_isready`).
   - Creación del rol `odoo_dev` con `LOGIN` y `CREATEDB`, comprobando la conexión TCP con `psql -h localhost -U odoo_dev -d postgres -c "SELECT version();"`.
2. **Código fuente de Odoo 19 Community:**
   - Clona superficial de la rama oficial en `~/odoo-dev/odoo` con `git clone --depth 1 --branch 19.0 https://github.com/odoo/odoo.git` (`version_info = (19, 0, 0, FINAL)`).
3. **Aislamiento de dependencias Python (`venv`):**
   - Creación de entorno virtual en `~/odoo-dev/venv` sobre Python `3.12.3`.
   - Actualización de `pip` y `wheel`, seguida de `pip install -r ~/odoo-dev/odoo/requirements.txt`.
4. **Configuración e inicialización:**
   - Creación de `~/odoo-dev/odoo.conf` fuera del repositorio con permisos restringidos (`chmod 600`).
   - Inicialización de `odoo19_dev` con `-i base --stop-after-init` y posterior validación del módulo en bases nuevas independientes.

### Problemas encontrados y cómo los resolví

1. **Compilación de extensiones en C dentro del entorno virtual Python 3.12:**
   - *Problema:* Al aislar las dependencias en un `venv` en lugar de instalar paquetes globales del sistema, librerías como `psycopg2` y `python-ldap` necesitan compilar código nativo contra las cabeceras de PostgreSQL y OpenLDAP.
   - *Solución:* Instalar previamente `python3-venv`, `python3-dev`, `build-essential`, `libpq-dev`, `libldap2-dev` y `libsasl2-dev` por `apt`; con esas cabeceras presentes todas las ruedas compilaron limpiamente.
2. **Advertencia `invalid addons directory ..., skipped` en el primer arranque de `base`:**
   - *Problema:* Al inicializar la base con `-i base`, la carpeta del repositorio personalizado ya figuraba en `addons_path`, pero aún solo contenía `.gitignore` y el `README.md` inicial. Odoo 19 registró `WARNING odoo.tools.config: option addons_path, invalid addons directory '...', skipped` porque descarta rutas que no contengan al menos un subdirectorio con `__manifest__.py`.
   - *Solución:* Una vez creado `equipment_loan/__manifest__.py` dentro del repositorio, Odoo incorporó la ruta a `_NamespacePath` sin volver a emitir la advertencia.
3. **Configuración independiente de Git entre Windows y WSL2:**
   - *Problema:* Aunque Git tenía configurados `user.name` y `user.email` en Windows, el entorno Ubuntu de WSL2 no hereda automáticamente esa identidad global.
   - *Solución:* Configurar `user.name`, `user.email` e `init.defaultBranch = main` dentro de Ubuntu antes de realizar el commit inicial para conservar la autoría correcta en el historial.
