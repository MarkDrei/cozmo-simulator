TITLE = "Gefühlsachterbahn"
DESCRIPTION = "Alle prozeduralen Gesichtsausdrücke nacheinander, mit passender Farbe und Kopfhaltung."

MOODS = [
    ("Happiness", (0, 255, 0), 0.4),
    ("Excitement", (255, 200, 0), 0.6),
    ("Amazement", (255, 255, 255), 0.5),
    ("Surprise", (255, 255, 0), 0.5),
    ("Confusion", (255, 0, 255), 0.1),
    ("Skepticism", (128, 0, 255), 0.0),
    ("Suspicion", (128, 0, 255), -0.1),
    ("Annoyance", (255, 80, 0), 0.0),
    ("Anger", (255, 0, 0), -0.1),
    ("Fury", (255, 0, 0), -0.2),
    ("Disgust", (100, 160, 0), -0.1),
    ("Fear", (80, 0, 255), 0.2),
    ("Horror", (80, 0, 255), 0.3),
    ("Sadness", (0, 0, 255), -0.3),
    ("Disappointment", (0, 0, 200), -0.3),
    ("Despair", (0, 0, 120), -0.4),
    ("Boredom", (60, 60, 60), -0.2),
    ("Tiredness", (40, 40, 40), -0.3),
    ("Asleep", (0, 0, 0), -0.4),
]


def run(robot):
    for name, color, head in MOODS:
        robot.caption(name)
        robot.set_backpack_lights(color)
        robot.set_head_angle(head, duration=0.3)
        robot.show_expression(name, duration=1.0)
    robot.set_backpack_lights(None)
    robot.set_head_angle(0.0)
    robot.show_expression("Neutral", duration=0.5)
