# Cozmo simulator

Browser-based simulator for the [Anki/DDL Cozmo](https://www.digitaldreamlabs.com/pages/cozmo) robot, built on
[pycozmo](https://github.com/zayfod/pycozmo), to try Cozmo content without a robot: all stock animations, animation
groups, the procedural facial expressions, sequence scripts, and manual control (head, lift, backpack lights,
driving).

It shows the OLED display as Cozmo renders it (procedural faces interpolated at 30 fps, scan lines), a side view
with head angle and lift, and a top-down view that integrates the wheel speeds. Sound plays when the WWise Vorbis
codebooks are there (`pycozmo_resources download` gets them with the resources).

The user interface is currently in German.

## Cozmo resources

The animations, face sprites and sounds come from the original Cozmo app and are Anki/DDL property. They are **not**
part of this repository or its Docker image. pycozmo downloads them from an archive of the app
([cristobalraya/cozmo-archive](https://github.com/cristobalraya/cozmo-archive), Cozmo 3.4.0 for Android incl. OBB)
and unpacks them to `~/.pycozmo/assets` (about 570 MB):

```
pycozmo_resources download
```

## Run locally

Python >= 3.11. The simulator needs pycozmo with the off-line renderer and animation sound, which are in upstream's
master but not in a release yet; `pyproject.toml` pins a commit of the fork
[MarkDrei/pycozmo-fork](https://github.com/MarkDrei/pycozmo-fork) that contains them.

```
python -m venv .venv && . .venv/bin/activate
pip install -e . --group dev           # pip >= 25.1; or: uv venv && uv pip install -e . --group dev
pycozmo_resources download             # once
python -m simulator.server             # http://localhost:3000, HOST/PORT to change
```

Set `SIM_RELOAD=1` to reload sequence scripts on every run while writing them.

## Docker

The image installs pycozmo without its heavy optional dependencies (opencv), but not the Cozmo resources; mount them
read-only:

```
docker build -t cozmo-simulator .
docker run -v ~/.pycozmo/assets:/pycozmo/assets:ro -p 127.0.0.1:3000:3000 cozmo-simulator
```

## Adding sequences

Add a module to `simulator/content/` with a `run(robot)` function (and optional `TITLE`, `DESCRIPTION`).
`robot` is a `simulator.timeline.SimRobot`; the available commands are listed in `simulator/content/__init__.py`.
They follow `pycozmo.Client` where possible, so sequences can be ported to the real robot.

Sequences can be interactive: `robot.wait_for({"bump": "Fist bump"}, seconds=5)` shows a button while the robot waits
and returns `"bump"` or `None`. A script runs again from the start for each input, so it must take random picks from
`robot.rng` and must not keep state between runs.

### Live scripts

A script with `create(robot)` instead of `run(robot)` shows up in the "Live" tab: a behavior without an end that takes
inputs at any time, e.g. a pet with moods. `simulator/content/haustier.py` is a small example, the interface is described
in `simulator/content/__init__.py`. The script runs on the server, but only as far as the browser asks for, about half a
second ahead of what it shows. Sessions that nobody uses for 30 minutes are dropped.

### Extra content and voice recordings

Scripts and recordings that should not be in this repository go into the directory `SIM_CONTENT` (default:
`simulator/` in the assets directory, so `~/.pycozmo/assets/simulator`):

- `*.py`: sequence scripts as above; they can share modules (`from .common import ...`).
- `voices/**/*.wav`: 16-bit recordings for `robot.say("scene/hello", "Happiness")`, which moves eyes, head and lights
  with the voice. `scene/hello` also picks one of `scene/hello-1.wav`, `scene/hello-2.wav` at random.
- `voices/texts.json`: optional captions, `{"scene/hello-1": "Hello!"}`.

The scripts run as part of the server: only use ones you trust.

## API

| Path | Returns |
|---|---|
| `/api/catalog` | clips, groups, expressions, sequences, audio availability |
| `/api/clip/<name>` | timeline of a clip |
| `/api/clip/<name>/audio.wav?seed=<n>` | sound track of a clip, 22,320 Hz (needs the codebooks) |
| `/api/voice/<id>.wav` | voice recording |
| `/api/group/<name>` | timeline of a random group member |
| `/api/expression/<name>` | timeline blending into an expression |
| `/api/sequence/<id>?seed=<n>&event=<ms>:<name>` | timeline of a sequence script, with the inputs so far |
| `POST /api/live/<id>` | start a live script, returns `{"session": key}` |
| `POST /api/session/<key>` | run it on: `{"n": request number, "frames": count, "inputs": [name]}` returns a timeline |
| `/api/live/<id>/sound/<name>.wav` | sound that a live script makes itself |
| `/healthz` | `ok` |

A timeline has `fps`, `duration_ms`, `faces` (base64, packed 128x32 bitmaps as sent to the robot), `frames`
(`[face index, head deg, lift mm, 5 light colors, left wheel mm/s, right wheel mm/s]`), `cues` (captions),
`audio` (start times and URLs of sounds), `inputs` (`[start, end, {event: label}]` while a sequence waits) and
`postures` (standing, held, shaken, on_back).

## Development

```
flake8 && mypy && pytest
```

## License

MIT, see [LICENSE](LICENSE). pycozmo is MIT licensed as well. Cozmo is a trademark of Digital Dream Labs; this project is not affiliated with Digital Dream Labs
or Anki.
