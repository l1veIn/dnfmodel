"""BGM edit for the release video: the song with two beat-aligned jumps.
Plays beats 0->95, repeats 63->99 (a 32-beat phrase), then 3->end.
Writes audio/bgm_loop.wav and audio/beats.json (beat times of the edited track).
Needs audio/song.wav (ffmpeg -i iloveuso.m4a -ar 44100 -ac 2) and audio/orig_beats.json.
"""
import json
from pathlib import Path

import numpy as np
import soundfile as sf

AUDIO = Path(__file__).resolve().parents[2] / "output/release_video_v01/audio"
SECTIONS = [(0, 95), (63, 99), (3, None)]  # original beat index ranges, end exclusive (None = to the end of the song)
FADE = 0.03
NOISE = 1.95  # seconds of noise at the very end of the source clip


def main():
    song, sr = sf.read(AUDIO / "song.wav", dtype="float32")
    beats = json.loads((AUDIO / "orig_beats.json").read_text())
    fade = int(FADE * sr)
    out = np.zeros((0, song.shape[1]), np.float32)
    times, seams = [], []
    for n, (first, last) in enumerate(SECTIONS):
        start = int(beats[first] * sr)
        end = len(song) if last is None else int(beats[last] * sr)
        piece = song[start - (fade if n else 0):end + (fade if last is not None else 0)].copy()
        offset = len(out) / sr
        if n:
            ramp = np.sin(np.linspace(0, np.pi / 2, fade * 2, dtype=np.float32))[:, None]
            piece[:fade * 2] *= ramp
            out[-fade * 2:] *= ramp[::-1]
            out[-fade * 2:] += piece[:fade * 2]
            piece = piece[fade * 2:]
            offset = (len(out) - fade) / sr
            seams.append(offset)
        times += [offset + beats[i] - beats[first] for i in range(first, len(beats) if last is None else last)]
        out = np.concatenate([out, piece])
    # The clip ends on ~2 s of rising noise that is cut off: mirror it so it swells and dies away (teaser tail).
    noise_start = len(out) / sr - NOISE
    tail = out[-int(NOISE * sr):][::-1].copy()
    tail *= (np.linspace(1, 0, len(tail), dtype=np.float32) ** 1.3)[:, None]
    ramp = np.linspace(0, 1, fade, dtype=np.float32)[:, None]
    out[-fade:] = out[-fade:] * (1 - ramp) + tail[:fade] * ramp
    out = np.concatenate([out, tail[fade:], np.zeros((int(0.6 * sr), out.shape[1]), np.float32)])
    mono = np.abs(out[int(noise_start * sr):]).mean(1)
    step = sr // 50
    envelope = [float(np.sqrt((mono[i:i + step] ** 2).mean())) for i in range(0, len(mono) - step, step)]
    sf.write(AUDIO / "bgm_loop.wav", out, sr)
    (AUDIO / "beats.json").write_text(json.dumps(dict(sr=sr, duration=len(out) / sr, beats=times, seams=seams, sections=SECTIONS,
                                                      noise_start=noise_start, noise_envelope_50hz=envelope)))
    print("duration", len(out) / sr, "beats", len(times), "seams", seams, "peak", float(np.abs(out).max()))


if __name__ == "__main__":
    main()
