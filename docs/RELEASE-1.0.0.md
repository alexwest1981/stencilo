## Stencilo 1.0.0

Första releasen. En Linux-app som tar ett motiv eller en idé hela vägen till ett
färdigt stencilark på en termisk A4-skrivare — utan prenumeration och utan
mobilapp.

### Det här ingår

**Exakt mått på arket**
- A4-ark i skala 1:1 mot skrivhuvudet (208 × 297 mm, 1664 × 2374 dots, 203 dpi)
- Bredd i mm; höjden följer proportionerna
- Live mått och placering: `120.0 × 96.0 mm · vid 64, 25 mm på ark 208 × 297 mm`
- Varning när något hamnar utanför papperet, 10 mm-rutnät, fri rotation ±45°

**Bild till stencil**
- `Auto`, `Tröskel`, `Kontur`, `Skiss`, `Skarp`, `Invertera`, `Line draft` (HED)
- Styrka, Detalj, Ljus, Kontrast, Tjocklek (linjevikt i pixlar)
- Beskär tomma kanter, ångra/gör om i 40 steg
- Hård tröskel överallt — ingen dither, stenciler ska vara helsvarta

**Flera ark**
- Delar ett stort motiv jämnt över så många ark som behövs
- 5 mm överlapp så linjer inte kapas på skarven
- Passkors i hörnen utanför motivet, utskrift som kö: ark 1/3 → 2/3 → 3/3

**Text, typsnitt, mallar**
- Textmotiv med samma mm-styrning som bilder
- dafont inuti appen: klicka Download, zip packas upp och typsnittet blir valbart direkt
- Mallar: spara valt motiv eller hela arket och infoga igen senare

**AI-motiv (valfritt)**
- Använder en lokal OpenAI-kompatibel agent automatiskt om en sådan finns
- Annars: egen Gemini- eller OpenAI-nyckel
- Ingen nyckel lämnar maskinen utan att du skrivit in den

**Utskrift**
- USB-serie `0483:5740`, ESC/POS-raster, täthet 1–8
- Ospeglat som standard; kryssruta för transferpapper
- Projekt sparas som `.stencil`, PDF kan användas som motiv

### Installation

```bash
git clone https://github.com/alexwest1981/stencilo.git stencilo && cd stencilo
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
sudo ./sudo-setup.sh
./stencilo
```

### Känt

- `models/hed_lite_model_quantize.tflite` (för `Line draft`) publiceras inte i repot;
  lägg den i `models/` om du har rätt att använda den. Allt annat fungerar utan.
- Skrivaren syns bara i USB-läge (solid röd lampa) som `/dev/ttyACM0`.
- Utvecklad och testad på Arch/Omarchy med Python 3.14; CI kör självtesterna på
  Ubuntu 24.04 med Python 3.12.

### Verifierat

Fyra självtester (`stencil.py`, `stencil_gui.py`, `fontshop.py`, `online.py`) körs i CI
vid varje push, plus manuellt mot skrivaren: kalibreringsark, line art, flera motiv
och text på samma ark.
