# Stencilo

[![self-tests](https://github.com/alexwest1981/stencilo/actions/workflows/test.yml/badge.svg)](https://github.com/alexwest1981/stencilo/actions/workflows/test.yml)

Tatueringsstenciler från Linux. Ett motiv eller en hel komposition läggs ut i
**exakt millimeter** på ett A4-ark, görs om till ren line art och skrivs ut på en
termisk A4-skrivare (203 dpi, M08F-klassen via USB). Byggdes för att ersätta
mobilappen när plattan lade av — samma arbetsflöde, men på datorn och utan
prenumeration.

![Stencilo](docs/screenshot.png)

## Vad den gör

**Arket och måtten**
- Vitt A4-ark i skala 1:1 mot skrivhuvudet: 208 × 297 mm (1664 × 2374 dots).
- Motivets storlek anges i **bredd i mm**; höjden följer proportionerna.
- Live-mätning på arket: `120.0 × 96.0 mm · vid 64, 25 mm på ark 208 × 297 mm`,
  plus varning `⚠ utanför arket` när något hamnar utanför papperet.
- 10 mm-rutnät, fri rotation ±45°, 90°-steg, dra med musen, skrolla för att skala.

**Bild till stencil**
- `Auto`, `Tröskel`, `Kontur`, `Skiss`, `Skarp`, `Invertera` och `Line draft`
  (HED-nätverk, lokalt, ingen molntjänst).
- Reglagen **Styrka** (hur mycket som blir svart) och **Detalj** (hur fina linjer
  som överlever), plus **Ljus**, **Kontrast** och **Tjocklek** (växer/krymper
  linjerna ett par pixlar).
- **Beskär tomma kanter** för fotat papper eller scannad teckning.
- Hård tröskel överallt — ingen dither, för stenciler ska vara helsvarta.
- Ångra/gör om (Ctrl+Z / Ctrl+Shift+Z), 40 steg.

**Flera ark**
- `Dela över flera ark` räknar själv ut hur många ark motivet behöver
  (`ceil(bredd/208) × ceil(höjd/297)`), delar jämnt med **5 mm överlapp** och
  sätter **passkors** i hörnen utanför motivet.
- Utskriften blir en kö: *ark 1/3 → lägg i nästa papper → ark 2/3 …*

**Text och typsnitt**
- Textmotiv med valfritt typsnitt, samma mm-styrning som bilder.
- `Typsnitt …` öppnar **dafont inuti appen** (inbäddad webbläsare). Klickar du
  Download packas zip-filen upp automatiskt, typsnittet läggs i
  `~/.local/share/fonts/stencil`, `fc-cache` körs och det blir valbart direkt —
  även för Inkscape och GIMP.

**Mallar**
- `Spara som mall` lägger valt motiv (eller hela arket) i
  `~/.local/share/stencilo/templates`; listan + `Infoga mall` sätter tillbaka det.

**AI-motiv**
- Tjänst, modell och prompt i panelen; bilden läggs in som ett vanligt motiv.
- **Lokal agent först**: appen letar vid start efter en OpenAI-kompatibel agent
  (OmniRoute `:20128`, Ollama `:11434`, `:8080`) och använder den automatiskt om
  den svarar 200. Ingen nyckel behövs då.
- **Annars letar den upp en nyckel som redan finns på maskinen** —
  `GEMINI_API_KEY`/`GOOGLE_API_KEY`/`OPENROUTER_API_KEY`/`OPENAI_API_KEY` i miljön
  eller i `~/.hermes/.env` — väljer tjänst efter den och fyller i fältet. Notisen
  säger var nyckeln hittades.
- Hittar den inget visas rakt ut att du måste ange API-nyckel. Tjänster: Gemini,
  OpenRouter (15 bildmodeller), OpenAI.
- Fel översätts till begriplig text: `429` = kvoten slut, `402` = inga krediter,
  `401` = nyckeln avvisad.
- Egen agent: `STENCILO_AGENT=http://…/v1` och `STENCILO_AGENT_KEY=…`.

**Utskrift**
- USB-serie `0483:5740`, ESC/POS-raster, täthet 1–8.
- Spegelvändning av som standard (arket blir som på skärmen); kryssrutan
  `Spegelvänd (transferpapper)` vänder det för papper som läggs med baksidan mot huden.
- `Spara preview …` skriver samma PNG som skrivs ut.
- Projekt sparas som `.stencil` (JSON) — öppna igen och fortsätt.
- PDF kan läggas in som motiv (renderas via ghostscript i 203 dpi).

## Installation

Kräver Linux med Python 3.11+ (utvecklad på Omarchy/Arch, Python 3.14).

```bash
git clone https://github.com/alexwest1981/stencilo.git stencilo && cd stencilo
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

sudo ./sudo-setup.sh        # udev-regel + CUPS-kö, behövs en gång
./stencilo                  # startar appen
```

`sudo-setup.sh` lägger en udev-regel för `0483:5740` (grupp `wheel`, `0660`,
symlink `/dev/m08f`) och skapar CUPS-kön `M08F`. Skrivaren ska stå i USB-läge
(solid röd lampa) för att dyka upp som `/dev/ttyACM0`.

Vill du ha genväg i menyn: kopiera `packaging/stencilo.desktop` till
`~/.local/share/applications/` och rätta sökvägarna.

### Line draft (HED) — en fil måste läggas dit

`models/hed_lite_model_quantize.tflite` (346 kB, HED-lite, 256×256) är extraherad
ur en leverantörsapp och publiceras **inte** i det här repot. Lägg den i `models/`
om du har rätt att använda den. Utan filen fungerar allt annat; `Line draft` säger
då `Line draft-modellen saknas`.

## Använda appen

1. `+ Bild` (eller dra in filen) → ange bredd i mm.
2. Välj stil, dra i **Styrka**/**Detalj** tills linjerna blir som du vill.
3. `Skriv ut` (Ctrl+P) — eller `Dela över flera ark` först om motivet är större
   än ett ark.

Kommandon: `Ctrl+O` bild, `Ctrl+P` skriv ut, `Ctrl+S` spara projekt, `Ctrl+D`
duplicera, `Del` ta bort, `Ctrl+Z`/`Ctrl+Shift+Z` ångra/gör om.

## CLI

Samma kärna utan fönster:

```bash
.venv/bin/python stencil.py motiv.png --mm 100 --style "Line draft" --density 6
.venv/bin/python stencil.py motiv.png --mm 150 --threshold 140 --mirror --dry-run
```

`--style`, `--detail`, `--threshold`, `--density`, `--feed`, `--mirror`,
`--dry-run` (bara preview + `.bin`).

## Självtest

Fyra körbara kontroller, inga ramverk — körs även i CI vid varje push:

```bash
.venv/bin/python stencil.py --self-test        # geometri, spegling, ESC/POS-jobb
.venv/bin/python stencil_gui.py --self-test    # motiv, rotation, flera ark, passkors
.venv/bin/python fontshop.py                   # zip-import, zip-slip, idempotens
.venv/bin/python online.py                     # Gemini/OpenAI/agent mot mock-server
```

## Filer och inställningar

| Sökväg | Innehåll |
|---|---|
| `~/.config/stencilo/stencilo.conf` | täthet, bredd, tjänst/modell för AI, API-nyckel |
| `~/.config/m08f/config.json` | enhetsnod, baud, skrivhuvudets bredd |
| `~/.local/share/fonts/stencil/` | hämtade typsnitt (`incoming/` = nedladdningar) |
| `~/.local/share/stencilo/templates/` | sparade mallar |

## Fel och fixar

- **Skrivaren hittas inte** — den enumererar bara i USB-läge (solid röd). Kontrollera
  `lsusb | grep 0483:5740` och `ls -l /dev/ttyACM0` (ska vara `root wheel 0660`).
- **`Permission denied` på /dev/ttyACM0`** — kör `sudo ./sudo-setup.sh` igen.
- **Blek eller gråprickig utskrift** — höj tätheten (6–8) och **Styrka**; appen
  använder hård tröskel, aldrig dither.
- **Ingen AI-agent hittad** — notisen i panelen säger det; klistra in Gemini- eller
  OpenAI-nyckel, eller starta din lokala agent och starta om appen.

## Uppbyggnad

```
stencil.py        kärna: mm-geometri, tröskel, HED, ESC/POS-jobb, CLI
stencil_gui.py    editorn: motiv, ark, flera ark, mallar, utskrift (PyQt6)
fontshop.py       zip/ttf -> typsnittsmappen
online.py         bildgenerering (lokal agent, Gemini, OpenAI)
m08f-printer/     tredjepartsdrivrutin för skrivarprotokollet (MIT, se nedan)
models/           HED-modellen (se ovan)
```

## Tack

- [`M-Wham/m08f-printer`](https://github.com/M-Wham/m08f-printer) — MIT-licensierad
  Linux-drivrutin, CLI och CUPS-backend för M08F; ligger som `m08f-printer/` med
  egen LICENSE.
- HED (Holistically-Nested Edge Detection) — kantdetekteringen i `Line draft`.
- dafont.com för typsnitten; appen visar deras sajt och hämtar bara det du själv
  klickar på.

## Licens

MIT — se [LICENSE](LICENSE).

---

### English summary

Stencilo is a Linux desktop app that turns images into tattoo stencils and prints
them on a 203 dpi USB thermal A4 printer: exact millimetre placement on a
208 × 297 mm sheet, local line-art conversion (HED), text with fonts fetched from
an embedded browser, tiling a large motif across several sheets with registration
marks, templates, optional AI image generation via a local agent or a Gemini/OpenAI
key, and ESC/POS printing with a hard threshold (never dither). PyQt6 + Pillow, no
cloud dependency, MIT licensed.
