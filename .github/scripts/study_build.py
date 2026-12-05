#!/usr/bin/env python3
"""Turns problem sets written for pico-studyapp into the files the VRChat world reads.

    python3 study_build.py study docs/study

Source (what a person or an AI writes), the format of pico-studyapp:
    study/<set name>/001/problem.json      three digits per problem
    study/<set name>/001/q1.png            pictures the problem names

Output (what the world downloads; it cannot build an address at run time, so every address is
fixed when the world is built: 50 sets, 1000 pictures):
    docs/study/index.txt       one line per set: S <slot> <stamp> <problems> <title>
    docs/study/set01.txt ...   the problems of the set in slot 1 ...
    docs/study/img/0001.png .. the pictures, 1024 pixels at most on the long side
    docs/study/images.txt      which source picture is in which picture slot (kept between runs)
    docs/study/report.txt      what was left out, and why

A set keeps its slot and a picture keeps its number between runs, so that the saved results of
the players stay with their set and unchanged pictures are not written again.
Lines are separated by "\n", fields by a tab; a line break inside a text is U+2028.
"""
import base64
import hashlib
import io
import json
import os
import re
import sys
import zlib

MAX_SETS = 50
MAX_IMAGES = 1000
MAX_PROBLEMS = 500      # per set; the number of a problem is 1..500 (its place in the saved results)
MAX_OPTIONS = 8         # buttons on the panel
MAX_PICTURES = 4        # pictures of one question
MAX_SIDE = 1024
LINE_BREAK = ' '


def clean(text):
    text = str(text).replace('\r\n', '\n').replace('\r', '\n').replace('\t', ' ').replace(LINE_BREAK, ' ')
    return text.strip('\n').replace('\n', LINE_BREAK)


class Skip(Exception):
    pass


class Images:
    """Picture slots: the same source picture (by its bytes) keeps its number."""

    def __init__(self, out_dir):
        self.dir = os.path.join(out_dir, 'img')
        self.list_path = os.path.join(out_dir, 'images.txt')
        self.old = {}       # hash -> slot
        self.used = {}      # hash -> slot, of this run
        if os.path.exists(self.list_path):
            for line in open(self.list_path, encoding='utf-8'):
                f = line.split()
                if len(f) == 2 and f[0].isdigit() and 1 <= int(f[0]) <= MAX_IMAGES:
                    if os.path.exists(self.path(int(f[0]))):
                        self.old[f[1]] = int(f[0])

    def path(self, slot):
        return os.path.join(self.dir, '%04d.png' % slot)

    def add(self, data):
        key = hashlib.sha256(data).hexdigest()[:32]
        if key in self.used:
            return self.used[key]
        if key in self.old:
            self.used[key] = self.old[key]
            return self.old[key]
        taken = set(self.used.values()) | set(self.old.values())
        slot = next((n for n in range(1, MAX_IMAGES + 1) if n not in taken), 0)
        if slot == 0:
            # slots of pictures that are not used any more are free only after this run
            taken = set(self.used.values())
            slot = next((n for n in range(1, MAX_IMAGES + 1) if n not in taken), 0)
            if slot == 0:
                raise Skip('no picture slot is left (%d at most)' % MAX_IMAGES)
            self.old = {k: v for k, v in self.old.items() if v != slot}
        try:
            from PIL import Image
            im = Image.open(io.BytesIO(data))
            im.load()
        except Exception as e:      # noqa: BLE001 - whatever the decoder says, the picture is unusable
            raise Skip('a picture cannot be read (%s)' % e)
        if im.mode not in ('RGB', 'RGBA'):
            im = im.convert('RGBA' if 'A' in im.getbands() or 'transparency' in im.info else 'RGB')
        if max(im.size) > MAX_SIDE:
            scale = MAX_SIDE / max(im.size)
            im = im.resize((max(1, round(im.size[0] * scale)), max(1, round(im.size[1] * scale))), Image.LANCZOS)
        os.makedirs(self.dir, exist_ok=True)
        im.save(self.path(slot), 'PNG', optimize=True)
        self.used[key] = slot
        return slot

    def finish(self):
        keep = set(self.used.values())
        if os.path.isdir(self.dir):
            for name in os.listdir(self.dir):
                m = re.fullmatch(r'(\d{4})\.png', name)
                if not m or int(m.group(1)) not in keep:
                    os.remove(os.path.join(self.dir, name))
        with open(self.list_path, 'w', encoding='utf-8', newline='\n') as f:
            for key, slot in sorted(self.used.items(), key=lambda kv: kv[1]):
                f.write('%04d %s\n' % (slot, key))


def picture_bytes(value, folder):
    value = str(value)
    if value.startswith('data:'):
        head, _, body = value.partition(',')
        if ';base64' not in head:
            raise Skip('an embedded picture is not base64')
        try:
            return base64.b64decode(body)
        except Exception:       # noqa: BLE001
            raise Skip('an embedded picture is broken')
    name = os.path.basename(value)
    path = os.path.join(folder, name)
    if not name or not os.path.isfile(path):
        raise Skip('the picture "%s" is not in the folder' % value)
    return open(path, 'rb').read()


def option_text(o):
    if isinstance(o, dict):
        if o.get('type') == 'image':
            raise Skip('a choice that is a picture is not supported in the world')
        o = o.get('content', '')
    text = clean(o)
    if not text:
        raise Skip('an empty choice')
    return text


def convert_problem(folder, images):
    """Returns the lines of one problem (without its P line) and its kind, or raises Skip."""
    try:
        p = json.load(open(os.path.join(folder, 'problem.json'), encoding='utf-8-sig'))
    except Exception as e:      # noqa: BLE001
        raise Skip('problem.json cannot be read (%s)' % e)
    if not isinstance(p, dict):
        raise Skip('problem.json is not an object')
    lines = []
    pictures = 0

    pages = p.get('questions')
    if not isinstance(pages, list) or not pages:
        # the older form: question / questionType
        q = p.get('question')
        if q is None:
            raise Skip('no question')
        pages = [{'type': 'image' if p.get('questionType') == 'image' else 'text', 'content': q}]
    texts = 0
    for page in pages:
        if not isinstance(page, dict):
            page = {'type': 'text', 'content': page}
        if page.get('type') == 'image':
            lines.append('I\t%d' % images.add(picture_bytes(page.get('content', ''), folder)))
            pictures += 1
        else:
            text = clean(page.get('content', ''))
            if text:
                lines.append('Q\t' + text)
                texts += 1
            if page.get('image'):
                lines.append('I\t%d' % images.add(picture_bytes(page['image'], folder)))
                pictures += 1
    if texts == 0 and pictures == 0:
        raise Skip('the question is empty')
    if pictures > MAX_PICTURES:
        raise Skip('more than %d pictures in the question' % MAX_PICTURES)

    order = p.get('problemType') == 'order'
    right = [option_text(o) for o in (p.get('items') if order else p.get('corrects')) or []]
    wrong = [option_text(o) for o in (p.get('dummies') if order else p.get('wrongs')) or []]
    if order:
        if len(right) < 2:
            raise Skip('an ordering problem needs two items or more')
        if len(right) + len(wrong) > MAX_OPTIONS:
            raise Skip('more than %d items (with the dummies)' % MAX_OPTIONS)
    else:
        if not right or not wrong:
            raise Skip('a choice problem needs a correct and a wrong choice')
        if len(right) > MAX_OPTIONS - 1:
            raise Skip('more than %d correct choices' % (MAX_OPTIONS - 1))
    lines += ['C\t' + t for t in right] + ['W\t' + t for t in wrong]

    ex = p.get('explanation')
    if p.get('explanationType') == 'image' and ex:
        lines.append('X\t%d' % images.add(picture_bytes(ex, folder)))
    elif ex and clean(ex):
        lines.append('E\t' + clean(ex))
    if p.get('explanationImage'):
        lines.append('X\t%d' % images.add(picture_bytes(p['explanationImage'], folder)))
    return lines, 'o' if order else 'c'


def old_slots(out_dir):
    slots = {}
    path = os.path.join(out_dir, 'index.txt')
    if os.path.exists(path):
        for line in open(path, encoding='utf-8'):
            f = line.rstrip('\n').split('\t')
            if len(f) >= 5 and f[0] == 'S' and f[1].isdigit():
                slots[f[4]] = int(f[1])
    return slots


def main():
    src, out = sys.argv[1], sys.argv[2]
    os.makedirs(out, exist_ok=True)
    report = []
    names = []
    if os.path.isdir(src):
        names = sorted(n for n in os.listdir(src)
                       if os.path.isdir(os.path.join(src, n)) and n != 'data' and not n.startswith('.'))
    known = old_slots(out)
    slots = {}
    for name in names:          # sets that were there keep their slot
        if known.get(name) and 1 <= known[name] <= MAX_SETS and known[name] not in slots.values():
            slots[name] = known[name]
    for name in names:
        if name in slots:
            continue
        free = next((n for n in range(1, MAX_SETS + 1) if n not in slots.values()), 0)
        if free == 0:
            report.append('%s: left out, no set slot is left (%d at most)' % (name, MAX_SETS))
            continue
        slots[name] = free

    images = Images(out)
    index = []
    for name in names:
        if name not in slots:
            continue
        title = clean(name).replace(LINE_BREAK, ' ')
        stamp = '%08x' % (zlib.crc32(name.encode('utf-8')) & 0xffffffff)
        body = []
        count = 0
        folder = os.path.join(src, name)
        for num in sorted(n for n in os.listdir(folder) if os.path.isdir(os.path.join(folder, n))):
            where = '%s/%s' % (name, num)
            if not re.fullmatch(r'\d{3}', num) or not 1 <= int(num) <= MAX_PROBLEMS:
                report.append('%s: left out, the folder of a problem is 001 to %03d' % (where, MAX_PROBLEMS))
                continue
            if not os.path.exists(os.path.join(folder, num, 'problem.json')):
                continue
            try:
                lines, kind = convert_problem(os.path.join(folder, num), images)
            except Skip as e:
                report.append('%s: left out, %s' % (where, e))
                continue
            body.append('P\t%d\t%s' % (int(num), kind))
            body += lines
            count += 1
        if count == 0:
            report.append('%s: left out, it has no usable problem' % name)
            del slots[name]
            continue
        with open(os.path.join(out, 'set%02d.txt' % slots[name]), 'w', encoding='utf-8', newline='\n') as f:
            f.write('study-set\t1\t%s\t%s\n' % (stamp, title))
            f.write('\n'.join(body) + '\n')
        index.append('S\t%d\t%s\t%d\t%s' % (slots[name], stamp, count, title))

    for n in range(1, MAX_SETS + 1):        # the world asks for a slot only when the index names it
        path = os.path.join(out, 'set%02d.txt' % n)
        if n not in slots.values() and os.path.exists(path):
            os.remove(path)
    images.finish()
    with open(os.path.join(out, 'index.txt'), 'w', encoding='utf-8', newline='\n') as f:
        f.write('study\t1\n' + ''.join(line + '\n' for line in index))
    with open(os.path.join(out, 'report.txt'), 'w', encoding='utf-8', newline='\n') as f:
        f.write('%d sets, %d pictures\n' % (len(index), len(images.used)))
        f.write(''.join(line + '\n' for line in report))
    print('%d sets, %d pictures, %d notes' % (len(index), len(images.used), len(report)))
    for line in report:
        print('  ' + line)


if __name__ == '__main__':
    main()
