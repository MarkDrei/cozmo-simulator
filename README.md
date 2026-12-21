# Cozmo simulator

Browser-based simulator for the [Anki/DDL Cozmo](https://www.digitaldreamlabs.com/pages/cozmo) robot, built on
[pycozmo](https://github.com/zayfod/pycozmo), to try Cozmo content without a robot: all stock animations, animation
groups, the procedural facial expressions, sequence scripts, and manual control (head, lift, backpack lights,
driving).

It shows the OLED display as Cozmo renders it (procedural faces interpolated at 30 fps, scan lines), a side view
with head angle and lift, and a top-down view that integrates the wheel speeds. Sound plays when the server finds
`vgmstream-cli` (PATH or `PYCOZMO_VGMSTREAM`) to decode the WWise audio files.

The user interface is currently in German.

## Cozmo resources

The animations, face sprites and sounds come from the original Cozmo app and are Anki/DDL property. They are **not**
part of this repository or its Docker image. pycozmo downloads them from an archive of the app
([cristobalraya/cozmo-archive](https://github.com/cristobalraya/cozmo-archive), Cozmo 3.4.0 for Android incl. OBB)
and unpacks them to `~/.pycozmo/assets` (about 570 MB):

```
pycozmo_resources.py download
```

## Run locally

Python >= 3.11. The simulator needs pycozmo with the off-line renderer and sound resolver, which are currently in
the fork [MarkDrei/pycozmo-fork](https://github.com/MarkDrei/pycozmo-fork) (intended for upstream); `pyproject.toml`
pins it.

```
python -m venv .venv && . .venv/bin/activate
pip install -e . --group dev           # pip >= 25.1; or: uv venv && uv pip install -e . --group dev
pycozmo_resources.py download          # once
python -m simulator.server             # http://localhost:3000, HOST/PORT to change
```

Set `SIM_RELOAD=1` to reload sequence scripts on every run while writing them.

## Docker

The image installs pycozmo without its heavy optional dependencies (opencv) and includes vgmstream for sound
(pinned release and checksum), but not the Cozmo resources; mount them read-only:

```
docker build -t cozmo-simulator .
docker run -v ~/.pycozmo/assets:/pycozmo/assets:ro -p 127.0.0.1:3000:3000 cozmo-simulator
```

## Adding sequences

Add a module to `simulator/content/` with a `run(robot)` function (and optional `TITLE`, `DESCRIPTION`).
`robot` is a `simulator.timeline.SimRobot`; the available commands are listed in `simulator/content/__init__.py`.
They follow `pycozmo.Client` where possible, so sequences can be ported to the real robot.

## API

| Path | Returns |
|---|---|
| `/api/catalog` | clips, groups, expressions, sequences, audio availability |
| `/api/clip/<name>` | timeline of a clip |
| `/api/clip/<name>/audio.wav` | sound track of a clip (needs vgmstream) |
| `/api/group/<name>` | timeline of a random group member |
| `/api/expression/<name>` | timeline blending into an expression |
| `/api/sequence/<id>` | timeline of a sequence script |
| `/healthz` | `ok` |

A timeline has `fps`, `duration_ms`, `faces` (base64, packed 128x32 bitmaps as sent to the robot), `frames`
(`[face index, head deg, lift mm, 5 light colors, left wheel mm/s, right wheel mm/s]`), `cues` (captions) and
`audio` (clip start times).

## Development

```
flake8 && mypy && pytest
```

## License

MIT, see [LICENSE](LICENSE). pycozmo is MIT licensed as well. vgmstream is downloaded at image build time and keeps
its own license. Cozmo is a trademark of Digital Dream Labs; this project is not affiliated with Digital Dream Labs
or Anki.
