from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('panel', '0024_person_card_color')]

    operations = [
        migrations.AddField(
            model_name='equipment',
            name='computer_type',
            field=models.CharField(
                'Tipo de computador', choices=[('desktop', 'Desktop'), ('notebook', 'Notebook')],
                max_length=8, blank=True, default='', db_default='',
            ),
        ),
    ]
