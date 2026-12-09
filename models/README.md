# models/

`Line draft`-stilen använder HED (Holistically-Nested Edge Detection) och behöver
`hed_lite_model_quantize.tflite` här: 256×256×3 float32 in, kantkarta ut, ~346 kB.

Filen publiceras inte i repot (den är extraherad ur en leverantörsapp). Har du rätt
att använda den, lägg den i den här mappen — appen plockar upp den automatiskt och
`Line draft` blir valbar. Utan filen fungerar appen i övrigt; stilen rapporterar
`Line draft-modellen saknas`.
