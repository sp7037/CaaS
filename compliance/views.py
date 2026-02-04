"""
CaaS Client Views: Template-based guided compliance flow.
All logic is server-side, driven by ComplianceRule.
"""

import os
import re
from django.contrib.auth.decorators import login_required, user_passes_test
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db.models import Q, Count
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_http_methods

from .forms import WizardCallbackForm, WizardStep1Form
from .models import (
    Case as CaseModel,
    CaseItemAttachment,
    CaseItemResponse,
    CaseMessage,
    CaseStage,
    CaseThread,
    CaseWizardProgress,
    CallbackRequest,
    ClientCase,
    ComplianceBlock,
    ComplianceItem,
    ComplianceRule,
    InstituteMode,
    InstituteType,
    Institution,
    Query,
    State,
)
from .services.case_guards import (
    get_case_missing_fields,
    get_wizard_step_for_missing_fields,
)
from .services.evaluator import evaluate_case


def _institute_type_to_case_type(institute_type):
    """Map InstituteType to ClientCase.case_type choice."""
    if not institute_type:
        return ClientCase.OTHER
    name_lower = institute_type.name.lower()
    if "cbse" in name_lower or "school" in name_lower:
        return ClientCase.CBSE_SCHOOL
    if "law" in name_lower:
        return ClientCase.LAW_COLLEGE
    if "nursing" in name_lower:
        return ClientCase.NURSING
    if "pharmacy" in name_lower:
        return ClientCase.PHARMACY_COLLEGE
    if "b.ed" in name_lower or "bed" in name_lower:
        return ClientCase.B_ED
    return ClientCase.OTHER


def _institute_mode_to_case_stage(mode):
    """Map InstituteMode to CaseStage."""
    if mode == InstituteMode.NEW:
        return CaseStage.NEW_INSTITUTION
    if mode == InstituteMode.EXISTING:
        return CaseStage.EXISTING_INSTITUTION
    if mode == InstituteMode.PLANNING:
        return CaseStage.FUTURE_PLANNING
    return CaseStage.NEW_INSTITUTION


def _get_next_case_number(user):
    """Return next unique case number for user by parsing existing titles (Case #NNNN)."""
    pattern = re.compile(r"Case\s*#\s*(\d+)", re.IGNORECASE)
    existing = ClientCase.objects.filter(client=user).values_list("title", flat=True)
    numbers = []
    for title in existing:
        if not title:
            continue
        match = pattern.search(title)
        if match:
            numbers.append(int(match.group(1)))
    return max(numbers, default=0) + 1


@login_required
def case_list_view(request):
    """Show user's client cases. If 0 cases, redirect to wizard; else show dashboard."""
    # If user has no cases, show wizard (not dashboard)
    case_count = ClientCase.objects.filter(client=request.user, archived=False).count()
    if case_count == 0:
        return redirect("compliance:wizard_start")

    # Get filter and sort parameters
    status_filter = request.GET.get("status", "")
    sort_by = request.GET.get("sort", "activity")  # activity, created, status
    
    # Get client cases (exclude empty DRAFT from abandoned wizard starts)
    client_cases = ClientCase.objects.filter(
        client=request.user,
        archived=False
    ).select_related("client", "institute_type", "state").exclude(
        Q(status=ClientCase.DRAFT)
        & (Q(institute_name="") | Q(institute_name__isnull=True))
        & Q(institute_type__isnull=True)
        & Q(state__isnull=True)
    )
    
    # Apply status filter
    if status_filter and status_filter in [c[0] for c in ClientCase.STATUS_CHOICES]:
        client_cases = client_cases.filter(status=status_filter)
    
    # Calculate progress for each case
    for client_case in client_cases:
        # Get all applicable compliance items for cases in this client_case
        cases = CaseModel.objects.filter(client_case=client_case)
        if cases.exists():
            # Get all compliance items applicable to any case in this client_case
            applicable_items = set()
            for case in cases:
                items = get_applicable_compliance_items(case)
                applicable_items.update(items.values_list("id", flat=True))
            
            # Count submitted items
            total_items = len(applicable_items)
            submitted_items = CaseItemResponse.objects.filter(
                client_case=client_case,
                compliance_item_id__in=applicable_items,
                status__in=["SUBMITTED", "UNDER_REVIEW"]
            ).count()
            
            # Calculate progress
            if total_items > 0:
                client_case.progress = int((submitted_items / total_items) * 100)
            else:
                client_case.progress = 0
            
            # Update progress_percent in database
            if client_case.progress_percent != client_case.progress:
                client_case.progress_percent = client_case.progress
                client_case.save(update_fields=["progress_percent"])
        else:
            client_case.progress = 0
    
    # Sort cases
    if sort_by == "created":
        client_cases = client_cases.order_by("-created_at")
    elif sort_by == "status":
        # Sort by status priority: ACTIVE > WAITING_CLIENT > WAITING_ADMIN > ON_HOLD > COMPLETED > DRAFT > CANCELLED
        status_order = {
            ClientCase.ACTIVE: 1,
            ClientCase.WAITING_CLIENT: 2,
            ClientCase.WAITING_ADMIN: 3,
            ClientCase.ON_HOLD: 4,
            ClientCase.COMPLETED: 5,
            ClientCase.DRAFT: 6,
            ClientCase.CANCELLED: 7,
        }
        client_cases = sorted(client_cases, key=lambda x: status_order.get(x.status, 99))
    else:  # activity (default)
        client_cases = client_cases.order_by("-last_activity_at", "-created_at")
    
    # Auto-select if only one case
    if client_cases.count() == 1:
        selected_case = client_cases.first()
        # Store in session
        request.session["selected_client_case_id"] = str(selected_case.id)
        return redirect("compliance:client_case_detail", client_case_id=selected_case.id)
    
    # Get selected case from session
    selected_case_id = request.session.get("selected_client_case_id")
    selected_case = None
    if selected_case_id:
        try:
            selected_case = ClientCase.objects.get(id=selected_case_id, client=request.user)
        except ClientCase.DoesNotExist:
            pass

    # Enrich each case with missing fields and CTA type (for dashboard banners)
    for cc in client_cases:
        cc.missing_fields = get_case_missing_fields(cc)
        cc.has_mandatory_complete = len(cc.missing_fields) == 0
        cc.has_cases = CaseModel.objects.filter(client_case=cc).exists()

    return render(request, "compliance/case_list.html", {
        "client_cases": client_cases,
        "selected_case": selected_case,
        "status_filter": status_filter,
        "sort_by": sort_by,
    })


# --- Start Case Wizard (first-time / new case) ---

WIZARD_SESSION_KEY = "wizard_client_case_id"


def _get_wizard_client_case(request):
    """Return ClientCase for current wizard from session, or None."""
    case_id = request.session.get(WIZARD_SESSION_KEY)
    if not case_id:
        return None
    try:
        return ClientCase.objects.get(id=case_id, client=request.user)
    except (ClientCase.DoesNotExist, ValueError):
        return None


@login_required
def wizard_start_view(request):
    """Create a new DRAFT ClientCase + CaseWizardProgress, redirect to step 1."""
    client_case = ClientCase.objects.create(
        client=request.user,
        status=ClientCase.DRAFT,
        title="",
        case_type=ClientCase.OTHER,
    )
    CaseWizardProgress.objects.create(
        client_case=client_case,
        current_step=1,
        is_completed=False,
    )
    request.session[WIZARD_SESSION_KEY] = str(client_case.id)
    request.session["selected_client_case_id"] = str(client_case.id)
    return redirect("compliance:wizard_step1")


@login_required
def wizard_step1_view(request):
    """Step 1: Institute – mode, name, state, case type, hill status (if relevant)."""
    client_case = _get_wizard_client_case(request)
    if not client_case:
        messages.warning(request, "Please start the wizard from the beginning.")
        return redirect("compliance:wizard_start")

    if request.method == "POST":
        form = WizardStep1Form(request.POST)
        if form.is_valid():
            client_case.institute_mode = form.cleaned_data["institute_mode"]
            client_case.institute_name = form.cleaned_data["institute_name"].strip()
            client_case.state = form.cleaned_data["state"]
            client_case.institute_type = form.cleaned_data["institute_type"]
            client_case.case_type = _institute_type_to_case_type(form.cleaned_data["institute_type"])
            client_case.hill_status = form.cleaned_data.get("hill_status") or "NA"
            client_case.save(update_fields=["institute_mode", "institute_name", "state", "institute_type", "case_type", "hill_status"])
            progress = client_case.wizard_progress
            progress.current_step = 2
            progress.save(update_fields=["current_step"])
            return redirect("compliance:wizard_step2")
    else:
        form = WizardStep1Form(initial={
            "institute_mode": client_case.institute_mode or "",
            "institute_name": client_case.institute_name or "",
            "state": client_case.state_id,
            "institute_type": client_case.institute_type_id,
            "hill_status": client_case.hill_status or "",
        })
        if client_case.state and getattr(client_case.state, "is_hill_state", False):
            form.fields["hill_status"].required = True

    return render(request, "compliance/wizard_step1.html", {
        "form": form,
        "client_case": client_case,
        "step": 1,
        "total_steps": 2,
    })


@login_required
def wizard_step2_view(request):
    """Step 2: Confirm summary. CTA: Show Me Compliances | Request Free Call Back."""
    client_case = _get_wizard_client_case(request)
    if not client_case:
        messages.warning(request, "Please start the wizard from the beginning.")
        return redirect("compliance:wizard_start")

    progress = getattr(client_case, "wizard_progress", None)
    if progress and progress.current_step < 2:
        return redirect("compliance:wizard_step1")

    missing = get_case_missing_fields(client_case)
    if missing:
        messages.warning(request, "Please complete all mandatory fields first.")
        return redirect("compliance:wizard_step1")

    case_type_display = (
        client_case.institute_type.name if client_case.institute_type else client_case.get_case_type_display()
    )
    state_display = client_case.state.name if client_case.state else ""
    institute_mode_display = dict(InstituteMode.CHOICES).get(client_case.institute_mode, client_case.institute_mode)

    if request.method == "POST":
        action = request.POST.get("action")
        if action == "compliances":
            # Create Institution + Case, set ACTIVE, redirect to compliance blocks (client_case_detail)
            from .models import HillStatus
            institute_type = client_case.institute_type
            state = client_case.state
            if not institute_type or not state:
                messages.error(request, "Missing institute type or state.")
                return redirect("compliance:wizard_step1")
            is_hill = (client_case.hill_status or "").strip() == HillStatus.HILL
            institution = Institution.objects.create(
                name=client_case.institute_name,
                institute_type=institute_type,
                state=state,
                district=client_case.district or "—",
                is_hill_area=is_hill,
            )
            case_stage = _institute_mode_to_case_stage(client_case.institute_mode)
            case = CaseModel.objects.create(
                client_case=client_case,
                institution=institution,
                case_stage=case_stage,
                owner=request.user,
                status=CaseModel.OPEN,
            )
            if not client_case.title:
                next_num = _get_next_case_number(request.user)
                case_type_display_title = institute_type.name
                client_case.title = f"{case_type_display_title} Compliance – Case #{next_num:04d}"
                client_case.save(update_fields=["title"])
            client_case.status = ClientCase.ACTIVE
            client_case.save(update_fields=["status"])
            progress = client_case.wizard_progress
            progress.is_completed = True
            progress.completed_at = timezone.now()
            progress.save(update_fields=["is_completed", "completed_at"])
            request.session.pop(WIZARD_SESSION_KEY, None)
            request.session["selected_client_case_id"] = str(client_case.id)
            messages.success(request, "Your case is ready. You can now complete compliance blocks.")
            return redirect("compliance:client_case_detail", client_case_id=client_case.id)
    return render(request, "compliance/wizard_step2.html", {
        "client_case": client_case,
        "case_type_display": case_type_display,
        "state_display": state_display,
        "institute_mode_display": institute_mode_display,
        "step": 2,
        "total_steps": 2,
    })


@login_required
def wizard_step3_view(request):
    """Legacy: step 3 URL redirects to step 2 (confirm)."""
    return redirect("compliance:wizard_step2")


@login_required
def wizard_callback_form_view(request):
    """Request Free Call Back: collect 10-digit mobile number, then create CallbackRequest."""
    client_case = _get_wizard_client_case(request)
    if not client_case:
        messages.warning(request, "Please start the wizard from the beginning.")
        return redirect("compliance:wizard_start")

    missing = get_case_missing_fields(client_case)
    if missing:
        return redirect("compliance:wizard_step1")

    case_type_display = (
        client_case.institute_type.name if client_case.institute_type else client_case.get_case_type_display()
    )
    state_name = client_case.state.name if client_case.state else ""

    if request.method == "POST":
        form = WizardCallbackForm(request.POST)
        if form.is_valid():
            phone = form.cleaned_data["phone"].strip()
            CallbackRequest.objects.create(
                user=request.user,
                client_case=client_case,
                institute_name=client_case.institute_name,
                institute_mode=client_case.institute_mode,
                case_type=case_type_display,
                state_name=state_name,
                hill_status=client_case.hill_status or "",
                email=getattr(request.user, "email", "") or "",
                phone=phone,
                note="",
                status=CallbackRequest.NEW,
            )
            client_case.status = ClientCase.ON_HOLD
            client_case.save(update_fields=["status"])
            progress = client_case.wizard_progress
            progress.is_completed = True
            progress.completed_at = timezone.now()
            progress.save(update_fields=["is_completed", "completed_at"])
            request.session.pop(WIZARD_SESSION_KEY, None)
            return redirect("compliance:wizard_callback_thankyou")
    else:
        form = WizardCallbackForm()

    return render(request, "compliance/wizard_callback_form.html", {
        "form": form,
        "client_case": client_case,
        "case_type_display": case_type_display,
        "state_display": state_name,
    })


@login_required
def wizard_callback_thankyou_view(request):
    """Thank-you page after requesting a call back; link to dashboard."""
    return render(request, "compliance/wizard_callback_thankyou.html", {})


@login_required
def wizard_continue_view(request, client_case_id):
    """Resume wizard for an incomplete case (from dashboard 'Continue Setup')."""
    client_case = get_object_or_404(
        ClientCase.objects.filter(client=request.user),
        pk=client_case_id,
    )
    request.session[WIZARD_SESSION_KEY] = str(client_case.id)
    progress, _ = CaseWizardProgress.objects.get_or_create(
        client_case=client_case,
        defaults={"current_step": 1, "is_completed": False},
    )
    missing = get_case_missing_fields(client_case)
    step = get_wizard_step_for_missing_fields(missing)
    if step == 1:
        return redirect("compliance:wizard_step1")
    return redirect("compliance:wizard_step2")


@login_required
def client_case_select_view(request, client_case_id):
    """Select/switch to a ClientCase."""
    client_case = get_object_or_404(
        ClientCase.objects.filter(client=request.user),
        pk=client_case_id,
    )
    request.session["selected_client_case_id"] = str(client_case.id)
    return redirect("compliance:client_case_detail", client_case_id=client_case.id)


@login_required
def client_case_detail_view(request, client_case_id):
    """Show ClientCase details with compliance blocks and progress."""
    client_case = get_object_or_404(
        ClientCase.objects.filter(client=request.user).select_related("state", "institute_type"),
        pk=client_case_id,
    )

    # Guard: mandatory fields must be complete before viewing compliance
    missing = get_case_missing_fields(client_case)
    if missing:
        request.session[WIZARD_SESSION_KEY] = str(client_case.id)
        progress, _ = CaseWizardProgress.objects.get_or_create(
            client_case=client_case,
            defaults={"current_step": 1, "is_completed": False},
        )
        step = get_wizard_step_for_missing_fields(missing)
        messages.warning(request, "Please complete institute details first.")
        if step == 1:
            return redirect("compliance:wizard_step1")
        return redirect("compliance:wizard_step2")

    # Store in session
    request.session["selected_client_case_id"] = str(client_case.id)

    # Handle "Submit compliances" from callback-only case (no Institution yet)
    if request.method == "POST" and request.POST.get("action") == "create_from_wizard":
        from .models import HillStatus
        institute_type = client_case.institute_type
        state = client_case.state
        if not institute_type or not state:
            messages.error(request, "Missing institute type or state. Please complete the wizard first.")
            return redirect("compliance:wizard_step1")
        is_hill = (client_case.hill_status or "").strip() == HillStatus.HILL
        institution = Institution.objects.create(
            name=client_case.institute_name,
            institute_type=institute_type,
            state=state,
            district=client_case.district or "—",
            is_hill_area=is_hill,
        )
        case_stage = _institute_mode_to_case_stage(client_case.institute_mode)
        CaseModel.objects.create(
            client_case=client_case,
            institution=institution,
            case_stage=case_stage,
            owner=request.user,
            status=CaseModel.OPEN,
        )
        if not client_case.title:
            next_num = _get_next_case_number(request.user)
            case_type_display_title = institute_type.name
            client_case.title = f"{case_type_display_title} Compliance – Case #{next_num:04d}"
            client_case.save(update_fields=["title"])
        client_case.status = ClientCase.ACTIVE
        client_case.save(update_fields=["status"])
        progress = getattr(client_case, "wizard_progress", None)
        if progress:
            progress.is_completed = True
            progress.completed_at = timezone.now()
            progress.save(update_fields=["is_completed", "completed_at"])
        messages.success(request, "Your case is ready. You can now complete compliance blocks below.")
        return redirect("compliance:client_case_detail", client_case_id=client_case.id)

    # Get all client cases for switcher
    all_client_cases = ClientCase.objects.filter(
        client=request.user,
        archived=False
    ).order_by("-last_activity_at")[:5]
    
    # Get all cases for this client_case
    cases = CaseModel.objects.filter(
        client_case=client_case,
        owner=request.user
    ).select_related(
        "institution", "institution__institute_type", "institution__state"
    )
    
    # Get applicable compliance items across all cases
    applicable_items = set()
    for case in cases:
        items = get_applicable_compliance_items(case)
        applicable_items.update(items.values_list("id", flat=True))
    
    applicable_items = ComplianceItem.objects.filter(id__in=applicable_items).select_related("compliance_block")
    
    # Group by compliance block and compliance health
    responses_for_case = CaseItemResponse.objects.filter(
        client_case=client_case,
        compliance_item__in=applicable_items,
    ).select_related("compliance_item", "compliance_item__compliance_block")
    eval_counts = {"pass": 0, "warn": 0, "fail": 0, "not_evaluated": 0}
    needs_attention_list = []  # top 5 (block_name, item_label, status)
    blocks_with_warn_fail = set()

    for resp in responses_for_case:
        s = (resp.evaluation_status or CaseItemResponse.NOT_EVALUATED).strip() or CaseItemResponse.NOT_EVALUATED
        if s == CaseItemResponse.PASS:
            eval_counts["pass"] += 1
        elif s == CaseItemResponse.WARN:
            eval_counts["warn"] += 1
            blocks_with_warn_fail.add(resp.compliance_item.compliance_block_id)
            needs_attention_list.append({
                "block_name": resp.compliance_item.compliance_block.name,
                "item_label": resp.compliance_item.label,
                "status": s,
            })
        elif s == CaseItemResponse.FAIL:
            eval_counts["fail"] += 1
            blocks_with_warn_fail.add(resp.compliance_item.compliance_block_id)
            needs_attention_list.append({
                "block_name": resp.compliance_item.compliance_block.name,
                "item_label": resp.compliance_item.label,
                "status": s,
            })
        else:
            eval_counts["not_evaluated"] += 1

    needs_attention_list = needs_attention_list[:5]

    blocks_with_status = []
    for block in ComplianceBlock.objects.filter(
        items__in=applicable_items
    ).distinct().order_by("name"):
        block_items = applicable_items.filter(compliance_block=block)
        submitted_count = CaseItemResponse.objects.filter(
            client_case=client_case,
            compliance_item__in=block_items,
            status__in=["SUBMITTED", "UNDER_REVIEW"],
        ).count()
        has_warn_fail = block.id in blocks_with_warn_fail

        blocks_with_status.append({
            "block": block,
            "total_items": block_items.count(),
            "submitted_items": submitted_count,
            "progress": int((submitted_count / block_items.count() * 100)) if block_items.count() > 0 else 0,
            "has_warn_fail": has_warn_fail,
        })

    # Overall progress
    total_items = applicable_items.count()
    total_submitted = CaseItemResponse.objects.filter(
        client_case=client_case,
        compliance_item__in=applicable_items,
        status__in=["SUBMITTED", "UNDER_REVIEW"],
    ).count()
    overall_progress = int((total_submitted / total_items * 100)) if total_items > 0 else 0
    
    # Update progress_percent
    if client_case.progress_percent != overall_progress:
        client_case.progress_percent = overall_progress
        client_case.save(update_fields=["progress_percent"])
    
    # Get or create thread
    thread, created = CaseThread.objects.get_or_create(client_case=client_case)
    
    # Handle message submission
    if request.method == "POST" and "message_text" in request.POST:
        message_text = request.POST.get("message_text", "").strip()
        attachment = request.FILES.get("message_attachment")
        
        if message_text:
            # Validate attachment if provided
            if attachment:
                ext = os.path.splitext(attachment.name)[1].lower()
                if ext not in [".pdf", ".jpg", ".jpeg", ".png"]:
                    messages.error(request, "Only PDF and image files are allowed for messages.")
                    attachment = None
                elif attachment.size > 2 * 1024 * 1024:  # 2MB
                    messages.error(request, "Attachment size must not exceed 2MB.")
                    attachment = None
            
            # Create message
            CaseMessage.objects.create(
                thread=thread,
                sender_type=CaseMessage.CLIENT,
                message_text=message_text,
                attachment=attachment,
                is_read_by_client=True,  # Client has read their own message
            )
            
            # Update thread and client_case
            thread.unread_for_admin += 1
            thread.save()
            client_case.last_activity_at = timezone.now()
            client_case.save(update_fields=["last_activity_at"])
            
            messages.success(request, "Message sent successfully.")
            return redirect("compliance:client_case_detail", client_case_id=client_case.id)
    
    # Mark all admin messages as read by client
    unread_admin_messages = thread.messages.filter(
        sender_type=CaseMessage.ADMIN,
        is_read_by_client=False
    )
    if unread_admin_messages.exists():
        unread_admin_messages.update(is_read_by_client=True)
        thread.unread_for_client = 0
        thread.save()

    # Get thread messages
    thread_messages = thread.messages.all().order_by("created_at")

    # Callback-only case: no Institution yet but wizard data present → show CTA to submit compliances
    show_submit_compliances_cta = False
    case_type_display = ""
    state_display = ""
    institute_mode_display = ""
    if not cases.exists() and (client_case.institute_name or client_case.institute_type_id or client_case.state_id):
        show_submit_compliances_cta = True
        case_type_display = (
            client_case.institute_type.name if client_case.institute_type else client_case.get_case_type_display()
        )
        state_display = client_case.state.name if client_case.state else ""
        institute_mode_display = dict(InstituteMode.CHOICES).get(client_case.institute_mode, client_case.institute_mode or "—")

    # Persistent CTA: show "Complete compliances to get further assistance" until 100% complete
    show_complete_compliances_cta = total_items > 0 and overall_progress < 100
    first_block_id = None
    if show_complete_compliances_cta and blocks_with_status:
        first_block_id = blocks_with_status[0]["block"].id

    return render(
        request,
        "compliance/client_case_detail.html",
        {
            "client_case": client_case,
            "all_client_cases": all_client_cases,
            "cases": cases,
            "blocks_with_status": blocks_with_status,
            "overall_progress": overall_progress,
            "total_items": total_items,
            "total_submitted": total_submitted,
            "thread": thread,
            "thread_messages": thread_messages,
            "compliance_health": eval_counts,
            "needs_attention_list": needs_attention_list,
            "show_submit_compliances_cta": show_submit_compliances_cta,
            "show_complete_compliances_cta": show_complete_compliances_cta,
            "first_block_id": first_block_id,
            "case_type_display": case_type_display,
            "state_display": state_display,
            "institute_mode_display": institute_mode_display,
        },
    )


@login_required
def case_detail_view(request, case_id):
    """Show case details with compliance blocks and progress (legacy - redirects to ClientCase)."""
    case = get_object_or_404(
        CaseModel.objects.filter(owner=request.user).select_related(
            "client_case", "institution", "institution__institute_type", "institution__state"
        ),
        pk=case_id,
    )
    # Redirect to ClientCase detail
    return redirect("compliance:client_case_detail", client_case_id=case.client_case.id)

    # Handle message submission
    if request.method == "POST" and "message_text" in request.POST:
        message_text = request.POST.get("message_text", "").strip()
        attachment = request.FILES.get("message_attachment")
        
        if message_text:
            # Get or create thread
            thread, created = CaseThread.objects.get_or_create(case=case)
            
            # Validate attachment if provided
            if attachment:
                ext = os.path.splitext(attachment.name)[1].lower()
                if ext not in [".pdf", ".jpg", ".jpeg", ".png"]:
                    messages.error(request, "Only PDF and image files are allowed for messages.")
                    attachment = None
                elif attachment.size > 2 * 1024 * 1024:  # 2MB
                    messages.error(request, "Attachment size must not exceed 2MB.")
                    attachment = None
            
            # Create message
            CaseMessage.objects.create(
                thread=thread,
                sender_type=CaseMessage.CLIENT,
                message_text=message_text,
                attachment=attachment,
                is_read_by_client=True,  # Client has read their own message
            )
            
            # Update thread
            thread.unread_for_admin += 1
            thread.save()
            
            messages.success(request, "Message sent successfully.")
            return redirect("compliance:case_detail", case_id=case.id)
    
    # Get or create thread
    thread, created = CaseThread.objects.get_or_create(case=case)
    
    # Mark all admin messages as read by client
    unread_admin_messages = thread.messages.filter(
        sender_type=CaseMessage.ADMIN,
        is_read_by_client=False
    )
    if unread_admin_messages.exists():
        unread_admin_messages.update(is_read_by_client=True)
        thread.unread_for_client = 0
        thread.save()

    # Get applicable compliance items via ComplianceRule
    applicable_items = get_applicable_compliance_items(case)

    # Group by compliance block
    blocks_with_status = []
    for block in ComplianceBlock.objects.filter(
        items__in=applicable_items
    ).distinct().order_by("name"):
        block_items = applicable_items.filter(compliance_block=block)
        submitted_count = CaseItemResponse.objects.filter(
            case=case,
            compliance_item__in=block_items,
            status__in=["SUBMITTED", "UNDER_REVIEW"],
        ).count()

        blocks_with_status.append({
            "block": block,
            "total_items": block_items.count(),
            "submitted_items": submitted_count,
            "progress": int((submitted_count / block_items.count() * 100)) if block_items.count() > 0 else 0,
        })

    # Overall progress
    total_items = applicable_items.count()
    total_submitted = CaseItemResponse.objects.filter(
        case=case,
        compliance_item__in=applicable_items,
        status__in=["SUBMITTED", "UNDER_REVIEW"],
    ).count()
    overall_progress = int((total_submitted / total_items * 100)) if total_items > 0 else 0

    # Get thread messages
    thread_messages = thread.messages.all().order_by("created_at")

    return render(
        request,
        "compliance/case_detail.html",
        {
            "case": case,
            "blocks_with_status": blocks_with_status,
            "overall_progress": overall_progress,
            "total_items": total_items,
            "total_submitted": total_submitted,
            "thread": thread,
            "thread_messages": thread_messages,
        },
    )


@login_required
def compliance_block_view(request, client_case_id, block_id):
    """Show compliance items for a block, render forms dynamically."""
    client_case = get_object_or_404(
        ClientCase.objects.filter(client=request.user).select_related("state", "institute_type"),
        pk=client_case_id,
    )
    missing = get_case_missing_fields(client_case)
    if missing:
        request.session[WIZARD_SESSION_KEY] = str(client_case.id)
        step = get_wizard_step_for_missing_fields(missing)
        messages.warning(request, "Please complete institute details first.")
        if step == 1:
            return redirect("compliance:wizard_step1")
        return redirect("compliance:wizard_step2")
    block = get_object_or_404(ComplianceBlock, pk=block_id)

    # Get all cases for this client_case
    cases = CaseModel.objects.filter(
        client_case=client_case,
        owner=request.user
    )
    
    # Get applicable items across all cases
    applicable_items = set()
    for case in cases:
        items = get_applicable_compliance_items(case)
        applicable_items.update(items.values_list("id", flat=True))
    
    applicable_items = ComplianceItem.objects.filter(id__in=applicable_items).select_related("compliance_block")
    block_items = applicable_items.filter(compliance_block=block).order_by("label")

    if request.method == "POST":
        upload_errors = []
        # Save responses
        for item in block_items:
            # Get the first case that applies to this item (or create a default one)
            case = cases.first()
            if not case:
                messages.error(request, "No case found for this client case.")
                return redirect("compliance:client_case_detail", client_case_id=client_case.id)
            
            response, created = CaseItemResponse.objects.get_or_create(
                client_case=client_case,
                case=case,
                compliance_item=item,
            )

            # Update based on input_type
            if item.input_type == ComplianceItem.NUMBER:
                value = request.POST.get(f"item_{item.id}")
                if value:
                    try:
                        response.value_number = float(value)
                        response.status = CaseItemResponse.SUBMITTED
                    except ValueError:
                        pass
            elif item.input_type == ComplianceItem.YES_NO:
                value = request.POST.get(f"item_{item.id}")
                response.value_choice = value if value in ["Yes", "No"] else ""
                if value:
                    response.status = CaseItemResponse.SUBMITTED
            elif item.input_type == ComplianceItem.TEXT:
                value = request.POST.get(f"item_{item.id}", "").strip()
                response.value_text = value
                if value:
                    response.status = CaseItemResponse.SUBMITTED
            elif item.input_type == ComplianceItem.CHOICE:
                value = request.POST.get(f"item_{item.id}", "").strip()
                response.value_choice = value
                if value:
                    response.status = CaseItemResponse.SUBMITTED
            elif item.input_type == ComplianceItem.FILE:
                if f"item_{item.id}" in request.FILES:
                    response.uploaded_file = request.FILES[f"item_{item.id}"]
                    response.status = CaseItemResponse.SUBMITTED

            response.save()

            # Handle optional PDF attachments for this item
            attachments_key = f"attachments_{item.id}"
            if attachments_key in request.FILES:
                files = request.FILES.getlist(attachments_key)
                for uploaded_file in files:
                    # Validate file
                    ext = os.path.splitext(uploaded_file.name)[1].lower()
                    if ext != ".pdf":
                        upload_errors.append(f"{uploaded_file.name}: Only PDF files are allowed.")
                        continue
                    
                    if uploaded_file.size > CaseItemAttachment.MAX_FILE_SIZE:
                        upload_errors.append(
                            f"{uploaded_file.name}: File size exceeds 2MB (current: {uploaded_file.size / 1024 / 1024:.2f}MB)."
                        )
                        continue
                    
                    # Save attachment
                    try:
                        CaseItemAttachment.objects.create(
                            response=response,
                            file=uploaded_file,
                            original_name=uploaded_file.name,
                            file_size=uploaded_file.size,
                        )
                    except Exception as e:
                        upload_errors.append(f"{uploaded_file.name}: Error saving file - {str(e)}")

        if upload_errors:
            for error in upload_errors:
                messages.error(request, error)
        else:
            messages.success(request, "Responses saved successfully.")
            # Update last_activity_at
            client_case.last_activity_at = timezone.now()
            client_case.save(update_fields=["last_activity_at"])
            # Run compliance evaluation for the case used for responses
            case = cases.first()
            if case:
                evaluate_case(case)

        return redirect("compliance:client_case_detail", client_case_id=client_case.id)

    # Get existing responses and attach to items
    existing_responses_dict = {
        resp.compliance_item_id: resp
        for resp in CaseItemResponse.objects.filter(
            client_case=client_case, compliance_item__in=block_items
        )
    }

    # Attach response and attachments to each item for easier template access
    items_with_responses = []
    for item in block_items:
        response = existing_responses_dict.get(item.id)
        attachments = []
        if response:
            attachments = list(response.attachments.all())
        items_with_responses.append({
            "item": item,
            "response": response,
            "attachments": attachments,
        })

    return render(
        request,
        "compliance/compliance_block.html",
        {
            "client_case": client_case,
            "cases": cases,
            "block": block,
            "items_with_responses": items_with_responses,
        },
    )


@login_required
@require_http_methods(["GET", "POST"])
def query_form_view(request, client_case_id):
    """Handle client queries for a client case."""
    client_case = get_object_or_404(ClientCase.objects.filter(client=request.user), pk=client_case_id)

    if request.method == "POST":
        question_text = request.POST.get("question_text", "").strip()
        attachment = request.FILES.get("attachment")

        if question_text:
            Query.objects.create(
                client_case=client_case,
                question_text=question_text,
                attachment=attachment,
            )
            # Update last_activity_at
            client_case.last_activity_at = timezone.now()
            client_case.save(update_fields=["last_activity_at"])
            return redirect("compliance:client_case_detail", client_case_id=client_case.id)

    return redirect("compliance:client_case_detail", client_case_id=client_case.id)


@login_required
def attachment_delete_view(request, attachment_id):
    """Delete an attachment. Only owner or staff can delete."""
    attachment = get_object_or_404(CaseItemAttachment, pk=attachment_id)
    client_case = attachment.response.client_case
    
    # Permission check: owner or staff
    if not (client_case.client == request.user or request.user.is_staff):
        messages.error(request, "You don't have permission to delete this attachment.")
        return redirect("compliance:client_case_detail", client_case_id=client_case.id)
    
    # Get block_id for redirect
    block = attachment.response.compliance_item.compliance_block
    attachment.delete()
    # Update last_activity_at
    client_case.last_activity_at = timezone.now()
    client_case.save(update_fields=["last_activity_at"])
    messages.success(request, "Attachment deleted successfully.")
    return redirect("compliance:compliance_block", client_case_id=client_case.id, block_id=block.id)


def get_applicable_compliance_items(case):
    """
    Determine which ComplianceItems apply to this case.
    Logic: Match ComplianceRule based on:
    - institute_type
    - case_stage
    - state (or NULL for all states)
    - hill_applicable (HILL_ONLY, NON_HILL_ONLY, BOTH)
    """
    institution = case.institution
    institute_type = institution.institute_type
    case_stage = case.case_stage
    state = institution.state
    is_hill_area = institution.is_hill_area

    # Build Q filter for ComplianceRule
    rule_filter = Q(
        institute_type=institute_type,
        case_stage=case_stage,
    )

    # State: either matches this state OR is NULL (all states)
    rule_filter &= (Q(state=state) | Q(state__isnull=True))

    # Hill applicable logic
    if is_hill_area:
        # Institution is in hill area
        rule_filter &= (
            Q(hill_applicable=ComplianceRule.HILL_ONLY) |
            Q(hill_applicable=ComplianceRule.BOTH)
        )
    else:
        # Institution is NOT in hill area
        rule_filter &= (
            Q(hill_applicable=ComplianceRule.NON_HILL_ONLY) |
            Q(hill_applicable=ComplianceRule.BOTH)
        )

    # Get applicable rules
    applicable_rules = ComplianceRule.objects.filter(rule_filter).select_related(
        "compliance_item", "compliance_item__compliance_block"
    )

    # Extract unique compliance items
    item_ids = applicable_rules.values_list("compliance_item_id", flat=True).distinct()
    return ComplianceItem.objects.filter(id__in=item_ids).select_related("compliance_block")


# Staff views for admin replies

def is_staff(user):
    """Check if user is staff."""
    return user.is_authenticated and user.is_staff


@user_passes_test(is_staff)
@login_required
def staff_thread_list_view(request):
    """List all case threads for staff/admin."""
    threads = CaseThread.objects.select_related(
        "client_case", "client_case__client"
    ).order_by("-last_message_at")
    
    # Filter by status if provided
    status_filter = request.GET.get("status")
    if status_filter in ["OPEN", "RESOLVED"]:
        threads = threads.filter(status=status_filter)
    
    # Filter by case type if provided
    case_type_filter = request.GET.get("case_type")
    if case_type_filter and case_type_filter in [c[0] for c in ClientCase.CASE_TYPE_CHOICES]:
        threads = threads.filter(client_case__case_type=case_type_filter)
    
    # Get filter options
    case_types = ClientCase.CASE_TYPE_CHOICES
    
    return render(
        request,
        "compliance/staff_thread_list.html",
        {
            "threads": threads,
            "case_types": case_types,
            "status_filter": status_filter,
            "case_type_filter": case_type_filter,
        },
    )


@user_passes_test(is_staff)
@login_required
def staff_thread_detail_view(request, thread_id):
    """View thread messages and reply."""
    thread = get_object_or_404(
        CaseThread.objects.select_related(
            "client_case", "client_case__client"
        ),
        pk=thread_id,
    )
    
    # Mark all client messages as read by admin
    unread_client_messages = thread.messages.filter(
        sender_type=CaseMessage.CLIENT,
        is_read_by_admin=False
    )
    if unread_client_messages.exists():
        unread_client_messages.update(is_read_by_admin=True)
        thread.unread_for_admin = 0
        thread.save()
    
    # Handle reply submission
    if request.method == "POST":
        if "message_text" in request.POST:
            message_text = request.POST.get("message_text", "").strip()
            attachment = request.FILES.get("message_attachment")
            
            if message_text:
                # Validate attachment if provided
                if attachment:
                    ext = os.path.splitext(attachment.name)[1].lower()
                    if ext not in [".pdf", ".jpg", ".jpeg", ".png"]:
                        messages.error(request, "Only PDF and image files are allowed.")
                        attachment = None
                    elif attachment.size > 2 * 1024 * 1024:  # 2MB
                        messages.error(request, "Attachment size must not exceed 2MB.")
                        attachment = None
                
                # Create message
                CaseMessage.objects.create(
                    thread=thread,
                    sender_type=CaseMessage.ADMIN,
                    message_text=message_text,
                    attachment=attachment,
                    is_read_by_admin=True,  # Admin has read their own message
                )
                
                # Update thread and client_case
                thread.unread_for_client += 1
                thread.save()
                thread.client_case.last_activity_at = timezone.now()
                thread.client_case.save(update_fields=["last_activity_at"])
                
                messages.success(request, "Reply sent successfully.")
                return redirect("compliance:staff_thread_detail", thread_id=thread.id)
        
        elif "status" in request.POST:
            # Update thread status
            new_status = request.POST.get("status")
            if new_status in ["OPEN", "RESOLVED"]:
                thread.status = new_status
                thread.save()
                messages.success(request, f"Thread marked as {thread.get_status_display().lower()}.")
                return redirect("compliance:staff_thread_detail", thread_id=thread.id)
    
    # Get messages
    thread_messages = thread.messages.all().order_by("created_at")
    
    return render(
        request,
        "compliance/staff_thread_detail.html",
        {
            "thread": thread,
            "thread_messages": thread_messages,
        },
    )
