import io
import tempfile
from pathlib import Path
from unittest.mock import patch
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from .test_workflow import WorkflowFixture
from . import workflow

class AttachmentTests(WorkflowFixture,TestCase):
    def setUp(self):
        self.make_fixture()
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.settings=override_settings(PRIVATE_ATTACHMENT_ROOT=Path(self.temp.name),CLAMSCAN_PATH="not-installed-test-scanner",CLAMAV_DATABASE="")
        self.settings.enable();self.addCleanup(self.settings.disable)

    def test_upload_route_preserves_case_on_scanner_failure(self):
        self.client.force_login(self.customer)
        response=self.client.post(f"/tickets/{self.ticket.pk}/attachments/", {"files":SimpleUploadedFile("notes.txt",b"diagnostic details",content_type="text/plain")})
        self.assertEqual(response.status_code,302)
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.subject,"Broken export")
        item=self.ticket.attachments.get()
        self.assertEqual(item.scan_status,"scan_failed")
        self.assertEqual(self.client.get(f"/attachments/{item.pk}/download/").status_code,404)
        self.assertEqual(self.client.get(f"/attachments/{item.pk}/preview/").status_code,404)

    def test_allowed_files_private_download_and_internal_parent(self):
        from .attachments import upload_attachment
        from PIL import Image
        from pypdf import PdfWriter
        files=[("note.txt",b"hello","text/plain")]
        for fmt,name,mime in [("PNG","shot.png","image/png"),("JPEG","shot.jpg","image/jpeg")]:
            data=io.BytesIO();Image.new("RGB",(2,2)).save(data,format=fmt);files.append((name,data.getvalue(),mime))
        data=io.BytesIO();pdf=PdfWriter();pdf.add_blank_page(width=72,height=72);pdf.write(data);files.append(("report.pdf",data.getvalue(),"application/pdf"))
        with patch("tickets.attachments.scan_file",return_value="approved"):
            for name,data,mime in files:
                item=upload_attachment(self.customer,self.ticket.pk,None,SimpleUploadedFile(name,data,content_type=mime))
                self.assertEqual(item.scan_status,"approved")
                self.client.force_login(self.customer)
                response=self.client.get(f"/attachments/{item.pk}/download/")
                self.assertEqual(response.status_code,200)
                self.assertIn("attachment;",response["Content-Disposition"])
                self.assertEqual(response["X-Content-Type-Options"],"nosniff")
                self.assertEqual(b"".join(response.streaming_content),data)
                preview=self.client.get(f"/attachments/{item.pk}/preview/")
                self.assertEqual(preview.status_code,200)
                self.assertIn("inline;",preview["Content-Disposition"])
                self.assertIn("sandbox",preview["Content-Security-Policy"])
                self.assertEqual(preview["X-Frame-Options"],"SAMEORIGIN")
                self.assertEqual(preview["Cache-Control"],"private, no-store")
                self.assertEqual(b"".join(preview.streaming_content),data)
            message=workflow.add_message(self.staff_a,self.ticket.pk,"Secret","internal")
            item=upload_attachment(self.staff_a,self.ticket.pk,message.pk,SimpleUploadedFile("secret.txt",b"secret",content_type="text/plain"))
        self.assertEqual(self.client.get(f"/attachments/{item.pk}/download/").status_code,404)
        self.assertEqual(self.client.get(f"/attachments/{item.pk}/preview/").status_code,404)
        self.assertNotContains(self.client.get(f"/tickets/{self.ticket.pk}/"),"secret.txt")
        with self.assertRaises(PermissionDenied):upload_attachment(self.customer,self.ticket.pk,message.pk,SimpleUploadedFile("x.txt",b"x",content_type="text/plain"))

    def test_type_size_and_parent_validation(self):
        from .attachments import upload_attachment
        for name,data,mime in [("x.exe",b"MZ123","application/octet-stream"),("x.html",b"<html>bad</html>","text/html"),("x.txt",b"<svg onload=bad>","text/plain"),("x.svg",b"<svg/>","image/svg+xml"),("x.zip",b"PK123","application/zip"),("x.png",b"not png","image/png"),("x.txt",b"hello","image/png"),("x.txt",b"","text/plain"),("x.txt",b"a"*(10*1024*1024+1),"text/plain")]:
            with self.subTest(name=name):
                with self.assertRaises(ValidationError):upload_attachment(self.customer,self.ticket.pk,None,SimpleUploadedFile(name,data,content_type=mime))
        self.assertEqual(self.ticket.attachments.count(),0)

    def test_scan_rejection_retry_and_failure_cleanup(self):
        from .attachments import upload_attachment,retry_attachment
        with patch("tickets.attachments.scan_file",return_value="rejected"):
            rejected=upload_attachment(self.customer,self.ticket.pk,None,SimpleUploadedFile("bad.txt",b"test",content_type="text/plain"))
        self.assertEqual(rejected.scan_status,"rejected")
        self.assertFalse((Path(self.temp.name)/rejected.storage_key).exists())
        with patch("tickets.attachments.scan_file",return_value="scan_failed"):
            pending=upload_attachment(self.customer,self.ticket.pk,None,SimpleUploadedFile("retry.txt",b"retry",content_type="text/plain"))
        with patch("tickets.attachments.scan_file",return_value="approved"):
            retry_attachment(self.customer,pending.pk)
        pending.refresh_from_db();self.assertEqual(pending.scan_status,"approved")
        with patch("tickets.attachments.write_private_file",side_effect=OSError("disk full")):
            failed=upload_attachment(self.customer,self.ticket.pk,None,SimpleUploadedFile("fail.txt",b"data",content_type="text/plain"))
        self.assertEqual(failed.scan_status,"storage_failed")
        self.assertEqual(len(list(Path(self.temp.name).glob("*"))),1)

    def test_count_limit_and_cross_account_download(self):
        from .attachments import upload_attachment
        from accounts.models import User
        with patch("tickets.attachments.scan_file",return_value="approved"):
            for i in range(5):item=upload_attachment(self.customer,self.ticket.pk,None,SimpleUploadedFile(f"{i}.txt",b"data",content_type="text/plain"))
            with self.assertRaises(ValidationError):upload_attachment(self.customer,self.ticket.pk,None,SimpleUploadedFile("six.txt",b"data",content_type="text/plain"))
        outsider=User.objects.create_user("other",first_name="Other",company=self.company,must_change_password=False)
        self.client.force_login(outsider)
        self.assertEqual(self.client.get(f"/attachments/{item.pk}/download/").status_code,404)
        self.assertEqual(self.client.get(f"/attachments/{item.pk}/preview/").status_code,404)
        self.assertEqual(self.client.post(f"/attachments/{item.pk}/retry/").status_code,404)
        self.assertEqual(self.client.get("/attachments/999999/download/").status_code,404)


    def test_database_failure_removes_written_bytes_and_orphan_cleanup(self):
        import os,time
        from django.core.management import call_command
        from django.db.models.query import QuerySet
        from .attachments import upload_attachment
        with patch("tickets.attachments.scan_file",return_value="approved"), patch.object(QuerySet,"update",side_effect=RuntimeError("database failed")):
            with self.assertRaises(RuntimeError):upload_attachment(self.customer,self.ticket.pk,None,SimpleUploadedFile("error.txt",b"data",content_type="text/plain"))
        self.assertEqual(list(Path(self.temp.name).iterdir()),[])
        orphan=Path(self.temp.name)/("a"*32);orphan.write_bytes(b"abandoned")
        os.utime(orphan,(time.time()-90000,time.time()-90000))
        call_command("cleanup_attachments",stdout=io.StringIO())
        self.assertFalse(orphan.exists())

    def test_scanner_timeout_and_error_fail_closed(self):
        import subprocess
        from .attachments import scan_file
        with override_settings(CLAMAV_DATABASE=""):
            with patch("tickets.attachments.subprocess.run",side_effect=subprocess.TimeoutExpired("clamscan",60)):
                self.assertEqual(scan_file(Path(self.temp.name)/"file"),"scan_failed")
            with patch("tickets.attachments.subprocess.run",return_value=subprocess.CompletedProcess([],2)):
                self.assertEqual(scan_file(Path(self.temp.name)/"file"),"scan_failed")
