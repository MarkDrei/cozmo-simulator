""" A small live script: Cozmo as a pet that looks around, gets bored, and likes to be played with. """

TITLE = "Haustier"
DESCRIPTION = "Kleines Beispiel: schaut sich um, langweilt sich und freut sich, wenn du etwas mit ihm machst."
INPUTS = [["Mit Cozmo spielen", [["stroke", "🤚 Streicheln"], ["poke", "👉 Anstupsen"], ["lift", "🫴 Hochheben"]]]]


class Pet:

    def __init__(self, robot):
        self.robot = robot
        self.joy = 0.5
        self.held = False
        self.next_idea = 60     # frames

    def step(self, inputs):
        """ Called 30 times per second, with the names of the buttons pressed since. """
        self.joy = max(0.0, self.joy - 1 / 30 / 60)
        for name in inputs:
            if name == "stroke":
                self.react("Happiness", 0.3)
            elif name == "poke":
                self.react("Surprise", 0.1)
            elif name == "lift":
                self.held = not self.held
                self.robot.set_posture("held" if self.held else "standing")
                self.react("Amazement" if self.held else "Excitement", 0.1)
        if self.robot.performing:
            return
        self.next_idea -= 1
        if self.next_idea <= 0:
            self.next_idea = self.robot.rng.randrange(60, 180)
            if self.joy < 0.2:
                self.robot.perform(lambda sim: sim.show_expression("Boredom", 1.5))
            else:
                self.robot.set_head_angle(self.robot.rng.uniform(-10, 35))

    def react(self, expression, joy):
        self.joy = min(1.0, self.joy + joy)
        self.robot.perform(lambda sim: (sim.show_expression(expression, 1.0), sim.show_expression("Neutral", 0.1)))

    def state(self):
        idea = "" if self.robot.performing else f"in {self.next_idea / 30:.0f} s"
        return {"meters": {"Freude": self.joy}, "facts": [["Eigener Einfall", idea]],
                "active": ["lift"] if self.held else []}


def create(robot):
    return Pet(robot)
