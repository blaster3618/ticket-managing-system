from django.test import TestCase
from accounts.models import User
from .test_workflow import WorkflowFixture
from .models import Component, Ticket

class PortalChangesTests(WorkflowFixture, TestCase):
    def setUp(self): self.make_fixture()

    def test_independent_classification_form_and_three_roles(self):
        self.client.force_login(self.customer)
        response=self.client.get("/tickets/new/")
        self.assertContains(response,'name="category"')
        self.assertContains(response,'name="component"')
        self.assertEqual(self.customer.role,"customer")
        self.assertEqual(self.staff_a.role,"staff")
        admin=User.objects.create_superuser("admin",password="unused")
        self.assertEqual(admin.role,"admin")
        self.assertContains(self.client.get("/"),'id="sidebar-toggle"')

    def test_remove_component_preserves_cases_and_denies_customers(self):
        component=Component.objects.create(name="Payments")
        self.ticket.component=component;self.ticket.save()
        url=f"/settings/components/{component.pk}/remove/"
        self.client.force_login(self.customer)
        self.assertEqual(self.client.post(url).status_code,403)
        self.client.force_login(self.staff_a)
        self.assertEqual(self.client.get(url).status_code,405)
        self.assertEqual(self.client.post(url).status_code,302)
        self.assertFalse(Component.objects.filter(pk=component.pk).exists())
        self.ticket.refresh_from_db();self.assertIsNone(self.ticket.component_id)
        self.assertEqual(self.ticket.component_label,"Payments")
        from .models import ConfigurationEvent
        self.assertTrue(ConfigurationEvent.objects.filter(after={"deleted":True}).exists())
        fallback=Component.objects.get(is_fallback=True)
        self.assertEqual(self.client.post(f"/settings/components/{fallback.pk}/remove/").status_code,302)
        self.assertFalse(Component.objects.filter(pk=fallback.pk).exists())

    def test_admin_role_selector_creates_exact_three_roles(self):
        from django.contrib import admin
        from django.test import RequestFactory
        from accounts.admin import PortalUserAdmin
        from accounts.permissions import is_support
        administrator=User.objects.create_superuser("admin",password="unused",must_change_password=False)
        request=RequestFactory().get("/admin/accounts/user/add/");request.user=administrator
        form_class=PortalUserAdmin(User,admin.site).get_form(request)
        for role in ["customer","staff","admin"]:
            form=form_class(data={"username":f"new-{role}","role":role,"usable_password":"true","password1":"Long-Unique-Password#82948","password2":"Long-Unique-Password#82948","first_name":"New","company":self.company.pk})
            self.assertTrue(form.is_valid(),form.errors)
            user=form.save()
            self.assertEqual(user.role,role)
            self.assertEqual(user.is_superuser,role=="admin")
            self.assertEqual(is_support(user),role!="customer")

        self.client.force_login(administrator)
        response=self.client.get(f"/admin/accounts/user/{self.staff_a.pk}/change/")
        self.assertEqual(response.status_code,200)
        self.assertContains(response,'name="role"')
        self.assertNotContains(response,'name="requester_type"')
        self.assertNotContains(response,'name="is_superuser"')
        from accounts.forms import PortalUserChangeForm
        from django.forms import modelform_factory
        change_form=modelform_factory(PortalUserChangeForm._meta.model,form=PortalUserChangeForm,fields=["username","role"])
        for role in ["admin","customer","staff"]:
            form=change_form(data={"username":self.staff_a.username,"role":role},instance=self.staff_a)
            self.assertTrue(form.is_valid(),form.errors)
            self.staff_a=form.save()
            self.assertEqual(self.staff_a.role,role)

    def test_case_composer_and_workspace_navigation_respect_role(self):
        from .workflow import add_message
        add_message(self.staff_a,self.ticket.pk,"Confidential investigation","internal")
        self.client.force_login(self.staff_a)
        page=self.client.get(f"/tickets/{self.ticket.pk}/")
        self.assertContains(page,'class="case ')
        self.assertContains(page,'id="internal-composer"')
        self.assertContains(page,'aria-label="Collapse sidebar"')
        self.assertContains(page,"Confidential investigation")
        self.assertEqual([label for _,label in page.context["navigation_queues"]],
                         ["All cases","My cases","Unassigned","Pending Support","Pending Customer","Solution Given","Closed","Archived"])
        self.client.force_login(self.customer)
        page=self.client.get(f"/tickets/{self.ticket.pk}/")
        self.assertContains(page,'id="public-composer"')
        self.assertNotContains(page,'id="internal-composer"')
        self.assertNotContains(page,"Confidential investigation")

    def test_settings_are_on_role_scoped_page_not_sidebar(self):
        for user in [self.staff_a,self.customer]:
            self.client.force_login(user)
            home=self.client.get("/")
            self.assertContains(home,'class="settings-link"')
            self.assertNotContains(home,'>Functional Modules</a>')
            self.assertNotContains(home,'>Change password</a>')
            page=self.client.get("/settings/")
            self.assertEqual(page.status_code,200)
            self.assertContains(page,"Change password")
            if user==self.staff_a:self.assertContains(page,"Functional Modules")
            else:self.assertNotContains(page,"Functional Modules")
            self.assertNotContains(page,'<h2>Administration</h2>')

    def test_breadcrumbs_follow_page_and_case_headings_are_semantic(self):
        self.client.force_login(self.staff_a)
        for url,label in [("/?queue=mine","My cases"),("/settings/","Settings"),("/settings/components/","Functional Modules"),("/tickets/new/","New ticket"),("/accounts/password-change/","Change password"),(f"/tickets/{self.ticket.pk}/",self.ticket.reference)]:
            with self.subTest(url=url):
                page=self.client.get(url)
                self.assertContains(page,f'<span aria-current="page">{label}</span>')
        page=self.client.get(f"/tickets/{self.ticket.pk}/")
        self.assertContains(page,'<h2>Conversation</h2>')
        self.assertNotContains(page,'>⚙</span>')
        self.assertNotContains(page,'>✉</span>')

    def test_more_filters_are_role_scoped_and_clear_keeps_queue_sort(self):
        from urllib.parse import parse_qs
        self.client.force_login(self.staff_a)
        page=self.client.get(f"/?queue=mine&sort=subject&company={self.company.pk}&status=new&q=test")
        self.assertContains(page,'id="filter-company"')
        self.assertContains(page,'id="filter-owner"')
        self.assertEqual(page.context["advanced_count"],2)
        self.assertEqual(parse_qs(page.context["clear_query"]),{"queue":["mine"],"sort":["subject"]})
        self.client.force_login(self.customer)
        page=self.client.get("/")
        self.assertContains(page,'id="filter-status"')
        self.assertNotContains(page,'id="filter-company"')
        self.assertNotContains(page,'id="filter-owner"')

    def test_sap_modules_are_seeded_editable_and_sort_indicator_is_quiet(self):
        self.assertTrue(Component.objects.filter(name="Financials",active=True).exists())
        module=Component.objects.get(name="Inventory")
        self.client.force_login(self.staff_a)
        response=self.client.post(f"/settings/components/{module.pk}/",{"name":"Inventory and Warehouses","sort_order":80,"active":"on"})
        self.assertEqual(response.status_code,302)
        module.refresh_from_db();self.assertEqual(module.name,"Inventory and Warehouses")
        page=self.client.get("/tickets/new/")
        self.assertContains(page,"Functional Module")
        self.assertContains(page,"Inventory and Warehouses")
        page=self.client.get("/?sort=subject")
        self.assertContains(page,'class="sort-indicator"',count=1)
        self.assertNotContains(page,"↕")

    def test_category_and_module_are_independent(self):
        from .models import Category
        from .workflow import update_ticket
        from .queries import filtered_tickets
        from django.core.exceptions import ValidationError
        category = Category.objects.get(name="Billing/payment")
        module = Component.objects.get(name="Inventory")
        self.client.force_login(self.staff_a)
        response = self.client.post(f"/tickets/{self.ticket.pk}/classify/", {
            "expected_version": self.ticket.version, "category": category.pk, "component": module.pk})
        self.assertEqual(response.status_code, 302)
        self.ticket.refresh_from_db()
        self.assertEqual((self.ticket.category_id, self.ticket.component_id), (category.pk, module.pk))
        self.assertEqual(list(filtered_tickets(self.staff_a, {"category": str(category.pk), "component": str(module.pk)})), [self.ticket])
        self.assertFalse(filtered_tickets(self.staff_a, {"category": str(self.category.pk)}).exists())
        page = self.client.get("/", {"sort": "category"})
        self.assertContains(page, 'aria-sort="ascending"', count=1)
        self.assertContains(page, 'class="sort-indicator"', count=1)
        event = self.ticket.events.get(kind="classification_changed")
        self.assertIn("Billing/payment", event.summary)
        self.category.active = False
        self.category.save()
        with self.assertRaises(ValidationError):
            update_ticket(self.staff_a, self.ticket.pk, self.ticket.version, module, self.category)

    def test_category_settings_permissions_validation_and_history(self):
        from .models import Category, ConfigurationEvent
        self.client.force_login(self.customer)
        self.assertEqual(self.client.get("/settings/categories/").status_code, 403)
        self.assertEqual(self.client.post("/settings/categories/", {"name":"Forged", "active":"on"}).status_code, 403)
        self.client.force_login(self.staff_a)
        self.assertEqual(self.client.post("/settings/categories/", {"name":"Training", "active":"on"}).status_code, 302)
        category = Category.objects.get(name="Training")
        self.ticket.category = category
        self.ticket.save()
        url = f"/settings/categories/{category.pk}/"
        self.assertEqual(self.client.post(url, {"name":"Training requests", "active":"on"}).status_code, 302)
        duplicate = self.client.post(url, {"name":self.category.name, "active":"on"})
        self.assertEqual(duplicate.status_code, 200)
        self.assertTrue(duplicate.context["form"].errors)
        self.assertEqual(self.client.get(url+"remove/").status_code, 405)
        self.assertEqual(self.client.post(url+"remove/").status_code, 302)
        self.ticket.refresh_from_db()
        self.assertFalse(Category.objects.filter(pk=category.pk).exists())
        self.assertIsNone(self.ticket.category_id)
        self.assertEqual(self.ticket.category_label, "Training requests")
        self.assertEqual(ConfigurationEvent.objects.filter(category=None).count(), 3)
        form = self.client.get("/tickets/new/").context["form"]
        self.assertNotIn(category, form.fields["category"].queryset)
        self.assertEqual(self.client.post(url, {"name":"Training requests", "active":"on"}).status_code, 404)
        self.assertNotContains(self.client.get("/settings/components/"), 'name="sort_order"')
        self.client.force_login(self.customer)
        self.assertEqual(self.client.post(url+"remove/").status_code, 403)

    def test_case_details_and_events_start_collapsed(self):
        self.client.force_login(self.staff_a)
        page = self.client.get(f"/tickets/{self.ticket.pk}/")
        self.assertContains(page, '<details class="metadata-section case-details"><summary>More details</summary>')
        self.assertContains(page, '<details class="case-events"><summary>Case events</summary>')
        self.assertNotContains(self.client.get("/"), "One team. Every request accounted for.")

    def test_dialog_case_pages_allow_only_same_origin_frames(self):
        self.client.force_login(self.staff_a)
        page = self.client.get(f"/tickets/{self.ticket.pk}/")
        self.assertEqual(page["X-Frame-Options"], "SAMEORIGIN")
        self.assertEqual(self.client.get("/tickets/new/")["X-Frame-Options"], "SAMEORIGIN")
        self.assertEqual(self.client.get("/settings/")["X-Frame-Options"], "DENY")
        self.assertContains(self.client.get("/"), "data-case-link")

    def test_configured_choices_sort_alphabetically_ignoring_case(self):
        from .models import Category
        for model in (Category, Component):
            model.objects.create(name="zeta test")
            model.objects.create(name="Alpha test")
            names = list(model.objects.values_list("name", flat=True))
            self.assertEqual(names, sorted(names, key=str.lower))

    def test_role_specific_case_details_have_no_duplicate_labels(self):
        for user in [self.staff_a, self.customer]:
            self.client.force_login(user)
            page = self.client.get(f"/tickets/{self.ticket.pk}/")
            for label in ["Category", "Functional Module", "Priority", "Company"]:
                self.assertContains(page, f"<dt>{label}</dt>", count=1)
            if user == self.customer:
                self.assertContains(page, "Your ticket")
                self.assertContains(page, "Next step")
                self.assertContains(page, "Reply to support")
                self.assertNotContains(page, "Manage case")
                self.assertNotContains(page, "Internal priority")
            else:
                self.assertContains(page, "Propose solution")
                self.assertContains(page, "Request response")

    def test_customer_completion_shortcuts_follow_case_status(self):
        self.client.force_login(self.customer)
        for status in ["pending_support", "solution_given", "closed"]:
            self.ticket.status = status
            self.ticket.save()
            page = self.client.get(f"/tickets/{self.ticket.pk}/")
            self.assertEqual(page.status_code, 200)
            if status == "solution_given": self.assertContains(page, 'data-status-choice="closed"')
            else: self.assertNotContains(page, 'data-status-choice="closed"')
            if status == "solution_given": self.assertContains(page, 'data-status-choice="not_solved"')
            else: self.assertNotContains(page, 'data-status-choice="not_solved"')

    def test_priority_flags_respect_private_override(self):
        self.ticket.staff_priority_override = "urgent"
        self.ticket.save()
        for priority in Ticket.Priority.values:
            self.ticket.requester_priority = priority
            self.ticket.save()
            self.client.force_login(self.customer)
            page = self.client.get(f"/tickets/{self.ticket.pk}/")
            self.assertContains(page, f'data-priority="{priority}"', count=1)
            self.assertContains(self.client.get("/"), f'data-priority="{priority}"', count=1)
            self.assertContains(page, '<dt>Priority</dt>', count=1)
        self.ticket.requester_priority = "low"
        self.ticket.save()
        self.client.force_login(self.staff_a)
        self.assertContains(self.client.get(f"/tickets/{self.ticket.pk}/"), 'data-priority="urgent"', count=1)
        self.assertContains(self.client.get("/"), 'data-priority="urgent"', count=1)

    def test_owner_hidden_from_customer_and_contact_fields_under_more_details(self):
        from .workflow import claim_ticket
        claim_ticket(self.staff_a, self.ticket.pk)
        self.customer.email = "requester@example.test"; self.customer.phone = "0123456789"
        self.customer.position = "Consultant"; self.customer.department = "Operations"; self.customer.save()
        for actor in [self.customer, self.staff_a]:
            self.client.force_login(actor)
            page = self.client.get(f"/tickets/{self.ticket.pk}/")
            panel = page.content.decode().split('<aside class="metadata">')[1]
            more = panel.split('<summary>More details</summary>')[1].split('</details>')[0]
            for value in ['requester@example.test', '0123456789', 'Consultant', 'Operations', '<dt>Requester</dt>']:
                self.assertIn(value, more)
            if actor == self.customer:
                self.assertNotIn('Staff A', panel)
                self.assertNotIn('Assigned to', panel)
                self.assertNotIn('Support contact', panel)
            else:
                self.assertIn('Staff A', panel)

    def test_requester_contact_details_visible_to_customer_and_support(self):
        self.customer.email = "requester@example.test"
        self.customer.phone = "+60123456789"
        self.customer.save(update_fields=["email", "phone"])
        for actor in [self.customer, self.staff_a]:
            self.client.force_login(actor)
            response = self.client.get(f"/tickets/{self.ticket.pk}/")
            self.assertContains(response, 'href="mailto:requester@example.test"')
            self.assertContains(response, 'href="tel:+60123456789"')
            self.assertContains(response, '<summary>More details</summary>')
            response = self.client.get("/tickets/new/")
            self.assertContains(response, 'id="id_requester_priority_helptext"')
            self.assertContains(response, 'Critical operations have stopped')

    def test_case_action_dialogs_preserve_invalid_form_and_customer_scope(self):
        from .workflow import claim_ticket
        claim_ticket(self.staff_a, self.ticket.pk)
        self.ticket.refresh_from_db()
        self.client.force_login(self.staff_a)
        page = self.client.get(f"/tickets/{self.ticket.pk}/")
        import re
        ids = re.findall(r' id="([^"]+)"', page.content.decode())
        self.assertEqual(len(ids), len(set(ids)))
        for action in ["policy", "classification", "priority", "handover", "status", "duplicate"]:
            self.assertContains(page, f'data-case-action="{action}"')
        page = self.client.post(f"/tickets/{self.ticket.pk}/priority/", {"expected_version": self.ticket.version, "priority_or_none": "high", "reason": ""})
        self.assertContains(page, 'data-case-action="priority" open', status_code=409)
        self.assertContains(page, 'value="high" selected', status_code=409)
        self.client.force_login(self.customer)
        page = self.client.get(f"/tickets/{self.ticket.pk}/")
        for action in ["policy", "classification", "priority", "handover", "duplicate"]:
            self.assertNotContains(page, f'data-case-action="{action}"')


class NewTicketContactTests(WorkflowFixture, TestCase):
    def setUp(self):
        self.make_fixture()

    def test_create_contact_details_are_case_specific_and_validate_email(self):
        from datetime import date
        self.customer.email = "account@example.test"
        self.customer.phone = "+60 82 123456"
        self.customer.save()
        original = (self.customer.get_full_name(), self.customer.email, self.customer.phone)
        data = {"requester":self.customer.pk, "requester_name":"Case contact", "company_name":"Case company", "email":"case@example.test", "phone":"+60 12 7778888", "position":"Manager", "department":"Finance", "issue_date":"2026-09-29", "subject":"Contact snapshot", "category":self.category.pk, "component":self.component.pk, "requester_priority":"normal", "scenario":"Issue description", "expected_result":"", "actual_result":"", "created_at":"2000-01-01"}
        for actor in [self.customer, self.staff_a]:
            self.client.force_login(actor)
            page = self.client.get("/tickets/new/")
            self.assertEqual(page.context["form"].initial["email"], self.customer.email)
            if actor == self.staff_a:
                self.assertEqual(page.context["requester_details"][str(self.customer.pk)]["phone"], self.customer.phone)
            count = Ticket.objects.count()
            bad = self.client.post("/tickets/new/", {**data,"email":"invalid"})
            self.assertIn("email", bad.context["form"].errors)
            self.assertEqual(Ticket.objects.count(), count)
            response = self.client.post("/tickets/new/", data)
            self.assertEqual(response.status_code, 302)
            ticket = Ticket.objects.latest("pk")
            self.assertEqual(ticket.requester_id, self.customer.pk)
            self.assertEqual(ticket.requester_name_at_submission, "Case contact")
            self.assertEqual(ticket.company_name_at_submission, "Case company")
            self.assertEqual(ticket.contact_details, {key:data[key] for key in ["email","phone","position","department"]})
            self.assertEqual(ticket.issue_date, date(2026,9,29))
            self.assertNotEqual(ticket.created_at.year, 2000)
        self.customer.refresh_from_db()
        self.assertEqual((self.customer.get_full_name(), self.customer.email, self.customer.phone), original)
