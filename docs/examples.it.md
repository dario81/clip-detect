# Esempi

*[Read in English](examples.md) · [Torna alla guida](../README.it.md)*

Ogni esempio si può incollare in Home Assistant: crea un'automazione (o uno script,
dove indicato), apri il menu in alto a destra, scegli **Modifica in YAML** e
sostituisci i nomi delle entità con i tuoi.

1. [Avviso quando compare una persona, senza YAML](#1-avviso-quando-compare-una-persona-senza-yaml)
2. [Provare a mano e leggere la risposta](#2-provare-a-mano-e-leggere-la-risposta)
3. [Foto sul telefono quando suonano](#3-foto-sul-telefono-quando-suonano)
4. [Foto e filmato su Telegram](#4-foto-e-filmato-su-telegram)
5. [Ultimo rilevamento su una plancia](#5-ultimo-rilevamento-su-una-plancia)
6. [Azioni diverse per persone e auto](#6-azioni-diverse-per-persone-e-auto)
7. [Contare le auto](#7-contare-le-auto)
8. [Solo una parte dell'immagine](#8-solo-una-parte-dellimmagine)
9. [Guardare subito tutte le telecamere](#9-guardare-subito-tutte-le-telecamere)
10. [Analizzare un filmato da un file](#10-analizzare-un-filmato-da-un-file)
11. [Filmati Imou e Arlo](#11-filmati-imou-e-arlo)

[Come trovare i valori giusti](#come-trovare-i-valori-giusti)

## 1. Avviso quando compare una persona, senza YAML

Al blueprint *Clip Detect - snapshot on motion* servono un sensore di movimento e una
telecamera. Possono essere di marche diverse.

1. Copia la cartella `blueprints/automation/clip_detect` nella stessa cartella della
   tua configurazione.
2. Apri **Impostazioni → Automazioni e scenari → Progetti** e scegli
   *Clip Detect - snapshot on motion*.
3. Scegli sensore e telecamera, e aggiungi cosa fare quando si trova qualcosa.

<img src="images/it/blueprint.png" width="700" alt="Il blueprint con un sensore, una telecamera e un'azione">

Nei testi delle azioni puoi usare il risultato, che si chiama `detection`:

| Testo | Diventa |
|---|---|
| `{{ detection.label }}` | person |
| `{{ detection.confidence }}` | 79 |
| `{{ detection.image }}` | il percorso della foto con il riquadro |

Con il titolo `{{ detection.label | capitalize }} in the garden` e il messaggio
`{{ detection.confidence }}% sure`, il risultato è la seconda di queste notifiche:

<img src="images/it/notifications.png" width="330" alt="Notifiche create dagli esempi">

**Pause** è il tempo minimo tra due analisi: aumentalo se qualcuno che lavora in
giardino provoca troppi avvisi.

## 2. Provare a mano e leggere la risposta

Prima di scrivere un'automazione, prova l'azione. Apri lo [strumento Azioni](https://my.home-assistant.io/redirect/developer_services/), scegli *Analizza foto*, indica una telecamera e premi
**Esegui azione**:

<img src="images/it/response.png" width="700" alt="L'azione e la sua risposta">

La risposta dice cosa è stato trovato, con quanta sicurezza, in che punto della foto
e dove è stato salvato il file.

## 3. Foto sul telefono quando suonano

Sostituisci `notify.mobile_app_phone` con l'azione del tuo telefono. L'app può
mostrare le foto della cartella multimediale se `/media/` è scritto `/media/local/`.

```yaml
alias: Chi è alla porta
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
          title: C'è qualcuno alla porta
          message: "Sicurezza {{ detection.confidence }}%"
          data:
            image: "{{ detection.image | replace('/media/', '/media/local/') }}"
```

## 4. Foto e filmato su Telegram

Sono le azioni da mettere in un blueprint, qui quello per Arlo. Sostituisci
`notify.my_chat` con l'entità della tua chat.

```yaml
- action: telegram_bot.send_photo
  data:
    entity_id: notify.my_chat
    file: "{{ detection.image }}"
    caption: "Persona rilevata ({{ detection.confidence }}%)"
  continue_on_error: true
- action: telegram_bot.send_video
  data:
    entity_id: notify.my_chat
    file: "{{ detection.video }}"
    caption: "Filmato delle {{ (detection.clip_start | string)[11:16] }}"
  continue_on_error: true
```

`continue_on_error` invia il filmato anche se la foto non parte. Un'istantanea non ha
filmato: `detection.video` esiste solo per le registrazioni.

## 5. Ultimo rilevamento su una plancia

<img src="images/it/dashboard.png" width="700" alt="Plancia con l'ultimo rilevamento e il numero di auto">

1. Aggiungi l'integrazione **Local file** con una foto qualsiasi della cartella
   multimediale e chiama la sua telecamera `camera.last_detection`.
2. Crea questa automazione, che ogni volta le assegna la foto nuova:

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

3. Aggiungi una scheda *Entità Immagine* con `camera.last_detection`.

La foto sparisce se il suo file viene eliminato: se i rilevamenti sono rari, aumenta i
**Giorni di conservazione**.

## 6. Azioni diverse per persone e auto

`detection.label` è solo il rilevamento migliore. Per sapere tutto ciò che è stato
trovato usa l'elenco `detection.objects`:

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

## 7. Contare le auto

Crea un aiutante *Numero* chiamato `input_number.cars_in_the_street`. Non si salva
nessun file, perché interessa solo il numero:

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

<img src="images/street.jpg" width="600" alt="Auto, persone e una bicicletta, ognuna con il suo riquadro">

## 8. Solo una parte dell'immagine

`box` contiene sinistra, alto, destra e basso in pixel. Questo script agisce solo se
l'oggetto finisce prima del pixel 480, cioè metà di un'immagine larga 960:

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

Per escludere sempre una parte fissa dell'immagine usa invece le
[zone da ignorare](../README.it.md#zone-da-ignorare).

## 9. Guardare subito tutte le telecamere

Uno script per un pulsante o un assistente vocale:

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

## 10. Analizzare un filmato da un file

Per le registrazioni di un NVR o di un altro programma. Il file deve essere nella
cartella multimediale o in una consentita da `allowlist_external_dirs`:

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

Qui la persona entra da sinistra e viene riconosciuta nel secondo fotogramma, quindi
il resto del filmato non viene analizzato:

<img src="images/clip.jpg" width="600" alt="Il fotogramma migliore del filmato, con la persona nel riquadro">

## 11. Filmati Imou e Arlo

Le telecamere a batteria non hanno un flusso continuo, ma registrano un filmato a ogni
movimento. I due blueprint dedicati lo trovano da soli.

- **Clip Detect - new Arlo clip:** basta la telecamera. Parte appena hass-aarlo
  segnala un filmato nuovo.
- **Clip Detect - Imou alert:** servono il sensore di movimento e la telecamera.
  Analizza prima la foto dell'avviso, così il primo messaggio arriva in pochi secondi,
  poi la registrazione. *Actions for the picture* e *Actions for the recording* sono
  separate.

La registrazione si può chiedere anche a mano:

```yaml
action: clip_detect.analyze_recording
data:
  entity_id: camera.porch
  wait: 120
response_variable: detection
```

## Come trovare i valori giusti

1. Imposta **Salva i file** su *Sempre* per un giorno e lascia la sicurezza al 50%.
2. Guarda le foto in **Media**, cartella `clip_detect`.

   <img src="images/it/media.png" width="700" alt="Foto e filmati salvati">

3. Cambia una cosa alla volta:

| Cosa vedi | Cosa cambiare |
|---|---|
| Sempre lo stesso oggetto scambiato per altro | Una zona da ignorare attorno a esso |
| Errori in punti diversi, tutti sotto il 65% | Sicurezza minima 65% |
| Persone vere non viste, con `confidence` tra 35 e 50 | Sicurezza minima 35% per quella telecamera |
| Passaggi veloci non visti nei filmati | 2 fotogrammi al secondo |
| Il riquadro è in un fotogramma iniziale, con la persona visibile a metà | Sicurezza per fermarsi 90% |
| Analisi troppo lente | Larghezza massima 960, o sicurezza per fermarsi 70% |

4. Rimetti **Salva i file** su *Solo quando si trova qualcosa*.
