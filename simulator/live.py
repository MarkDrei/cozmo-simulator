"""

Live mode: a behavior that runs on without an end and reacts to buttons at any time.

A live script is a module with create(robot), which returns an object with step(inputs), and optionally state(). See
simulator/content/__init__.py. The browser drives the time: it asks for the next piece of the timeline shortly before
it needs it and sends the buttons pressed since. So nothing runs while nobody watches.

"""

from __future__ import annotations

import secrets
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Sequence
from types import ModuleType
from typing import Any

import numpy as np
from PIL import Image

from pycozmo import robot

from .timeline import FPS, OFF, Frame, SimRobot, Timeline, hex_color, render_face


HEAD_SPEED = 120.0 / FPS    # degrees per frame
LIFT_SPEED = 120.0 / FPS    # mm per frame
MAX_FRAMES = 2 * FPS        # per request
MAX_SESSIONS = 12
IDLE_S = 1800.0


def approach(value: float, target: float, step: float) -> float:
    return min(target, value + step) if target >= value else max(target, value - step)


class LiveRobot:
    """
    The robot of a live script. All commands return at once. perform() plays a scene written like a sequence script,
    frame by frame; what else is set shows as soon as nothing is playing.
    """

    def __init__(self, new_sim: Callable[[], SimRobot]) -> None:
        """ new_sim returns a robot that a scene is rendered with. """
        self._new_sim = new_sim
        sim = new_sim()
        self.rng = sim.rng
        self.head, self.lift = sim.head, sim.lift
        self.face_params = sim.face_params
        self._face = render_face(sim.face_params)
        self._head_target, self._lift_target = self.head, self.lift
        self._lights = OFF
        self._wheels = (0.0, 0.0)
        self._scene: Timeline | None = None
        self._scene_images: list[Image.Image] = []
        self._scene_frame = 0
        self._still = False
        self.timeline = Timeline("live")
        # Position and heading (mm, radians), if the script keeps track of it.
        self.pose: tuple[float, float, float] | None = None

    # --- Commands ---

    def set_head_angle(self, degrees: float) -> None:
        self._head_target = min(max(degrees, robot.MIN_HEAD_ANGLE.degrees), robot.MAX_HEAD_ANGLE.degrees)

    def set_lift_height(self, mm: float) -> None:
        self._lift_target = min(max(mm, robot.MIN_LIFT_HEIGHT.mm), robot.MAX_LIFT_HEIGHT.mm)

    def set_backpack_lights(self, color: tuple[int, int, int] | None) -> None:
        self._lights = OFF if color is None else (hex_color(color),) * 5

    def drive_wheels(self, left: float, right: float) -> None:
        """ In mm/s, until the next call. """
        self._wheels = (float(left), float(right))

    def show_image(self, image: Image.Image) -> None:
        """ 128x64 picture on the display. """
        self._face = image

    def set_posture(self, posture: str) -> None:
        """ See timeline.POSTURES. """
        self.timeline.set_posture(posture)

    def caption(self, text: str) -> None:
        self.timeline.cues.append((self.timeline.duration_ms, text))

    def perform(self, scene: Callable[[SimRobot], Any], still: bool = False) -> float:
        """
        Play a scene, e.g. lambda sim: sim.play_anim("..."), instead of the one going on, and return its length in
        seconds. still keeps head and lift where they are.
        """
        self.cancel()
        sim = self._new_sim()
        sim.head, sim.lift, sim.face_params = self.head, self.lift, self.face_params
        scene(sim)
        self.face_params = sim.face_params
        start = self.timeline.duration_ms
        self.timeline.audio += [(start + t, url) for t, url in sim.timeline.audio]
        self.timeline.cues += [(start + t, text) for t, text in sim.timeline.cues]
        self._scene, self._scene_frame, self._still = sim.timeline, 0, still
        return sim.time_s

    def cancel(self) -> None:
        """ Stop the scene that is going on, with its sound. """
        if self._scene is not None:
            self._scene = None
            now = self.timeline.duration_ms
            # Sounds and captions that were still to come belong to the scene.
            self.timeline.audio = [a for a in self.timeline.audio if a[0] <= now] + [(now, None)]
            self.timeline.cues = [c for c in self.timeline.cues if c[0] <= now] + [(now, "")]

    @property
    def performing(self) -> bool:
        return self._scene is not None

    # --- The clock ---

    def emit(self) -> None:
        """ Append the next frame to the timeline. """
        scene = self._scene
        if scene is not None and self._scene_frame < len(scene.frames):
            frame = scene.frames[self._scene_frame]
            self._scene_frame += 1
            if not self._still:
                self.head, self.lift = frame.head, frame.lift
            face = self.timeline.add_packed_face(scene.faces[frame.face])
            wheels = frame.wheels if any(frame.wheels) else self._wheels
            self.timeline.frames.append(Frame(face, self.head, self.lift, frame.lights, wheels))
            if self._scene_frame == len(scene.frames):
                self._scene = None
                self.timeline.cues.append((self.timeline.duration_ms, ""))
            return
        self.head = approach(self.head, self._head_target, HEAD_SPEED)
        self.lift = approach(self.lift, self._lift_target, LIFT_SPEED)
        face = self.timeline.add_face(self._face)
        self.timeline.frames.append(Frame(face, self.head, self.lift, self._lights, self._wheels))

    def take(self) -> Timeline:
        """ Return what happened since the last call. """
        done, self.timeline = self.timeline, Timeline("live")
        # A scene may have announced sounds for later than the frames so far.
        end = done.duration_ms
        self.timeline.audio = [(t - end, url) for t, url in done.audio if t >= end]
        self.timeline.cues = [(t - end, text) for t, text in done.cues if t >= end]
        done.audio = [a for a in done.audio if a[0] < end]
        done.cues = [c for c in done.cues if c[0] < end]
        return done


class Session:
    """ One running live script. """

    def __init__(self, module: ModuleType, live_robot: LiveRobot) -> None:
        self.robot = live_robot
        self.being = module.create(live_robot)
        self.lock = threading.Lock()
        self.used = time.monotonic()
        self._answer: tuple[int, dict[str, Any]] | None = None

    def advance(self, number: int, frames: int, inputs: Sequence[str]) -> dict[str, Any]:
        """ Run for some frames. The same number again returns the same answer, in case the first one got lost. """
        with self.lock:
            self.used = time.monotonic()
            if self._answer is None or self._answer[0] != number:
                for i in range(min(max(frames, 1), MAX_FRAMES)):
                    self.being.step(list(inputs) if i == 0 else [])
                    self.robot.emit()
                answer = self.robot.take().to_json()
                answer["state"] = self.being.state() if hasattr(self.being, "state") else {}
                if self.robot.pose:
                    answer["pose"] = [round(v, 3) for v in self.robot.pose]
                self._answer = number, answer
            return self._answer[1]


class Sessions:
    """ The running sessions. Forgets those that nobody has used for a while. """

    def __init__(self) -> None:
        self._sessions: OrderedDict[str, Session] = OrderedDict()
        self._lock = threading.Lock()

    def add(self, session: Session) -> str:
        key = secrets.token_urlsafe(9)
        with self._lock:
            self._sessions[key] = session
            now = time.monotonic()
            for old in [k for k, s in self._sessions.items() if now - s.used > IDLE_S]:
                del self._sessions[old]
            while len(self._sessions) > MAX_SESSIONS:
                self._sessions.popitem(last=False)
        return key

    def get(self, key: str) -> Session | None:
        with self._lock:
            session = self._sessions.get(key)
            if session is not None:
                self._sessions.move_to_end(key)
            return session


def sound_track(sound: tuple[np.ndarray, int] | None) -> tuple[np.ndarray, int] | None:
    """ Clip (samples, sample rate) from a script's sound(name) to 16 bits. """
    if sound is None:
        return None
    samples, rate = sound
    return np.clip(np.rint(samples), -32768, 32767).astype(np.int16), rate
