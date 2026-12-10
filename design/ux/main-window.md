# Stencilo — huvudfönster (editor)

Status: godkänd av användaren · Datum: 2026-12-09 · Täckt av: `stencil_gui.py`
Storlek: 1000×640 default, fritt skalbar. Tema: mörkt (appens QSS).

## 1. Intent & användningsmål

En skärm, en uppgift: **sätt ett motiv i exakt rätt storlek mot ett A4-ark
och skriv ut det som tatueringsstencil.** Användaren är tatuerare; arbetsflödet
är bild in → mått i mm → förhandsgranskning 1:1 mot arket → utskrift.
Allt annat (AI-generering, fonter, mallar, tiling) är hjälpmedel in i samma flöde,
inte egna skärmar.

Krav som styr designen:
- Storlek visas **alltid i mm** (bredd × höjd, position på arket) — aldrig gissning.
- Utskrift är speglad som standard (stencil läses rätt på huden) — en checkbox, inte ett kommando att komma ihåg.
- "Skickat" betyder bara att data skrevs till porten; appen säger "kontrollera arket", aldrig "klart" före papper.

## 2. Layout

```
┌──────────────────────────────────────────────┬────────────────┐
│                                              │ [+ Bild][+ Text]│  flygande rad
│                                              │ [Typsnitt …]    │
│              CANVAS (stretch 1)              ├────────────────┤
│          ark 208 × 297 mm @ 203 dpi          │ Motiv           │
│          rutnät 10 mm (toggle)               │  Bredd [mm]     │
│          streckad ram + hörnhandtag          │  Stil           │
│          + måttetikett på markerad ram       │  Styrka ──●──   │
│                                              │  Detalj ──●──   │
│                                              │  [Rotera 90°]   │
│                                              │  [Duplicera][Ta bort]
│                                              │  "120 × 85 mm · vid X, Y" │
│                                              ├────────────────┤
│                                              │ Justera         │
│                                              │  Ljus/Kontrast/ │
│                                              │  Tjocklek/Vinkel│
│                                              │  Beskär kanter  │
│                                              │  [Ångra][Gör om]│
│                                              ├────────────────┤
│                                              │ Text (endast    │
│                                              │  vid textmotiv) │
│                                              │  Typsnitt/Ord   │
│                                              ├────────────────┤
│                                              │ AI-motiv        │
│                                              │  Tjänst/Modell/ │
│                                              │  Nyckel/Motiv   │
│                                              │  [Skapa motiv]  │
│                                              │  notisrad       │
│                                              ├────────────────┤
│                                              │ Utskrift        │
│                                              │  [ ] Rutnät     │
│                                              │  [Skriv ut]     │
│                                              │  [Dela över     │
│                                              │   flera ark]    │
│                                              │  [Förhandsgranska]│
│                                              │  [Spara/Öppna]  │
│                                              │  [Spara mall]   │
│                                              │  Mall [▼]       │
│                                              │  [Infoga mall]  │
│                                              ├────────────────┤
│                                              │ statusrad       │
│                                              │ hintrad         │
└──────────────────────────────────────────────┴────────────────┘
 Panel: QScrollArea 300 px, innehåll 272 px — scrollar när fönstret krymper.
```

### Zon-diagram (zonerna är stabila — panelen scrollar, canvas aldrig)
| Zon | Innehåll | Funktion |
|---|---|---|
| Canvas | arket, motiv, ram, etikett | placera/skala/rotera direkt |
| Panel-topp | + Bild / + Text / Typsnitt… | skapa nytt — det enda ingångssteget |
| Motiv | bredd mm, stil, styrka tröskel, detalj, rotate, duplicera/ta bort, mått | inställningar för markerat objekt |
| Justera | ljus, kontrast, tjocklek, vinkel, beskär, ångra/gör om | finjustering av bilden |
| Text | typsnitt, ord | visas bara när textobjekt är markerat |
| AI-motiv | tjänst, modell, nyckel, prompt, notis | generera → motiv på canvas |
| Utskrift | rutnät, skriv ut, tiling, förhandsvisning, spara/öppna, mallar | utdata |
| Statusrad | en rad längst ned i panelen | senaste resultat/fel, aldrig modal |

## 3. Komponentinventering

| Komponent | Typ | Anteckning |
|---|---|---|
| Canvas | custom widget (QWidget) | ark 1664×2374 dots = 208×297 mm @203 dpi; zoom följer fönster |
| Urvalsram | målad overlay | streckad + 4 hörnhandtag + måttetikett "W × H mm" |
| Måttetikett (panel) | QLabel | `"120 × 85 mm · vid 30, 40 mm på ark 208 × 297 mm"` + `⚠ utanför arket` vid överhäng |
| Bredd | spinbox, mm | spann 5–1200 (tiling kräver >208) |
| Stil | combobox | Auto, Tröskel, Kontur, Skiss, Skarp, Invertera, Line draft (HED) |
| Styrka | slider 0–255 + sifferlabel | tröskel |
| Detalj | slider 0–100 + sifferlabel | bara Line draft (HED-blur) |
| Ljus/Kontrast/Tjocklek/Vinkel | slider + sifferlabel | ±100 / ±10 steg / ±45° |
| Text: Typsnitt/Ord | QFontComboBox + line edit | fontshop-fonter + systemfonter |
| AI: Tjänst | combobox | Agy (pri 0), Agent (lokal), OpenRouter, Gemini, OpenAI |
| AI: Modell | line edit | disabled för Agy; default per tjänst |
| AI: Nyckel | line edit (lösenord) | disabled när agent/agy vald; sparas bara om användaren skrivit in den |
| AI-notis | QLabel | berättar varifrån tjänst/nyckel kom, t.ex. "OpenRouter-nyckel hittad i ~/.hermes/.env" |
| Densitet | slider 1–8 (default 6) | ESC/POS-densitet |
| Spegling | checkbox (default på) | vänder canvas horisontellt före utskrift |
| Rutnät | checkbox | 10 mm-linjer på canvas |
| Mallar | combobox + 2 knappar | spara markerat som mall / infoga mall som nytt objekt |
| Statusrad | QLabel (2 stilar: status/fel) | alltid en rad, aldrig dialog |

## 4. Interaktionsflöden

### 4.1 Basflöde: bild → mått → utskrift
1. `+ Bild` (eller dra fil till fönstret) → objekt läggs centrerat på canvas, markeras.
2. Dra för att flytta; dra hörnhandtag för skala (behåller proportion); hjul över objekt = storlek.
3. Panelen visar live `W × H mm · vid X, Y mm`. Överhäng → `⚠ utanför arket`.
4. `Skriv ut` → kompositerar alla motiv, speglar, skickar till `/dev/ttyACM0`.
   Status: `Skickat – kontrollera arket` (aldrig "klart" före papper).

### 4.2 AI-generering (auto-val vid start, i prioritetsordning)
1. Lokal agent (OmniRoute :20128 / Ollama :11434 / :8080) svarar 200 på `/models` → **Agent**, ingen nyckel.
2. Annars: finns `agy` på maskinen → **Agy** (Gemini Pro-prenumeration, nano-banana-3 via CLI, ingen nyckel, modellfält disabled).
3. Annars: nyckel i miljön eller `~/.hermes/.env` (OpenRouter > Gemini > OpenAI) → tjänst förvald, fält ifyllt, notis namnger källan. Nyckeln kopieras **inte** till appens conf.
4. Ingenting hittat → notis "ingen lokal agent hittad – ange API-nyckel".
5. Användaren byter tjänst manuellt när som helst; `Skapa motiv` lägger svaret som nytt bildmotiv.
6. Fel översätts: 429 = kvot slut, 402 = inga krediter, 401 = nyckel avvisad, övrigt = rå kod + kort detalj.

### 4.3 Flerark (tiling)
1. Motiv större än arket (eller tryck `Dela över flera ark`) → `split_sheets()` skär med 5 mm överlapp.
2. Passkors (±16 px) utanför motivet på varje snitt.
3. Utskrift blir kö: `ark 1/3 → 2/3 → 3/3`; statusraden säger "lägg i nästa papper och tryck Skriv ut". Appen matar aldrig om automatiskt.

### 4.4 Text & fonter
1. `+ Text` → textobjekt med `QFontComboBox`; `Typsnitt …` öppnar inbäddad dafont-webbläsare.
2. Nedladdning fångas i appen → `fontshop.import_paths` (zip-slip-skydd) → `fc-cache` → familjen valbar direkt.
3. Nedladdade fonter kopieras även från `~/Downloads` automatiskt (watcher).

### 4.5 Genvägar
`Ctrl+S` spara projekt · `Ctrl+D` duplicera · `Delete` ta bort · `Ctrl+Z` / `Ctrl+Shift+Z` ångra/gör om (40 steg).

## 5. Tillgänglighet & felmeddelanden

- All interaktion nåbar med tangentbord; canvas-objekt markeras med tangentbord via panelen (bredd/spinbox är fokusstopp).
- Kontrast: paneltext `#c9d1d9` mot `#0d1117`; felrad i röd stil (objektnamn `err`), normal rad grå.
- Ingen färg ensam för betydelse: `⚠ utanför arket` är text + ikon, inte enbart röd ram.
- Fel visas **en rad** i statusraden (`_err()`), aldrig modal dialog; orsaken är handlingsbar ("skrivaren tar inte emot data – kontrollera läget (fast rött ljus), papper och kabel").
- Fel som inte får tystas: okänd leverantör, tom prompt, agent utan nyckel när nyckel krävs, skrivare saknas (`check_printer` vid start).
- Tyst-läge gäller bara rutin: utskriftsfel (PrinterStalled) visas alltid.

## 6. Kända begränsningar (medvetna)

- Agent-detektion accepterar bara HTTP 200 på `/models` — en 401-tjänst räknas som "ingen agent" tills adressen pekas ut uttryckligt (`STENCILO_AGENT`). Hellre ärligt fel än falsk träff.
- Automatisk nyckel läses men sparas aldrig till `stencilo.conf`; användarens egen inskrivna nyckel sparas lokalt (mode 600).
- Flerark kräver manuell pappersmatning per ark; ingen automatisk eftermatning (skrivaren är enarksmatad).
