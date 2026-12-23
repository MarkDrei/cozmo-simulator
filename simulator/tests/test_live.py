import types
import unittest

import numpy as np
from PIL import Image
from pycozmo import robot

from simulator import content
from simulator.catalog import load_scripts, to_wav
from simulator.live import MAX_SESSIONS, LiveRobot, Session, Sessions, sound_track
from simulator.timeline import FPS, SimRobot, Speech


def live_robot() -> LiveRobot:
    return LiveRobot(lambda: SimRobot(lambda name: None, seed=1))


def run(live: LiveRobot, frames: int) -> None:
    for _ in range(frames):
        live.emit()


class TestLiveRobot(unittest.TestCase):

    def test_moves_towards_targets(self):
        live = live_robot()
        live.set_head_angle(20)
        live.set_lift_height(500)
        run(live, 3)
        self.assertAlmostEqual(live.head, 12.0)
        run(live, FPS)
        self.assertAlmostEqual(live.head, 20.0)
        self.assertAlmostEqual(live.lift, robot.MAX_LIFT_HEIGHT.mm)

    def test_scene_plays_frame_by_frame(self):
        live = live_robot()
        seconds = live.perform(lambda sim: sim.set_head_angle(0.5, 1.0))
        self.assertAlmostEqual(seconds, 1.0)
        run(live, FPS - 1)
        self.assertTrue(live.performing)
        run(live, 1)
        self.assertFalse(live.performing)
        self.assertAlmostEqual(live.head, np.degrees(0.5))

    def test_still_scene_keeps_the_head(self):
        live = live_robot()

        def scene(sim: SimRobot) -> None:
            sim.say(Speech("/x.wav", np.ones(30)), head=40)
        live.perform(scene, still=True)
        run(live, 30)
        self.assertEqual(live.head, 0.0)

    def test_cancel_stops_the_sound(self):
        live = live_robot()

        def scene(sim: SimRobot) -> None:
            sim.say(Speech("/a.wav", np.ones(30), "a"))
            sim.say(Speech("/b.wav", np.ones(30)))
        live.perform(scene)
        run(live, 15)
        first = live.take().to_json()
        self.assertEqual(first["audio"], [[0, "/a.wav"]])
        self.assertEqual(first["cues"], [[0, "a"]])
        live.cancel()
        run(live, 60)
        second = live.take().to_json()
        self.assertEqual(second["audio"], [[0, None]])      # and /b.wav never starts
        self.assertEqual(second["cues"], [[0, ""]])

    def test_later_sounds_move_to_the_next_piece(self):
        live = live_robot()

        def scene(sim: SimRobot) -> None:
            sim.wait(1.0)
            sim.say(Speech("/a.wav", np.ones(30)))
        live.perform(scene)
        run(live, 15)
        self.assertEqual(live.take().to_json()["audio"], [])
        run(live, 30)
        self.assertEqual(live.take().to_json()["audio"], [[500, "/a.wav"]])

    def test_show_image(self):
        live = live_robot()
        live.show_image(Image.new("1", (128, 64), 1))
        run(live, 1)
        self.assertEqual(live.take().faces, [b"\xff" * 512])


class TestSession(unittest.TestCase):

    def session(self) -> tuple[Session, list[list[str]]]:
        calls: list[list[str]] = []
        module = types.ModuleType("script")
        module.create = lambda live: types.SimpleNamespace(     # type: ignore[attr-defined]
            step=calls.append, state=lambda: {"status": "ok"})
        return Session(module, live_robot()), calls

    def test_repeated_request_runs_once(self):
        session, calls = self.session()
        first = session.advance(0, 9, ["poke"])
        self.assertEqual(session.advance(0, 9, ["poke"]), first)
        self.assertEqual(calls, [["poke"]] + [[]] * 8)
        self.assertEqual(first["state"], {"status": "ok"})
        self.assertEqual(len(first["frames"]), 9)
        session.advance(1, 9, [])
        self.assertEqual(len(calls), 18)

    def test_oldest_session_goes(self):
        sessions = Sessions()
        keys = [sessions.add(self.session()[0]) for _ in range(MAX_SESSIONS + 1)]
        self.assertIsNone(sessions.get(keys[0]))
        self.assertIsNotNone(sessions.get(keys[-1]))

    def test_example(self):
        module = load_scripts(content)["haustier"]
        session = Session(module, live_robot())
        names = [name for _, inputs in module.INPUTS for name, _ in inputs]
        for n, name in enumerate([*names, *names]):
            answer = session.advance(n, 45, [name])
        self.assertEqual(answer["state"]["active"], [])
        self.assertGreater(answer["state"]["meters"]["Freude"], 0.5)

    def test_sound_track(self):
        track = sound_track((np.array([0.0, 1e6, -1e6]), 22050))
        assert track is not None
        self.assertEqual(track[0].tolist(), [0, 32767, -32768])
        self.assertEqual(to_wav(*track)[:4], b"RIFF")
        self.assertIsNone(sound_track(None))
