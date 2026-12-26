# Clip Detect

*[Read in English](README.md)*

Un'integrazione per Home Assistant che cerca persone, veicoli, animali e altri
oggetti nelle **foto e nei filmati** delle telecamere, usando un server di analisi
nella tua rete. È pensata soprattutto per le telecamere a batteria, che non hanno
un flusso continuo: analizza il filmato che registrano.

<img src="docs/images/clip.jpg" width="700" alt="Una persona in un giardino, trovata e riquadrata da Clip Detect">

- Si configura tutto dall'interfaccia.
- Lavora sull'istantanea di qualsiasi telecamera, su file, indirizzi e libreria multimediale.
- Trova da sola i filmati delle telecamere **Imou** e **Arlo**.
- Restituisce il fotogramma migliore, con un riquadro attorno a ciò che ha trovato, e il filmato in MP4.
- Foto e filmati vengono inviati solo al server di analisi che scegli tu.

> **Stato:** prima versione. È stata provata con Blue Onyx. CodeProject.AI Server
> e DeepStack offrono la stessa interfaccia ma non sono stati provati.

## Due progetti che lavorano insieme

| Progetto | Che cos'è | Che cosa fa |
|---|---|---|
| [Clip Detect](https://github.com/dario81/clip-detect/blob/main/README.it.md) | Integrazione | Prende foto e filmati dalle telecamere, invia i fotogrammi da analizzare e dà alle automazioni il risultato, la foto con il riquadro e il filmato. |
| [Blue Onyx per Home Assistant](https://github.com/dario81/blue-onyx-app/blob/main/README.it.md) | App | Riceve ogni fotogramma e risponde con gli oggetti trovati e la loro posizione. |

`telecamera → Clip Detect → Blue Onyx → Clip Detect → la tua automazione`

Per usarli insieme, tutto dentro Home Assistant:

1. Installa e avvia l'[app Blue Onyx](https://github.com/dario81/blue-onyx-app/blob/main/README.it.md#installazione), poi copia l'indirizzo che trovi nel suo registro.
2. Installa [Clip Detect](https://github.com/dario81/clip-detect/blob/main/README.it.md#installazione) e inserisci quell'indirizzo.
3. Aggiungi le telecamere in Clip Detect e crea un'automazione da uno dei suoi blueprint.

Ognuno funziona anche da solo: Clip Detect accetta un server Blue Onyx su un altro computer, e
l'app accetta immagini da altri programmi.

**Contenuto:** [Requisiti](#requisiti) · [Installazione](#installazione) · [Primo rilevamento](#primo-rilevamento) · [Impostazioni](#impostazioni) · [Azioni](#azioni) · [**Esempi**](docs/examples.it.md) · [Problemi comuni](#problemi-comuni)

## Requisiti

- Home Assistant 2026.10 o successivo.
- Un server con l'interfaccia di DeepStack (`/v1/vision/detection`), come
  [Blue Onyx](https://github.com/xnorpx/blue-onyx). Con Home Assistant OS
  (Intel o AMD) può funzionare come app: vedi
  [Blue Onyx per Home Assistant](https://github.com/dario81/blue-onyx-app).
- Per i filmati Imou: l'integrazione ufficiale *Imou Life*. Per le foto degli
  avvisi serve anche il suo push degli eventi.
- Per i filmati Arlo: [hass-aarlo](https://github.com/twrecked/hass-aarlo).

## Installazione

**HACS:** aggiungi questo repository come repository personalizzato di tipo
*Integrazione*, installa *Clip Detect* e riavvia Home Assistant.

**A mano:** copia `custom_components/clip_detect` nella cartella
`custom_components` della tua configurazione e riavvia Home Assistant.

Poi apri **Impostazioni → Dispositivi e servizi → Aggiungi integrazione → Clip
Detect** e inserisci l'indirizzo del server, per esempio
`http://192.168.1.10:32168`. Se usi l'app Blue Onyx, l'indirizzo è nel suo
registro. La connessione viene provata prima di salvare.

<img src="docs/images/it/server.png" width="430" alt="Finestra con l'indirizzo del server di analisi">

## Primo rilevamento

1. Apri lo [strumento Azioni](https://my.home-assistant.io/redirect/developer_services/) e scegli *Analizza foto*.
2. Indica una telecamera e premi **Esegui azione**.
3. Leggi la risposta: `detected: true` significa che è stato trovato qualcosa. La foto con il
   riquadro è in **Media**, cartella `clip_detect`.

<img src="docs/images/it/response.png" width="700" alt="L'azione e la sua risposta">

Per essere avvisato in automatico continua con il
[primo esempio](docs/examples.it.md#1-avviso-quando-compare-una-persona-senza-yaml), che non richiede YAML.

## Impostazioni

Sono tutte nella pagina dell'integrazione. In `configuration.yaml` non va scritto
nulla.

<img src="docs/images/it/integration.png" width="700" alt="La pagina dell'integrazione con due telecamere">

### Impostazioni generali

Si aprono con l'ingranaggio accanto a *Clip Detect*.

| Impostazione | Predefinito | Significato |
|---|---|---|
| Oggetti | persona | Cosa cercare. Vuoto significa qualsiasi oggetto. Puoi scrivere nomi non in elenco, come li chiama il modello del tuo server |
| Sicurezza minima | 50% | Sotto questo valore un rilevamento non conta |
| Sicurezza per fermarsi | 80% | Quando un fotogramma la raggiunge, il resto del filmato viene saltato |
| Fotogrammi al secondo | 1 | Fotogrammi analizzati per ogni secondo di filmato |
| Larghezza massima dei fotogrammi | 1280 px | Quelli più grandi vengono prima ridotti |
| Disegna i riquadri | sì | Riquadro e percentuale attorno a ogni oggetto |
| Salva i file | quando si trova qualcosa | Oppure sempre, oppure mai |
| Cartella | `clip_detect` | Dentro la cartella dei file multimediali |
| Giorni di conservazione | 7 | I file più vecchi vengono eliminati al salvataggio successivo. 0 li conserva per sempre |

<details><summary>Mostra la finestra</summary>

<img src="docs/images/it/settings.png" width="430" alt="Impostazioni generali">

</details>

### Impostazioni di una telecamera

**Aggiungi telecamera** imposta oggetti, sicurezza e **zone da ignorare** solo per
quella telecamera. Ciò che lasci vuoto segue le impostazioni generali. Ciò che
indica un'azione prevale su entrambe. Per esempio, con un minimo generale del 50% e del
60% per il portico, un'azione che chiede il 75% usa il 75%.

<img src="docs/images/it/camera.png" width="430" alt="Impostazioni di una telecamera, con una zona da ignorare">

### Zone da ignorare

Una zona è un rettangolo `x1,y1,x2,y2` in percentuale dell'immagine, dall'angolo in
alto a sinistra: `0,0,50,40` è la metà sinistra del 40% superiore. Si ignorano solo
gli oggetti **interamente** dentro la zona, quindi una persona che ci passa davanti
viene trovata lo stesso. Le zone servono per ciò che sembra sempre una persona: una
statua, un appendiabiti, un tronco.

<img src="docs/images/zones.jpg" width="700" alt="Una foto con le percentuali e una zona attorno a un pilastrino">

In questa foto la zona `60,55,70,75` copre il pilastrino di pietra: va dal 60% al 70% della
larghezza e dal 55% al 75% dell'altezza. La persona sul vialetto viene trovata normalmente.

Lascia un po' di margine attorno all'oggetto: se il suo riquadro esce dalla zona, non viene ignorato.

## Azioni

| Azione | A cosa serve |
|---|---|
| `clip_detect.analyze_image` | Istantanea di una telecamera, oppure foto da file, indirizzo o libreria multimediale |
| `clip_detect.analyze_video` | Filmato da file, indirizzo (anche HLS) o libreria multimediale |
| `clip_detect.analyze_recording` | Registrazione di una telecamera Imou o Arlo |
| `clip_detect.analyze_imou_alert` | Foto scattata da una telecamera Imou all'avviso (sperimentale) |

Campi comuni a tutte: `objects`, `confidence`, `ignore_zones`, `annotate`, `save`.
I filmati hanno anche `stop_confidence` e `frame_rate`.

| Campo | Azioni | Significato |
|---|---|---|
| `entity_id` | tutte | La telecamera. In `analyze_video`, o insieme a un file o indirizzo, sceglie solo le impostazioni e il nome del file |
| `url`, `path`, `media_content_id` | `analyze_image`, `analyze_video` | Dove si trova il file; uno solo |
| `since` | `analyze_recording` | Istante del movimento (Imou). Se manca: adesso. Arlo dà sempre l'ultimo filmato |
| `wait` | `analyze_recording` | Quanti secondi aspettare il filmato (Imou). Predefinito: 90 |

`path` deve essere in una cartella che Home Assistant può leggere. Quella dei file
multimediali va sempre bene.

### Risposta

```yaml
detected: true
label: person          # il rilevamento migliore, anche sotto il minimo
confidence: 88
objects:               # solo quelli sopra il minimo
  - {label: person, confidence: 88, box: [412, 180, 540, 520]}
image: /media/clip_detect/porch_20260105-181549-123456.jpg
video: /media/clip_detect/porch_20260105-181549-123456.mp4
second: 3.0            # posizione del fotogramma; solo filmati, come ciò che segue
frames: 12
analyzed: 4
clip_start: "2026-01-05T18:15:40+01:00"
clip_end: null
timings: {wait: 0.0, fetch: 1.1, attempts: 1, analysis: 1.6, total: 2.7}
```

`image` e `video` sono `null` quando non è stato salvato nulla.

## Esempi

Gli [**esempi**](docs/examples.it.md) spiegano passo per passo come:

- ricevere un avviso quando compare una persona, senza YAML;
- inviare foto e filmato al telefono o su Telegram;
- mostrare l'ultimo rilevamento su una plancia;
- agire in modo diverso per persone e auto, contare le auto, guardare solo una parte dell'immagine;
- analizzare file e filmati Imou e Arlo;
- trovare i valori giusti per le tue telecamere.

<img src="docs/images/it/dashboard.png" width="700" alt="Plancia con l'ultimo rilevamento e il numero di auto">

In [`blueprints/automation/clip_detect`](blueprints/automation/clip_detect) ci sono automazioni pronte:

| Blueprint | A cosa serve |
|---|---|
| `snapshot.yaml` | Qualsiasi telecamera con un sensore di movimento |
| `arlo.yaml` | Ogni nuovo filmato di una telecamera Arlo |
| `imou.yaml` | Avvisi Imou: prima la foto, poi la registrazione |

## Problemi comuni

| Problema | Cosa controllare |
|---|---|
| *Il server non è raggiungibile* | Indirizzo e porta, e che il server sia acceso. Assegnagli un IP fisso |
| Qualcosa viene sempre scambiato per una persona | Aggiungi una zona da ignorare o alza la sicurezza minima |
| Una persona non viene vista | Aumenta i fotogrammi al secondo o abbassa il minimo. `confidence` nella risposta dice quanto mancava |
| Imou: *nessun avviso recente con foto* | Il push degli eventi deve essere attivo e arrivare a Home Assistant |
| Imou: *nessuna registrazione per quell'istante* | La telecamera deve avere la scheda di memoria. Aumenta `wait` |
| Arlo: lo stesso filmato due volte | Usa il blueprint: Arlo rinnova gli indirizzi dei vecchi filmati |
| Telegram o altri rifiutano il file | La cartella deve essere in `allowlist_external_dirs`, tranne quella dei file multimediali |

Per avere i dettagli nel registro:

```yaml
action: logger.set_level
data:
  custom_components.clip_detect: debug
```

A questo livello il registro contiene nomi di file e risultati, non indirizzi o chiavi.

## Limiti noti

- La lettura delle foto degli avvisi Imou si basa su un formato non documentato e su
  parti interne dell'integrazione Imou. Un aggiornamento può romperla. Le
  registrazioni continuano a funzionare.
- Imou consegna i filmati in tempo reale: 20 secondi di filmato ne richiedono almeno altrettanti.
- Le playlist HLS cifrate o con intervalli di byte non sono supportate.
- Di un filmato si analizzano al massimo 600 fotogrammi.
- Le foto possono avere al massimo 30 MB e 50 megapixel, i filmati 500 MB, una
  telecamera 50 zone da ignorare.
- Le playlist, i reindirizzamenti e gli indirizzi inviati da Imou e Arlo possono
  portare a internet, ma non ad altri dispositivi della rete di casa. Un indirizzo
  che scrivi tu può essere locale.
- Un filmato che non si può convertire in MP4 viene analizzato ma non salvato.
- Qualsiasi utente di Home Assistant che può eseguire azioni può fargli leggere un
  indirizzo o un file consentito.
- Quando riprendi delle persone, rispetta le norme sulla privacy del luogo in cui vivi.

## Sviluppo

Vedi [docs/development.md](docs/development.md) (in inglese). Distribuito con
[licenza MIT](LICENSE). Le foto degli esempi sono [CC0](docs/images/SOURCES.md).
