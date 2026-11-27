import io
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any

from enrolhq.resources.look_and_feel import FONT_SLOTS
from fontTools.ttLib import TTFont, TTLibError
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from ..api import App, choices
from ..changes import APPLY, change, finish
from .names import same

NAME_LIMIT = 50
FONT_BYTES_LIMIT = 5_000_000
SIGNATURES = {
    b"wOFF": "woff",
    b"wOF2": "woff2",
    b"\x00\x01\x00\x00": "ttf",
    b"true": "ttf",
    b"OTTO": "otf",
}
WEB = ("woff", "woff2")
NO_REMOVAL = "A font cannot be removed from the library with these tools, so check the name."
LICENCE = "Check that the school holds a web licence for this font before it goes live."


def read_font(location: str) -> tuple[str, str, bytes]:
    path = Path(location).expanduser()
    if not path.is_file():
        raise ToolError(f"No file at {location}.")
    try:
        size = path.stat().st_size
        if size > FONT_BYTES_LIMIT:
            raise ToolError(
                f"{path.name} is {size // 1000} KB. Keep fonts under {FONT_BYTES_LIMIT // 1000} KB."
            )
        data = path.read_bytes()
    except OSError as exc:
        raise ToolError(f"{path.name} could not be read ({exc.strerror or exc}).") from exc
    kind = SIGNATURES.get(data[:4])
    if kind is None:
        raise ToolError(
            f"{path.name} is not a TTF, OTF, WOFF or WOFF2 font. A font collection (.ttc) "
            "has to be split into single fonts first."
        )
    return kind, path.name, data


UNREADABLE = (TTLibError, ValueError, KeyError, AssertionError, OSError, EOFError)


def converted(name: str, data: bytes, flavor: str) -> bytes:
    try:
        font = TTFont(io.BytesIO(data))
        font.flavor = flavor
        output = io.BytesIO()
        font.save(output)
    except UNREADABLE as exc:
        raise ToolError(f"{name} could not be read as a font ({exc}).") from exc
    return output.getvalue()


def identity(name: str, data: bytes) -> tuple[str | None, str | None, int]:
    try:
        font = TTFont(io.BytesIO(data))
        names = font["name"]
        return names.getDebugName(1), names.getDebugName(2), len(font.getGlyphOrder())
    except UNREADABLE as exc:
        raise ToolError(f"{name} could not be read as a font ({exc}).") from exc


def web_files(files: list[str]) -> dict[str, tuple[bytes, str]]:
    if not 1 <= len(files) <= 2:
        raise ToolError("Pass one font file, or the WOFF and WOFF2 pair.")
    given = [read_font(location) for location in files]
    kinds = [kind for kind, _, _ in given]
    if len(given) == 2 and sorted(kinds) != ["woff", "woff2"]:
        raise ToolError("Two files must be the WOFF and the WOFF2 of the same font.")
    by_kind = {kind: (data, name) for kind, name, data in given}
    if len(given) == 2:
        first, second = (identity(name, data) for _, name, data in given)
        if first != second:
            raise ToolError(
                f"{given[0][1]} and {given[1][1]} are not the same font: one is "
                f"{first[0]} {first[1]} with {first[2]} glyphs, the other {second[0]} "
                f"{second[1]} with {second[2]}."
            )
    _, source_name, source = given[0]
    result = {}
    for flavor in WEB:
        if flavor in by_kind:
            data, name = by_kind[flavor]
            result[flavor] = (data, f"{name}, {max(len(data) // 1000, 1)} KB")
            continue
        data = converted(source_name, source, flavor)
        result[flavor] = (data, f"made from {source_name}, {max(len(data) // 1000, 1)} KB")
    return result


def upload_font(
    app: App, name: str, files: list[str], use_for: list[str] | None, apply: bool
) -> dict[str, Any]:
    client = app.client
    name = name.strip()
    if not name or len(name) > NAME_LIMIT:
        raise ToolError(f"A font name is 1 to {NAME_LIMIT} characters.")
    slots = list(dict.fromkeys(use_for or []))
    unknown = [slot for slot in slots if slot not in FONT_SLOTS]
    if unknown:
        raise ToolError(f"No font slot {unknown[0]!r}. Slots: {choices(FONT_SLOTS)}.")
    look = client.look_and_feel.get()
    library = {font.get("id"): font.get("name") for font in look.get("font_library") or []}
    if any(same(name, existing) for existing in library.values()):
        raise ToolError(
            f"A font called {name!r} is already in the library. Put it to use with "
            "enrolhq_update_branding, or upload this one under another name."
        )
    web = web_files(files)
    current = look.get("fonts") or {}
    changes = change("font_library", None, name)
    for slot in slots:
        changes += change(f"fonts.{slot}", library.get(current.get(slot)), name)
    uploaded: dict[str, Any] = {}

    def upload() -> None:
        uploaded.update(client.look_and_feel.upload_font(name, web["woff"][0], web["woff2"][0]))

    steps: list[Callable[[], Any]] = [upload]
    if slots:
        steps.append(lambda: client.look_and_feel.set_fonts(**dict.fromkeys(slots, uploaded["id"])))
    return finish(
        app,
        tool="enrolhq_upload_font",
        changes=changes,
        apply=apply,
        extra={
            "font": name,
            "files": {flavor: described for flavor, (_, described) in web.items()},
            "permanent": NO_REMOVAL,
            "licence": LICENCE,
        },
        write=steps,
    )


def register(add: Callable[..., None], app: App) -> None:
    def enrolhq_upload_font(
        name: Annotated[
            str,
            Field(description="The name the font gets in the library, such as Brandon Bold."),
        ],
        files: Annotated[
            list[str],
            Field(
                description="The full path of one font file on this computer (TTF, OTF, WOFF "
                "or WOFF2), or of the WOFF and WOFF2 pair. One weight or style per upload."
            ),
        ],
        use_for: Annotated[
            list[str] | None,
            Field(
                description="Font slots to put the font in straight away: light, regular, "
                "medium, bold or brand. Leave out to only add it to the library."
            ),
        ] = None,
        apply: APPLY = False,
    ) -> dict[str, Any]:
        return upload_font(app, name, files, use_for, apply)

    add(enrolhq_upload_font, read_only=False)
