"""
Sequence scripts for the simulator.

Every module in this package with a run(robot) function shows up in the simulator. robot is a
simulator.timeline.SimRobot; its commands follow pycozmo.Client where possible, so a sequence can later be
ported to the real robot. Optional module constants TITLE and DESCRIPTION are shown in the list.

Commands (each blocks for its duration):
    robot.play_anim(name)                      stock animation clip
    robot.play_anim_group(name)                random member of an animation group, e.g. "MajorWin"
    robot.show_expression(name, duration)      facial expression from pycozmo.expressions, or "Neutral"
    robot.set_head_angle(radians, duration)    -0.44 .. 0.78
    robot.set_lift_height(mm, duration)        32 .. 92
    robot.drive_wheels(left, right, duration)  mm/s
    robot.drive_straight(mm, speed)            negative distance drives backwards
    robot.turn_in_place(degrees, speed_dps)    positive turns left
    robot.set_backpack_lights(color)           (r, g, b), "#rrggbb" or None
    robot.wait(seconds)
    robot.caption(text)                        caption in the simulator
"""
