"""studymd: a web-based, Obsidian-like markdown study tool.

Run:  python app.py   then open http://127.0.0.1:5000
"""
import os, json, subprocess, urllib.request, urllib.error
from pathlib import Path
from flask import Flask, request, jsonify, send_from_directory, render_template
from focus import manager as focus_manager
import llm

VAULT = Path(os.environ.get("STUDYMD_VAULT", str(Path.home() / "labs" / "studymd" / "vault")))
VAULT.mkdir(parents=True, exist_ok=True)
MUSIC_DIR = VAULT / 'music'
MUSIC_DIR.mkdir(parents=True, exist_ok=True)
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://127.0.0.1:11434")
MODEL = os.environ.get("STUDYMD_MODEL", "qwen2.5:3b")

app = Flask(__name__, template_folder="templates", static_folder="static")


def ollama_generate(prompt, system=None, timeout=300):
    payload = {"model": MODEL, "prompt": prompt, "stream": False}
    if system:
        payload["system"] = system
    data = json.dumps(payload).encode()
    req = urllib.request.Request(OLLAMA_URL + "/api/generate", data=data,
                                headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        out = json.loads(r.read())
    return out.get("response", "").strip()


def pdf_to_text(path):
    # use pdftotext (poppler) which is installed
    try:
        res = subprocess.run(["pdftotext", "-layout", path, "-"],
                            capture_output=True, text=True, timeout=120)
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout
    except Exception:
        pass
    return ""


def safe_rel(p):
    p = p.replace("\\", "/").lstrip("/")
    full = (VAULT / p).resolve()
    if not str(full).startswith(str(VAULT.resolve())):
        return None
    return full


@app.route("/")
def index():
    return render_template("index.html", vault=str(VAULT))


@app.route("/api/files")
def api_files():
    files = []
    for root, _, fs in os.walk(VAULT):
        for fn in fs:
            if fn.endswith(".md"):
                rel = os.path.relpath(os.path.join(root, fn), VAULT)
                files.append(rel)
    files.sort()
    return jsonify(files)


@app.route("/api/file", methods=["GET"])
def api_read():
    rel = request.args.get("path", "")
    full = safe_rel(rel)
    if full is None or not full.exists():
        return jsonify({"error": "not found"}), 404
    return jsonify({"path": rel, "content": full.read_text(encoding="utf-8")})


@app.route("/api/file", methods=["POST"])
def api_write():
    data = request.get_json(force=True)
    rel = data.get("path", "")
    content = data.get("content", "")
    full = safe_rel(rel)
    if full is None:
        return jsonify({"error": "bad path"}), 400
    full.parent.mkdir(parents=True, exist_ok=True)
    full.write_text(content, encoding="utf-8")
    return jsonify({"ok": True, "path": rel})


@app.route("/api/file", methods=["DELETE"])
def api_delete():
    rel = request.args.get("path", "")
    full = safe_rel(rel)
    if full is None or not full.exists():
        return jsonify({"error": "not found"}), 404
    full.unlink()
    return jsonify({"ok": True})


@app.route("/api/generate/notes", methods=["POST"])
def api_gen_notes():
    data = request.get_json(force=True)
    text = (data.get("text") or "").strip()
    pdf_path = (data.get("pdf_path") or "").strip()
    title = (data.get("title") or "Generated Notes").strip()
    if pdf_path:
        # allow absolute path to pdf
        if not os.path.isabs(pdf_path):
            pdf_path = str(Path(pdf_path).expanduser().resolve())
        if not os.path.exists(pdf_path):
            return jsonify({"error": "pdf not found"}), 404
        text = pdf_to_text(pdf_path)
    if not text.strip():
        return jsonify({"error": "no text provided"}), 400
    # truncate to keep prompt reasonable
    text = text[:3000]
    system = ("You are a study assistant. Convert the given source material into "
              "clear, well-structured Markdown study notes: headings, bullet points, "
              "key terms in bold, and a short 'Remember' section. Keep it concise.")
    prompt = f"Title: {title}\n\nSource material:\n{text}\n\nWrite the study notes in Markdown."
    try:
        notes = llm.generate(prompt, system=system)
    except Exception as e:
        return jsonify({"error": str(e)}), 500
    return jsonify({"notes": notes})


@app.route("/api/generate/flashcards", methods=["POST"])
def api_gen_flashcards():
    data = request.get_json(force=True)
    content = (data.get("content") or "").strip()
    if not content:
        return jsonify({"error": "no content"}), 400
    content = content[:3000]
    system = ("You generate flashcards from study notes. Output ONLY a JSON array of "
              "objects with keys 'q' and 'a'. No prose, no markdown fences.")
    prompt = ("Generate 8-12 flashcards (question/answer) from these notes. "
              "Return strictly JSON.\n\nNOTES:\n" + content)
    try:
        raw = llm.generate(prompt, system=system)
    except Exception as e:
        return jsonify({"error": str(e)}), 500
    # extract JSON array
    start = raw.find("[")
    end = raw.rfind("]")
    cards = []
    if start != -1 and end != -1:
        try:
            cards = json.loads(raw[start:end+1])
        except Exception:
            cards = []
    return jsonify({"cards": cards, "raw": raw})


@app.route("/api/models")
def api_models():
    try:
        with urllib.request.urlopen(OLLAMA_URL + "/api/tags", timeout=5) as r:
            data = json.loads(r.read())
        return jsonify([m["name"] for m in data.get("models", [])])
    except Exception as e:
        return jsonify({"error": str(e)}), 500



import shutil
YARD_BIN = os.environ.get("YARD_BIN") or shutil.which("yard") or str(Path.home() / ".cargo" / "bin" / "yard")


def run_yard(*args, timeout=30):
    try:
        res = subprocess.run([YARD_BIN, *args], capture_output=True, text=True, timeout=timeout)
        out = (res.stdout or "") + (res.stderr or "")
        return res.returncode, out.strip()
    except FileNotFoundError:
        return 127, "yard CLI not found. Build from https://github.com/Flaxo49ja/yard"
    except Exception as e:
        return 1, str(e)


@app.route("/api/yard/report")
def api_yard_report():
    code, out = run_yard("report")
    return jsonify({"code": code, "output": out})


@app.route("/api/yard/add", methods=["POST"])
def api_yard_add():
    data = request.get_json(force=True)
    task = (data.get("task") or "").strip()
    daily = (data.get("daily") or "1h").strip()
    if not task:
        return jsonify({"error": "task required"}), 400
    code, out = run_yard("add", task, "--daily", daily)
    return jsonify({"code": code, "output": out})


@app.route("/api/yard/read", methods=["POST"])
def api_yard_read():
    data = request.get_json(force=True)
    mins = str(data.get("minutes", 15))
    code, out = run_yard("read", mins)
    return jsonify({"code": code, "output": out})


@app.route("/api/yard/spend", methods=["POST"])
def api_yard_spend():
    data = request.get_json(force=True)
    mins = str(data.get("minutes", 30))
    code, out = run_yard("spend", mins)
    return jsonify({"code": code, "output": out})



# ---------- Focus timer (yard logic in-web) ----------
@app.route("/api/focus/start", methods=["POST"])
def api_focus_start():
    data = request.get_json(force=True)
    task = (data.get("task") or "").strip()
    plan = (data.get("plan") or "pomodoro").strip()
    if not task:
        return jsonify({"error": "task required"}), 400
    ok, msg = focus_manager.start(task, plan)
    return jsonify({"ok": ok, "message": msg, "status": focus_manager.status()})


@app.route("/api/focus/status")
def api_focus_status():
    return jsonify(focus_manager.status())


@app.route("/api/focus/pause", methods=["POST"])
def api_focus_pause():
    paused = focus_manager.pause()
    return jsonify({"paused": paused, "status": focus_manager.status()})


@app.route("/api/focus/bail", methods=["POST"])
def api_focus_bail():
    focus_manager.bail()
    return jsonify({"ok": True, "status": focus_manager.status()})


@app.route("/api/focus/read", methods=["POST"])
def api_focus_read():
    data = request.get_json(force=True) or {}
    mins = int(data.get("minutes", 1))
    focus_manager.add_reading(mins)
    return jsonify({"ok": True, "status": focus_manager.status()})


@app.route("/api/focus/stop", methods=["POST"])
def api_focus_stop():
    focus_manager.stop()
    return jsonify({"ok": True, "status": focus_manager.status()})



# ---------- Music (yt-dlp) ----------
@app.route("/api/music/search", methods=["POST"])
def api_music_search():
    data = request.get_json(force=True)
    query = (data.get("query") or "").strip()
    if not query:
        return jsonify({"error": "query required"}), 400
    try:
        res = subprocess.run(
            ["yt-dlp", f"ytsearch5:{query}", "--dump-json", "--no-download", "--quiet"],
            capture_output=True, text=True, timeout=60)
        items = []
        for line in res.stdout.splitlines():
            line = line.strip()
            if not line:
                continue
            try:
                d = json.loads(line)
                items.append({"title": d.get("title"), "url": d.get("webpage_url") or d.get("url"),
                              "duration": d.get("duration"), "id": d.get("id")})
            except Exception:
                pass
        return jsonify({"items": items})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/music/download", methods=["POST"])
def api_music_download():
    data = request.get_json(force=True)
    url = (data.get("url") or "").strip()
    if not url:
        return jsonify({"error": "url required"}), 400
    try:
        res = subprocess.run(
            ["yt-dlp", "-x", "--audio-format", "mp3", "--audio-quality", "5",
             "-o", str(MUSIC_DIR / "%(title)s.%(ext)s"), "--no-playlist", url],
            capture_output=True, text=True, timeout=300)
        if res.returncode != 0:
            return jsonify({"error": res.stderr[-500:] or "download failed"}), 500
        # find newest mp3
        files = sorted(MUSIC_DIR.glob("*.mp3"), key=lambda p: p.stat().st_mtime, reverse=True)
        name = files[0].name if files else None
        return jsonify({"ok": True, "file": name, "output": res.stdout[-300:]})
    except Exception as e:
        return jsonify({"error": str(e)}), 500


@app.route("/api/music/list")
def api_music_list():
    files = sorted([p.name for p in MUSIC_DIR.glob("*.mp3")])
    return jsonify(files)


@app.route("/music/<path:filename>")
def serve_music(filename):
    return send_from_directory(MUSIC_DIR, filename)



# ---------- Settings (API keys / provider) ----------
@app.route("/api/settings", methods=["GET"])
def api_settings_get():
    return jsonify(llm.masked_settings())


@app.route("/api/settings", methods=["POST"])
def api_settings_set():
    data = request.get_json(force=True) or {}
    s = llm.load_settings()
    for k in ("provider", "model", "openai_key", "anthropic_key"):
        if k in data and data[k] is not None:
            val = str(data[k]).strip()
            # don't overwrite key with masked value
            if k.endswith("_key") and "…" in val:
                continue
            s[k] = val
    llm.save_settings(s)
    return jsonify({"ok": True, "settings": llm.masked_settings()})


if __name__ == "__main__":
    print(f"Vault: {VAULT}")
    print(f"Model: {MODEL}")
    print("Open http://127.0.0.1:5000")
    app.run(host="127.0.0.1", port=5000, debug=False)
