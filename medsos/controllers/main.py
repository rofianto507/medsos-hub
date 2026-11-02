import logging

from odoo import http
from odoo.exceptions import UserError
from odoo.http import request

from ..services.base import MedsosApiError

_logger = logging.getLogger(__name__)


class MedsosOAuthController(http.Controller):

    @http.route('/medsos/oauth/<string:platform_code>/callback', type='http', auth='user',
                methods=['GET'], sitemap=False)
    def oauth_callback(self, platform_code, state=None, code=None, error=None,
                       error_description=None, **kwargs):
        """Return point of the platform login dialog (see medsos.connect.wizard)."""
        Wizard = request.env['medsos.connect.wizard'].sudo()
        wizard = Wizard.search([
            ('oauth_state', '=', state),
            ('create_uid', '=', request.env.uid),
            ('platform_id.code', '=', platform_code),
        ], limit=1) if state else Wizard
        if not wizard:
            return request.make_response(
                request.env._('This connection request has expired or is not yours. Start again '
                              'from Medsos > Accounts > "Connect Account" button.'),
                headers=[('Content-Type', 'text/plain; charset=utf-8')], status=400)
        wizard = wizard.with_user(request.env.user)  # the code exchange runs as the user
        wizard.sudo().oauth_state = False  # a state can be used only once
        if error or not code:
            wizard.error_message = error_description or error or request.env._(
                'The platform did not return an authorization code.')
        else:
            try:
                wizard._oauth_finish(code)
            except (MedsosApiError, UserError) as e:
                _logger.info('Medsos: OAuth connection failed: %s', e)
                wizard.error_message = str(e)
        action = request.env.ref('medsos.action_medsos_connect_wizard_select')
        return request.redirect(f'/odoo/action-{action.id}/{wizard.id}')
