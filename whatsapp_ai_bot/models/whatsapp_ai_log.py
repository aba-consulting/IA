# -*- coding: utf-8 -*-
from odoo import fields, models


class WhatsappAiLog(models.Model):
    _name = 'whatsapp.ai.log'
    _description = 'WhatsApp AI Bot - Log de mensajes'
    _order = 'create_date desc'
    _rec_name = 'partner_name'

    direction = fields.Selection(
        selection=[
            ('incoming', 'Entrante'),
            ('outgoing', 'Saliente'),
        ],
        string="Dirección",
        required=True,
    )
    channel_id = fields.Many2one(
        'discuss.channel',
        string="Canal",
        ondelete='set null',
    )
    partner_name = fields.Char(string="Contacto")
    message = fields.Text(string="Mensaje")
    status = fields.Selection(
        selection=[
            ('ok', 'OK'),
            ('error', 'Error'),
            ('skipped', 'Omitido'),
        ],
        string="Estado",
        required=True,
        default='ok',
    )
    notes = fields.Text(string="Notas / Error")
    create_date = fields.Datetime(string="Fecha", readonly=True)
