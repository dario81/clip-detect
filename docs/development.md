# Development

## Layout

| File | Role |
|---|---|
| `config_flow.py` | Server, general settings and settings of single cameras |
| `services.py` | Actions: schemas, origin of the file, merging of settings |
| `analysis.py` | Examines pictures and clips, builds the response |
| `detector.py` | Client of the detection server |
| `media.py` | Downloads, ffmpeg, boxes |
| `storage.py` | Saved files and their deletion |
| `sources/` | Recordings of specific camera integrations |

## Adding a camera integration

Add a module to `sources/` with

```python
async def find_clip(hass, entry, since, wait) -> Clip: ...
```

`entry` is the camera in the entity registry, `since` the moment of the movement,
`wait` the seconds available. Return a `Clip` whose `fetch(path)` writes the
recording to a file. Raise `RetryableError` for what may succeed at the next
attempt and `ClipDetectError` for everything else. Then list the platform in
`sources/__init__.py` and in the selector of `services.yaml`.

Pass `remote=True` to `download_image` and `download_video` when the address comes
from a cloud or from an event: addresses of the home network are then refused.
Never pass files to ffmpeg without `INPUT_LIMITS`.

## Texts

Texts are in `strings.json` and in `translations/`. The tests check that all
languages have the same keys and that every action field and error has a text.

## Tests

On Linux with Python 3.14:

```shell
python -m venv venv
venv/bin/pip install ruff -r requirements_test.txt
venv/bin/ruff check . && venv/bin/pytest
```

No server or camera is needed.
