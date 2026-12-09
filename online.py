#!/usr/bin/env python3
"""online — bildgenerering med användarens egen nyckel (Gemini eller OpenAI).

Typsnitt hanteras av webbläsaren inuti appen (dafont) + fontshop, inte här.

Nyckeln sparas i appens inställningar (~/.config/stencilo/stencilo.conf), aldrig i
repot. Inga SDK:n: ren JSON + base64 över urllib.
"""
import base64
import json
import os
import shutil
import subprocess
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

UA = "stencilo/1.0"
ENDPOINTS = {"Gemini": "https://generativelanguage.googleapis.com/v1beta/models/{}:generateContent"}
MODELS = {"Agy": "nano-banana-3 (via agy)",
          "Agent": "gemini-3.1-flash-image",
          "Gemini": "gemini-3.1-flash-image",
          "OpenRouter": "google/gemini-3.1-flash-image",
          "OpenAI": "gpt-image-1"}

# Lokala OpenAI-kompatibla agenter som kan användas utan att klistra in någon nyckel.
AGENT_ENV = ("STENCILO_AGENT", "OMNIROUTE_BASE", "OPENAI_BASE_URL")
AGENT_URLS = ("http://127.0.0.1:20128/v1", "http://127.0.0.1:11434/v1", "http://127.0.0.1:8080/v1")
AGENT_KEY_ENV = ("STENCILO_AGENT_KEY", "OMNIROUTE_API_KEY", "OPENAI_API_KEY")

# Nycklar som redan finns på maskinen (Hermes lagrar dem i ~/.hermes/.env)
KEY_ENV = {"OpenRouter": ("OPENROUTER_API_KEY",),
           "Gemini": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
           "OpenAI": ("OPENAI_API_KEY",)}
KEY_FILES = (".hermes/.env", ".config/stencilo/keys.env")


def _get(url, data=None, headers=None, timeout=40):
    h = {"User-Agent": UA}
    h.update(headers or {})
    req = urllib.request.Request(url, data=data, headers=h)
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


# --- bild ---
def find_key():
    """Leta upp en Gemini-/OpenAI-nyckel som redan finns på maskinen.

    -> (tjänst, nyckel, var den hittades) eller None. Läser bara, skriver aldrig.
    """
    from pathlib import Path
    for prov, names in KEY_ENV.items():
        for n in names:
            if os.environ.get(n):
                return prov, os.environ[n], f"miljövariabeln {n}"
    for rel in KEY_FILES:
        p = Path.home() / rel
        if not p.exists():
            continue
        found = {}
        try:
            for line in p.read_text().splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                k, v = line.split("=", 1)
                k, v = k.strip(), v.strip().strip('"').strip("'")
                for prov, names in KEY_ENV.items():
                    if k in names and v:
                        found[prov] = v
        except OSError:
            continue
        for prov in KEY_ENV:                     # prioritetsordning, inte filordning
            if prov in found:
                return prov, found[prov], str(p)
    return None


def find_agent(timeout=1.2):
    """Leta efter en lokal agent (OmniRoute/Ollama/proxy) -> (beskrivning, bas, nyckel) eller None.

    Bara en endpoint som svarar 200 på /models räknas som agent — annars kunde vilken
    tjänst som helst som svarar 401 (t.ex. en container-port) sluka genereringen.
    Anger man STENCILO_AGENT själv litas den adressen på även om den kräver nyckel.
    """
    key = next((os.environ[e] for e in AGENT_KEY_ENV if os.environ.get(e)), None)
    env = [os.environ[e].rstrip("/") for e in AGENT_ENV if os.environ.get(e)]
    for base in env + [u.rstrip("/") for u in AGENT_URLS]:
        explicit = base in env
        loc = urllib.parse.urlsplit(base).netloc
        try:
            _get(base + "/models", timeout=timeout)
            return f"agent {loc}", base, key
        except urllib.error.HTTPError as e:
            if explicit and e.code in (401, 403):
                return f"agent {loc} (nyckel krävs)", base, key
        except Exception:
            continue
    return None


def _friendly(e):
    """Gör HTTP-fel begripliga: kvot, avvisad nyckel, annat."""
    try:
        detail = json.loads(e.read().decode()).get("error", {}).get("message", "")
    except Exception:
        detail = ""
    txt = {429: "kvoten är slut för den här nyckeln (429) – slå på fakturering "
                "eller byt nyckel",
           402: "kontot har inga krediter (402) – fyll på hos leverantören",
           401: "nyckeln avvisades (401)",
           403: "åtkomst nekad (403)",
           404: "modellen finns inte (404)"}.get(e.code, f"tjänsten svarade {e.code}")
    return f"{txt}. {detail[:160]}".strip()


def _chat_image(base, key, model, prompt):
    """OpenAI-kompatibel gateway som lämnar bilden i message.images (OpenRouter m.fl.)."""
    hdr = {"Content-Type": "application/json"}
    if key:
        hdr["Authorization"] = f"Bearer {key}"
    body = {"model": model, "messages": [{"role": "user", "content": prompt}],
            "modalities": ["image", "text"]}
    try:
        out = json.loads(_get(base.rstrip("/") + "/chat/completions",
                              json.dumps(body).encode(), hdr, 180))
    except urllib.error.HTTPError as e:
        raise RuntimeError(_friendly(e))
    except urllib.error.URLError as e:
        raise RuntimeError(f"nådde inte {base}: {e.reason}")
    for img in out["choices"][0]["message"].get("images") or []:
        u = (img.get("image_url") or {}).get("url", "")
        if u.startswith("data:"):
            return base64.b64decode(u.split(",", 1)[1])
    raise RuntimeError(f"inget bildsvar: {json.dumps(out)[:200]}")


def have_agy():
    """Finns Antigravity-CLI (agy) med Gemini Pro-prenumerationen?"""
    return shutil.which("agy") is not None


def gen_with_agy(prompt, out_path, timeout=240):
    """Bild via prenumerationen: agy har ett bildverktyg (nano-banana-3) och skriver filen.

    Ingen nyckel och ingen API-kvot — det går på Gemini Pro-abonnemanget.
    """
    out = Path(out_path)
    if out.exists():
        out.unlink()
    q = (f"Use your image generation tool to create: {prompt}. "
         f"Save the image exactly as {out}. Reply OK when the file exists.")
    p = subprocess.run(["agy", "--dangerously-skip-permissions", f"--print={q}"],
                       capture_output=True, text=True, timeout=timeout, cwd="/tmp")
    if not out.exists():
        msg = ((p.stdout or "") + (p.stderr or "")).strip().splitlines()
        raise RuntimeError("agy skapade ingen bild: " + " ".join(msg[-2:])[:200])
    return out.read_bytes()


def gen_image(provider, key, prompt, model=None, base=None):
    """Prompt -> PNG-bytes. provider: 'Agy', 'Agent' (lokal), 'Gemini', 'OpenRouter', 'OpenAI'."""
    model = model or MODELS.get(provider, "")
    if provider == "Agy":
        return gen_with_agy(prompt, "/tmp/stencilo_agy.png")
    if provider == "Agent":
        base = (base or os.environ.get("STENCILO_AGENT") or AGENT_URLS[0]).rstrip("/")
        hdr = {"Content-Type": "application/json"}
        if key:
            hdr["Authorization"] = f"Bearer {key}"
        body = {"model": model, "prompt": prompt, "size": "1024x1024", "n": 1}
        try:
            out = json.loads(_get(base + "/images/generations", json.dumps(body).encode(), hdr, 180))
            return base64.b64decode(out["data"][0]["b64_json"])
        except urllib.error.HTTPError as e:      # gateway som bara pratar chat/completions
            if e.code not in (400, 404, 405, 422):
                raise RuntimeError(_friendly(e))
        except urllib.error.URLError as e:
            raise RuntimeError(f"nådde inte agenten: {e.reason}")
        return _chat_image(base, key, model, prompt)
    if not key:
        raise RuntimeError("ingen API-nyckel angiven")
    if provider == "OpenRouter":
        return _chat_image("https://openrouter.ai/api/v1", key, model, prompt)
    if provider == "Gemini":
        url = (base or ENDPOINTS["Gemini"]).format(model) + "?key=" + urllib.parse.quote(key)
        body = {"contents": [{"parts": [{"text": prompt}]}],
                "generationConfig": {"responseModalities": ["IMAGE"]}}
        try:
            out = json.loads(_get(url, json.dumps(body).encode(),
                                  {"Content-Type": "application/json"}, timeout=180))
        except urllib.error.HTTPError as e:
            raise RuntimeError(_friendly(e))
        try:
            for part in out["candidates"][0]["content"]["parts"]:
                if "inlineData" in part or "inline_data" in part:
                    d = part.get("inlineData") or part.get("inline_data")
                    return base64.b64decode(d["data"])
        except (KeyError, IndexError):
            pass
        raise RuntimeError(f"inget bildsvar: {json.dumps(out)[:200]}")
    if provider == "OpenAI":
        url = (base or "https://api.openai.com/v1/images/generations")
        body = {"model": model, "prompt": prompt, "size": "1024x1024", "n": 1}
        try:
            out = json.loads(_get(url, json.dumps(body).encode(),
                                  {"Content-Type": "application/json",
                                   "Authorization": f"Bearer {key}"}, timeout=180))
        except urllib.error.HTTPError as e:
            raise RuntimeError(_friendly(e))
        return base64.b64decode(out["data"][0]["b64_json"])
    raise RuntimeError(f"okänd leverantör: {provider}")


def self_test():
    """Riktig hämtning av ett litet typsnitt + mockad bildrunda (ingen nyckel behövs)."""
    import http.server, threading
    png = b"\x89PNG\r\n\x1a\n" + b"0" * 20
    seen = {}

    class H(http.server.BaseHTTPRequestHandler):
        def do_GET(self):                                  # /v1/models -> agent finns
            b = json.dumps({"data": [{"id": "mock"}]}).encode()
            self.send_response(200); self.send_header("Content-Length", str(len(b)))
            self.end_headers(); self.wfile.write(b)

        def do_POST(self):
            n = int(self.headers.get("Content-Length", 0))
            seen["body"] = json.loads(self.rfile.read(n))
            seen["auth"] = self.headers.get("Authorization")
            if self.path.endswith("/images/generations") and seen.get("no_images"):
                self.send_response(404); self.end_headers(); return
            if "generateContent" in self.path:
                payload = {"candidates": [{"content": {"parts": [
                    {"inlineData": {"data": base64.b64encode(png).decode()}}]}}]}
            elif "chat/completions" in self.path:
                payload = {"choices": [{"message": {"images": [
                    {"image_url": {"url": "data:image/png;base64," + base64.b64encode(png).decode()}}]}}]}
            else:
                payload = {"data": [{"b64_json": base64.b64encode(png).decode()}]}
            b = json.dumps(payload).encode()
            self.send_response(200); self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(b))); self.end_headers()
            self.wfile.write(b)

        def log_message(self, *a):
            pass

    srv = http.server.HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    loc = f"http://127.0.0.1:{srv.server_port}"
    assert gen_image("Gemini", "k", "tiger", base=loc + "/m/{}:generateContent") == png
    assert seen["body"]["generationConfig"]["responseModalities"] == ["IMAGE"]
    assert gen_image("OpenAI", "k2", "tiger", base=loc + "/img") == png
    assert seen["body"]["model"] == "gpt-image-1" and seen["auth"] == "Bearer k2"
    # lokal agent: hittas via /models, bild via images/generations och via chat/completions
    os.environ["STENCILO_AGENT"] = loc
    found = find_agent()
    assert found and found[1] == loc, found
    assert gen_image("Agent", "", "tiger") == png
    seen["no_images"] = True                                # gateway utan image-endpoint
    assert gen_image("Agent", "", "tiger") == png
    assert "modalities" in seen["body"], seen["body"]
    del os.environ["STENCILO_AGENT"], seen["no_images"]
    srv.shutdown()
    # ingen agent alls
    saved = AGENT_URLS
    globals()["AGENT_URLS"] = ("http://127.0.0.1:9/v1",)
    assert find_agent() is None

    class A(http.server.BaseHTTPRequestHandler):        # tjänst som svarar 401
        def do_GET(self):
            self.send_response(401); self.end_headers()

        def log_message(self, *a):
            pass

    srv2 = http.server.HTTPServer(("127.0.0.1", 0), A)
    threading.Thread(target=srv2.serve_forever, daemon=True).start()
    globals()["AGENT_URLS"] = (f"http://127.0.0.1:{srv2.server_port}/v1",)
    assert find_agent() is None, "401 utan att man pekat ut den ska inte räknas som agent"
    os.environ["STENCILO_AGENT"] = f"http://127.0.0.1:{srv2.server_port}/v1"
    assert find_agent() and "krävs" in find_agent()[0], "uttrycklig adress ska litas på"
    del os.environ["STENCILO_AGENT"]
    srv2.shutdown()
    globals()["AGENT_URLS"] = saved

    # nyckel som redan finns på maskinen
    import tempfile
    from pathlib import Path
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "keys.env"
        p.write_text('OPENAI_API_KEY="sk-test-openai"\nGEMINI_API_KEY=gm-test\n')
        saved_files = KEY_FILES
        globals()["KEY_FILES"] = (str(p),)
        got = find_key()
        assert got and got[0] == "Gemini" and got[1] == "gm-test", got   # prioritet före filordning
        p.write_text('OPENAI_API_KEY=sk-x\nGEMINI_API_KEY=gm-test\nOPENROUTER_API_KEY=or-key\n')
        got = find_key()
        assert got[0] == "OpenRouter" and got[1] == "or-key", got
        p.write_text("# bara kommentar\n")
        assert find_key() is None
        globals()["KEY_FILES"] = saved_files
        # agy-väg med fejkad binär i PATH
        fake = Path(td) / "agy"
        out_img = Path(td) / "out.png"
        fake.write_text(f"#!/bin/sh\nprintf '%s' 'PNGOK' > {out_img}\necho OK\n")
        fake.chmod(0o755)
        old_path = os.environ.get("PATH", "")
        os.environ["PATH"] = f"{td}:{old_path}"
        try:
            assert have_agy()
            assert gen_with_agy("tiger", out_img) == b"PNGOK"
        finally:
            os.environ["PATH"] = old_path
    print("online self-test ok: Gemini, OpenAI, lokal agent (båda vägarna), agy, ingen agent, "
          "401-tjänst, nyckelsökning")


if __name__ == "__main__":
    self_test()
