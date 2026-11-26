import re
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, Any

from enrolhq.files import sniff_image_type
from enrolhq.resources.campuses import IMAGE_SLOTS
from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from ..api import App, choices, find_campus
from ..changes import finish
from .settings import APPLY

IMAGE_BYTES_LIMIT = 4_000_000
COPIED = (
    "educational_institution_type",
    "from_email",
    "bcc_email",
    "reply_to_staff",
    "registrar_title",
    "principal_title",
    "staff_with_access",
    "available_attendance_types",
)


def slug_for(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")


def add_campus(
    app: App,
    name: str,
    street_address: str,
    suburb: str,
    state: str,
    postcode: str,
    telephone: str | None,
    email: str | None,
    website: str | None,
    apply: bool,
) -> dict[str, Any]:
    client = app.client
    name = name.strip()
    slug = slug_for(name)
    if not slug:
        raise ToolError("Give the campus a name.")
    campuses = list(client.campuses.list())
    for row in campuses:
        if name.lower() == str(row.get("name") or "").lower() or slug == row.get("slug"):
            raise ToolError(
                f"A campus called {row.get('name')!r} already exists. "
                "Change it with enrolhq_update_campus."
            )
    template = client.campuses.get(find_campus(app, None)["id"])
    country = ((template.get("residential_address") or {}).get("country") or {}).get("alpha_2_code")
    body: dict[str, Any] = {
        "name": name,
        "slug": slug,
        "is_default": False,
        "telephone": template.get("telephone") if telephone is None else telephone,
        "email": template.get("email") if email is None else email,
        "website": template.get("website") if website is None else website,
        "residential_address": {
            "apartment": "",
            "street_address": street_address,
            "city": "",
            "suburb": suburb,
            "state": state,
            "postcode": postcode,
            "country": {"alpha_2_code": country},
        },
        "cms_images": {},
        **{key: template[key] for key in COPIED if key in template},
    }
    shown = {
        "name": name,
        "telephone": body["telephone"],
        "email": body["email"],
        "website": body["website"],
        "address": ", ".join(part for part in (street_address, suburb, state, postcode) if part),
        "staff_with_access": f"{len(body.get('staff_with_access') or [])} staff",
    }
    return finish(
        app,
        tool="enrolhq_add_campus",
        changes=[{"field": key, "from": None, "to": value} for key, value in shown.items()],
        apply=apply,
        extra={
            "campus": name,
            "copied_from": template.get("name"),
            "images": f"Copied from {template.get('name')} when the campus is created.",
        },
        write=lambda: client.campuses.create(body),
    )


def read_image(slot: str, location: str) -> tuple[Path, int]:
    path = Path(location).expanduser()
    if not path.is_file():
        raise ToolError(f"{slot}: no file at {location}.")
    data = path.read_bytes()
    if sniff_image_type(data) is None:
        raise ToolError(
            f"{slot}: {path.name} is not a PNG, JPEG, WebP, BMP or TIFF image. "
            "Convert SVG, ICO and GIF to PNG first."
        )
    if len(data) > IMAGE_BYTES_LIMIT:
        raise ToolError(
            f"{slot}: {path.name} is {len(data) // 1000} KB. Keep images under "
            f"{IMAGE_BYTES_LIMIT // 1000} KB."
        )
    return path, len(data)


def set_campus_images(
    app: App,
    images: dict[str, str | None],
    campus: str | None,
    all_campuses: bool,
    apply: bool,
) -> dict[str, Any]:
    client = app.client
    if not images:
        raise ToolError("Pass at least one image slot.")
    unknown = sorted(set(images) - set(IMAGE_SLOTS))
    if unknown:
        raise ToolError(f"Unknown image slot {unknown[0]!r}. Slots: {choices(IMAGE_SLOTS)}.")
    if all_campuses and campus is not None:
        raise ToolError("Name one campus or set all_campuses, not both.")
    files: dict[str, Path | None] = {}
    described: dict[str, str | None] = {}
    for slot, location in images.items():
        if location is None:
            files[slot] = None
            described[slot] = None
            continue
        path, size = read_image(slot, location)
        files[slot] = path
        described[slot] = f"{path.name} ({max(size // 1000, 1)} KB)"
    rows = list(client.campuses.list()) if all_campuses else [find_campus(app, campus)]
    before = [client.campuses.get(row["id"]) for row in rows]
    changes = []
    for row in before:
        current = row.get("cms_images") or {}
        for slot in images:
            if current.get(slot) or described[slot]:
                changes.append(
                    {
                        "field": f"{row.get('name')}: {slot}",
                        "from": "an image" if current.get(slot) else None,
                        "to": described[slot],
                    }
                )

    def write() -> None:
        for row in before:
            client.campuses.set_images(row["id"], **{k: v for k, v in files.items()})

    return finish(
        app,
        tool="enrolhq_set_campus_images",
        changes=changes,
        apply=apply,
        snapshot=before,
        extra={
            "campuses": [row.get("name") for row in before],
            "recommended": {slot: IMAGE_SLOTS[slot] for slot in images},
        },
        write=write,
    )


def register(add: Callable[..., None], app: App) -> None:
    def enrolhq_add_campus(
        name: Annotated[str, Field(description="The campus name, such as Senior Campus.")],
        street_address: Annotated[str, Field(description="Street address of the campus.")],
        suburb: Annotated[str, Field(description="Suburb or town.")],
        state: Annotated[str, Field(description="State or region, such as NSW.")],
        postcode: Annotated[str, Field(description="Postcode.")],
        telephone: Annotated[
            str | None,
            Field(description="Phone number, 15 characters at most. Default: the main campus's."),
        ] = None,
        email: Annotated[
            str | None, Field(description="Enquiries email. Default: the main campus's.")
        ] = None,
        website: Annotated[
            str | None, Field(description="Website address. Default: the main campus's.")
        ] = None,
        apply: APPLY = False,
    ) -> dict[str, Any]:
        return add_campus(
            app, name, street_address, suburb, state, postcode, telephone, email, website, apply
        )

    def enrolhq_set_campus_images(
        images: Annotated[
            dict[str, str | None],
            Field(
                description="Image slot to the full path of an image file on this computer, "
                'for example {"logo_dark": "/Users/me/school/logo.png"}. Null clears a slot.'
            ),
        ],
        campus: Annotated[
            str | None,
            Field(description="Campus name. Without it the main campus is changed."),
        ] = None,
        all_campuses: Annotated[
            bool, Field(description="True puts the same images on every campus.")
        ] = False,
        apply: APPLY = False,
    ) -> dict[str, Any]:
        return set_campus_images(app, images, campus, all_campuses, apply)

    add(enrolhq_add_campus, read_only=False)
    add(enrolhq_set_campus_images, read_only=False)
