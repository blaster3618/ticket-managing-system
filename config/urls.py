from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import path, include
from accounts.views import support_home, InitialPasswordChangeView, profile_settings
from tickets.views import ticket_list

urlpatterns = [
    path("settings/profile/", profile_settings, name="profile_settings"),
    path("admin/", admin.site.urls),
    path("accounts/login/", auth_views.LoginView.as_view(), name="login"),
    path("accounts/logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("accounts/password-change/", InitialPasswordChangeView.as_view(), name="password_change"),
    path("", ticket_list, name="home"),
    path("", include("tickets.urls")),
    path("support/", support_home, name="support_home"),
]
