"""Prepare an isolated Gemini v02 baseline; activation is a separate explicit step.

The baseline is a byte-for-byte copy, not a repaired release. Native PNG mtimes
are retained so the user's accepted action verdicts remain tied to their frames.
No game paths or NPK payloads are modified, and inherited extras are referenced.
"""
from __future__ import annotations

import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path
import shutil
import sys

ROOT = Path(__file__).resolve().parents[1]
DESIGN = ROOT / 'design/gemini_fighter'
OLD = ROOT / 'output/gemini_fighter_v01'
OUT = ROOT / 'output/gemini_fighter_v02'
STATE = DESIGN / 'revision_v02/integration'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def read(path):
    return json.loads(path.read_text('utf-8'))


def save(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', 'utf-8')


def copy_missing(source, target):
    target.parent.mkdir(parents=True, exist_ok=True)
    if not target.exists():
        shutil.copy2(source, target)
    return {'source': source.relative_to(ROOT).as_posix(),
            'target': target.relative_to(ROOT).as_posix(), 'source_sha256': sha(source),
            'initial_target_matches': sha(target) == sha(source),
            'source_mtime_ns': source.stat().st_mtime_ns,
            'target_mtime_ns': target.stat().st_mtime_ns}


def prepare():
    STATE.mkdir(parents=True, exist_ok=True)
    backup = STATE / 'v01_config_backup'
    if not (backup / 'patch.json').exists():
        cfg = read(DESIGN / 'patch.json')
        if cfg['version'] != 1 or cfg['out'] != 'gemini_fighter_v01':
            raise ValueError('Create the initial backup while the active config is still v01')
        for path in DESIGN.glob('*.json'):
            copy_missing(path, backup / path.name)
        for name in ('issues.jsonl', 'buff.json', 'assets.json'):
            copy_missing(DESIGN / 'workbench' / name, backup / 'workbench' / name)
    baseline_cfg = read(backup / 'patch.json')
    proposal = dict(baseline_cfg, version=2, out='gemini_fighter_v02')
    proposal['revision_base'] = 'output/gemini_fighter_v01'
    proposal['native_frames_authoritative'] = True
    proposal['revision_note'] = 'v02 user-review repair; inherited extras unchanged; do not rerun legacy area/head-warp pipeline.'
    save(STATE / 'patch_v02.proposed.json', proposal)
    receipt_path = OUT / 'revision_baseline.json'
    if receipt_path.exists():
        print(json.dumps({'prepared': True, 'already_exists': True, 'activated': False, 'baseline': str(receipt_path)}, ensure_ascii=False))
        return
    records = []
    for directory in ('native_frames', 'clips', 'parts'):
        for path in sorted((OLD / directory).rglob('*')):
            if path.is_file():
                records.append(copy_missing(path, OUT / directory / path.relative_to(OLD / directory)))
    actions = {}
    for clip in read(backup / 'clips.json')['clips']:
        actions.setdefault(clip.get('action', clip['name']), []).extend(range(clip['start'], clip['end'] + 1))
    verdicts = {}
    for line in (backup / 'workbench/issues.jsonl').read_text('utf-8').splitlines():
        event = json.loads(line)
        if event['op'] in ('pass', 'clear'):
            verdicts[event['unit']] = event
    accepted = []
    for action, event in verdicts.items():
        if event['op'] != 'pass':
            continue
        frames = actions[action]
        accepted.append({'action': action, 'frames': frames, 'user_frames_version': event['frames_version'],
                         'baseline_frames_version': int(max((OUT / f'native_frames/{f:04d}.png').stat().st_mtime for f in frames))})
    if any(a['user_frames_version'] != a['baseline_frames_version'] for a in accepted):
        raise ValueError('A copied accepted action lost the exact reviewed mtime version')
    sources = [OLD / 'A_Gemini_FFighter_v01.NPK', OLD / 'release_shared/A_AI_InterfacePortraits_v02.NPK',
               ROOT / 'output/gemini_extras_v01/manifest.json', ROOT / 'output/gemini_cutins_v01/manifest.json',
               DESIGN / 'buff_v01.json']
    inherited = [{'path': p.relative_to(ROOT).as_posix(), 'sha256': sha(p)} for p in sources]
    receipt = {'schema': 1, 'status': 'unmodified_baseline_not_repaired',
               'created_at': datetime.now().astimezone().isoformat(), 'config_activated': False,
               'source_version': 1, 'target_version': 2, 'copies': records,
               'accepted_actions_to_preserve': accepted, 'inherited_unchanged': inherited,
               'game_writes': False}
    save(receipt_path, receipt)
    print(json.dumps({'prepared': True, 'activated': False, 'files': len(records),
                      'accepted_actions': len(accepted), 'accepted_frames': sum(len(a['frames']) for a in accepted)}, ensure_ascii=False))


def activate():
    if not (OUT / 'revision_baseline.json').is_file():
        raise ValueError('Run --prepare first')
    original = STATE / 'v01_config_backup/patch.json'
    proposed = STATE / 'patch_v02.proposed.json'
    active = DESIGN / 'patch.json'
    current = read(active)
    if current.get('version') == 2 and current.get('out') == 'gemini_fighter_v02':
        print('Gemini v02 already active')
        return
    if sha(active) != sha(original):
        raise ValueError('Active patch config changed after backup; merge its changes into the proposal before activation')
    shutil.copy2(proposed, active)
    print('Activated Gemini v02 config; restart only its workbench renderer to load the new output directory.')


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    parser = argparse.ArgumentParser(description=__doc__)
    choice = parser.add_mutually_exclusive_group(required=True)
    choice.add_argument('--prepare', action='store_true')
    choice.add_argument('--activate', action='store_true')
    args = parser.parse_args()
    prepare() if args.prepare else activate()
