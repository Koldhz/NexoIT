from django import template
from django.utils.html import json_script

from panel.pc_components import CPU_CLOCKS, MODEL_SUGGESTIONS


register = template.Library()


@register.simple_tag
def processor_catalog():
    return json_script({'models': MODEL_SUGGESTIONS, 'clocks': CPU_CLOCKS}, 'pc-processor-catalog')
