from django.test import TestCase
from accounts.models import User
from .test_workflow import WorkflowFixture
from .models import Component, Ticket

class PortalChangesTests(WorkflowFixture, TestCase):
    def setUp(self): self.make_fixture()

    def test_single_component_form_and_three_roles(self):
        self.client.force_login(self.customer)
        response=self.client.get("/tickets/new/")
        self.assertNotContains(response,'name="category"')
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
        component.refresh_from_db();self.assertFalse(component.active)
        self.ticket.refresh_from_db();self.assertEqual(self.ticket.component_id,component.pk)
        self.assertTrue(component.configurationevent_set.exists())
        fallback=Component.objects.get(is_fallback=True)
        self.assertEqual(self.client.post(f"/settings/components/{fallback.pk}/remove/").status_code,409)
        fallback.refresh_from_db();self.assertTrue(fallback.active)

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
        self.assertContains(page,'class="case"')
        self.assertContains(page,'id="internal-composer"')
        self.assertContains(page,'aria-label="Collapse sidebar"')
        self.assertContains(page,"Confidential investigation")
        self.assertEqual([label for _,label in page.context["navigation_queues"]],
                         ["All cases","My cases","Unassigned","Needs Response","Waiting","Completed"])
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
            self.assertNotContains(home,'>Components Configuration</a>')
            self.assertNotContains(home,'>Change password</a>')
            page=self.client.get("/settings/")
            self.assertEqual(page.status_code,200)
            self.assertContains(page,"Change password")
            if user==self.staff_a:self.assertContains(page,"Components Configuration")
            else:self.assertNotContains(page,"Components Configuration")
            self.assertNotContains(page,'<h2>Administration</h2>')

    def test_breadcrumbs_follow_page_and_case_headings_are_semantic(self):
        self.client.force_login(self.staff_a)
        for url,label in [("/?queue=mine","My cases"),("/settings/","Settings"),("/settings/components/","Components Configuration"),("/tickets/new/","New ticket"),("/accounts/password-change/","Change password"),(f"/tickets/{self.ticket.pk}/",self.ticket.reference)]:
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
