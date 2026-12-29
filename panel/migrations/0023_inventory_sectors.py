import django.db.models.deletion
from django.db import migrations, models


INITIAL_SECTORS = ()


def assign_sectors(apps, schema_editor):
    alias = schema_editor.connection.alias
    sectors = apps.get_model('panel', 'InventorySector').objects.using(alias)
    people = apps.get_model('panel', 'Person').objects.using(alias)
    by_name = {name.casefold(): sectors.create(name=name).pk for name in INITIAL_SECTORS}
    for person in people.exclude(department='').iterator():
        name = person.department.strip()
        if name:
            key = name.casefold()
            if key not in by_name:
                by_name[key] = sectors.create(name=name).pk
            person.sector_id = by_name[key]
            person.save(using=alias, update_fields=['sector'])


def restore_departments(apps, schema_editor):
    alias = schema_editor.connection.alias
    people = apps.get_model('panel', 'Person').objects.using(alias)
    sectors = apps.get_model('panel', 'InventorySector').objects.using(alias)
    people.filter(sector__isnull=False).update(department=models.Subquery(
        sectors.filter(pk=models.OuterRef('sector_id')).values('name')
    ))


class Migration(migrations.Migration):
    dependencies = [('panel', '0022_inventory_sharepoint')]

    operations = [
        migrations.CreateModel(
            name='InventorySector',
            fields=[
                ('id', models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name='ID')),
                ('name', models.CharField(max_length=100, unique=True, verbose_name='Nome')),
                ('active', models.BooleanField(default=True, verbose_name='Ativo')),
            ],
            options={'ordering': ['name'], 'constraints': [
                models.UniqueConstraint(models.functions.Lower('name'), name='inventory_sector_name_ci'),
            ]},
        ),
        migrations.AddField(
            model_name='person', name='sector',
            field=models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.PROTECT,
                                    related_name='people', to='panel.inventorysector', verbose_name='Setor'),
        ),
        migrations.RunPython(assign_sectors, restore_departments),
        migrations.RemoveField(model_name='person', name='department'),
    ]
