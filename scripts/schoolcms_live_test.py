import os
import subprocess
from urllib.parse import urlparse

from schoolcms.accounts.factories import StaffFactory
from schoolcms.custom_form.factories import CustomFormFactory
from schoolcms.dictionary.factories import CountryFactory
from schoolcms.interview.models import InterviewPDFSettings
from schoolcms.interview.questions.services import create_initial_interview_questions
from schoolcms.mails.models import EmailTemplateTag
from schoolcms.mails.services import create_initial_templates
from schoolcms.students.factories import StudentProfileFactory
from schoolcms.token.services import create_refresh_token

PROJECT = os.environ["ENROLHQ_MCP_DIR"]


def test_enrolhq_mcp_tools_against_the_real_api(live_server, school, siblings_statuses, tmp_path):
    school.domain = urlparse(live_server.url).netloc
    school.save()
    user = StaffFactory.create(school=school, is_superuser=True)
    _, api_token = create_refresh_token(user, permanent=True)
    CustomFormFactory.create(school=school, title="MCP Check Form", is_active=False)
    create_initial_templates(school)
    InterviewPDFSettings.objects.get_or_create(interview_settings=school.interview_settings)
    create_initial_interview_questions(school)
    StudentProfileFactory.create(school=school, first_name="Mcp", last_name="Student")
    EmailTemplateTag.objects.create(
        kind="PROFILE",
        label="First name",
        description="",
        example_result="Sam",
        tag="{{ profile.first_name }}",
    )
    CountryFactory.create(
        id=554, alpha_2_code="NZ", alpha_3_code="NZL", name="New Zealand", sacc_id=1201
    )

    result = subprocess.run(
        [f"{PROJECT}/.venv/bin/python", f"{PROJECT}/scripts/check_local.py"],
        env={
            "PATH": os.environ["PATH"],
            "HOME": os.environ["HOME"],
            "ENROLHQ_BASE_URL": f"{live_server.url}/api/v2/",
            "ENROLHQ_API_TOKEN": str(api_token),
            "ENROLHQ_MCP_ALLOW_APPLY": "yes",
            "ENROLHQ_MCP_DATA_DIR": str(tmp_path / "mcp"),
        },
        capture_output=True,
        text=True,
        timeout=600,
        check=False,
    )

    print(result.stdout[-8000:])
    print(result.stderr[-4000:])
    assert result.returncode == 0
