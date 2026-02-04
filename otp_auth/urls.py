"""OTP auth URLs."""

from django.urls import path

from . import views

app_name = "otp_auth"

urlpatterns = [
    path("login/", views.request_otp_view, name="request_otp"),
    path("verify/", views.verify_otp_view, name="verify_otp"),
    path("logout/", views.logout_view, name="logout"),
]
