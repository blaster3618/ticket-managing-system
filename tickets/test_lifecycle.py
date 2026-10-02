from concurrent.futures import ThreadPoolExecutor
from threading import Barrier, Event
from django.core.exceptions import ValidationError, PermissionDenied
from django.db import close_old_connections, connections, transaction
from django.test import TestCase, TransactionTestCase
from accounts.models import User
from .models import Ticket, Message
from .test_workflow import WorkflowFixture
from . import workflow

class LifecycleTests(WorkflowFixture, TestCase):
    def setUp(self): self.make_fixture()

    def transition(self, target, reason="Explanation", actor=None):
        self.ticket.refresh_from_db()
        return workflow.transition_ticket(actor or self.staff_a, self.ticket.pk, self.ticket.version, target, reason)

    def test_reply_route_saves_public_and_rejects_internal_requester(self):
        self.client.force_login(self.customer)
        url=f"/tickets/{self.ticket.pk}/messages/"
        self.assertEqual(self.client.post(url, {"body":"Customer reply", "visibility":"public"}).status_code,302)
        self.assertEqual(self.client.post(url, {"body":"Forbidden", "visibility":"internal"}).status_code,403)
        self.assertEqual(Message.objects.get().author,self.customer)

    def test_private_notes_and_public_response_clocks(self):
        oldest=self.ticket.unanswered_since
        workflow.add_message(self.customer,self.ticket.pk,"More details","public")
        workflow.add_message(self.staff_a,self.ticket.pk,"Secret investigation","internal")
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.unanswered_since,oldest)
        self.assertIsNone(self.ticket.first_response_at)
        self.client.force_login(self.customer)
        self.assertNotContains(self.client.get(f"/tickets/{self.ticket.pk}/"),"Secret investigation")
        workflow.add_message(self.staff_a,self.ticket.pk,"<script>alert(1)</script>","public")
        self.ticket.refresh_from_db()
        self.assertIsNone(self.ticket.unanswered_since)
        first=self.ticket.first_response_at
        self.assertIsNotNone(first)
        response=self.client.get(f"/tickets/{self.ticket.pk}/")
        self.assertContains(response,"&lt;script&gt;")
        self.assertNotContains(response,"<script>alert")
        workflow.add_message(self.customer,self.ticket.pk,"Still broken","public")
        self.ticket.refresh_from_db(); unanswered=self.ticket.unanswered_since
        workflow.add_message(self.customer,self.ticket.pk,"Another detail","public")
        self.ticket.refresh_from_db()
        self.assertEqual(self.ticket.unanswered_since,unanswered)
        self.assertEqual(self.ticket.first_response_at,first)
        for body,visibility in [(" ","public"),("x"*10001,"public"),("Hello","invalid")]:
            with self.assertRaises(ValidationError):workflow.add_message(self.customer,self.ticket.pk,body,visibility)

    def test_waiting_solution_feedback_and_final_confirmation(self):
        workflow.claim_ticket(self.staff_a,self.ticket.pk)
        self.transition("pending_customer","Please provide a screenshot")
        workflow.add_message(self.customer,self.ticket.pk,"Details supplied","public")
        self.ticket.refresh_from_db(); self.assertEqual(self.ticket.status,"pending_support")
        with self.assertRaises(ValidationError): self.transition("solution_given"," ")
        self.transition("solution_given","Configuration corrected")
        workflow.add_message(self.customer,self.ticket.pk,"Still broken","public")
        self.ticket.refresh_from_db(); self.assertEqual(self.ticket.status,"pending_support")
        self.transition("solution_given","New fix")
        self.transition("not_solved","Issue remains",self.customer)
        self.transition("solution_given","Final fix")
        self.transition("closed","",self.customer)
        self.ticket.refresh_from_db(); self.assertIsNotNone(self.ticket.closed_at)
        with self.assertRaises(ValidationError): self.transition("not_solved","Returned",self.customer)
        self.assertEqual(self.ticket.events.filter(kind="reopened").count(),1)

    def test_roles_unassigned_solution_and_inactive_owner(self):
        from accounts.workflow import set_user_active
        with self.assertRaises(ValidationError): self.transition("solution_given")
        with self.assertRaises(PermissionDenied): self.transition("pending_customer",actor=self.customer)
        with self.assertRaises(ValidationError): self.transition("closed")
        workflow.claim_ticket(self.staff_a,self.ticket.pk)
        self.transition("solution_given")
        with self.assertRaises(ValidationError): self.transition("closed","")
        admin=User.objects.create_superuser("admin",password="unused")
        set_user_active(admin,self.staff_a.pk,False)
        self.transition("not_solved","Returned",self.customer)
        self.ticket.refresh_from_db(); self.assertEqual(self.ticket.status,"pending_support"); self.assertIsNone(self.ticket.owner)

    def test_duplicate_link_is_internal_and_never_grants_access(self):
        outsider=User.objects.create_user("outsider",first_name="Outside",company=self.company,must_change_password=False)
        original=workflow.create_ticket(outsider,outsider,"Private original",self.component,"Private contents","","",None,"normal")
        with self.assertRaises(ValidationError):workflow.close_duplicate(self.staff_a,self.ticket.pk,1,self.ticket.pk,"Duplicate")
        workflow.close_duplicate(self.staff_a,self.ticket.pk,1,original.pk,"Already being investigated")
        self.ticket.refresh_from_db();self.assertEqual(self.ticket.status,"closed")
        self.assertEqual(self.ticket.duplicate_of_id,original.pk)
        self.client.force_login(self.customer)
        response=self.client.get(f"/tickets/{self.ticket.pk}/")
        self.assertContains(response,"Already being investigated")
        self.assertNotContains(response,original.reference)
        self.assertNotContains(response,"Private original")
        self.assertEqual(self.client.get(f"/tickets/{original.pk}/").status_code,404)

    def test_new_clears_owner_and_unauthorized_messages_leave_no_changes(self):
        workflow.claim_ticket(self.staff_a,self.ticket.pk)
        with self.assertRaises(ValidationError): self.transition("new","Return to queue")
        self.ticket.refresh_from_db();self.assertEqual(self.ticket.owner,self.staff_a)
        outsider=User.objects.create_user("outsider",first_name="Outside",company=self.company)
        with self.assertRaises(PermissionDenied):workflow.add_message(outsider,self.ticket.pk,"Intrusion","public")
        self.assertFalse(self.ticket.messages.filter(body="Intrusion").exists())

class ConcurrentMessageTests(WorkflowFixture,TransactionTestCase):
    def setUp(self):self.make_fixture()
    def test_parallel_public_replies_both_survive(self):
        barrier=Barrier(2)
        def post(user_id):
            close_old_connections()
            try:
                user=User.objects.get(pk=user_id);barrier.wait(timeout=10)
                workflow.add_message(user,self.ticket.pk,f"Reply {user_id}","public")
            finally:connections.close_all()
        with ThreadPoolExecutor(max_workers=2) as pool:list(pool.map(post,[self.staff_a.pk,self.staff_b.pk]))
        self.assertEqual(self.ticket.messages.count(),2)

    def test_reopen_waits_for_owner_deactivation(self):
        from accounts.workflow import set_user_active
        admin=User.objects.create_superuser("admin",password="unused")
        ticket=workflow.claim_ticket(self.staff_a,self.ticket.pk)
        ticket=workflow.transition_ticket(self.staff_a,ticket.pk,ticket.version,"solution_given","Fixed")
        started=Event()
        def reopen():
            close_old_connections()
            try:
                started.set()
                return workflow.transition_ticket(self.customer,ticket.pk,Ticket.objects.get(pk=ticket.pk).version,"not_solved","Returned").pk
            finally:connections.close_all()
        with ThreadPoolExecutor(max_workers=1) as pool:
            with transaction.atomic():
                set_user_active(admin,self.staff_a.pk,False)
                future=pool.submit(reopen)
                self.assertTrue(started.wait(timeout=5))
                with self.assertRaises(TimeoutError):future.result(timeout=1)
            with self.assertRaises(ValidationError): future.result(timeout=10)
        ticket.refresh_from_db()
        workflow.transition_ticket(self.customer,ticket.pk,ticket.version,"not_solved","Returned")
        ticket.refresh_from_db()
        self.assertEqual(ticket.status,"pending_support")
        self.assertIsNone(ticket.owner_id)
