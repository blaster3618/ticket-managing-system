import tempfile
from pathlib import Path
from unittest.mock import patch
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from accounts.models import User
from .test_workflow import WorkflowFixture
from .models import Ticket, Attachment
from .queries import filtered_tickets
from .workflow import archive_ticket, delete_ticket, add_message, claim_ticket
from .attachments import upload_attachment, private_path


class RetentionTests(WorkflowFixture, TestCase):
    def setUp(self):
        self.make_fixture()
        self.admin = User.objects.create_superuser("retention-admin", password="unused", must_change_password=False)

    def test_archive_scope_restore_and_read_only(self):
        with self.assertRaises(PermissionDenied): archive_ticket(self.customer, self.ticket.pk, self.ticket.version)
        archived = archive_ticket(self.staff_a, self.ticket.pk, self.ticket.version)
        self.assertFalse(filtered_tickets(self.staff_a, {}).exists())
        self.client.force_login(self.staff_a)
        self.assertEqual(self.client.get("/")["X-Frame-Options"], "SAMEORIGIN")
        self.assertEqual(list(filtered_tickets(self.staff_a, {"queue":"archived"})), [archived])
        self.assertTrue(filtered_tickets(self.customer, {}).exists())
        self.assertFalse(filtered_tickets(self.customer, {"queue":"active"}).exists())
        for actor in [self.customer, self.staff_a, self.admin]:
            self.client.force_login(actor)
            page = self.client.get(f"/tickets/{archived.pk}/")
            self.assertContains(page, "read-only")
            self.assertNotContains(page, 'id="case-composer"')
            with self.assertRaises(ValidationError): add_message(actor, archived.pk, "Blocked", "public")
        with self.assertRaises(ValidationError): claim_ticket(self.staff_a, archived.pk)
        with self.assertRaises(ValidationError): archive_ticket(self.staff_a, archived.pk, 1, restore=True)
        restored = archive_ticket(self.staff_b, archived.pk, archived.version, restore=True)
        self.assertIsNone(restored.archived_at)
        self.assertTrue(filtered_tickets(self.staff_a, {}).exists())
        self.assertEqual(restored.events.filter(kind__in=["archived","restored"]).count(), 2)

    def test_admin_only_delete_confirmation_and_private_file_cleanup(self):
        with tempfile.TemporaryDirectory() as root, override_settings(PRIVATE_ATTACHMENT_ROOT=root), patch("tickets.attachments.scan_file", return_value="approved"):
            item = upload_attachment(self.customer, self.ticket.pk, None, SimpleUploadedFile("evidence.txt", b"evidence", content_type="text/plain"))
            path = private_path(item.storage_key)
            self.ticket.refresh_from_db()
            for actor in [self.customer, self.staff_a]:
                self.client.force_login(actor)
                self.assertEqual(self.client.post(f"/tickets/{self.ticket.pk}/delete/", {"expected_version":1,"confirmation":self.ticket.reference}).status_code,403)
            self.client.force_login(self.admin)
            self.assertEqual(self.client.get(f"/tickets/{self.ticket.pk}/delete/").status_code,405)
            self.assertEqual(self.client.post(f"/tickets/{self.ticket.pk}/delete/", {"expected_version":1,"confirmation":"wrong"}).status_code,409)
            self.assertTrue(path.exists())
            with self.captureOnCommitCallbacks(execute=True):
                delete_ticket(self.admin, self.ticket.pk, self.ticket.version, self.ticket.reference)
            self.assertFalse(Ticket.objects.filter(pk=self.ticket.pk).exists())
            self.assertFalse(Attachment.objects.exists())
            self.assertFalse(path.exists())
            self.assertTrue(User.objects.filter(pk=self.customer.pk).exists())

    def test_partial_file_retry_does_not_duplicate_reply(self):
        self.client.force_login(self.customer)
        with tempfile.TemporaryDirectory() as root, override_settings(PRIVATE_ATTACHMENT_ROOT=root), patch("tickets.attachments.scan_file", return_value="approved"):
            response = self.client.post(f"/tickets/{self.ticket.pk}/messages/", {"body":"One reply", "visibility":"public", "files":[SimpleUploadedFile("good.txt",b"good",content_type="text/plain"),SimpleUploadedFile("bad.png",b"not an image",content_type="image/png")]}, HTTP_X_REQUESTED_WITH="XMLHttpRequest")
            result=response.json()
            self.assertEqual(result["failed_indexes"], [1])
            self.assertTrue(result["upload_errors"])
            self.assertEqual(self.ticket.messages.count(),1)
            response=self.client.post(result["retry_url"], {"message_id":result["message_id"],"body":"Should not be posted again", "files":SimpleUploadedFile("fixed.txt",b"fixed",content_type="text/plain")}, HTTP_X_REQUESTED_WITH="XMLHttpRequest")
            self.assertEqual(response.json()["upload_errors"],[])
            self.assertEqual(self.ticket.messages.count(),1)
            self.assertEqual(self.ticket.attachments.count(),2)
            page=self.client.get(f"/tickets/{self.ticket.pk}/")
            self.assertContains(page,"good.txt")
            self.assertContains(page,"fixed.txt")

    def test_archive_blocks_uploads_but_preserves_customer_downloads(self):
        with tempfile.TemporaryDirectory() as root, override_settings(PRIVATE_ATTACHMENT_ROOT=root), patch("tickets.attachments.scan_file", return_value="approved"):
            item = upload_attachment(self.customer,self.ticket.pk,None,SimpleUploadedFile("retained.txt",b"retained",content_type="text/plain"))
            self.ticket.refresh_from_db()
            archive_ticket(self.staff_a,self.ticket.pk,self.ticket.version)
            self.client.force_login(self.customer)
            response=self.client.get(f"/attachments/{item.pk}/download/")
            self.assertEqual(b"".join(response.streaming_content),b"retained")
            response=self.client.post(f"/tickets/{self.ticket.pk}/attachments/", {"files":SimpleUploadedFile("blocked.txt",b"blocked",content_type="text/plain")}, HTTP_X_REQUESTED_WITH="XMLHttpRequest")
            self.assertEqual(response.json()["failed_indexes"],[0])
            self.assertEqual(self.ticket.attachments.count(),1)
            self.assertIn("archived",response.json()["upload_errors"][0])
