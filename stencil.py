#!/usr/bin/env python3
"""stencil — kärna + CLI: motiv -> termisk stencil (203 dpi, A4-huvud).

Hård tröskel (ingen dither), fysisk bredd i mm, spegelvänt för transferpapper,
centrerat på pappersbredden.

  ./stencil.py motiv.png --mm 150            # skriv ut
  ./stencil.py motiv.png --mm 150 --dry-run  # bara preview + .bin
"""
import argparse
import sys
from pathlib import Path

from PIL import Image, ImageFilter, ImageOps
from m08f import config, printer, raster, transport

__version__ = "1.0.0"
DPI = 203
HED_MODEL = Path(__file__).with_name("models") / "hed_lite_model_quantize.tflite"
STYLES = ["Auto", "Tröskel", "Kontur", "Skiss", "Skarp", "Invertera", "Line draft"]
_hed_net = None


def otsu(img):
    """Automatisk tröskel ur histogrammet (funkar på foton, inte bara line art)."""
    h = img.histogram()
    total = sum(h)
    if not total:
        return 128
    sum_all = sum(i * h[i] for i in range(256))
    sum_b = w_b = 0
    best, t = -1, 128
    for i in range(256):
        w_b += h[i]
        if not w_b:
            continue
        w_f = total - w_b
        if not w_f:
            break
        sum_b += i * h[i]
        m_b = sum_b / w_b
        m_f = (sum_all - sum_b) / w_f
        v = w_b * w_f * (m_b - m_f) ** 2
        if v > best:
            best, t = v, i
    return t


def hed_lines(img, detail=70):
    """Foto -> kantkarta med HED (samma 256x256-modell som i mobilapparna).

    hed_lite_model_quantize.tflite: 256x256 BGR-in, rå logit ut. Medelvärdena är
    HED-standard (104.0, 116.7, 122.7); utan dem blir kartan tom. `detail` styr
    hur mycket fina kanter som överlever: låg detalj = utjämnad kantkarta.
    """
    global _hed_net
    import numpy as np
    from ai_edge_litert.interpreter import Interpreter
    if not HED_MODEL.exists():
        raise RuntimeError(f"Line draft-modellen saknas: {HED_MODEL}")
    if _hed_net is None:
        _hed_net = Interpreter(model_path=str(HED_MODEL))
        _hed_net.allocate_tensors()
    small = img.convert("RGB").resize((256, 256), Image.BILINEAR)
    a = np.asarray(small, dtype=np.float32)[:, :, ::-1] - np.array([104.0, 116.7, 122.7], np.float32)
    _hed_net.set_tensor(_hed_net.get_input_details()[0]["index"], a)
    _hed_net.invoke()
    logit = _hed_net.get_tensor(_hed_net.get_output_details()[0]["index"])
    p = 1 / (1 + np.exp(-logit))
    edge = Image.fromarray((p * 255).astype(np.uint8), "L")
    if detail < 100:
        edge = ImageOps.autocontrast(edge.filter(
            ImageFilter.GaussianBlur((100 - detail) / 100 * 2.0 + 0.3)))
    edge = edge.resize(img.size, Image.LANCZOS)
    return edge.filter(ImageFilter.MedianFilter(3))     # tar bort pepparkorn


def convert(img, style, thr, detail=70):
    """L-bild -> 1-bitars line art. Ingen dither: stenciler ska vara helsvarta.

    thr    = styrka, hur mycket som blir svart.
    detail = hur mycket fina kanter som behålls (100 = allt, 0 = bara grova).
    """
    blur = (100 - detail) / 100 * 2.5
    if style == "Line draft":
        e = hed_lines(img, detail)
        return e.point(lambda v: 255 if v <= thr else 0, mode="1")   # kant = svart
    img = ImageOps.autocontrast(img)
    if blur > 0.2:
        img = ImageOps.autocontrast(img.filter(ImageFilter.GaussianBlur(blur)))
    if style == "Kontur":
        img = ImageOps.autocontrast(ImageOps.invert(img.filter(ImageFilter.FIND_EDGES)))
        t = 207                                        # fast känslighet, svarta streck på vitt
    elif style == "Skiss":
        img = ImageOps.invert(img.filter(ImageFilter.FIND_EDGES))    # svarta streck på vitt
        t = 255 - thr
    elif style == "Skarp":
        img = img.filter(ImageFilter.SHARPEN)
        t = thr
    elif style == "Invertera":
        img = ImageOps.invert(img)
        t = 255 - thr
    elif style == "Auto":
        t = otsu(img)
    else:
        t = thr
    return img.point(lambda v: 255 if v > t else 0, mode="1")


def load(path):
    """Till L-bild. PDF renderas via ghostscript till 203 dpi."""
    if str(path).lower().endswith(".pdf"):
        return raster.pdf_to_image(str(path), DPI).convert("L")
    return ImageOps.exif_transpose(Image.open(path)).convert("L")


def prepare_image(img, mm_wide, threshold, mirror, width_dots, style="Tröskel", detail=70):
    img = ImageOps.autocontrast(img.convert("L"))
    w = min(round(mm_wide / 25.4 * DPI), width_dots) if mm_wide else width_dots
    h = max(1, round(img.height * w / img.width))
    img = img.resize((w, h), Image.LANCZOS)
    bw = convert(img, style, threshold, detail)
    if mirror:
        bw = bw.transpose(Image.FLIP_LEFT_RIGHT)
    canvas = Image.new("1", (width_dots, h), 1)
    canvas.paste(bw, ((width_dots - w) // 2, 0))
    return canvas


def prepare(path, mm_wide, threshold, mirror, width_dots, style="Tröskel", detail=70):
    return prepare_image(load(path), mm_wide, threshold, mirror, width_dots, style, detail)


def build(canvas, density, feed, width_dots):
    opts = printer.Options(density=density, cut="None", feed_lines=feed, width_dots=width_dots)
    return printer.build_job(canvas, opts)


def send(canvas, density, feed, width_dots, cfg=None):
    cfg = cfg or config.load()
    printer.print_image(canvas, printer.Options(density=density, cut="None",
                                                feed_lines=feed, width_dots=width_dots),
                        cfg["device"], cfg["baud"])


def self_test():
    # 40x10: vänster halva svart -> spegelvänd ska svarta halvan hamna till höger
    src = Image.new("L", (40, 10), 255)
    for x in range(20):
        for y in range(10):
            src.putpixel((x, y), 0)
    c = prepare_image(src, 25.4, 128, mirror=True, width_dots=40)  # 203 dots -> klampas
    assert c.size == (40, 10), c.size
    assert c.getpixel((0, 0)) == 255 and c.getpixel((39, 0)) == 0, "mirror failed"
    job = build(c, 5, 3, 40)
    assert job.startswith(b"\x1b\x40") and b"\x1d\x76\x30" in job and job.endswith(b"\x1b\x64\x03")
    print("self-test ok")


def main():
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("image", nargs="?")
    ap.add_argument("--mm", type=float, default=0, help="utskriftsbredd i mm (0 = full pappersbredd)")
    ap.add_argument("--threshold", type=int, default=128, help="0-255, högre = mer svart")
    ap.add_argument("--style", choices=STYLES, default="Tröskel",
                    help="Line draft = foto till line art med appens HED-modell")
    ap.add_argument("--detail", type=int, default=70, help="0-100, hur fina kanter som behålls")
    ap.add_argument("--density", type=int, default=6, help="1-8, högre = mörkare")
    ap.add_argument("--feed", type=int, default=3, help="matning efter motivet, rader")
    ap.add_argument("--mirror", action="store_true",
                    help="spegla arket (transferpapper som läggs med baksidan mot huden)")
    ap.add_argument("--dry-run", action="store_true", help="skriv bara preview + .bin")
    ap.add_argument("--self-test", action="store_true")
    ap.add_argument("--version", action="version", version=f"Stencilo {__version__}")
    a = ap.parse_args()
    if a.self_test:
        return self_test()
    if not a.image:
        ap.error("ange en bild")

    wd = config.load()["width_dots"]
    canvas = prepare(a.image, a.mm, a.threshold, a.mirror, wd, a.style, a.detail)
    job = build(canvas, a.density, a.feed, wd)

    out = Path(a.image).with_suffix(".stencil.png")
    canvas.save(out)
    Path(a.image).with_suffix(".stencil.bin").write_bytes(job)
    print(f"preview: {out}  ({canvas.width}x{canvas.height} @ {DPI}dpi = "
          f"{canvas.width / DPI * 25.4:.0f}x{canvas.height / DPI * 25.4:.0f} mm, {len(job)} bytes)")
    if a.dry_run:
        return 0

    try:
        send(canvas, a.density, a.feed, wd)
    except transport.PrinterNotFound as e:
        print(e, file=sys.stderr)
        return 1
    print("skickat")
    return 0


if __name__ == "__main__":
    sys.exit(main())
