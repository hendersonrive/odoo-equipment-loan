# Part of Odoo. See LICENSE file for full copyright and licensing details.
{
    'name': 'Préstamo de Equipos',
    'version': '19.0.1.0.0',
    'category': 'Human Resources',
    'summary': 'Control de préstamos de laptops y herramientas a empleados',
    'description': """
Préstamo de Equipos a Empleados
===============================
Permite registrar el inventario de equipos (laptops, herramientas y accesorios),
controlar reservas y entregas a empleados, impedir préstamos simultáneos sobre
un mismo equipo y detectar atrasos en tiempo real.
    """,
    'author': 'Henderson',
    'license': 'LGPL-3',
    'depends': [
        'base',
        'mail',
        'hr',
    ],
    'data': [
        'security/equipment_loan_security.xml',
        'security/ir.model.access.csv',
        'data/ir_sequence_data.xml',
        'views/equipment_item_views.xml',
        'views/equipment_loan_views.xml',
        'views/equipment_loan_menus.xml',
    ],
    'installable': True,
    'application': True,
    'auto_install': False,
}
