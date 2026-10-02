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
def support_home(request):
    if not is_support(request.user):
        raise PermissionDenied
    from tickets.views import ticket_list
    return ticket_list(request)


@login_required
def profile_settings(request):
    from django.contrib import messages
    from django.shortcuts import redirect
    from .forms import ProfileForm
    from .models import User
    form = ProfileForm(request.POST or None, instance=request.user)
    if request.method == "POST" and form.is_valid():
        User.objects.filter(pk=request.user.pk).update(**form.cleaned_data)
        from mail_integration.models import EmailProof
        EmailProof.objects.filter(user=request.user).exclude(address__iexact=form.cleaned_data['email']).delete()
        messages.success(request, "Profile saved.")
        return redirect("profile_settings")
    from mail_integration.services import verified
    return render(request, "accounts/profile.html", {"form":form, "email_verified":verified(request.user)})


def login_client_ip(request):
    # Forwarded headers are untrusted here; the host must sanitize proxy metadata.
    return request.META.get("REMOTE_ADDR")
