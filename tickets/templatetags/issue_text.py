from django import template
from django.utils.html import escape
from django.template.defaultfilters import linebreaksbr
from django.utils.safestring import mark_safe
from tickets.rich_text import IssueHTML

register = template.Library()


@register.filter
def issue_description(value, issue_format):
    return mark_safe(IssueHTML(value).html) if issue_format == "html" else linebreaksbr(escape(value))


@register.filter
def decimal_size(value):
    return f"{value / 1_000_000:.2f} MB" if value >= 1_000_000 else f"{value / 1000:.1f} KB"
