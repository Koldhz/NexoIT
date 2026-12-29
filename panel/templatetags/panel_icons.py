from django import template
from django.templatetags.static import static
from django.utils.html import format_html
from django.utils.safestring import mark_safe
from panel.operating_systems import system_icon

register = template.Library()
# Fixed SVG paths; no uploaded markup or user-controlled attributes are rendered.
ICONS = {
    'copy': '<rect x="8" y="8" width="12" height="13" rx="2"/><path d="M16 8V5a2 2 0 0 0-2-2H5a2 2 0 0 0-2 2v10a2 2 0 0 0 2 2h3"/>',
    'download': '<path d="M12 3v12m-5-5 5 5 5-5M4 16v5h16v-5"/>',
    'chevron-down': '<path d="m6 9 6 6 6-6"/>',
    'terminal': '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="m7 9 3 3-3 3m6 0h4"/>',
    'play': '<path d="m9 5 11 7-11 7z"/>',
    'plus': '<path d="M12 5v14M5 12h14"/>',
    'restore': '<path d="M3 12a9 9 0 1 1 3 6.7M3 5v7h7"/><path d="M12 7v5l3 2"/>',
    'arrow-left': '<path d="m12 5-7 7 7 7M5 12h15"/>',
    'external': '<path d="M15 3h6v6m0-6L10 14M10 3H5a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-5"/>',
    'link': '<path d="m9 15 6-6M8 16l-1 1a4 4 0 0 1-6-6l4-4a4 4 0 0 1 6 0m2 10a4 4 0 0 0 6 0l4-4a4 4 0 0 0-6-6l-1 1" transform="translate(1 0) scale(.92 1)"/>',
    'book': '<path d="M12 5C9 2 3 3 3 3v17s6-1 9 2c3-3 9-2 9-2V3s-6-1-9 2Zm0 0v17"/>',
    'power': '<path d="M12 2v10m-6.4-7a9 9 0 1 0 12.8 0"/>',
    'chart': '<path d="M3 3v18h18M7 16v-4m5 4V7m5 9v-7"/><path d="m7 9 5-4 5 2"/>',
    'dashboard': '<rect x="3" y="3" width="7" height="7" rx="2"/><rect x="14" y="3" width="7" height="7" rx="2"/><rect x="3" y="14" width="7" height="7" rx="2"/><rect x="14" y="14" width="7" height="7" rx="2"/>',
    'monitor': '<rect x="3" y="4" width="18" height="13" rx="2"/><path d="M8 21h8m-4-4v4"/>',
    'users': '<circle cx="8" cy="7" r="3"/><circle cx="17" cy="8" r="2.5"/><path d="M2 20v-3a6 6 0 0 1 12 0v3H2Zm14-6h1a5 5 0 0 1 5 5v1h-5"/>',
    'calendar': '<rect x="3" y="5" width="18" height="16" rx="3"/><path d="M7 3v4m10-4v4M3 11h18m-13 4h3m2 0h3m-8 3h3"/>',
    'check': '<path d="m5 12 4 4L19 6"/>',
    'routine': '<rect x="5" y="4" width="14" height="17" rx="2"/><path d="M9 3h6v4H9zm-1 9 2 2 5-5m-3 8h4"/>',
    'ticket': '<path d="M3 8V5h18v3a4 4 0 0 0 0 8v3H3v-3a4 4 0 0 0 0-8Z"/><path d="M15 5v3m0 3v2m0 3v3"/>',
    'audit': '<path d="M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8Z"/><path d="M14 2v6h6M8 12h8m-8 4h5"/>',
    'settings': '<path d="M4 7h16M4 17h16"/><circle cx="9" cy="7" r="3"/><circle cx="15" cy="17" r="3"/>',
    'edit': '<path d="m16 3 5 5-12 12-6 1 1-6Z"/><path d="m14 5 5 5"/>',
    'trash': '<path d="M3 6h18M9 6V3h6v3M5 6l1 15h12l1-15M10 10v7m4-7v7"/>',
    'close': '<path d="m6 6 12 12M6 18 18 6"/>',
    'phone': '<path d="M22 16v4a2 2 0 0 1-2 2C10 21 3 14 2 4a2 2 0 0 1 2-2h4l2 5-3 2a15 15 0 0 0 8 8l2-3Z"/>',
    'mail': '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="m3 6 9 7 9-7"/>',
    'cpu': '<rect x="6" y="6" width="12" height="12" rx="2"/><rect x="9" y="9" width="6" height="6" rx="1"/><path d="M9 2v4m6-4v4M9 18v4m6-4v4M2 9h4m-4 6h4m12-6h4m-4 6h4"/>',
    'ram': '<rect x="3" y="6" width="18" height="12" rx="2"/><path d="M7 10v4m5-4v4m5-4v4M7 18v3m5-3v3m5-3v3"/>',
    'gpu': '<rect x="2" y="6" width="19" height="12" rx="2"/><circle cx="9" cy="12" r="3"/><path d="M16 9v6m-9 3v3m5-3v3"/>',
    'ssd': '<rect x="4" y="3" width="16" height="18" rx="3"/><path d="M8 7h8M8 17h3m3 0h2"/>',
    'hd': '<rect x="4" y="3" width="16" height="18" rx="3"/><circle cx="12" cy="10" r="4"/><path d="m12 10 5 7M8 17h2"/>',
    'mouse': '<rect x="6" y="2" width="12" height="20" rx="6"/><path d="M12 2v7m-6 1h12"/>',
    'keyboard': '<rect x="2" y="6" width="20" height="12" rx="2"/><path d="M6 10h1m3 0h1m3 0h1m3 0h1M6 14h1m3 0h8"/>',
    'shield': '<path d="m12 2 9 4v6c0 5-9 10-9 10S3 17 3 12V6Z"/><path d="m8 12 3 3 5-6"/>',
    'server': '<rect x="3" y="3" width="18" height="7" rx="2"/><rect x="3" y="14" width="18" height="7" rx="2"/><path d="M7 6h1m-1 11h1m4-11h5m-5 11h5"/>',
    'globe': '<circle cx="12" cy="12" r="9"/><ellipse cx="12" cy="12" rx="4" ry="9"/><path d="M3 12h18"/>',
    'network': '<rect x="8" y="2" width="8" height="6" rx="1"/><rect x="2" y="16" width="8" height="6" rx="1"/><rect x="14" y="16" width="8" height="6" rx="1"/><path d="M12 8v4M6 16v-4h12v4"/>',
    # Cada módulo tem um símbolo semântico próprio, com o mesmo peso e grade de 24 px.
    'backup': '<path d="M7 18H6a4 4 0 1 1 .9-7.9A6 6 0 0 1 18.5 9a4.5 4.5 0 0 1-.5 9h-1"/><path d="M12 21v-9m-3 3 3-3 3 3"/>',
    'history': '<rect x="4" y="3" width="16" height="18" rx="2"/><path d="M8 7h8M8 11h8M8 15h5"/>',
    'stock': '<path d="m3 7 9-4 9 4v10l-9 4-9-4zM3 7l9 4 9-4M12 11v10M7.5 5l9 4"/>',
    'devices': '<rect x="3" y="4" width="15" height="11" rx="2"/><path d="M8 19h5m-2-4v4"/><rect x="16" y="11" width="6" height="10" rx="1.5" fill="var(--surface,white)"/><path d="M18 18h2"/>',
    'license': '<rect x="4" y="3" width="16" height="18" rx="2"/><path d="M8 7h8M8 11h4m-2 5 2 2 4-4"/>',
    'maintenance': '<circle cx="12" cy="12" r="3"/><path d="M10 3h4l.6 2.5 2 .9 2.3-1.3 2 3.5-1.9 1.9v2.9l1.9 1.9-2 3.5-2.3-1.3-2 .9L14 21h-4l-.6-2.6-2-.9-2.3 1.3-2-3.5L5 13.4v-2.8L3.1 8.7l2-3.5 2.3 1.3 2-.9Z"/>',
    'lifecycle': '<circle cx="8" cy="6" r="3"/><path d="M2 20v-3a6 6 0 0 1 12 0v3M15 7h7m-2-2 2 2-2 2M22 14h-7m2-2-2 2 2 2"/>',
    'monitoring': '<rect x="2" y="4" width="20" height="15" rx="2"/><path d="M5 12h3l2-4 3 8 2-4h4M9 22h6"/>',
    'improvement': '<path d="M3 19h18M5 15l5-5 4 3 6-7m-5 0h5v5"/>',
    'integration': '<path d="M8 3v5m8-5v5M5 8h14v3a7 7 0 0 1-7 7 7 7 0 0 1-7-7V8Zm7 10v4"/>',
    'lock': '<rect x="5" y="10" width="14" height="11" rx="2"/><path d="M8 10V7a4 4 0 0 1 8 0v3m-4 4v3"/>',
    'key': '<circle cx="8" cy="8" r="5"/><path d="m12 12 9 9m-3-3 2-2m-5-1 2-2"/>',
    'service': '<rect x="3" y="4" width="18" height="7" rx="2"/><rect x="3" y="13" width="18" height="7" rx="2"/><path d="M7 7.5h.1M7 16.5h.1M11 7.5h6M11 16.5h6"/>',
}

@register.simple_tag
def icon(name):
    paths = ICONS.get(name, ICONS['monitor'])
    return format_html('<svg class="icon icon-{}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">{}</svg>', name if name in ICONS else 'monitor', mark_safe(paths))


@register.simple_tag
def os_icon(value):
    name = system_icon(value)
    if name == 'monitor':
        return icon(name)
    extension = 'png' if name == 'windows7' else 'svg'
    return format_html(
        '<img class="inventory-os-mark icon-{}" src="{}" width="20" height="20" alt="">',
        name, static(f'os-icons/{name}.{extension}'),
    )
