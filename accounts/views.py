from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import PasswordChangeView
from django.core.exceptions import PermissionDenied
from django.shortcuts import render
from django.urls import reverse_lazy
from .permissions import is_support

class InitialPasswordChangeView(PasswordChangeView):
    template_name = "registration/password_change_form.html"
    success_url = reverse_lazy("home")

    def form_valid(self, form):
        response = super().form_valid(form)
        self.request.user.must_change_password = False
        self.request.user.save(update_fields=["must_change_password"])
        return response

@login_required
def home(request):
    return render(request, "tickets/list.html", {"support": is_support(request.user)})

@login_required
def support_home(request):
    if not is_support(request.user):
        raise PermissionDenied
    return home(request)
