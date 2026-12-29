from datetime import date

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import AuditEvent, LifecycleCase, LocalArticle, SoftwareLicense


@override_settings(SECURE_SSL_REDIRECT=False)
class WorkflowTests(TestCase):
    def setUp(self):
        self.tech = get_user_model().objects.create_user('tech')

    def test_local_knowledge_authenticated_and_escaped(self):
        url = reverse('local_article_new')
        self.assertEqual(self.client.get(url).status_code, 302)
        self.client.force_login(self.tech)
        self.assertEqual(self.client.post(url, dict(title='Guide', category='TI', body='<script>alert(1)</script>')).status_code, 302)
        article = LocalArticle.objects.get()
        response = self.client.get(reverse('local_article', args=[article.pk]))
        self.assertContains(response, '&lt;script&gt;')
        self.assertNotContains(response, '<script>alert(1)</script>')
        self.assertEqual(article.author, self.tech)

    def test_case_checklist_and_idempotence(self):
        self.client.force_login(self.tech)
        url = reverse('lifecycle_new')
        self.assertRedirects(self.client.post(url, dict(kind='offboarding', subject='Pessoa teste', due_on=date.today().isoformat())), reverse('lifecycle_cases'))
        case = LifecycleCase.objects.get()
        self.assertEqual(case.tasks.count(), 5)
        task = case.tasks.first()
        url = reverse('lifecycle_complete', args=[task.pk])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.client.post(url)
        self.client.post(url)
        task.refresh_from_db()
        self.assertEqual(task.completed_by, self.tech)
        self.assertEqual(AuditEvent.objects.filter(action='Etapa de pessoal concluída').count(), 1)

    def test_report_is_private_and_aggregated(self):
        url = reverse('operations_report')
        self.assertEqual(self.client.get(url).status_code, 302)
        self.client.force_login(self.tech)
        SoftwareLicense.objects.create(name='Private product', seats=2, allocated=3)
        response = self.client.get(url, {'format': 'csv'})
        self.assertContains(response, 'Licenças com saldo negativo;1')
        self.assertNotContains(response, 'Private product')
        self.assertContains(self.client.get(url), 'Situação operacional atual')
