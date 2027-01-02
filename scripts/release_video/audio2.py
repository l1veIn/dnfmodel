"""BGM for the Gemini short: the song once through, faded out before the noise that ends the source clip.
Writes audio/bgm_gemini.wav and audio/beats_gemini.json (same beat times as audio/orig_beats.json)."""
import json
from pathlib import Path

import numpy as np
import soundfile as sf

AUDIO = Path(__file__).resolve().parents[2] / "output/release_video_v01/audio"
NOISE, FADE, TAIL = 1.95, 1.6, 0.5


def main():
    song, sr = sf.read(AUDIO / "song.wav", dtype="float32")
    beats = json.loads((AUDIO / "orig_beats.json").read_text())
    end = int((len(song) / sr - NOISE - 0.05) * sr)
    out = song[:end].copy()
    fade = int(FADE * sr)
    out[-fade:] *= (np.cos(np.linspace(0, np.pi / 2, fade, dtype=np.float32)) ** 2)[:, None]
    out = np.concatenate([out, np.zeros((int(TAIL * sr), out.shape[1]), np.float32)])
    sf.write(AUDIO / "bgm_gemini.wav", out, sr)
    (AUDIO / "beats_gemini.json").write_text(json.dumps(dict(sr=sr, duration=len(out) / sr, beats=beats, fade_start=end / sr - FADE)))
    print("duration", len(out) / sr, "beats", len(beats), "fade from", end / sr - FADE)


if __name__ == "__main__":
    main()
