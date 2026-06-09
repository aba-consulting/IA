# -*- coding: utf-8 -*-
{
    'name': 'WhatsApp AI Bot',
    'version': '19.0.1.0.0',
    'summary': 'Auto-respuesta inteligente con IA para mensajes de WhatsApp',
    'description': """
        Bot de IA para WhatsApp integrado con Odoo Discuss.
        - Responde automáticamente a mensajes entrantes de WhatsApp
        - Soporta Groq y Google Gemini como LLM
        - Base de conocimiento para respuestas precisas
        - Crea leads en CRM automáticamente
        - Transfiere a operador humano cuando es necesario
    """,
    'author': 'ABA Consulting',
    'website': 'https://www.abaconsulting.com.ar',
    'category': 'Productivity/Discuss',
    'depends': [
        'whatsapp',
        'crm',
    ],
    'data': [
        'security/ir.model.access.csv',
        'data/cron.xml',
        'views/whatsapp_ai_knowledge_views.xml',
        'views/whatsapp_ai_log_views.xml',
        'views/res_config_settings_views.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'whatsapp_ai_bot/static/src/css/settings.css',
        ],
    },
    'installable': True,
    'application': False,
    'auto_install': False,
    'license': 'LGPL-3',
}
