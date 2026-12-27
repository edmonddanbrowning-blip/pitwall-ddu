"""Rasterize the original Pitwall mark for LVGL with only Python's standard library.

The same vector shapes feed the browser, hardware and desktop manager. Deliberately
no system fonts, external logo files or network dependencies. Coordinates are in
the 124 x 58 header space, with even-odd fill for counters in the lettering.
"""
import argparse
from array import array
import json
from math import ceil
from pathlib import Path
import re

HERE = Path(__file__).resolve().parent
WHITE = 'F6F8FF'


def shapes(theme):
    accent, high = theme['colors'][6:8]
    s1, s2, s3 = theme['stripes']
    # Sloping speed bars and a bent pit-lane ribbon, aligned on a 5:12 slope.
    yield s1, [[(19, 5), (49, 5), (46, 12), (16, 12)]]
    yield s2, [[(23, 15), (45, 15), (42, 22), (20, 22)]]
    yield s3, [[(28, 25), (41, 25), (38, 32), (25, 32)]]
    yield WHITE, [[(53, 5), (91, 5), (95, 9), (90, 21), (83, 25),
                   (60, 25), (56, 34), (41, 34), (48, 17), (77, 17),
                   (79, 12), (50, 12)]]
    yield accent, [[(99, 5), (108, 5), (100, 24), (91, 24)]]
    yield high, [[(89, 27), (98, 27), (95, 34), (86, 34)]]
    # PITWALL. Drawn as polygons so every platform uses the same glyphs.
    glyphs = [
        (4,  [[(0, 14), (0, 0), (13, 0), (16, 3), (16, 8), (13, 10), (5, 10), (5, 14)],
              [(5, 3), (11, 3), (11, 7), (5, 7)]]),
        (22, [[(0, 0), (5, 0), (5, 14), (0, 14)]]),
        (29, [[(0, 0), (16, 0), (16, 4), (11, 4), (11, 14), (5, 14), (5, 4), (0, 4)]]),
        (47, [[(0, 0), (5, 0), (6, 9), (9, 0), (14, 0), (16, 9), (18, 0),
               (23, 0), (19, 14), (13, 14), (11, 7), (8, 14), (2, 14)]]),
        (69, [[(0, 14), (7, 0), (13, 0), (19, 14), (13, 14), (12, 11), (7, 11), (5, 14)],
              [(8, 8), (11, 8), (10, 4)]]),
        (90, [[(0, 0), (5, 0), (5, 10), (14, 10), (14, 14), (0, 14)]]),
        (106, [[(0, 0), (5, 0), (5, 10), (14, 10), (14, 14), (0, 14)]])
    ]
    for offset, paths in glyphs:
        yield WHITE if offset < 47 else accent, [
            [(offset + x + (7 - y) / 4, y + 40) for x, y in path] for path in paths]


def svg(theme):
    lines = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 124 58" width="248" height="116">',
             '<title>Pitwall</title>']
    for color, paths in shapes(theme):
        d = ''.join('M' + ' '.join(f'{x:g},{y:g}' for x, y in path) + 'Z' for path in paths)
        lines.append(f'<path fill="#{color}" fill-rule="evenodd" d="{d}"/>')
    return '\n'.join([*lines, '</svg>', ''])


def raster(theme, width, height):
    # 4x supersampling. Fill each subpixel scan line in runs.
    ss = 4
    w, h = width * ss, height * ss
    palette = [theme['colors'][0]]
    pixels = bytearray(w * h)
    for color, paths in shapes(theme):
        palette.append(color)
        ink = bytes([len(palette) - 1])
        edges = []
        for path in paths:
            for (x0, y0), (x1, y1) in zip(path, path[1:] + path[:1]):
                if y1 != y0:
                    edges.append((x0, y0, y1, (x1 - x0) / (y1 - y0)))
        for row in range(h):
            y = (row + .5) * 58 / h
            xs = sorted(ceil((x0 + (y - y0) * slope) * w / 124 - .5)
                        for x0, y0, y1, slope in edges if (y0 <= y) != (y1 <= y))
            for a, b in zip(xs[::2], xs[1::2]):
                pixels[row*w+a:row*w+b] = ink * (b-a)
    rgb = [bytes.fromhex(color) for color in palette]
    def packed(r, g, b):
        return ((r >> 3) << 11) | ((g >> 2) << 5) | (b >> 3)
    solid = [packed(*c) for c in rgb]
    result = array('H')
    for y in range(0, h, ss):
        for x in range(0, w, ss):
            pos = y*w+x
            sample = (pixels[pos:pos+4] + pixels[pos+w:pos+w+4] +
                      pixels[pos+2*w:pos+2*w+4] + pixels[pos+3*w:pos+3*w+4])
            if sample.count(sample[0]) == 16:
                result.append(solid[sample[0]])
            else:
                result.append(packed(*((sum(rgb[i][k] for i in sample) + 8) // 16
                                       for k in range(3))))
    return result


def descriptor(name, theme, width, height):
    values = raster(theme, width, height)
    lines = [f'static const uint16_t {name}_data[] = {{']
    for start in range(0, len(values), 16):
        lines.append('    ' + ','.join(f'0x{v:04x}' for v in values[start:start+16]) + ',')
    lines += ['};', f'static const lv_image_dsc_t {name} = {{',
              '    .header = {.magic=LV_IMAGE_HEADER_MAGIC, .cf=LV_COLOR_FORMAT_RGB565,',
              f'               .w={width}, .h={height}, .stride={width*2}}},',
              f'    .data_size=sizeof({name}_data), .data=(const uint8_t *){name}_data',
              '};', '']
    return '\n'.join(lines)


def generate(target=None, mark=None):
    themes = json.loads((HERE / 'themes.json').read_text(encoding='utf-8'))
    ids = [t['id'] for t in themes]
    if not ids or ids[0] != 'redbull' or len(ids) != len(set(ids)):
        raise ValueError('Invalid theme IDs or default')
    if mark:
        mark.write_text(svg(themes[0]), encoding='utf-8', newline='\n')
    if not target:
        return
    parts = ['/* Generated by shared/themes/liveries.py. */', '#include "livery.h"', '']
    rows = []
    def colors(values):
        return '{' + ','.join('0x' + color for color in values) + '}'
    for t in themes:
        key, label = t['id'], t['team']
        if (not re.fullmatch('[a-z]+', key) or not re.fullmatch('[-A-Za-z0-9 ]+', label)
                or len(t['colors']) != 10 or len(t['stripes']) != 3
                or len(set(t['colors'][:9])) != 9
                or not all(re.fullmatch('[0-9A-F]{6}', color)
                           for color in t['colors'] + t['stripes'])):
            raise ValueError(f'Invalid theme {key}')
        for role, w, h in [('header', 124, 58), ('boot', 360, 168)]:
            parts.append(descriptor(f'{key}_{role}', t, w, h))
        rows.append(f'    {{"{key}","{label}",{colors(t["colors"])},{colors(t["stripes"])},'
                    f'&{key}_header,&{key}_boot}},')
    parts += ['const pit_livery_t pit_themes[] = {', *rows, '};',
              'const unsigned pit_theme_count = sizeof pit_themes / sizeof pit_themes[0];', '']
    data = '\n'.join(parts).encode('ascii')
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists() or target.read_bytes() != data:
        target.write_bytes(data)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--out', type=Path)
    parser.add_argument('--svg', type=Path)
    args = parser.parse_args()
    if not (args.out or args.svg):
        parser.error('Specify --out and/or --svg')
    generate(args.out, args.svg)
