import base64
import math
import unittest

from pycozmo import anim_encoder, procedural_face, robot

from simulator.timeline import FPS, SimRobot, body_motion_to_wheels, clip_timeline, expression_timeline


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
        sim = SimRobot(lambda name: clip if name == "clip" else None)
        sim.play_anim("clip")
        data = sim.timeline.to_json()
        self.assertEqual(data["audio"], [[0, "clip"]])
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
