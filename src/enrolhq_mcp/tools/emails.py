from typing import Annotated, Any

from mcp.server.mcpserver.exceptions import ToolError
from pydantic import Field

from ..api import App
from ..changes import change, diff, finish
from .names import GroupStep, Names, group_note, recipient_code, recipient_label, same
from .read import template_view
from .settings import APPLY

EMPTY = (None, [], "")


def created(view: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for key, value in view.items():
        if value not in EMPTY:
            rows += change(key, None, value)
    return rows


def save_email_template(
    app: App,
    name: str,
    subject: str | None,
    body_html: str | None,
    recipient: str | None,
    group: str | None,
    from_email: str | None,
    signature: str | None,
    staff_recipients: list[str] | None,
    marketing: bool,
    new_name: str | None,
    apply: bool,
) -> dict[str, Any]:
    client = app.client
    names = Names(app)
    code = recipient_code(recipient) if recipient else None
    patch: dict[str, Any] = {}
    if new_name is not None:
        patch["name"] = new_name.strip()
    if subject is not None:
        patch["subject_template"] = subject
    if body_html is not None:
        patch["html_template"] = body_html
    if from_email is not None:
        patch["from_email"] = from_email.strip()
    if staff_recipients is not None:
        patch["staff_recipients"] = staff_recipients
    if group is not None:
        if not group.strip():
            raise ToolError("An email template must be in a group. Name the group to move it to.")
        patch["group"] = names.group_id(names.template_groups, group)
    if signature is not None:
        patch["signature"] = (
            names.id_for(names.signatures, signature, "email signature")
            if signature.strip()
            else None
        )
    named = [row for row in names.templates if same(name, row.get("name"))]
    live = [row for row in named if not row.get("is_archived")]
    rows = [row for row in live if code in (None, row.get("recipient_type"))]
    if named and not live:
        raise ToolError(
            f"{named[0].get('name')!r} is archived. Bring it back in EnrolHQ before changing it."
        )
    if live and not rows:
        versions = ", ".join(recipient_label(row.get("recipient_type")) for row in live)
        raise ToolError(
            f"{live[0].get('name')!r} has no {recipient_label(code)} version. Its versions: "
            f"{versions}. Leave recipient out to change every version, or use a new name for "
            "a new template."
        )
    if not rows:
        if subject is None or body_html is None or new_name is not None:
            who = f" for {recipient_label(code)}" if code else ""
            raise ToolError(
                f"No email template called {name!r}{who}. To create it, pass subject and "
                "body_html. Read the email_templates area for the names."
            )
        code = code or "CARERS"
        body = {
            "name": name.strip(),
            "kind": "MARKETING" if marketing else "CUSTOM",
            "recipient_type": code,
            "group": patch.get("group")
            or names.group_id(names.template_groups, "Marketing" if marketing else "Custom"),
            "subject_template": subject,
            "html_template": body_html,
            "from_email": patch.get("from_email", ""),
            "staff_recipients": staff_recipients or [],
            "staff_reply_to_type": "PRIMARY_CARER" if code == "STAFF" else "",
            "attachments": [],
            "signature": patch.get("signature"),
            "is_base_render_needed": True,
            "is_single_email_per_recipient": False,
        }
        view = {**template_view(names, body), "recipient": recipient_label(code)}
        group_step = GroupStep(body, client.email_templates.ensure_group)
        return finish(
            app,
            tool="enrolhq_save_email_template",
            changes=created(view),
            apply=apply,
            extra={
                "template": body["name"],
                "action": "create",
                "kind": body["kind"],
                **group_note(body),
            },
            write=[
                *group_step.steps(),
                lambda: client.email_templates.create(group_step.fill(body)),
            ],
        )
    if not patch:
        raise ToolError("Pass at least one thing to change, such as subject or body_html.")
    currents = [client.email_templates.get(row["id"]) for row in rows]
    changes: list[dict[str, Any]] = []
    for current in currents:
        label = recipient_label(current.get("recipient_type"))
        for row in diff(template_view(names, current), template_view(names, {**current, **patch})):
            field = f"{label}: {row['field']}" if len(currents) > 1 else row["field"]
            changes.append({**row, "field": field})
    group_step = GroupStep(patch, client.email_templates.ensure_group)
    return finish(
        app,
        tool="enrolhq_save_email_template",
        changes=changes,
        apply=apply,
        snapshot=currents,
        extra={
            "template": currents[0].get("name"),
            "action": "update",
            "recipients": [recipient_label(row.get("recipient_type")) for row in currents],
            **group_note(patch),
        },
        write=[
            *group_step.steps(),
            *[
                lambda current=current: client.email_templates.update(
                    current["id"], group_step.fill({**current, **patch})
                )
                for current in currents
            ],
        ],
    )


def save_email_signature(
    app: App, name: str, body_html: str | None, new_name: str | None, apply: bool
) -> dict[str, Any]:
    client = app.client
    row = next(
        (row for row in client.email_templates.signatures() if same(name, row.get("name"))), None
    )
    if row is None:
        if not body_html or new_name is not None:
            raise ToolError(f"No email signature called {name!r}. To create it, pass body_html.")
        return finish(
            app,
            tool="enrolhq_save_email_signature",
            changes=created({"signature": name.strip(), "body_html": body_html}),
            apply=apply,
            extra={"signature": name.strip(), "action": "create"},
            write=lambda: client.email_templates.create_signature(name.strip(), body_html),
        )
    current = client.email_templates.get_signature(row["id"])
    title = (new_name if new_name is not None else str(current.get("name"))).strip()
    body = current.get("html_template") if body_html is None else body_html
    changes = change("name", current.get("name"), title)
    changes += change("body_html", current.get("html_template"), body)
    return finish(
        app,
        tool="enrolhq_save_email_signature",
        changes=changes,
        apply=apply,
        snapshot=current,
        extra={"signature": title, "action": "update"},
        write=lambda: client.email_templates.update_signature(row["id"], title, body),
    )


def register(add: Any, app: App) -> None:
    def enrolhq_save_email_template(
        name: Annotated[
            str, Field(description="The template's name, as email_templates lists it.")
        ],
        subject: Annotated[
            str | None, Field(description="The subject line. Merge tags are allowed.")
        ] = None,
        body_html: Annotated[
            str | None,
            Field(description="The email body as HTML, with merge tags. Replaces the whole body."),
        ] = None,
        recipient: Annotated[
            str | None,
            Field(
                description="Primary Carer, Secondary Carers, All Carers, Staff or Payer. On an "
                "existing template it picks one version; without it every version with this "
                "name is changed. A new template defaults to All Carers."
            ),
        ] = None,
        group: Annotated[
            str | None,
            Field(
                description="The template group's name. A group that does not exist is "
                "created. A new template goes in Custom, or Marketing for a marketing email."
            ),
        ] = None,
        from_email: Annotated[
            str | None,
            Field(description="Sender address. An empty string uses the campus's sender."),
        ] = None,
        signature: Annotated[
            str | None,
            Field(description="An email signature's name. An empty string removes it."),
        ] = None,
        staff_recipients: Annotated[
            list[str] | None,
            Field(description="For a Staff template: the addresses it goes to."),
        ] = None,
        marketing: Annotated[
            bool,
            Field(
                description="For a new template: make it a marketing email, which carers can "
                "unsubscribe from."
            ),
        ] = False,
        new_name: Annotated[
            str | None, Field(description="Rename an existing template to this.")
        ] = None,
        apply: APPLY = False,
    ) -> dict[str, Any]:
        return save_email_template(
            app,
            name,
            subject,
            body_html,
            recipient,
            group,
            from_email,
            signature,
            staff_recipients,
            marketing,
            new_name,
            apply,
        )

    def enrolhq_save_email_signature(
        name: Annotated[str, Field(description="The signature's name, such as Registrar.")],
        body_html: Annotated[
            str | None,
            Field(description="The signature as HTML, with merge tags. Replaces the whole body."),
        ] = None,
        new_name: Annotated[
            str | None, Field(description="Rename an existing signature to this.")
        ] = None,
        apply: APPLY = False,
    ) -> dict[str, Any]:
        return save_email_signature(app, name, body_html, new_name, apply)

    add(enrolhq_save_email_template, read_only=False)
    add(enrolhq_save_email_signature, read_only=False)
