# Part of Odoo. See LICENSE file for full copyright and licensing details.

from odoo import _, api, fields, models
from odoo.exceptions import UserError, ValidationError


class EquipmentItem(models.Model):
    _name = 'equipment.item'
    _description = 'Equipo para Préstamo'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'code, name'
    _rec_names_search = ['name', 'code', 'serial_number']

    name = fields.Char(
        string='Nombre del Equipo',
        required=True,
        tracking=True,
        help='Nombre descriptivo del activo, por ejemplo: Laptop ThinkPad T14 o Taladro Bosch.',
    )
    code = fields.Char(
        string='Código Interno',
        required=True,
        copy=False,
        index=True,
        tracking=True,
        help='Etiqueta o código único de inventario para distinguir este equipo de cualquier otro (ej. LAP-001).',
    )
    serial_number = fields.Char(
        string='Número de Serie',
        copy=False,
        tracking=True,
        help='Número de serie del fabricante (opcional en herramientas menores, único si se registra).',
    )
    equipment_type = fields.Selection(
        selection=[
            ('laptop', 'Laptop / Computadora'),
            ('tool', 'Herramienta'),
            ('accessory', 'Accesorio / Periférico'),
            ('other', 'Otro'),
        ],
        string='Tipo de Equipo',
        required=True,
        default='laptop',
        tracking=True,
    )
    brand_model = fields.Char(
        string='Marca / Modelo',
        tracking=True,
    )
    in_maintenance = fields.Boolean(
        string='En Mantenimiento',
        default=False,
        tracking=True,
        help='Si está activo, el equipo no podrá reservarse ni entregarse hasta finalizar su revisión.',
    )
    active = fields.Boolean(
        string='Activo',
        default=True,
        tracking=True,
    )
    notes = fields.Text(
        string='Notas / Estado Físico',
    )
    loan_ids = fields.One2many(
        comodel_name='equipment.loan',
        inverse_name='equipment_id',
        string='Historial de Préstamos',
    )
    loan_count = fields.Integer(
        string='Cantidad de Préstamos',
        compute='_compute_loan_count',
    )
    active_loan_id = fields.Many2one(
        comodel_name='equipment.loan',
        string='Préstamo Activo',
        compute='_compute_availability',
        compute_sudo=True,
        store=True,
    )
    current_employee_id = fields.Many2one(
        comodel_name='hr.employee',
        string='Asignado Actualmente a',
        compute='_compute_availability',
        compute_sudo=True,
        store=True,
    )
    status = fields.Selection(
        selection=[
            ('available', 'Disponible'),
            ('reserved', 'Reservado'),
            ('loaned', 'Prestado'),
            ('maintenance', 'En Mantenimiento'),
        ],
        string='Disponibilidad',
        compute='_compute_availability',
        compute_sudo=True,
        store=True,
        default='available',
        tracking=True,
        index=True,
    )

    # Odoo 19: Índices únicos declarativos en PostgreSQL (insensibles a mayúsculas/minúsculas)
    _unique_code_lower = models.UniqueIndex(
        '(LOWER(code))',
        'Ya existe un equipo registrado con este código interno.',
    )
    _unique_serial_number_lower = models.UniqueIndex(
        "(LOWER(serial_number)) WHERE serial_number IS NOT NULL AND serial_number != ''",
        'Ya existe un equipo registrado con este número de serie.',
    )

    @api.depends('code', 'name')
    def _compute_display_name(self):
        for item in self:
            if item.code and item.name:
                item.display_name = f'[{item.code}] {item.name}'
            else:
                item.display_name = item.name or item.code or ''

    def _compute_loan_count(self):
        counts = dict(
            self.env['equipment.loan']._read_group(
                domain=[('equipment_id', 'in', self.ids)],
                groupby=['equipment_id'],
                aggregates=['__count'],
            )
        )
        for item in self:
            item.loan_count = counts.get(item, 0)

    @api.depends('in_maintenance', 'loan_ids.state', 'loan_ids.employee_id')
    def _compute_availability(self):
        for item in self:
            ongoing_loan = item.loan_ids.filtered(lambda l: l.state == 'ongoing')[:1]
            reserved_loan = item.loan_ids.filtered(lambda l: l.state == 'reserved')[:1]
            if ongoing_loan:
                item.status = 'loaned'
                item.active_loan_id = ongoing_loan
                item.current_employee_id = ongoing_loan.employee_id
            elif reserved_loan:
                item.status = 'reserved'
                item.active_loan_id = reserved_loan
                item.current_employee_id = reserved_loan.employee_id
            elif item.in_maintenance:
                item.status = 'maintenance'
                item.active_loan_id = False
                item.current_employee_id = False
            else:
                item.status = 'available'
                item.active_loan_id = False
                item.current_employee_id = False

    @api.constrains('code')
    def _check_code_not_blank(self):
        for item in self:
            if not item.code or not item.code.strip():
                raise ValidationError(_('El código interno del equipo no puede estar vacío.'))

    @api.constrains('active', 'in_maintenance')
    def _check_no_active_loan_when_unavailable(self):
        for item in self:
            if not item.active or item.in_maintenance:
                committed = item.loan_ids.filtered(lambda l: l.state in ('reserved', 'ongoing'))[:1]
                if committed:
                    raise ValidationError(
                        _(
                            "No puedes archivar ni enviar a mantenimiento el equipo '%(item)s' "
                            "mientras tiene el préstamo %(loan)s en estado '%(state)s'. "
                            "Registra primero su devolución o cancela la reserva.",
                            item=item.display_name,
                            loan=committed.name,
                            state=dict(committed._fields['state'].selection).get(committed.state),
                        )
                    )

    @api.model
    def _clean_identification_vals(self, vals):
        cleaned = dict(vals)
        if isinstance(cleaned.get('code'), str):
            cleaned['code'] = cleaned['code'].strip().upper()
        if isinstance(cleaned.get('serial_number'), str):
            serial = cleaned['serial_number'].strip()
            cleaned['serial_number'] = serial or False
        return cleaned

    @api.model_create_multi
    def create(self, vals_list):
        cleaned_list = [self._clean_identification_vals(vals) for vals in vals_list]
        return super().create(cleaned_list)

    def write(self, vals):
        cleaned_vals = self._clean_identification_vals(vals)
        return super().write(cleaned_vals)

    def unlink(self):
        if self.loan_ids:
            raise UserError(
                _(
                    'No se puede eliminar un equipo que ya tiene historial de préstamos. '
                    'Puedes archivarlo cuando esté disponible para conservar la trazabilidad.'
                )
            )
        return super().unlink()

    def action_view_loans(self):
        self.ensure_one()
        return {
            'type': 'ir.actions.act_window',
            'name': _('Préstamos de %s', self.display_name),
            'res_model': 'equipment.loan',
            'view_mode': 'list,form',
            'domain': [('equipment_id', '=', self.id)],
            'context': {'default_equipment_id': self.id},
        }
