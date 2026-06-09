# -*- coding: utf-8 -*-
import logging

from odoo import models
from odoo.fields import Datetime

_logger = logging.getLogger(__name__)


class WhatsappMessage(models.Model):
    _inherit = 'whatsapp.message'

    def _post_message_in_active_channel(self):
        """Deactivate the AI bot BEFORE the template is posted to the active channel.

        This ensures _notify_thread sees wa_ai_active=False and skips AI processing,
        regardless of test_mode or author_id resolution (sudo makes author=Administrator).
        """
        if self.wa_template_id:
            channel = self.wa_account_id._find_active_channel(self.mobile_number_formatted)
            if channel and channel.wa_ai_active:
                channel.sudo().write({
                    'wa_ai_active': False,
                    'wa_ai_deactivated_at': Datetime.now(),
                })
                _logger.info(
                    "WhatsApp AI Bot: deactivated on channel %s (outbound template '%s' sent)",
                    channel.id, self.wa_template_id.name,
                )
        return super()._post_message_in_active_channel()
