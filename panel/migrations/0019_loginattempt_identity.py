from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('panel', '0015_equipment_components')]

    operations = [
        migrations.AddField(
            model_name='loginattempt',
            name='kind',
            field=models.CharField(blank=True, max_length=4, null=True),
        ),
        migrations.AddField(
            model_name='loginattempt',
            name='ip_address',
            field=models.GenericIPAddressField(blank=True, null=True),
        ),
    ]
