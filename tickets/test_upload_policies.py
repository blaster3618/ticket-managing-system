import tempfile
from pathlib import Path
from unittest.mock import patch
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from accounts.models import User
from .models import Attachment, ConfigurationEvent, UploadPolicy
from .test_workflow import WorkflowFixture
from .upload_policies import effective_policy, policy_values, default_policy, save_policy, MB
from .attachments import upload_attachment
from .workflow import add_message


class UploadPolicyTests(WorkflowFixture, TestCase):
    def setUp(self):
        self.make_fixture()
        self.admin = User.objects.create_superuser('policy-admin', password='unused', must_change_password=False)
        self.temp = tempfile.TemporaryDirectory(); self.addCleanup(self.temp.cleanup)
        self.settings = override_settings(PRIVATE_ATTACHMENT_ROOT=Path(self.temp.name)); self.settings.enable(); self.addCleanup(self.settings.disable)
        self.defaults = {**policy_values(default_policy()), 'expected_version':1}
        self.case_url = f'/tickets/{self.ticket.pk}/upload-policy/'

    def data(self, **changes):
        self.ticket.refresh_from_db()
        return {**self.defaults, 'expected_version':self.ticket.version, 'reason':'Larger diagnostic files', **changes}

    def file(self, size=4):
        return SimpleUploadedFile('notes.txt', b'a'*size, content_type='text/plain')

    def test_admin_defaults_staff_overrides_restore_and_audits(self):
        for actor in [self.customer, self.staff_a]:
            self.client.force_login(actor)
            self.assertEqual(self.client.get('/settings/uploads/').status_code,403)
            self.assertEqual(self.client.post('/settings/uploads/',self.defaults).status_code,403)
        self.client.force_login(self.customer)
        self.assertEqual(self.client.get(self.case_url).status_code,403)
        self.assertEqual(self.client.post(self.case_url,self.data()).status_code,403)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.post('/settings/uploads/',{**self.defaults,'max_file_mb':2,'max_files':2}).status_code,302)
        self.assertEqual(default_policy().max_file_mb,2)
        self.assertEqual(ConfigurationEvent.objects.filter(after__has_key='upload_policy').count(),1)
        self.assertEqual(self.client.post('/settings/uploads/',self.defaults).status_code,409)
        self.client.force_login(self.staff_a)
        old_public=self.ticket.public_updated_at
        data=self.data(max_file_mb=4,max_files=6)
        self.assertEqual(self.client.post(self.case_url,data).status_code,302)
        self.ticket.refresh_from_db()
        self.assertEqual(effective_policy(self.ticket)['max_file_mb'],4)
        self.assertEqual(self.ticket.public_updated_at,old_public)
        event=self.ticket.events.get(kind='upload_policy_changed')
        self.assertEqual(event.visibility,'internal');self.assertEqual(event.reason,'Larger diagnostic files')
        self.assertEqual(self.client.post(self.case_url,data).status_code,409)
        self.client.force_login(self.customer)
        page=self.client.get(f'/tickets/{self.ticket.pk}/')
        self.assertContains(page,'Up to 6 files, 4 MB each')
        self.assertNotContains(page,'Larger diagnostic files')
        self.assertNotContains(page,'Upload &amp; Storage Policies')
        self.client.force_login(self.staff_b)
        self.assertEqual(self.client.post(self.case_url,self.data(policy_action='reset',reason='')).status_code,302)
        self.ticket.refresh_from_db();self.assertEqual(self.ticket.upload_policy_override,{})
        self.assertEqual(effective_policy(self.ticket)['max_file_mb'],2)
        self.assertEqual(self.ticket.events.filter(kind='upload_policy_changed').count(),2)

    def test_invalid_policy_rejected_and_service_enforces_roles(self):
        self.client.force_login(self.admin)
        for changes in [{'allowed_types':['exe']},{'allowed_types':[]},{'max_file_mb':101},{'max_files':21},{'max_file_mb':10,'max_batch_mb':1},{'max_case_mb':1},{'max_case_mb':-1}]:
            page=self.client.post('/settings/uploads/',{**self.defaults,**changes})
            self.assertTrue(page.context['form'].errors)
        self.assertFalse(UploadPolicy.objects.exists())
        with self.assertRaises(PermissionDenied):save_policy(self.staff_a,self.defaults)
        with self.assertRaises(PermissionDenied):save_policy(self.customer,self.data(),self.ticket.pk)
        with self.assertRaises(ValidationError):save_policy(self.staff_a,self.data(reason=''),self.ticket.pk)

    def test_effective_limits_cover_type_size_count_batch_and_case_storage(self):
        save_policy(self.staff_a,self.data(max_file_mb=1,max_files=2,max_batch_mb=1,max_case_mb=2,allowed_types=['txt']),self.ticket.pk)
        with patch('tickets.attachments.scan_file',return_value='approved'):
            with self.assertRaises(ValidationError):upload_attachment(self.customer,self.ticket.pk,None,self.file(MB+1))
            with self.assertRaises(ValidationError):upload_attachment(self.customer,self.ticket.pk,None,SimpleUploadedFile('x.png',b'png',content_type='image/png'))
            item=upload_attachment(self.customer,self.ticket.pk,None,self.file(MB))
            with self.assertRaises(ValidationError):upload_attachment(self.customer,self.ticket.pk,None,self.file())
            message=add_message(self.staff_a,self.ticket.pk,'Internal','internal')
            upload_attachment(self.staff_a,self.ticket.pk,message.pk,self.file(MB))
            another=add_message(self.customer,self.ticket.pk,'More','public')
            with self.assertRaises(ValidationError):upload_attachment(self.customer,self.ticket.pk,another.pk,self.file())
            self.assertEqual(self.ticket.attachments.count(),2)
            self.client.force_login(self.customer)
            response=self.client.get(f'/attachments/{item.pk}/download/')
            self.assertEqual(response.status_code,200);self.assertEqual(len(b"".join(response.streaming_content)),MB)
        # Failed or rejected bytes do not consume the quota.
        Attachment.objects.filter(ticket=self.ticket).update(scan_status='rejected')
        with patch('tickets.attachments.scan_file',return_value='scan_failed'):
            upload_attachment(self.customer,self.ticket.pk,None,self.file())
            upload_attachment(self.customer,self.ticket.pk,None,self.file())
            with self.assertRaises(ValidationError):upload_attachment(self.customer,self.ticket.pk,None,self.file())

    def test_batch_route_uses_override_and_default_picker_is_dynamic(self):
        save_policy(self.admin,{**self.defaults,'allowed_types':['txt'],'max_file_mb':3})
        self.client.force_login(self.customer)
        page=self.client.get('/tickets/new/')
        self.assertContains(page,'accept=".txt,.log"');self.assertContains(page,'3 MB each')
        save_policy(self.staff_a,self.data(max_files=6),self.ticket.pk)
        with patch('tickets.attachments.scan_file',return_value='approved'):
            response=self.client.post(f'/tickets/{self.ticket.pk}/attachments/',{'files':[self.file() for _ in range(6)]})
        self.assertEqual(response.status_code,302);self.assertEqual(self.ticket.attachments.count(),6)
        before=self.ticket.attachments.count()
        self.client.post(f'/tickets/{self.ticket.pk}/attachments/',{'files':[self.file() for _ in range(7)]})
        self.assertEqual(self.ticket.attachments.count(),before)

    def test_inline_policy_keeps_conversation_and_validation_draft(self):
        self.client.force_login(self.staff_a)
        case_url = f'/tickets/{self.ticket.pk}/'
        page = self.client.get(case_url)
        self.assertContains(page, '<summary>Upload &amp; Storage Policies</summary>')
        self.assertContains(page, 'name="return_to_case" value="1"')
        invalid = self.data(return_to_case='1', max_files=7, reason='')
        page = self.client.post(self.case_url, invalid)
        self.assertContains(page, '<details data-case-action="policy" class="case-upload-policy" open>')
        self.assertContains(page, 'Conversation')
        self.assertEqual(page.context['upload_policy_form']['max_files'].value(), '7')
        valid = self.data(return_to_case='1', max_files=7)
        self.assertRedirects(self.client.post(self.case_url, valid), case_url)
        stale = self.client.post(self.case_url, valid)
        self.assertEqual(stale.status_code, 409)
        self.assertContains(stale, '<details data-case-action="policy" class="case-upload-policy" open>', status_code=409)
        self.assertRedirects(self.client.post(self.case_url, self.data(return_to_case='1', policy_action='reset', reason='')), case_url)

    def test_decimal_storage_labels_match_enforced_bytes(self):
        from .templatetags.issue_text import decimal_size
        self.assertEqual(MB, 1_000_000)
        for size, label in [(1000, "1.0 KB"), (1500, "1.5 KB"), (1_000_000, "1.00 MB"), (1_500_000, "1.50 MB")]:
            with self.subTest(size=size):
                self.assertEqual(decimal_size(size), label)
