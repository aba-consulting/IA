# -*- coding: utf-8 -*-
from odoo import fields, models


class WhatsappAiKnowledge(models.Model):
    _name = 'whatsapp.ai.knowledge'
    _description = 'WhatsApp AI Knowledge Base'
    _order = 'sequence, id'

    sequence = fields.Integer(default=10)
    name = fields.Char(
        string="Tema / Pregunta",
        required=True,
        help="Ej: Horarios de atención, Precios de consultoría SAP",
    )
    content = fields.Text(
        string="Respuesta / Información",
        required=True,
        help="La información que la IA debe usar para responder sobre este tema",
    )
    category = fields.Selection(
        selection=[
            ('general', 'Información General'),
            ('services', 'Servicios'),
            ('pricing', 'Precios'),
            ('faq', 'Preguntas Frecuentes'),
            ('policy', 'Políticas'),
        ],
        string="Categoría",
        default='general',
    )
    active = fields.Boolean(default=True)
