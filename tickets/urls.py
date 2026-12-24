from django.urls import path
from . import views

urlpatterns = [
    path("tickets/new/", views.ticket_create, name="ticket_create"),
    path("tickets/<int:ticket_id>/", views.ticket_detail, name="ticket_detail"),
    path("settings/components/", views.component_settings, name="component_settings"),
    path("settings/components/<int:component_id>/", views.component_settings, name="component_edit"),
]

for action in ["claim", "classify", "priority", "reassign"]:
    urlpatterns.append(
        path(f"tickets/<int:ticket_id>/{action}/", views.ticket_action, {"action": action}, name=f"ticket_{action}")
    )

urlpatterns += [
    path("tickets/<int:ticket_id>/messages/", views.message_create, name="message_create"),
    path("tickets/<int:ticket_id>/transition/", views.ticket_transition, name="ticket_transition"),
    path("tickets/<int:ticket_id>/duplicate/", views.ticket_duplicate, name="ticket_duplicate"),
]

urlpatterns += [
    path("tickets/<int:ticket_id>/attachments/", views.attachment_upload, name="attachment_upload"),
    path("attachments/<int:attachment_id>/download/", views.attachment_download, name="attachment_download"),
    path("attachments/<int:attachment_id>/retry/", views.attachment_retry, name="attachment_retry"),
]

urlpatterns += [
    path("reports/", views.reports, name="reports"),
    path("reports/<str:dataset>.csv", views.report_download, name="report_download"),
]

urlpatterns += [path("settings/components/<int:component_id>/remove/", views.component_remove, name="component_remove")]

urlpatterns += [path("settings/", views.portal_settings, name="portal_settings")]

urlpatterns += [
    path("settings/categories/", views.category_settings, name="category_settings"),
    path("settings/categories/<int:category_id>/", views.category_settings, name="category_edit"),
    path("settings/categories/<int:category_id>/remove/", views.category_remove, name="category_remove"),
]

urlpatterns += [path("attachments/<int:attachment_id>/preview/", views.attachment_preview, name="attachment_preview")]

urlpatterns += [
    path("settings/uploads/", views.upload_policy_settings, name="upload_policy_settings"),
    path("tickets/<int:ticket_id>/upload-policy/", views.upload_policy_settings, name="case_upload_policy"),
]

for action in ["archive", "restore", "delete"]:
    urlpatterns.append(
        path(f"tickets/<int:ticket_id>/{action}/", views.ticket_retention, {"action": action}, name=f"ticket_{action}")
    )

urlpatterns += [path("tickets/<int:ticket_id>/details/", views.ticket_details_edit, name="ticket_details_edit")]

urlpatterns += [
    path("tickets/<int:ticket_id>/conversation/export/", views.conversation_export, name="conversation_export")
]
