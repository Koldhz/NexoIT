"""PNG generation with Python qrcode or a preserved, offline Node encoder."""
import importlib.util
import io
import json
import shutil
import subprocess
from functools import lru_cache
from pathlib import Path
from PIL import Image, ImageDraw


def available():
    return importlib.util.find_spec('qrcode') is not None or shutil.which('node') is not None


def render_sensitive_png(url):
    """Gera QR sem cache de processo: apropriado para segredos temporários."""
    if not url.isascii() or len(url) > 512:
        raise ValueError('QR input is too long or not ASCII')
    output = io.BytesIO()
    if importlib.util.find_spec('qrcode') is not None:
        import qrcode
        qrcode.make(url).save(output, format='PNG')
    else:
        node = shutil.which('node')
        if not node:
            raise RuntimeError('QR encoder unavailable')
        script = Path(__file__).resolve().parents[1] / 'scripts' / 'qr_matrix.js'
        result = subprocess.run([node, str(script)], input=url, text=True, capture_output=True, timeout=5, check=True)
        matrix = json.loads(result.stdout)
        size = len(matrix)
        if not 21 <= size <= 177 or any(len(row) != size or any(type(cell) is not bool for cell in row) for row in matrix):
            raise ValueError('Invalid QR matrix')
        image = Image.new('1', ((size+8)*6, (size+8)*6), 1)
        draw = ImageDraw.Draw(image)
        for row, cells in enumerate(matrix):
            for col, dark in enumerate(cells):
                if dark:
                    x, y = (col+4)*6, (row+4)*6
                    draw.rectangle((x, y, x+5, y+5), fill=0)
        image.save(output, format='PNG')
    return output.getvalue()


@lru_cache(maxsize=128)
def render_png(url):
    """Cache apenas para etiquetas de inventário e outros links não secretos."""
    return render_sensitive_png(url)
