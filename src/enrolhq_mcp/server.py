from collections.abc import Callable
from typing import Any

from mcp.server import MCPServer
from mcp.types import ToolAnnotations

from .api import App, translate_errors
from .texts import INSTRUCTIONS, TOOLS
from .tools import (
    automations,
    bookings,
    campuses,
    emails,
    events,
    fonts,
    forms,
    interviews,
    journey,
    read,
    review_sheet,
    scripts,
    settings,
)

VERSION = "0.3.0"


def build_server(app: App) -> MCPServer:
    server = MCPServer(
        "enrolhq-setup",
        title="EnrolHQ Setup",
        instructions=INSTRUCTIONS,
        version=VERSION,
    )

    def add(fn: Callable[..., Any], *, read_only: bool) -> None:
        text = TOOLS[fn.__name__]
        server.tool(
            name=fn.__name__,
            title=text.title,
            description=text.description,
            annotations=ToolAnnotations(
                title=text.title,
                read_only_hint=read_only,
                destructive_hint=not read_only,
                idempotent_hint=True,
                open_world_hint=False,
            ),
        )(translate_errors(fn))

    read.register(add, app)
    settings.register(add, app)
    campuses.register(add, app)
    events.register(add, app)
    forms.register(add, app)
    emails.register(add, app)
    automations.register(add, app)
    journey.register(add, app)
    interviews.register(add, app)
    review_sheet.register(add, app)
    bookings.register(add, app)
    fonts.register(add, app)
    scripts.register(add, app)
    return server
