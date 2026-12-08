"""studymd: a web-based, Obsidian-like markdown study tool.

Run:  python app.py   then open http://127.0.0.1:5000
"""
import os, json, subprocess, urllib.request, urllib.error
from pathlib import Path
from flask import Flask, request, jsonify, send_from_directory, render_template
from focus import manager as focus_manager
import llm
import sr
import links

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



# ---------- Focus reading mode ----------
@app.route("/api/focus/reading", methods=["POST"])
def api_focus_reading():
    mode = focus_manager.toggle_reading()
    return jsonify({"reading_mode": mode, "status": focus_manager.status()})


# ---------- Spaced repetition ----------
@app.route("/api/sr/due")
def api_sr_due():
    return jsonify(sr.due_cards())


@app.route("/api/sr/add", methods=["POST"])
def api_sr_add():
    data = request.get_json(force=True) or {}
    q = (data.get("q") or "").strip()
    a = (data.get("a") or "").strip()
    source = (data.get("source") or "").strip()
    if not q or not a:
        return jsonify({"error": "q and a required"}), 400
    return jsonify(sr.add_card(q, a, source))


@app.route("/api/sr/review", methods=["POST"])
def api_sr_review():
    data = request.get_json(force=True) or {}
    cid = data.get("id")
    quality = data.get("quality", 3)
    c = sr.review(cid, quality)
    if c is None:
        return jsonify({"error": "card not found"}), 404
    return jsonify(c)


@app.route("/api/sr/stats")
def api_sr_stats():
    return jsonify(sr.stats())


# ---------- Note links / backlinks / graph ----------
@app.route("/api/links/graph")
def api_links_graph():
    return jsonify(links.build_graph())


@app.route("/api/links/backlinks")
def api_links_backlinks():
    rel = request.args.get("path", "")
    return jsonify(links.backlinks_for(rel))


@app.route("/api/links/outgoing")
def api_links_outgoing():
    rel = request.args.get("path", "")
    return jsonify(links.outgoing_for(rel))


# ---------- Export (combined HTML) ----------
@app.route("/api/export/combined", methods=["POST"])
def api_export_combined():
    data = request.get_json(force=True) or {}
    paths = data.get("paths") or []
    if not paths:
        # all md files
        for root, _, fs in os.walk(VAULT):
            for fn in fs:
                if fn.endswith(".md"):
                    paths.append(os.path.relpath(os.path.join(root, fn), VAULT))
    import markdown as mdlib
    parts = []
    for rel in paths:
        full = safe_rel(rel)
        if full is None or not full.exists():
            continue
        content = full.read_text(encoding="utf-8")
        html = mdlib.markdown(content, extensions=["tables", "fenced_code", "toc"])
        parts.append(f"<h1>{rel}</h1>\n" + html + "\n<hr>")
    body = "\n".join(parts)
    page = ("<!DOCTYPE html><html><head><meta charset='utf-8'><title>studyMD export</title>"
            "<style>body{font-family:Georgia,serif;max-width:800px;margin:2em auto;line-height:1.6;}"
            "h1{border-bottom:1px solid #ccc;padding-bottom:.3em;} hr{margin:2em 0;}"
            "@media print{body{max-width:100%;}}</style></head><body>" + body + "</body></html>")
    return jsonify({"html": page})


# ---------- GitHub sync ----------
@app.route("/api/github/sync", methods=["POST"])
def api_github_sync():
    data = request.get_json(force=True) or {}
    repo = data.get("repo") or "studymd-vault"
    # ensure git repo
    if not (VAULT / ".git").exists():
        subprocess.run(["git", "init", "-b", "main"], cwd=VAULT, capture_output=True)
        subprocess.run(["git", "config", "user.email", "studymd@local"], cwd=VAULT, capture_output=True)
        subprocess.run(["git", "config", "user.name", "studyMD"], cwd=VAULT, capture_output=True)
    # remote
    token = None
    tok_path = Path.home() / ".config" / "studymd" / "github_token"
    if tok_path.exists():
        token = tok_path.read_text().strip()
    # set remote url with token if available
    remote_url = f"https://github.com/Flaxo49ja/{repo}.git"
    if token:
        remote_url = f"https://Flaxo49ja:{token}@github.com/Flaxo49ja/{repo}.git"
    # create repo via API if needed
    if token:
        try:
            import urllib.request as _u
            payload = json.dumps({"name": repo, "private": True, "auto_init": False}).encode()
            req = _u.Request("https://api.github.com/user/repos", data=payload,
                            headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json",
                                     "Content-Type": "application/json"})
            _u.urlopen(req, timeout=15)
        except Exception:
            pass  # repo may already exist
    # set remote
    subprocess.run(["git", "remote", "remove", "origin"], cwd=VAULT, capture_output=True)
    subprocess.run(["git", "remote", "add", "origin", remote_url], cwd=VAULT, capture_output=True)
    # commit
    subprocess.run(["git", "add", "-A"], cwd=VAULT, capture_output=True)
    subprocess.run(["git", "commit", "-m", "studyMD vault sync"], cwd=VAULT, capture_output=True)
    # push
    res = subprocess.run(["git", "push", "-u", "origin", "main"], cwd=VAULT,
                        capture_output=True, text=True)
    if res.returncode != 0:
        # try master
        subprocess.run(["git", "branch", "-M", "main"], cwd=VAULT, capture_output=True)
        res = subprocess.run(["git", "push", "-u", "origin", "main"], cwd=VAULT,
                            capture_output=True, text=True)
    return jsonify({"ok": res.returncode == 0, "stdout": res.stdout[-500:], "stderr": res.stderr[-500:]})


# ---------- Pomodoro stats (from yard state) ----------
@app.route("/api/stats/pomodoro")
def api_stats_pomodoro():
    import json as _j
    from collections import defaultdict
    st_path = Path.home() / ".local" / "share" / "yard" / "state.json"
    if not st_path.exists():
        return jsonify({"days": []})
    try:
        st = _j.loads(st_path.read_text())
    except Exception:
        return jsonify({"days": []})
    sessions = st.get("sessions", [])
    by_date = defaultdict(lambda: {"focused": 0, "earned": 0, "count": 0})
    # sessions don't store date; approximate via started_at epoch
    import datetime
    for se in sessions:
        ts = se.get("started_at", 0)
        if ts:
            d = datetime.datetime.utcfromtimestamp(ts).date().isoformat()
        else:
            d = st.get("day", {}).get("date", "")
        by_date[d]["focused"] += se.get("focused_min", 0)
        by_date[d]["count"] += 1
    # earned per day not tracked separately; use day total for today
    today = st.get("day", {}).get("date")
    if today and today in by_date:
        by_date[today]["earned"] = st.get("day", {}).get("yard_earned_min", 0)
    days = [{"date": d, "focused": v["focused"], "sessions": v["count"],
             "earned": v["earned"]} for d, v in sorted(by_date.items())]
    return jsonify({"days": days[-14:]})

if __name__ == "__main__":
    print(f"Vault: {VAULT}")
    print(f"Model: {MODEL}")
    print("Open http://127.0.0.1:5000")
    app.run(host="127.0.0.1", port=5000, debug=False)
