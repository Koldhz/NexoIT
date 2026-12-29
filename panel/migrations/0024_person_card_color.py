from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('panel', '0023_inventory_sectors')]

    operations = [
        migrations.AddField(
            model_name='person',
            name='card_color',
            field=models.CharField(
                'Cor do card', max_length=6, blank=True, default='', db_default='',
                choices=[('', 'Sem marcação'), ('red', 'Vermelho — antigo'),
                         ('yellow', 'Amarelo — quase antigo')],
            ),
        ),
    ]
