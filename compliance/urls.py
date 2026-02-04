"""CaaS compliance URLs."""

from django.urls import path

from . import views

app_name = "compliance"

urlpatterns = [
    path("", views.case_list_view, name="case_list"),
    path("case/<uuid:client_case_id>/select/", views.client_case_select_view, name="client_case_select"),
    path("case/<uuid:client_case_id>/", views.client_case_detail_view, name="client_case_detail"),
    path("case/start/", views.wizard_start_view, name="wizard_start"),
    path("case/start/step-1/", views.wizard_step1_view, name="wizard_step1"),
    path("case/start/step-2/", views.wizard_step2_view, name="wizard_step2"),
    path("case/start/step-3/", views.wizard_step3_view, name="wizard_step3"),
    path("case/start/callback/", views.wizard_callback_form_view, name="wizard_callback_form"),
    path("case/start/thank-you/", views.wizard_callback_thankyou_view, name="wizard_callback_thankyou"),
    path("case/<uuid:client_case_id>/wizard/continue/", views.wizard_continue_view, name="wizard_continue"),
    # Legacy
    path("case/<int:case_id>/", views.case_detail_view, name="case_detail"),
    path(
        "case/<uuid:client_case_id>/block/<int:block_id>/",
        views.compliance_block_view,
        name="compliance_block",
    ),
    path("case/<uuid:client_case_id>/query/", views.query_form_view, name="query_form"),
    path("attachment/<int:attachment_id>/delete/", views.attachment_delete_view, name="attachment_delete"),
    # Staff views
    path("staff/threads/", views.staff_thread_list_view, name="staff_thread_list"),
    path("staff/threads/<int:thread_id>/", views.staff_thread_detail_view, name="staff_thread_detail"),
]
