# CLAUDE.md – cozmo-simulator

Browser-based simulator for the Anki/DDL Cozmo robot, built on pycozmo. See README.md for usage and the API.

## Layout
- `simulator/timeline.py`: `Timeline` (30 fps frames: face bitmap index, head, lift, lights, wheel speeds; captions;
  sound cues) and `SimRobot`, the command API for sequence scripts (follows `pycozmo.Client` where possible).
- `simulator/catalog.py`: loads clips, animation groups, expressions and sequences; renders timelines and clip audio.
- `simulator/voices.py`: voice recordings of the extra content (`SIM_CONTENT`), for `SimRobot.say()`.
- `simulator/live.py`: live scripts (`create(robot)`): `LiveRobot`, sessions. The browser drives the time, so a session
  has no thread; `advance()` returns the next piece of the timeline.
- `simulator/server.py`: stdlib HTTP server (JSON API + static files), `HOST`/`PORT`, `SIM_RELOAD=1`.
- `simulator/static/`: the web app (plain HTML/CSS/JS, canvas, WebAudio; no build step).
- `simulator/content/`: sequence scripts, one module each with `run(robot)` or `create(robot)`; this is where new content goes.
- Inputs (`SimRobot.wait_for`): the browser requests the whole timeline again with the events so far. Everything
  before an event must stay identical, so random picks come from `robot.rng` only.
- Private scripts and voice recordings stay out of this public repo; they go into `SIM_CONTENT` (see README).

## Dependencies
- pycozmo is pinned in `pyproject.toml` and `Dockerfile` to a commit of
  [MarkDrei/pycozmo-fork](https://github.com/MarkDrei/pycozmo-fork) (needs `pycozmo.anim_renderer`,
  `pycozmo.anim_audio` and `pycozmo.audiokinetic.resolver`). Update both pins together.
- Sound is decoded natively by pycozmo (`soundfile`/libsndfile) and needs the WWise Vorbis codebooks in
  `<assets>/wwise/` (`pycozmo_resources download`).

## Cozmo resources
Animations, sprites and sounds are Anki/DDL property, downloaded with `pycozmo_resources download` to
`~/.pycozmo/assets`. Never commit them, rendered output of them (screenshots, videos, audio) or copies in tests;
tests build synthetic keyframes instead.

## Commands
```
pip install -e . --group dev    # pip >= 25.1
flake8 && mypy && pytest
python -m simulator.server      # http://localhost:3000
```
Line length 120. CI (`.github/workflows/ci.yml`) runs flake8, mypy and pytest.
