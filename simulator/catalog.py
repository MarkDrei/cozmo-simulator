"""

Content catalog: stock animation clips, animation groups, facial expressions and sequence scripts.

Extra content that is not part of this repository, e.g. private sequence scripts and voice recordings, is loaded from
the directory SIM_CONTENT (default: simulator/ in the assets directory): *.py like in simulator/content, and voices/.

"""

from __future__ import annotations

import importlib
import io
import logging
import os
import pathlib
import pkgutil
import random
import re
import sys
import threading
import wave
from collections.abc import Sequence
from dataclasses import dataclass
from types import ModuleType
from typing import Any

import pycozmo
import numpy as np
from pycozmo import anim, anim_audio, anim_encoder, anim_renderer, audio
from pycozmo.audiokinetic.resolver import EventResolver

from . import content
from .live import LiveRobot, Session, Sessions, sound_track
from .timeline import SimRobot, Timeline, clip_timeline, expression_names, expression_timeline
from .voices import Voices


EXTRA_PACKAGE = "simulator_extra"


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
        self.sound_dir = pycozmo.util.get_cozmo_sound_dir()
        self.extra_dir = pathlib.Path(os.environ.get("SIM_CONTENT") or
                                      pycozmo.util.get_cozmo_asset_dir() / "simulator")
        self.voices = Voices()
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
        self.live: dict[str, ModuleType] = {}
        self.sessions = Sessions()
        self.reload_sequences()
        # Most sounds are WWise Vorbis, which needs the codebooks from "pycozmo_resources download".
        self.mixer: anim_audio.AnimAudioMixer | None = None
        if pycozmo.util.get_wwise_codebooks_path().exists():
            self.mixer = anim_audio.AnimAudioMixer(EventResolver.load(self.sound_dir))
        else:
            logger.warning("WWise Vorbis codebooks not found, sound is off. Run 'pycozmo_resources download'.")

    def reload_sequences(self) -> None:
        scripts = load_scripts(content)
        if self.extra_dir.is_dir():
            self.voices = Voices(self.extra_dir / "voices")
            scripts.update(load_scripts(extra_package(self.extra_dir)))
        self.sequences = {sid: m for sid, m in scripts.items() if hasattr(m, "run")}
        self.live = {sid: m for sid, m in scripts.items() if hasattr(m, "create")}

    def clip(self, name: str) -> anim_encoder.AnimClip | None:
        info = self.clips.get(name)
        if info is None:
            return None
        with self._lock:
            if name not in self._clip_cache:
                for clip in anim_encoder.AnimClips.from_fb_file(str(info.fspec)).clips:
                    self._clip_cache[clip.name] = clip
            return self._clip_cache.get(name)

    def group_member(self, name: str, rng: random.Random | None = None) -> str | None:
        group = self.groups.get(name)
        if group is None:
            return None
        members = [m for m in group.members if m.name in self.clips]
        if not members:
            return None
        weights = [max(m.weight, 0.0001) for m in members]
        return (rng or random.Random()).choices(members, weights=weights)[0].name

    def to_json(self) -> dict[str, Any]:
        return {
            "clips": [{"name": c.name, "duration_ms": c.duration_ms, "has_audio": c.has_audio,
                       "category": c.category, "file": c.fspec.name} for c in self.clips.values()],
            "groups": [{"name": name, "members": sorted({m.name for m in g.members if m.name in self.clips})}
                       for name, g in sorted(self.groups.items())],
            "expressions": expression_names(),
            "sequences": [describe(sid, m) for sid, m in sorted(self.sequences.items())],
            "live": [{**describe(sid, m), "inputs": getattr(m, "INPUTS", [])} for sid, m in sorted(self.live.items())],
            "audio": self.mixer is not None,
        }

    # --- Timelines ---

    def clip_timeline(self, name: str) -> Timeline | None:
        clip = self.clip(name)
        return clip_timeline(clip, self.face_anim_dir, self.sound_ms) if clip else None

    def expression_timeline(self, name: str) -> Timeline | None:
        return expression_timeline(name) if name in expression_names() or name == "Neutral" else None

    def group_timeline(self, name: str) -> Timeline | None:
        member = self.group_member(name)
        return self.clip_timeline(member) if member else None

    def sequence_timeline(self, sid: str, events: Sequence[tuple[float, str]] = (),
                          seed: int | None = None) -> Timeline | None:
        """ Run a sequence script. The same seed and events give the same timeline. """
        module = self.sequences.get(sid)
        if module is None:
            return None
        sim = self._sim_robot(getattr(module, "TITLE", sid), events, seed)
        module.run(sim)
        return sim.timeline

    def _sim_robot(self, name: str, events: Sequence[tuple[float, str]] = (), seed: int | None = None) -> SimRobot:
        sim = SimRobot(self.clip, lambda group: self.group_member(group, sim.rng), self.face_anim_dir, name=name,
                       sound_lookup=self.sound_ms, voices=self.voices, events=events, seed=seed)
        return sim

    # --- Live scripts ---

    def start_live(self, sid: str) -> str | None:
        """ Start a live script and return the key of its session. """
        module = self.live.get(sid)
        if module is None:
            return None
        return self.sessions.add(Session(module, LiveRobot(lambda: self._sim_robot(sid))))

    def live_audio(self, sid: str, name: str) -> bytes | None:
        """ WAV file of a sound that a live script makes itself. """
        module = self.live.get(sid)
        track = sound_track(module.sound(name)) if module is not None and hasattr(module, "sound") else None
        return to_wav(*track) if track else None

    # --- Audio ---

    def _mix(self, name: str, seed: int) -> np.ndarray | None:
        clip = self.clip(name)
        if clip is None or self.mixer is None:
            return None
        with self._lock:
            return self.mixer.mix(clip, seed=seed)

    def sound_ms(self, name: str, seed: int) -> float:
        """ Length of a clip's sound track, 0 without sound. """
        track = self._mix(name, seed)
        return len(track) * 1000.0 / audio.SAMPLE_RATE if track is not None and track.any() else 0.0

    def clip_audio(self, name: str, seed: int | None = None) -> bytes | None:
        """ WAV file with a clip's sound track, or None without sound. The seed repeats its random picks. """
        track = self._mix(name, random.randrange(1 << 30) if seed is None else seed)
        return to_wav(track, audio.SAMPLE_RATE) if track is not None else None

    def voice_audio(self, vid: str) -> bytes | None:
        """ WAV file of a voice recording. """
        fspec = self.voices.files.get(vid)
        return fspec.read_bytes() if fspec else None


def extra_package(directory: pathlib.Path) -> ModuleType:
    """ Make a directory importable as a package, so that its scripts can share modules. """
    package = ModuleType(EXTRA_PACKAGE)
    package.__path__ = [str(directory)]
    sys.modules[EXTRA_PACKAGE] = package
    return package


def describe(sid: str, module: ModuleType) -> dict[str, Any]:
    return {"id": sid, "title": getattr(module, "TITLE", sid), "description": getattr(module, "DESCRIPTION", ""),
            "category": getattr(module, "CATEGORY", "Beispiele")}


def load_scripts(package: ModuleType) -> dict[str, ModuleType]:
    """ Import (again) the modules of a package and return the scripts: those with run() or create(). """
    importlib.invalidate_caches()
    names = [f"{package.__name__}.{info.name}" for info in pkgutil.iter_modules(package.__path__)]
    for name in names:
        sys.modules.pop(name, None)
    scripts = {}
    for name in names:
        try:
            module = importlib.import_module(name)
        except Exception:   # one broken script must not take the simulator down
            logger.exception("Failed to load script %s.", name)
            continue
        if hasattr(module, "run") or hasattr(module, "create"):
            scripts[name.rpartition(".")[2]] = module
    return scripts


def to_wav(track: np.ndarray, sample_rate: int) -> bytes:
    """ Mono 16-bit WAV file from int16 samples. """
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(track.astype("<i2").tobytes())
    return buf.getvalue()
