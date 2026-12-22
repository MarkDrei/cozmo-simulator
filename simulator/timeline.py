"""

Timelines: what the simulated robot does, frame by frame at 30 fps, serialised for the browser.

A Timeline is built either from an animation clip or by a SimRobot that runs a sequence script. The browser
plays it back: display, head, lift, backpack lights and wheel speeds per frame, plus sound cues.

"""

from __future__ import annotations

import base64
import math
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import numpy as np
from PIL import Image

from pycozmo import anim_encoder, anim_renderer, procedural_face, robot
from pycozmo.expressions import expressions


FPS = robot.FRAME_RATE
FRAME_MS = 1000.0 / FPS
TRACK_WIDTH_MM = robot.TRACK_WIDTH.mm

NEUTRAL_PARAMS = np.array(procedural_face.ProceduralFace().params, dtype=np.float64)


def expression_names() -> list[str]:
    return [name for name in expressions.__all__ if name != "Neutral"]


def expression_params(name: str) -> np.ndarray:
    cls = getattr(expressions, name, None)
    if cls is None or name not in expressions.__all__:
        raise KeyError(name)
    return np.array(cls().params, dtype=np.float64)


def render_face(params: np.ndarray) -> Image.Image:
    """ Render procedural face parameters; rounding lets nearly equal faces share a cache entry. """
    return anim_renderer.render_face_params(tuple(float(p) for p in np.round(params, 4)))


def body_motion_to_wheels(speed: float, radius: float | str) -> tuple[float, float]:
    """ Wheel speeds in mm/s for an animation body motion keyframe. """
    if radius == "STRAIGHT":
        return float(speed), float(speed)
    if radius == "TURN_IN_PLACE":
        # Speed is the turn rate in deg/s, positive is counter-clockwise.
        v = math.radians(float(speed)) * TRACK_WIDTH_MM / 2.0
        return -v, v
    assert isinstance(radius, float)
    # Speed is the speed of the robot center along a curve with the given radius (positive turns left).
    if radius == 0.0:
        return float(speed), float(speed)
    omega = float(speed) / radius
    return float(speed) - omega * TRACK_WIDTH_MM / 2.0, float(speed) + omega * TRACK_WIDTH_MM / 2.0


@dataclass
class Frame:
    face: int
    head: float
    lift: float
    lights: tuple[str, ...]
    wheels: tuple[float, float]


@dataclass
class Timeline:
    """ Frames plus a table of distinct face images (packed 128x32 bitmaps, as sent to the robot). """
    name: str
    frames: list[Frame] = field(default_factory=list)
    faces: list[bytes] = field(default_factory=list)
    face_index: dict[bytes, int] = field(default_factory=dict)
    # (time in ms, text) shown as captions, e.g. the step of a sequence or a played sound.
    cues: list[tuple[float, str]] = field(default_factory=list)
    # (time in ms, clip name) for clips with sound, so audio can be fetched per clip.
    audio: list[tuple[float, str]] = field(default_factory=list)

    def add_face(self, im: Image.Image) -> int:
        # Even lines only: the robot shows 128x32 and draws it on every other display row.
        packed = np.packbits(np.array(im.convert("1"), dtype=bool)[::2]).tobytes()
        idx = self.face_index.get(packed)
        if idx is None:
            idx = len(self.faces)
            self.faces.append(packed)
            self.face_index[packed] = idx
        return idx

    @property
    def duration_ms(self) -> float:
        return len(self.frames) * FRAME_MS

    def to_json(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "fps": FPS,
            "duration_ms": round(self.duration_ms),
            "faces": [base64.b64encode(f).decode("ascii") for f in self.faces],
            "frames": [[f.face, round(f.head, 1), round(f.lift, 1), list(f.lights),
                        round(f.wheels[0], 1), round(f.wheels[1], 1)] for f in self.frames],
            "cues": [[round(t), text] for t, text in self.cues],
            "audio": [[round(t), name] for t, name in self.audio],
        }


def _hex(rgb: tuple[int, int, int]) -> str:
    return "#{:02x}{:02x}{:02x}".format(*rgb)


OFF = ("#000000",) * 5


class SimRobot:
    """
    Simulated robot for sequence scripts. Commands append frames to a timeline; each blocks for its duration,
    like a script that waits for the real robot. Names follow pycozmo.Client where possible.
    """

    def __init__(self, clip_lookup: Callable[[str], anim_encoder.AnimClip | None],
                 group_lookup: Callable[[str], str | None] | None = None,
                 face_anim_dir: str | None = None,
                 name: str = "sequence") -> None:
        self.timeline = Timeline(name)
        self._clip_lookup = clip_lookup
        self._group_lookup = group_lookup
        self._face_anim_dir = face_anim_dir
        self.face_params = NEUTRAL_PARAMS.copy()
        self.head = 0.0
        self.lift = robot.MIN_LIFT_HEIGHT.mm
        self.lights: tuple[str, ...] = OFF
        self._face_idx = self.timeline.add_face(render_face(self.face_params))

    # --- Helpers ---

    @property
    def time_ms(self) -> float:
        return self.timeline.duration_ms

    def _emit(self, wheels: tuple[float, float] = (0.0, 0.0)) -> None:
        self.timeline.frames.append(Frame(self._face_idx, self.head, self.lift, self.lights, wheels))

    def _frames(self, seconds: float) -> int:
        return max(1, int(round(seconds * FPS)))

    def caption(self, text: str) -> None:
        """ Show a caption in the simulator at the current time. """
        self.timeline.cues.append((self.time_ms, text))

    # --- Commands ---

    def wait(self, seconds: float) -> None:
        for _ in range(self._frames(seconds)):
            self._emit()

    def set_head_angle(self, angle: float, duration: float = 0.5) -> None:
        """ Move the head to angle (radians, -0.44..0.78) within duration seconds. """
        target = min(max(math.degrees(angle), robot.MIN_HEAD_ANGLE.degrees), robot.MAX_HEAD_ANGLE.degrees)
        start, n = self.head, self._frames(duration)
        for i in range(1, n + 1):
            self.head = start + (target - start) * i / n
            self._emit()

    def set_lift_height(self, height: float, duration: float = 0.5) -> None:
        """ Move the lift to height (mm, 32..92) within duration seconds. """
        target = min(max(height, robot.MIN_LIFT_HEIGHT.mm), robot.MAX_LIFT_HEIGHT.mm)
        start, n = self.lift, self._frames(duration)
        for i in range(1, n + 1):
            self.lift = start + (target - start) * i / n
            self._emit()

    def drive_wheels(self, lwheel_speed: float, rwheel_speed: float, duration: float = 1.0) -> None:
        """ Drive with wheel speeds in mm/s for duration seconds. """
        for _ in range(self._frames(duration)):
            self._emit((float(lwheel_speed), float(rwheel_speed)))

    def drive_straight(self, distance_mm: float, speed: float = 50.0) -> None:
        speed = abs(speed) if distance_mm >= 0 else -abs(speed)
        self.drive_wheels(speed, speed, abs(distance_mm / speed) if speed else 0.0)

    def turn_in_place(self, angle_deg: float, speed_dps: float = 90.0) -> None:
        """ Turn by angle_deg (positive is counter-clockwise). """
        v = math.radians(abs(speed_dps)) * TRACK_WIDTH_MM / 2.0
        v = v if angle_deg >= 0 else -v
        self.drive_wheels(-v, v, abs(angle_deg / speed_dps) if speed_dps else 0.0)

    def set_backpack_lights(self, color: tuple[int, int, int] | str | None) -> None:
        """ Set all backpack lights to an RGB tuple or '#rrggbb'; None switches them off. """
        if color is None:
            self.lights = OFF
        else:
            hex_color = color if isinstance(color, str) else _hex(color)
            self.lights = (hex_color,) * 5

    def show_expression(self, name: str, duration: float = 1.0, transition: float = 0.3) -> None:
        """ Blend the face into a facial expression (see pycozmo.expressions) and hold it. """
        target = NEUTRAL_PARAMS if name == "Neutral" else expression_params(name)
        start, n = self.face_params, self._frames(transition)
        for i in range(1, n + 1):
            params = start + (target - start) * i / n
            self._face_idx = self.timeline.add_face(render_face(params))
            self._emit()
        self.face_params = target.copy()
        self.wait(duration)

    def play_anim(self, name: str) -> None:
        """ Play a stock animation clip by name. """
        clip = self._clip_lookup(name)
        if clip is None:
            raise ValueError(f"Unknown animation '{name}'.")
        self.timeline.cues.append((self.time_ms, name))
        if any(isinstance(kf, anim_encoder.AnimRobotAudio) for kf in clip.keyframes):
            self.timeline.audio.append((self.time_ms, name))
        renderer = anim_renderer.ClipRenderer(clip, face_anim_dir=self._face_anim_dir)
        state = None
        for state in renderer:
            self._face_idx = self.timeline.add_face(state.face)
            self.head = state.head_angle_deg
            self.lift = state.lift_height_mm
            self.lights = tuple(_hex(c) for c in state.backpack)
            wheels = body_motion_to_wheels(*state.body_motion) if state.body_motion else (0.0, 0.0)
            self._emit(wheels)
        # Keep the last procedural face so following commands blend from it.
        procedural = [kf for kf in clip.keyframes if isinstance(kf, anim_encoder.AnimProceduralFace)]
        if procedural:
            last = max(procedural, key=lambda kf: kf.trigger_time_ms)
            self.face_params = np.array([last.center_x, last.center_y, last.scale_x, last.scale_y, last.angle] +
                                        last.left_eye + last.right_eye, dtype=np.float64)
        self.lights = OFF

    def play_anim_group(self, name: str) -> str:
        """ Play a random member of an animation group (e.g. 'MajorWin'); returns the clip name. """
        if self._group_lookup is None:
            raise ValueError("Animation groups not available.")
        clip_name = self._group_lookup(name)
        if clip_name is None:
            raise ValueError(f"Unknown animation group '{name}'.")
        self.play_anim(clip_name)
        return clip_name


def clip_timeline(clip: anim_encoder.AnimClip, face_anim_dir: str | None = None) -> Timeline:
    sim = SimRobot(lambda name: clip if name == clip.name else None, face_anim_dir=face_anim_dir, name=clip.name)
    sim.timeline.frames.clear()
    sim.timeline.cues.clear()
    sim.play_anim(clip.name)
    return sim.timeline


def expression_timeline(name: str) -> Timeline:
    sim = SimRobot(lambda _: None, name=name)
    sim.wait(0.2)
    sim.show_expression(name, duration=1.5)
    sim.show_expression("Neutral", duration=0.3)
    return sim.timeline
