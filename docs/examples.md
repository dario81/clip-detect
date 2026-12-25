# Examples

*[Leggi in italiano](examples.it.md) · [Back to the guide](../README.md)*

Every example can be pasted into Home Assistant: create an automation (or a
script, where it says so), open the menu at the top right, choose **Edit in
YAML** and replace the names of the entities with yours.

1. [Alert when a person appears, without YAML](#1-alert-when-a-person-appears-without-yaml)
2. [Try it by hand and read the response](#2-try-it-by-hand-and-read-the-response)
3. [Picture on the phone when someone rings](#3-picture-on-the-phone-when-someone-rings)
4. [Picture and clip on Telegram](#4-picture-and-clip-on-telegram)
5. [Last detection on a dashboard](#5-last-detection-on-a-dashboard)
6. [Different actions for people and cars](#6-different-actions-for-people-and-cars)
7. [Count the cars](#7-count-the-cars)
8. [Only one part of the picture](#8-only-one-part-of-the-picture)
9. [Look at all the cameras now](#9-look-at-all-the-cameras-now)
10. [Analyze a clip from a file](#10-analyze-a-clip-from-a-file)
11. [Imou and Arlo recordings](#11-imou-and-arlo-recordings)

[How to find the right values](#how-to-find-the-right-values)

## 1. Alert when a person appears, without YAML

The blueprint *Clip Detect - snapshot on motion* needs a motion sensor and a
camera. They can be of different brands.

1. Copy the folder `blueprints/automation/clip_detect` into the same folder of
   your configuration.
2. Open **Settings → Automations & scenes → Blueprints** and choose
   *Clip Detect - snapshot on motion*.
3. Pick the sensor and the camera, and add what to do when something is found.

<img src="images/en/blueprint.png" width="700" alt="The blueprint with a motion sensor, a camera and one action">

In the texts of the actions you can use the result, which is called `detection`:

| Text | Becomes |
|---|---|
| `{{ detection.label }}` | person |
| `{{ detection.confidence }}` | 79 |
| `{{ detection.image }}` | the path of the picture with the box |

With the title `{{ detection.label | capitalize }} in the garden` and the message
`{{ detection.confidence }}% sure`, the second notification here is the result:

<img src="images/en/notifications.png" width="330" alt="Notifications created by the examples">

**Pause** is the shortest time between two analyses: raise it if somebody working
in the garden causes too many alerts.

## 2. Try it by hand and read the response

Before writing an automation, try the action. Open the [Actions tool](https://my.home-assistant.io/redirect/developer_services/),
choose *Analyze picture*, pick a camera and press **Perform
action**:

<img src="images/en/response.png" width="700" alt="The action and its response">

The response says what was found, how sure the server is, where the object is in
the picture and where the file was saved.

## 3. Picture on the phone when someone rings

Replace `notify.mobile_app_phone` with the action of your phone. The app can show
pictures of the media folder when `/media/` is written as `/media/local/`.

```yaml
alias: Who is at the door
triggers:
  - trigger: state
    entity_id: binary_sensor.doorbell
    to: "on"
actions:
  - action: clip_detect.analyze_image
    data:
      entity_id: camera.porch
    response_variable: detection
  - if: "{{ detection.detected }}"
    then:
      - action: notify.mobile_app_phone
        data:
          title: Somebody is at the door
          message: "{{ detection.confidence }}% sure"
          data:
            image: "{{ detection.image | replace('/media/', '/media/local/') }}"
```

## 4. Picture and clip on Telegram

These are the actions to put in a blueprint, here the one for Arlo. Replace
`notify.my_chat` with the entity of your chat.

```yaml
- action: telegram_bot.send_photo
  data:
    entity_id: notify.my_chat
    file: "{{ detection.image }}"
    caption: "Person detected ({{ detection.confidence }}%)"
  continue_on_error: true
- action: telegram_bot.send_video
  data:
    entity_id: notify.my_chat
    file: "{{ detection.video }}"
    caption: "Clip of {{ (detection.clip_start | string)[11:16] }}"
  continue_on_error: true
```

`continue_on_error` sends the clip even if the picture fails. A snapshot has no
clip: `detection.video` exists only for recordings.

## 5. Last detection on a dashboard

<img src="images/en/dashboard.png" width="700" alt="Dashboard with the last detection and the number of cars">

1. Add the **Local file** integration with any picture of the media folder, and
   call its camera `camera.last_detection`.
2. Create this automation, which gives it the new picture every time:

```yaml
alias: Garden - last detection on the dashboard
triggers:
  - trigger: state
    entity_id: binary_sensor.garden_motion
    from: "off"
    to: "on"
actions:
  - action: clip_detect.analyze_image
    data:
      entity_id: camera.garden
    response_variable: detection
  - if: "{{ detection.detected }}"
    then:
      - action: local_file.update_file_path
        target:
          entity_id: camera.last_detection
        data:
          file_path: "{{ detection.image }}"
mode: single
```

3. Add a *Picture entity* card with `camera.last_detection`.

The picture disappears if its file is deleted: with rare detections, raise **Days
to keep files**.

## 6. Different actions for people and cars

`detection.label` is only the best detection. To know everything that was found,
use the list `detection.objects`:

```yaml
alias: Street - person or car
triggers:
  - trigger: state
    entity_id: binary_sensor.garden_motion
    from: "off"
    to: "on"
actions:
  - action: clip_detect.analyze_image
    data:
      entity_id: camera.street
      objects: [person, car]
    response_variable: detection
  - variables:
      found: "{{ detection.objects | map(attribute='label') | list }}"
  - choose:
      - conditions: "{{ 'person' in found }}"
        sequence:
          - action: persistent_notification.create
            data:
              message: "Somebody is in the street"
      - conditions: "{{ 'car' in found }}"
        sequence:
          - action: persistent_notification.create
            data:
              message: "A car is in the street"
mode: single
```

## 7. Count the cars

Create a *Number* helper called `input_number.cars_in_the_street`. No file is
saved, because only the number matters:

```yaml
alias: Count the cars in the street
triggers:
  - trigger: time_pattern
    minutes: /15
actions:
  - action: clip_detect.analyze_image
    data:
      entity_id: camera.street
      objects: [car]
      save: never
    response_variable: detection
  - action: input_number.set_value
    target:
      entity_id: input_number.cars_in_the_street
    data:
      value: "{{ detection.objects | count }}"
mode: single
```

<img src="images/street.jpg" width="600" alt="Cars, people and a bicycle, each with its box">

## 8. Only one part of the picture

`box` contains left, top, right and bottom in pixels. This script acts only if the
object ends before pixel 480, which is half of a picture 960 pixels wide:

```yaml
alias: Somebody at the left of the garden
sequence:
  - action: clip_detect.analyze_image
    data:
      entity_id: camera.garden
    response_variable: detection
  - if: "{{ detection.objects | selectattr('box.2', 'lt', 480) | list | count > 0 }}"
    then:
      - action: persistent_notification.create
        data:
          message: "Somebody is on the left"
```

To always leave out a fixed part of the picture, use the
[zones to ignore](../README.md#zones-to-ignore) instead.

## 9. Look at all the cameras now

A script for a button or a voice assistant:

```yaml
alias: Look at all the cameras now
sequence:
  - repeat:
      for_each: [camera.garden, camera.street, camera.patio]
      sequence:
        - action: clip_detect.analyze_image
          data:
            entity_id: "{{ repeat.item }}"
          response_variable: detection
        - if: "{{ detection.detected }}"
          then:
            - action: persistent_notification.create
              data:
                title: "{{ state_attr(repeat.item, 'friendly_name') }}"
                message: "{{ detection.objects | map(attribute='label') | join(', ') }}"
```

## 10. Analyze a clip from a file

For recordings of an NVR or of another program. The file must be in the media
folder, or in one allowed by `allowlist_external_dirs`:

```yaml
alias: Check a clip in the media folder
triggers:
  - trigger: time
    at: "03:00:00"
actions:
  - action: clip_detect.analyze_video
    data:
      path: /media/demo/garden.mp4
      objects: [person, dog]
      confidence: 60
      frame_rate: 2
    response_variable: detection
  - if: "{{ detection.detected }}"
    then:
      - action: persistent_notification.create
        data:
          title: "{{ detection.label | capitalize }} in the garden"
          message: >-
            Seen {{ detection.second }} seconds into the clip,
            {{ detection.confidence }}% sure.
mode: single
```

Here the person walks in from the left and is recognized in the second frame, so
the rest of the clip is not analyzed:

<img src="images/clip.jpg" width="600" alt="The best frame of the clip, with the person in a box">

## 11. Imou and Arlo recordings

Battery cameras have no continuous stream, but they record a clip at every
movement. The two dedicated blueprints find it by themselves.

- **Clip Detect - new Arlo clip:** only the camera is needed. It starts as soon as
  hass-aarlo reports a new clip.
- **Clip Detect - Imou alert:** needs the motion sensor and the camera. It analyzes
  the picture of the alert first, so the first message arrives in a few seconds,
  and then the recording. *Actions for the picture* and *Actions for the recording*
  are separate.

The recording can also be requested by hand:

```yaml
action: clip_detect.analyze_recording
data:
  entity_id: camera.porch
  wait: 120
response_variable: detection
```

## How to find the right values

1. Set **Save files** to *Always* for a day, and leave the confidence at 50%.
2. Look at the pictures in **Media**, folder `clip_detect`.

   <img src="images/en/media.png" width="700" alt="Saved pictures and clips in the media browser">

3. Change one thing at a time:

| What you see | What to change |
|---|---|
| The same object is always mistaken | A zone to ignore around it |
| Wrong detections in different places, all below 65% | Minimum confidence 65% |
| Real people missed, with `confidence` between 35 and 50 | Minimum confidence 35% for that camera |
| Fast passages missed in clips | Frames per second 2 |
| The box is in an early frame, with a person half visible | Stop confidence 90% |
| Analyses are too slow | Maximum frame width 960, or stop confidence 70% |

4. Set **Save files** back to *Only when something is found*.
