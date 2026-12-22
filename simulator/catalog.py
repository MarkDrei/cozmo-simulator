"""

Content catalog: stock animation clips, animation groups, facial expressions and sequence scripts.

"""

from __future__ import annotations

import importlib
import io
import logging
import pathlib
import pkgutil
import random
import re
import threading
import wave
from dataclasses import dataclass
from types import ModuleType
from typing import Any

import pycozmo
import numpy as np
from pycozmo import anim, anim_audio, anim_encoder, anim_renderer, audio
from pycozmo.audiokinetic.resolver import EventResolver

from . import content
from .timeline import SimRobot, Timeline, clip_timeline, expression_names, expression_timeline


logger = logging.getLogger(__name__)


@dataclass
class ClipInfo:
    name: str
    fspec: pathlib.Path
    duration_ms: int
    has_audio: bool
    category: str


def category_of(name: str) -> str:
    """ Category from a clip name, e.g. anim_bored_event_01 -> bored. """
    parts = re.sub(r"^(anim|id)_", "", name).split("_")
    return parts[0] if parts and parts[0] else "other"


class Catalog:

    def __init__(self) -> None:
        pycozmo.util.check_assets()
        self.anim_dir = pycozmo.util.get_cozmo_anim_dir()
        self.face_anim_dir = str(self.anim_dir.parent / "faceAnimations")
        self.sound_dir = pycozmo.util.get_cozmo_asset_dir() / "cozmo_resources" / "sound"
        self.clips: dict[str, ClipInfo] = {}
        self._clip_cache: dict[str, anim_encoder.AnimClip] = {}
        self._lock = threading.Lock()
        for fspec in sorted(self.anim_dir.glob("*.bin")):
            for clip in anim_encoder.AnimClips.from_fb_file(str(fspec)).clips:
                self.clips[clip.name] = ClipInfo(
                    clip.name, fspec, anim_renderer.clip_duration_ms(clip),
                    any(isinstance(kf, anim_encoder.AnimRobotAudio) for kf in clip.keyframes),
                    category_of(clip.name))
        self.groups = {name: group for name, group in
                       anim.load_animation_groups(str(pycozmo.util.get_cozmo_asset_dir())).items()
                       if any(m.name in self.clips for m in group.members)}
        self.sequences: dict[str, ModuleType] = {}
        self.reload_sequences()
        # Most sounds are WWise Vorbis, which needs the codebooks from "pycozmo_resources download".
        self.mixer: anim_audio.AnimAudioMixer | None = None
        if pycozmo.util.get_wwise_codebooks_path().exists():
            self.mixer = anim_audio.AnimAudioMixer(EventResolver.load(self.sound_dir))
        else:
            logger.warning("WWise Vorbis codebooks not found, sound is off. Run 'pycozmo_resources download'.")

    def reload_sequences(self) -> None:
        self.sequences = {}
        for info in pkgutil.iter_modules(content.__path__):
            module = importlib.reload(importlib.import_module(f"{content.__name__}.{info.name}"))
            if hasattr(module, "run"):
                self.sequences[info.name] = module

    def clip(self, name: str) -> anim_encoder.AnimClip | None:
        info = self.clips.get(name)
        if info is None:
            return None
        with self._lock:
            if name not in self._clip_cache:
                for clip in anim_encoder.AnimClips.from_fb_file(str(info.fspec)).clips:
                    self._clip_cache[clip.name] = clip
            return self._clip_cache.get(name)

    def group_member(self, name: str) -> str | None:
        group = self.groups.get(name)
        if group is None:
            return None
        members = [m for m in group.members if m.name in self.clips]
        if not members:
            return None
        return random.choices(members, weights=[max(m.weight, 0.0001) for m in members])[0].name

    def to_json(self) -> dict[str, Any]:
        return {
            "clips": [{"name": c.name, "duration_ms": c.duration_ms, "has_audio": c.has_audio,
                       "category": c.category, "file": c.fspec.name} for c in self.clips.values()],
            "groups": [{"name": name, "members": sorted({m.name for m in g.members if m.name in self.clips})}
                       for name, g in sorted(self.groups.items())],
            "expressions": expression_names(),
            "sequences": [{"id": sid, "title": getattr(m, "TITLE", sid), "description": getattr(m, "DESCRIPTION", "")}
                          for sid, m in sorted(self.sequences.items())],
            "audio": self.mixer is not None,
        }

    # --- Timelines ---

    def clip_timeline(self, name: str) -> Timeline | None:
        clip = self.clip(name)
        return clip_timeline(clip, self.face_anim_dir) if clip else None

    def expression_timeline(self, name: str) -> Timeline | None:
        return expression_timeline(name) if name in expression_names() or name == "Neutral" else None

    def group_timeline(self, name: str) -> Timeline | None:
        member = self.group_member(name)
        return self.clip_timeline(member) if member else None

    def sequence_timeline(self, sid: str) -> Timeline | None:
        module = self.sequences.get(sid)
        if module is None:
            return None
        sim = SimRobot(self.clip, self.group_member, self.face_anim_dir, name=getattr(module, "TITLE", sid))
        module.run(sim)
        return sim.timeline

    # --- Audio ---

    def clip_audio(self, name: str) -> bytes | None:
        """ WAV file with a clip's sound track, or None without sound. """
        clip = self.clip(name)
        if clip is None or self.mixer is None:
            return None
        with self._lock:
            track = self.mixer.mix(clip, seed=random.randrange(1 << 30))
        return to_wav(track, audio.SAMPLE_RATE)


def to_wav(track: np.ndarray, sample_rate: int) -> bytes:
    """ Mono 16-bit WAV file from int16 samples. """
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(track.astype("<i2").tobytes())
    return buf.getvalue()
