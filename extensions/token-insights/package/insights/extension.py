"""WorkSwarm V2 extension. The host owns the navigation and main view."""
from pathlib import Path
from jiuwenswarm.extensions_v2.webui.models import (
    RenderNode, RenderTarget, UiActionOutput, UiRenderInput,
)
from .transport import UsageChannel
from .usage import Report

PACKAGE = 'webui.token-insights'
MENU = 'application.menu'
PAGE = 'application.menu.main'
INSTANCE = 'insights'
TITLE = {'zh': 'Token 消耗看板', 'en': 'Token Insights'}


class TokenInsights:
    def __init__(self):
        self.channel = None

    def register(self, registrar):
        for event in ('ui.ready', 'ui.click'):
            registrar.register_event_handler(event, self.on_ui, {'target.package_id': PACKAGE})

    async def on_ui(self, event, ops, next_handler):
        req = event.event_input
        slot = req.target.slot_id
        if slot not in (MENU, PAGE):
            return await next_handler(event)
        if req.payload.get('action_id') == 'open':
            # The rail mounts the matching .main instance and sends ui.ready.
            return UiActionOutput(accepted=True, status='accepted')
        if slot == MENU:
            root = RenderNode('Button', {
                'value': {'zh': 'Token', 'en': 'Tokens'},
                'icon': 'chart-column', 'type': 'text', 'aria-label': TITLE,
            }, events={'ui.click': {'id': 'open'}})
        else:
            page = await ops.ui.asset_url('index.html')
            if not self.channel:
                home = Path.home() / '.jiuwenswarm'
                report = Report(home, home / 'extension' / 'token-insights' / 'categories.json')
                self.channel = UsageChannel(self, report)
            root = RenderNode('Iframe', {'title': TITLE, 'src': page + self.channel.fragment})
        await ops.ui.render(UiRenderInput(
            target=RenderTarget(session_id='', slot_id=slot, package_id=PACKAGE,
                                instance_key=INSTANCE, scope='application'),
            root=root,
        ))
        return UiActionOutput(accepted=True, status='rendered')


def create_extension():
    return TokenInsights()

