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
"""
