import functools
import re
from collections.abc import Callable, Iterable
from typing import Any
from urllib.parse import urlsplit

from enrolhq import (
    AuthenticationError,
    EnrolHQClient,
    EnrolHQError,
    ForbiddenError,
    NotFoundError,
    RateLimitError,
    ValidationError,
)
from mcp.server.mcpserver.exceptions import ToolError

from .config import Settings, value

UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.IGNORECASE)

LOCAL_HOSTS = {"localhost", "127.0.0.1"}
HOST = re.compile(r"^[a-z0-9]([a-z0-9.-]*[a-z0-9])?$", re.IGNORECASE)

NOT_CONNECTED = (
    "EnrolHQ is not connected. Set ENROLHQ_BASE_URL (for example "
    "https://yourschool.enrolhq.com.au) and ENROLHQ_API_TOKEN in this server's settings, "
    "in the extension's settings in Claude, or in the file named by ENROLHQ_MCP_ENV_FILE."
)


def api_address(text: str) -> str:
    address = text.strip()
    if address and "://" not in address:
        address = f"https://{address}"
    parts = urlsplit(address)
    if parts.netloc and "/api/" not in parts.path:
        return f"{parts.scheme}://{parts.netloc}/api/v2/"
    return address


def usable_address(base_url: str) -> bool:
    parts = urlsplit(base_url)
    local = parts.scheme == "http" and parts.hostname in LOCAL_HOSTS
    named = bool(HOST.match(parts.hostname or ""))
    return named and (parts.scheme == "https" or local) and "/api/" in parts.path


class App:
    def __init__(self, settings: Settings, client: EnrolHQClient | None = None) -> None:
        self.settings = settings
        self._client = client

    @property
    def client(self) -> EnrolHQClient:
        if self._client is None:
            base_url = api_address(value("ENROLHQ_BASE_URL"))
            api_token = value("ENROLHQ_API_TOKEN")
            if not api_token or not usable_address(base_url):
                raise ToolError(NOT_CONNECTED)
            self._client = EnrolHQClient(base_url=base_url, api_token=api_token)
        return self._client

    @property
    def host(self) -> str:
        return urlsplit(self.client.base_url).netloc


def translate_errors(fn: Callable[..., Any]) -> Callable[..., Any]:
    @functools.wraps(fn)
    def wrapper(*args: Any, **kwargs: Any) -> Any:
        try:
            return fn(*args, **kwargs)
        except ToolError:
            raise
        except ValidationError as exc:
            raise ToolError(
                f"EnrolHQ rejected the values: {exc.detail}. Nothing was saved."
            ) from exc
        except ForbiddenError as exc:
            raise ToolError(
                "EnrolHQ refused. The API token's user lacks permission for this, "
                "or the feature is switched off for this school."
            ) from exc
        except NotFoundError as exc:
            raise ToolError(
                "EnrolHQ could not find that record. Check the name with enrolhq_get_setup."
            ) from exc
        except RateLimitError as exc:
            raise ToolError(
                "EnrolHQ is limiting requests from this connection. Wait a minute, then try again."
            ) from exc
        except AuthenticationError as exc:
            raise ToolError(
                "EnrolHQ did not accept the API token. Check that ENROLHQ_BASE_URL is the "
                "school's own address and that the token is current."
            ) from exc
        except EnrolHQError as exc:
            raise ToolError(f"The EnrolHQ request failed: {exc}") from exc
        except (ValueError, KeyError, LookupError) as exc:
            raise ToolError(str(exc).strip("'\"")) from exc

    return wrapper


def is_scalar(value: Any) -> bool:
    return value is None or isinstance(value, (str, int, float, bool))


def choices(items: Iterable[Any]) -> str:
    return ", ".join(sorted(str(item) for item in items if item not in (None, "")))


def pick(items: list[dict[str, Any]], wanted: str, *, key: str, what: str) -> dict[str, Any]:
    needle = wanted.strip().lower()
    for item in items:
        if str(item.get(key) or "").strip().lower() == needle:
            return item
    raise ToolError(f"No {what} called {wanted!r}. Choices: {choices(i.get(key) for i in items)}.")


def find_campus(app: App, name: str | None) -> dict[str, Any]:
    campuses = list(app.client.campuses.list())
    if not campuses:
        raise ToolError("This school has no campuses yet.")
    if name is None:
        return next((c for c in campuses if c.get("is_default")), campuses[0])
    if UUID.match(name.strip()):
        return pick(campuses, name, key="id", what="campus")
    return pick(campuses, name, key="name", what="campus")


def find_form(app: App, form: str) -> dict[str, Any]:
    wanted = form.strip()
    forms = list(app.client.forms.list(page_size=1000))
    needle = wanted.lower()
    for row in forms:
        if needle in (
            str(row.get("id") or "").lower(),
            str(row.get("title") or "").lower(),
            str(row.get("form_slug") or "").lower(),
        ):
            return row
    raise ToolError(
        f"No form called {form!r}. Forms: {choices(row.get('title') for row in forms)}."
    )


def custom_form(app: App, form: str) -> dict[str, Any]:
    row = find_form(app, form)
    if row.get("kind") not in (None, "CUSTOM"):
        raise ToolError(
            f"{row.get('title')!r} is a built-in form. Only custom forms have steps "
            "that can be edited here."
        )
    return row


def grade_label(row: dict[str, Any]) -> str:
    return str(row.get("label") or row.get("default_label") or row.get("entry_grade"))
