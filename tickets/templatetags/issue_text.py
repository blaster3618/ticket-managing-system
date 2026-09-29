from django import template
from django.utils.html import escape
from django.template.defaultfilters import linebreaksbr
from django.utils.safestring import mark_safe
from tickets.rich_text import IssueHTML

register = template.Library()

@register.filter
def issue_description(value, issue_format):
    return mark_safe(IssueHTML(value).html) if issue_format == "html" else linebreaksbr(escape(value))
