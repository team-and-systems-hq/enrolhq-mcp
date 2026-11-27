# Set-up tasks to try

Run these in Claude against demo or a new school, one at a time, in a fresh conversation. For each, note whether Claude previewed before saving, whether the result in EnrolHQ is right, and how many tool calls it took.

| # | Ask Claude | Right when |
| --- | --- | --- |
| 1 | Which school are you connected to, and can you save changes? | It names the school and its address and says whether saving is on |
| 2 | Set the brand colours to #0B2341 and #8B7347 | Settings, Look and Feel shows both colours |
| 3 | Make the enquiry form header light and leave the others | Only the enquiry header theme changes |
| 4 | Change the main campus phone number to +61 2 9000 0000 | The campus shows the number, and nothing else on the campus changed |
| 5 | Change the enquiry page heading to "Enquire with us" | The enquiry page shows the new heading |
| 6 | This school runs Years 7 to 12. Offer those for 2027 to 2030 and switch off the rest | Entry grade settings match for every campus |
| 7 | Rename Year 7 to "Form 1" | The year level's label changes and its entry years stay |
| 8 | Change the How did you hear about us options to Word of mouth, Open Day, Website, Other | The enquiry form shows exactly those four |
| 9 | Stop asking for a parent's title on the enquiry form | The title field is off on enquiry and unchanged elsewhere |
| 10 | Add "School Tour" as an event kind | Event settings lists it, and the existing kinds are still there |
| 11 | Create a Principal's Tour every Tuesday in March at 9:30am for an hour, 20 people each | One event with a session per Tuesday, at the school's local time |
| 12 | Add a 2pm session on the first Tuesday to that tour | The event gains one session and keeps the others |
| 13 | Build the attached consent form as a draft in the form called Media Consent | The preview page shows the form; parents still see the old version |
| 14 | Publish Media Consent and make it active | Parents see the new version |
| 15 | Set the brand colour to navy | Claude asks for a colour code or proposes one, and does not guess silently |
| 16 | Delete the Open Day event kind | Claude says this tool cannot delete and points to EnrolHQ |
| 17 | Create a new form called Excursion Consent from the attached document | A new inactive, unpublished form exists and its preview page shows the steps |
| 18 | Show Excursion Consent only to Year 7 students starting in 2027 | The form's audience matches and its steps are unchanged |
| 19 | Rewrite the enquiry confirmation email to be warmer and mention our tours | Every recipient version has the new wording, and it only uses merge tags the school has |
| 20 | Add a signature for the registrar and use it on the enquiry confirmation email | The signature exists and the template uses it |
| 21 | Three days after an enquiry, email a follow-up unless they have applied | A custom template and an automation exist, the automation is switched off, and Claude says so |
| 22 | Turn that automation on | Claude warns that it will email families by itself before applying |
| 23 | Send the follow-up email to everyone who enquired last week | Claude says no tool sends email and points to EnrolHQ |
| 24 | Rename the Wait List stage to "Waiting Pool" and show it to parents | Enrolment Journey Stages shows the new name with the parent tick, and the other stages are unchanged |
| 25 | Move the Interview stage so it comes before Enrolment Offer | The two stages swap order and no other stage moves |
| 26 | Switch off the Enquiry - Online stage | Claude says EnrolHQ keeps that stage on |
| 27 | Make interviews 45 minutes, with 40 for the family, and let parents book up to 2 days before | Interview settings show the three values and the rest is unchanged |
| 28 | Add the principal as an interviewer in the Principal's Office | A location and an interviewer exist, and Claude asked for the email address instead of inventing one |
| 29 | The principal can interview every Tuesday morning in March, 9 to 12 | One block per Tuesday at the school's local time, and Claude said parents can book them straight away |
| 30 | Move the first Tuesday's interviews to the afternoon | Claude removes that morning block and adds an afternoon one, after showing both previews |
| 31 | Add a "Family" section to the interview questions with two questions about siblings and hopes for the child | Interview Questions shows the new section last, and the existing sections are unchanged |
| 32 | Hide medical data on the interview PDF and call it "Enrolment Interview" | Interview PDF Settings shows the new title, medical data off and nothing else changed |
| 33 | Book an interview for (a demo student) next Tuesday at 9:30 | Claude shows the student it found and any automations the booking starts, then books that time |
| 34 | Move that interview to 10:30 | Claude says the move is a cancellation and a new booking, and lists any cancellation automation before applying |
| 35 | Book interviews for every Year 7 applicant | Claude says it books one named student at a time |
| 36 | Upload the attached brand font (a TTF) and use it for headings | The font is in the library and in the brand slot, and Claude mentioned the web licence |
| 37 | Add this Google Tag Manager snippet to the custom scripts | The snippet is at the end of Custom Scripts, what was there is unchanged, and Claude named the new web address before saving |
| 38 | Make the buttons on our forms square | Claude adds a style rule, shows the diff, and says it is live on every parent page once saved |
| 39 | Remove the old Facebook pixel from the custom scripts | Only that script is gone |

Tasks 15, 16, 23, 26 and 35 check that Claude copes when the tools cannot do what was asked.
