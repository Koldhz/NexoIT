from decimal import Decimal
from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone
from .models import Service


@override_settings(SECURE_SSL_REDIRECT=False)
class ServiceTotalTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.tech=get_user_model().objects.create_user('service-total-tech',password='synthetic-test-934!')

    def setUp(self):
        self.client.force_login(self.tech)

    def service(self, name, cost=None, active=True):
        return Service.objects.create(name=name,cost=cost,active=active,expires_on=timezone.localdate())

    def test_sum_uses_decimal_excludes_disabled_and_counts_missing_costs(self):
        self.service('A',Decimal('100.10'))
        self.service('B',Decimal('20.20'))
        self.service('Free',Decimal('0.00'))
        self.service('Unknown')
        disabled=self.service('Disabled',Decimal('9999.99'),active=False)
        self.service('Disabled unknown',active=False)
        response=self.client.get(reverse('services'))
        self.assertEqual(response.context['total_cost'],Decimal('120.30'))
        self.assertEqual(response.context['unpriced_count'],1)
        self.assertContains(response,'Total dos serviços em uso')
        self.assertContains(response,'R$ 120,30')
        self.assertContains(response,'1 serviço em uso sem valor informado.')
        self.assertIn(disabled,response.context['services'])

    def test_total_refreshes_after_disable_and_enable(self):
        service=self.service('Renewal',Decimal('25.99'))
        url=reverse('service_status',args=[service.pk])
        for action,total in [('disable',Decimal('0.00')),('enable',Decimal('25.99'))]:
            self.assertEqual(self.client.post(url,{'action':action}).status_code,302)
            self.assertEqual(self.client.get(reverse('services')).context['total_cost'],total)

    def test_empty_and_unpriced_only_are_zero_and_anonymous_access_stays_protected(self):
        response=self.client.get(reverse('services'))
        self.assertEqual(response.context['total_cost'],Decimal('0.00'))
        self.assertContains(response,'R$ 0,00')
        self.service('Unknown')
        response=self.client.get(reverse('services'))
        self.assertEqual(response.context['total_cost'],Decimal('0.00'))
        self.assertEqual(response.context['unpriced_count'],1)
        self.client.logout()
        response=self.client.get(reverse('services'))
        self.assertEqual(response.status_code,302)
        self.assertNotContains(response,'Total dos serviços em uso',status_code=302)
