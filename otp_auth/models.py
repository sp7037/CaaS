"""
OTP-based email authentication for CaaS clients.
"""

from django.conf import settings
from django.db import models


class EmailOTP(models.Model):
    """
    Stores hashed OTP for email login. OTP expires in 10 minutes.
    Max 5 verification attempts; rate limit: 1 send per 60 seconds per email.
    """
    email = models.EmailField(db_index=True)
    otp_hash = models.CharField(max_length=256)
    created_at = models.DateTimeField(auto_now_add=True)
    expires_at = models.DateTimeField()
    attempts = models.PositiveIntegerField(default=0)
    is_used = models.BooleanField(default=False)
    last_sent_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-created_at"]
        verbose_name = "Email OTP"
        verbose_name_plural = "Email OTPs"

    def __str__(self):
        return f"{self.email} @ {self.created_at} (used={self.is_used})"


class ClientProfile(models.Model):
    """Optional client profile linked to User."""
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name="client_profile",
    )
    full_name = models.CharField(max_length=128, blank=True)
    mobile = models.CharField(max_length=20, blank=True)

    class Meta:
        verbose_name = "Client Profile"
        verbose_name_plural = "Client Profiles"

    def __str__(self):
        return self.full_name or self.user.email or str(self.user)
