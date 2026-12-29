from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('panel', '0010_server_access')]

    operations = [migrations.AlterField(
        model_name='quicklink', name='icon',
        field=models.CharField('Ícone', choices=[('network', 'Rede / pfSense'), ('phone', 'Telefonia / PABX'), ('server', 'Servidor'), ('monitor', 'Sistema / TOTVS'), ('shield', 'Segurança'), ('external', 'Externo')], default='monitor', max_length=12),
    )]
