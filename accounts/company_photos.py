"""Small, normalized group photos kept private with their group record."""

from io import BytesIO
import warnings

from PIL import Image, ImageOps
from django import forms
from django.contrib.auth.decorators import login_required
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_safe

from .models import Company
from .permissions import is_support


def clean_company_photo(uploaded):
    if not uploaded:
        return None
    maximum = 5 * 1024 * 1024
    if not 0 < uploaded.size <= maximum:
        raise forms.ValidationError("Choose an image up to 5 MB.")
    data = uploaded.read(maximum + 1)
    if len(data) > maximum:
        raise forms.ValidationError("Choose an image up to 5 MB.")
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            with Image.open(BytesIO(data)) as picture:
                if picture.format not in {"PNG", "JPEG", "WEBP"} or picture.width * picture.height > 16_000_000:
                    raise ValueError("Unsupported image or dimensions")
                picture.verify()
            with Image.open(BytesIO(data)) as picture:
                picture = ImageOps.exif_transpose(picture).convert("RGBA")
                picture.thumbnail((512, 512))
                picture.info.clear()
                output = BytesIO()
                picture.save(output, format="PNG")
                return output.getvalue()
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError, Image.DecompressionBombWarning) as error:
        raise forms.ValidationError(
            "Choose a readable PNG, JPEG or WebP image with no more than 16 million pixels."
        ) from error


class CompanyPhotoForm(forms.ModelForm):
    photo_upload = forms.FileField(
        label="Group photo",
        required=False,
        widget=forms.FileInput(attrs={"accept": "image/png,image/jpeg,image/webp"}),
        help_text=(
            "Optional. PNG, JPEG or WebP, up to 5 MB and 16 million pixels. "
            "Replaces the top-left logo on the user page for this group."
        ),
    )
    remove_photo = forms.BooleanField(label="Remove current photo", required=False)

    class Meta:
        model = Company
        fields = ["name"]

    def clean_photo_upload(self):
        return clean_company_photo(self.cleaned_data.get("photo_upload"))

    def clean(self):
        cleaned = super().clean()
        if cleaned.get("photo_upload") and cleaned.get("remove_photo"):
            raise forms.ValidationError("Upload a replacement photo or remove the current photo, not both.")
        return cleaned

    def save(self, commit=True):
        if self.cleaned_data.get("remove_photo"):
            self.instance.photo = b""
        elif self.cleaned_data.get("photo_upload"):
            self.instance.photo = self.cleaned_data["photo_upload"]
        return super().save(commit=commit)


@login_required
@require_safe
def company_photo(request, company_id):
    if not is_support(request.user) and request.user.company_id != company_id:
        raise Http404
    company = get_object_or_404(Company, pk=company_id)
    if not company.photo:
        raise Http404
    return photo_response(company.photo)


def photo_response(photo):
    response = HttpResponse(bytes(photo), content_type="image/png")
    response["Cache-Control"] = "no-store, private"
    response["X-Content-Type-Options"] = "nosniff"
    return response
