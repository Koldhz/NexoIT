from django import forms
from .pc_components import CATALOG, CAPACITIES, MAX_COMPONENTS, MONITOR_RESOLUTIONS, infer_component_family, validate_components


class ComponentsWidget(forms.Widget):
    template_name = 'panel/widgets/components.html'

    def value_from_datadict(self, data, files, name):
        keys = ['type', 'family', 'model', 'capacity', 'quantity']
        columns = [data.getlist(name + '_' + key) if hasattr(data, 'getlist') else
                   (data.get(name + '_' + key, []) if isinstance(data.get(name + '_' + key, []), list)
                    else [data[name + '_' + key]]) for key in keys]
        if len({len(column) for column in columns}) != 1 or len(columns[0]) > MAX_COMPONENTS:
            return None
        resolution_key = name + '_resolution'
        resolution = data.getlist(resolution_key) if hasattr(data, 'getlist') else data.get(resolution_key, [])
        if isinstance(resolution, str):
            resolution = [resolution]
        if resolution and len(resolution) != len(columns[0]):
            return None
        rows = []
        for index, values in enumerate(zip(*columns)):
            row = dict(zip(keys, values))
            if not any(row[key].strip() for key in keys[:-1]):
                continue
            try:
                row['quantity'] = int(row['quantity'])
            except (ValueError, TypeError):
                pass
            if resolution and resolution[index]:
                row['resolution'] = resolution[index]
            if row['type'] == 'cpu':
                row['capacity'] = ''
            rows.append(row)
        return rows

    def value_omitted_from_data(self, data, files, name):
        return name + '_present' not in data

    def get_context(self, name, value, attrs):
        context = super().get_context(name, value, attrs)
        rows = value if isinstance(value, list) else []
        context['rows'] = rows[:MAX_COMPONENTS] or [{'quantity': 1}]
        context.update(catalog=CATALOG, capacities=CAPACITIES, max_components=MAX_COMPONENTS,
                       monitor_resolutions=MONITOR_RESOLUTIONS)
        return context

    def id_for_label(self, id_):
        return id_ + '_0_type'


class ComponentsField(forms.Field):
    widget = ComponentsWidget

    def clean(self, value):
        if isinstance(value, list):
            value = [infer_component_family(row) for row in value]
        validate_components(value)
        return value
