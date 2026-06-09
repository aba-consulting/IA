# -*- coding: utf-8 -*-
from odoo import api, fields, models


class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    wa_ai_enabled = fields.Boolean(
        string="WhatsApp AI Bot Activo",
        config_parameter='whatsapp_ai_bot.enabled',
    )
    wa_ai_api_key = fields.Char(
        string="API Key",
        config_parameter='whatsapp_ai_bot.api_key',
    )
    wa_ai_provider = fields.Selection(
        selection=[
            ('groq', 'Groq (gratis)'),
            ('gemini', 'Google Gemini'),
        ],
        string="Proveedor de IA",
        config_parameter='whatsapp_ai_bot.provider',
        default='groq',
    )
    wa_ai_model = fields.Selection(
        selection=[
            ('llama-3.3-70b-versatile', 'Llama 3.3 70B (recomendado)'),
            ('llama-3.1-8b-instant', 'Llama 3.1 8B (más rápido)'),
            ('gemma2-9b-it', 'Gemma 2 9B'),
            ('gemini-1.5-flash', 'Gemini 1.5 Flash (obsoleto)'),
            ('gemini-2.5-flash', 'Gemini 2.5 Flash'),
            ('gemini-2.0-flash', 'Gemini 2.0 Flash'),
        ],
        string="Modelo de IA",
        config_parameter='whatsapp_ai_bot.model',
        default='llama-3.3-70b-versatile',
    )
    wa_ai_system_prompt = fields.Text(
        string="Prompt del Sistema",
    )
    wa_ai_transfer_keywords = fields.Char(
        string="Palabras clave para transferir a humano",
        config_parameter='whatsapp_ai_bot.transfer_keywords',
        help="Separadas por coma. Ej: humano, operador, agente, persona",
    )
    wa_ai_create_lead = fields.Boolean(
        string="Crear lead en CRM automáticamente",
        default=True,
    )
    wa_ai_max_messages = fields.Integer(
        string="Máx. mensajes de contexto",
        config_parameter='whatsapp_ai_bot.max_context_messages',
        default=20,
        help="Cantidad de mensajes previos que se envían a la IA como contexto",
    )
    wa_ai_notify_group_id = fields.Many2one(
        'res.groups',
        string="Grupo de operadores",
        help="Los miembros de este grupo reciben notificaciones en Discuss y las actividades de transferencia a humano.",
    )
    wa_ai_reactivation_hours = fields.Integer(
        string="Reactivar bot luego de (horas)",
        default=24,
        help="Horas tras las que el bot se reactiva automáticamente. 0 = nunca.",
    )
    wa_ai_debug_mode = fields.Boolean(
        string="Modo Debug",
        config_parameter='whatsapp_ai_bot.test_mode',
        help="Activa el modo debug: permite interacción con usuarios internos y registra todos los mensajes entrantes/salientes.",
    )

    def set_values(self):
        super().set_values()
        ICP = self.env['ir.config_parameter'].sudo()
        ICP.set_param('whatsapp_ai_bot.system_prompt', self.wa_ai_system_prompt or '')
        ICP.set_param('whatsapp_ai_bot.notify_group_id', self.wa_ai_notify_group_id.id or '')
        ICP.set_param('whatsapp_ai_bot.create_lead', str(self.wa_ai_create_lead))
        ICP.set_param('whatsapp_ai_bot.reactivation_hours', str(self.wa_ai_reactivation_hours))

    @api.model
    def get_values(self):
        res = super().get_values()
        ICP = self.env['ir.config_parameter'].sudo()
        res['wa_ai_system_prompt'] = ICP.get_param('whatsapp_ai_bot.system_prompt', '')
        group_id = ICP.get_param('whatsapp_ai_bot.notify_group_id', '')
        res['wa_ai_notify_group_id'] = int(group_id) if group_id else False
        res['wa_ai_create_lead'] = ICP.get_param('whatsapp_ai_bot.create_lead', 'True') == 'True'
        res['wa_ai_reactivation_hours'] = int(ICP.get_param('whatsapp_ai_bot.reactivation_hours', '24'))
        return res
