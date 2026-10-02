from datetime import timedelta
from tempfile import TemporaryDirectory
from unittest.mock import patch
from django.test import TestCase, override_settings
from django.core.exceptions import ValidationError, PermissionDenied
from django.core.files.uploadedfile import SimpleUploadedFile
from django.utils import timezone
from accounts.models import User
from .test_workflow import WorkflowFixture
from .models import Ticket, CasePolicy
from . import workflow
from .attachments import upload_attachment


class StatusFlowTests(WorkflowFixture, TestCase):
    def setUp(self): self.make_fixture()

    def status(self):
        self.ticket.refresh_from_db()
        return self.ticket.status

    def propose(self):
        workflow.claim_ticket(self.staff_a, self.ticket.pk)
        workflow.add_message(self.staff_a, self.ticket.pk, 'Apply this fix', 'public', next_status='solution_given')

    def test_submission_assignment_notes_and_customer_handoff(self):
        self.assertEqual(self.status(), 'pending_support')
        workflow.claim_ticket(self.staff_a, self.ticket.pk)
        workflow.add_message(self.staff_b, self.ticket.pk, 'Investigating', 'internal')
        self.assertEqual(self.status(), 'pending_support')
        workflow.add_message(self.staff_a, self.ticket.pk, 'Please provide details', 'public')
        self.assertEqual(self.status(), 'pending_customer')
        workflow.add_message(self.staff_a, self.ticket.pk, 'Following up', 'public')
        self.assertEqual(self.status(), 'pending_customer')
        workflow.add_message(self.customer, self.ticket.pk, 'Here are the details', 'public')
        self.assertEqual(self.status(), 'pending_support')

    def test_solution_reply_not_solved_confirmation_and_final_closure(self):
        self.propose()
        self.assertEqual(self.status(),'solution_given')
        self.assertIsNone(self.ticket.solution_expires_at)
        workflow.add_message(self.customer,self.ticket.pk,'Another related problem','public')
        self.assertEqual(self.status(),'pending_support')
        workflow.add_message(self.staff_a,self.ticket.pk,'Updated fix','public',next_status='solution_given')
        self.status()
        workflow.transition_ticket(self.customer,self.ticket.pk,self.ticket.version,'not_solved','Still broken')
        self.assertEqual(self.status(),'pending_support')
        workflow.add_message(self.staff_a,self.ticket.pk,'Final fix','public',next_status='solution_given')
        self.status()
        workflow.transition_ticket(self.customer,self.ticket.pk,self.ticket.version,'closed','')
        self.assertEqual(self.status(),'closed')
        with self.assertRaises(ValidationError): workflow.add_message(self.customer,self.ticket.pk,'Late reply','public')
        with self.assertRaises(ValidationError): workflow.transition_ticket(self.customer,self.ticket.pk,self.ticket.version,'not_solved','Late reopen')
        self.assertEqual(self.status(),'closed')

    @patch('tickets.attachments.scan_file',return_value='approved')
    def test_customer_files_return_case_to_support(self, scan):
        workflow.add_message(self.staff_a,self.ticket.pk,'Please attach the log','public')
        with TemporaryDirectory() as folder, override_settings(PRIVATE_ATTACHMENT_ROOT=folder):
            upload_attachment(self.customer,self.ticket.pk,None,SimpleUploadedFile('log.txt',b'New information',content_type='text/plain'))
        self.assertEqual(self.status(),'pending_support')

    def test_timeout_disabled_by_default_and_system_closure_is_final(self):
        self.propose()
        Ticket.objects.filter(pk=self.ticket.pk).update(resolved_at=timezone.now()-timedelta(days=100))
        self.assertEqual(workflow.close_expired_solutions(),0)
        self.assertEqual(self.status(),'solution_given')
        CasePolicy.objects.update_or_create(pk=1,defaults={'solution_timeout_days':2})
        Ticket.objects.filter(pk=self.ticket.pk).update(solution_expires_at=timezone.now()-timedelta(seconds=1))
        self.assertEqual(workflow.close_expired_solutions(),1)
        self.assertEqual(self.status(),'closed_without_response')
        self.assertEqual(workflow.close_expired_solutions(),0)
        self.assertIsNone(self.ticket.events.get(kind='auto_closed').actor_id)

    def test_only_admin_can_configure_timeout(self):
        self.propose()
        self.client.force_login(self.staff_a)
        self.assertEqual(self.client.post('/settings/case-policy/',{'solution_timeout_days':3}).status_code,403)
        self.staff_a.is_superuser=True; self.staff_a.save()
        self.assertEqual(self.client.post('/settings/case-policy/',{'solution_timeout_days':3}).status_code,302)
        self.assertEqual(CasePolicy.objects.get(pk=1).solution_timeout_days,3)
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.solution_expires_at,self.ticket.resolved_at+timedelta(days=3))
        self.client.post('/settings/case-policy/',{'solution_timeout_days':''})
        self.assertIsNone(CasePolicy.objects.get(pk=1).solution_timeout_days)
        self.ticket.refresh_from_db()
        self.assertIsNone(self.ticket.solution_expires_at)

    def test_finished_case_rejects_direct_edits_but_can_be_archived(self):
        self.propose()
        self.status()
        workflow.transition_ticket(self.customer, self.ticket.pk, self.ticket.version, 'closed', '')
        self.status()
        version = self.ticket.version
        with self.assertRaises(ValidationError):
            workflow.update_ticket(self.staff_a, self.ticket.pk, version, self.component, self.category)
        with self.assertRaises(ValidationError):
            workflow.set_priority_override(self.staff_a, self.ticket.pk, version, 'high', 'Direct edit')
        with self.assertRaises(ValidationError):
            workflow.update_case_details(self.customer, self.ticket.pk, expected_version=version,
                requester_name='Changed', company_name=self.company.name, issue_date='',
                email='', phone='', position='', department='')
        outsider = User.objects.create_user('outsider', first_name='Other', company=self.company, must_change_password=False)
        with self.assertRaises(PermissionDenied):
            workflow.add_message(outsider, self.ticket.pk, 'Probe', 'public')
        self.status()
        self.assertEqual(self.ticket.version, version)
        archived = workflow.archive_ticket(self.staff_a, self.ticket.pk, version)
        self.assertIsNotNone(archived.archived_at)
        restored = workflow.archive_ticket(self.staff_a, self.ticket.pk, archived.version, restore=True)
        self.assertEqual(restored.status, 'closed')
