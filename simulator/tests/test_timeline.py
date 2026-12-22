import base64
import math
import pathlib
import tempfile
import unittest
import wave

import numpy as np
from pycozmo import anim_encoder, procedural_face, robot

from simulator.catalog import extra_package, load_sequences
from simulator.server import parse_events
from simulator.timeline import FPS, SimRobot, body_motion_to_wheels, clip_timeline, expression_timeline
from simulator.voices import Voices


def face_kf(t: int) -> anim_encoder.AnimProceduralFace:
    eye = list(procedural_face.ProceduralFace().params[5:24])
    return anim_encoder.AnimProceduralFace(trigger_time_ms=t, left_eye=eye, right_eye=eye)


class TestSimRobot(unittest.TestCase):

    def test_commands_take_their_duration(self):
        sim = SimRobot(lambda name: None)
        sim.wait(1.0)
        sim.set_head_angle(0.5, duration=0.5)
        sim.drive_wheels(50, 50, duration=2.0)
        self.assertEqual(len(sim.timeline.frames), int(3.5 * FPS))
        self.assertAlmostEqual(sim.timeline.frames[-1].head, math.degrees(0.5))
        self.assertEqual(sim.timeline.frames[-1].wheels, (50.0, 50.0))

    def test_limits(self):
        sim = SimRobot(lambda name: None)
        sim.set_head_angle(3.0)
        sim.set_lift_height(500)
        self.assertAlmostEqual(sim.head, robot.MAX_HEAD_ANGLE.degrees)
        self.assertAlmostEqual(sim.lift, robot.MAX_LIFT_HEIGHT.mm)

    def test_turn_in_place(self):
        sim = SimRobot(lambda name: None)
        sim.turn_in_place(90, speed_dps=90)
        # Integrate the turn rate: (r - l) / track width.
        angle = sum((f.wheels[1] - f.wheels[0]) / robot.TRACK_WIDTH.mm / FPS for f in sim.timeline.frames)
        self.assertAlmostEqual(math.degrees(angle), 90.0, delta=1.0)

    def test_play_anim_and_json(self):
        clip = anim_encoder.AnimClip("clip", [
            face_kf(0), face_kf(500),
            anim_encoder.AnimRobotAudio(trigger_time_ms=100, audio_event_ids=[1]),
        ])
        sim = SimRobot(lambda name: clip if name == "clip" else None, sound_lookup=lambda name, seed: 2000.0, seed=1)
        sim.play_anim("clip")
        data = sim.timeline.to_json()
        [[t, url]] = data["audio"]
        self.assertEqual(t, 0)
        self.assertRegex(url, r"^/api/clip/clip/audio\.wav\?seed=\d+$")
        # The animation lasts until its sound ends.
        self.assertEqual(data["duration_ms"], 2000)
        self.assertEqual(len(base64.b64decode(data["faces"][0])), 128 * 32 // 8)
        with self.assertRaises(ValueError):
            sim.play_anim("missing")

    def test_clip_and_expression_timelines(self):
        clip = anim_encoder.AnimClip("clip", [face_kf(0), face_kf(1000)])
        self.assertEqual(len(clip_timeline(clip).frames), FPS + 1)
        tl = expression_timeline("Happiness")
        self.assertGreater(len(tl.faces), 2)

    def test_body_motion_to_wheels(self):
        self.assertEqual(body_motion_to_wheels(50, "STRAIGHT"), (50.0, 50.0))
        left, right = body_motion_to_wheels(90, "TURN_IN_PLACE")
        self.assertAlmostEqual(right, -left)
        left, right = body_motion_to_wheels(50, 100.0)
        self.assertAlmostEqual((left + right) / 2, 50.0)
        self.assertGreater(right, left)

    def test_play_anim_without_wheels(self):
        clip = anim_encoder.AnimClip("clip", [
            face_kf(0),
            anim_encoder.AnimBodyMotion(trigger_time_ms=0, duration_ms=500, radius_mm="STRAIGHT", speed=50)])
        sim = SimRobot(lambda name: clip)
        sim.play_anim("clip")
        self.assertEqual(sim.timeline.frames[0].wheels, (50.0, 50.0))
        sim = SimRobot(lambda name: clip)
        sim.play_anim("clip", wheels=False)
        self.assertEqual({f.wheels for f in sim.timeline.frames}, {(0.0, 0.0)})


class TestInputs(unittest.TestCase):

    @staticmethod
    def run_script(events):
        sim = SimRobot(lambda name: None, events=events, seed=1)
        results = []
        for _ in range(2):
            sim.wait(sim.rng.uniform(0.5, 1.0))
            results.append(sim.wait_for({"bump": "Bump", "shake": "Shake"}, 3.0))
        return sim.timeline, results

    def test_timeout(self):
        timeline, results = self.run_script([])
        self.assertEqual(results, [None, None])
        start, end, options = timeline.inputs[0]
        self.assertAlmostEqual(end - start, 3000.0)
        self.assertEqual(options, {"bump": "Bump", "shake": "Shake"})

    def test_event_ends_the_wait_and_counts_once(self):
        before, _ = self.run_script([])
        t = before.inputs[0][0] + 1000.0
        timeline, results = self.run_script([(t, "bump")])
        self.assertEqual(results, ["bump", None])
        self.assertAlmostEqual(timeline.inputs[0][1], t, delta=1000.0 / FPS)
        # Everything before the event is unchanged.
        n = int(t * FPS / 1000)
        self.assertEqual(timeline.frames[:n], before.frames[:n])

    def test_other_events_are_ignored(self):
        self.assertEqual(self.run_script([(1500.0, "unknown"), (0.0, "bump")])[1], [None, None])

    def test_parse_events(self):
        self.assertEqual(parse_events(["1200:bump", "3000:a:b"]), [(1200.0, "bump"), (3000.0, "a:b")])

    def test_posture(self):
        sim = SimRobot(lambda name: None)
        sim.wait(1.0)
        sim.set_posture("held")
        self.assertEqual(sim.timeline.to_json()["postures"], [[1000, "held"]])
        with self.assertRaises(ValueError):
            sim.set_posture("flying")


class TestExtraContent(unittest.TestCase):

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = pathlib.Path(tmp.name)

    def write_voice(self, name, seconds=1.0, rate=22050):
        t = np.arange(int(seconds * rate)) / rate
        samples = 10000 * np.sin(2 * np.pi * 440 * t) * (t > seconds / 2)    # silence, then a tone
        fspec = self.dir / "voices" / f"{name}.wav"
        fspec.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(fspec), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes(samples.astype("<i2").tobytes())

    def test_say(self):
        self.write_voice("scene/hello-1")
        (self.dir / "voices" / "texts.json").write_text('{"scene/hello-1": "Hello!"}')
        sim = SimRobot(lambda name: None, voices=Voices(self.dir / "voices"), seed=1)
        sim.say("scene/hello", "Happiness", 20, (0, 255, 0), wave=True)
        timeline = sim.timeline
        self.assertEqual(timeline.audio, [(0.0, "/api/voice/scene/hello-1.wav")])
        self.assertEqual(timeline.cues, [(0.0, "Hello!")])
        self.assertEqual(len(timeline.frames), FPS + 10)
        # Lights follow the voice, the lift waves and comes down again.
        self.assertEqual(timeline.frames[6].lights[1], "#000000")
        self.assertGreater(int(timeline.frames[24].lights[1][3:5], 16), 240)
        self.assertAlmostEqual(max(f.lift for f in timeline.frames), 60.0)
        self.assertAlmostEqual(sim.lift, 34.0)
        with self.assertRaises(ValueError):
            sim.say("scene/missing")

    def test_load_sequences(self):
        (self.dir / "common.py").write_text("WAIT = 0.5\n")
        (self.dir / "nap.py").write_text("from .common import WAIT\n\n\ndef run(robot):\n    robot.wait(WAIT)\n")
        (self.dir / "broken.py").write_text("import does_not_exist\n")
        with self.assertLogs("simulator.catalog", "ERROR"):
            sequences = load_sequences(extra_package(self.dir))
        self.assertEqual(list(sequences), ["nap"])
        sim = SimRobot(lambda name: None)
        sequences["nap"].run(sim)
        self.assertEqual(len(sim.timeline.frames), FPS // 2)
