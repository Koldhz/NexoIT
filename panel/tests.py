from datetime import date, timedelta, datetime
from unittest.mock import patch, MagicMock
from io import StringIO
from django.contrib.auth import get_user_model
from django.contrib.auth.models import Permission
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, Client, override_settings
from django.urls import reverse
from django.utils import timezone
from .forms import EquipmentForm, ServiceForm
from .models import Person, Equipment, Service, Routine, RoutineCompletion, Ticket, AuditEvent, SyncState
from .models import Branding
from .models import QuickLink, KnowledgeArticle
from django.core.files.uploadedfile import SimpleUploadedFile

@override_settings(SECURE_SSL_REDIRECT=False, SESSION_COOKIE_SECURE=False, CSRF_COOKIE_SECURE=False)
class PanelTests(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser('admin', 'admin@example.org', 'Correct-password-834!')
        self.tech = get_user_model().objects.create_user('tech', password='Correct-password-834!')
        self.client.force_login(self.tech)

    def test_pages_require_authentication_and_admin_controls_are_protected(self):
        anonymous = Client()
        for name in ['dashboard', 'inventory', 'services', 'routines', 'tickets', 'technicians', 'audit']:
            self.assertEqual(anonymous.get(reverse(name)).status_code, 302)
        for name in ['technicians', 'technician_new', 'audit']:
            self.assertEqual(self.client.get(reverse(name)).status_code, 403)
        person = Person.objects.create(name='Maria')
        self.assertEqual(self.client.post(reverse('person_delete', args=[person.pk])).status_code, 403)
        self.assertTrue(Person.objects.filter(pk=person.pk).exists())

    def test_all_views_render_and_escape_untrusted_fields(self):
        person = Person.objects.create(name='<script>alert(1)</script>', email='maria@example.org')
        Equipment.objects.create(person=person, kind='monitor', description='Dell', resolution='1920x1080')
        service = Service.objects.create(name='Internet', expires_on=timezone.localdate())
        routine = Routine.objects.create(title='Backup', frequency='daily')
        self.client.force_login(self.admin)
        for name in ['dashboard', 'inventory', 'services', 'routines', 'tickets', 'technicians', 'audit', 'person_new', 'service_new', 'routine_new', 'technician_new', 'password_change']:
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)
        for name, pk in [('person_edit', person.pk), ('service_edit', service.pk), ('routine_edit', routine.pk), ('technician_edit', self.tech.pk)]:
            self.assertEqual(self.client.get(reverse(name, args=[pk])).status_code, 200, name)
        response = self.client.get(reverse('inventory'))
        self.assertContains(response, '&lt;script&gt;')
        self.assertNotContains(response, '<script>alert(1)</script>')
        self.assertIn("frame-ancestors 'none'", response.headers['Content-Security-Policy'])

    def test_dashboard_totals_sum_quantities_and_alert_boundaries(self):
        person = Person.objects.create(name='Maria')
        Equipment.objects.create(person=person, kind='monitor', description='Dell', quantity=2, resolution='1920x1080')
        Equipment.objects.create(person=person, kind='ram', description='8 GB', quantity=4)
        today = timezone.localdate()
        for offset in [-1, 0, 30, 31]:
            Service.objects.create(name=f'Service {offset}', expires_on=today + timedelta(days=offset), warn_days=30)
        response = self.client.get(reverse('dashboard'))
        self.assertEqual(response.context['item_count'], 6)
        self.assertEqual(len(response.context['alerts']), 3)
        self.assertEqual(Service.objects.get(name='Service -1').status, 'expired')
        self.assertEqual(Service.objects.get(name='Service 31').status, 'healthy')

    def test_monitor_resolution_and_quantities_validated(self):
        data = {'kind': 'monitor', 'description': 'Dell', 'quantity': 1, 'resolution': ''}
        self.assertFalse(EquipmentForm(data=data).is_valid())
        data['resolution'] = '1920x1080'
        self.assertTrue(EquipmentForm(data=data).is_valid())
        data['quantity'] = 0
        self.assertFalse(EquipmentForm(data=data).is_valid())
        self.assertFalse(ServiceForm(data={'name': 'Teste', 'expires_on': '2026-10-14', 'warn_days': 30, 'cost': '-1'}).is_valid())

    def test_service_disable_preserves_record_and_removes_dashboard_count_and_alerts(self):
        service = Service.objects.create(name='Internet', expires_on=timezone.localdate())
        url = reverse('service_status', args=[service.pk])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertEqual(self.client.post(url, {'action': 'unknown'}).status_code, 400)
        response = self.client.get(reverse('dashboard'))
        self.assertEqual(response.context['active_services_count'], 1)
        self.assertEqual(len(response.context['alerts']), 1)
        for _ in range(2):
            self.assertEqual(self.client.post(url, {'action': 'disable'}).status_code, 302)
        service.refresh_from_db()
        self.assertFalse(service.active)
        self.assertEqual(service.status_label, 'Desabilitado')
        self.assertEqual(AuditEvent.objects.filter(action='Serviço desabilitado').count(), 1)
        response = self.client.get(reverse('dashboard'))
        self.assertEqual(response.context['active_services_count'], 0)
        self.assertEqual(len(response.context['alerts']), 0)
        response = self.client.get(reverse('services'))
        self.assertContains(response, 'aria-label="Habilitar Internet"')
        self.assertContains(response, 'aria-label="Editar Internet"')
        self.assertNotContains(response, 'aria-label="Excluir Internet"')
        self.client.post(url, {'action': 'enable'})
        self.assertEqual(self.client.get(reverse('dashboard')).context['active_services_count'], 1)
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.tech)
        self.assertEqual(csrf_client.post(url, {'action': 'disable'}).status_code, 403)

    def test_person_and_equipment_are_saved_separately_and_stale_edits_rejected(self):
        self.assertEqual(self.client.post(reverse('person_new'), {'name': 'Maria'}).status_code, 403)
        self.tech.user_permissions.add(Permission.objects.get(content_type__app_label='panel', codename='add_person'))
        self.client.force_login(self.tech)
        self.assertEqual(self.client.post(reverse('person_new'), {'name': 'Maria', 'add_computer': '1'}).status_code, 302)
        person = Person.objects.get(name='Maria')
        self.assertRedirects(self.client.post(reverse('inventory_equipment_new', args=[person.pk]), {
            'description': 'PC escritório', 'computer_type': 'desktop', 'components_present': '1',
            'components_type': 'storage', 'components_family': 'SSD SATA', 'components_model': '',
            'components_capacity': '512 GB', 'components_quantity': '1'}), reverse('inventory'))
        item = person.equipment.get()
        data = {'name': 'Nome alterado', 'revision': 'stale'}
        response = self.client.post(reverse('person_edit', args=[person.pk]), data)
        self.assertContains(response, 'cadastro mudou')
        person.refresh_from_db()
        self.assertEqual(person.name, 'Maria')
        self.assertEqual(item.person_id, person.pk)

    def test_daily_reset_preserves_history_and_duplicate_ok_is_idempotent(self):
        routine = Routine.objects.create(title='Verificar backup', frequency='daily')
        yesterday = timezone.localdate() - timedelta(days=1)
        RoutineCompletion.objects.create(routine=routine, period_start=yesterday, completed_by=self.tech, title_snapshot=routine.title, frequency_snapshot=routine.frequency)
        response = self.client.get(reverse('routines'))
        self.assertIsNone(response.context['groups'][0]['rows'][0]['completion'])
        for _ in range(2):
            self.assertEqual(self.client.post(reverse('routine_toggle', args=[routine.pk])).status_code, 302)
        self.assertEqual(routine.completions.count(), 2)
        self.assertEqual(AuditEvent.objects.filter(action='Rotina concluída').count(), 1)
        other = get_user_model().objects.create_user('other', password='Correct-password-834!')
        self.client.force_login(other)
        self.assertEqual(self.client.post(reverse('routine_toggle', args=[routine.pk]), {'action': 'undo'}).status_code, 403)
        self.assertEqual(routine.completions.count(), 2)
        self.client.force_login(self.tech)
        self.client.post(reverse('routine_toggle', args=[routine.pk]), {'action': 'undo'})
        self.assertEqual(routine.completions.count(), 2)
        self.assertEqual(routine.completions.get(voided_at__isnull=True).period_start, yesterday)
        self.assertEqual(routine.completions.get(voided_at__isnull=False).voided_by, self.tech)
        self.assertIsNone(routine.periods.get(period_start=timezone.localdate()).completion_id)
        self.client.post(reverse('routine_toggle', args=[routine.pk]))
        self.assertEqual(routine.completions.count(), 3)
        self.assertEqual(routine.completions.filter(voided_at__isnull=True).count(), 2)

    def test_weekly_and_monthly_boundaries(self):
        weekly = Routine(title='Semana', frequency='weekly')
        monthly = Routine(title='Mês', frequency='monthly')
        self.assertEqual(weekly.period_start(date(2026, 10, 18)), date(2026, 10, 12))
        self.assertEqual(weekly.period_start(date(2026, 10, 19)), date(2026, 10, 19))
        self.assertEqual(monthly.period_start(date(2026, 10, 31)), date(2026, 10, 1))
        self.assertEqual(monthly.period_start(date(2026, 11, 1)), date(2026, 11, 1))
        annual = Routine(title='Ano', frequency='annual')
        self.assertEqual(annual.period_start(date(2026, 12, 31)), date(2026, 1, 1))
        self.assertEqual(annual.period_start(date(2027, 1, 1)), date(2027, 1, 1))

    def test_routines_group_current_period_and_keep_old_annual_history(self):
        annual = Routine.objects.create(title='Revisar contratos', frequency='annual')
        today = timezone.localdate()
        RoutineCompletion.objects.create(routine=annual, period_start=date(today.year - 1, 1, 1), completed_by=self.tech, title_snapshot=annual.title, frequency_snapshot='annual')
        response = self.client.get(reverse('routines'))
        self.assertEqual([group['frequency'] for group in response.context['groups']], ['daily', 'weekly', 'monthly', 'annual'])
        self.assertEqual(response.context['groups'][-1]['pending'], 1)
        self.client.post(reverse('routine_toggle', args=[annual.pk]))
        self.assertEqual(self.client.get(reverse('routines')).context['groups'][-1]['done'], 1)
        self.assertEqual(annual.completions.count(), 2)

    def test_tickets_default_all_and_explicit_status_filter(self):
        for external_id, state in [(1, 'open'), (2, 'closed'), (3, 'archived')]:
            Ticket.objects.create(external_id=external_id, number=str(external_id), subject='Teste', requester='TI', status=state, state=state, created_at=timezone.now(), updated_at=timezone.now())
        response = self.client.get(reverse('tickets'))
        self.assertEqual(response.context['state'], 'all')
        self.assertEqual(response.context['tickets'].paginator.count, 3)
        self.assertEqual(self.client.get(reverse('tickets'), {'state': 'closed'}).context['tickets'].paginator.count, 1)

    def test_csrf_required_and_logout_only_post(self):
        csrf_client = Client(enforce_csrf_checks=True)
        csrf_client.force_login(self.tech)
        routine = Routine.objects.create(title='Backup', frequency='daily')
        self.assertEqual(csrf_client.post(reverse('routine_toggle', args=[routine.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse('logout')).status_code, 405)
        self.assertEqual(self.client.post(reverse('logout')).status_code, 302)

    def test_login_throttles_and_disabled_accounts_cannot_login(self):
        self.client.logout()
        for _ in range(8):
            self.client.post(reverse('login'), {'username': 'tech', 'password': 'wrong'})
        response = self.client.post(reverse('login'), {'username': 'tech', 'password': 'Correct-password-834!'})
        self.assertContains(response, 'Muitas tentativas')
        self.tech.is_active = False
        self.tech.save()
        from .models import LoginAttempt
        LoginAttempt.objects.all().delete()
        client = Client(REMOTE_ADDR='10.0.0.2')
        response = client.post(reverse('login'), {'username': 'tech', 'password': 'Correct-password-834!'})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Usuário ou senha inválidos')

    def test_new_technician_and_optional_password_reset(self):
        self.client.force_login(self.admin)
        response = self.client.post(reverse('technician_new'), {'username': 'intern', 'password1': 'Unique-long-pass-484!', 'password2': 'Unique-long-pass-484!', 'email': 'intern@example.org'})
        self.assertEqual(response.status_code, 302)
        intern = get_user_model().objects.get(username='intern')
        self.assertFalse(intern.is_superuser)
        self.assertTrue(intern.check_password('Unique-long-pass-484!'))
        response = self.client.post(reverse('technician_edit', args=[intern.pk]), {'first_name': 'Estagiário', 'email': intern.email, 'is_active': 'on', 'new_password1': '', 'new_password2': ''})
        self.assertEqual(response.status_code, 302)
        intern.refresh_from_db()
        self.assertTrue(intern.check_password('Unique-long-pass-484!'))
        response = self.client.post(reverse('technician_edit', args=[intern.pk]), {'first_name': 'Estagiário', 'email': intern.email, 'is_active': 'on', 'new_password1': 'Replacement-long-893!', 'new_password2': 'Replacement-long-893!'})
        self.assertEqual(response.status_code, 302)
        intern.refresh_from_db()
        self.assertTrue(intern.check_password('Replacement-long-893!'))

    def test_branding_permissions_validation_and_persistent_logo(self):
        self.assertEqual(self.client.get(reverse('branding')).status_code, 403)
        self.client.force_login(self.admin)
        data = {'mode': 'icon_text', 'title': 'Marca de teste', 'subtitle': 'Tecnologia', 'icon': 'shield'}
        self.assertEqual(self.client.post(reverse('branding'), data).status_code, 302)
        self.assertContains(self.client.get(reverse('dashboard')), 'Marca de teste')
        self.assertEqual(Branding.objects.count(), 1)
        data['mode'] = 'logo'
        response = self.client.post(reverse('branding'), data)
        self.assertContains(response, 'Envie uma logo')
        data['logo'] = SimpleUploadedFile('fake.png', b'<svg onload="alert(1)"></svg>', content_type='image/png')
        self.assertContains(self.client.post(reverse('branding'), data), 'Imagem inválida')
        from PIL import Image
        from io import BytesIO
        image = BytesIO()
        Image.new('RGB', (40, 20), 'blue').save(image, format='PNG')
        data['logo'] = SimpleUploadedFile('logo.png', image.getvalue(), content_type='image/png')
        self.assertEqual(self.client.post(reverse('branding'), data).status_code, 302)
        anonymous = Client()
        response = anonymous.get(reverse('branding_logo'))
        self.assertEqual(response.headers['Content-Type'], 'image/png')
        self.assertTrue(response.content.startswith(b'\x89PNG'))
        self.assertContains(anonymous.get(reverse('login')), '/marca/logo.png')
        self.assertEqual(Branding.objects.count(), 1)
        data = {'mode': 'icon_text', 'title': 'Marca de teste', 'subtitle': '', 'icon': 'server', 'remove_logo': 'on'}
        self.client.post(reverse('branding'), data)
        self.assertEqual(anonymous.get(reverse('branding_logo')).status_code, 404)

    def test_inventory_modal_actions_follow_permissions_and_delete_preserves_history(self):
        person = Person.objects.create(name='Maria', extension='101', notes='Teste')
        item = Equipment.objects.create(person=person, kind='ssd', description='512 GB')
        response = self.client.get(reverse('inventory'))
        self.assertContains(response, f'data-open-dialog="person-dialog-{person.pk}"')
        self.assertContains(response, reverse('person_edit', args=[person.pk]))
        self.assertNotContains(response, reverse('person_delete', args=[person.pk]))
        self.assertNotContains(self.client.get(reverse('person_edit', args=[person.pk])), 'Excluir pessoa')
        self.client.force_login(self.admin)
        response = self.client.get(reverse('person_edit', args=[person.pk]))
        self.assertContains(response, 'Excluir pessoa')
        self.assertContains(response, reverse('person_delete', args=[person.pk]))
        self.assertEqual(self.client.get(reverse('person_delete', args=[person.pk])).status_code, 405)
        self.assertEqual(self.client.post(reverse('person_delete', args=[person.pk])).status_code, 302)
        self.assertFalse(Person.objects.filter(pk=person.pk).exists())
        self.assertFalse(Equipment.objects.filter(pk=item.pk).exists())
        self.assertTrue(AuditEvent.objects.filter(action='Pessoa e equipamentos vinculados excluídos').exists())

    def test_links_crud_and_url_validation(self):
        data = {'name': 'Roteador de teste', 'url': 'https://192.0.2.1:443', 'category': 'Redes', 'icon': 'network'}
        self.assertEqual(self.client.post(reverse('link_new'), data).status_code, 302)
        link = QuickLink.objects.get()
        response = self.client.get(reverse('links'))
        self.assertContains(response, 'rel="noopener noreferrer"')
        self.assertContains(response, 'Roteador de teste')
        from .forms import QuickLinkForm
        for url in ['javascript:alert(1)', 'https://admin:password@example.org', 'ftp://example.org']:
            self.assertFalse(QuickLinkForm(data={**data, 'url': url}).is_valid())
        self.assertEqual(self.client.post(reverse('link_delete', args=[link.pk])).status_code, 403)
        self.client.force_login(self.admin)
        self.assertEqual(self.client.post(reverse('link_delete', args=[link.pk])).status_code, 302)
        self.assertEqual(QuickLink.objects.count(), 0)

    @override_settings(OSTICKET_HOST='db.local', OSTICKET_URL='http://192.0.2.10:5252')
    def test_knowledge_sync_private_articles_safe_text_and_failed_cache(self):
        rows = [{'faq_id': 7, 'question': 'PABX', 'answer': '<p>Configurar &amp; testar</p><script>alert(1)</script><p>Passo 2</p>', 'category': 'Telefonia', 'ispublic': 1, 'ispublished': 0, 'created': datetime(2026, 10, 14, 9), 'updated': datetime(2026, 10, 14, 10)}]
        connection = MagicMock()
        cursor = connection.cursor.return_value.__enter__.return_value
        cursor.fetchall.return_value = rows
        with patch('panel.management.commands.sync_knowledge.connect', return_value=connection):
            call_command('sync_knowledge', stdout=StringIO())
        self.assertIn('WHERE f.ispublished IN (0, 1, 2)', cursor.execute.call_args.args[0])
        article = KnowledgeArticle.objects.get()
        self.assertFalse(article.public)
        self.assertNotIn('alert(1)', article.body)
        self.assertIn('Configurar & testar', article.body)
        self.assertEqual(Client().get(reverse('knowledge_detail', args=[article.pk])).status_code, 302)
        self.assertContains(self.client.get(reverse('knowledge_detail', args=[article.pk])), '/scp/faq.php?id=7')
        self.assertNotContains(self.client.get(reverse('knowledge')), 'PABX')
        self.assertContains(self.client.get(reverse('knowledge')), 'Novo artigo')
        import pymysql
        with patch('panel.management.commands.sync_knowledge.connect', side_effect=pymysql.OperationalError(2003, 'secret')):
            with self.assertRaises(CommandError):
                call_command('sync_knowledge', stdout=StringIO())
        self.assertEqual(KnowledgeArticle.objects.count(), 1)
        self.assertNotIn('secret', SyncState.objects.get(key='knowledge').error)
        cursor.fetchall.return_value = []
        with patch('panel.management.commands.sync_knowledge.connect', return_value=connection):
            call_command('sync_knowledge', stdout=StringIO())
        self.assertFalse(KnowledgeArticle.objects.exists())

    @override_settings(OSTICKET_HOST='db.local', OSTICKET_PREFIX='ost_')
    def test_ticket_sync_and_failure_preserve_cache(self):
        row = {'ticket_id': 42, 'number': '000042', 'subject': 'Monitor', 'requester': 'Maria', 'status': 'Aberto', 'state': 'open', 'priority': 'Normal', 'assigned_to': '', 'created': datetime(2026, 10, 14, 9), 'updated': datetime(2026, 10, 14, 10)}
        connection = MagicMock()
        connection.cursor.return_value.__enter__.return_value.fetchall.return_value = [row]
        with patch('panel.management.commands.sync_tickets.pymysql.connect', return_value=connection):
            call_command('sync_tickets', stdout=StringIO())
        self.assertEqual(Ticket.objects.get().external_id, 42)
        success = SyncState.objects.get().last_success
        import pymysql
        with patch('panel.management.commands.sync_tickets.pymysql.connect', side_effect=pymysql.OperationalError(2003, 'secret')):
            with self.assertRaises(CommandError):
                call_command('sync_tickets', stdout=StringIO())
        self.assertEqual(Ticket.objects.count(), 1)
        self.assertEqual(SyncState.objects.get().last_success, success)
        self.assertNotIn('secret', SyncState.objects.get().error)
        connection.cursor.return_value.__enter__.return_value.fetchall.return_value = []
        with patch('panel.management.commands.sync_tickets.pymysql.connect', return_value=connection):
            call_command('sync_tickets', stdout=StringIO())
        self.assertEqual(Ticket.objects.count(), 0)
