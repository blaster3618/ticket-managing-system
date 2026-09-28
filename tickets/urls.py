from django.urls import path
from . import views
urlpatterns = [path("tickets/new/", views.ticket_create, name="ticket_create"), path("tickets/<int:ticket_id>/", views.ticket_detail, name="ticket_detail"), path("settings/components/", views.component_settings, name="component_settings"), path("settings/components/<int:component_id>/", views.component_settings, name="component_edit")]
