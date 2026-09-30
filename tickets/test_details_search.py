from django.test import TestCase
from django.core.exceptions import ValidationError
from accounts.models import User
from .test_workflow import WorkflowFixture
from .queries import filtered_tickets
from .workflow import add_message, update_case_details, archive_ticket


class DetailsSearchTests(WorkflowFixture, TestCase):
    def setUp(self): self.make_fixture()

    def test_content_search_is_distinct_and_respects_internal_visibility(self):
        self.ticket.scenario = "Reproduce the exchange mismatch"
        self.ticket.expected_result = "A balanced ledger"
        self.ticket.actual_result = "Double posting detected"
        self.ticket.save()
        add_message(self.staff_a,self.ticket.pk,"Invoice AX771 failed","public")
        add_message(self.customer,self.ticket.pk,"AX771 still fails","public")
        add_message(self.staff_a,self.ticket.pk,"Private investigation code SECRET884","internal")
        for phrase in ["exchange mismatch","balanced ledger","Double posting","AX771"]:
            self.assertEqual(list(filtered_tickets(self.customer,{"q":phrase})),[self.ticket])
        self.assertFalse(filtered_tickets(self.customer,{"q":"SECRET884"}).exists())
        self.assertEqual(list(filtered_tickets(self.staff_a,{"q":"SECRET884"})),[self.ticket])
        outsider=User.objects.create_user("outsider-search",company=self.company)
        self.assertFalse(filtered_tickets(outsider,{"q":"AX771"}).exists())

    def test_details_are_case_specific_validated_versioned_and_audited(self):
        self.client.force_login(self.customer)
        original_name=self.customer.get_full_name()
        created=self.ticket.created_at
        data={"expected_version":self.ticket.version,"requester_name":"Onsite requester","company_name":"Kuching branch","email":"onsite@example.test","phone":"+60 82 123456","position":"Coordinator","department":"Finance","issue_date":"2026-09-21", "created_at":"2000-01-01"}
        response=self.client.post(f"/tickets/{self.ticket.pk}/details/",data)
        self.assertEqual(response.status_code,302)
        self.ticket.refresh_from_db();self.customer.refresh_from_db()
        self.assertEqual(self.ticket.contact_email,"onsite@example.test")
        self.assertEqual(self.ticket.requester_name_at_submission,"Onsite requester")
        self.assertEqual(self.customer.get_full_name(),original_name)
        self.assertEqual(self.ticket.created_at,created)
        self.assertEqual(self.ticket.events.filter(kind="details_updated").count(),1)
        response=self.client.post(f"/tickets/{self.ticket.pk}/details/",data)
        self.assertEqual(response.status_code,409)
        self.assertContains(response,'data-case-action="details" open',status_code=409)
        self.assertContains(response,'value="onsite@example.test"',status_code=409)
        with self.assertRaises(ValidationError):update_case_details(self.customer,self.ticket.pk,**{**data,"expected_version":self.ticket.version,"email":"invalid"})
        self.client.force_login(self.staff_a)
        self.assertEqual(self.client.post(f"/tickets/{self.ticket.pk}/details/",{**data,"expected_version":self.ticket.version}).status_code,302)
        self.ticket.refresh_from_db();archive_ticket(self.staff_a,self.ticket.pk,self.ticket.version)
        self.assertEqual(self.client.post(f"/tickets/{self.ticket.pk}/details/",{**data,"expected_version":self.ticket.version+1}).status_code,409)
        outsider=User.objects.create_user("outsider-details",company=self.company,must_change_password=False)
        self.client.force_login(outsider)
        self.assertEqual(self.client.post(f"/tickets/{self.ticket.pk}/details/",data).status_code,404)
