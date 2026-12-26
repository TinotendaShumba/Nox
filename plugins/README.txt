Nox plugins
===========
Put a Python file in this folder and say "reload plugins" (or restart Nox).
Each file needs a register(api) function. See example_dice.py.

    api.command(regex, handler, help="what it does")   add a voice command
    api.say("text")                                    make Nox say something
    api.open_url(url)                                  open a web page
    api.host                                           the Nox window object, for anything else

The regex must match the whole sentence, in lower case with no punctuation.
Plugins are plain Python and can do anything on your PC, so only add files you trust.
If a plugin fails, the reason is written to nox_errors.log.
