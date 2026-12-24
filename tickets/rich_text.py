"""Formatting limited to inert tags and explicitly validated typography styles."""

import re
from html import escape
from html.parser import HTMLParser
from django.core.exceptions import ValidationError


FONTS = {name.lower(): name for name in ["Arial", "Verdana", "Georgia", "Tahoma", "Times New Roman", "Segoe UI"]}
SIZES = {"1": "8pt", "2": "10pt", "3": "12pt", "4": "14pt", "5": "18pt", "6": "24pt", "7": "36pt"}


def safe_styles(value):
    result = {}
    for declaration in value.split(";"):
        key, separator, raw = declaration.partition(":")
        if not separator:
            continue
        key, raw = key.strip().lower(), raw.strip().strip("\"'")
        lower = raw.lower()
        if key == "font-family" and lower in FONTS:
            result[key] = FONTS[lower]
        elif key == "font-size" and lower in set(SIZES.values()) | {
            "10px",
            "12px",
            "14px",
            "16px",
            "18px",
            "24px",
            "32px",
        }:
            result[key] = lower
        elif key == "text-align" and lower in {"left", "center", "right", "justify"}:
            result[key] = lower
        elif key in {"color", "background-color"}:
            if re.fullmatch(r"#[0-9a-f]{3}(?:[0-9a-f]{3})?", lower):
                result[key] = lower
            elif re.fullmatch(r"rgb\(\s*\d{1,3}\s*,\s*\d{1,3}\s*,\s*\d{1,3}\s*\)", lower) and all(
                int(n) <= 255 for n in re.findall(r"\d+", lower)
            ):
                result[key] = lower
    return ";".join(f"{key}:{value}" for key, value in result.items())


class IssueHTML(HTMLParser):
    allowed = {"p", "div", "br", "strong", "em", "u", "ul", "ol", "li", "span"}
    aliases = {"b": "strong", "i": "em", "font": "span"}

    def __init__(self, value):
        super().__init__(convert_charrefs=True)
        self.parts, self.text, self.stack = [], [], []
        self.feed(value)
        self.close()
        self.parts.extend(f"</{tag}>" for tag in reversed(self.stack))

    def handle_starttag(self, tag, attrs):
        attributes = dict(attrs)
        styles = attributes.get("style", "") or ""
        if tag == "font":
            styles += (
                f';font-family:{attributes.get("face", "")}'
                f';color:{attributes.get("color", "")}'
                f';font-size:{SIZES.get(attributes.get("size"), "")}'
            )
        if attributes.get("align"):
            styles += f';text-align:{attributes["align"]}'
        tag = self.aliases.get(tag, tag)
        if tag not in self.allowed:
            return
        style = safe_styles(styles)
        self.parts.append(f'<{tag}' + (f' style="{escape(style, quote=True)}"' if style else "") + ">")
        if tag in {"p", "div", "br", "li"}:
            self.text.append("\n")
        if tag != "br":
            self.stack.append(tag)

    def handle_endtag(self, tag):
        tag = self.aliases.get(tag, tag)
        if tag not in self.stack:
            return
        while self.stack:
            opened = self.stack.pop()
            self.parts.append(f"</{opened}>")
            if opened == tag:
                break
        if tag in {"p", "div", "li"}:
            self.text.append("\n")

    def handle_data(self, data):
        self.parts.append(escape(data))
        self.text.append(data)

    @property
    def html(self):
        return "".join(self.parts)

    @property
    def plain(self):
        return "".join(self.text).strip()


def clean_description(value, issue_format, *, required=False):
    if issue_format not in {"plain", "html"}:
        raise ValidationError("Choose a valid description format.")
    if len(value) > 10000:
        raise ValidationError("Use no more than 10,000 characters, including formatting.")
    parsed = IssueHTML(value) if issue_format == "html" else None
    content = parsed.plain if parsed else value.strip()
    if not content:
        if required:
            raise ValidationError("Enter some text before submitting.")
        return ""
    result = parsed.html if parsed else value.strip()
    if len(result) > 10000:
        raise ValidationError("Use no more than 10,000 characters, including formatting.")
    return result
