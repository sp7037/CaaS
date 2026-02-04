"""
CaaS Admin: clean, logically grouped configuration.
Master data → Compliance structure → Institutions & cases.
"""

from django import forms
from django.contrib import admin
from django.db.models import Count
from django.utils.html import format_html

from .models import (
    Authority,
    CallbackRequest,
    Case,
    CaseItemAttachment,
    CaseItemResponse,
    CaseMessage,
    CaseThread,
    CaseWizardProgress,
    ClientCase,
    ComplianceBlock,
    ComplianceItem,
    ComplianceRequirement,
    ComplianceRule,
    InstituteType,
    InstituteTypeAuthority,
    Institution,
    Query,
    State,
)


# --- Master data ---


@admin.register(InstituteType)
class InstituteTypeAdmin(admin.ModelAdmin):
    list_display = ("name", "slug", "is_active")
    list_filter = ("is_active",)
    search_fields = ("name", "slug")
    prepopulated_fields = {"slug": ("name",)}
    fieldsets = [
        (
            None,
            {
                "fields": ["name", "slug", "is_active"],
                "description": "This defines an institution type clients can be guided through (e.g. CBSE School, Nursing College). You will later map authorities and compliance rules against this type.",
            },
        ),
    ]


@admin.register(Authority)
class AuthorityAdmin(admin.ModelAdmin):
    list_display = ("name", "authority_type", "is_active")
    list_filter = ("authority_type", "is_active")
    search_fields = ("name",)
    fieldsets = [
        (
            None,
            {
                "fields": ["name", "authority_type", "notes", "is_active"],
                "description": "Regulators or authorities (e.g. CBSE, INC, PCI). Use Institute Type – Authority mappings to link them to institute types and optionally states.",
            },
        ),
    ]


@admin.register(State)
class StateAdmin(admin.ModelAdmin):
    list_display = ("name", "code", "is_hill_state")
    list_filter = ("is_hill_state",)
    search_fields = ("name", "code")
    fieldsets = [
        (
            None,
            {
                "fields": ["name", "code", "is_hill_state"],
                "description": "Indian states for state-wise applicability. Mark hill states so hill-specific compliance rules can apply.",
            },
        ),
    ]


@admin.register(InstituteTypeAuthority)
class InstituteTypeAuthorityAdmin(admin.ModelAdmin):
    list_display = ("institute_type", "authority", "state_display")
    list_filter = ("institute_type", "authority", "state")
    search_fields = ("institute_type__name", "authority__name", "state__name")
    autocomplete_fields = ("institute_type", "authority", "state")
    fieldsets = [
        (
            None,
            {
                "fields": ["institute_type", "authority", "state"],
                "description": "Link which authorities apply to which institute types. Leave state blank for All India.",
            },
        ),
    ]

    def state_display(self, obj):
        return obj.state.name if obj.state else "All India"

    state_display.short_description = "State"


# --- Compliance structure ---


class ComplianceItemInline(admin.TabularInline):
    model = ComplianceItem
    extra = 0
    fields = (
        "label",
        "input_type",
        "unit",
        "is_mandatory",
        "min_value",
        "max_value",
    )
    show_change_link = True


@admin.register(ComplianceBlock)
class ComplianceBlockAdmin(admin.ModelAdmin):
    list_display = ("name", "is_active", "item_count")
    list_filter = ("is_active",)
    search_fields = ("name",)
    inlines = (ComplianceItemInline,)
    fieldsets = [
        (
            None,
            {
                "fields": ["name", "description", "is_active"],
                "description": "A step or section clients complete (e.g. Land & Building, NOCs, Online Application). Add compliance items below or via Compliance Items.",
            },
        ),
    ]

    def item_count(self, obj):
        return obj.items.count()

    item_count.short_description = "Items"


@admin.register(ComplianceItem)
class ComplianceItemAdmin(admin.ModelAdmin):
    list_display = (
        "label",
        "compliance_block",
        "input_type",
        "unit",
        "is_mandatory",
    )
    list_filter = ("compliance_block", "input_type", "is_mandatory")
    search_fields = ("label", "compliance_block__name")
    list_per_page = 25
    fieldsets = [
        (
            None,
            {
                "fields": [
                    "compliance_block",
                    "label",
                    "input_type",
                    "help_text",
                    "unit",
                    "min_value",
                    "max_value",
                    "is_mandatory",
                ],
                "description": "One question or data point. Example: “Total land available (acres)” as number. Add Compliance Rules so this item appears for the right institute type, case stage, and state.",
            },
        ),
    ]


@admin.register(ComplianceRule)
class ComplianceRuleAdmin(admin.ModelAdmin):
    list_display = (
        "institute_type",
        "case_stage",
        "state_display",
        "hill_applicable",
        "compliance_item",
        "required",
    )
    list_filter = ("institute_type", "case_stage", "state", "hill_applicable", "required")
    search_fields = (
        "institute_type__name",
        "compliance_item__label",
        "state__name",
        "state__code",
    )
    list_per_page = 25
    fieldsets = [
        (
            None,
            {
                "fields": [
                    "institute_type",
                    "case_stage",
                    "state",
                    "hill_applicable",
                    "compliance_item",
                    "required",
                ],
                "description": "Defines when a compliance item is shown. Example: “Total land” for CBSE School, New Institution, all states, both. Without a rule, an item never appears to clients.",
            },
        ),
    ]

    def state_display(self, obj):
        return obj.state.code if obj.state else "All"

    state_display.short_description = "State"


class ComplianceRequirementForm(forms.ModelForm):
    """Clean form: validate operator-specific fields (BETWEEN needs min+max, GTE needs min, etc.)."""

    class Meta:
        model = ComplianceRequirement
        fields = "__all__"

    def clean(self):
        data = super().clean()
        operator = data.get("operator")
        if not operator:
            return data
        if operator in (ComplianceRequirement.GTE, ComplianceRequirement.EQ):
            if data.get("required_min") is None:
                self.add_error("required_min", "This operator requires a minimum value.")
        elif operator == ComplianceRequirement.LTE:
            if data.get("required_max") is None:
                self.add_error("required_max", "This operator requires a maximum value.")
        elif operator == ComplianceRequirement.BETWEEN:
            if data.get("required_min") is None:
                self.add_error("required_min", "BETWEEN requires both min and max.")
            if data.get("required_max") is None:
                self.add_error("required_max", "BETWEEN requires both min and max.")
        elif operator == ComplianceRequirement.IN_LIST:
            if not (data.get("required_text") or "").strip():
                self.add_error("required_text", "IN_LIST requires comma-separated values.")
        return data


@admin.register(ComplianceRequirement)
class ComplianceRequirementAdmin(admin.ModelAdmin):
    form = ComplianceRequirementForm
    list_display = (
        "institute_type",
        "case_stage",
        "state_display",
        "hill_applicable",
        "compliance_item",
        "operator",
        "severity",
        "is_active",
    )
    list_filter = (
        "institute_type",
        "case_stage",
        "state",
        "hill_applicable",
        "severity",
        "is_active",
    )
    search_fields = ("compliance_item__label", "message")
    list_per_page = 25
    fieldsets = [
        (
            "Applicability (same as ComplianceRule)",
            {
                "fields": ["institute_type", "case_stage", "state", "hill_applicable", "compliance_item"],
            },
        ),
        (
            "Requirement",
            {
                "fields": ["operator", "required_min", "required_max", "required_text", "severity", "message", "reference", "is_active"],
                "description": "GTE/LTE/EQ: use required_min or required_max as needed. BETWEEN: use both. IN_LIST: comma-separated in required_text. YES_REQUIRED: for yes/no items.",
            },
        ),
    ]

    def state_display(self, obj):
        return obj.state.code if obj.state else "All"

    state_display.short_description = "State"


# --- Wizard & callbacks ---


@admin.register(CaseWizardProgress)
class CaseWizardProgressAdmin(admin.ModelAdmin):
    list_display = ("client_case", "current_step", "is_completed", "started_at", "completed_at")
    list_filter = ("is_completed", "current_step")
    search_fields = ("client_case__title", "client_case__institute_name")
    readonly_fields = ("started_at", "completed_at")


@admin.register(CallbackRequest)
class CallbackRequestAdmin(admin.ModelAdmin):
    list_display = ("institute_name", "case_type", "state_name", "user", "status", "created_at")
    list_filter = ("status", "created_at")
    search_fields = ("institute_name", "user__email", "case_type")
    readonly_fields = ("created_at",)


# --- Institutions & cases ---


@admin.register(Institution)
class InstitutionAdmin(admin.ModelAdmin):
    list_display = ("name", "institute_type", "state", "district", "is_hill_area")
    list_filter = ("institute_type", "state", "is_hill_area")
    search_fields = ("name", "district")
    fieldsets = [
        (
            None,
            {
                "fields": ["name", "institute_type", "state", "district", "is_hill_area"],
                "description": "A real institution (school, college). Institute type, state, and hill area determine which compliance rules and items apply to its cases.",
            },
        ),
    ]


class CaseItemResponseInline(admin.TabularInline):
    model = CaseItemResponse
    extra = 0
    fields = ("compliance_item", "value_text", "value_number", "value_choice", "status")
    show_change_link = True


@admin.register(Case)
class CaseAdmin(admin.ModelAdmin):
    list_display = (
        "client_case",
        "institution",
        "owner",
        "case_stage",
        "status",
        "created_at",
    )
    list_filter = ("client_case__case_type", "institution__institute_type", "case_stage", "status")
    search_fields = ("client_case__title", "institution__name", "owner__email", "owner__username")
    readonly_fields = ("created_at",)
    inlines = (CaseItemResponseInline,)
    fieldsets = [
        (
            None,
            {
                "fields": ["client_case", "institution", "owner", "case_stage", "status", "created_at"],
                "description": "A compliance case for an institution within a ClientCase. Case stage (New / Existing / Future) controls which checklist clients see.",
            },
        ),
    ]

    def institute_type_display(self, obj):
        return obj.institution.institute_type.name

    institute_type_display.short_description = "Institute Type"
    institute_type_display.admin_order_field = "institution__institute_type__name"


@admin.register(CaseItemResponse)
class CaseItemResponseAdmin(admin.ModelAdmin):
    list_display = (
        "case",
        "compliance_item",
        "value_preview",
        "status",
    )
    list_filter = ("status", "case__case_stage", "case__institution__institute_type")
    search_fields = ("case__institution__name", "compliance_item__label")
    list_per_page = 25

    def value_preview(self, obj):
        if obj.value_number is not None:
            return str(obj.value_number)
        if obj.value_text:
            return obj.value_text[:40] + "…" if len(obj.value_text) > 40 else obj.value_text
        if obj.value_choice:
            return obj.value_choice
        if obj.uploaded_file:
            return "📎 File"
        return "—"

    value_preview.short_description = "Value"


# Query model is deprecated - use CaseThread/CaseMessage instead
# Unregister Query from admin
try:
    admin.site.unregister(Query)
except admin.sites.NotRegistered:
    pass


@admin.register(CaseItemAttachment)
class CaseItemAttachmentAdmin(admin.ModelAdmin):
    list_display = ("original_name", "response", "file_size_display", "uploaded_at")
    list_filter = ("uploaded_at",)
    search_fields = ("original_name", "response__compliance_item__label", "response__case__institution__name")
    readonly_fields = ("uploaded_at", "file_size", "original_name")
    list_per_page = 25

    def file_size_display(self, obj):
        return f"{obj.file_size / 1024 / 1024:.2f} MB"
    file_size_display.short_description = "Size"


class CaseMessageInline(admin.TabularInline):
    """Inline messages for CaseThread admin - shows only client questions with status."""
    model = CaseMessage
    extra = 0
    readonly_fields = ("question_preview", "status_display", "asked_at", "replied_at", "attachment_link", "action_link")
    fields = ("question_preview", "status_display", "asked_at", "replied_at", "attachment_link", "action_link")
    can_delete = False
    max_num = 0  # Don't allow adding new messages here - use staff views instead
    verbose_name = "Client Question"
    verbose_name_plural = "Client Questions"
    
    def has_add_permission(self, request, obj=None):
        return False
    
    def get_queryset(self, request):
        """Only show client messages (questions)."""
        qs = super().get_queryset(request)
        return qs.filter(sender_type=CaseMessage.CLIENT).order_by("-created_at")
    
    def question_preview(self, obj):
        """Show question text preview."""
        preview = obj.message_text[:80] + "…" if len(obj.message_text) > 80 else obj.message_text
        return format_html('<strong>{}</strong>', preview)
    question_preview.short_description = "Question"
    
    def status_display(self, obj):
        """Show if question is answered or pending."""
        # Check if there's an admin reply after this client message
        has_reply = CaseMessage.objects.filter(
            thread=obj.thread,
            sender_type=CaseMessage.ADMIN,
            created_at__gt=obj.created_at
        ).exists()
        
        if has_reply:
            return format_html(
                '<span style="background: #10b981; color: white; padding: 4px 8px; border-radius: 4px; font-size: 0.875rem;">Answered</span>'
            )
        else:
            return format_html(
                '<span style="background: #f59e0b; color: white; padding: 4px 8px; border-radius: 4px; font-size: 0.875rem;">Pending</span>'
            )
    status_display.short_description = "Status"
    
    def asked_at(self, obj):
        """Show when question was asked."""
        return format_html(
            '<span style="font-size: 0.875rem;">{}</span>',
            obj.created_at.strftime("%Y-%m-%d %H:%M")
        )
    asked_at.short_description = "Asked At"
    
    def replied_at(self, obj):
        """Show when question was replied (if answered)."""
        reply = CaseMessage.objects.filter(
            thread=obj.thread,
            sender_type=CaseMessage.ADMIN,
            created_at__gt=obj.created_at
        ).order_by("created_at").first()
        
        if reply:
            return format_html(
                '<span style="font-size: 0.875rem; color: #10b981;">{}</span>',
                reply.created_at.strftime("%Y-%m-%d %H:%M")
            )
        return format_html('<span style="color: #9ca3af;">—</span>')
    replied_at.short_description = "Replied At"
    
    def attachment_link(self, obj):
        """Show attachment if exists."""
        if obj.attachment:
            return format_html(
                '<a href="{}" target="_blank" style="color: #2563eb; text-decoration: none;">📎 View</a>',
                obj.attachment.url
            )
        return "—"
    attachment_link.short_description = "Attachment"
    
    def action_link(self, obj):
        """Link to reply/view in staff interface."""
        # Check if pending
        has_reply = CaseMessage.objects.filter(
            thread=obj.thread,
            sender_type=CaseMessage.ADMIN,
            created_at__gt=obj.created_at
        ).exists()
        
        if has_reply:
            return format_html(
                '<a href="/staff/threads/{}/" target="_blank" style="color: #2563eb; text-decoration: none;">View Thread</a>',
                obj.thread.id
            )
        else:
            return format_html(
                '<a href="/staff/threads/{}/" target="_blank" style="color: #dc2626; text-decoration: none; font-weight: bold;">Reply Now</a>',
                obj.thread.id
            )
    action_link.short_description = "Action"


@admin.register(CaseThread)
class CaseThreadAdmin(admin.ModelAdmin):
    list_display = (
        "case",
        "institution_display",
        "owner_display",
        "institute_type_display",
        "state_display",
        "status",
        "message_count",
        "unread_badge",
        "last_message_preview",
        "last_message_at",
    )
    list_filter = (
        "status",
        "case__institution__institute_type",
        "case__institution__state",
        "last_message_at",
    )
    search_fields = (
        "case__institution__name",
        "case__owner__email",
        "case__owner__username",
        "messages__message_text",
    )
    readonly_fields = ("last_message_at", "unread_for_admin", "unread_for_client")
    list_per_page = 50
    inlines = [CaseMessageInline]
    ordering = ["-last_message_at"]

    def get_queryset(self, request):
        """Optimize queryset with annotations and select_related."""
        qs = super().get_queryset(request)
        return qs.select_related(
            "case",
            "case__institution",
            "case__institution__institute_type",
            "case__institution__state",
            "case__owner",
        ).prefetch_related("messages").annotate(
            message_count=Count("messages")
        )

    def institution_display(self, obj):
        return obj.case.institution.name
    institution_display.short_description = "Institution"
    institution_display.admin_order_field = "case__institution__name"

    def owner_display(self, obj):
        return obj.case.owner.email
    owner_display.short_description = "Owner"
    owner_display.admin_order_field = "case__owner__email"

    def institute_type_display(self, obj):
        return obj.case.institution.institute_type.name
    institute_type_display.short_description = "Institute Type"
    institute_type_display.admin_order_field = "case__institution__institute_type__name"

    def state_display(self, obj):
        return obj.case.institution.state.name
    state_display.short_description = "State"
    state_display.admin_order_field = "case__institution__state__name"

    def message_count(self, obj):
        return obj.messages.count()
    message_count.short_description = "Messages"
    message_count.admin_order_field = "message_count"

    def last_message_preview(self, obj):
        last_msg = obj.messages.order_by("-created_at").first()
        if last_msg:
            preview = last_msg.message_text[:50] + "…" if len(last_msg.message_text) > 50 else last_msg.message_text
            sender = "Client" if last_msg.sender_type == CaseMessage.CLIENT else "Admin"
            return f"[{sender}] {preview}"
        return "—"
    last_message_preview.short_description = "Last Message"
    
    def unread_badge(self, obj):
        """Display unread count with badge styling."""
        if obj.unread_for_admin > 0:
            return format_html(
                '<span style="background: #f59e0b; color: white; padding: 2px 8px; border-radius: 12px; font-weight: bold;">{}</span>',
                obj.unread_for_admin
            )
        return "0"
    unread_badge.short_description = "Unread"

    actions = ['mark_as_resolved', 'mark_as_open']

    def mark_as_resolved(self, request, queryset):
        """Mark selected threads as resolved."""
        updated = queryset.update(status=CaseThread.RESOLVED)
        self.message_user(request, f"{updated} thread(s) marked as resolved.")
    mark_as_resolved.short_description = "Mark selected threads as resolved"

    def mark_as_open(self, request, queryset):
        """Mark selected threads as open."""
        updated = queryset.update(status=CaseThread.OPEN)
        self.message_user(request, f"{updated} thread(s) marked as open.")
    mark_as_open.short_description = "Mark selected threads as open"

    fieldsets = [
        (
            None,
            {
                "fields": ["client_case", "case", "status", "unread_for_admin", "unread_for_client", "last_message_at"],
                "description": "Thread management. To reply to messages, use the staff interface at /staff/threads/. Messages are shown inline below for reference only.",
            },
        ),
    ]
    
    def get_fieldsets(self, request, obj=None):
        """Add link to staff thread view in description."""
        fieldsets = super().get_fieldsets(request, obj)
        if obj:
            # Update description with thread ID
            fieldsets[0][1]["description"] = format_html(
                "Thread management. <strong>To reply to messages, use the staff interface:</strong> <a href='/staff/threads/{}/' target='_blank'>View Thread & Reply</a>. Messages are shown inline below for reference only.",
                obj.id
            )
        return fieldsets


# CaseMessage is now managed inline within CaseThreadAdmin
# Unregister CaseMessage from admin to avoid confusion
try:
    admin.site.unregister(CaseMessage)
except admin.sites.NotRegistered:
    pass
