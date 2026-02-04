"""
Email OTP authentication views. Template-based, server-rendered.
"""

import random
import string
from datetime import timedelta

from django.conf import settings
from django.contrib.auth import get_user_model, login
from django.contrib.auth.hashers import check_password, make_password
from django.contrib.auth import logout as auth_logout
from django.core.exceptions import ValidationError
from django.core.mail import send_mail
from django.core.validators import validate_email
from django.shortcuts import redirect, render
from django.utils import timezone

from .models import EmailOTP

User = get_user_model()

OTP_EXPIRY_MINUTES = 10
OTP_LENGTH = 6
MAX_ATTEMPTS = 5
RATE_LIMIT_SECONDS = 60


def _generate_otp():
    return "".join(random.choices(string.digits, k=OTP_LENGTH))


def _username_from_email(email):
    """Generate unique username from email (prefix + random suffix)."""
    base = email.split("@")[0].replace(".", "_")[:25]
    suffix = "".join(random.choices(string.ascii_lowercase + string.digits, k=8))
    return f"{base}_{suffix}"


def request_otp_view(request):
    """GET: email form. POST: validate, rate-limit, send OTP, redirect to verify."""
    errors = []
    email_value = (request.GET.get("email") or "").strip().lower()

    if request.method == "POST":
        email_value = (request.POST.get("email") or "").strip().lower()
        if not email_value:
            errors.append("Please enter your email address.")
        else:
            try:
                validate_email(email_value)
            except ValidationError:
                errors.append("Please enter a valid email address.")
                email_value = ""

        if not errors:
            now = timezone.now()
            rate_limit_after = now - timedelta(seconds=RATE_LIMIT_SECONDS)
            recent = (
                EmailOTP.objects.filter(email=email_value)
                .filter(created_at__gte=rate_limit_after)
                .order_by("-created_at")
                .first()
            )
            if recent:
                errors.append(
                    "Please wait at least 60 seconds before requesting another OTP."
                )
            else:
                otp = _generate_otp()
                otp_hash = make_password(otp)
                expires_at = now + timedelta(minutes=OTP_EXPIRY_MINUTES)
                EmailOTP.objects.create(
                    email=email_value,
                    otp_hash=otp_hash,
                    expires_at=expires_at,
                    last_sent_at=now,
                )
                subject = "Your login code – SR World Solutions"
                body = (
                    f"Your one-time login code is: {otp}\n\n"
                    "This code expires in 10 minutes.\n"
                    "If you didn't request this, ignore this email."
                )
                from_email = getattr(
                    settings, "DEFAULT_FROM_EMAIL", "mail@srworlds.in"
                )
                try:
                    send_mail(
                        subject,
                        body,
                        from_email,
                        [email_value],
                        fail_silently=False,
                    )
                except Exception as e:
                    errors.append(f"Could not send email: {e}")
                else:
                    request.session["otp_email"] = email_value
                    request.session["otp_sent_at"] = now.isoformat()
                    return redirect("otp_auth:verify_otp")

        return render(
            request,
            "otp_auth/request_otp.html",
            {"errors": errors, "email": email_value, "success_message": None},
        )

    if request.method == "GET":
        if request.GET.get("change") == "1":
            request.session.pop("otp_email", None)
            request.session.pop("otp_sent_at", None)
            email_value = ""

    return render(
        request,
        "otp_auth/request_otp.html",
        {"errors": [], "email": email_value, "success_message": None},
    )


def verify_otp_view(request):
    """GET: OTP form. POST: verify, login or create user, redirect to /."""
    email = request.session.get("otp_email")
    if not email:
        return redirect("otp_auth:request_otp")

    errors = []
    otp_value = ""

    if request.method == "POST":
        otp_value = (request.POST.get("otp") or "").strip()
        if not otp_value or len(otp_value) != OTP_LENGTH or not otp_value.isdigit():
            errors.append("Please enter the 6-digit code from your email.")
        else:
            record = (
                EmailOTP.objects.filter(email=email, is_used=False)
                .order_by("-created_at")
                .first()
            )
            if not record:
                errors.append("No valid OTP found. Please request a new code.")
                request.session.pop("otp_email", None)
                request.session.pop("otp_sent_at", None)
                return redirect("otp_auth:request_otp")
            if timezone.now() > record.expires_at:
                errors.append("This code has expired. Please request a new one.")
            elif record.attempts >= MAX_ATTEMPTS:
                errors.append("Too many failed attempts. Please request a new code.")
            else:
                record.attempts += 1
                record.save(update_fields=["attempts"])
                if not check_password(otp_value, record.otp_hash):
                    errors.append(
                        "Invalid code. Please try again or request a new one."
                    )
                else:
                    record.is_used = True
                    record.save(update_fields=["is_used"])
                    request.session.pop("otp_email", None)
                    request.session.pop("otp_sent_at", None)

                    user = User.objects.filter(email__iexact=email).first()
                    if not user:
                        username = _username_from_email(email)
                        while User.objects.filter(username=username).exists():
                            username = _username_from_email(email)
                        user = User(username=username, email=email)
                        user.set_unusable_password()
                        user.save()
                    login(
                        request,
                        user,
                        backend="django.contrib.auth.backends.ModelBackend",
                    )
                    return redirect(settings.LOGIN_REDIRECT_URL)

        return render(
            request,
            "otp_auth/verify_otp.html",
            {"errors": errors, "email": email, "otp": otp_value},
        )

    return render(
        request,
        "otp_auth/verify_otp.html",
        {"errors": [], "email": email, "otp": ""},
    )


def logout_view(request):
    """Log out and redirect to OTP login."""
    auth_logout(request)
    return redirect(settings.LOGOUT_REDIRECT_URL)
