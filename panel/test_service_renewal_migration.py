from datetime import date
from decimal import Decimal

from django.db import connection
from django.db.migrations.executor import MigrationExecutor
from django.test import TransactionTestCase


class ServiceRenewalMigrationTests(TransactionTestCase):
    def test_existing_services_keep_values_and_unknown_periodicity(self):
        previous = [('panel', '0011_alter_quicklink_icon')]
        latest = [('panel', '0012_service_renewal_period')]
        executor = MigrationExecutor(connection)
        executor.migrate(previous)
        try:
            old_apps = executor.loader.project_state(previous).apps
            old_service = old_apps.get_model('panel', 'Service')
            item = old_service.objects.create(name='Synthetic existing service', cost=Decimal('125.50'),
                expires_on=date(2027, 1, 1), warn_days=30, notes='Synthetic note', active=False)
            executor = MigrationExecutor(connection)
            executor.migrate(latest)
            migrated = executor.loader.project_state(latest).apps.get_model('panel', 'Service').objects.get(pk=item.pk)
            self.assertIsNone(migrated.renewal_months)
            self.assertEqual(migrated.cost, Decimal('125.50'))
            self.assertEqual(migrated.expires_on, date(2027, 1, 1))
            self.assertFalse(migrated.active)
            self.assertEqual(migrated.notes, 'Synthetic note')
        finally:
            MigrationExecutor(connection).migrate(latest)
