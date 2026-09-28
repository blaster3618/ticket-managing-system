from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import path
from accounts.views import home, support_home, InitialPasswordChangeView

urlpatterns = [
    path("admin/", admin.site.urls),
    path("accounts/login/", auth_views.LoginView.as_view(), name="login"),
    path("accounts/logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("accounts/password-change/", InitialPasswordChangeView.as_view(), name="password_change"),
    path("", home, name="home"),
    path("support/", support_home, name="support_home"),
]
