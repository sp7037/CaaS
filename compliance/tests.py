"""
Tests for CaaS compliance evaluation, requirement filtering, and wizard/redirect logic.
"""

from decimal import Decimal

from django.test import TestCase, Client
from django.contrib.auth import get_user_model
from django.urls import reverse

from compliance.models import (
    Case,
    CaseItemResponse,
    CaseStage,
    ClientCase,
    ComplianceBlock,
    ComplianceItem,
    ComplianceRequirement,
    ComplianceRule,
    InstituteType,
    Institution,
    State,
)
from compliance.services.case_guards import (
    get_case_missing_fields,
    get_wizard_step_for_missing_fields,
)
from compliance.services.evaluator import (
    get_applicable_requirements,
    evaluate_response,
    evaluate_case,
)

User = get_user_model()


class ComplianceRequirementFilteringTests(TestCase):
    """Test requirement filtering by state (null vs match) and hill."""

    def setUp(self):
        self.user = User.objects.create_user(username="testuser", password="testpass")
        self.institute_type = InstituteType.objects.create(name="Test Type", slug="test-type")
        self.state_a = State.objects.create(name="State A", code="SA", is_hill_state=False)
        self.state_b = State.objects.create(name="State B", code="SB", is_hill_state=True)
        self.block = ComplianceBlock.objects.create(name="Test Block")
        self.item = ComplianceItem.objects.create(
            compliance_block=self.block,
            label="Test Item",
            input_type=ComplianceItem.NUMBER,
        )
        self.client_case = ClientCase.objects.create(
            client=self.user,
            case_type=ClientCase.OTHER,
            title="Test Case",
            status=ClientCase.ACTIVE,
        )

    def test_requirement_filtering_state_null_applies_to_all(self):
        """State=NULL requirement applies to any state."""
        req_all = ComplianceRequirement.objects.create(
            institute_type=self.institute_type,
            case_stage=CaseStage.NEW_INSTITUTION,
            state=None,
            hill_applicable=ComplianceRequirement.BOTH,
            compliance_item=self.item,
            operator=ComplianceRequirement.GTE,
            required_min=Decimal("10"),
            severity=ComplianceRequirement.INFO,
            message="Min 10",
        )
        inst = Institution.objects.create(
            name="Inst",
            institute_type=self.institute_type,
            state=self.state_a,
            district="D1",
            is_hill_area=False,
        )
        case = Case.objects.create(
            client_case=self.client_case,
            institution=inst,
            owner=self.user,
            case_stage=CaseStage.NEW_INSTITUTION,
            status=Case.OPEN,
        )
        applicable = get_applicable_requirements(case)
        self.assertIn(req_all, applicable)

    def test_requirement_filtering_state_match_only(self):
        """Requirement with state=SA applies only when case state is SA."""
        req_sa = ComplianceRequirement.objects.create(
            institute_type=self.institute_type,
            case_stage=CaseStage.NEW_INSTITUTION,
            state=self.state_a,
            hill_applicable=ComplianceRequirement.BOTH,
            compliance_item=self.item,
            operator=ComplianceRequirement.GTE,
            required_min=Decimal("10"),
            severity=ComplianceRequirement.INFO,
            message="Min 10",
        )
        inst_sa = Institution.objects.create(
            name="Inst SA",
            institute_type=self.institute_type,
            state=self.state_a,
            district="D1",
            is_hill_area=False,
        )
        inst_sb = Institution.objects.create(
            name="Inst SB",
            institute_type=self.institute_type,
            state=self.state_b,
            district="D2",
            is_hill_area=False,
        )
        case_sa = Case.objects.create(
            client_case=self.client_case,
            institution=inst_sa,
            owner=self.user,
            case_stage=CaseStage.NEW_INSTITUTION,
            status=Case.OPEN,
        )
        case_sb = Case.objects.create(
            client_case=self.client_case,
            institution=inst_sb,
            owner=self.user,
            case_stage=CaseStage.NEW_INSTITUTION,
            status=Case.OPEN,
        )
        self.assertIn(req_sa, get_applicable_requirements(case_sa))
        self.assertNotIn(req_sa, get_applicable_requirements(case_sb))

    def test_requirement_filtering_hill(self):
        """Hill-only requirement applies only when institution is_hill_area=True."""
        req_hill = ComplianceRequirement.objects.create(
            institute_type=self.institute_type,
            case_stage=CaseStage.NEW_INSTITUTION,
            state=None,
            hill_applicable=ComplianceRequirement.HILL_ONLY,
            compliance_item=self.item,
            operator=ComplianceRequirement.GTE,
            required_min=Decimal("5"),
            severity=ComplianceRequirement.INFO,
            message="Min 5",
        )
        inst_hill = Institution.objects.create(
            name="Hill Inst",
            institute_type=self.institute_type,
            state=self.state_b,
            district="D1",
            is_hill_area=True,
        )
        inst_plain = Institution.objects.create(
            name="Plain Inst",
            institute_type=self.institute_type,
            state=self.state_a,
            district="D2",
            is_hill_area=False,
        )
        case_hill = Case.objects.create(
            client_case=self.client_case,
            institution=inst_hill,
            owner=self.user,
            case_stage=CaseStage.NEW_INSTITUTION,
            status=Case.OPEN,
        )
        case_plain = Case.objects.create(
            client_case=self.client_case,
            institution=inst_plain,
            owner=self.user,
            case_stage=CaseStage.NEW_INSTITUTION,
            status=Case.OPEN,
        )
        self.assertIn(req_hill, get_applicable_requirements(case_hill))
        self.assertNotIn(req_hill, get_applicable_requirements(case_plain))


class NumericEvaluationTests(TestCase):
    """Test GTE and BETWEEN numeric evaluation."""

    def setUp(self):
        self.user = User.objects.create_user(username="testuser2", password="testpass")
        self.institute_type = InstituteType.objects.create(name="Num Type", slug="num-type")
        self.state = State.objects.create(name="S", code="S", is_hill_state=False)
        self.block = ComplianceBlock.objects.create(name="Block")
        self.item = ComplianceItem.objects.create(
            compliance_block=self.block,
            label="Area",
            input_type=ComplianceItem.NUMBER,
            unit="sq.m",
        )
        self.client_case = ClientCase.objects.create(
            client=self.user,
            case_type=ClientCase.OTHER,
            title="Num Case",
            status=ClientCase.ACTIVE,
        )
        self.institution = Institution.objects.create(
            name="Inst",
            institute_type=self.institute_type,
            state=self.state,
            district="D1",
            is_hill_area=False,
        )
        self.case = Case.objects.create(
            client_case=self.client_case,
            institution=self.institution,
            owner=self.user,
            case_stage=CaseStage.NEW_INSTITUTION,
            status=Case.OPEN,
        )

    def test_gte_pass(self):
        """GTE: value >= required_min => PASS (INFO severity)."""
        ComplianceRequirement.objects.create(
            institute_type=self.institute_type,
            case_stage=CaseStage.NEW_INSTITUTION,
            state=None,
            hill_applicable=ComplianceRequirement.BOTH,
            compliance_item=self.item,
            operator=ComplianceRequirement.GTE,
            required_min=Decimal("100"),
            severity=ComplianceRequirement.INFO,
            message="At least 100 sq.m",
        )
        response = CaseItemResponse.objects.create(
            client_case=self.client_case,
            case=self.case,
            compliance_item=self.item,
            value_number=Decimal("150"),
            status=CaseItemResponse.SUBMITTED,
        )
        status, message, snapshot = evaluate_response(self.case, response)
        self.assertEqual(status, CaseItemResponse.PASS)
        self.assertIsNotNone(snapshot)

    def test_gte_fail(self):
        """GTE: value < required_min => FAIL (ERROR severity)."""
        ComplianceRequirement.objects.create(
            institute_type=self.institute_type,
            case_stage=CaseStage.NEW_INSTITUTION,
            state=None,
            hill_applicable=ComplianceRequirement.BOTH,
            compliance_item=self.item,
            operator=ComplianceRequirement.GTE,
            required_min=Decimal("100"),
            severity=ComplianceRequirement.ERROR,
            message="At least 100 sq.m required",
        )
        response = CaseItemResponse.objects.create(
            client_case=self.client_case,
            case=self.case,
            compliance_item=self.item,
            value_number=Decimal("50"),
            status=CaseItemResponse.SUBMITTED,
        )
        status, message, snapshot = evaluate_response(self.case, response)
        self.assertEqual(status, CaseItemResponse.FAIL)

    def test_between_pass(self):
        """BETWEEN: value in [min, max] => PASS."""
        ComplianceRequirement.objects.create(
            institute_type=self.institute_type,
            case_stage=CaseStage.NEW_INSTITUTION,
            state=None,
            hill_applicable=ComplianceRequirement.BOTH,
            compliance_item=self.item,
            operator=ComplianceRequirement.BETWEEN,
            required_min=Decimal("50"),
            required_max=Decimal("200"),
            severity=ComplianceRequirement.INFO,
            message="Between 50 and 200",
        )
        response = CaseItemResponse.objects.create(
            client_case=self.client_case,
            case=self.case,
            compliance_item=self.item,
            value_number=Decimal("100"),
            status=CaseItemResponse.SUBMITTED,
        )
        status, _, _ = evaluate_response(self.case, response)
        self.assertEqual(status, CaseItemResponse.PASS)

    def test_between_fail(self):
        """BETWEEN: value outside range => WARN/FAIL by severity."""
        ComplianceRequirement.objects.create(
            institute_type=self.institute_type,
            case_stage=CaseStage.NEW_INSTITUTION,
            state=None,
            hill_applicable=ComplianceRequirement.BOTH,
            compliance_item=self.item,
            operator=ComplianceRequirement.BETWEEN,
            required_min=Decimal("50"),
            required_max=Decimal("200"),
            severity=ComplianceRequirement.WARNING,
            message="Between 50 and 200",
        )
        response = CaseItemResponse.objects.create(
            client_case=self.client_case,
            case=self.case,
            compliance_item=self.item,
            value_number=Decimal("300"),
            status=CaseItemResponse.SUBMITTED,
        )
        status, _, _ = evaluate_response(self.case, response)
        self.assertEqual(status, CaseItemResponse.WARN)


class YesNoEvaluationTests(TestCase):
    """Test YES_REQUIRED for yes/no items."""

    def setUp(self):
        self.user = User.objects.create_user(username="testuser3", password="testpass")
        self.institute_type = InstituteType.objects.create(name="YN Type", slug="yn-type")
        self.state = State.objects.create(name="S", code="S", is_hill_state=False)
        self.block = ComplianceBlock.objects.create(name="Block")
        self.item = ComplianceItem.objects.create(
            compliance_block=self.block,
            label="Has NOC?",
            input_type=ComplianceItem.YES_NO,
        )
        self.client_case = ClientCase.objects.create(
            client=self.user,
            case_type=ClientCase.OTHER,
            title="YN Case",
            status=ClientCase.ACTIVE,
        )
        self.institution = Institution.objects.create(
            name="Inst",
            institute_type=self.institute_type,
            state=self.state,
            district="D1",
            is_hill_area=False,
        )
        self.case = Case.objects.create(
            client_case=self.client_case,
            institution=self.institution,
            owner=self.user,
            case_stage=CaseStage.NEW_INSTITUTION,
            status=Case.OPEN,
        )

    def test_yes_required_pass(self):
        """YES_REQUIRED: value_choice=Yes => PASS."""
        ComplianceRequirement.objects.create(
            institute_type=self.institute_type,
            case_stage=CaseStage.NEW_INSTITUTION,
            state=None,
            hill_applicable=ComplianceRequirement.BOTH,
            compliance_item=self.item,
            operator=ComplianceRequirement.YES_REQUIRED,
            severity=ComplianceRequirement.INFO,
            message="NOC required",
        )
        response = CaseItemResponse.objects.create(
            client_case=self.client_case,
            case=self.case,
            compliance_item=self.item,
            value_choice="Yes",
            status=CaseItemResponse.SUBMITTED,
        )
        status, _, _ = evaluate_response(self.case, response)
        self.assertEqual(status, CaseItemResponse.PASS)

    def test_yes_required_fail(self):
        """YES_REQUIRED: value_choice=No => FAIL (ERROR severity)."""
        ComplianceRequirement.objects.create(
            institute_type=self.institute_type,
            case_stage=CaseStage.NEW_INSTITUTION,
            state=None,
            hill_applicable=ComplianceRequirement.BOTH,
            compliance_item=self.item,
            operator=ComplianceRequirement.YES_REQUIRED,
            severity=ComplianceRequirement.ERROR,
            message="NOC required",
        )
        response = CaseItemResponse.objects.create(
            client_case=self.client_case,
            case=self.case,
            compliance_item=self.item,
            value_choice="No",
            status=CaseItemResponse.SUBMITTED,
        )
        status, _, _ = evaluate_response(self.case, response)
        self.assertEqual(status, CaseItemResponse.FAIL)


class NoRequirementTests(TestCase):
    """No requirement => NOT_EVALUATED and system does not crash."""

    def setUp(self):
        self.user = User.objects.create_user(username="testuser4", password="testpass")
        self.institute_type = InstituteType.objects.create(name="NoReq Type", slug="noreq-type")
        self.state = State.objects.create(name="S", code="S", is_hill_state=False)
        self.block = ComplianceBlock.objects.create(name="Block")
        self.item = ComplianceItem.objects.create(
            compliance_block=self.block,
            label="Free field",
            input_type=ComplianceItem.NUMBER,
        )
        self.client_case = ClientCase.objects.create(
            client=self.user,
            case_type=ClientCase.OTHER,
            title="NoReq Case",
            status=ClientCase.ACTIVE,
        )
        self.institution = Institution.objects.create(
            name="Inst",
            institute_type=self.institute_type,
            state=self.state,
            district="D1",
            is_hill_area=False,
        )
        self.case = Case.objects.create(
            client_case=self.client_case,
            institution=self.institution,
            owner=self.user,
            case_stage=CaseStage.NEW_INSTITUTION,
            status=Case.OPEN,
        )

    def test_no_requirement_returns_not_evaluated(self):
        """When no ComplianceRequirement exists for item, evaluate returns NOT_EVALUATED."""
        response = CaseItemResponse.objects.create(
            client_case=self.client_case,
            case=self.case,
            compliance_item=self.item,
            value_number=Decimal("100"),
            status=CaseItemResponse.SUBMITTED,
        )
        status, message, snapshot = evaluate_response(self.case, response)
        self.assertEqual(status, CaseItemResponse.NOT_EVALUATED)
        self.assertEqual(message, "")
        self.assertIsNone(snapshot)

    def test_evaluate_case_no_responses_no_crash(self):
        """evaluate_case(case) with no responses does not crash."""
        summary = evaluate_case(self.case)
        self.assertEqual(summary["pass"], 0)
        self.assertEqual(summary["warn"], 0)
        self.assertEqual(summary["fail"], 0)
        self.assertEqual(summary["not_evaluated"], 0)

    def test_evaluate_case_no_requirement_bulk_updates_not_evaluated(self):
        """evaluate_case sets NOT_EVALUATED for responses that have no requirement."""
        response = CaseItemResponse.objects.create(
            client_case=self.client_case,
            case=self.case,
            compliance_item=self.item,
            value_number=Decimal("99"),
            status=CaseItemResponse.SUBMITTED,
        )
        summary = evaluate_case(self.case)
        self.assertEqual(summary["not_evaluated"], 1)
        response.refresh_from_db()
        self.assertEqual(response.evaluation_status, CaseItemResponse.NOT_EVALUATED)


class LoginRedirectAndWizardTests(TestCase):
    """Test: 0 cases -> redirect to wizard; >=1 cases -> dashboard."""

    def setUp(self):
        self.user = User.objects.create_user(username="wizarduser", password="testpass", email="wizard@test.com")
        self.client = Client()
        self.client.force_login(self.user)

    def test_case_list_redirects_to_wizard_when_no_cases(self):
        """When user has 0 cases, GET / (case_list) redirects to wizard start."""
        response = self.client.get(reverse("compliance:case_list"))
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.url, reverse("compliance:wizard_start"))

    def test_case_list_shows_dashboard_when_has_cases(self):
        """When user has >=1 cases, GET / does not redirect to wizard (shows list or redirects to case detail)."""
        ClientCase.objects.create(
            client=self.user,
            case_type=ClientCase.OTHER,
            title="Existing Case",
            status=ClientCase.ACTIVE,
        )
        response = self.client.get(reverse("compliance:case_list"))
        # With 1 case, view auto-redirects to client_case_detail (302); with 2+ cases we get 200
        self.assertIn(response.status_code, (200, 302))
        if response.status_code == 302:
            self.assertNotEqual(response.url, reverse("compliance:wizard_start"))


class MissingFieldGuardTests(TestCase):
    """Test get_case_missing_fields and compliance guard redirect."""

    def setUp(self):
        self.user = User.objects.create_user(username="guarduser", password="testpass")
        self.state_plain = State.objects.create(name="Plain", code="PL", is_hill_state=False)
        self.state_hill = State.objects.create(name="Hill", code="HL", is_hill_state=True)
        self.institute_type = InstituteType.objects.create(name="Test Type", slug="test-type")

    def test_missing_all_returns_all_fields(self):
        """Empty ClientCase returns institute_name, institute_mode, case_type, state."""
        cc = ClientCase.objects.create(
            client=self.user,
            status=ClientCase.DRAFT,
            title="",
            case_type=ClientCase.OTHER,
        )
        missing = get_case_missing_fields(cc)
        self.assertIn("institute_name", missing)
        self.assertIn("institute_mode", missing)
        self.assertIn("case_type", missing)
        self.assertIn("state", missing)

    def test_complete_plain_state_no_hill_required(self):
        """When state is not hill, hill_status is not in missing."""
        cc = ClientCase.objects.create(
            client=self.user,
            status=ClientCase.DRAFT,
            title="",
            institute_name="ABC School",
            institute_mode="NEW",
            case_type=ClientCase.CBSE_SCHOOL,
            state=self.state_plain,
        )
        missing = get_case_missing_fields(cc)
        self.assertEqual(len(missing), 0)

    def test_hill_state_requires_hill_status(self):
        """When state is hill, missing includes hill_status if not set."""
        cc = ClientCase.objects.create(
            client=self.user,
            status=ClientCase.DRAFT,
            title="",
            institute_name="Hill School",
            institute_mode="NEW",
            case_type=ClientCase.OTHER,
            institute_type=self.institute_type,
            state=self.state_hill,
            hill_status="",
        )
        missing = get_case_missing_fields(cc)
        self.assertIn("hill_status", missing)

    def test_wizard_step_for_missing_returns_1_or_2(self):
        """get_wizard_step_for_missing_fields returns 1 when any field missing, 2 for confirm."""
        self.assertEqual(get_wizard_step_for_missing_fields(["institute_name"]), 1)
        self.assertEqual(get_wizard_step_for_missing_fields(["state"]), 1)
        self.assertEqual(get_wizard_step_for_missing_fields(["institute_name", "state"]), 1)
        self.assertEqual(get_wizard_step_for_missing_fields([]), 2)

    def test_compliance_detail_redirects_when_missing_fields(self):
        """Accessing client_case_detail with missing mandatory fields redirects to wizard step."""
        cc = ClientCase.objects.create(
            client=self.user,
            status=ClientCase.DRAFT,
            title="",
            institute_name="",
            case_type=ClientCase.OTHER,
        )
        self.client = Client()
        self.client.force_login(self.user)
        url = reverse("compliance:client_case_detail", kwargs={"client_case_id": cc.id})
        response = self.client.get(url)
        self.assertEqual(response.status_code, 302)
        self.assertIn("step", response.url)
