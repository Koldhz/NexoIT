from django.db import migrations


class Migration(migrations.Migration):
    # Independent features can be released separately, then joined without data changes.
    dependencies = [
        ('panel', '0012_service_renewal_period'),
        ('panel', '0013_equipment_pc_specifications'),
    ]
    operations = []
