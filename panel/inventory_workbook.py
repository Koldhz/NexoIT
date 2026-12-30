from collections import defaultdict
from io import BytesIO
import re
from xml.etree import ElementTree as ET
from zipfile import ZIP_DEFLATED, ZipFile

from django.db.models import Prefetch

from .models import Equipment, Person
from .pc_components import CATALOG


SPREADSHEET = 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'
RELATIONSHIPS = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'
PACKAGE_RELATIONSHIPS = 'http://schemas.openxmlformats.org/package/2006/relationships'
CONTENT_TYPES = 'http://schemas.openxmlformats.org/package/2006/content-types'
INVALID_XML = re.compile(r'[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]')
CARD_APPEARANCE = {Person.CardColor.RED: ('Vermelho', 3), Person.CardColor.YELLOW: ('Amarelo', 4)}
LISTED_COLUMNS = (
    ('Colaborador', 30), ('Setor', 24), ('Cor do card', 25), ('ID do colaborador', 19),
    ('Computador', 35), ('Hostname', 23), ('Patrimônio', 21), ('Número de série', 22),
    ('Sistema operacional', 28), *((label, 30) for label, _ in CATALOG.values()),
    ('Especificações anteriores', 48),
)


def people_in_order():
    return Person.objects.select_related('sector').order_by('sector__name', 'name', 'pk')


def person_columns(person):
    return person.pk, person.sector.name if person.sector else '', person.name


def people_rows():
    for person in people_in_order().iterator():
        yield (*person_columns(person), person.extension, person.email, person.notes)


def component_text(part, include_type=False):
    quantity = f"{part['quantity']} ×"
    prefix = f"{quantity} {part['label']}" if include_type else quantity
    details = ' · '.join(filter(None, (part['family'], part['model'], part['capacity'],
                                      part['resolution_label'], part['clock_label'])))
    if include_type and details:
        return f'{prefix} · {details}'
    return f'{prefix} {details}'.rstrip()


def equipment_rows():
    equipment = (Equipment.objects.filter(person__isnull=False)
                 .select_related('person__sector')
                 .order_by('person__sector__name', 'person__name', 'person_id', 'kind', 'pk'))
    for item in equipment.iterator():
        person = item.person
        components = '\n'.join(component_text(part, include_type=True) for part in item.component_details)
        yield (*person_columns(person),
               item.inventory_label, item.description, item.quantity, item.asset_tag,
               item.serial_number, item.hostname, item.operating_system,
               item.get_resolution_display(), components, item.specifications)


def listed_rows():
    computers = Equipment.objects.filter(kind='pc').order_by('hostname', 'asset_tag', 'pk')
    people = people_in_order().prefetch_related(Prefetch('equipment', queryset=computers, to_attr='listed_pcs'))
    for person in people.iterator(chunk_size=500):
        fields = defaultdict(list)
        for number, pc in enumerate(person.listed_pcs, 1):
            prefix = f'PC {number} · ' if len(person.listed_pcs) > 1 else ''
            description = f'{pc.inventory_label} · {pc.description}'
            if pc.quantity > 1:
                description = f'{pc.quantity} × {description}'
            for key, value in (('pc', description), ('hostname', pc.hostname), ('asset', pc.asset_tag),
                               ('serial', pc.serial_number), ('os', pc.operating_system), ('legacy', pc.specifications)):
                if value:
                    fields[key].append(prefix + value)
            for part in pc.component_details:
                fields[part['type']].append(prefix + component_text(part))
        values = ('\n'.join(fields[key]) for key in ('pc', 'hostname', 'asset', 'serial', 'os', *CATALOG, 'legacy'))
        person_id, sector, name = person_columns(person)
        color, style = CARD_APPEARANCE.get(person.card_color, ('Sem marcação', 2))
        yield (name, sector, color, person_id, *values), style


def excel_column(number):
    label = ''
    while number:
        number, index = divmod(number - 1, 26)
        label = chr(65 + index) + label
    return label


def worksheet(columns, rows, listed=False):
    sheet = ET.Element('worksheet', xmlns=SPREADSHEET)
    views = ET.SubElement(sheet, 'sheetViews')
    view = ET.SubElement(views, 'sheetView', workbookViewId='0')
    if listed:
        ET.SubElement(view, 'pane', xSplit='1', ySplit='1', topLeftCell='B2', activePane='bottomRight', state='frozen')
    else:
        ET.SubElement(view, 'pane', ySplit='1', topLeftCell='A2', activePane='bottomLeft', state='frozen')
    widths = ET.SubElement(sheet, 'cols')
    for index, (_, width) in enumerate(columns, 1):
        ET.SubElement(widths, 'col', min=str(index), max=str(index), width=str(width), customWidth='1')
    data = ET.SubElement(sheet, 'sheetData')
    write_row(data, 1, [label for label, _ in columns], style=1)
    last_row = 1
    for last_row, entry in enumerate(rows, 2):
        values, style = entry if listed else (entry, 0)
        write_row(data, last_row, values, style)
    ET.SubElement(sheet, 'autoFilter', ref=f'A1:{excel_column(len(columns))}{last_row}')
    return sheet


def write_row(data, index, values, style):
    row = ET.SubElement(data, 'row', r=str(index))
    for column, value in enumerate(values, 1):
        cell = ET.SubElement(row, 'c', r=f'{excel_column(column)}{index}')
        cell_style = style or (2 if isinstance(value, str) and '\n' in value else 0)
        if cell_style:
            cell.set('s', str(cell_style))
        if isinstance(value, int):
            ET.SubElement(cell, 'v').text = str(value)
        else:
            cell.set('t', 'inlineStr')
            inline = ET.SubElement(cell, 'is')
            ET.SubElement(inline, 't', {'xml:space': 'preserve'}).text = INVALID_XML.sub('', value or '')[:32767]


def inventory_workbook():
    sheets = (
        ('Colaboradores', (('ID do colaborador', 19), ('Setor', 26), ('Colaborador', 34),
                           ('Ramal', 13), ('E-mail corporativo', 36), ('Observações', 54)), people_rows()),
        ('Equipamentos', (('ID do colaborador', 19), ('Setor', 26), ('Colaborador', 34),
                          ('Tipo', 22), ('Modelo / capacidade', 34), ('Quantidade', 14),
                          ('Patrimônio', 19), ('Número de série', 22), ('Hostname', 22),
                          ('Sistema operacional', 28), ('Resolução', 18), ('Componentes', 55),
                          ('Especificações', 55)), equipment_rows()),
        ('Listados', LISTED_COLUMNS, listed_rows()),
    )
    types = ET.Element('Types', xmlns=CONTENT_TYPES)
    ET.SubElement(types, 'Default', Extension='rels', ContentType='application/vnd.openxmlformats-package.relationships+xml')
    root_rels = ET.Element('Relationships', xmlns=PACKAGE_RELATIONSHIPS)
    add_relationship(root_rels, 'workbook', 'officeDocument', 'xl/workbook.xml')
    book = ET.Element('workbook', xmlns=SPREADSHEET, attrib={'xmlns:r': RELATIONSHIPS})
    book_sheets = ET.SubElement(book, 'sheets')
    book_rels = ET.Element('Relationships', xmlns=PACKAGE_RELATIONSHIPS)
    add_relationship(book_rels, 'styles', 'styles', 'styles.xml')
    output = BytesIO()
    with ZipFile(output, 'w', ZIP_DEFLATED) as archive:
        for index, (name, columns, rows) in enumerate(sheets, 1):
            sheet_id = f'sheet{index}'
            path = f'worksheets/{sheet_id}.xml'
            ET.SubElement(book_sheets, 'sheet', name=name, sheetId=str(index), attrib={'r:id': sheet_id})
            add_relationship(book_rels, sheet_id, 'worksheet', path)
            add_type(types, f'/xl/{path}', 'worksheet')
            archive.writestr(f'xl/{path}', ET.tostring(worksheet(columns, rows, listed=name == 'Listados'), encoding='utf-8'))
        add_type(types, '/xl/workbook.xml', 'sheet.main')
        add_type(types, '/xl/styles.xml', 'styles')
        for path, element in (('[Content_Types].xml', types), ('_rels/.rels', root_rels),
                              ('xl/workbook.xml', book), ('xl/_rels/workbook.xml.rels', book_rels)):
            archive.writestr(path, ET.tostring(element, encoding='utf-8'))
        archive.writestr('xl/styles.xml', f'''<styleSheet xmlns="{SPREADSHEET}">
<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font><font><b/><sz val="11"/><color rgb="FFFFFFFF"/><name val="Calibri"/></font></fonts>
<fills count="5"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill><fill><patternFill patternType="solid"><fgColor rgb="FF194438"/><bgColor indexed="64"/></patternFill></fill><fill><patternFill patternType="solid"><fgColor rgb="FFFADADD"/><bgColor indexed="64"/></patternFill></fill><fill><patternFill patternType="solid"><fgColor rgb="FFFFE8AE"/><bgColor indexed="64"/></patternFill></fill></fills>
<borders count="1"><border><left/><right/><top/><bottom/><diagonal/></border></borders>
<cellStyleXfs count="1"><xf numFmtId="0" fontId="0" fillId="0" borderId="0"/></cellStyleXfs>
<cellXfs count="5"><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0"/><xf numFmtId="0" fontId="1" fillId="2" borderId="0" xfId="0" applyFont="1" applyFill="1"/><xf numFmtId="0" fontId="0" fillId="0" borderId="0" xfId="0" applyAlignment="1"><alignment wrapText="1" vertical="top"/></xf><xf numFmtId="0" fontId="0" fillId="3" borderId="0" xfId="0" applyFill="1" applyAlignment="1"><alignment wrapText="1" vertical="top"/></xf><xf numFmtId="0" fontId="0" fillId="4" borderId="0" xfId="0" applyFill="1" applyAlignment="1"><alignment wrapText="1" vertical="top"/></xf></cellXfs>
<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles>
</styleSheet>''')
    return output.getvalue()


def add_relationship(parent, identifier, kind, target):
    ET.SubElement(parent, 'Relationship', Id=identifier, Type=f'{RELATIONSHIPS}/{kind}', Target=target)


def add_type(parent, path, kind):
    ET.SubElement(parent, 'Override', PartName=path,
                  ContentType=f'application/vnd.openxmlformats-officedocument.spreadsheetml.{kind}+xml')
