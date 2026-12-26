"""An example plugin: say "roll a dice" or "flip a coin". Copy this file to make your own commands."""

import random


def register(api):
    api.command(r"roll (?:a |the )?dice|roll (?:a |the )?die", lambda api, m: "You rolled a %d" % random.randint(1, 6),
                help="roll a dice")
    api.command(r"flip (?:a )?coin|toss (?:a )?coin", lambda api, m: random.choice(["Heads", "Tails"]),
                help="flip a coin")
