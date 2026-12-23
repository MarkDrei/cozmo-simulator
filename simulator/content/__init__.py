"""
Sequence scripts for the simulator.

Every module in this package with a run(robot) function shows up in the simulator. robot is a
simulator.timeline.SimRobot; its commands follow pycozmo.Client where possible, so a sequence can later be
ported to the real robot. Optional module constants TITLE, DESCRIPTION and CATEGORY are shown in the list.
Scripts run again for every input, so take random picks from robot.rng.

Commands (each blocks for its duration):
    robot.play_anim(name, wheels=True)         stock animation clip, wheels=False leaves out its driving
    robot.play_anim_group(name)                random member of an animation group, e.g. "MajorWin"
    robot.show_expression(name, duration)      facial expression from pycozmo.expressions, or "Neutral"
    robot.set_head_angle(radians, duration)    -0.44 .. 0.78
    robot.set_lift_height(mm, duration)        32 .. 92
    robot.drive_wheels(left, right, duration)  mm/s
    robot.drive_straight(mm, speed)            negative distance drives backwards
    robot.turn_in_place(degrees, speed_dps)    positive turns left
    robot.set_backpack_lights(color)           (r, g, b), "#rrggbb" or None
    robot.say(voice, face, head, color, wave)  voice recording, with moving eyes, head and lights
    robot.play_voice(voice)                    voice recording without moving, returns its length and goes on
    robot.wait_for({event: label}, seconds)    offer buttons; returns the pressed event or None
    robot.set_posture(posture)                 "standing", "held", "shaken" or "on_back"
    robot.wait(seconds)
    robot.caption(text)                        caption in the simulator

Live scripts have create(robot) instead of run(robot): a behavior that runs on and takes inputs at any time, see
haustier.py. robot is a simulator.live.LiveRobot. create() returns an object with
    step(inputs)    called 30 times per second with the names of the buttons pressed since; must not block
    state()         optional, shown by the browser, all entries optional: {"status": text, "meters": {label: 0..1},
                    "facts": [[label, text]], what goes on inside, always the same rows, the last one may be long,
                    "log": [[time, kind, text]], "active": [inputs that are switched on], "colors": {input: "#rrggbb"},
                    "table": [length, width] in mm, draws the edge of a table}
INPUTS = [[group, [[name, label], ...]], ...] are the buttons. sound(name) -> (samples, sample rate) is optional and
makes sounds for /api/live/<script>/sound/<name>.wav, see timeline.Speech.

Commands of a LiveRobot (all return at once):
    robot.perform(scene, still=False)          play scene(sim) with the commands above; returns its length in seconds
    robot.cancel(), robot.performing           stop the scene; whether one is going on
    robot.set_head_angle(degrees), robot.set_lift_height(mm), robot.set_backpack_lights(color)
    robot.show_image(image)                    128x64 picture on the display
    robot.drive_wheels(left, right)            mm/s until the next call
    robot.set_posture(posture), robot.caption(text)
    robot.pose = x, y, angle                   optional: where the robot is (mm, radians), if the script keeps track
"""
