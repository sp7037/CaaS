"""
CaaS (Compliance-as-a-Service) foundation models.
Admin-driven, dynamic compliance execution system.
"""

import os
import uuid
from django.core.exceptions import ValidationError
from django.db import models


# --- Static (hardcoded) choices ---

class CaseStage:
    """Static case stages. Not admin-configurable."""
    NEW_INSTITUTION = "NEW_INSTITUTION"
    EXISTING_INSTITUTION = "EXISTING_INSTITUTION"
    FUTURE_PLANNING = "FUTURE_PLANNING"
    CHOICES = [
        (NEW_INSTITUTION, "New Institution"),
        (EXISTING_INSTITUTION, "Existing Institution"),
        (FUTURE_PLANNING, "Future Planning"),
    ]


# --- Master data (admin-controlled) ---


class InstituteType(models.Model):
    """Types of institutes (e.g. CBSE School, Law College, Nursing College)."""
    name = models.CharField(
        max_length=128,
        help_text="Example: CBSE School, Nursing College, Pharmacy College.",
    )
    slug = models.SlugField(
        max_length=64,
        unique=True,
        help_text="Auto-filled from name. Used internally in URLs/filters. Example: cbse-school.",
    )
    is_active = models.BooleanField(
        default=True,
        help_text="Disable to hide from client selection (existing cases remain).",
    )

    class Meta:
        ordering = ["name"]
        verbose_name = "Institute Type"
        verbose_name_plural = "Institute Types"

    def __str__(self):
        return self.name


class Authority(models.Model):
    """Regulators / authorities (Central, State, University, Council)."""
    CENTRAL = "CENTRAL"
    STATE = "STATE"
    UNIVERSITY = "UNIVERSITY"
    COUNCIL = "COUNCIL"
    AUTHORITY_TYPE_CHOICES = [
        (CENTRAL, "Central"),
        (STATE, "State"),
        (UNIVERSITY, "University"),
        (COUNCIL, "Council"),
    ]
    name = models.CharField(
        max_length=128,
        help_text="Example: CBSE, INC, PCI, BCI, University.",
    )
    authority_type = models.CharField(
        max_length=32,
        choices=AUTHORITY_TYPE_CHOICES,
        help_text="Choose category for internal mapping and reporting.",
    )
    notes = models.TextField(blank=True, help_text="Admin-only notes.")
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "Authority"
        verbose_name_plural = "Authorities"

    def __str__(self):
        return f"{self.name} ({self.get_authority_type_display()})"


class State(models.Model):
    """Indian states. Used for state-wise applicability and hill-state logic."""
    name = models.CharField(max_length=64, help_text="Example: Uttar Pradesh.")
    code = models.CharField(
        max_length=8,
        unique=True,
        help_text="2–3 letter code. Example: UP, MP, MH.",
    )
    is_hill_state = models.BooleanField(
        default=False,
        help_text="If true, hill-specific rules can apply by default.",
    )

    class Meta:
        ordering = ["name"]
        verbose_name = "State"
        verbose_name_plural = "States"

    def __str__(self):
        return f"{self.name} ({self.code})"


class InstituteTypeAuthority(models.Model):
    """
    Mapping: which authorities apply to which institute types.
    state=NULL means All India; otherwise state-specific.
    """
    institute_type = models.ForeignKey(
        InstituteType, on_delete=models.CASCADE, related_name="authority_mappings"
    )
    authority = models.ForeignKey(
        Authority, on_delete=models.CASCADE, related_name="institute_type_mappings"
    )
    state = models.ForeignKey(
        State, on_delete=models.CASCADE, null=True, blank=True,
        related_name="institute_type_authorities",
        help_text="Leave blank for All India applicability.",
    )

    class Meta:
        ordering = ["institute_type", "authority", "state"]
        verbose_name = "Institute Type – Authority Mapping"
        verbose_name_plural = "Institute Type – Authority Mappings"

    def __str__(self):
        state_str = self.state.name if self.state else "All India"
        return f"{self.institute_type} × {self.authority} ({state_str})"


# --- Compliance structure ---


class ComplianceBlock(models.Model):
    """
    Logical grouping of compliance items (e.g. Land & Building, Faculty, NOCs).
    """
    name = models.CharField(
        max_length=128,
        help_text="Step/section clients will complete. Example: Land & Building, NOCs.",
    )
    description = models.TextField(
        blank=True,
        help_text="Admin notes only. Describe what this block covers.",
    )
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["name"]
        verbose_name = "Compliance Block"
        verbose_name_plural = "Compliance Blocks"

    def __str__(self):
        return self.name


class ComplianceItem(models.Model):
    """
    Single checklist question or data point. Belongs to a ComplianceBlock.
    input_type drives how the client answers (number, yes/no, text, file, etc.).
    """
    CHOICE = "choice"
    NUMBER = "number"
    YES_NO = "yes_no"
    TEXT = "text"
    FILE = "file"
    INPUT_TYPE_CHOICES = [
        (CHOICE, "Choice"),
        (NUMBER, "Number"),
        (YES_NO, "Yes / No"),
        (TEXT, "Text"),
        (FILE, "File"),
    ]
    compliance_block = models.ForeignKey(
        ComplianceBlock, on_delete=models.CASCADE, related_name="items"
    )
    label = models.CharField(
        max_length=256,
        help_text="Shown to client as a question. Example: Total land available (in acres).",
    )
    input_type = models.CharField(
        max_length=16,
        choices=INPUT_TYPE_CHOICES,
        help_text="Controls form field type (number / yes-no / text / choice / file).",
    )
    help_text = models.TextField(
        blank=True,
        help_text="Optional guidance for admins; can be used for client hint later.",
    )
    unit = models.CharField(
        max_length=32,
        blank=True,
        help_text="Optional. Example: acres, sq.m",
    )
    min_value = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="Optional numeric limit for number inputs.",
    )
    max_value = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="Optional numeric limit for number inputs.",
    )
    is_mandatory = models.BooleanField(
        default=False,
        help_text="If true, client should provide this before submission.",
    )

    class Meta:
        ordering = ["compliance_block", "label"]
        verbose_name = "Compliance Item"
        verbose_name_plural = "Compliance Items"

    def __str__(self):
        return f"{self.compliance_block.name} – {self.label}"


class ComplianceRule(models.Model):
    """
    Dynamic logic: WHEN a ComplianceItem applies.
    Combines institute_type, case_stage, state, hill_applicable.
    """
    HILL_ONLY = "HILL_ONLY"
    NON_HILL_ONLY = "NON_HILL_ONLY"
    BOTH = "BOTH"
    HILL_CHOICES = [
        (HILL_ONLY, "Hill areas only"),
        (NON_HILL_ONLY, "Non-hill areas only"),
        (BOTH, "Both"),
    ]
    institute_type = models.ForeignKey(
        InstituteType,
        on_delete=models.CASCADE,
        related_name="compliance_rules",
        help_text="Which institute type this rule applies to.",
    )
    case_stage = models.CharField(
        max_length=32,
        choices=CaseStage.CHOICES,
        help_text="New institution / Existing / Future planning.",
    )
    state = models.ForeignKey(
        State,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="compliance_rules",
        help_text="Leave blank to apply across all states.",
    )
    hill_applicable = models.CharField(
        max_length=16,
        choices=HILL_CHOICES,
        default=BOTH,
        help_text="Hill-only / Non-hill / Both.",
    )
    compliance_item = models.ForeignKey(
        ComplianceItem,
        on_delete=models.CASCADE,
        related_name="rules",
        help_text="Which item becomes visible due to this rule.",
    )
    required = models.BooleanField(
        default=True,
        help_text="If true, marked required in UI (and validated).",
    )

    class Meta:
        ordering = ["institute_type", "case_stage", "state", "compliance_item"]
        verbose_name = "Compliance Rule"
        verbose_name_plural = "Compliance Rules"

    def __str__(self):
        state_str = self.state.code if self.state else "All"
        return f"{self.institute_type} | {self.case_stage} | {state_str} | {self.compliance_item.label}"


class ComplianceRequirement(models.Model):
    """
    Thresholds/logic per compliance item under the same applicability as ComplianceRule.
    Used for automatic evaluation: numeric/yes-no/choice values vs admin-defined requirements.
    """
    GTE = "GTE"
    LTE = "LTE"
    EQ = "EQ"
    BETWEEN = "BETWEEN"
    IN_LIST = "IN_LIST"
    YES_REQUIRED = "YES_REQUIRED"
    OPERATOR_CHOICES = [
        (GTE, "Greater than or equal (≥)"),
        (LTE, "Less than or equal (≤)"),
        (EQ, "Equal (=)"),
        (BETWEEN, "Between (min ≤ value ≤ max)"),
        (IN_LIST, "Value in list (comma-separated in required_text)"),
        (YES_REQUIRED, "Yes required (for yes/no items)"),
    ]
    INFO = "INFO"
    WARNING = "WARNING"
    ERROR = "ERROR"
    SEVERITY_CHOICES = [
        (INFO, "Info (Green / Compliant)"),
        (WARNING, "Warning (Yellow / Needs attention)"),
        (ERROR, "Error (Red / Non-compliant)"),
    ]
    HILL_ONLY = "HILL_ONLY"
    NON_HILL_ONLY = "NON_HILL_ONLY"
    BOTH = "BOTH"
    HILL_CHOICES = [
        (HILL_ONLY, "Hill areas only"),
        (NON_HILL_ONLY, "Non-hill areas only"),
        (BOTH, "Both"),
    ]
    institute_type = models.ForeignKey(
        InstituteType,
        on_delete=models.CASCADE,
        related_name="compliance_requirements",
    )
    case_stage = models.CharField(
        max_length=32,
        choices=CaseStage.CHOICES,
    )
    state = models.ForeignKey(
        State,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="compliance_requirements",
        help_text="Leave blank for All India.",
    )
    hill_applicable = models.CharField(
        max_length=16,
        choices=HILL_CHOICES,
        default=BOTH,
    )
    compliance_item = models.ForeignKey(
        ComplianceItem,
        on_delete=models.CASCADE,
        related_name="requirements",
    )
    operator = models.CharField(
        max_length=16,
        choices=OPERATOR_CHOICES,
    )
    required_min = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
    )
    required_max = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
    )
    required_text = models.CharField(
        max_length=512,
        blank=True,
        help_text="For IN_LIST: comma-separated allowed values; for yes/no: optional.",
    )
    severity = models.CharField(
        max_length=16,
        choices=SEVERITY_CHOICES,
    )
    message = models.TextField(
        help_text="Admin-friendly explanation shown to client.",
    )
    reference = models.TextField(
        blank=True,
        help_text="Optional CBSE/NCTE/PCI clause reference (URL or text).",
    )
    is_active = models.BooleanField(default=True)

    class Meta:
        ordering = ["institute_type", "case_stage", "compliance_item"]
        verbose_name = "Compliance Requirement"
        verbose_name_plural = "Compliance Requirements"
        indexes = [
            models.Index(
                fields=["institute_type", "case_stage", "state", "hill_applicable", "compliance_item"],
                name="compl_req_applic_idx",
            ),
        ]

    def __str__(self):
        state_str = self.state.code if self.state else "All"
        return f"{self.institute_type} | {self.case_stage} | {state_str} | {self.compliance_item.label} ({self.get_operator_display()})"


# --- Institutions & cases ---


class InstituteMode:
    """Wizard institute mode (maps to CaseStage)."""
    NEW = "NEW"
    EXISTING = "EXISTING"
    PLANNING = "PLANNING"
    CHOICES = [
        (NEW, "New Institute"),
        (EXISTING, "Existing Institute"),
        (PLANNING, "Planning"),
    ]


class HillStatus:
    """Hill / non-hill applicability."""
    HILL = "HILL"
    NON_HILL = "NON_HILL"
    NA = "NA"
    CHOICES = [
        (HILL, "Hill"),
        (NON_HILL, "Non-hill"),
        (NA, "N/A"),
    ]


class ClientCase(models.Model):
    """
    Top-level case/project entity. A client can have multiple ClientCases
    (e.g., CBSE School, Law College, Nursing). Each ClientCase can have
    multiple Case instances (different stages or compliance processes).
    Wizard fields: institute_name, institute_mode, state, hill_status, institute_type.
    """
    CBSE_SCHOOL = "CBSE_SCHOOL"
    LAW_COLLEGE = "LAW_COLLEGE"
    NURSING = "NURSING"
    PHARMACY_COLLEGE = "PHARMACY_COLLEGE"
    B_ED = "B_ED"
    OTHER = "OTHER"
    CASE_TYPE_CHOICES = [
        (CBSE_SCHOOL, "CBSE School"),
        (LAW_COLLEGE, "Law College"),
        (NURSING, "Nursing"),
        (PHARMACY_COLLEGE, "Pharmacy College"),
        (B_ED, "B.Ed"),
        (OTHER, "Other"),
    ]

    DRAFT = "DRAFT"
    ACTIVE = "ACTIVE"
    WAITING_CLIENT = "WAITING_CLIENT"
    WAITING_ADMIN = "WAITING_ADMIN"
    ON_HOLD = "ON_HOLD"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"
    STATUS_CHOICES = [
        (DRAFT, "Draft"),
        (ACTIVE, "Active"),
        (WAITING_CLIENT, "Waiting Client"),
        (WAITING_ADMIN, "Waiting Admin"),
        (ON_HOLD, "On Hold"),
        (COMPLETED, "Completed"),
        (CANCELLED, "Cancelled"),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    client = models.ForeignKey(
        "auth.User",
        on_delete=models.CASCADE,
        related_name="client_cases",
        help_text="Client user who owns this case.",
    )
    case_type = models.CharField(
        max_length=32,
        choices=CASE_TYPE_CHOICES,
        blank=True,
        default=OTHER,
        help_text="Type of case (CBSE School, Law College, etc.).",
    )
    institute_type = models.ForeignKey(
        InstituteType,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="client_cases",
        help_text="Institute type from wizard (CBSE School, Pharmacy, etc.).",
    )
    title = models.CharField(
        max_length=256,
        blank=True,
        help_text="Case title (e.g., 'CBSE School Compliance – Case #0007').",
    )
    description = models.TextField(
        blank=True,
        help_text="Optional description of the case.",
    )
    # Wizard-mandatory fields (stored on ClientCase for guards and summary)
    institute_name = models.CharField(
        max_length=256,
        blank=True,
        help_text="Name of the institution (mandatory for compliance).",
    )
    institute_mode = models.CharField(
        max_length=32,
        choices=InstituteMode.CHOICES,
        blank=True,
        help_text="New / Existing / Planning (mandatory).",
    )
    state = models.ForeignKey(
        State,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="client_cases",
        help_text="State (mandatory for compliance).",
    )
    hill_status = models.CharField(
        max_length=16,
        choices=HillStatus.CHOICES,
        blank=True,
        default=HillStatus.NA,
        help_text="Hill / Non-hill (mandatory when state requires it).",
    )
    district = models.CharField(max_length=128, blank=True)
    address = models.TextField(blank=True)

    status = models.CharField(
        max_length=32,
        choices=STATUS_CHOICES,
        default=DRAFT,
        help_text="Current status of the case.",
    )
    progress_percent = models.IntegerField(
        default=0,
        help_text="Progress percentage (0-100). Computed from compliance steps.",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    last_activity_at = models.DateTimeField(
        auto_now=True,
        help_text="Last activity timestamp (updated on messages, documents, submissions).",
    )
    archived = models.BooleanField(
        default=False,
        help_text="Whether this case is archived.",
    )

    class Meta:
        ordering = ["-last_activity_at", "-created_at"]
        verbose_name = "Client Case"
        verbose_name_plural = "Client Cases"
        indexes = [
            models.Index(fields=["client", "created_at"]),
            models.Index(fields=["client", "status"]),
        ]

    def __str__(self):
        return f"{self.title or self.institute_name or str(self.id)[:8]} ({self.get_status_display()})"


class CaseWizardProgress(models.Model):
    """Tracks onboarding wizard progress for a ClientCase (step 1..3, completed)."""
    client_case = models.OneToOneField(
        ClientCase,
        on_delete=models.CASCADE,
        related_name="wizard_progress",
        help_text="The client case this wizard belongs to.",
    )
    current_step = models.PositiveSmallIntegerField(
        default=1,
        help_text="Current step (1=Institute, 2=Regulation/State, 3=Confirm).",
    )
    is_completed = models.BooleanField(default=False)
    started_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        verbose_name = "Case Wizard Progress"
        verbose_name_plural = "Case Wizard Progresses"

    def __str__(self):
        return f"Wizard for {self.client_case} (step {self.current_step})"


class CallbackRequest(models.Model):
    """Snapshot of a user's request for a free call back (from wizard step 3)."""
    NEW = "NEW"
    CONTACTED = "CONTACTED"
    CLOSED = "CLOSED"
    STATUS_CHOICES = [
        (NEW, "New"),
        (CONTACTED, "Contacted"),
        (CLOSED, "Closed"),
    ]
    user = models.ForeignKey(
        "auth.User",
        on_delete=models.CASCADE,
        related_name="callback_requests",
    )
    client_case = models.ForeignKey(
        ClientCase,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="callback_requests",
    )
    institute_name = models.CharField(max_length=256)
    institute_mode = models.CharField(max_length=32)
    case_type = models.CharField(max_length=64)
    state_name = models.CharField(max_length=128)
    hill_status = models.CharField(max_length=16, blank=True)
    phone = models.CharField(max_length=32, blank=True)
    email = models.EmailField(blank=True)
    note = models.TextField(blank=True)
    status = models.CharField(
        max_length=16,
        choices=STATUS_CHOICES,
        default=NEW,
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Callback Request"
        verbose_name_plural = "Callback Requests"

    def __str__(self):
        return f"Callback: {self.institute_name} ({self.created_at.date()})"


class Institution(models.Model):
    """A real-world institution (school, college) being assessed."""
    name = models.CharField(max_length=256)
    institute_type = models.ForeignKey(
        InstituteType,
        on_delete=models.PROTECT,
        related_name="institutions",
        help_text="Used to determine applicable rules and items for cases.",
    )
    state = models.ForeignKey(
        State,
        on_delete=models.PROTECT,
        related_name="institutions",
        help_text="Used to determine applicable rules and items for cases.",
    )
    district = models.CharField(max_length=128, help_text="District within the state.")
    is_hill_area = models.BooleanField(
        default=False,
        help_text="Used to determine applicable rules and items for cases.",
    )

    class Meta:
        ordering = ["name"]
        verbose_name = "Institution"
        verbose_name_plural = "Institutions"

    def __str__(self):
        return self.name


class Case(models.Model):
    """A compliance case for an institution (e.g. new affiliation, renewal)."""
    OPEN = "OPEN"
    UNDER_REVIEW = "UNDER_REVIEW"
    ON_HOLD = "ON_HOLD"
    CLOSED = "CLOSED"
    STATUS_CHOICES = [
        (OPEN, "Open"),
        (UNDER_REVIEW, "Under Review"),
        (ON_HOLD, "On Hold"),
        (CLOSED, "Closed"),
    ]
    client_case = models.ForeignKey(
        ClientCase,
        on_delete=models.CASCADE,
        related_name="cases",
        help_text="The client case this belongs to.",
    )
    institution = models.ForeignKey(
        Institution, on_delete=models.CASCADE, related_name="cases"
    )
    owner = models.ForeignKey(
        "auth.User",
        on_delete=models.CASCADE,
        related_name="cases",
        help_text="User who owns this case.",
    )
    case_stage = models.CharField(
        max_length=32,
        choices=CaseStage.CHOICES,
        help_text="Controls which checklist is shown (New / Existing / Future).",
    )
    status = models.CharField(
        max_length=32,
        choices=STATUS_CHOICES,
        default=OPEN,
        help_text="Workflow state: Open, Under Review, On Hold, Closed.",
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Case"
        verbose_name_plural = "Cases"

    def __str__(self):
        return f"{self.institution.name} – {self.get_case_stage_display()} ({self.get_status_display()})"


class CaseItemResponse(models.Model):
    """Stores the client's answer for one ComplianceItem in a Case."""
    NOT_STARTED = "NOT_STARTED"
    SUBMITTED = "SUBMITTED"
    UNDER_REVIEW = "UNDER_REVIEW"
    NEEDS_CLARIFICATION = "NEEDS_CLARIFICATION"
    STATUS_CHOICES = [
        (NOT_STARTED, "Not Started"),
        (SUBMITTED, "Submitted"),
        (UNDER_REVIEW, "Under Review"),
        (NEEDS_CLARIFICATION, "Needs Clarification"),
    ]
    PASS = "PASS"
    WARN = "WARN"
    FAIL = "FAIL"
    NOT_EVALUATED = "NOT_EVALUATED"
    EVALUATION_STATUS_CHOICES = [
        (PASS, "Pass (Compliant)"),
        (WARN, "Warn (Needs attention)"),
        (FAIL, "Fail (Non-compliant)"),
        (NOT_EVALUATED, "Not evaluated"),
    ]
    client_case = models.ForeignKey(
        ClientCase, on_delete=models.CASCADE, related_name="item_responses"
    )
    case = models.ForeignKey(
        Case, on_delete=models.CASCADE, related_name="item_responses"
    )
    compliance_item = models.ForeignKey(
        ComplianceItem, on_delete=models.CASCADE, related_name="case_responses"
    )
    value_text = models.TextField(blank=True)
    value_number = models.DecimalField(
        max_digits=12, decimal_places=2, null=True, blank=True
    )
    value_choice = models.CharField(max_length=128, blank=True)
    uploaded_file = models.FileField(
        upload_to="case_responses/%Y/%m/", null=True, blank=True
    )
    status = models.CharField(
        max_length=32, choices=STATUS_CHOICES, default=NOT_STARTED
    )
    evaluation_status = models.CharField(
        max_length=16,
        choices=EVALUATION_STATUS_CHOICES,
        default=NOT_EVALUATED,
        blank=True,
        help_text="Result of compliance requirement evaluation.",
    )
    evaluation_message = models.TextField(
        blank=True,
        help_text="Message from the requirement (or evaluator) shown to client.",
    )
    evaluated_at = models.DateTimeField(null=True, blank=True)
    required_snapshot = models.JSONField(
        null=True,
        blank=True,
        help_text="Snapshot of requirement (min/max/operator/message/reference) at evaluation time.",
    )

    class Meta:
        ordering = ["case", "compliance_item"]
        verbose_name = "Case Item Response"
        verbose_name_plural = "Case Item Responses"
        constraints = [
            models.UniqueConstraint(
                fields=["case", "compliance_item"],
                name="unique_case_compliance_item",
            ),
        ]

    def __str__(self):
        return f"{self.case} – {self.compliance_item.label} ({self.get_status_display()})"


class Query(models.Model):
    """Client questions/queries for a Case. DEPRECATED: Use CaseThread/CaseMessage instead."""
    client_case = models.ForeignKey(
        ClientCase, on_delete=models.CASCADE, related_name="queries"
    )
    case = models.ForeignKey(
        Case, on_delete=models.CASCADE, related_name="queries", null=True, blank=True
    )
    question_text = models.TextField()
    attachment = models.FileField(
        upload_to="queries/%Y/%m/", null=True, blank=True
    )
    created_at = models.DateTimeField(auto_now_add=True)
    is_resolved = models.BooleanField(default=False)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Query"
        verbose_name_plural = "Queries"

    def __str__(self):
        return f"Query for {self.case} ({self.created_at.strftime('%Y-%m-%d')})"


class CaseItemAttachment(models.Model):
    """Optional PDF attachments for a compliance item response."""
    MAX_FILE_SIZE = 2 * 1024 * 1024  # 2MB in bytes

    response = models.ForeignKey(
        CaseItemResponse,
        on_delete=models.CASCADE,
        related_name="attachments",
        help_text="The compliance item response this attachment belongs to.",
    )
    file = models.FileField(
        upload_to="case_attachments/%Y/%m/",
        help_text="PDF file (max 2MB).",
    )
    original_name = models.CharField(
        max_length=255,
        help_text="Original filename when uploaded.",
    )
    file_size = models.IntegerField(
        help_text="File size in bytes.",
    )
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-uploaded_at"]
        verbose_name = "Case Item Attachment"
        verbose_name_plural = "Case Item Attachments"

    def clean(self):
        """Validate file is PDF and within size limit."""
        if self.file:
            # Check file extension
            ext = os.path.splitext(self.file.name)[1].lower()
            if ext != ".pdf":
                raise ValidationError("Only PDF files are allowed.")
            
            # Check file size
            if self.file.size > self.MAX_FILE_SIZE:
                raise ValidationError(f"File size must not exceed 2MB. Current size: {self.file.size / 1024 / 1024:.2f}MB")

    def save(self, *args, **kwargs):
        """Save with validation and store original name/size."""
        if self.file and not self.original_name:
            self.original_name = os.path.basename(self.file.name)
        if self.file and not self.file_size:
            self.file_size = self.file.size
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.original_name} ({self.response.compliance_item.label})"


class CaseThread(models.Model):
    """Threaded conversation between client and admin for a case."""
    OPEN = "OPEN"
    RESOLVED = "RESOLVED"
    STATUS_CHOICES = [
        (OPEN, "Open"),
        (RESOLVED, "Resolved"),
    ]
    client_case = models.OneToOneField(
        ClientCase,
        on_delete=models.CASCADE,
        related_name="thread",
        help_text="The client case this thread belongs to.",
    )
    case = models.ForeignKey(
        Case,
        on_delete=models.CASCADE,
        related_name="threads",
        null=True,
        blank=True,
        help_text="Optional: specific case within the client case.",
    )
    status = models.CharField(
        max_length=16,
        choices=STATUS_CHOICES,
        default=OPEN,
        help_text="Open or Resolved.",
    )
    last_message_at = models.DateTimeField(
        auto_now=True,
        help_text="Last message timestamp.",
    )
    unread_for_admin = models.IntegerField(
        default=0,
        help_text="Number of unread messages from client.",
    )
    unread_for_client = models.IntegerField(
        default=0,
        help_text="Number of unread messages from admin.",
    )

    class Meta:
        ordering = ["-last_message_at"]
        verbose_name = "Case Thread"
        verbose_name_plural = "Case Threads"

    def __str__(self):
        return f"Thread for {self.case} ({self.get_status_display()})"


class CaseMessage(models.Model):
    """Individual message in a case thread."""
    CLIENT = "CLIENT"
    ADMIN = "ADMIN"
    SENDER_TYPE_CHOICES = [
        (CLIENT, "Client"),
        (ADMIN, "Admin"),
    ]
    thread = models.ForeignKey(
        CaseThread,
        on_delete=models.CASCADE,
        related_name="messages",
        help_text="The thread this message belongs to.",
    )
    sender_type = models.CharField(
        max_length=16,
        choices=SENDER_TYPE_CHOICES,
        help_text="Who sent this message (Client or Admin).",
    )
    message_text = models.TextField(
        help_text="Message content.",
    )
    attachment = models.FileField(
        upload_to="case_messages/%Y/%m/",
        null=True,
        blank=True,
        help_text="Optional attachment (PDF/image, max 2MB).",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    is_read_by_admin = models.BooleanField(
        default=False,
        help_text="Whether admin has read this message.",
    )
    is_read_by_client = models.BooleanField(
        default=False,
        help_text="Whether client has read this message.",
    )

    class Meta:
        ordering = ["created_at"]
        verbose_name = "Case Message"
        verbose_name_plural = "Case Messages"

    def __str__(self):
        return f"{self.get_sender_type_display()} message in {self.thread.case} ({self.created_at.strftime('%Y-%m-%d %H:%M')})"
