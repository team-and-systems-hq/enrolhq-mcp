from dataclasses import dataclass

from enrolhq.resources.campuses import IMAGE_SLOTS

IMAGE_SLOT_LIST = "; ".join(f"{slot}: {hint}" for slot, hint in IMAGE_SLOTS.items())

INSTRUCTIONS = """\
These tools set up one EnrolHQ school: its details, branding and fonts, page wording, \
year levels, form fields, events, custom forms, email templates, automations, enrolment \
journey stages, interviews and custom scripts. No tool sends an email itself. The only student records they touch are for \
interviews: three tools look up one student by name to show, book or cancel that student's \
interview.

Start with enrolhq_get_school_context to see which school this is and whether saving is \
enabled. Read an area with enrolhq_get_setup before changing it.

Every change tool previews first. It returns the differences and saves nothing until it is \
called again with apply=true. Show the person the preview before applying it.

Use the school's own names for campuses, year levels, event kinds and forms. Custom forms \
are saved as drafts; publishing is a separate step because it changes what parents see.

An email template's wording reaches families the next time EnrolHQ sends it. Use only merge \
tags that the email_merge_tags area lists. An automation that is on emails families by \
itself, so create it off, show the person what it does, and turn it on only when they say so.

Interviews are set up in order: the settings and interview types, a location, an \
interviewer, then availability. Availability is bookable by parents as soon as it is saved.

Book or cancel an interview for one student at a time, and only when the person names the \
student. The preview lists the automations the change starts, which may email the family: \
read that list to the person before applying.

Custom scripts load on every page families see, the moment they are saved, and a mistake \
can break those pages. Add only code the person gave you or asked for, show them the diff \
and any new web address in it, and prefer add or replace_text over rewriting it all."""


@dataclass(frozen=True)
class ToolText:
    title: str
    description: str


TOOLS = {
    "enrolhq_get_school_context": ToolText(
        "School context",
        "Shows which EnrolHQ school this connection is for: its name, address, time zone and "
        "country, campuses, year levels offered, application status labels and event kinds. "
        "It also says whether saving is enabled. Use it first, and whenever a campus, year "
        "level or event kind has to be named exactly.",
    ),
    "enrolhq_get_setup": ToolText(
        "Read set-up",
        "Reads the current settings for one area of the school's set-up, in the shape the "
        "matching update tool accepts. page_text takes an optional section, fields an "
        "optional block, campus an optional campus name, events an optional event name, "
        "and form needs the form's title. Long text is shortened unless a section or block "
        "is named. Entry years are written as ranges, such as 2027-2030. email_template and "
        "automation need a name, email_merge_tags takes a kind as its section, and "
        "automation_events lists the events an automation can wait for. journey_stages "
        "lists the application statuses in journey order. interview_settings, interviewers, "
        "locations and interview_availability cover interviews; interview_availability "
        "shows upcoming times and takes an interviewer's name. interview_questions and "
        "interview_pdf cover the interview review sheet. custom_scripts returns the HTML "
        "loaded on every page families see.",
    ),
    "enrolhq_update_school_details": ToolText(
        "Update school details",
        "Changes the school's name, time zone or country, and other single-value school "
        "settings such as the business number label. Returns the differences as a preview "
        "and saves only when apply is true. Lists kept on the school settings, such as "
        "attendance types, are not changed by this tool.",
    ),
    "enrolhq_update_campus": ToolText(
        "Update campus",
        "Changes one campus's contact details, staff names and address. Pass only the keys "
        "to change, named as enrolhq_get_setup shows them for the campus area. Returns the "
        "differences as a preview and saves only when apply is true. Logos and other images "
        "are set with enrolhq_set_campus_images.",
    ),
    "enrolhq_add_campus": ToolText(
        "Add campus",
        "Adds a campus to the school. Staff access, sender email, titles and images are "
        "copied from the main campus, so set the main campus's images first. A campus "
        "cannot be removed with these tools, so check the preview with the person before "
        "applying. Returns a preview and saves only when apply is true.",
    ),
    "enrolhq_set_campus_images": ToolText(
        "Set campus images",
        "Uploads logos, the favicon and header or background photos to a campus from image "
        "files on this computer (PNG, JPEG or WebP). Slots: " + IMAGE_SLOT_LIST + ". "
        "Returns a preview and saves only when apply is true.",
    ),
    "enrolhq_update_branding": ToolText(
        "Update branding",
        "Sets the two brand colours, the header theme of each form type and which uploaded "
        "fonts the school uses. Colours are #RRGGBB and sit behind white text, so dark "
        "colours read best. Fonts are chosen by name from the school's font library; "
        "enrolhq_upload_font adds one. "
        "Returns the differences as a preview and saves only when apply is true.",
    ),
    "enrolhq_update_page_text": ToolText(
        "Update page wording",
        "Changes headings, labels, introductions and button wording on the enquiry, event "
        "booking, application and enrolment pages. Pass only the keys to change, nested as "
        "enrolhq_get_setup shows them for the page_text area. Returns the differences as a "
        "preview and saves only when apply is true. Policy documents are managed in EnrolHQ.",
    ),
    "enrolhq_update_year_levels": ToolText(
        "Update year levels",
        "Sets which year levels the school offers, the entry years families can choose for "
        "each, and a year level's label. Each change names a year level and, optionally, "
        "one campus; without a campus it covers every campus. Returns the differences as a "
        "preview and saves only when apply is true.",
    ),
    "enrolhq_update_field": ToolText(
        "Update form field",
        "Changes one field used across the school's forms: its label, the forms it appears "
        "on, the forms where it is required, and the options of a choice field. Forms are "
        "keyed enq (enquiry), evt (event booking), eoi (expression of interest), enr "
        "(enrolment), cust (custom forms) and admin (staff view). Setting options replaces "
        "the whole list. A custom field can also be given an input type, such as SELECT. "
        "Returns the differences as a preview and saves only when apply is true.",
    ),
    "enrolhq_update_event_settings": ToolText(
        "Update event settings",
        "Adds event kinds, the categories every event belongs to, switches existing kinds "
        "off, and changes single-value event settings such as reminder hours. Returns the "
        "differences as a preview and saves only when apply is true.",
    ),
    "enrolhq_save_event": ToolText(
        "Save event",
        "Creates an event such as a tour or open day with its sessions. If an event with "
        "the same name exists, its details are updated and the sessions are added to it; "
        "sessions already on the event are kept. Dates and times are in the school's time "
        "zone. Returns the differences as a preview and saves only when apply is true.",
    ),
    "enrolhq_get_form_guide": ToolText(
        "Form building guide",
        "Returns the reference for building EnrolHQ custom forms: how steps and elements "
        "are laid out, each element type and its keys, per-form field settings, and the "
        "rules EnrolHQ enforces. Read it before preparing steps for enrolhq_save_form_draft.",
    ),
    "enrolhq_save_form_draft": ToolText(
        "Save form draft",
        "Replaces the steps and questions of an existing custom form with a new draft. "
        "Parents keep seeing the published version until the draft is published. The "
        "preview lists the questions that would be added and removed, and saving happens "
        "only when apply is true. A form that does not exist yet is made with "
        "enrolhq_create_form.",
    ),
    "enrolhq_create_form": ToolText(
        "Create form",
        "Creates a new custom form with its first draft of steps and questions. The form "
        "starts inactive and unpublished, open to every student, so families cannot see it "
        "until it is published. Payment on a form is set up in EnrolHQ. Returns a preview "
        "and saves only when apply is true.",
    ),
    "enrolhq_update_form_settings": ToolText(
        "Update form settings",
        "Changes a custom form's title, web address, whether it is active or private, which "
        "students it is shown to, and its introduction and confirmation wording. The steps "
        "are left as they are. Returns the differences as a preview and saves only when "
        "apply is true.",
    ),
    "enrolhq_publish_form": ToolText(
        "Publish form",
        "Publishes the latest draft of a custom form, which changes what parents see, and "
        "can make the form active. Returns what would change as a preview and publishes "
        "only when apply is true.",
    ),
    "enrolhq_save_email_template": ToolText(
        "Save email template",
        "Changes the subject, body or other details of an email template, or creates a new "
        "one. A name often has one version per recipient, and every version is changed "
        "unless recipient names one. New wording reaches families the next time the "
        "template is sent, whether by EnrolHQ itself, by an automation or by staff. "
        "Attachments and per-template logos are kept as they are. Returns the differences "
        "as a preview and saves only when apply is true.",
    ),
    "enrolhq_save_email_signature": ToolText(
        "Save email signature",
        "Creates an email signature, or changes the name or body of an existing one. A "
        "signature is added to the end of each template that uses it. Returns the "
        "differences as a preview and saves only when apply is true.",
    ),
    "enrolhq_save_automation": ToolText(
        "Save automation",
        "Creates or changes an automation: when an event happens, after an optional delay, "
        "EnrolHQ sends email templates, moves the student to a status, or both. Filters "
        "limit which students it runs for. A new automation starts switched off. One that "
        "is on emails families without anyone pressing send, from the next event onward. "
        "SMS, custom category and identity lock actions are kept but managed in EnrolHQ. "
        "Returns the differences as a preview and saves only when apply is true.",
    ),
    "enrolhq_update_journey_stages": ToolText(
        "Update journey stages",
        "Changes the enrolment journey stages, which are the school's application statuses: "
        "a stage's name, whether it is switched on, whether parents see it as a step of "
        "their journey, and the order of the stages. Staff and parents see the new names "
        "and order straight away. Automations, emails and forms follow a stage through a "
        "rename. Some stages cannot be switched off. Before switching one off, check in "
        "EnrolHQ that no students are in it. Returns the differences as a preview and saves "
        "only when apply is true.",
    ),
    "enrolhq_update_interview_settings": ToolText(
        "Update interview settings",
        "Changes how interviews work for the school: the length of a slot, whether and in "
        "which stages parents book or cancel their own interview, how far ahead booking "
        "opens and closes, how many times a parent is offered, the reminder hours and the "
        "interview types. Slot lengths apply to availability added from now on. rename_types "
        "is applied first, so interview_types uses the new names. Returns the differences "
        "as a preview and saves only when apply is true.",
    ),
    "enrolhq_save_location": ToolText(
        "Save location",
        "Adds a location, such as a room or office, that interviews are held in, or changes "
        "an existing one's name, campus or directions. A location cannot be removed with "
        "these tools, so check the name in the preview. Returns the differences as a "
        "preview and saves only when apply is true.",
    ),
    "enrolhq_save_interviewer": ToolText(
        "Save interviewer",
        "Adds a staff member who interviews families, or changes an existing interviewer's "
        "email, usual location and whether parents see their name or can book them. An "
        "interviewer cannot be removed with these tools. Returns the differences as a "
        "preview and saves only when apply is true.",
    ),
    "enrolhq_add_interview_availability": ToolText(
        "Add interview availability",
        "Adds times when an interviewer can interview: one block per date, from start_time "
        "to end_time in the school's time zone, cut into slots of the interview length. "
        "For a repeating pattern, list every date. Parents who are allowed to book can pick "
        "these times as soon as they are saved. A block cannot be moved afterwards, only "
        "removed and added again. Refuses a block that overlaps one the interviewer already "
        "has. Returns a preview and saves only when apply is true.",
    ),
    "enrolhq_remove_interview_availability": ToolText(
        "Remove interview availability",
        "Removes an interviewer's availability on the dates given. Refuses when any of "
        "those times has an interview booked, and removes nothing in that case. Returns a "
        "preview and saves only when apply is true.",
    ),
    "enrolhq_save_interview_questions": ToolText(
        "Save interview questions",
        "Adds a section of questions to the interview review sheet that interviewers fill "
        "in, or changes an existing section: its name, its questions, its place among the "
        "sections and which year levels or campuses it is printed for. questions replaces "
        "the section's whole list. remove deletes a section. Returns the differences as a "
        "preview and saves only when apply is true.",
    ),
    "enrolhq_update_interview_pdf": ToolText(
        "Update interview PDF",
        "Changes the interview review sheet: its title and which parts of the student's "
        "record it prints, such as medical data, custody details or uploaded documents. "
        "Returns the differences as a preview and saves only when apply is true.",
    ),
    "enrolhq_get_student_interviews": ToolText(
        "Student's interviews",
        "Looks up one student by name and shows their interviews: the type, the "
        "interviewer, the current booking, and the free times an unbooked interview can go "
        "into. When several students match it lists them so the person can choose. Use it "
        "before booking, moving or cancelling an interview.",
    ),
    "enrolhq_book_interview": ToolText(
        "Book interview",
        "Books one student's interview into a free time, as a staff member would. A "
        "student with no interview of that type is given one first. A student who is "
        "already booked is moved: EnrolHQ cancels the current booking and makes a new one. "
        "The booking itself emails nobody, but giving a student an interview and cancelling "
        "a booking each start any automation the school has switched on for that event, "
        "and the preview lists them. One student per call. Returns a preview and saves only "
        "when apply is true.",
    ),
    "enrolhq_cancel_interview_booking": ToolText(
        "Cancel interview booking",
        "Cancels one student's booked interview and frees the time. The student keeps the "
        "interview and can be booked again. The cancellation counts as cancelled by staff "
        "and starts any automation the school has switched on for that event; the preview "
        "lists them. Returns a preview and saves only when apply is true.",
    ),
    "enrolhq_upload_font": ToolText(
        "Upload font",
        "Adds a font to the school's font library from a font file on this computer, and "
        "can put it straight into font slots. EnrolHQ needs every font as both WOFF and "
        "WOFF2, so a TTF, OTF, WOFF or WOFF2 file is converted into whichever is missing. "
        "Each weight or style is its own upload. A font cannot be removed from the library "
        "with these tools. Returns a preview and saves only when apply is true.",
    ),
    "enrolhq_save_custom_scripts": ToolText(
        "Save custom scripts",
        "Changes the school's custom scripts: the HTML, usually style rules and tracking "
        "scripts, loaded in the head of every page families see. It takes effect at once "
        "and is not checked by EnrolHQ, so a mistake can break those pages. add appends, "
        "replace_text with with_text changes or removes one exact piece, and html replaces "
        "everything. The preview shows the changed lines and any new web address written "
        "in the code. Code that is not wrapped in a tag, or that leaves a script, style or "
        "comment unclosed, is refused. The versions before and after are kept in the "
        "change record. Returns a preview and saves only when apply is true.",
    ),
}

FORM_GUIDE = """\
# Building an EnrolHQ custom form

A custom form is a list of steps. Each step is one page.

    {"title": "Child's details", "name": "child_details", "elements": [ ... ]}

Rules EnrolHQ enforces:
- Step names and element names are lower-case identifiers: letters, digits and underscores, \
not starting with a digit.
- Step names are unique. Element names are unique across the whole form.
- A step needs at least one element.
- There is no show-if logic, no table or grid element and no date element. For a date, use \
INPUT and put the format in its description.

Every element has element_type, name, is_enabled, css_class and css_style. This tool fills \
in is_enabled (true), css_class and css_style (empty) when they are left out.

## Questions (the answer is stored on the submission)

| element_type | Extra keys | Answer |
| --- | --- | --- |
| INPUT | label, description, is_required | text |
| TEXTAREA | label, description, is_required | text |
| SELECT | label, description, is_required, options | one option |
| RADIO | label, description, is_required, options | one option |
| CHECKBOX | label, description, is_required, options | list of ticked options |

description is HTML and may be empty. options is a non-empty list of strings. A required \
CHECKBOX needs one tick, not every tick. For statements a parent must agree to, use one \
CHECKBOX per statement with that statement as its only option.

    {"element_type": "RADIO", "name": "walks_around_campus", "is_required": true,
     "label": "I give permission for my child to go on walks around the campus",
     "description": "<div>Ratios are 1 adult to 6 children.</div>",
     "options": ["Yes", "No"]}

## Content and signatures

| element_type | Extra keys | Notes |
| --- | --- | --- |
| HTML | content | Text shown to the parent. Sanitised on save |
| PARENT_2_NOT_APPLICABLE_HTML | content | Shown when the profile has no second parent |
| SIGNATURE | signature_settings | Parent signatures |
| NON_PARENT_SIGNATURE | label, description, is_required | For example the student's signature |
| DOCUMENTS | label, description, is_required, max_user_docs_count (1 to 20), filename | \
A document upload |

Default signature_settings: {"is_enabled": true, "is_identification_documents_required": \
false, "is_principal_signature_visible": false, "sole_parent_html": ""}

## Profile blocks (answers are written to the student's profile)

These show a block of the profile's own fields, filled in from the profile. They take only \
the common keys. Which fields appear is set by the school's field settings.

STUDENT_PERSONAL_DETAILS, ENTRY_DETAILS, DEMOGRAPHICS, RESIDENTIAL_ADDRESS, MAILING_ADDRESS, \
PARENTS_RELATIONSHIP, RESIDENCY_DETAILS, CURRENT_SCHOOL, CONTACT_DETAILS, \
CULTURAL_REQUIREMENTS, CUSTOM_CATEGORIES, SCHOOL_CONNECTIONS, SIBLINGS, AGENT_DETAILS, \
BILLING_DETAILS, RELIGION_DETAILS, HOW_HEAR, GUARDIANS, EMERGENCY_CONTACTS, MEDICAL_DATA, \
ABILITIES, ENROLMENT_DOCUMENTS, QUESTIONNAIRE, PRESCHOOL_QUESTIONNAIRE.

For each parent, with PARENT_1_ or PARENT_2_ in front: PERSONAL_DETAILS, ADDRESSES, \
CONTACTS, WORK_DETAILS, RELIGION_DETAILS, RESIDENCY_DETAILS, ALUMNUS, DEMOGRAPHICS, \
HEALTH_CARE, ACARA.

Things to know:
- The student's names and date of birth are read-only in a custom form.
- PRESCHOOL_QUESTIONNAIRE only shows for preschool entry years.
- A questionnaire block shows the school's shared questions. Changing those changes every \
form that uses them. For wording that belongs to one form, add HTML or question elements \
beside the block.

## Per-form field settings (field_overrides)

A form can switch a profile field on or off, or make it required, for this form only:

    {"parent": {"title": {"enabled": false, "mandatory": false},
                "business_phone": {"enabled": true, "mandatory": false}}}

Block and field names are the ones enrolhq_get_setup shows for the fields area. A field \
that is not listed keeps the school's setting for custom forms. Permanent fields, such as \
a student's first name or a parent's email, cannot be switched off or made optional.

## Layout

Each element's css_style and css_class go on its wrapper. A width cap such as \
"max-width: 14rem;" is safe. Avoid negative margins: they break the form builder.

## Working order

1. Read the school's existing forms with enrolhq_get_setup (forms, then form) and copy \
their conventions: step titles, the signature settings and the wording used.
2. Map each part of the source document to a profile block when the answer belongs on the \
profile, otherwise to a question. Leave out office-use sections.
3. Give similar questions distinct names, because exports use the element name.
4. Save a draft, then ask the person to check it in the EnrolHQ preview.
5. Publishing is the person's decision. It changes what parents see."""
