# Decisiones de Diseño - Módulo `equipment_loan`

## 1. ¿Qué dudas te dejó el pedido y qué supusiste en cada una?

El caso describe tres dolores claros (*no saber quién tiene qué*, *prometer el mismo equipo a dos personas* y *no enterarse de las devoluciones fuera de fecha*), pero deja abiertas varias definiciones operativas. Para avanzar sin sobredimensionar el módulo tomé cinco supuestos explícitos:

- **¿Todos los empleados que reciben un equipo tienen usuario de Odoo?** Supuse que **no**. En una empresa que presta tanto laptops como herramientas, es habitual que personal técnico o de planta reciba un taladro sin tener licencia ni acceso al ERP. Por eso vinculé el prestatario a `hr.employee` (módulo `hr`) en lugar de `res.users`, utilizando el widget `many2one_avatar_employee` para que usuarios sin permisos de Recursos Humanos consulten los datos públicos (`hr.employee.public`) sin exponer fichas privadas.
- **¿Qué implica "prometer" un equipo antes de entregarlo?** Si el flujo solo contemplara `Borrador` y `Prestado`, las promesas seguirían viviendo de palabra o fuera del sistema hasta la entrega física. Incorporé el estado intermedio `Reservado` y apliqué la misma restricción de exclusividad tanto a préstamos `Reservados` como `Prestados`.
- **¿Cómo se identifica una herramienta sin número de serie del fabricante?** Mientras que toda laptop trae número de serie único, muchas herramientas manuales solo se distinguen mediante una etiqueta interna de inventario. Definí un `code` interno obligatorio y único (`LAP-001`, `HER-015`), dejando `serial_number` como dato opcional pero único cuando se registra.
- **¿Qué debe poder hacer cada nivel de acceso?** Definí dos roles bajo la jerarquía de privilegios de Odoo 19: un **Usuario** que consulta todo el inventario y los préstamos (para saber qué está libre y quién tiene cada activo) y puede cargar o cancelar sus propias solicitudes en `Borrador`, y un **Responsable** que administra el catálogo de equipos y ejecuta reservas, entregas, devoluciones y cancelaciones.
- **¿Un préstamo agrupa varios equipos o uno solo?** Supuse **un equipo por préstamo** (`Many2one` directo a `equipment.item`). Cuando alguien retira una laptop por seis meses y una herramienta por dos días, tienen fechas de devolución distintas; manejar cabeceras con múltiples líneas obligaría a resolver devoluciones parciales sin aportar claridad al problema principal.

---

## 2. ¿Cuál fue la decisión más difícil? ¿Qué alternativa descartaste y por qué?

La decisión más delicada fue elegir entre **bloquear un equipo mientras tenga cualquier préstamo `Reservado` o `Prestado` activo** frente a construir un **calendario de reservas futuras por rangos de fechas** (`[loan_date, expected_return_date]`).

Descarté el calendario de reservas encadenadas por una razón operativa directa: si Ana tiene una laptop hasta el viernes y el sistema permite confirmarle una reserva a Carlos sobre esa misma laptop para el lunes, basta con que Ana se atrase un día para que el lunes a primera hora exista un compromiso incumplible. Con activos físicos internos que dependen de que otra persona los devuelva primero, reservar a futuro un equipo que todavía no regresó traslada el conflicto del Excel a la operación diaria. Permitir múltiples solicitudes en `Borrador` (sin compromiso) pero exigir que solo exista un registro en `Reservado` o `Prestado` por equipo mantiene la regla predecible, fácil de explicar al usuario y garantizable de forma atómica en PostgreSQL mediante `models.UniqueIndex("(equipment_id) WHERE state IN ('reserved', 'ongoing')")`.

Una segunda alternativa que descarté fue almacenar `is_overdue` en base de datos (`store=True`) actualizado por un `ir.cron` diario. Un booleano almacenado queda desactualizado apenas pasa la medianoche o si el cron se retrasa; en cambio, calcular `is_overdue` al vuelo e implementar `_search_is_overdue` traduce el filtro **Vencidos** directamente a SQL (`state = 'ongoing' AND expected_return_date < hoy`), dando resultados exactos en todo momento sin procesos programados.

---

## 3. ¿Qué casos poco habituales contemplaste y cuáles dejaste fuera?

**Casos contemplados en el código:**
- **Códigos con espacios o distinta capitalización:** `"  lap-100 "` se normaliza a `"LAP-100"` al guardar, y el índice único evalúa `(LOWER(code))` para impedir duplicados como `lap-100` y `LAP-100`.
- **Herramientas sin número de serie:** el índice único parcial sobre `serial_number` filtra valores nulos o vacíos (`WHERE serial_number IS NOT NULL AND serial_number != ''`), permitiendo varias herramientas sin serie pero bloqueando dos equipos con la misma serie.
- **Equipos averiados o dados de baja:** no se puede reservar ni entregar un equipo archivado o marcado `in_maintenance`. En sentido inverso, tampoco se permite archivar, enviar a mantenimiento ni borrar un equipo mientras tiene un préstamo `Reservado` o `Prestado`.
- **Intento de cancelar o borrar un préstamo ya entregado:** un registro en estado `Prestado` bloquea tanto `action_cancel()` como `unlink()`, obligando a registrar su devolución para no perder trazabilidad física ni histórica.
- **Retiro anticipado de un equipo reservado:** si un préstamo se reservó con fecha de entrega futura y el empleado lo retira hoy, `action_deliver()` actualiza `loan_date` a hoy para evitar inconsistencias si se devuelve ese mismo día (`return_date >= loan_date`).
- **Llamadas RPC directas de usuarios sin rol de Responsable:** además de ocultar botones en XML con `groups`, los métodos `create`, `write` y `action_*` validan permisos en el backend para impedir que un usuario básico fuerce `state='ongoing'` fuera de la interfaz.

**Casos dejados fuera deliberadamente:**
- **Reservas futuras solapables por calendario** y **préstamos multi-equipo con devolución parcial**, por los motivos explicados arriba.
- **Alertas automáticas por correo electrónico:** requieren tener servidor de correo saliente configurado y acordar con el cliente a quién notificar y con qué frecuencia; el *chatter* y las actividades nativas de `mail` cubren el seguimiento inicial.
- **Consumibles por cantidad** (como precintos o adaptadores genéricos sin etiqueta propia), que pertenecen a gestión de stock y no a préstamos unitarios retornables.

---

## 4. ¿Cómo comprobaste que el módulo funciona?

Combiné tres niveles de verificación:

1. **Instalación limpia desde terminal:** creé una base nueva (`prueba_limpia_v2`) ejecutando `odoo-bin -c odoo.conf -d prueba_limpia_v2 -i equipment_loan --stop-after-init` y revisé el log completo confirmando **0 errores y 0 advertencias (`WARNING`)**.
2. **Pruebas automatizadas (`equipment_loan/tests/test_equipment_loan.py`):** escribí 6 tests de integración sobre `TransactionCase` (sin mocks) corridos con `--test-enable --test-tags /equipment_loan`:
   - Normalización de códigos e índices únicos de código y serie en PostgreSQL.
   - Flujo completo `Borrador -> Reservado -> Prestado -> Devuelto` comprobando el cambio automático de `status` y `current_employee_id` en el equipo.
   - Intento de reservar y entregar un mismo equipo a dos empleados distintos (verificando tanto el `ValidationError` del ORM como el rechazo por `IntegrityError` ante un `UPDATE` directo en SQL), seguido de la entrega válida una vez devuelto el primero.
   - Cálculo de `is_overdue`, `overdue_days`, filtro `[('is_overdue', '=', True)]` y marca histórica `returned_late`.
   - Fechas inválidas, bloqueo por mantenimiento y prohibición de cancelar o eliminar préstamos entregados.
   - Permisos con dos usuarios reales **no administradores** (`basic_loan_user` y `manager_loan_user`, ambos sin permisos de RR. HH.).
3. **Prueba funcional en navegador (`http://localhost:8069`):** validé la experiencia desde la interfaz web iniciando sesión con administrador, con un usuario Responsable y con un usuario básico, comprobando creación de borradores, bloqueo visual y de servidor al intentar prestar dos veces el mismo equipo, y resaltado en rojo de préstamos vencidos.

---

## 5. Si este módulo fuera a producción con Odoo.sh, ¿qué camino seguiría desde tu rama? ¿Qué revisarías antes de publicarlo?

En **Odoo.sh** el código pasaría por tres etapas:
1. **Development:** al subir la rama `feat/equipment-loan` y abrir el Pull Request, Odoo.sh crea una instancia aislada desde cero e instala el módulo ejecutando la suite de tests (`post_install`).
2. **Staging:** aprobado el código, la rama se fusiona a *Staging*, donde Odoo.sh levanta una copia reciente de la base de datos real de producción con correos salientes neutralizados. Ahí se prueba la instalación/actualización sobre los empleados reales (`hr.employee`), los perfiles de usuario existentes y la carga inicial de datos.
3. **Production:** validado *Staging* con el usuario referente y verificado el respaldo automático previo en Odoo.sh, se fusiona hacia la rama de *Production* en una ventana acordada.

**Qué revisaría antes de publicar:**
- Que tanto la instalación limpia (`-i`) como la actualización (`-u`) terminen sin errores ni *warnings* en el log de Odoo.sh, con los 6 tests en verde.
- Permisos (`ir.model.access.csv` e `ir.rule`) probados con usuarios reales de la empresa, verificando especialmente si operan en esquema **multiempresa** (en cuyo caso habría que añadir `company_id` y reglas por compañía antes de salir a vivo).
- Ausencia total de archivos de configuración, credenciales o datos de prueba sensibles en el repositorio, y revisión del orden de carga de `data` en `__manifest__.py`.
- Plan de corte desde el Excel actual: limpiar códigos duplicados en la planilla antes de importar el catálogo y cargar los préstamos que ya están en curso para que el bloqueo de disponibilidad refleje la calle desde el primer minuto.

---

## 6. ¿Usaste IA? ¿Para qué, y qué tuviste que corregir de lo que te dio?

Sí. Usé IA como apoyo para explorar alternativas de modelado, generar borradores iniciales de vistas y pruebas, y repasar casos de borde. Todo el código fue contrastado contra el código fuente local clonado de la rama `19.0` y ejecutado contra PostgreSQL.

Tuve que corregir tres puntos concretos donde las sugerencias iniciales arrastraban patrones de versiones anteriores o chocaban con el comportamiento interno del ORM de Odoo 19:

1. **Modelo de seguridad de Odoo 19 (`res.groups.privilege` y `group_ids`):** los ejemplos habituales asignan `category_id` directamente en `res.groups` y usan `groups_id` al crear usuarios en tests (esquema de Odoo <= 18). Revisando `addons/hr/security/hr_security.xml` y `odoo/addons/base/models/res_users.py` en la rama `19.0`, adapté la seguridad al nuevo modelo intermedio `res.groups.privilege` (`privilege_id`) y al campo `group_ids`.
2. **Sintaxis de vistas y restricciones SQL en Odoo 19:** ajusté etiquetas y atributos antiguos para evitar errores de esquema o *warnings* en el log: `<list>` en lugar de `<tree>`, `<chatter/>` en lugar de `<div class="oe_chatter">`, `column_invisible="True"` dentro de listas, `<group>` sin `expand`/`string` dentro de `<search>`, y `models.UniqueIndex` en lugar de `_sql_constraints`.
3. **Interacción entre `@api.constrains` y `models.UniqueIndex` al hacer `flush`:** en la primera versión del bloqueo anti-conflicto combiné `models.UniqueIndex` parcial con un `self.search(...)` dentro de `@api.constrains`. Al correr `test_03`, el test falló porque `self.search()` en Odoo ejecuta `flush_query()` antes del `SELECT`: eso enviaba el `UPDATE` a PostgreSQL y disparaba `UniqueViolation` antes de que Python pudiera lanzar el `ValidationError` con el código del préstamo y el nombre del empleado que tenía el equipo. Lo resolví moviendo `_validate_equipment_available()` a `create()` y `write()` antes de mutar la caché del ORM, manteniendo el índice único parcial en PostgreSQL como red atómica frente a transacciones simultáneas.
