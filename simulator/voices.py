"""

Voice recordings for sequence scripts: 16-bit WAV files in the voices/ directory of the extra content.

"""

from __future__ import annotations

import json
import pathlib
import random
import re
import wave

import numpy as np

from .timeline import FPS


class Voices:
    """ Recordings by ID, the path below the directory without .wav, and what they say (texts.json: ID -> text). """

    def __init__(self, directory: pathlib.Path | None = None) -> None:
        self.files: dict[str, pathlib.Path] = {}
        self.texts: dict[str, str] = {}
        if directory is None or not directory.is_dir():
            return
        for fspec in sorted(directory.rglob("*.wav")):
            self.files[fspec.relative_to(directory).with_suffix("").as_posix()] = fspec
        texts = directory / "texts.json"
        if texts.is_file():
            self.texts = json.loads(texts.read_text(encoding="utf-8"))

    def choose(self, name: str, rng: random.Random) -> str:
        """ The recording with this ID, or a random one of its numbered variants (hello -> hello-1, hello-2). """
        if name in self.files:
            return name
        variants = [vid for vid in self.files if re.fullmatch(re.escape(name) + r"-\d+", vid)]
        if not variants:
            raise ValueError(f"No voice recording '{name}'.")
        return rng.choice(variants)

    def level(self, vid: str) -> np.ndarray:
        """ Smoothed loudness (0..1) of a recording, one value per frame. """
        with wave.open(str(self.files[vid]), "rb") as w:
            if w.getsampwidth() != 2:
                raise ValueError(f"Voice recording '{vid}' is not a 16-bit WAV file.")
            rate = w.getframerate()
            samples = np.frombuffer(w.readframes(w.getnframes()), dtype="<i2")
            mono = samples.reshape(-1, w.getnchannels()).mean(axis=1)
        return loudness(mono, rate)


def loudness(samples: np.ndarray, rate: int) -> np.ndarray:
    """ Smoothed loudness (0..1) of a sound, one value per frame. """
    num_frames = max(1, -(-len(samples) * FPS // rate))
    edges = np.arange(num_frames + 1) * rate // FPS
    rms = np.array([np.sqrt(np.mean(chunk ** 2)) if len(chunk) else 0.0
                    for chunk in (samples[a:b] for a, b in zip(edges, edges[1:]))])
    loud = np.percentile(rms, 95)
    if loud <= 0:
        return np.zeros(num_frames)
    level: np.ndarray = np.convolve(np.clip(rms / loud, 0, 1), [.25, .5, .25])[1:-1]
    return level
