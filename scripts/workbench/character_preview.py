"""Opt-in, read-only weapon overlays for a character's review board.

No fitting, hand detection, grafting, generation or game writes. All source
weapon layers stay at their original IMG coordinates. A project without this
configuration retains the existing single-weapon review behavior.
Set keep_thin_weapon_layers to false to reproduce the older preview that
discarded single-row and single-column layers along with empty placeholders.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from PIL import Image, ImageChops


class CharacterPreview:
    def __init__(self, path, patch, source):
        self.P, self.source = patch, source
        raw = path.read_bytes()
        spec = json.loads(raw)
        if spec.get('schema') != 1:
            raise ValueError('Unsupported character preview configuration')
        # The preview algorithm is part of the disk atlas cache key, even when
        # an existing project's JSON did not explicitly set the new default.
        self.signature = hashlib.sha256(b'character-preview:2\0' + raw).hexdigest()[:16]
        self.default = spec['default_weapon']
        self.keep_thin_layers = spec.get('keep_thin_weapon_layers', True)
        self.overlay_only = spec.get('overlay_only') is True
        if not isinstance(self.keep_thin_layers, bool):
            raise ValueError('keep_thin_weapon_layers must be a boolean')
        self.middle_after = spec.get('native_weapon_x_after_layer')
        self.weapons = {row['kind']: row for row in spec['weapons']}
        if self.default not in self.weapons or not self.weapons:
            raise ValueError('Missing preview default weapon')
        for kind, row in self.weapons.items():
            count = len(row.get('layers', []))
            if not kind.isidentifier() or not (1 <= count <= 16 if self.overlay_only else count == 2):
                raise ValueError('Each configured weapon needs its two real IMG layers')
            if any(not layer.isidentifier() for layer in row['layers']):
                raise ValueError('Invalid weapon IMG stem')
            if 'middle_layer' in row and (not row['middle_layer'].isidentifier()
                                           or self.middle_after not in patch.order):
                raise ValueError('Invalid middle weapon IMG or insertion layer')
        self.after_layer = spec['native_weapon_b_after_layer']
        if self.after_layer is not None and self.after_layer not in patch.order:
            raise ValueError('Native weapon insertion layer is missing')
        self.label = spec.get('label', '原版武器')
        self.note = spec['note']
        # layers name the exact equipment images, so an issue can record which item was shown, not only its kind.
        self.options = [{'id': key, 'label': row['label'], 'layers': list(row.get('layers', []))} for key, row in self.weapons.items()]
        self.trial = spec.get('foreground_trial')
        self.foreground = {}
        if self.trial:
            for frame, rect in self.trial['rects'].items():
                if not (len(rect) == 4 and all(type(v) is int for v in rect)
                        and 0 <= rect[0] < rect[2] <= patch.canvas
                        and 0 <= rect[1] < rect[3] <= patch.canvas):
                    raise ValueError('Invalid foreground trial rectangle')
                self.foreground[int(frame)] = tuple(rect)

    def normalize(self, value):
        if value in (False, None, '', '0', 'none'):
            return None
        if value in (True, '1'):
            return self.default
        if self.trial and isinstance(value, str) and value.endswith(':split') and value[:-6] in self.weapons:
            return value  # Preserve layer mode in the worker's atlas cache key.
        if value not in self.weapons:
            raise ValueError(f'Unknown preview weapon: {value}')
        return value

    def weapon_layer(self, kind, layer, frame):
        archive = self.source.weapon_archive(kind, layer)
        if self.keep_thin_layers:
            # Some visible blade edges occupy just one scanline. Preserve them
            # without changing the shared costume/pose filtering in source.place.
            info = archive.resolve(frame)
            if min(info['width'], info['height']) == 1:
                world = Image.new('RGBA', (self.P.canvas, self.P.canvas))
                sprite = archive.image(frame).convert('RGBA')
                if sprite.getchannel('A').getbbox():
                    world.alpha_composite(sprite, (info['x'], info['y']))
                return world
        return self.source.place(archive, frame)

    def compose(self, image, frame, side, value):
        kind = self.normalize(value)
        if kind is None:
            return image
        kind, _, mode = kind.partition(':')
        if self.overlay_only:
            # Reference lettering for the generic rig: g behind the body, d/b
            # among the base costume, then e/a/c. Per-character presets take priority.
            layers = self.weapons[kind]["layers"]
            world = Image.new("RGBA", image.size)
            def add(letters):
                for layer in layers:
                    if layer.rstrip("0123456789")[-1] in letters:
                        world.alpha_composite(self.weapon_layer(kind, layer, frame))
            add("g")
            if side == "native":
                mask = image.getchannel('A')
                pending = ["d", "b"]
                for layer in self.P.order:
                    if layer != self.P.body and pending:
                        if pending[0] == "d":
                            add(pending.pop(0))
                        if not re.search(r"/(?:\w+_)?(?:face\d+b|hair\d+d|coat\d+d)$", layer):
                            add(pending.pop(0))
                    avatar = self.source.layer_world(layer, frame).copy()
                    avatar.putalpha(ImageChops.multiply(avatar.getchannel('A'), mask))
                    world.alpha_composite(avatar)
                add(pending)
            else:
                world.alpha_composite(image)
                add("db")
            add("acefhijklmnopqrstuvwxyz")
            return world
        before, after = self.weapons[kind]['layers']
        middle = self.weapons[kind].get('middle_layer')
        if self.after_layer is None and side in ('native', 'new'):
            # This weapon's rear layer sits behind the entire avatar on both sides.
            world = self.weapon_layer(kind, before, frame).copy()
            world.alpha_composite(image)
            if middle:
                world.alpha_composite(self.weapon_layer(kind, middle, frame))
            world.alpha_composite(self.weapon_layer(kind, after, frame))
            return world
        if side == 'native':
            # Preserve the already exported/de-streaked avatar support while
            # reconstructing its actual layer order around native weapon b.
            support = image.getchannel('A')
            world = Image.new('RGBA', image.size)
            for layer in self.P.order:
                avatar = self.source.layer_world(layer, frame).copy()
                avatar.putalpha(ImageChops.multiply(avatar.getchannel('A'), support))
                world.alpha_composite(avatar)
                if layer == self.after_layer:
                    world.alpha_composite(self.weapon_layer(kind, before, frame))
                if middle and layer == self.middle_after:
                    world.alpha_composite(self.weapon_layer(kind, middle, frame))
            world.alpha_composite(self.weapon_layer(kind, after, frame))
            return world
        if side != 'new':
            raise ValueError('Invalid character preview side')
        world = image.copy()
        # Preview a separate clothing layer. Split the sprite itself before
        # drawing b, then return the exact foreground pixels below a.
        rect = self.foreground.get(frame) if mode == 'split' else None
        if rect:
            world.paste((0, 0, 0, 0), rect)
        world.alpha_composite(self.weapon_layer(kind, before, frame))
        if middle:
            world.alpha_composite(self.weapon_layer(kind, middle, frame))
        if rect:
            world.alpha_composite(image.crop(rect), rect[:2])
        world.alpha_composite(self.weapon_layer(kind, after, frame))
        return world

    def box(self, frames, native, new, padding=6):
        boxes = []
        for frame in frames:
            boxes.extend([native(frame).getbbox(), new(frame).getbbox()])
            for kind, row in self.weapons.items():
                boxes.extend(self.weapon_layer(kind, layer, frame).getbbox() for layer in row['layers'])
                if row.get('middle_layer'):
                    boxes.append(self.weapon_layer(kind, row['middle_layer'], frame).getbbox())
        boxes = [b for b in boxes if b is not None]
        if not boxes:
            raise ValueError('Empty character review unit')
        return [max(0, min(b[0] for b in boxes) - padding), max(0, min(b[1] for b in boxes) - padding),
                min(self.P.canvas, max(b[2] for b in boxes) + padding), min(self.P.canvas, max(b[3] for b in boxes) + padding)]


def load(ident, root, patch, source):
    path = Path(root) / 'design' / ident / 'workbench/character_preview.json'
    return CharacterPreview(path, patch, source) if path.is_file() else None
