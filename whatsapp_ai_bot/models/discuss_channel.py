# -*- coding: utf-8 -*-
import datetime
import logging
import re
import time
import threading

import requests

from odoo import api, fields, models
from odoo.fields import Datetime
from odoo.modules.registry import Registry

_logger = logging.getLogger(__name__)

GROQ_API_URL = "https://api.groq.com/openai/v1/chat/completions"
GEMINI_API_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"

TRANSFER_RESPONSE = (
    "Entiendo que prefiere hablar con una persona. "
    "Un miembro de nuestro equipo se comunicará con usted a la brevedad. "
    "¡Gracias por su paciencia!"
)


class DiscussChannel(models.Model):
    _inherit = 'discuss.channel'

    wa_ai_active = fields.Boolean(
        string="AI Bot Activo",
        default=True,
        help="Si está activo, el bot responde automáticamente en este canal",
    )
    wa_ai_deactivated_at = fields.Datetime(
        string="Bot desactivado el",
        help="Fecha en que se desactivó el bot. Usado para reactivación automática.",
    )

    # -------------------------------------------------------------------------
    # Helpers
    # -------------------------------------------------------------------------

    def _get_wa_ai_notify_users(self):
        """Return the users from the configured operator group, or fallback to admins."""
        ICP = self.env['ir.config_parameter'].sudo()
        group_id = ICP.get_param('whatsapp_ai_bot.notify_group_id')
        if group_id:
            group = self.env['res.groups'].sudo().browse(int(group_id)).exists()
            if group:
                return group.user_ids.filtered(lambda u: u.active and not u.share)
        # Fallback: system admins
        return self.env['res.users'].sudo().search([
            ('share', '=', False),
            ('active', '=', True),
            ('groups_id', 'in', self.env.ref('base.group_system').id),
        ], limit=3)

    def _ensure_group_members_in_channel(self):
        """Add configured group members to the WhatsApp channel so they get Discuss notifications."""
        notify_users = self._get_wa_ai_notify_users()
        if not notify_users:
            return
        current_partners = self.channel_member_ids.partner_id
        partners_to_add = notify_users.partner_id - current_partners
        if partners_to_add:
            self.sudo().add_members(partners_to_add.ids)
            _logger.info(
                "WhatsApp AI Bot: added %s operators to channel %s",
                partners_to_add.mapped('name'), self.id,
            )

    # -------------------------------------------------------------------------
    # Message hook
    # -------------------------------------------------------------------------

    def _notify_thread(self, message, msg_vals=False, **kwargs):
        """Hook into message posting to auto-respond with AI on WhatsApp channels."""
        result = super()._notify_thread(message, msg_vals=msg_vals, **kwargs)

        # Guard: skip messages posted by the AI bot itself
        if self.env.context.get('from_whatsapp_ai'):
            return result
        if self.channel_type != 'whatsapp' or not self.wa_ai_active:
            return result

        ICP = self.env['ir.config_parameter'].sudo()
        if ICP.get_param('whatsapp_ai_bot.enabled') != 'True':
            return result

        # Only respond to actual customer messages
        if message.message_type not in ('comment', 'whatsapp_message'):
            return result

        author = message.author_id
        if not author:
            return result

        test_mode = ICP.get_param('whatsapp_ai_bot.test_mode') == 'True'

        # If message is from an internal operator → always deactivate, no exceptions
        if author.user_ids.filtered(lambda u: u.share is False):
            if self.wa_ai_active:
                self.sudo().write({'wa_ai_active': False, 'wa_ai_deactivated_at': Datetime.now()})
            return result

        _logger.debug("WhatsApp AI Bot: launching thread for message %s", message.id)

        # Add configured group members to channel for Discuss notifications
        self._ensure_group_members_in_channel()

        # Log incoming message in debug mode
        if ICP.get_param('whatsapp_ai_bot.test_mode') == 'True':
            self.env['whatsapp.ai.log'].sudo().create({
                'direction': 'incoming',
                'channel_id': self.id,
                'partner_name': author.name if author else '',
                'message': re.sub(r'<[^>]+>', '', message.body or '').strip(),
                'status': 'ok',
            })

        # Capture all data NOW before launching thread
        # (the message hasn't been committed to DB yet)
        db_name = self.env.cr.dbname
        # Find a real internal user (admin) for the thread - webhook user may be public
        admin_user = self.env['res.users'].sudo().search([
            ('share', '=', False),
            ('active', '=', True),
        ], order='id', limit=1)
        uid = admin_user.id or self.env.uid
        author_partner_id = admin_user.partner_id.id
        channel_id = self.id
        message_data = {
            'id': message.id,
            'body': message.body or '',
            'author_id': message.author_id.id if message.author_id else False,
            'author_name': message.author_id.name if message.author_id else '',
            'author_email': message.author_id.email if message.author_id else '',
            'author_phone': (message.author_id.phone or getattr(message.author_id, 'mobile', '') or '') if message.author_id else '',
        }

        thread = threading.Thread(
            target=self._process_ai_response_thread_safe,
            args=(db_name, uid, channel_id, message_data, author_partner_id),
            daemon=True,
        )
        thread.start()

        return result

    @staticmethod
    def _process_ai_response_thread_safe(db_name, uid, channel_id, message_data, author_partner_id):
        """Run AI processing in a separate thread with its own cursor."""
        # Wait for the webhook transaction to commit
        time.sleep(2)

        max_retries = 3
        for attempt in range(max_retries):
            try:
                registry = Registry(db_name)
                with registry.cursor() as new_cr:
                    user = api.Environment(new_cr, uid, {})['res.users'].browse(uid)
                    env = api.Environment(new_cr, uid, {
                        'from_whatsapp_ai': True,
                        'allowed_company_ids': user.company_ids.ids,
                    })
                    channel = env['discuss.channel'].browse(channel_id)
                    channel._process_ai_response_from_data(message_data, author_partner_id)
                    new_cr.commit()
                    return
            except Exception as e:
                if 'SerializationFailure' in type(e).__name__ or 'serialize' in str(e).lower():
                    wait = (attempt + 1) * 2
                    _logger.warning(
                        "WhatsApp AI Bot: serialization conflict (attempt %s/%s), retrying in %ss",
                        attempt + 1, max_retries, wait,
                    )
                    time.sleep(wait)
                    continue
                _logger.exception(
                    "WhatsApp AI Bot: error processing message %s in channel %s",
                    message_data.get('id'), channel_id,
                )
                return
        _logger.error("WhatsApp AI Bot: max retries exceeded for message %s", message_data.get('id'))

    # -------------------------------------------------------------------------
    # AI processing
    # -------------------------------------------------------------------------

    def _process_ai_response_from_data(self, message_data, author_partner_id=None):
        """Generate AI response using pre-captured message data."""
        ICP = self.env['ir.config_parameter'].sudo()
        api_key = ICP.get_param('whatsapp_ai_bot.api_key')
        if not api_key:
            _logger.warning("WhatsApp AI Bot: no API key configured")
            return

        provider = ICP.get_param('whatsapp_ai_bot.provider', 'groq')
        model_name = ICP.get_param('whatsapp_ai_bot.model', 'llama-3.3-70b-versatile')
        system_prompt = ICP.get_param('whatsapp_ai_bot.system_prompt', '')
        transfer_keywords = ICP.get_param('whatsapp_ai_bot.transfer_keywords', '')
        max_messages = int(ICP.get_param('whatsapp_ai_bot.max_context_messages', '20'))
        create_lead = ICP.get_param('whatsapp_ai_bot.create_lead') == 'True'

        # Inject knowledge base into system prompt
        system_prompt = self._build_full_prompt(system_prompt)

        incoming_text = re.sub(r'<[^>]+>', '', message_data['body']).strip()
        if not incoming_text:
            return

        # Check for transfer keywords
        if transfer_keywords:
            keywords = [kw.strip().lower() for kw in transfer_keywords.split(',') if kw.strip()]
            if any(kw in incoming_text.lower() for kw in keywords):
                self._post_ai_message(TRANSFER_RESPONSE)
                self.sudo().write({'wa_ai_active': False, 'wa_ai_deactivated_at': Datetime.now()})
                self._notify_human_transfer(message_data)
                return

        # Build conversation history (exclude the current message to avoid duplication)
        history = self._build_conversation_history(max_messages, exclude_message_id=message_data['id'])

        # Call AI API
        if provider == 'gemini':
            ai_response = self._call_gemini(api_key, model_name, system_prompt, history, incoming_text)
        else:
            ai_response = self._call_groq(api_key, model_name, system_prompt, history, incoming_text)
        debug_mode = ICP.get_param('whatsapp_ai_bot.test_mode') == 'True'

        if ai_response:
            self._post_ai_message(ai_response, author_partner_id=author_partner_id)

            if debug_mode:
                self.env['whatsapp.ai.log'].sudo().create({
                    'direction': 'outgoing',
                    'channel_id': self.id,
                    'partner_name': message_data.get('author_name', ''),
                    'message': ai_response,
                    'status': 'ok',
                })

            if create_lead:
                self._maybe_create_lead_from_data(message_data, incoming_text)
        elif debug_mode:
            self.env['whatsapp.ai.log'].sudo().create({
                'direction': 'outgoing',
                'channel_id': self.id,
                'partner_name': message_data.get('author_name', ''),
                'message': '',
                'status': 'error',
                'notes': 'La IA no devolvió respuesta.',
            })

    def _build_full_prompt(self, base_prompt):
        """Inject knowledge base entries into the system prompt."""
        knowledge = self.env['whatsapp.ai.knowledge'].sudo().search([
            ('active', '=', True),
        ], order='sequence, id')

        if not knowledge:
            return base_prompt

        kb_text = "\n\nBASE DE CONOCIMIENTO (usá esta información para responder):\n"
        for entry in knowledge:
            kb_text += f"\n## {entry.name}\n{entry.content}\n"

        return (base_prompt or '') + kb_text

    def _build_conversation_history(self, max_messages, exclude_message_id=None):
        """Build conversation history from channel messages."""
        domain = [
            ('res_id', '=', self.id),
            ('model', '=', 'discuss.channel'),
            ('message_type', 'in', ['comment', 'whatsapp_message']),
        ]
        if exclude_message_id:
            domain.append(('id', '!=', exclude_message_id))

        messages = self.env['mail.message'].search(
            domain, order='create_date desc', limit=max_messages,
        )

        history = []
        for msg in reversed(messages):
            text = re.sub(r'<[^>]+>', '', msg.body or '').strip()
            if not text:
                continue
            is_operator = msg.author_id and msg.author_id.user_ids.filtered(
                lambda u: u.share is False
            )
            role = 'model' if is_operator else 'user'
            history.append({'role': role, 'parts': [{'text': text}]})

        # Gemini requires alternating roles; merge consecutive same-role entries
        merged = []
        for entry in history:
            if merged and merged[-1]['role'] == entry['role']:
                merged[-1]['parts'][0]['text'] += '\n' + entry['parts'][0]['text']
            else:
                merged.append(entry)
        return merged

    def _call_groq(self, api_key, model_name, system_prompt, history, current_message):
        """Call the Groq API (OpenAI-compatible)."""
        messages = []
        if system_prompt:
            messages.append({'role': 'system', 'content': system_prompt})

        for entry in history:
            role = 'assistant' if entry['role'] == 'model' else 'user'
            messages.append({'role': role, 'content': entry['parts'][0]['text']})

        messages.append({'role': 'user', 'content': current_message})

        payload = {
            'model': model_name,
            'messages': messages,
            'temperature': 0.7,
            'max_tokens': 1024,
        }
        headers = {
            'Content-Type': 'application/json',
            'Authorization': f'Bearer {api_key}',
        }

        max_retries = 3
        for attempt in range(max_retries):
            try:
                response = requests.post(
                    GROQ_API_URL, json=payload, headers=headers, timeout=30,
                )
                if response.status_code == 429 and attempt < max_retries - 1:
                    wait = (attempt + 1) * 3
                    _logger.warning(
                        "WhatsApp AI Bot: Groq 429 rate limit, retrying in %ss (attempt %s/%s)",
                        wait, attempt + 1, max_retries,
                    )
                    time.sleep(wait)
                    continue
                response.raise_for_status()
                data = response.json()

                choices = data.get('choices', [])
                if choices:
                    return choices[0].get('message', {}).get('content', '').strip()

                _logger.warning("WhatsApp AI Bot: empty response from Groq")
                return None

            except requests.exceptions.Timeout:
                _logger.error("WhatsApp AI Bot: Groq API timeout")
                return None
            except requests.exceptions.RequestException as e:
                resp = getattr(e, 'response', None)
                body_text = resp.text[:300] if resp is not None else 'N/A'
                _logger.error("WhatsApp AI Bot: Groq API error: %s (body: %s)", e, body_text)
                return None
        return None

    def _call_gemini(self, api_key, model_name, system_prompt, history, current_message):
        """Call the Google Gemini API."""
        url = GEMINI_API_URL.format(model=model_name)

        contents = list(history)

        # Gemini requires contents to start with role 'user'
        while contents and contents[0]['role'] != 'user':
            contents.pop(0)

        # If last entry is also 'user', merge with current message instead of appending
        if contents and contents[-1]['role'] == 'user':
            contents[-1]['parts'][0]['text'] += '\n' + current_message
        else:
            contents.append({
                'role': 'user',
                'parts': [{'text': current_message}],
            })

        payload = {
            'contents': contents,
            'generationConfig': {
                'temperature': 0.7,
                'maxOutputTokens': 1024,
                'topP': 0.9,
            },
        }

        if system_prompt:
            payload['systemInstruction'] = {
                'parts': [{'text': system_prompt}],
            }

        headers = {
            'Content-Type': 'application/json',
            'x-goog-api-key': api_key,
        }

        max_retries = 3
        for attempt in range(max_retries):
            try:
                response = requests.post(
                    url,
                    json=payload,
                    headers=headers,
                    timeout=30,
                )
                if response.status_code == 429 and attempt < max_retries - 1:
                    wait = (attempt + 1) * 3  # 3s, 6s
                    _logger.warning("WhatsApp AI Bot: Gemini 429 rate limit, retrying in %ss (attempt %s/%s)",
                                    wait, attempt + 1, max_retries)
                    time.sleep(wait)
                    continue
                response.raise_for_status()
                data = response.json()

                candidates = data.get('candidates', [])
                if candidates:
                    parts = candidates[0].get('content', {}).get('parts', [])
                    if parts:
                        return parts[0].get('text', '').strip()

                _logger.warning("WhatsApp AI Bot: empty response from Gemini")
                return None

            except requests.exceptions.Timeout:
                _logger.error("WhatsApp AI Bot: Gemini API timeout")
                return "Disculpe, estoy tardando en responder. Un momento por favor."
            except requests.exceptions.RequestException as e:
                resp_text = response.text[:200] if 'response' in locals() else 'N/A'
                _logger.error("WhatsApp AI Bot: Gemini API error: %s (body: %s)", e, resp_text)
                return None
        return None

    def _post_ai_message(self, text, author_partner_id=None):
        """Post the AI response as a message in the channel."""
        kwargs = {
            'body': text,
            'message_type': 'whatsapp_message',
            'subtype_xmlid': 'mail.mt_comment',
        }
        if author_partner_id:
            kwargs['author_id'] = author_partner_id
        self.with_context(from_whatsapp_ai=True).message_post(**kwargs)

    def _notify_human_transfer(self, message_data):
        """Create a to-do activity for all configured operators."""
        customer_name = message_data.get('author_name') or 'Cliente'
        author_id = message_data.get('author_id')

        notify_users = self._get_wa_ai_notify_users()
        if not notify_users:
            _logger.warning("WhatsApp AI Bot: no users found for transfer activity")
            return

        # Find the CRM lead for this channel, or fall back to the customer partner
        lead = self.env['crm.lead'].sudo().search([
            ('description', 'ilike', f'whatsapp_channel_{self.id}'),
        ], limit=1)
        target = lead or (self.env['res.partner'].sudo().browse(author_id) if author_id else None)

        if not target:
            _logger.warning("WhatsApp AI Bot: no target record for transfer activity")
            return

        for user in notify_users:
            target.sudo().activity_schedule(
                act_type_xmlid='mail.mail_activity_data_todo',
                summary=f'WhatsApp: {customer_name} pidió hablar con un humano',
                note=f'El cliente <b>{customer_name}</b> solicitó ser atendido por un operador. '
                     f'El bot de IA fue desactivado en el canal de WhatsApp.',
                user_id=user.id,
            )
        _logger.info(
            "WhatsApp AI Bot: transfer activity created for %s users on %s (channel %s)",
            len(notify_users), target._name, self.id,
        )

    def _maybe_create_lead_from_data(self, message_data, text):
        """Create a CRM lead for the first interaction in this channel."""
        existing = self.env['crm.lead'].sudo().search([
            ('description', 'ilike', f'whatsapp_channel_{self.id}'),
        ], limit=1)
        if existing:
            return

        author_id = message_data.get('author_id')
        self.env['crm.lead'].sudo().create({
            'name': f"WhatsApp: {message_data.get('author_name') or 'Nuevo contacto'}",
            'partner_id': author_id or False,
            'contact_name': message_data.get('author_name', ''),
            'email_from': message_data.get('author_email', ''),
            'phone': message_data.get('author_phone', ''),
            'description': f"Primer mensaje por WhatsApp:\n\n{text}\n\n[whatsapp_channel_{self.id}]",
            'type': 'lead',
        })
        _logger.info("WhatsApp AI Bot: created CRM lead for channel %s", self.id)

    def _cron_reactivate_wa_ai_bot(self):
        """Reactivate AI bot on channels that have been inactive for the configured time."""
        ICP = self.env['ir.config_parameter'].sudo()
        hours = int(ICP.get_param('whatsapp_ai_bot.reactivation_hours', '24'))
        if hours <= 0:
            return
        threshold = Datetime.now() - datetime.timedelta(hours=hours)
        channels = self.env['discuss.channel'].sudo().search([
            ('channel_type', '=', 'whatsapp'),
            ('wa_ai_active', '=', False),
            ('wa_ai_deactivated_at', '<=', threshold),
        ])
        if channels:
            channels.write({'wa_ai_active': True, 'wa_ai_deactivated_at': False})
            _logger.info(
                "WhatsApp AI Bot: reactivated bot on %s channel(s)", len(channels)
            )
