TITLE = "Hallo!"
DESCRIPTION = "Aufwachen, umschauen, begrüßen und vor Freude eine Runde drehen."


def run(robot):
    robot.caption("Aufwachen")
    robot.play_anim("anim_launch_wakeup_01")
    robot.caption("Umschauen")
    robot.set_head_angle(0.3, duration=0.4)
    robot.turn_in_place(45)
    robot.wait(0.3)
    robot.turn_in_place(-90)
    robot.wait(0.3)
    robot.turn_in_place(45)
    robot.caption("Da bist du ja!")
    robot.show_expression("Surprise", duration=0.6)
    robot.play_anim("anim_greeting_happy_01")
    robot.caption("Freudentanz")
    robot.set_backpack_lights((0, 200, 255))
    robot.show_expression("Happiness", duration=0.2)
    robot.turn_in_place(360, speed_dps=240)
    robot.set_lift_height(80, duration=0.3)
    robot.set_lift_height(32, duration=0.3)
    robot.set_backpack_lights(None)
    robot.show_expression("Neutral", duration=0.5)
