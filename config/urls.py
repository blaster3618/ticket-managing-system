from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import path, include
from accounts.views import support_home, InitialPasswordChangeView, profile_settings
from tickets.views import ticket_list

from accounts.password_reset import password_reset, ResetConfirmView, request_verification, verify_email
from django.views.generic import TemplateView
from mail_integration import views as mail_views
from tickets.case_policy import case_policy_settings

urlpatterns = [
    path('settings/case-policy/', case_policy_settings, name='case_policy_settings'),
    path('settings/email/', mail_views.email_settings, name='email_settings'),
    path('settings/email/<int:mail_id>/', mail_views.review_email, name='review_email'),
    path('settings/email/delivery/<uuid:mail_id>/retry/', mail_views.retry_email, name='retry_email'),
    path("accounts/password-reset/", password_reset, name="password_reset"),
    path("accounts/password-reset/sent/", TemplateView.as_view(template_name="registration/password_reset_done.html"), name="password_reset_done"),
    path("accounts/reset/<uidb64>/<token>/", ResetConfirmView.as_view(), name="password_reset_confirm"),
    path("accounts/reset-complete/", TemplateView.as_view(template_name="registration/password_reset_complete.html"), name="password_reset_complete"),
    path("accounts/email/verify/", request_verification, name="request_email_verification"),
    path("accounts/email/verify/<str:token>/", verify_email, name="verify_email"),
    path("settings/profile/", profile_settings, name="profile_settings"),
    path("admin/", admin.site.urls),
    path("accounts/login/", auth_views.LoginView.as_view(), name="login"),
    path("accounts/logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("accounts/password-change/", InitialPasswordChangeView.as_view(), name="password_change"),
    path("", ticket_list, name="home"),
    path("", include("tickets.urls")),
    path("support/", support_home, name="support_home"),
]
