"""Create only the Gemini project's initial references and production brief."""
import json
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DESIGN = ROOT / 'design/gemini_fighter'
OUT = ROOT / 'output/gemini_fighter_v01'

def main():
    refs = DESIGN / 'references'
    refs.mkdir(parents=True, exist_ok=True)
    for source, name in [
        (Path('C:/Users/A/Desktop/fatfish_game/refs/ai_girl/gemini.jpg'), 'gemini_original.jpg'),
        (Path('C:/Users/A/AppData/Local/Temp/codex-clipboard-2c3d515b-97d4-4adb-bf0a-ab808189f12a.png'), 'gemini_turnaround.png'),
    ]:
        shutil.copy2(source, refs / name)
    target = DESIGN / 'patch.json'
    cfg = json.loads(target.read_text('utf-8'))
    cfg.update(title='女格斗家 · Gemini', master='gemini_master_0.png',
               standing_frames=[0, 3], graft_hands=False,
               grade={'contrast': 1.22, 'saturation': 1.32, 'clean_whites': True},
               ink=[32, 25, 68],
               sheet_style='clean cel shading, crisp dark violet outlines, consistent violet and lavender hair, dark navy fabric, pale lavender-white sleeves and boots, warm skin; no added cyan clothing blocks.')
    cfg['character'] = {
        'name': 'Gemini',
        'reference_image': str(refs / 'gemini_turnaround.png'),
        'original_reference': str(refs / 'gemini_original.jpg'),
        'identity': 'the exact same slender adult anime catgirl Gemini as the reference, long periwinkle-violet hair with pink-lavender ends, cat ears, two curled side hair buns, one ahoge, a gold-edged four-point iridescent star hairclip, heterochromatic pink and amber eyes, navy high collar sleeveless cropped bodice with pale star chest inset, detached very wide navy bell sleeves with pale lavender-white frilled cuffs and gold trim, short asymmetric navy and white ruffled skirt with gold trim, long split navy-violet coat tails with star charms, a thick fluffy violet cat tail rooted at her lower back behind the pelvis, a star thigh garter, white folded calf-high boots with navy toes and iridescent soles. Preserve the full silhouette and all large design elements; simplify only tiny chains, frills, and star interiors.',
        'hands_rule': 'Both hands are empty and bare. Do not invent gloves, books, or weapons. Keep fists and forearms visible outside the wide sleeves during combat.'
    }
    cfg['license_note'] = '用户提供的 Gemini 猫娘参考图和三视图；民间二创，原作者与授权未核实。Google/Gemini 标识仅用于个人自用补丁，不发布、不商用。'
    target.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), 'utf-8')
    (OUT / 'parts/raw').mkdir(parents=True, exist_ok=True)
    (OUT / 'parts/prompts').mkdir(parents=True, exist_ok=True)
    brief = {
        'requested_scope': ['136帧主骨架全部时装', 'buff动画立绘', '四转职觉醒切入与官方人物帧', '界面立绘', '配套技能光效'],
        'review_status': 'in_production', 'ingame_verified': False,
        'reference_difference': {
            'preserved': ['猫耳、双发髻与呆毛', '长紫发与粉紫发梢', '异色瞳', '星形发饰与胸饰', '露肩露腰上衣', '宽垂袖', '短裙与长后摆', '臀后粗蓬松猫尾', '白靴与虹彩鞋底'],
            'simplified': ['小尺寸下将细链、细金线、星饰内部和密集褶皱合并为清楚色块'],
            'changed': [], 'removed': []
        },
        'critical_actions': {'rest': [0, 3], 'combat_idle': [4, 8], 'walk': [9, 16], 'run': [17, 24]},
        'constraints': ['原版静止区域在最终游戏尺寸锁定并验证', '图像生成使用内置工具', '不启动游戏', '不安装或覆盖官方视频，先在工作台审核'],
    }
    (DESIGN / 'production_brief.json').write_text(json.dumps(brief, ensure_ascii=False, indent=2), 'utf-8')
    print(target)

if __name__ == '__main__':
    main()
