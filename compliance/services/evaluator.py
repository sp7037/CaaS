"""
Compliance evaluation service.
Evaluates CaseItemResponse values against admin-defined ComplianceRequirements.
"""

from decimal import Decimal
from django.db.models import Q, QuerySet
from django.utils import timezone

from compliance.models import (
    Case,
    CaseItemResponse,
    ComplianceItem,
    ComplianceRequirement,
)


def get_applicable_requirements(case: Case) -> QuerySet[ComplianceRequirement]:
    """
    Get ComplianceRequirements applicable to this case.
    Uses same filtering as get_applicable_compliance_items: institute_type, case_stage,
    (state match or null), hill_applicable logic.
    """
    institution = case.institution
    institute_type = institution.institute_type
    case_stage = case.case_stage
    state = institution.state
    is_hill_area = institution.is_hill_area

    rule_filter = Q(
        institute_type=institute_type,
        case_stage=case_stage,
        is_active=True,
    )
    rule_filter &= (Q(state=state) | Q(state__isnull=True))

    if is_hill_area:
        rule_filter &= (
            Q(hill_applicable=ComplianceRequirement.HILL_ONLY)
            | Q(hill_applicable=ComplianceRequirement.BOTH)
        )
    else:
        rule_filter &= (
            Q(hill_applicable=ComplianceRequirement.NON_HILL_ONLY)
            | Q(hill_applicable=ComplianceRequirement.BOTH)
        )

    return ComplianceRequirement.objects.filter(rule_filter).select_related(
        "compliance_item"
    )


def _status_from_severity(requirement: ComplianceRequirement, meets: bool) -> str:
    """Map severity + meets to evaluation status."""
    if meets:
        if requirement.severity == ComplianceRequirement.INFO:
            return CaseItemResponse.PASS
        if requirement.severity == ComplianceRequirement.WARNING:
            return CaseItemResponse.PASS  # requirement satisfied => pass
        return CaseItemResponse.PASS
    # Does not meet
    if requirement.severity == ComplianceRequirement.INFO:
        return CaseItemResponse.WARN  # treat INFO failure as warn
    if requirement.severity == ComplianceRequirement.WARNING:
        return CaseItemResponse.WARN
    return CaseItemResponse.FAIL


def _build_snapshot(requirement: ComplianceRequirement) -> dict:
    """Build required_snapshot dict for history."""
    return {
        "required_min": str(requirement.required_min) if requirement.required_min is not None else None,
        "required_max": str(requirement.required_max) if requirement.required_max is not None else None,
        "operator": requirement.operator,
        "message": requirement.message,
        "reference": requirement.reference or "",
    }


def evaluate_response(
    case: Case, response: CaseItemResponse
) -> tuple[str, str, dict | None]:
    """
    Evaluate a single CaseItemResponse against applicable ComplianceRequirement(s).
    Returns (status, message, snapshot).
    - If no applicable requirement: (NOT_EVALUATED, "", None).
    - If value missing: (NOT_EVALUATED, "", None).
    - Otherwise: (PASS|WARN|FAIL, message, snapshot).
    """
    requirements = get_applicable_requirements(case).filter(
        compliance_item=response.compliance_item
    )
    requirement = requirements.first()
    if not requirement:
        return (CaseItemResponse.NOT_EVALUATED, "", None)

    item = response.compliance_item
    snapshot = _build_snapshot(requirement)

    # NUMBER
    if item.input_type == ComplianceItem.NUMBER:
        value = response.value_number
        if value is None:
            return (CaseItemResponse.NOT_EVALUATED, "", None)
        val = value if isinstance(value, Decimal) else Decimal(str(value))
        if requirement.operator == ComplianceRequirement.GTE:
            min_val = requirement.required_min
            if min_val is None:
                return (CaseItemResponse.NOT_EVALUATED, "", None)
            min_dec = min_val if isinstance(min_val, Decimal) else Decimal(str(min_val))
            meets = val >= min_dec
        elif requirement.operator == ComplianceRequirement.LTE:
            max_val = requirement.required_max
            if max_val is None:
                return (CaseItemResponse.NOT_EVALUATED, "", None)
            max_dec = max_val if isinstance(max_val, Decimal) else Decimal(str(max_val))
            meets = val <= max_dec
        elif requirement.operator == ComplianceRequirement.EQ:
            eq_val = requirement.required_min
            if eq_val is None:
                return (CaseItemResponse.NOT_EVALUATED, "", None)
            eq_dec = eq_val if isinstance(eq_val, Decimal) else Decimal(str(eq_val))
            meets = val == eq_dec
        elif requirement.operator == ComplianceRequirement.BETWEEN:
            min_val = requirement.required_min
            max_val = requirement.required_max
            if min_val is None or max_val is None:
                return (CaseItemResponse.NOT_EVALUATED, "", None)
            min_dec = min_val if isinstance(min_val, Decimal) else Decimal(str(min_val))
            max_dec = max_val if isinstance(max_val, Decimal) else Decimal(str(max_val))
            meets = min_dec <= val <= max_dec
        else:
            return (CaseItemResponse.NOT_EVALUATED, "", None)
        status = _status_from_severity(requirement, meets)
        return (status, requirement.message, snapshot)

    # YES_NO
    if item.input_type == ComplianceItem.YES_NO:
        if requirement.operator == ComplianceRequirement.YES_REQUIRED:
            value = (response.value_choice or "").strip()
            if not value:
                return (CaseItemResponse.NOT_EVALUATED, "", None)
            meets = value.lower() == "yes"
            status = _status_from_severity(requirement, meets)
            return (status, requirement.message, snapshot)
        return (CaseItemResponse.NOT_EVALUATED, "", None)

    # CHOICE / TEXT with IN_LIST
    if requirement.operator == ComplianceRequirement.IN_LIST and requirement.required_text:
        raw = (response.value_choice or response.value_text or "").strip()
        if not raw:
            return (CaseItemResponse.NOT_EVALUATED, "", None)
        allowed = [x.strip() for x in requirement.required_text.split(",") if x.strip()]
        meets = raw in allowed
        status = _status_from_severity(requirement, meets)
        return (status, requirement.message, snapshot)

    return (CaseItemResponse.NOT_EVALUATED, "", None)


def evaluate_case(case: Case) -> dict:
    """
    Evaluate all CaseItemResponses for this case. Bulk update evaluation fields.
    Only evaluates responses that have a value (or always if value exists).
    Returns summary: { "pass": n, "warn": n, "fail": n, "not_evaluated": n }.
    """
    responses = CaseItemResponse.objects.filter(case=case).select_related(
        "compliance_item"
    )
    now = timezone.now()
    summary = {"pass": 0, "warn": 0, "fail": 0, "not_evaluated": 0}
    to_update = []

    for response in responses:
        # Only evaluate if there's something to evaluate (value present or we still set NOT_EVALUATED)
        status, message, snapshot = evaluate_response(case, response)
        response.evaluation_status = status
        response.evaluation_message = message
        response.evaluated_at = now
        response.required_snapshot = snapshot
        if status == CaseItemResponse.PASS:
            summary["pass"] += 1
        elif status == CaseItemResponse.WARN:
            summary["warn"] += 1
        elif status == CaseItemResponse.FAIL:
            summary["fail"] += 1
        else:
            summary["not_evaluated"] += 1
        to_update.append(response)

    if to_update:
        CaseItemResponse.objects.bulk_update(
            to_update,
            ["evaluation_status", "evaluation_message", "evaluated_at", "required_snapshot"],
        )

    return summary
