from django.test import TestCase

from ..admin import PortalUserAdmin
from ..models import User
from ..password_reset import ResetConfirmView
from ..views import InitialPasswordChangeView


class PasswordPolicyTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(
            'alexuser',
            email='alex@example.com',
            password='previous-password',
            must_change_password=False,
        )

    def forms(self, password, confirmation=None, current='previous-password'):
        for form_class, first, second in (
            (InitialPasswordChangeView.form_class, 'new_password1', 'new_password2'),
            (ResetConfirmView.form_class, 'new_password1', 'new_password2'),
            (PortalUserAdmin.change_password_form, 'password1', 'password2'),
        ):
            user = User.objects.get(pk=self.user.pk)
            yield form_class(
                user,
                {
                    first: password,
                    second: password if confirmation is None else confirmation,
                    'usable_password': 'true',
                    'old_password': current,
                },
            )

    def test_eight_characters_accepts_numeric_common_and_user_similar_passwords(self):
        current = 'previous-password'
        for password in ('12345678', 'password', 'alexuser', 'longer password'):
            for form in self.forms(password, current=current):
                with self.subTest(password=password, form=type(form).__name__):
                    self.assertTrue(form.is_valid(), form.errors)
                    form.save()
                    self.user.refresh_from_db()
                    self.assertTrue(self.user.check_password(password))
            current = password

    def test_seven_characters_is_rejected_without_changing_password(self):
        for form in self.forms('aB3!xY7'):
            with self.subTest(form=type(form).__name__):
                self.assertFalse(form.is_valid())
                codes = {error.code for errors in form.errors.as_data().values() for error in errors}
                self.assertIn('password_too_short', codes)
                self.user.refresh_from_db()
                self.assertTrue(self.user.check_password('previous-password'))

    def test_confirmation_must_match_even_when_both_passwords_are_long_enough(self):
        for form in self.forms('12345678', '87654321'):
            with self.subTest(form=type(form).__name__):
                self.assertFalse(form.is_valid())
                codes = {error.code for errors in form.errors.as_data().values() for error in errors}
                self.assertIn('password_mismatch', codes)
                self.user.refresh_from_db()
                self.assertTrue(self.user.check_password('previous-password'))
