from io import StringIO

from django.contrib.auth import get_user_model
from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import TestCase, override_settings


@override_settings(DEBUG=False, LOCAL_TEST_MODE=False)
class VMInstallTests(TestCase):
    def test_creates_unique_admin_and_preserves_password_on_rerun(self):
        output = StringIO()
        call_command('bootstrap_vm_admin', stdout=output)
        password = next(line.split(': ', 1)[1] for line in output.getvalue().splitlines()
                        if line.startswith('Senha inicial exclusiva: '))
        admin = get_user_model().objects.get(username='admin')
        self.assertTrue(admin.is_superuser and admin.is_staff and admin.check_password(password))
        self.assertGreaterEqual(len(password), 32)
        original_hash = admin.password
        output = StringIO()
        call_command('bootstrap_vm_admin', stdout=output)
        admin.refresh_from_db()
        self.assertEqual(admin.password, original_hash)
        self.assertNotIn(password, output.getvalue())
        self.assertEqual(get_user_model().objects.count(), 1)

    def test_does_not_elevate_existing_users(self):
        user = get_user_model().objects.create_user(username='admin', password='existing')
        with self.assertRaises(CommandError):
            call_command('bootstrap_vm_admin', stdout=StringIO())
        user.refresh_from_db()
        self.assertFalse(user.is_superuser)

    @override_settings(LOCAL_TEST_MODE=True)
    def test_refuses_local_install(self):
        with self.assertRaises(CommandError):
            call_command('bootstrap_vm_admin', stdout=StringIO())
