import csv
import io
from datetime import timedelta

from django.contrib.auth.models import Group
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from ..models import ActivityLog, User


class ActivityLogViewTests(TestCase):
    def setUp(self):
        self.admin = User.objects.create_user('audit-admin', is_superuser=True, must_change_password=False)
        self.client.force_login(self.admin)

    def test_only_admin_can_view_or_export(self):
        for route in ['activity_log', 'activity_export']:
            self.assertEqual(self.client.get(reverse(route)).status_code, 200)
        for support in [False, True]:
            user = User.objects.create_user(f'audit-reader-{support}', must_change_password=False)
            if support:
                user.groups.add(Group.objects.get_or_create(name='Support')[0])
            self.client.force_login(user)
            for route in ['activity_log', 'activity_export']:
                self.assertEqual(self.client.get(reverse(route)).status_code, 403)
        self.client.logout()
        self.assertEqual(self.client.get(reverse('activity_log')).status_code, 302)

    def test_filters_and_pagination_preserve_selection(self):
        today = timezone.localdate().isoformat()
        match = ActivityLog.objects.create(actor_name='Alice Example', action='case_created', ticket_id=17)
        ActivityLog.objects.create(actor_name='Bob Example', action='case_created', ticket_id=17)
        ActivityLog.objects.create(actor_name='Alice Example', action='case_created', ticket_id=18)
        ActivityLog.objects.create(
            actor_name='Alice Example',
            action='case_created',
            ticket_id=17,
            created_at=timezone.now() - timedelta(days=2),
        )
        params = {'actor': 'alice', 'action': 'case_created', 'case_id': '17', 'date_from': today, 'date_to': today}
        response = self.client.get(reverse('activity_log'), params)
        self.assertEqual(list(response.context['page_obj']), [match])
        self.assertContains(response, 'actor=alice')
        ActivityLog.objects.bulk_create(
            [ActivityLog(actor_name='Pagination Example', action='case_created') for _ in range(51)]
        )
        response = self.client.get(reverse('activity_log'), {'actor': 'Pagination Example', 'page': 2})
        self.assertEqual(len(response.context['page_obj']), 1)
        self.assertEqual(response.context['page_obj'].paginator.count, 51)

    def test_invalid_dates_rejected_and_details_escaped(self):
        ActivityLog.objects.create(
            actor_name='Escape Example', action='case_created', details={'before': '<script>alert(1)</script>'}
        )
        response = self.client.get(reverse('activity_log'), {'actor': 'Escape Example'})
        self.assertContains(response, '&lt;script&gt;')
        self.assertNotContains(response, '<script>alert(1)</script>')
        params = {'date_from': '2026-11-18', 'date_to': '2026-11-17'}
        response = self.client.get(reverse('activity_log'), params)
        self.assertTrue(response.context['form'].errors)
        self.assertEqual(response.context['page_obj'].paginator.count, 0)
        self.assertEqual(self.client.get(reverse('activity_export'), params).status_code, 400)

    def test_case_filter_accepts_displayed_reference_and_rejects_invalid_ids(self):
        item = ActivityLog.objects.create(action='case_created', ticket_id=17)
        for value in ['TKT-000017', 'tkt-17', '17']:
            response = self.client.get(reverse('activity_log'), {'case_id': value})
            self.assertEqual(list(response.context['page_obj']), [item])
        for value in ['-17', 'TKT-0', 'x17', '9223372036854775808']:
            response = self.client.get(reverse('activity_log'), {'case_id': value})
            self.assertIn('case_id', response.context['form'].errors)

    def test_filtered_csv_is_formula_safe_and_audited(self):
        item = ActivityLog.objects.create(
            actor_name='=2+2', action='case_created', target_type='case', target_id='@danger', ticket_id=42
        )
        ActivityLog.objects.create(actor_name='Excluded', action='case_created', ticket_id=43)
        response = self.client.get(reverse('activity_export'), {'case_id': '42'})
        body = b''.join(response.streaming_content).decode('utf-8-sig')
        rows = list(csv.DictReader(io.StringIO(body)))
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['id'], str(item.pk))
        self.assertEqual(rows[0]['user'], "'=2+2")
        self.assertEqual(rows[0]['record_id'], "'@danger")
        event = ActivityLog.objects.get(action='activity_exported')
        self.assertEqual(event.actor, self.admin)
        self.assertEqual(event.details, {'row_count': 1})
        self.assertIn('no-store', response['Cache-Control'])
