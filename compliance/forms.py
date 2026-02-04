"""
Django forms for the Start Case Wizard (single step 1: institute + state + case type).
"""

from django import forms

from .models import InstituteMode, InstituteType, State


class WizardStep1Form(forms.Form):
    """Step 1: Institute – mode, name, state, case type, hill status (if relevant)."""

    institute_mode = forms.ChoiceField(
        choices=[("", "-- Select --")] + list(InstituteMode.CHOICES),
        required=True,
        label="Institute Mode",
    )
    institute_name = forms.CharField(
        max_length=256,
        required=True,
        label="Institute Name",
        widget=forms.TextInput(attrs={"placeholder": "e.g. ABC School, XYZ College", "autocomplete": "organization"}),
    )
    state = forms.ModelChoiceField(
        queryset=State.objects.all().order_by("name"),
        required=True,
        label="State",
        empty_label="-- Select --",
    )
    institute_type = forms.ModelChoiceField(
        queryset=InstituteType.objects.filter(is_active=True).order_by("name"),
        required=True,
        label="Case Type / Institute Type",
        empty_label="-- Select --",
    )
    hill_status = forms.ChoiceField(
        choices=[("", "-- Select --"), ("HILL", "Hill"), ("NON_HILL", "Non-hill"), ("NA", "N/A")],
        required=False,
        label="Hill / Non-hill",
        help_text="Mandatory for hill states.",
    )

    def clean_hill_status(self):
        hill = (self.cleaned_data.get("hill_status") or "").strip()
        state = self.cleaned_data.get("state")
        if state and getattr(state, "is_hill_state", False) and not hill:
            raise forms.ValidationError("Please select Hill or Non-hill for this state.")
        return hill or "NA"


class WizardCallbackForm(forms.Form):
    """Form for Request Free Call Back: 10-digit mobile number."""

    phone = forms.CharField(
        max_length=10,
        min_length=10,
        required=True,
        label="Mobile Number",
        widget=forms.TextInput(
            attrs={
                "placeholder": "Enter 10-digit mobile number",
                "pattern": "[0-9]{10}",
                "inputmode": "numeric",
                "maxlength": "10",
                "autocomplete": "tel",
            }
        ),
        help_text="Required for call back. Enter 10-digit mobile number.",
    )

    def clean_phone(self):
        value = (self.cleaned_data.get("phone") or "").strip().replace(" ", "")
        if not value.isdigit() or len(value) != 10:
            raise forms.ValidationError("Please enter a valid 10-digit mobile number.")
        return value
