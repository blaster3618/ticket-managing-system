from html import unescape
from urllib.parse import parse_qs

from django.test import Client, TestCase
from django.urls import reverse

from accounts.models import Company, User
from ..models import Ticket


class QueuePresentationTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.company = Company.objects.create(name="Queue company")
        cls.support = User.objects.create_user("queue-support", is_superuser=True, must_change_password=False)
        cls.customer = User.objects.create_user("queue-customer", company=cls.company, must_change_password=False)
        cls.colleague = User.objects.create_user("queue-colleague", company=cls.company, must_change_password=False)
        parent = cls.company.entities.get(is_parent=True)
        cls.tickets = Ticket.objects.bulk_create(
            [
                Ticket(
                    requester=cls.customer,
                    created_by=cls.customer,
                    company=cls.company,
                    entity=parent,
                    requester_name_at_submission="Queue customer",
                    company_name_at_submission=cls.company.name,
                    subject=f"Queue case {index:02d}",
                    scenario="Problem",
                    requester_priority="normal",
                    staff_priority_override="urgent" if index == 31 else None,
                )
                for index in range(1, 32)
            ]
        )

    def setUp(self):
        self.client.force_login(self.support)

    def test_default_pages_show_thirty_then_the_remaining_case(self):
        first = self.client.get(reverse("home"), {"sort": "subject"})
        second = self.client.get(reverse("home"), {"sort": "subject", "page": 2})
        self.assertEqual(first.status_code, 200)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(first.context["per_page"], 30)
        self.assertEqual(
            [ticket.pk for ticket in first.context["page_obj"]], [ticket.pk for ticket in self.tickets[:30]]
        )
        self.assertEqual([ticket.pk for ticket in second.context["page_obj"]], [self.tickets[30].pk])
        self.assertIn("1\u201330 of 31", unescape(first.content.decode("utf-8")))
        self.assertIn("31\u201331 of 31", unescape(second.content.decode("utf-8")))

    def test_invalid_page_sizes_fall_back_to_thirty(self):
        for value in ("", "invalid", "2.5", "0", "-1", "501"):
            with self.subTest(per_page=value):
                response = self.client.get(reverse("home"), {"per_page": value})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.context["per_page"], 30)
                self.assertEqual(len(response.context["page_obj"]), 30)

    def test_footer_remembers_each_accounts_size_across_sessions_and_queues(self):
        self.client.force_login(self.customer)
        url = reverse("home", query={"queue": "active", "q": "Queue case", "sort": "subject", "page": 2, "per_page": 5})
        changed = self.client.post(url, {"per_page": 7, "user_id": self.colleague.pk}, follow=True)
        self.assertEqual(changed.request["REQUEST_METHOD"], "GET")
        self.assertEqual(
            parse_qs(changed.request["QUERY_STRING"]), {"queue": ["active"], "q": ["Queue case"], "sort": ["subject"]}
        )
        self.assertEqual(list(changed.context["page_obj"]), self.tickets[:7])
        self.client.logout()
        device = Client()
        device.force_login(self.customer)
        self.assertEqual(len(device.get(reverse("home")).context["page_obj"]), 7)
        device.force_login(self.colleague)
        self.assertEqual(device.get(reverse("home")).context["per_page"], 30)
        device.post(reverse("home"), {"per_page": 15})
        device.force_login(self.customer)
        self.assertEqual(device.get(reverse("home"), {"queue": "completed"}).context["per_page"], 7)

    def test_links_and_invalid_input_cannot_overwrite_a_saved_size(self):
        url = reverse("support_home")
        self.client.post(url, {"per_page": 12})
        self.assertEqual(self.client.get(url, {"per_page": 20}).context["per_page"], 20)
        for value in ("", "invalid", "2.5", "-1", "0", "501"):
            with self.subTest(value=value):
                self.client.post(url, {"per_page": value})
                self.assertEqual(self.client.get(url, {"per_page": value}).context["per_page"], 12)
        self.assertEqual(self.client.get(reverse("home")).context["per_page"], 12)

    def test_changing_page_size_requires_csrf(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.support)
        url = reverse("home")
        self.assertEqual(client.post(url, {"per_page": 7}).status_code, 403)
        page = client.get(url)
        self.assertContains(page, '<form method="post" class="page-size-form">')
        response = client.post(url, {"per_page": 7, "csrfmiddlewaretoken": page.context["csrf_token"]}, follow=True)
        self.assertEqual(response.context["per_page"], 7)

    def test_custom_page_sizes_preserve_filter_sort_and_export_state(self):
        for value, count in ((1, 1), (7, 7), (100, 31), (500, 31)):
            with self.subTest(per_page=value):
                response = self.client.get(reverse("home"), {"per_page": value})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.context["per_page"], value)
                self.assertEqual(len(response.context["page_obj"]), count)
        params = {
            "q": "Queue case",
            "queue": "active",
            "sort": "subject",
            "company": str(self.company.pk),
            "per_page": "7",
        }
        response = self.client.get(reverse("home"), {**params, "page": "2"})
        self.assertEqual(
            [ticket.pk for ticket in response.context["page_obj"]], [ticket.pk for ticket in self.tickets[7:14]]
        )
        self.assertEqual(
            parse_qs(response.context["pagination_query"]), {key: [value] for key, value in params.items()}
        )
        for header in response.context["table_headers"]:
            sort_params = parse_qs(header["query"])
            self.assertNotIn("page", sort_params)
            for key in ("q", "queue", "company", "per_page"):
                self.assertEqual(sort_params[key], [params[key]])
        self.assertContains(response, 'name="q" value="Queue case"')
        self.assertContains(response, '<input type="hidden" name="sort" value="subject">', html=True)
        export_url = reverse("report_download", args=["tickets"])
        self.assertContains(
            response,
            f'<a href="{export_url}?{response.context["pagination_query"]}">Export filtered cases</a>',
            html=True,
        )

    def test_labels_render_cleanly_and_urgent_alert_is_support_only(self):
        for user in (self.support, self.customer, self.colleague):
            with self.subTest(user=user.username):
                self.client.force_login(user)
                response = self.client.get(reverse("home"))
                self.assertEqual(response.status_code, 200)
                html = unescape(response.content.decode("utf-8"))
                self.assertIn("Search cases, contacts or messages\u2026", html)
                self.assertIn("(1\u2013500)", html)
                for corrupt in ("\u00c2", "\u00e2\u20ac", "\ufffd"):
                    self.assertNotIn(corrupt, html)
                if user == self.support:
                    self.assertIn("Urgent \u00b7 Action required", html)
                    self.assertContains(response, 'class="urgent-case"', count=1)
                else:
                    self.assertNotContains(response, 'class="urgent-alert"')
                    self.assertNotContains(response, 'class="urgent-case"')
                if user == self.colleague:
                    self.assertIn(
                        "Organisation case \u2014 details are available only to its requester and support staff", html
                    )
