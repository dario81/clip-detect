# Clip Detect

*[Leggi in italiano](README.it.md)*

A Home Assistant integration that looks for people, vehicles, animals and other
objects in camera **pictures and recordings**, using a detection server in your
own network. It is made above all for battery cameras, which have no continuous
stream: it analyzes the clip they record instead.

<img src="docs/images/clip.jpg" width="700" alt="A person in a garden, found and framed by Clip Detect">

- Everything is configured from the user interface.
- Works on a snapshot of any camera, on files, addresses and media sources.
- Finds the recordings of **Imou** and **Arlo** cameras by itself.
- Returns the best frame with a box around what was found, and the clip as MP4.
- Pictures and clips are sent only to the detection server you choose.

> **Status:** first version. It has been tried with Blue Onyx. CodeProject.AI
> Server and DeepStack offer the same interface but have not been tried.

## Two projects that work together

| Project | What it is | What it does |
|---|---|---|
| [Clip Detect](https://github.com/dario81/clip-detect) | Integration | Gets pictures and recordings from the cameras, sends the frames to be analyzed, and gives your automations the result, the picture with the box and the clip. |
| [Blue Onyx for Home Assistant](https://github.com/dario81/blue-onyx-app) | App | Receives each frame and answers with the objects it finds and where they are. |

`camera → Clip Detect → Blue Onyx → Clip Detect → your automation`

To use them together, all inside Home Assistant:

1. Install and start the [Blue Onyx app](https://github.com/dario81/blue-onyx-app#install), then copy the address shown in its log.
2. Install [Clip Detect](https://github.com/dario81/clip-detect#installation) and enter that address.
3. Add your cameras in Clip Detect and create an automation from one of its blueprints.

Each one also works alone: Clip Detect accepts a Blue Onyx server on another computer, and the
app accepts pictures from other programs.

**Contents:** [Requirements](#requirements) · [Installation](#installation) · [First detection](#first-detection) · [Settings](#settings) · [Actions](#actions) · [**Examples**](docs/examples.md) · [Troubleshooting](#troubleshooting)

## Requirements

- Home Assistant 2026.10 or later.
- A server with the DeepStack detection API (`/v1/vision/detection`), such as
  [Blue Onyx](https://github.com/xnorpx/blue-onyx). On Home Assistant OS
  (Intel or AMD) it can run as an app: see
  [Blue Onyx for Home Assistant](https://github.com/dario81/blue-onyx-app).
- For Imou recordings: the official *Imou Life* integration. Alert pictures also
  need its event push.
- For Arlo recordings: [hass-aarlo](https://github.com/twrecked/hass-aarlo).

## Installation

**HACS:** add this repository as a custom repository of type *Integration*,
install *Clip Detect* and restart Home Assistant.

**By hand:** copy `custom_components/clip_detect` into the `custom_components`
folder of your configuration and restart Home Assistant.

Then open **Settings → Devices & services → Add integration → Clip Detect** and
enter the address of the server, for example `http://192.168.1.10:32168`. If you use the
Blue Onyx app, the address is in its log. The connection is tested before saving.

<img src="docs/images/en/server.png" width="430" alt="Window for the address of the detection server">

## First detection

1. Open the [Actions tool](https://my.home-assistant.io/redirect/developer_services/) and choose *Analyze picture*.
2. Pick a camera and press **Perform action**.
3. Read the response: `detected: true` means that something was found. The picture with the box is in
   **Media**, folder `clip_detect`.

<img src="docs/images/en/response.png" width="700" alt="The action and its response">

To be alerted by itself, continue with the [first example](docs/examples.md#1-alert-when-a-person-appears-without-yaml),
which needs no YAML.

## Settings

All of them are on the page of the integration. Nothing goes in
`configuration.yaml`.

<img src="docs/images/en/integration.png" width="700" alt="The page of the integration with two cameras">

### General settings

The gear next to *Clip Detect* opens them.

| Setting | Default | Meaning |
|---|---|---|
| Objects | person | What to look for. Empty means any object. You can type names that are not listed, as your server's model calls them |
| Minimum confidence | 50% | Below this a detection does not count |
| Stop confidence | 80% | When a frame reaches it, the rest of the clip is skipped |
| Frames per second | 1 | Frames analyzed for every second of the clip |
| Maximum frame width | 1280 px | Larger frames are reduced first |
| Draw boxes | yes | Box and confidence around every object |
| Save files | when something is found | Or always, or never |
| Folder | `clip_detect` | Inside the media folder |
| Days to keep files | 7 | Older files are deleted at the next save. 0 keeps them forever |

<details><summary>Show the window</summary>

<img src="docs/images/en/settings.png" width="430" alt="General settings">

</details>

### Settings of one camera

**Add camera** sets objects, confidence and **zones to ignore** for that camera
only. What you leave empty follows the general settings. What an action specifies
wins over both. For example, with a general minimum of 50% and 60% for the porch,
an action that asks for 75% uses 75%.

<img src="docs/images/en/camera.png" width="430" alt="Settings of one camera, with a zone to ignore">

### Zones to ignore

A zone is a rectangle `x1,y1,x2,y2` in percent of the picture, from the top left
corner: `0,0,50,40` is the left half of the upper 40%. Only objects that lie
**entirely** inside a zone are ignored, so a person walking in front of it is
still found. Zones suit things that always look like a person: a statue, a coat
rack, a trunk.

<img src="docs/images/zones.jpg" width="700" alt="A picture with its percentages and a zone around a stone pillar">

In this picture the zone `60,55,70,75` covers the stone pillar: it goes from 60% to 70% of the
width and from 55% to 75% of the height. The person on the path is found as usual.

Leave a little room around the object: if its box sticks out of the zone, it is not ignored.

## Actions

| Action | Use it for |
|---|---|
| `clip_detect.analyze_image` | A snapshot of any camera, or a picture from a file, address or media source |
| `clip_detect.analyze_video` | A clip from a file, address (also HLS) or media source |
| `clip_detect.analyze_recording` | The recording of an Imou or Arlo camera |
| `clip_detect.analyze_imou_alert` | The picture an Imou camera takes at an alert (experimental) |

Fields shared by all: `objects`, `confidence`, `ignore_zones`, `annotate`, `save`.
Clips also have `stop_confidence` and `frame_rate`.

| Field | Actions | Meaning |
|---|---|---|
| `entity_id` | all | The camera. For `analyze_video`, or together with a file or address, it only selects the settings and the file name |
| `url`, `path`, `media_content_id` | `analyze_image`, `analyze_video` | Where the file is; one of them |
| `since` | `analyze_recording` | Moment of the movement (Imou). Default: now. Arlo always gives its last clip |
| `wait` | `analyze_recording` | How many seconds to wait for the recording (Imou). Default: 90 |

`path` must be in a folder Home Assistant is allowed to read. The media folder
always is.

### Response

```yaml
detected: true
label: person          # the best detection, even below the minimum
confidence: 88
objects:               # only those above the minimum
  - {label: person, confidence: 88, box: [412, 180, 540, 520]}
image: /media/clip_detect/porch_20260105-181549-123456.jpg
video: /media/clip_detect/porch_20260105-181549-123456.mp4
second: 3.0            # position of the frame; clips only, like what follows
frames: 12
analyzed: 4
clip_start: "2026-01-05T18:15:40+01:00"
clip_end: null
timings: {wait: 0.0, fetch: 1.1, attempts: 1, analysis: 1.6, total: 2.7}
```

`image` and `video` are `null` when nothing was saved.

## Examples

The [**examples**](docs/examples.md) explain step by step how to:

- get an alert when a person appears, without YAML;
- send picture and clip to a phone or to Telegram;
- show the last detection on a dashboard;
- act differently for people and cars, count the cars, watch only one part of the picture;
- analyze files, and Imou and Arlo recordings;
- find the right values for your cameras.

<img src="docs/images/en/dashboard.png" width="700" alt="Dashboard with the last detection and the number of cars">

Ready-made automations are in
[`blueprints/automation/clip_detect`](blueprints/automation/clip_detect):

| Blueprint | Use it for |
|---|---|
| `snapshot.yaml` | Any camera with a motion sensor |
| `arlo.yaml` | Every new clip of an Arlo camera |
| `imou.yaml` | Imou alerts: picture first, then the recording |

## Troubleshooting

| Problem | What to check |
|---|---|
| *The server cannot be reached* | Address and port, and that the server runs. Give it a fixed IP address |
| Something is always mistaken for a person | Add a zone to ignore, or raise the minimum confidence |
| A person is missed | Raise frames per second, or lower the minimum. `confidence` in the response shows how close it was |
| Imou: *no recent alert with a picture* | Event push must be active and reach Home Assistant |
| Imou: *no recording for that moment* | The camera needs a memory card. Raise `wait` |
| Arlo: the same clip twice | Use the blueprint: Arlo renews the addresses of old clips |
| Telegram and similar refuse the file | The folder must be in `allowlist_external_dirs`, unless it is the media folder |

For details in the log:

```yaml
action: logger.set_level
data:
  custom_components.clip_detect: debug
```

At this level the log contains file names and results, not addresses or keys.

## Known limits

- Reading Imou alert pictures relies on an undocumented format and on internal
  parts of the Imou integration. An update of either may break it. The recording
  keeps working.
- Imou delivers recordings in real time: a 20 second clip takes at least as long.
- Encrypted HLS playlists and those with byte ranges are not supported.
- At most 600 frames of a clip are analyzed.
- Pictures are limited to 30 MB and 50 megapixels, clips to 500 MB, a camera to
  50 zones to ignore.
- Playlists, redirects and the addresses sent by Imou and Arlo may lead to the
  internet, but not to other devices of your home network. An address that you
  write yourself may be local.
- A clip that cannot be repackaged as MP4 is analyzed but not saved.
- Any user of Home Assistant who can call actions can have it read an address or
  an allowed file.
- Respect the privacy rules that apply where you live when recording people.

## Development

See [docs/development.md](docs/development.md). Released under the
[MIT licence](LICENSE). The pictures in the examples are [CC0](docs/images/SOURCES.md).
