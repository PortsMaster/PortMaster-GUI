"""The layout check: what a theme's screens draw where, and what goes wrong at a screen size.

A render records what every region drew (shots.DrawnRecorder): each piece of text with the
scale it was drawn at, and each image. Here that becomes a list of problems:

  - clash: content of two regions of the same screen on top of each other (a popup over
    the screen below it is fine: that's another depth, and so is an image laid over another
    region in the very same box, a mask or a frame). The theme's own art (panels, backdrops,
    logos: a region showing an image file and nothing else) isn't content, and nor is a
    backdrop picture ("image-mode": "cover" and nothing else, like the Discover screen's).
  - off screen: content past the edge of the screen
  - outside its box: content past the edge of its own region's area
  - scaled text (a warning): text drawn smaller or bigger than its font size, because the
    box it's drawn to fit doesn't hold it at that size. Sometimes that's the plan: a button
    bar too long for a narrow screen shrinks to fit, keyboard keys fit their labels.
  - pointer clash (a warning): a list's pointer over another region's content. Pointer
    images keep their own size and are mostly see-through, so look at the screen.

The others are errors: something on the screen can't be read.

    python3 -I -m theme_server.layout <export folder>    (from serve.py --export)
"""
import json
import sys
from pathlib import Path

## A list's pointer image is mostly see-through padding, at its own size whatever the screen:
## next to text on a small screen it's often only the padding that overlaps.
WARNINGS = {"scaled text", "pointer clash"}

## Overlaps this small are anti-aliasing and rounding, not a clash.
SLACK = 3
TEXT_SCALE = (0.9, 1.1)


def _overlap(a, b):
    x1, y1 = max(a[0], b[0]), max(a[1], b[1])
    x2, y2 = min(a[0] + a[2], b[0] + b[2]), min(a[1] + a[3], b[1] + b[3])
    return (x2 - x1, y2 - y1) if x2 - x1 > SLACK and y2 - y1 > SLACK else None


def is_decoration(region):
    """A region that only draws the theme's own art (a panel, a backdrop, scanlines, a logo): its
    image is a file, not a {tag}, and it has no text, list or bar. It sits behind or over the
    content on purpose, so it can't clash. Screenshots ({port_info.image}) are content."""
    data = region.get('data') or {}
    image = data.get('image')
    if data.get('text') or data.get('bar') or data.get('list') or not isinstance(image, str) or image == "":
        return False

    ## A picture that fills its box as a backdrop ("cover"), with the screen's text over it on purpose.
    return "{" not in image or data.get('image-mode') == 'cover'


def content(region):
    """What a region draws that is content: everything, but a fixed image (a file, not a {tag})
    behind its own text, list or bar is its panel."""
    data = region.get('data') or {}
    image = data.get('image')
    own_art = isinstance(image, str) and image != "" and "{" not in image
    return [item for item in region['drawn'] if not (own_art and item[0] == 'image')]


def problems(regions, size):
    """[{'kind', 'regions', 'rect', 'text'}] for one rendered screen. regions: as a render
    reports them (shots.scene_regions); size: (width, height)."""
    found = []
    width, height = size
    shown = [region for region in regions if region.get('visible', True) and region.get('drawn') and not is_decoration(region)]

    for region in shown:
        for kind, x, y, w, h, scale in region['drawn']:
            if x < -SLACK or y < -SLACK or x + w > width + SLACK or y + h > height + SLACK:
                found.append({'kind': "off screen", 'regions': [region['name']], 'rect': [x, y, w, h],
                              'text': f"{region['name']}: its {kind} is past the edge of the screen"})

            rx, ry, rw, rh = region.get('rect', (x, y, w, h))
            if kind != 'pointer' and (x < rx - SLACK or y < ry - SLACK or x + w > rx + rw + SLACK or y + h > ry + rh + SLACK):
                found.append({'kind': "outside its box", 'regions': [region['name']], 'rect': [x, y, w, h],
                              'text': f"{region['name']}: its {kind} is drawn outside its area"})

            if kind == 'text' and not TEXT_SCALE[0] <= scale <= TEXT_SCALE[1]:
                found.append({'kind': "scaled text", 'regions': [region['name']], 'rect': [x, y, w, h],
                              'text': f"{region['name']}: text drawn at {scale:.0%} of its font size (its box doesn't fit it)"})

    for i, first in enumerate(shown):
        for second in shown[i + 1:]:
            if first.get('depth') != second.get('depth'):
                continue

            ## The same text twice (a shadow, an outline, two colors): layered on purpose.
            first_text = (first.get('data') or {}).get('text')
            if first_text and first_text == (second.get('data') or {}).get('text'):
                continue

            ## Two regions in the very same box, one of them drawing an image: a mask or frame
            ## laid over the other on purpose (rounded corners over a screenshot).
            same_box = first.get('rect') is not None and first.get('rect') == second.get('rect')

            clash = None
            for a in content(first):
                for b in content(second):
                    if same_box and 'image' in (a[0], b[0]):
                        continue
                    overlap = _overlap(a[1:5], b[1:5])
                    if overlap is not None and (clash is None or overlap[0] * overlap[1] > clash[1][0] * clash[1][1]):
                        clash = ((a, b), overlap)

            if clash is not None:
                (a, b), (w, h) = clash
                found.append({'kind': "pointer clash" if 'pointer' in (a[0], b[0]) else "clash", 'regions': [first['name'], second['name']],
                              'rect': [max(a[1], b[1]), max(a[2], b[2]), w, h],
                              'text': f"{first['name']}'s {a[0]} and {second['name']}'s {b[0]} overlap by {w}x{h}"})

    return found


def check_export(folder):
    """
    {(theme, resolution, scheme, lang, shot): problems} for every render in an export folder:
    the folders it's in, then the screen. (theme, resolution, scheme, layout, lang, shot) for an
    export with --layouts.
    """
    results = {}
    folder = Path(folder)
    for info_file in sorted(folder.rglob("*.json")):
        key = info_file.relative_to(folder).parts[:-1] + (info_file.stem, )
        if len(key) < 5:
            continue
        info = json.loads(info_file.read_text(encoding="utf-8"))
        width, height = (int(n) for n in key[1].split("x"))
        results[key] = problems(info.get('regions', []), (width, height))

    return results


def errors(found):
    return [problem for problem in found if problem['kind'] not in WARNINGS]


def main(argv):
    if len(argv) != 1:
        print(__doc__.strip().splitlines()[-1].strip())
        return 2

    results = check_export(argv[0])
    bad = {key: found for key, found in results.items() if found}
    for key, found in bad.items():
        print(" ".join(key) + ":")
        for problem in found:
            print(f"  {problem['kind']}: {problem['text']}")

    failed = [key for key, found in results.items() if errors(found)]
    print(f"{len(results)} screens: {len(failed)} with errors, {len(bad) - len(failed)} with warnings only")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
