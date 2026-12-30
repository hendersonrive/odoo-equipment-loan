# Part of Odoo. See LICENSE file for full copyright and licensing details.

from odoo import _, api, fields, models
from odoo.exceptions import AccessError, UserError, ValidationError


class EquipmentLoan(models.Model):
    _name = 'equipment.loan'
    _description = 'Préstamo de Equipo'
    _inherit = ['mail.thread', 'mail.activity.mixin']
    _order = 'expected_return_date asc, id desc'

    name = fields.Char(
        string='Referencia',
        required=True,
        copy=False,
        readonly=True,
        default=lambda self: _('Nuevo'),
        index='trigram',
    )
    equipment_id = fields.Many2one(
        comodel_name='equipment.item',
        string='Equipo',
        required=True,
        ondelete='restrict',
        tracking=True,
        index=True,
    )
    equipment_type = fields.Selection(
        related='equipment_id.equipment_type',
        string='Tipo de Equipo',
        store=True,
        readonly=True,
    )
    employee_id = fields.Many2one(
        comodel_name='hr.employee',
        string='Empleado',
        required=True,
        ondelete='restrict',
        tracking=True,
        index=True,
        default=lambda self: self.env.user.employee_id,
    )
    responsible_id = fields.Many2one(
        comodel_name='res.users',
        string='Responsable',
        readonly=True,
        copy=False,
        tracking=True,
        help='Usuario responsable que autorizó la reserva o entrega del equipo.',
    )
    loan_date = fields.Date(
        string='Fecha de Entrega',
        required=True,
        default=fields.Date.context_today,
        tracking=True,
    )
    expected_return_date = fields.Date(
        string='Fecha Prevista de Devolución',
        required=True,
        tracking=True,
        index=True,
    )
    return_date = fields.Date(
        string='Fecha Real de Devolución',
        readonly=True,
        copy=False,
        tracking=True,
    )
    state = fields.Selection(
        selection=[
            ('draft', 'Borrador'),
            ('reserved', 'Reservado'),
            ('ongoing', 'Prestado'),
            ('returned', 'Devuelto'),
            ('cancelled', 'Cancelado'),
        ],
        string='Estado',
        default='draft',
        required=True,
        readonly=True,
        copy=False,
        tracking=True,
        index=True,
    )
    is_overdue = fields.Boolean(
        string='Vencido',
        compute='_compute_overdue',
        search='_search_is_overdue',
        help='Indica en tiempo real si el préstamo sigue entregado y superó su fecha prevista de devolución.',
    )
    overdue_days = fields.Integer(
        string='Días de Atraso',
        compute='_compute_overdue',
    )
    returned_late = fields.Boolean(
        string='Devuelto con Atraso',
        compute='_compute_returned_late',
        store=True,
    )
    notes = fields.Text(
        string='Observaciones',
    )

    # Odoo 19: Índice único parcial en PostgreSQL que blinda contra condiciones de carrera
    # si dos usuarios intentan reservar o entregar el mismo equipo simultáneamente.
    _unique_active_equipment_loan = models.UniqueIndex(
        "(equipment_id) WHERE state IN ('reserved', 'ongoing')",
        'Este equipo ya tiene un préstamo reservado o entregado en curso.',
    )

    # -------------------------------------------------------------------------
    # Campos calculados y búsqueda de atrasos en tiempo real
    # -------------------------------------------------------------------------

    @api.depends('state', 'expected_return_date')
    def _compute_overdue(self):
        today = fields.Date.context_today(self)
        for loan in self:
            if loan.state == 'ongoing' and loan.expected_return_date and loan.expected_return_date < today:
                loan.is_overdue = True
                loan.overdue_days = (today - loan.expected_return_date).days
            else:
                loan.is_overdue = False
                loan.overdue_days = 0

    @api.model
    def _search_is_overdue(self, operator, value):
        if operator not in ('=', '!=') or not isinstance(value, bool):
            raise UserError(_('Operación de búsqueda no soportada para el filtro de vencidos.'))
        today = fields.Date.context_today(self)
        want_overdue = (operator == '=' and value) or (operator == '!=' and not value)
        if want_overdue:
            return [('state', '=', 'ongoing'), ('expected_return_date', '<', today)]
        return ['|', ('state', '!=', 'ongoing'), ('expected_return_date', '>=', today)]

    @api.depends('state', 'expected_return_date', 'return_date')
    def _compute_returned_late(self):
        for loan in self:
            loan.returned_late = bool(
                loan.state == 'returned'
                and loan.return_date
                and loan.expected_return_date
                and loan.return_date > loan.expected_return_date
            )

    # -------------------------------------------------------------------------
    # Restricciones de negocio
    # -------------------------------------------------------------------------

    @api.constrains('loan_date', 'expected_return_date', 'return_date')
    def _check_dates(self):
        for loan in self:
            if loan.loan_date and loan.expected_return_date and loan.expected_return_date < loan.loan_date:
                raise ValidationError(
                    _('La fecha prevista de devolución no puede ser anterior a la fecha de entrega.')
                )
            if loan.loan_date and loan.return_date and loan.return_date < loan.loan_date:
                raise ValidationError(
                    _('La fecha real de devolución no puede ser anterior a la fecha de entrega.')
                )

    @api.constrains('equipment_id', 'state')
    def _check_equipment_availability(self):
        active_loans = self.filtered(lambda l: l.state in ('reserved', 'ongoing') and l.equipment_id)
        for loan in active_loans:
            equipment = loan.equipment_id
            if not equipment.active:
                raise ValidationError(
                    _("El equipo '%s' está archivado y no puede prestarse.", equipment.display_name)
                )
            if equipment.in_maintenance:
                raise ValidationError(
                    _(
                        "El equipo '%s' está marcado en mantenimiento y no puede reservarse ni entregarse.",
                        equipment.display_name,
                    )
                )
            conflict = self.search(
                [
                    ('id', '!=', loan.id),
                    ('equipment_id', '=', equipment.id),
                    ('state', 'in', ('reserved', 'ongoing')),
                ],
                limit=1,
            )
            if conflict:
                # Uso acotado de sudo() únicamente para leer el nombre público del empleado
                # en el mensaje de validación cuando el usuario actual no pertenece a RR. HH.
                borrower_name = conflict.sudo().employee_id.name
                conflict_state = dict(self._fields['state'].selection).get(conflict.state)
                raise ValidationError(
                    _(
                        "Conflicto de disponibilidad: el equipo '%(equipment)s' ya está comprometido "
                        "en el préstamo %(loan)s para %(employee)s (estado: %(state)s).",
                        equipment=equipment.display_name,
                        loan=conflict.name,
                        employee=borrower_name,
                        state=conflict_state,
                    )
                )

    # -------------------------------------------------------------------------
    # Seguridad y ciclo de vida ORM
    # -------------------------------------------------------------------------

    def _is_loan_manager(self):
        return self.env.user.has_group('equipment_loan.group_equipment_loan_manager')

    def _ensure_loan_manager(self):
        if not self._is_loan_manager():
            raise AccessError(
                _('Solo un Responsable de Préstamos puede ejecutar esta acción.')
            )

    @api.model_create_multi
    def create(self, vals_list):
        is_manager = self._is_loan_manager()
        prepared_list = []
        for vals in vals_list:
            new_vals = dict(vals)
            if not is_manager and new_vals.get('state', 'draft') != 'draft':
                raise AccessError(
                    _('Un usuario básico solo puede registrar solicitudes en estado Borrador.')
                )
            if not new_vals.get('name') or new_vals.get('name') == _('Nuevo'):
                new_vals['name'] = self.env['ir.sequence'].next_by_code('equipment.loan') or _('Nuevo')
            prepared_list.append(new_vals)
        return super().create(prepared_list)

    def write(self, vals):
        if not self._is_loan_manager():
            allow_own_cancel = (
                self.env.context.get('_allow_own_draft_cancel')
                and set(vals.keys()) == {'state'}
                and vals.get('state') == 'cancelled'
            )
            protected_fields = {'state', 'return_date', 'responsible_id'}
            if not allow_own_cancel and (protected_fields & set(vals.keys())):
                raise AccessError(
                    _('Solo un Responsable de Préstamos puede cambiar el estado de un préstamo.')
                )
            for loan in self:
                if loan.state != 'draft' or loan.create_uid != self.env.user:
                    raise AccessError(
                        _('Solo puedes modificar tus propias solicitudes mientras estén en estado Borrador.')
                    )
        else:
            editable_in_ongoing = {'expected_return_date', 'notes', 'state', 'return_date', 'responsible_id'}
            for loan in self:
                if loan.state in ('returned', 'cancelled') and not (set(vals.keys()) <= {'state', 'notes'}):
                    raise UserError(
                        _('Un préstamo cerrado (Devuelto o Cancelado) no puede modificarse.')
                    )
                if loan.state == 'ongoing' and not (set(vals.keys()) <= editable_in_ongoing):
                    raise UserError(
                        _('En un préstamo ya entregado no se puede cambiar el equipo ni el empleado.')
                    )
        return super().write(vals)

    def unlink(self):
        for loan in self:
            if loan.state not in ('draft', 'cancelled'):
                raise UserError(
                    _(
                        'No se puede eliminar el préstamo %s porque ya fue reservado, entregado o devuelto. '
                        'Solo pueden eliminarse registros en Borrador o Cancelado.',
                        loan.name,
                    )
                )
        return super().unlink()

    # -------------------------------------------------------------------------
    # Acciones de transición de estado (botones de flujo)
    # -------------------------------------------------------------------------

    def action_reserve(self):
        self._ensure_loan_manager()
        for loan in self:
            if loan.state != 'draft':
                raise UserError(_('Solo se pueden reservar préstamos que estén en estado Borrador.'))
        self.write({
            'state': 'reserved',
            'responsible_id': self.env.user.id,
        })

    def action_deliver(self):
        self._ensure_loan_manager()
        today = fields.Date.context_today(self)
        for loan in self:
            if loan.state not in ('draft', 'reserved'):
                raise UserError(_('Solo se pueden entregar préstamos en estado Borrador o Reservado.'))
            vals = {
                'state': 'ongoing',
                'responsible_id': self.env.user.id,
            }
            # Si estaba reservado para una fecha futura y se retira antes, ajustamos la fecha real de entrega
            if loan.loan_date and loan.loan_date > today:
                vals['loan_date'] = today
            loan.write(vals)

    def action_return(self):
        self._ensure_loan_manager()
        today = fields.Date.context_today(self)
        for loan in self:
            if loan.state != 'ongoing':
                raise UserError(_('Solo se puede registrar la devolución de préstamos en estado Prestado.'))
            effective_return = max(today, loan.loan_date) if loan.loan_date else today
            loan.write({
                'state': 'returned',
                'return_date': effective_return,
            })

    def action_cancel(self):
        is_manager = self._is_loan_manager()
        for loan in self:
            if loan.state == 'ongoing':
                raise UserError(
                    _('Un préstamo ya entregado físicamente no puede cancelarse; debes registrar su devolución.')
                )
            if loan.state == 'returned':
                raise UserError(_('Un préstamo ya devuelto no puede cancelarse.'))
            if loan.state == 'cancelled':
                continue
            if not is_manager:
                if loan.state != 'draft' or loan.create_uid != self.env.user:
                    raise AccessError(
                        _('Solo puedes cancelar tus propias solicitudes que aún estén en Borrador.')
                    )
        if is_manager:
            self.filtered(lambda l: l.state != 'cancelled').write({'state': 'cancelled'})
        else:
            self.with_context(_allow_own_draft_cancel=True).write({'state': 'cancelled'})

    def action_reset_to_draft(self):
        self._ensure_loan_manager()
        for loan in self:
            if loan.state != 'cancelled':
                raise UserError(_('Solo los préstamos cancelados pueden reabrirse a Borrador.'))
        self.write({'state': 'draft'})
