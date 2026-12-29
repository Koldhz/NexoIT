"""Create the small, local icons used by the four internal dashboards."""
from pathlib import Path
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'static' / 'favicons'
OUT.mkdir(parents=True, exist_ok=True)
ICONS = {
    'panel': ('#4f46e5', '<rect x="12" y="14" width="40" height="29" rx="4" fill="white"/><rect x="16" y="18" width="32" height="21" rx="2" fill="#4f46e5"/><path d="M25 50h14M32 43v7" stroke="white" stroke-width="4" stroke-linecap="round"/><path d="m23 28 6 5 12-10" fill="none" stroke="#a5f3fc" stroke-width="4" stroke-linecap="round" stroke-linejoin="round"/>'),
    'correspondence': ('#027d91', '<rect x="11" y="17" width="42" height="31" rx="5" fill="white"/><path d="m14 21 18 14 18-14M14 44l12-11m24 11L38 33" fill="none" stroke="#027d91" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round"/>'),
    'support': ('#d97706', '<path d="M12 17h40v10a5 5 0 0 0 0 10v10H12V37a5 5 0 0 0 0-10z" fill="white"/><path d="M40 22v20" stroke="#fbbf24" stroke-width="3" stroke-dasharray="3 4"/><path d="M22 28a5 5 0 0 1 10 0c0 4-5 3-5 7" fill="none" stroke="#b45309" stroke-width="3.5" stroke-linecap="round"/><circle cx="27" cy="40" r="2" fill="#b45309"/>'),
    'monitoring': ('#15803d', '<path d="M10 33h11l6-16 10 31 6-15h11" fill="none" stroke="white" stroke-width="5" stroke-linecap="round" stroke-linejoin="round"/>'),
}

def raster(name, color):
    # Draw at 4x resolution, then downsample for clean small PNG and ICO fallbacks.
    im = Image.new('RGBA', (256, 256))
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((0, 0, 255, 255), radius=60, fill=color)
    def line(points, fill, width):
        d.line([(x*4, y*4) for x,y in points], fill=fill, width=width*4, joint='curve')
    if name == 'panel':
        d.rounded_rectangle((48,56,208,172),16,fill='white')
        d.rounded_rectangle((64,72,192,156),8,fill=color)
        line([(25,50),(39,50)],'white',4); line([(32,43),(32,50)],'white',4)
        line([(23,28),(29,33),(41,23)],'#a5f3fc',4)
    elif name == 'correspondence':
        d.rounded_rectangle((44,68,212,192),20,fill='white')
        for points in [[(14,21),(32,35),(50,21)],[(14,44),(26,33)],[(50,44),(38,33)]]:
            line(points,color,3)
    elif name == 'support':
        d.rectangle((48,68,208,188),fill='white')
        for x in (12,52): d.ellipse(((x-5)*4,108,(x+5)*4,148),fill=color)
        for y in (22,29,36): line([(40,y),(40,y+3)],'#fbbf24',3)
        d.arc((88,92,128,132),180,360,fill='#b45309',width=14)
        line([(32,28),(32,31),(27,34),(27,35)],'#b45309',3)
        d.ellipse((100,152,116,168),fill='#b45309')
    else:
        line([(10,33),(21,33),(27,17),(37,48),(43,33),(54,33)],'white',5)
    return im

if __name__ == '__main__':
    sheet = Image.new('RGB',(512,128),'#eef2f6')
    for i,(name,(color,body)) in enumerate(ICONS.items()):
        svg = f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64"><rect width="64" height="64" rx="15" fill="{color}"/>{body}</svg>\n'
        (OUT / f'{name}.svg').write_text(svg,encoding='utf-8')
        im = raster(name,color)
        for size in (16,32,180): im.resize((size,size),Image.Resampling.LANCZOS).save(OUT / f'{name}-{size}.png')
        im.save(OUT / f'{name}.ico',sizes=[(16,16),(32,32),(48,48)])
        sheet.paste(im.resize((96,96),Image.Resampling.LANCZOS),(i*128+16,16), im.resize((96,96),Image.Resampling.LANCZOS))
    (ROOT / 'static' / 'favicon.svg').write_bytes((OUT / 'panel.svg').read_bytes())
    sheet.save(OUT / 'preview.png')
