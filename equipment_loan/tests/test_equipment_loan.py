# Part of Odoo. See LICENSE file for full copyright and licensing details.

from datetime import timedelta
from psycopg2 import IntegrityError

from odoo import Command, fields
from odoo.exceptions import AccessError, UserError, ValidationError
from odoo.tests import TransactionCase, tagged
from odoo.tools import mute_logger


@tagged('post_install', '-at_install')
class TestEquipmentLoan(TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.today = fields.Date.context_today(cls.env.user)

        cls.group_loan_user = cls.env.ref('equipment_loan.group_equipment_loan_user')
        cls.group_loan_manager = cls.env.ref('equipment_loan.group_equipment_loan_manager')

        # Dos usuarios reales sin permisos de administrador ni de RR. HH.
        cls.basic_user = cls.env['res.users'].create({
            'name': 'Usuario Básico Préstamos',
            'login': 'basic_loan_user',
            'email': 'basic_loan_user@example.com',
            'group_ids': [Command.set([cls.group_loan_user.id])],
        })
        cls.manager_user = cls.env['res.users'].create({
            'name': 'Responsable Préstamos',
            'login': 'manager_loan_user',
            'email': 'manager_loan_user@example.com',
            'group_ids': [Command.set([cls.group_loan_manager.id])],
        })

        cls.employee_ana = cls.env['hr.employee'].create({'name': 'Ana Pérez'})
        cls.employee_carlos = cls.env['hr.employee'].create({'name': 'Carlos Gómez'})

        cls.laptop = cls.env['equipment.item'].create({
            'name': 'Laptop ThinkPad T14',
            'code': '  lap-100  ',
            'serial_number': 'SN-THINK-100',
            'equipment_type': 'laptop',
        })
        cls.drill = cls.env['equipment.item'].create({
            'name': 'Taladro Percutor Bosch',
            'code': 'HER-200',
            'equipment_type': 'tool',
        })

    def test_01_equipment_identification_and_uniqueness(self):
        """Verifica normalización de código, display_name e índices únicos en PostgreSQL."""
        self.assertEqual(self.laptop.code, 'LAP-100')
        self.assertEqual(self.laptop.display_name, '[LAP-100] Laptop ThinkPad T14')
        self.assertEqual(self.laptop.status, 'available')

        # Código repetido (incluso en minúsculas) debe fallar a nivel base de datos
        with mute_logger('odoo.sql_db'), self.assertRaises(IntegrityError), self.cr.savepoint():
            self.env['equipment.item'].create({
                'name': 'Laptop Duplicada',
                'code': 'lap-100',
                'equipment_type': 'laptop',
            })
            self.env.flush_all()

        # Dos herramientas sin número de serie pueden coexistir sin conflicto
        other_tool = self.env['equipment.item'].create({
            'name': 'Destornillador Eléctrico',
            'code': 'HER-201',
            'serial_number': '   ',
            'equipment_type': 'tool',
        })
        self.assertFalse(other_tool.serial_number)

        # Pero un número de serie repetido debe bloquearse
        with mute_logger('odoo.sql_db'), self.assertRaises(IntegrityError), self.cr.savepoint():
            self.env['equipment.item'].create({
                'name': 'Otra Laptop',
                'code': 'LAP-101',
                'serial_number': 'sn-think-100',
                'equipment_type': 'laptop',
            })
            self.env.flush_all()

    def test_02_loan_lifecycle_and_equipment_availability(self):
        """Recorre el flujo completo Borrador -> Reservado -> Prestado -> Devuelto."""
        loan = self.env['equipment.loan'].with_user(self.manager_user).create({
            'equipment_id': self.laptop.id,
            'employee_id': self.employee_ana.id,
            'loan_date': self.today,
            'expected_return_date': self.today + timedelta(days=5),
        })
        self.assertTrue(loan.name.startswith('PREST/'))
        self.assertEqual(loan.state, 'draft')
        self.assertEqual(self.laptop.status, 'available')

        # Reservar equipo
        loan.action_reserve()
        self.assertEqual(loan.state, 'reserved')
        self.assertEqual(self.laptop.status, 'reserved')
        self.assertEqual(self.laptop.current_employee_id, self.employee_ana)

        # Entregar equipo
        loan.action_deliver()
        self.assertEqual(loan.state, 'ongoing')
        self.assertEqual(self.laptop.status, 'loaned')
        self.assertEqual(self.laptop.active_loan_id, loan)

        # Devolver equipo
        loan.action_return()
        self.assertEqual(loan.state, 'returned')
        self.assertEqual(loan.return_date, self.today)
        self.assertEqual(self.laptop.status, 'available')
        self.assertFalse(self.laptop.current_employee_id)
        self.assertFalse(self.laptop.active_loan_id)

    def test_03_prevent_concurrent_loans_and_double_promises(self):
        """Impide reservar o entregar un mismo equipo a dos empleados simultáneamente."""
        loan_ana = self.env['equipment.loan'].with_user(self.manager_user).create({
            'equipment_id': self.laptop.id,
            'employee_id': self.employee_ana.id,
            'loan_date': self.today,
            'expected_return_date': self.today + timedelta(days=3),
        })
        loan_carlos = self.env['equipment.loan'].with_user(self.manager_user).create({
            'equipment_id': self.laptop.id,
            'employee_id': self.employee_carlos.id,
            'loan_date': self.today,
            'expected_return_date': self.today + timedelta(days=3),
        })

        # Ana recibe la reserva (equipo prometido)
        loan_ana.action_reserve()

        # Intentar reservar o entregar el mismo equipo a Carlos debe lanzar ValidationError detallado
        with self.assertRaises(ValidationError) as ctx:
            loan_carlos.action_reserve()
        self.assertIn(loan_ana.name, str(ctx.exception))
        self.assertIn('Ana Pérez', str(ctx.exception))

        with self.assertRaises(ValidationError):
            loan_carlos.action_deliver()

        # Ana retira el equipo físicamente; sigue bloqueado para Carlos (tanto ORM como índice SQL parcial)
        loan_ana.action_deliver()
        with self.assertRaises(ValidationError):
            loan_carlos.action_deliver()

        with mute_logger('odoo.sql_db'), self.assertRaises(IntegrityError), self.cr.savepoint():
            self.cr.execute(
                "UPDATE equipment_loan SET state = 'ongoing' WHERE id = %s",
                [loan_carlos.id],
            )

        # Cuando Ana devuelve la laptop, Carlos ya puede recibirla
        loan_ana.action_return()
        loan_carlos.action_deliver()
        self.assertEqual(loan_carlos.state, 'ongoing')
        self.assertEqual(self.laptop.current_employee_id, self.employee_carlos)

    def test_04_overdue_detection_and_search_filter(self):
        """Comprueba el cálculo dinámico de vencidos y su filtro SQL sin cron."""
        overdue_loan = self.env['equipment.loan'].with_user(self.manager_user).create({
            'equipment_id': self.laptop.id,
            'employee_id': self.employee_ana.id,
            'loan_date': self.today - timedelta(days=10),
            'expected_return_date': self.today - timedelta(days=4),
        })
        overdue_loan.action_deliver()

        ontime_loan = self.env['equipment.loan'].with_user(self.manager_user).create({
            'equipment_id': self.drill.id,
            'employee_id': self.employee_carlos.id,
            'loan_date': self.today,
            'expected_return_date': self.today + timedelta(days=2),
        })
        ontime_loan.action_deliver()

        self.assertTrue(overdue_loan.is_overdue)
        self.assertEqual(overdue_loan.overdue_days, 4)
        self.assertFalse(ontime_loan.is_overdue)
        self.assertEqual(ontime_loan.overdue_days, 0)

        # El dominio [('is_overdue', '=', True)] debe encontrar exactamente el vencido
        found_overdue = self.env['equipment.loan'].search([('is_overdue', '=', True)])
        self.assertIn(overdue_loan, found_overdue)
        self.assertNotIn(ontime_loan, found_overdue)

        # Al devolver un préstamo vencido, deja de estar vencido pero conserva marca histórica returned_late
        overdue_loan.action_return()
        self.assertFalse(overdue_loan.is_overdue)
        self.assertTrue(overdue_loan.returned_late)

    def test_05_edge_cases_dates_maintenance_and_deletion(self):
        """Valida fechas incoherentes, bloqueo por mantenimiento y protección de borrado."""
        with self.assertRaises(ValidationError):
            self.env['equipment.loan'].create({
                'equipment_id': self.drill.id,
                'employee_id': self.employee_ana.id,
                'loan_date': self.today,
                'expected_return_date': self.today - timedelta(days=1),
            })

        # Un equipo en mantenimiento no puede prestarse
        self.drill.in_maintenance = True
        self.assertEqual(self.drill.status, 'maintenance')
        loan = self.env['equipment.loan'].with_user(self.manager_user).create({
            'equipment_id': self.drill.id,
            'employee_id': self.employee_ana.id,
            'loan_date': self.today,
            'expected_return_date': self.today + timedelta(days=2),
        })
        with self.assertRaises(ValidationError):
            loan.action_deliver()

        # Si sale de mantenimiento y se presta, no puede enviarse a mantenimiento ni cancelarse/borrarse sin devolver
        self.drill.in_maintenance = False
        loan.action_deliver()
        with self.assertRaises(ValidationError):
            self.drill.in_maintenance = True
        with self.assertRaises(UserError):
            loan.action_cancel()
        with self.assertRaises(UserError):
            loan.unlink()

    def test_06_non_admin_permissions_user_vs_manager(self):
        """Valida los dos niveles de acceso con usuarios reales que no son administradores."""
        ItemAsBasic = self.env['equipment.item'].with_user(self.basic_user)
        LoanAsBasic = self.env['equipment.loan'].with_user(self.basic_user)

        # El usuario básico puede consultar el inventario pero no crear ni editar equipos
        self.assertTrue(ItemAsBasic.search([('id', '=', self.laptop.id)]))
        with self.assertRaises(AccessError):
            ItemAsBasic.create({'name': 'Equipo No Autorizado', 'code': 'NO-001', 'equipment_type': 'other'})
        with self.assertRaises(AccessError):
            self.laptop.with_user(self.basic_user).write({'name': 'Cambio No Autorizado'})

        # Puede crear su propia solicitud en Borrador, pero no directamente en estado Prestado
        with self.assertRaises(AccessError):
            LoanAsBasic.create({
                'equipment_id': self.laptop.id,
                'employee_id': self.employee_ana.id,
                'loan_date': self.today,
                'expected_return_date': self.today + timedelta(days=3),
                'state': 'ongoing',
            })

        draft_loan = LoanAsBasic.create({
            'equipment_id': self.laptop.id,
            'employee_id': self.employee_ana.id,
            'loan_date': self.today,
            'expected_return_date': self.today + timedelta(days=3),
        })
        draft_loan.write({'notes': 'Necesito cargador USB-C'})

        # El usuario básico NO puede reservar, entregar ni forzar el cambio de estado por RPC
        with self.assertRaises(AccessError):
            draft_loan.action_reserve()
        with self.assertRaises(AccessError):
            draft_loan.action_deliver()
        with self.assertRaises(AccessError):
            draft_loan.write({'state': 'ongoing'})

        # Sí puede cancelar su propio borrador antes de ser aprobado
        draft_loan.action_cancel()
        self.assertEqual(draft_loan.state, 'cancelled')

        # Y el usuario con rol Responsable (tampoco administrador de sistema) sí puede gestionar todo el flujo
        manager_loan = self.env['equipment.loan'].with_user(self.manager_user).create({
            'equipment_id': self.laptop.id,
            'employee_id': self.employee_carlos.id,
            'loan_date': self.today,
            'expected_return_date': self.today + timedelta(days=4),
        })
        manager_loan.action_deliver()
        self.assertEqual(manager_loan.state, 'ongoing')
        manager_loan.action_return()
        self.assertEqual(manager_loan.state, 'returned')
