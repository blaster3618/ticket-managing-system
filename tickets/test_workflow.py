from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from unittest.mock import patch
from django.contrib.auth.models import Group
from django.core.exceptions import PermissionDenied, ValidationError
from django.db import close_old_connections, connections
from django.test import TestCase, TransactionTestCase
from django.utils import timezone
from accounts.models import Company, User
from .models import Category, Component, Ticket, TicketEvent
from . import workflow

class WorkflowFixture:
    def make_fixture(self):
        self.company = Company.objects.create(name="Workflow company")
        self.customer = User.objects.create_user("requester", first_name="Requester", company=self.company, must_change_password=False)
        self.staff_a = User.objects.create_user("staff.a", first_name="Staff A", company=self.company, must_change_password=False)
        self.staff_b = User.objects.create_user("staff.b", first_name="Staff B", company=self.company, must_change_password=False)
        group, _ = Group.objects.get_or_create(name="Support")
        self.staff_a.groups.add(group)
        self.staff_b.groups.add(group)
        self.category, _ = Category.objects.get_or_create(name="Technical issue")
        self.component, _ = Component.objects.get_or_create(name="General / Not sure", defaults={"is_fallback":True})
        self.ticket = workflow.create_ticket(self.customer, self.customer, "Broken export", self.component, "Export fails", "", "", None, "high")

class OwnershipTests(WorkflowFixture, TestCase):
    def setUp(self):
        self.make_fixture()

    def test_claim_route_requires_post_and_assigns_once(self):
        self.client.force_login(self.staff_a)
        self.assertEqual(self.client.get(f"/tickets/{self.ticket.pk}/claim/").status_code, 405)
        self.assertEqual(self.client.post(f"/tickets/{self.ticket.pk}/claim/").status_code, 302)
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.owner, self.staff_a)
        self.assertEqual(self.ticket.status, "pending_support")
        self.client.force_login(self.staff_b)
        response = self.client.post(f"/tickets/{self.ticket.pk}/claim/")
        self.assertEqual(response.status_code, 409)
        self.assertContains(response, "Staff A", status_code=409)
        self.assertEqual(self.ticket.events.filter(kind="claimed").count(), 1)

    def test_nonowner_can_update_but_stale_edit_is_rejected(self):
        claimed = workflow.claim_ticket(self.staff_a, self.ticket.pk)
        other = Component.objects.create(name="Reporting")
        updated = workflow.update_ticket(self.staff_b, self.ticket.pk, claimed.version, other)
        self.assertEqual(updated.owner, self.staff_a)
        self.assertEqual(updated.component, other)
        count = self.ticket.events.count()
        with self.assertRaises(ValidationError):
            workflow.update_ticket(self.staff_a, self.ticket.pk, claimed.version, self.component)
        self.assertEqual(self.ticket.events.count(), count)
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.component, other)

    def test_handover_requires_owner_active_recipient_and_note(self):
        claimed = workflow.claim_ticket(self.staff_a, self.ticket.pk)
        with self.assertRaises(PermissionDenied):
            workflow.reassign_ticket(self.staff_b, claimed.pk, claimed.version, self.staff_b, "Taking over")
        for note in ["", " "]:
            with self.assertRaises(ValidationError): workflow.reassign_ticket(self.staff_a, claimed.pk, claimed.version, self.staff_b, note)
        self.staff_b.is_active = False
        self.staff_b.save()
        with self.assertRaises(ValidationError): workflow.reassign_ticket(self.staff_a, claimed.pk, claimed.version, self.staff_b, "Investigate logs")
        self.staff_b.is_active = True
        self.staff_b.save()
        transferred = workflow.reassign_ticket(self.staff_a, claimed.pk, claimed.version, self.staff_b, "Logs checked; reproduce on staging")
        self.assertEqual(transferred.owner, self.staff_b)
        self.assertEqual(transferred.status, claimed.status)
        self.assertEqual(transferred.created_at, claimed.created_at)
        self.assertEqual(transferred.unanswered_since, claimed.unanswered_since)
        self.assertEqual(transferred.public_updated_at, claimed.public_updated_at)
        event = transferred.events.get(kind="reassigned")
        self.assertEqual(event.visibility, "internal")
        self.assertEqual(event.before["owner_id"], self.staff_a.pk)
        self.assertEqual(event.after["owner_id"], self.staff_b.pk)

    def test_private_priority_clear_and_requester_isolation(self):
        old_public = self.ticket.public_updated_at
        changed = workflow.set_priority_override(self.staff_a, self.ticket.pk, self.ticket.version, "normal", "PRIVATE-TRIAGE-REASON")
        self.assertEqual(workflow.effective_priority(changed), "normal")
        self.assertEqual(changed.requester_priority, "high")
        self.assertEqual(changed.public_updated_at, old_public)
        self.client.force_login(self.customer)
        response = self.client.get(f"/tickets/{changed.pk}/")
        self.assertContains(response, "High")
        self.assertNotContains(response, "Normal")
        self.assertNotContains(response, "PRIVATE-TRIAGE-REASON")
        self.assertNotContains(response, "staff_priority_override")
        self.assertNotContains(self.client.get("/?q=PRIVATE-TRIAGE-REASON"), "Broken export")
        self.client.force_login(self.staff_a)
        response = self.client.get(f"/tickets/{changed.pk}/")
        self.assertContains(response, "High")
        self.assertContains(response, "Normal")
        self.assertContains(response, "PRIVATE-TRIAGE-REASON")
        cleared = workflow.set_priority_override(self.staff_b, changed.pk, changed.version, None, "Return to requester priority")
        self.assertEqual(workflow.effective_priority(cleared), "high")
        self.assertIsNone(cleared.staff_priority_override)

    def test_priority_sorting_does_not_reorder_customer_list(self):
        second = workflow.create_ticket(self.customer, self.customer, "Second", self.component, "Scenario", "", "", None, "low")
        self.client.force_login(self.customer)
        before = [ticket.pk for ticket in self.client.get("/?sort=priority").context["page_obj"]]
        workflow.set_priority_override(self.staff_a, self.ticket.pk, self.ticket.version, "normal", "Private ranking")
        after = [ticket.pk for ticket in self.client.get("/?sort=priority").context["page_obj"]]
        self.assertEqual(before, after)
        self.client.force_login(self.staff_a)
        staff_order = [ticket.pk for ticket in self.client.get("/?sort=priority").context["page_obj"]]
        self.assertEqual(staff_order, [self.ticket.pk, second.pk])

    def test_requester_cannot_mutate_any_case_workflow(self):
        self.client.force_login(self.customer)
        for action in ["claim", "classify", "priority", "reassign"]:
            response = self.client.post(f"/tickets/{self.ticket.pk}/{action}/", {"expected_version": 1, "priority_or_none":"low", "reason":"forged", "new_owner":self.staff_a.pk, "note":"forged", "category":self.category.pk, "component":self.component.pk})
            self.assertEqual(response.status_code, 403)
        self.ticket.refresh_from_db()
        self.assertIsNone(self.ticket.owner)
        self.assertIsNone(self.ticket.staff_priority_override)
        self.assertEqual(self.ticket.events.count(), 1)

    def test_failed_audit_write_rolls_back_claim(self):
        with patch.object(TicketEvent.objects, "create", side_effect=RuntimeError("simulated database failure")):
            with self.assertRaises(RuntimeError): workflow.claim_ticket(self.staff_a, self.ticket.pk)
        self.ticket.refresh_from_db()
        self.assertIsNone(self.ticket.owner)
        self.assertEqual(self.ticket.status, "pending_support")
        self.assertEqual(self.ticket.version, 1)

    def test_deactivate_owner_releases_active_but_preserves_completed(self):
        from accounts.workflow import set_user_active
        admin = User.objects.create_superuser("admin", password="Admin-test-Secret482!", must_change_password=False)
        claimed = workflow.claim_ticket(self.staff_a, self.ticket.pk)
        Ticket.objects.filter(pk=claimed.pk).update(status="pending_support")
        completed = workflow.create_ticket(self.customer, self.customer, "Completed", self.component, "Scenario", "", "", None, "normal")
        Ticket.objects.filter(pk=completed.pk).update(status="closed", owner=self.staff_a)
        set_user_active(admin, self.staff_a.pk, False)
        self.ticket.refresh_from_db(); completed.refresh_from_db(); self.staff_a.refresh_from_db()
        self.assertFalse(self.staff_a.is_active)
        self.assertIsNone(self.ticket.owner)
        self.assertEqual(self.ticket.status, "pending_support")
        self.assertEqual(self.ticket.unanswered_since, claimed.unanswered_since)
        self.assertEqual(completed.owner, self.staff_a)
        event = self.ticket.events.get(kind="owner_deactivated")
        self.assertEqual(event.before["owner_id"], self.staff_a.pk)
        with self.assertRaises(PermissionDenied): workflow.claim_ticket(self.staff_a, self.ticket.pk)

    def test_stale_form_preserves_note_without_retry(self):
        claimed = workflow.claim_ticket(self.staff_a, self.ticket.pk)
        workflow.set_priority_override(self.staff_b, claimed.pk, claimed.version, "normal", "Review")
        self.client.force_login(self.staff_a)
        response = self.client.post(f"/tickets/{claimed.pk}/reassign/", {"expected_version": claimed.version, "new_owner":self.staff_b.pk, "note":"Keep my unsent handover"})
        self.assertEqual(response.status_code, 409)
        self.assertContains(response, "Keep my unsent handover", status_code=409)
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.owner, self.staff_a)

    def test_history_explains_handover_with_names_and_keeps_snapshots(self):
        claimed = workflow.claim_ticket(self.staff_a, self.ticket.pk)
        workflow.reassign_ticket(self.staff_a, claimed.pk, claimed.version, self.staff_b, "Follow up tomorrow")
        self.staff_b.first_name = "Renamed"
        self.staff_b.save()
        self.client.force_login(self.staff_a)
        response = self.client.get(f"/tickets/{claimed.pk}/")
        self.assertContains(response, "Handed over from Staff A to Staff B")
        self.assertNotContains(response, "owner_id")
        self.assertNotContains(response, "staff_priority_override")

    def test_public_classification_history_retains_original_labels(self):
        component, _ = Component.objects.get_or_create(name="Billing/payment")
        workflow.update_ticket(self.staff_a, self.ticket.pk, self.ticket.version, component)
        component.name = "Invoices"
        component.save()
        self.client.force_login(self.customer)
        response = self.client.get(f"/tickets/{self.ticket.pk}/")
        self.assertContains(response, "Functional Module: General / Not sure → Billing/payment.")
        self.assertNotContains(response, "category_id")

    def test_admin_deactivation_uses_audited_release(self):
        from django.contrib import admin
        from django.test import RequestFactory
        from accounts.admin import PortalUserAdmin
        administrator = User.objects.create_superuser("admin", password="Admin-test-Secret482!", must_change_password=False)
        workflow.claim_ticket(self.staff_a, self.ticket.pk)
        request = RequestFactory().post("/admin/accounts/user/")
        request.user = administrator
        self.staff_a.is_active = False
        PortalUserAdmin(User, admin.site).save_model(request, self.staff_a, None, True)
        self.ticket.refresh_from_db()
        self.assertIsNone(self.ticket.owner)
        self.assertEqual(self.ticket.status, "pending_support")
        self.assertEqual(self.ticket.events.filter(kind="owner_deactivated", actor=administrator).count(), 1)

    def test_priority_invalid_and_completed_claim_are_rejected(self):
        for priority,reason in [("invalid","Reason"),("normal"," ")]:
            with self.assertRaises(ValidationError): workflow.set_priority_override(self.staff_a, self.ticket.pk, 1, priority, reason)
        Ticket.objects.filter(pk=self.ticket.pk).update(status="closed")
        with self.assertRaises(ValidationError): workflow.claim_ticket(self.staff_a, self.ticket.pk)
        self.assertEqual(self.ticket.events.count(), 1)

class ConcurrentOwnershipTests(WorkflowFixture, TransactionTestCase):
    def setUp(self):
        self.make_fixture()

    def race(self, operation):
        barrier = Barrier(2)
        def run(user_id):
            close_old_connections()
            try:
                actor = User.objects.get(pk=user_id)
                barrier.wait(timeout=10)
                try:
                    operation(actor)
                    return "saved"
                except ValidationError:
                    return "conflict"
            finally:
                connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:
            return list(pool.map(run, [self.staff_a.pk, self.staff_b.pk]))

    def test_only_one_simultaneous_claim_succeeds(self):
        results = self.race(lambda actor: workflow.claim_ticket(actor, self.ticket.pk))
        self.assertCountEqual(results, ["saved", "conflict"])
        self.ticket.refresh_from_db()
        self.assertIn(self.ticket.owner_id, [self.staff_a.pk, self.staff_b.pk])
        self.assertEqual(self.ticket.events.filter(kind="claimed").count(), 1)

    def test_simultaneous_replies_claim_once_and_save_both_messages(self):
        results = self.race(lambda actor: workflow.add_message(actor, self.ticket.pk, "Please send logs", "public"))
        self.assertCountEqual(results, ["saved", "saved"])
        self.ticket.refresh_from_db()
        self.assertIn(self.ticket.owner_id, [self.staff_a.pk, self.staff_b.pk])
        self.assertEqual(self.ticket.events.filter(kind="claimed").count(), 1)
        self.assertEqual(self.ticket.messages.count(), 2)

    def test_only_one_simultaneous_versioned_edit_succeeds(self):
        results = self.race(lambda actor: workflow.set_priority_override(actor, self.ticket.pk, 1, "normal", "Concurrent triage"))
        self.assertCountEqual(results, ["saved", "conflict"])
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.version, 2)
        self.assertEqual(self.ticket.events.filter(kind="priority_override").count(), 1)

    def test_concurrent_staff_submissions_for_customer_do_not_deadlock(self):
        barrier = Barrier(2)
        def create(actor_id, requester_id):
            close_old_connections()
            try:
                actor = User.objects.get(pk=actor_id)
                requester = User.objects.get(pk=requester_id)
                for index in range(6):
                    barrier.wait(timeout=10)
                    workflow.create_ticket(actor, requester, f"Concurrent submission {index}", self.component, "Scenario", "", "", None, "normal")
            finally:
                connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:
            a = pool.submit(create, self.staff_a.pk, self.customer.pk)
            b = pool.submit(create, self.staff_b.pk, self.customer.pk)
            failures = []
            for future in [a, b]:
                try:
                    future.result(timeout=30)
                except Exception as error:
                    failures.append(f"{type(error).__name__}: {error}")
            self.assertFalse(failures, "\n".join(failures))
        self.assertEqual(Ticket.objects.filter(subject__startswith="Concurrent submission").count(), 12)

class ConversationLayoutTests(WorkflowFixture, TestCase):
    def test_only_latest_visible_message_has_upload_and_case_files_follow_conversation(self):
        self.make_fixture()
        workflow.add_message(self.customer, self.ticket.pk, "First reply", "public")
        workflow.add_message(self.staff_a, self.ticket.pk, "Latest public reply", "public")
        workflow.add_message(self.staff_a, self.ticket.pk, "Private note", "internal")
        for user in (self.customer, self.staff_a):
            self.client.force_login(user)
            response = self.client.get(f"/tickets/{self.ticket.pk}/")
            self.assertContains(response, "Add files to this message", count=1)
            html = response.content.decode()
            self.assertNotIn('case-attachments', html.split('<aside class="metadata">')[1])
            self.assertIn('case-attachments', html.split('<aside class="metadata">')[0])
        self.ticket.archived_at = timezone.now()
        self.ticket.save()
        self.assertNotContains(self.client.get(f"/tickets/{self.ticket.pk}/"), "Add files to this message")
