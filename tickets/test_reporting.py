import csv,io
from datetime import timedelta
from django.contrib.auth.models import Permission
from django.test import TestCase
from django.utils import timezone
from accounts.models import Company,User
from .test_workflow import WorkflowFixture
from .models import Ticket,Message,Attachment
from . import workflow

class QueueReportingTests(WorkflowFixture,TestCase):
    def setUp(self):self.make_fixture();self.client.force_login(self.staff_a)
    def ids(self,url):return [item.pk for item in self.client.get(url).context["page_obj"]]
    def permit(self):self.staff_a.user_permissions.add(Permission.objects.get(codename="export_reports"))
    def csv_rows(self,dataset,query=""):
        response=self.client.get(f"/reports/{dataset}.csv?{query}")
        self.assertEqual(response.status_code,200)
        content=b"".join(response.streaming_content).decode("utf-8-sig")
        return list(csv.DictReader(io.StringIO(content)))

    def test_named_queues_filter_ownership_waiting_and_completion(self):
        self.assertEqual(self.ids("/?queue=needs_response"),[self.ticket.pk])
        self.assertEqual(self.ids("/?queue=unassigned"),[self.ticket.pk])
        self.assertEqual(self.ids("/?queue=mine"),[])
        ticket=workflow.claim_ticket(self.staff_a,self.ticket.pk)
        self.assertEqual(self.ids("/?queue=mine"),[ticket.pk])
        self.assertEqual(self.ids("/?queue=unassigned"),[])
        ticket=workflow.transition_ticket(self.staff_a,ticket.pk,ticket.version,"pending_customer","Need more detail")
        self.assertEqual(self.ids("/?queue=waiting"),[ticket.pk])
        self.assertEqual(self.ids("/?queue=needs_response"),[])
        workflow.add_message(self.customer,ticket.pk,"Details","public")
        ticket.refresh_from_db()
        workflow.transition_ticket(self.staff_a,ticket.pk,ticket.version,"solution_given","Fixed")
        self.assertEqual(self.ids("/?queue=active"),[ticket.pk])
        self.assertEqual(self.ids("/?queue=solution_given"),[ticket.pk])
        self.assertEqual(self.ids("/?queue=completed"),[])
        ticket.refresh_from_db()
        workflow.transition_ticket(self.customer,ticket.pk,ticket.version,"closed","")
        self.assertEqual(self.ids("/?queue=completed"),[ticket.pk])
        self.assertEqual(self.ids("/?q=Broken"),[ticket.pk])

    def test_needs_response_oldest_first_preserves_wait_through_notes_and_handover(self):
        old=timezone.now()-timedelta(hours=48)
        Ticket.objects.filter(pk=self.ticket.pk).update(unanswered_since=old)
        newer=workflow.create_ticket(self.customer,self.customer,"Newer",self.component,"Scenario","","",None,"normal")
        claimed=workflow.claim_ticket(self.staff_a,self.ticket.pk)
        workflow.add_message(self.customer,claimed.pk,"More information","public")
        workflow.add_message(self.staff_b,claimed.pk,"Private note","internal")
        claimed.refresh_from_db()
        workflow.reassign_ticket(self.staff_a,claimed.pk,claimed.version,self.staff_b,"Follow up")
        self.assertEqual(self.ids("/?queue=needs_response"),[self.ticket.pk,newer.pk])
        self.ticket.refresh_from_db();self.assertEqual(self.ticket.unanswered_since,old)
        self.assertContains(self.client.get("/?queue=needs_response"),"awaiting reply")

    def test_effective_priority_filters_do_not_leak_to_requester(self):
        workflow.set_priority_override(self.staff_a,self.ticket.pk,1,"low","Private")
        self.assertEqual(self.ids("/?priority=low"),[self.ticket.pk])
        self.assertEqual(self.ids("/?priority=high"),[])
        self.assertEqual(self.ids(f"/?company={self.company.pk}&component={self.component.pk}"),[self.ticket.pk])
        self.assertEqual(self.ids("/?company=999999"),[])
        self.client.force_login(self.customer)
        self.assertEqual(self.ids("/?priority=low"),[])
        self.assertEqual(self.ids("/?priority=high"),[self.ticket.pk])
        outsider=User.objects.create_user("peer",first_name="Peer",company=self.company,must_change_password=False)
        self.client.force_login(outsider)
        self.assertEqual(self.ids(f"/?company={self.company.pk}"),[self.ticket.pk])
        self.assertEqual(self.ids("/?priority=low"),[])
        self.assertEqual(self.ids("/?priority=high"),[self.ticket.pk])

    def test_export_permission_and_unknown_dataset(self):
        self.assertEqual(self.client.get("/reports/").status_code,403)
        self.assertEqual(self.client.get("/reports/tickets.csv").status_code,403)
        self.permit()
        self.assertEqual(self.client.get("/reports/").status_code,200)
        self.assertEqual(self.client.get("/reports/secrets.csv").status_code,404)
        self.customer.user_permissions.add(Permission.objects.get(codename="export_reports"))
        self.client.force_login(self.customer)
        self.assertEqual(self.client.get("/reports/tickets.csv").status_code,403)

    def test_export_grain_joins_unicode_formula_safety_and_audit(self):
        from .models import ExportEvent
        self.permit()
        Ticket.objects.filter(pk=self.ticket.pk).update(subject='=HYPERLINK("evil")',scenario='Unicode café, "quoted"\nsecond line',actual_result='\t+formula')
        for n in range(3):workflow.add_message(self.staff_a,self.ticket.pk,f"Message {n}","public")
        for n in range(2):Attachment.objects.create(ticket=self.ticket,uploader=self.staff_a,storage_key=str(n)*32,original_filename=f"file{n}.txt",content_type="text/plain",size=4,scan_status="approved")
        tickets=self.csv_rows("tickets");messages=self.csv_rows("messages");files=self.csv_rows("attachments")
        self.assertEqual((len(tickets),len(messages),len(files)),(1,3,2))
        self.assertTrue(tickets[0]["subject"].startswith("'="))
        self.assertTrue(tickets[0]["actual_result"].startswith("'"))
        self.assertEqual(tickets[0]["scenario"],'Unicode café, "quoted"\nsecond line')
        self.assertEqual({row["ticket_id"] for row in messages+files},{tickets[0]["id"]})
        self.assertEqual(tickets[0]["issue_date"],"")
        self.assertNotIn("storage_key",files[0])
        self.assertEqual(ExportEvent.objects.count(),3)
        self.assertEqual(self.csv_rows("companies")[0]["id"],str(self.company.pk))
        self.assertIn("category_id",tickets[0])
        self.assertEqual(tickets[0]["schema_version"],"5")
        self.assertEqual(len(self.csv_rows("components")),1)

    def test_metrics_filters_and_reopen_history(self):
        self.permit()
        start=timezone.now()-timedelta(hours=3)
        Ticket.objects.filter(pk=self.ticket.pk).update(created_at=start)
        claimed=workflow.claim_ticket(self.staff_a,self.ticket.pk)
        workflow.transition_ticket(self.staff_a,claimed.pk,claimed.version,"solution_given","Solution")
        self.ticket.refresh_from_db()
        workflow.transition_ticket(self.customer,claimed.pk,self.ticket.version,"not_solved","Returned")
        row=self.csv_rows("tickets")[0]
        self.assertGreater(float(row["first_response_seconds"]),10790)
        self.assertEqual(row["latest_resolution_seconds"],"")
        self.assertEqual(row["reopen_count"],"1")
        self.assertTrue(row["created_at"].endswith("+00:00"))
        self.assertEqual(self.csv_rows("messages","company=999999"),[])
        self.assertEqual(self.csv_rows("tickets","company=999999"),[])
        self.assertEqual(len(self.csv_rows("events")),self.ticket.events.count())

    def test_header_sorting_search_and_filter_preservation(self):
        other=workflow.create_ticket(self.customer,self.customer,"A first subject",self.component,"Scenario","","",None,"low")
        self.assertEqual(self.ids("/?sort=subject"),[other.pk,self.ticket.pk])
        self.assertEqual(self.ids("/?sort=-subject"),[self.ticket.pk,other.pk])
        self.assertEqual(self.ids("/?queue=needs_response&sort=-subject"),[self.ticket.pk,other.pk])
        self.assertEqual(set(self.ids("/?q=Requester")),{self.ticket.pk,other.pk})
        page=self.client.get(f"/?component={self.component.pk}&priority=high&sort=subject&page=2")
        header=next(item for item in page.context["table_headers"] if item["key"]=="subject")
        from urllib.parse import parse_qs
        params=parse_qs(header["query"])
        self.assertEqual(params["component"],[str(self.component.pk)])
        self.assertEqual(params["priority"],["high"])
        self.assertEqual(params["sort"],["-subject"])
        self.assertNotIn("page",params)
        self.assertContains(page,'aria-sort="ascending"')
        self.assertEqual(self.client.get("/?sort=requester__password").status_code,200)

    def test_priority_sort_uses_requester_priority_for_customers(self):
        other=workflow.create_ticket(self.customer,self.customer,"Another case",self.component,"Scenario","","",None,"normal")
        workflow.set_priority_override(self.staff_a,self.ticket.pk,1,"low","Private")
        self.assertEqual(self.ids("/?sort=priority"),[other.pk,self.ticket.pk])
        self.client.force_login(self.customer)
        self.assertEqual(self.ids("/?sort=priority"),[self.ticket.pk,other.pk])
        self.assertEqual(self.ids("/?sort=-priority"),[other.pk,self.ticket.pk])

    def test_summary_uses_same_queue_and_filters_as_table_and_wait_matches_detail(self):
        from unittest.mock import patch
        self.ticket = workflow.claim_ticket(self.staff_a, self.ticket.pk)
        other = workflow.create_ticket(self.customer,self.customer,"Other queue",self.component,"Scenario","","",None,"low")
        workflow.claim_ticket(self.staff_b,other.pk)
        mine = self.client.get('/?queue=mine')
        self.assertEqual(mine.context['metrics']['needs_response'], mine.context['page_obj'].paginator.count)
        self.assertEqual(mine.context['metrics']['active'],1)
        filtered = self.client.get('/?q=Other&priority=low')
        self.assertEqual(filtered.context['metrics']['needs_response'],1)
        self.assertEqual(self.client.get('/?q=Nothing matches').context['metrics']['needs_response'],0)
        now = timezone.now()
        Ticket.objects.filter(pk=self.ticket.pk).update(unanswered_since=now-timedelta(hours=1,minutes=12))
        with patch('django.utils.timezone.now',return_value=now):
            self.assertContains(self.client.get('/?queue=mine'),'1h 12m awaiting reply')
            self.assertContains(self.client.get(f'/tickets/{self.ticket.pk}/'),'1h 12m awaiting reply')
        workflow.add_message(self.staff_b,self.ticket.pk,'Checking this now','internal')
        self.assertEqual(self.client.get('/?queue=mine').context['metrics']['needs_response'],1)
        workflow.add_message(self.staff_b,self.ticket.pk,'Here is the answer','public')
        self.assertEqual(self.client.get('/?queue=mine').context['metrics']['needs_response'],0)
        self.assertContains(self.client.get(f'/tickets/{self.ticket.pk}/'),'Up to date')
