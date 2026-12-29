from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [('panel', '0008_routineperiod_and_more')]

    operations = [
        migrations.AddField(
            model_name='routine',
            name='scheduled_on',
            field=models.DateField('Data de referência (opcional)', null=True, blank=True,
                help_text='Somente mensais e anuais. Deixe vazio para não definir data. Mensais repetem o dia; anuais repetem dia e mês. Se o dia não existir, vale o último dia do mês. O ano é apenas referência e os períodos de conclusão não mudam.'),
        ),
    ]
