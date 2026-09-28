from django import forms
from accounts.models import User
from accounts.permissions import is_support
from .models import Category, Component, Ticket

class TicketForm(forms.Form):
    requester = forms.ModelChoiceField(queryset=User.objects.none())
    subject = forms.CharField(max_length=200)
    category = forms.ModelChoiceField(queryset=Category.objects.none(), help_text="Type of issue")
    component = forms.ModelChoiceField(queryset=Component.objects.none(), help_text="Affected product or module")
    issue_date = forms.DateField(required=False, widget=forms.DateInput(attrs={"type": "date"}), help_text="When did the issue occur? Optional.")
    requester_priority = forms.ChoiceField(label="Priority", choices=Ticket.Priority.choices, initial=Ticket.Priority.NORMAL)
    scenario = forms.CharField(max_length=10000, widget=forms.Textarea, help_text="Describe the situation and steps leading to the issue.")
    expected_result = forms.CharField(max_length=10000, required=False, widget=forms.Textarea, help_text="What did you expect to happen? Optional for general enquiries.")
    actual_result = forms.CharField(max_length=10000, required=False, widget=forms.Textarea, help_text="What happened instead? Include any error message.")

    def __init__(self, *args, actor, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["category"].queryset = Category.objects.filter(active=True)
        self.fields["component"].queryset = Component.objects.filter(active=True)
        if is_support(actor):
            self.fields["requester"].queryset = User.objects.filter(is_active=True).select_related("company").order_by("username")
            self.fields["requester"].label_from_instance = lambda user: f"{user.get_full_name() or user.username} ({user.username}) — {user.company or 'Company missing'}"
        else:
            del self.fields["requester"]

class ComponentForm(forms.ModelForm):
    class Meta:
        model = Component
        fields = ["name", "sort_order", "active"]
