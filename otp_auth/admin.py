"""OTP auth admin."""

from django.contrib import admin
from .models import ClientProfile, EmailOTP


@admin.register(EmailOTP)
class EmailOTPAdmin(admin.ModelAdmin):
    list_display = ("email", "created_at", "expires_at", "is_used", "attempts")
    search_fields = ("email",)
    list_filter = ("is_used", "created_at")


@admin.register(ClientProfile)
class ClientProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "full_name", "mobile")
    search_fields = ("user__email", "full_name", "mobile")
