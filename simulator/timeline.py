"""

Timelines: what the simulated robot does, frame by frame at 30 fps, serialised for the browser.

A Timeline is built either from an animation clip or by a SimRobot that runs a sequence script. The browser
plays it back: display, head, lift, backpack lights and wheel speeds per frame, plus sound cues.

Sequence scripts can wait for something to happen to the robot (wait_for). The browser offers these inputs as
buttons and requests the timeline again with what was pressed and when. Scripts take all random picks from the
robot's seeded generator, so the part before the input stays the same.

"""

from __future__ import annotations

import base64
import math
import random
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any
from urllib.parse import quote

import numpy as np
from PIL import Image

from pycozmo import anim_encoder, anim_renderer, procedural_face, robot
from pycozmo.expressions import expressions

if TYPE_CHECKING:
    from .voices import Voices


FPS = robot.FRAME_RATE
FRAME_MS = 1000.0 / FPS
TRACK_WIDTH_MM = robot.TRACK_WIDTH.mm

WHEEL_KEYFRAMES = (anim_encoder.AnimBodyMotion, anim_encoder.AnimRecordHeading,
                   anim_encoder.AnimTurnToRecordedHeading)
POSTURES = ("standing", "held", "shaken", "on_back")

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
    # (time in ms, URL path) of the sounds.
    # In live mode, None stops the sounds that are playing.
    audio: list[tuple[float, str | None]] = field(default_factory=list)
    # (start in ms, end in ms, {event: button label}) while the script waits for something to happen.
    inputs: list[tuple[float, float, dict[str, str]]] = field(default_factory=list)
    # (time in ms, posture) when somebody picks the robot up, turns it over, etc.
    postures: list[tuple[float, str]] = field(default_factory=list)

    def add_face(self, im: Image.Image) -> int:
        # Even lines only: the robot shows 128x32 and draws it on every other display row.
        return self.add_packed_face(np.packbits(np.array(im.convert("1"), dtype=bool)[::2]).tobytes())

    def add_packed_face(self, packed: bytes) -> int:
        idx = self.face_index.get(packed)
        if idx is None:
            idx = len(self.faces)
            self.faces.append(packed)
            self.face_index[packed] = idx
        return idx

    def set_posture(self, posture: str) -> None:
        """ From now on the robot is in one of the POSTURES. """
        if posture not in POSTURES:
            raise ValueError(f"Unknown posture '{posture}'.")
        self.postures.append((self.duration_ms, posture))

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
            "audio": [[round(t), url] for t, url in self.audio],
            "inputs": [[round(start), round(end), options] for start, end, options in self.inputs],
            "postures": [[round(t), posture] for t, posture in self.postures],
        }


def hex_color(rgb: tuple[int, int, int]) -> str:
    return "#{:02x}{:02x}{:02x}".format(*rgb)


OFF = ("#000000",) * 5


@dataclass
class VoiceCue:
    """
    From start (s) in a recording on: expression, head angle (degrees), light color, whether to wave, and a caption.
    """
    start: float
    face: str
    head: float
    color: tuple[int, int, int]
    wave: bool = False
    text: str = ""


@dataclass
class Speech:
    """ Something to say that is not a recording: where to get the sound, and its loudness (0..1) per frame. """
    url: str
    level: np.ndarray
    text: str = ""


class SimRobot:
    """
    Simulated robot for sequence scripts. Commands append frames to a timeline; each blocks for its duration,
    like a script that waits for the real robot. Names follow pycozmo.Client where possible.
    """

    def __init__(self, clip_lookup: Callable[[str], anim_encoder.AnimClip | None],
                 group_lookup: Callable[[str], str | None] | None = None,
                 face_anim_dir: str | None = None,
                 name: str = "sequence",
                 sound_lookup: Callable[[str, int], float] | None = None,
                 voices: Voices | None = None,
                 events: Sequence[tuple[float, str]] = (),
                 seed: int | None = None) -> None:
        """
        sound_lookup returns the length in ms of a clip's sound mixed with a seed, 0 without sound.
        events are the inputs for wait_for(), as (time in ms, event).
        """
        self.timeline = Timeline(name)
        self.rng = random.Random(seed)
        self._sound_lookup = sound_lookup
        self.voices = voices
        self._events = sorted(events)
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

    @property
    def time_s(self) -> float:
        return self.time_ms / 1000.0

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
            self.lights = (color if isinstance(color, str) else hex_color(color),) * 5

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

    def play_anim(self, name: str, wheels: bool = True) -> None:
        """
        Play a stock animation clip by name; wheels=False leaves out its driving. Like on the robot, it lasts until
        its sound ends.
        """
        clip = self._clip_lookup(name)
        if clip is None:
            raise ValueError(f"Unknown animation '{name}'.")
        start = len(self.timeline.frames)
        self.timeline.cues.append((self.time_ms, name))
        sound_ms = 0.0
        if self._sound_lookup and any(isinstance(kf, anim_encoder.AnimRobotAudio) for kf in clip.keyframes):
            seed = self.rng.randrange(1 << 30)
            sound_ms = self._sound_lookup(name, seed)
            if sound_ms:
                self.timeline.audio.append((self.time_ms, f"/api/clip/{quote(name, safe='')}/audio.wav?seed={seed}"))
        if not wheels:
            clip = anim_encoder.AnimClip(name, [kf for kf in clip.keyframes if not isinstance(kf, WHEEL_KEYFRAMES)])
        renderer = anim_renderer.ClipRenderer(clip, face_anim_dir=self._face_anim_dir)
        state = None
        for state in renderer:
            self._face_idx = self.timeline.add_face(state.face)
            self.head = state.head_angle_deg
            self.lift = state.lift_height_mm
            self.lights = tuple(hex_color(c) for c in state.backpack)
            self._emit(body_motion_to_wheels(*state.body_motion) if state.body_motion else (0.0, 0.0))
        # Keep the last procedural face so following commands blend from it.
        procedural = [kf for kf in clip.keyframes if isinstance(kf, anim_encoder.AnimProceduralFace)]
        if procedural:
            last = max(procedural, key=lambda kf: kf.trigger_time_ms)
            self.face_params = np.array([last.center_x, last.center_y, last.scale_x, last.scale_y, last.angle] +
                                        last.left_eye + last.right_eye, dtype=np.float64)
        self.lights = OFF
        while len(self.timeline.frames) - start < round(sound_ms / FRAME_MS):
            self._emit()

    # --- Voice ---

    def play_voice(self, name: str | Speech) -> float:
        """
        Start a voice recording (or a random numbered variant, see Voices.choose()) without moving, and return its
        length in seconds. The script goes on at once.
        """
        return len(self._start_voice(name)) / FPS

    def _start_voice(self, name: str | Speech) -> np.ndarray:
        if isinstance(name, Speech):
            self.timeline.audio.append((self.time_ms, name.url))
            if name.text:
                self.caption(name.text)
            return name.level
        if self.voices is None:
            raise ValueError("Voice recordings not available.")
        vid = self.voices.choose(name, self.rng)
        self.timeline.audio.append((self.time_ms, f"/api/voice/{quote(vid)}.wav"))
        if vid in self.voices.texts:
            self.caption(self.voices.texts[vid])
        return self.voices.level(vid)

    def say(self, name: str | Speech, face: str = "Neutral", head: float = 15.0,
            color: tuple[int, int, int] = (0, 255, 0), wave: bool = False,
            cues: Sequence[VoiceCue] | None = None) -> None:
        """
        Speak a voice recording: the eyes, the head (degrees) and the lights move with the voice. wave raises the
        lift briefly. cues change expression, head, color and wave during the recording.
        """
        cues = sorted(cues or [VoiceCue(0.0, face, head, color, wave)], key=lambda c: c.start)
        targets = [NEUTRAL_PARAMS if c.face == "Neutral" else expression_params(c.face) for c in cues]
        starts = [round(c.start * FPS) for c in cues]
        level = np.concatenate([self._start_voice(name), np.zeros(10)])
        params = NEUTRAL_PARAMS.copy()
        blink = 60
        head_step = lift_step = 0.0
        lift_moves: dict[int, tuple[float, int]] = {}
        lift_left = 0
        for i, lv in enumerate(level):
            idx = max((k for k, start in enumerate(starts) if start <= i), default=0)
            cue = cues[idx]
            if i == starts[idx] and cue.text:
                self.caption(cue.text)
            params += 0.35 * (targets[idx] - params)    # glide to the expression
            if i % 2 == 0:    # the face changes at 15 Hz
                shown = procedural_face.ProceduralFace(params.tolist())
                for eye in shown.eyes:
                    eye.scale_y *= 0.12 if blink <= i < blink + 4 else 0.92 + 0.16 * lv
                self._face_idx = self.timeline.add_face(render_face(np.array(shown.params)))
                red, green, blue = cue.color
                color_now = hex_color((int(red * lv), int(green * lv), int(blue * lv)))
                self.lights = ("#000000", color_now, color_now, color_now, "#000000")
                if i >= blink + 4:
                    blink = i + self.rng.randrange(60, 130)
            if i % 5 == 0:    # the head nods with the voice
                angle = min(max(cue.head + 10 * (lv - 0.4), -20.0), 42.0)
                head_step = (angle - self.head) / 5
            self.head += head_step
            if cue.wave and i == starts[idx]:
                lift_moves[i] = (60.0, 8)
                lift_moves[i + 10] = (34.0, 9)
            if i in lift_moves:
                height, lift_left = lift_moves[i]
                lift_step = (height - self.lift) / lift_left
            if lift_left:
                self.lift += lift_step
                lift_left -= 1
            self._emit()
        self.face_params = params
        self.lights = OFF

    # --- Inputs ---

    def set_posture(self, posture: str) -> None:
        """ What somebody does with the robot, for the side view: see POSTURES. """
        self.timeline.set_posture(posture)

    def wait_for(self, options: dict[str, str], seconds: float) -> str | None:
        """
        Hold still until something happens, at most for seconds. options maps each event to its button label.
        Returns the event, or None if nothing happened.
        """
        start = self.time_ms
        end = start + self._frames(seconds) * FRAME_MS
        event = None
        for t, name in self._events:
            if name in options and start <= t <= end:
                event, end = name, t
                break
        self.wait(max(end - start, FRAME_MS) / 1000.0)
        self.timeline.inputs.append((start, self.time_ms, options))
        # Each event counts once, also when the next wait starts right here.
        self._events = [(t, name) for t, name in self._events if t > end]
        return event

    def play_anim_group(self, name: str) -> str:
        """ Play a random member of an animation group (e.g. 'MajorWin'); returns the clip name. """
        if self._group_lookup is None:
            raise ValueError("Animation groups not available.")
        clip_name = self._group_lookup(name)
        if clip_name is None:
            raise ValueError(f"Unknown animation group '{name}'.")
        self.play_anim(clip_name)
        return clip_name


def clip_timeline(clip: anim_encoder.AnimClip, face_anim_dir: str | None = None,
                  sound_lookup: Callable[[str, int], float] | None = None) -> Timeline:
    sim = SimRobot(lambda name: clip if name == clip.name else None, face_anim_dir=face_anim_dir, name=clip.name,
                   sound_lookup=sound_lookup)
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
