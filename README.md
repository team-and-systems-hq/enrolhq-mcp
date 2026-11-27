# EnrolHQ Setup for Claude

A local MCP server that lets Claude set up an EnrolHQ school: school details, branding, page wording, year levels, form fields, events, custom forms, email templates and automations. It is phase 0 of the EnrolHQ MCP plan, built for the EnrolHQ team to onboard new schools faster.

It runs on your own computer, inside the Claude desktop app or Claude Code, and talks to one school through that school's API token. The only student records it touches are for interviews: it can look up one student by name to show, book or cancel that student's interview.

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
| `ENROLHQ_BASE_URL` | The school's own EnrolHQ address, for example `https://newschool.enrolhq.com.au`. `/api/v2/` is added when it is left off |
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

## Install it as a desktop extension

For people who use the Claude desktop app or Cowork and do not have git or Python, including on Windows. The extension is one file, `enrolhq-setup-<version>.mcpb`, and Claude downloads Python and the packages it needs the first time it starts.

Build the file:

```bash
uv run python scripts/build_mcpb.py
```

It lands in `dist/`. The build puts `enrolhq-python`, at the commit in `uv.lock`, inside the file as a wheel, and pins every other package to the version in `uv.lock`. So nobody installing it needs git, and they get the versions the tests ran on.

Give it to the team, as an Owner of a Team or Enterprise organisation: Organization settings, Connectors, Desktop, Add custom extension, then Add to team. To ship a change, raise `version` in `pyproject.toml`, build again and use Upload new version. Without an organisation, send the file: double-clicking it opens the install screen. If nothing opens, drag the file onto the Claude window, or turn on Help, Troubleshooting, Enable Developer Mode and use Developer, Extensions, Install Extension. That Extensions menu is missing when the organisation has desktop extensions switched off.

Each person installs it from their extensions list and fills in three settings:

| Setting | Value |
| --- | --- |
| School address | The address the school's dashboard runs on, such as `https://newschool.enrolhq.com.au` |
| API token | Their own token for that school: profile icon, then API Token. Claude keeps it in the operating system's credential store |
| Allow saving | Off to read and preview only. On to let Claude save after a preview |

The extension holds one school at a time. To work on another school, change the address and token in the extension's settings.

In Cowork, a local extension is only certain to load when the session runs on the person's own computer: Settings, Cowork, and switch off "Run new tasks in the cloud". On Windows, Cowork also needs the Virtual Machine Platform feature and an install made with admin rights.

`enrolhq_set_campus_images` reads image files by their path on the computer. A file dropped into a Cowork session may get a path only Cowork's sandbox can see, so give Claude the file's real path, such as `C:\Users\sam\Pictures\logo.png`.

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
- "Here is the school's media consent form as a PDF. Create it as a new form called Media Consent."
- "Rewrite the enquiry confirmation email in the school's voice and sign it off from the registrar."
- "Three days after an enquiry, send a follow-up email unless they have already applied. Leave it switched off for me to check."

Claude shows the preview first. Say yes and it applies the change.

## Tools

| Tool | What it does |
| --- | --- |
| `enrolhq_get_school_context` | Which school this is, its campuses, year levels, status labels and event kinds, and whether saving is on |
| `enrolhq_get_setup` | Read one area: school details, campus, branding, page text, year levels, fields, event settings, events, forms or one form, email templates, signatures and merge tags, automations and the events they can wait for, journey stages, interview settings, interviewers, locations, interview availability, interview questions, the interview PDF and custom scripts |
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
| `enrolhq_create_form` | Create a custom form with its first draft, inactive and unpublished |
| `enrolhq_save_form_draft` | Replace a custom form's steps with a new draft |
| `enrolhq_update_form_settings` | A form's title, address, who it is shown to, and its introduction and confirmation wording |
| `enrolhq_publish_form` | Publish a draft and, if asked, make the form active |
| `enrolhq_save_email_template` | Change an email template's subject, body, sender or signature, or create a new template |
| `enrolhq_save_email_signature` | Create or change an email signature |
| `enrolhq_save_automation` | Create or change an automation: the events that start it, the delay, the emails it sends, the status it sets and who it runs for |
| `enrolhq_update_journey_stages` | Rename enrolment journey stages, switch them on or off, show them to parents and reorder them |
| `enrolhq_update_interview_settings` | Interview length, when parents can book or cancel, reminder hours and interview types |
| `enrolhq_save_location` | Add or change a location interviews are held in |
| `enrolhq_save_interviewer` | Add or change an interviewer |
| `enrolhq_add_interview_availability` | Add the times an interviewer can interview, one block per date |
| `enrolhq_remove_interview_availability` | Remove an interviewer's availability on dates with no bookings |
| `enrolhq_save_interview_questions` | Add, change, reorder or remove a section of questions on the interview review sheet |
| `enrolhq_update_interview_pdf` | The review sheet's title and which parts of the student's record it prints |
| `enrolhq_get_student_interviews` | Look up one student and show their interviews, booking and free times |
| `enrolhq_book_interview` | Book one student's interview into a free time, or move it |
| `enrolhq_cancel_interview_booking` | Cancel one student's booked interview |
| `enrolhq_upload_font` | Add a font to the font library from a TTF, OTF, WOFF or WOFF2 file, and put it in font slots |
| `enrolhq_save_custom_scripts` | Add to, edit or replace the custom scripts loaded on every page families see |

Left out on purpose: payment settings (including payment on a form), users and roles, API tokens, SMS, and anything about students or families beyond booking one student's interview. No tool sends an email itself. A campus cannot be removed through the API, so check the preview before adding one. Deleting or archiving a template, and deleting an automation, are done in EnrolHQ. So are removing a location or an interviewer, completing an interview, and transferring one to another interviewer.

### Emails and automations

An email template is a Django template. Claude reads the school's merge tags from the `email_merge_tags` area, and EnrolHQ refuses to save a template it cannot render. The same template name usually exists once per recipient (primary carer, secondary carers), and a change reaches every version unless one recipient is named.

A few system templates, such as sign-in codes and receipts, are sent by EnrolHQ itself. Every other template, including the enquiry confirmation, goes out when an automation or a staff member sends it. Either way, new wording reaches families from the next send.

An automation that is switched on emails families by itself each time its event happens. A new automation starts switched off, the preview says when a change would leave one sending email, and switching one on only affects events from then on. Keep this to demo and new schools like the rest of the tool.

### Journey stages and interviews

The enrolment journey stages are the school's application statuses, in order. Claude can rename a stage, switch on or off the ones EnrolHQ allows, tick which ones parents see as steps of their journey, and reorder them. Automations, emails and form audiences refer to a stage by its number, so a rename does not break them. Check that no students are in a stage before switching it off.

Interviews are set up in order: the settings and interview types, a location, an interviewer, then availability. Availability is one block per date for one interviewer, which EnrolHQ cuts into slots of the interview length. For a repeating pattern Claude lists every date. Parents who are allowed to book can pick the times as soon as they are saved, so on a school with families this is live straight away. A block cannot be moved, only removed and added again, and a block with a booked interview cannot be removed here.

The interview review sheet is the page interviewers fill in. Claude can change its sections of questions, its title and which parts of the student's record it prints.

Booking is the one place these tools touch a student. Three tools look up one student by name, show their interviews, and book, move or cancel one as a staff member would. A booking made this way emails nobody. Giving a student their first interview and cancelling a booking each start whatever automations the school has switched on for those events, so the preview lists those automations and the emails they send. EnrolHQ cannot move a booking, so a move is a cancellation followed by a new booking.

### Fonts and custom scripts

EnrolHQ stores every font as both WOFF and WOFF2. Give Claude one TTF, OTF, WOFF or WOFF2 file and it makes whichever is missing, adds the font to the library and, if asked, puts it in a font slot. Each weight or style is its own upload, a font cannot be removed with these tools, and the school needs a web licence for it.

Custom scripts are one block of HTML, usually style rules and tracking scripts, loaded in the head of every page families see. EnrolHQ does not check it, and a change is live the moment it is saved, so a mistake can break those pages. Claude can add to the block, change or remove one exact piece, or replace all of it. The preview shows the changed lines and any new web address written in the code, anything left unclosed (a `<script>`, a `<style>` or a comment) is refused, code that is not wrapped in a tag is refused, and the version before each change is kept in the change record.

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

`uv run pytest` runs the tools against a fake EnrolHQ API, and checks that the desktop extension's manifest lists the same tools as the server.

`scripts/check_local.py` runs every tool against a real EnrolHQ server through the MCP protocol: read, preview, save, read back. It changes settings, so it refuses any address but localhost. `scripts/schoolcms_live_test.py` is a temporary test that starts that server from the `schoolcms` repository with a throwaway school. Copy it into `schoolcms/backend/tests/`, run it with the backend test settings and `ENROLHQ_MCP_DIR` set to this checkout, then delete it.

`evals/setup-tasks.md` lists set-up tasks to try on demo or a new school.
