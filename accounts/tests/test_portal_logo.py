from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from django.contrib.auth.models import Group
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.urls import reverse
from PIL import Image

from ..models import ActivityLog, Company, User


def logo_upload(colour='navy'):
    image = BytesIO()
    Image.new('RGB', (640, 320), colour).save(image, 'JPEG')
    return SimpleUploadedFile('private-design.jpg', image.getvalue(), content_type='image/jpeg')


class PortalLogoTests(TestCase):
    def setUp(self):
        self.logo = Path(self.enterContext(TemporaryDirectory())) / 'portal-logo.png'
        self.enterContext(self.settings(PORTAL_LOGO_FILE=self.logo))
        self.admin = User.objects.create_user('admin', is_superuser=True, must_change_password=False)
        self.edit = reverse('portal_logo_settings')
        self.image = reverse('portal_logo')
        self.sidebar = reverse('portal_settings')
        self.client.force_login(self.admin)

    def test_upload_replace_and_remove_private_logo(self):
        self.assertContains(self.client.get(self.edit), 'multipart/form-data')
        self.assertEqual(self.client.get(self.image).status_code, 404)
        self.assertRedirects(self.client.post(self.edit, {'logo': logo_upload()}), self.edit)
        stored = self.logo.read_bytes()
        with Image.open(BytesIO(stored)) as image:
            self.assertEqual((image.format, image.size), ('PNG', (512, 256)))
        response = self.client.get(self.image)
        self.assertEqual(response.content, stored)
        self.assertEqual(response['Content-Type'], 'image/png')
        self.assertIn('no-store', response['Cache-Control'])
        self.assertIn('private', response['Cache-Control'])
        self.assertEqual(response['X-Content-Type-Options'], 'nosniff')
        self.assertContains(self.client.get(self.sidebar), f'src="{self.image}"')
        self.assertRedirects(self.client.post(self.edit, {'logo': logo_upload('red')}), self.edit)
        self.assertNotEqual(self.logo.read_bytes(), stored)
        self.assertRedirects(self.client.post(self.edit, {'action': 'remove'}), self.edit)
        self.assertFalse(self.logo.exists())
        self.assertEqual(self.client.get(self.image).status_code, 404)
        sidebar = self.client.get(self.sidebar)
        self.assertContains(sidebar, '<span class="brand-logo">Ticket Support</span>')
        self.assertNotContains(sidebar, 'logo-aureus.png')
        changes = ActivityLog.objects.filter(
            actor=self.admin, action='configuration_changed', target_type='portal_logo'
        )
        self.assertEqual(changes.count(), 3)
        for change in changes:
            self.assertNotIn('private-design.jpg', str(change.details))

    def test_group_logo_wins_and_unbranded_group_inherits_default(self):
        branded = Company.objects.create(name='Branded', photo=b'original group logo')
        plain = Company.objects.create(name='Plain')
        self.assertRedirects(self.client.post(self.edit, {'logo': logo_upload()}), self.edit)
        customer = User.objects.create_user('customer', company=plain, must_change_password=False)
        self.client.force_login(customer)
        self.assertContains(self.client.get(self.sidebar), f'src="{self.image}"')
        self.assertEqual(self.client.get(self.image).status_code, 200)
        customer.company = branded
        customer.save(update_fields=['company'])
        response = self.client.get(self.sidebar)
        group_photo = reverse('company_photo', args=[branded.pk])
        self.assertContains(response, f'src="{group_photo}"')
        self.assertNotContains(response, f'src="{self.image}"')
        self.client.force_login(self.admin)
        self.assertRedirects(self.client.post(self.edit, {'action': 'remove'}), self.edit)
        branded.refresh_from_db()
        plain.refresh_from_db()
        self.assertEqual(bytes(branded.photo), b'original group logo')
        self.assertFalse(plain.photo)

    def test_invalid_replacement_preserves_existing_image(self):
        self.assertRedirects(self.client.post(self.edit, {'logo': logo_upload()}), self.edit)
        original = self.logo.read_bytes()
        for content in (b'<svg/>', b'x' * (5 * 1024 * 1024 + 1)):
            response = self.client.post(self.edit, {'logo': SimpleUploadedFile('logo.png', content)})
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.context['form'].errors)
            self.assertEqual(self.logo.read_bytes(), original)

    def test_failed_write_keeps_the_previous_logo_and_cleans_up(self):
        self.assertRedirects(self.client.post(self.edit, {'logo': logo_upload()}), self.edit)
        original = self.logo.read_bytes()
        with patch.object(Path, 'replace', side_effect=PermissionError):
            response = self.client.post(self.edit, {'logo': logo_upload('red')})
        self.assertContains(response, 'The logo could not be updated')
        self.assertEqual(self.logo.read_bytes(), original)
        self.assertEqual(list(self.logo.parent.iterdir()), [self.logo])

    def test_only_administrators_can_change_the_logo(self):
        self.assertRedirects(self.client.post(self.edit, {'logo': logo_upload()}), self.edit)
        original = self.logo.read_bytes()
        self.client.logout()
        for url in (self.edit, self.image):
            self.assertRedirects(self.client.get(url), f'{reverse("login")}?next={url}')
        user = User.objects.create_user('non-admin', must_change_password=False)
        self.client.force_login(user)
        for role in ('customer', 'support'):
            if role == 'support':
                user.groups.add(Group.objects.get_or_create(name='Support')[0])
            with self.subTest(role=role):
                self.assertEqual(self.client.get(self.edit).status_code, 403)
                self.assertEqual(self.client.post(self.edit, {'logo': logo_upload('red')}).status_code, 403)
                self.assertEqual(self.client.post(self.edit, {'action': 'remove'}).status_code, 403)
                self.assertEqual(self.logo.read_bytes(), original)

    def test_first_sign_in_can_load_the_logo_but_cannot_skip_password_change(self):
        self.assertRedirects(self.client.post(self.edit, {'logo': logo_upload()}), self.edit)
        self.client.force_login(User.objects.create_user('first-login'))
        password = reverse('password_change')
        self.assertContains(self.client.get(password), f'src="{self.image}"')
        self.assertEqual(self.client.get(self.image).status_code, 200)
        self.assertRedirects(self.client.get(self.edit), password)
        group = Company.objects.create(name='Group', photo=b'existing logo')
        self.client.force_login(User.objects.create_user('first-group-login', company=group))
        own = reverse('company_photo', args=[group.pk])
        self.assertContains(self.client.get(password), f'src="{own}"')
        self.assertEqual(self.client.get(own).content, b'existing logo')
        self.assertRedirects(self.client.get(reverse('company_photo', args=[group.pk + 1])), password)
