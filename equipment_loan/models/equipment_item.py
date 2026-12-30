# Part of Odoo. See LICENSE file for full copyright and licensing details.

from odoo import _, api, fields, models
from odoo.exceptions import ValidationError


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

    @api.constrains('code')
    def _check_code_not_blank(self):
        for item in self:
            if not item.code or not item.code.strip():
                raise ValidationError(_('El código interno del equipo no puede estar vacío.'))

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
