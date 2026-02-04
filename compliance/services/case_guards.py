"""
Case mandatory-field checks and wizard guards.
Used by dashboard, compliance views, and wizard step routing.
"""

from compliance.models import ClientCase, HillStatus, State


def _state_requires_hill_status(client_case: ClientCase) -> bool:
    """Return True if case_type/state combination requires hill_status to be set."""
    if not client_case.state_id:
        return False
    try:
        state = client_case.state
    except State.DoesNotExist:
        return False
    # When state is a hill state, we require explicit HILL/NON_HILL
    return state.is_hill_state


def get_case_missing_fields(client_case: ClientCase) -> list[str]:
    """
    Return list of missing mandatory field names for a ClientCase.
    Mandatory: institute_name, institute_mode, case_type (or institute_type), state.
    hill_status is mandatory only when state requires it (e.g. hill states).
    """
    missing = []
    if not (client_case.institute_name or "").strip():
        missing.append("institute_name")
    if not (client_case.institute_mode or "").strip():
        missing.append("institute_mode")
    # case_type or institute_type (wizard uses institute_type; we treat OTHER as "not chosen")
    has_case_type = (
        client_case.institute_type_id
        or (client_case.case_type and client_case.case_type != ClientCase.OTHER)
    )
    if not has_case_type:
        missing.append("case_type")
    if not client_case.state_id:
        missing.append("state")
    if _state_requires_hill_status(client_case):
        if not (client_case.hill_status or "").strip() or client_case.hill_status == HillStatus.NA:
            missing.append("hill_status")
    return missing


def case_has_mandatory_data(client_case: ClientCase) -> bool:
    """Return True if case has all mandatory fields filled (no missing)."""
    return len(get_case_missing_fields(client_case)) == 0


def get_wizard_step_for_missing_fields(missing: list[str]) -> int:
    """
    Return the wizard step (1 or 2) that should be shown next.
    Step 1: institute + state + case type + hill; Step 2: confirm.
    """
    if missing:
        return 1
    return 2
