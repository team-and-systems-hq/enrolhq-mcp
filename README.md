# EnrolHQ Setup for Claude

A local MCP server that lets Claude set up an EnrolHQ school: school details, branding, page wording, year levels, form fields, events and custom forms. It is phase 0 of the EnrolHQ MCP plan, built for the EnrolHQ team to onboard new schools faster.

It runs on your own computer, inside the Claude desktop app or Claude Code, and talks to one school through that school's API token. It does not read student or family records.

## Use it only on demo and new schools

The API token is a superuser's, and it sits in a settings file on your computer. Keep this tool to demo and to new schools that hold no family data yet. Live schools wait for the hosted server, where each person signs in as themselves.

Two switches keep mistakes small:

- **Every change is a preview first.** A change tool returns the differences and saves nothing until Claude calls it again with `apply` set to true.
- **Saving is off unless you turn it on.** Without `ENROLHQ_MCP_ALLOW_APPLY=yes`, the tools can read and preview but never save.

## Install

Needs [uv](https://docs.astral.sh/uv/) and Python 3.11 or later.

```bash
git clone git@github.com:team-and-systems-hq/enrolhq-mcp.git
cd enrolhq-mcp
uv sync
```

The server is then at `.venv/bin/enrolhq-mcp`. Use its full path below.

## Settings

| Setting | Value |
| --- | --- |
| `ENROLHQ_BASE_URL` | The school's own EnrolHQ address with `/api/v2/`, for example `https://newschool.enrolhq.com.au/api/v2/` |
| `ENROLHQ_API_TOKEN` | A superuser's API token for that school: profile icon, then API Token |
| `ENROLHQ_MCP_ALLOW_APPLY` | `yes` to allow saving. Leave it out for a read-and-preview connection |
| `ENROLHQ_MCP_DATA_DIR` | Where the change record is kept. Default: `~/.enrolhq-mcp` |

The server reads only these settings. It never picks up a stray `.env` file, so it cannot use another school's token by accident.

To keep the token out of the Claude config, put the settings in a file and name it with `ENROLHQ_MCP_ENV_FILE`:

```bash
mkdir -p ~/.enrolhq-mcp
printf 'ENROLHQ_BASE_URL=https://newschool.enrolhq.com.au/api/v2/\nENROLHQ_API_TOKEN=\n' > ~/.enrolhq-mcp/newschool.env
chmod 600 ~/.enrolhq-mcp/newschool.env
```

Paste the token after `ENROLHQ_API_TOKEN=`, then connect with only the file's path: `--env ENROLHQ_MCP_ENV_FILE=$HOME/.enrolhq-mcp/newschool.env`. A setting given directly wins over the file. Add `ENROLHQ_MCP_ALLOW_APPLY=yes` to the file to allow saving.

Use the address the school's dashboard actually runs on. Demo is `https://demo.enrolhq.net.au/api/v2/`; the `.com.au` address redirects, and a redirected request loses its token.

## Connect it to the Claude desktop app

Open Settings, Developer, Edit Config, and add one entry per school:

```json
{
  "mcpServers": {
    "enrolhq-newschool": {
      "command": "/full/path/to/enrolhq-mcp/.venv/bin/enrolhq-mcp",
      "env": {
        "ENROLHQ_BASE_URL": "https://newschool.enrolhq.com.au/api/v2/",
        "ENROLHQ_API_TOKEN": "the-api-token",
        "ENROLHQ_MCP_ALLOW_APPLY": "yes"
      }
    }
  }
}
```

Quit and reopen the app. To work on another school, add a second entry with its own name, address and token. Name each entry after its school so it is clear which one Claude is using.

## Connect it to Claude Code

```bash
claude mcp add enrolhq-newschool --scope user \
  --env ENROLHQ_BASE_URL=https://newschool.enrolhq.com.au/api/v2/ \
  --env ENROLHQ_API_TOKEN=the-api-token \
  --env ENROLHQ_MCP_ALLOW_APPLY=yes \
  -- /full/path/to/enrolhq-mcp/.venv/bin/enrolhq-mcp
```

## What to ask

- "Which school are you connected to, and can you save changes?"
- "Set the brand colours to #0B2341 and #8B7347."
- "This school runs Years 9 to 13. Offer those for 2027 to 2030 and switch the rest off."
- "Add School Tour as an event kind, then create a Principal's Tour every Tuesday in March at 9:30 for 20 people."
- "Change the How did you hear about us options to Word of mouth, Open Day, Website, Other."
- "Here is the school's media consent form as a PDF. Build it as a draft in the form called Media Consent."

Claude shows the preview first. Say yes and it applies the change.

## Tools

| Tool | What it does |
| --- | --- |
| `enrolhq_get_school_context` | Which school this is, its campuses, year levels, status labels and event kinds, and whether saving is on |
| `enrolhq_get_setup` | Read one area: school details, campus, branding, page text, year levels, fields, event settings, events, forms or one form |
| `enrolhq_update_school_details` | Name, time zone, country and other single-value school settings |
| `enrolhq_update_campus` | A campus's contact details, staff names and address |
| `enrolhq_add_campus` | Add a campus, copying staff access, sender email and images from the main campus |
| `enrolhq_set_campus_images` | Upload logos, the favicon and header or background photos from image files on your computer |
| `enrolhq_update_branding` | Brand colours, header themes and fonts from the font library |
| `enrolhq_update_page_text` | Headings, labels and wording on enquiry, event, application and enrolment pages |
| `enrolhq_update_year_levels` | Year levels offered, their entry years and labels |
| `enrolhq_update_field` | One form field: label, where it shows, where it is required, its options, and a custom field's input type |
| `enrolhq_update_event_settings` | Add event kinds, switch kinds off and change event settings |
| `enrolhq_save_event` | Create an event with sessions, or add sessions to an existing one |
| `enrolhq_get_form_guide` | The reference Claude reads before building a custom form |
| `enrolhq_save_form_draft` | Replace a custom form's steps with a new draft |
| `enrolhq_publish_form` | Publish a draft and, if asked, make the form active |

Left out on purpose: custom scripts, payment settings, users and roles, API tokens, font uploads, and anything about students or families. A custom form has to exist in EnrolHQ before its steps can be built here. A campus cannot be removed through the API, so check the preview before adding one.

## The change record

Every saved change is written to `~/.enrolhq-mcp/changes.jsonl` with the time, the school, the tool and the differences. The full settings as they were before the change are kept beside it in `snapshots/`, so a change can be put back by hand.

## How it works

```
Claude  ->  enrolhq-mcp (this server)  ->  enrolhq-python  ->  the school's EnrolHQ API
```

- `src/enrolhq_mcp/server.py` registers the tools with their titles, descriptions and read-only or write labels.
- `src/enrolhq_mcp/texts.py` holds what Claude reads: the server's briefing, every tool description and the form guide.
- `src/enrolhq_mcp/tools/` holds the tools. Each change tool reads the current settings, works out the differences and hands both to `changes.finish`.
- `src/enrolhq_mcp/changes.py` decides between preview and save, and writes the change record.
- `src/enrolhq_mcp/api.py` turns EnrolHQ errors into messages Claude can act on.

## Checks

```bash
uv run pytest
uv run ruff check src tests scripts
npx @modelcontextprotocol/inspector --cli .venv/bin/enrolhq-mcp --method tools/list
```

`uv run pytest` runs the tools against a fake EnrolHQ API.

`scripts/check_local.py` runs every tool against a real EnrolHQ server through the MCP protocol: read, preview, save, read back. It changes settings, so it refuses any address but localhost. `scripts/schoolcms_live_test.py` is a temporary test that starts that server from the `schoolcms` repository with a throwaway school. Copy it into `schoolcms/backend/tests/`, run it with the backend test settings and `ENROLHQ_MCP_DIR` set to this checkout, then delete it.

`evals/setup-tasks.md` lists set-up tasks to try on demo or a new school.
