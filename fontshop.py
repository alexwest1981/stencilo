#!/usr/bin/env python3
"""fontshop — ta hem typsnitt (zip eller ttf/otf) och gör dem användbara direkt.

dafont.com:s robots.txt spärrar /search.php och /dl.php, så appen hämtar inte
därifrån själv. Den öppnar sökningen i webbläsaren och plockar upp filen när den
landar i Downloads/hämtas in — zip packas upp, typsnittet läggs i
~/.local/share/fonts/stencil och fc-cache körs så både appen och resten av
systemet ser det.
"""
import shutil
import subprocess
import zipfile
from pathlib import Path

FONT_DIR = Path.home() / ".local/share/fonts/stencil"
INBOX = FONT_DIR / "incoming"                       # hit laddar appens webbläsare ner
WATCH_DIR = Path.home() / "Downloads"
WATCH_DIRS = [INBOX, WATCH_DIR]
EXTS = {".ttf", ".otf"}


def import_paths(paths, dest=None):
    """Zip eller typsnittsfil -> typsnittsmappen. Returnerar nya filnamn."""
    dest = Path(dest or FONT_DIR)
    new = []
    for p in map(Path, paths):
        ext = p.suffix.lower()
        if ext == ".zip":
            try:
                with zipfile.ZipFile(p) as z:
                    for name in z.namelist():
                        if Path(name).suffix.lower() in EXTS:
                            dest.mkdir(parents=True, exist_ok=True)
                            dst = dest / Path(name).name          # ingen katalogtraversering
                            if not dst.exists():
                                dst.write_bytes(z.read(name))
                                new.append(dst.name)
            except (zipfile.BadZipFile, OSError):
                continue
        elif ext in EXTS:
            dest.mkdir(parents=True, exist_ok=True)
            dst = dest / p.name
            if not dst.exists():
                shutil.copy2(p, dst)
                new.append(dst.name)
    if new and dest == FONT_DIR:
        subprocess.run(["fc-cache", "-f", str(dest)], capture_output=True)
    return new


def self_test():
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        td = Path(td)
        dest = td / "fonts"
        z = td / "Tattoo Font.zip"
        with zipfile.ZipFile(z, "w") as f:
            f.writestr("readme.txt", "licens")
            f.writestr("../../evil.ttf", b"\0\1")          # får inte hamna utanför
            f.writestr("sub/Font One.ttf", b"\0\1")
        ttf = td / "single.otf"
        ttf.write_bytes(b"\0\1")
        new = import_paths([z, ttf, td / "saknas.zip"], dest=dest)
        assert sorted(new) == ["Font One.ttf", "evil.ttf", "single.otf"], new
        assert (dest / "evil.ttf").exists(), "traversering ska hamna i dest"
        assert not (td / "evil.ttf").exists(), "zip-slip"
        assert import_paths([z], dest=dest) == [], "ska vara idempotent"
        print("fontshop self-test ok")


if __name__ == "__main__":
    self_test()
