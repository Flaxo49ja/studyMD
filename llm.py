"""Unified LLM client for studyMD.

Supports multiple providers (Ollama local, OpenAI, Anthropic) using API keys
stored in ~/.config/studymd/settings.json. Falls back to Ollama if no key set.
"""
import json, os, urllib.request, urllib.error
from pathlib import Path

SETTINGS_PATH = Path(os.environ.get("STUDYMD_SETTINGS", str(Path.home() / ".config" / "studymd" / "settings.json")))


def load_settings():
    if SETTINGS_PATH.exists():
        try:
            return json.loads(SETTINGS_PATH.read_text())
        except Exception:
            return {}
    return {}


def save_settings(s):
    SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS_PATH.write_text(json.dumps(s, indent=2))
    try:
        SETTINGS_PATH.chmod(0o600)
    except Exception:
        pass


def _ollama_generate(prompt, system, model, timeout=300):
    import urllib.request
    payload = {"model": model, "prompt": prompt, "stream": False}
    if system:
        payload["system"] = system
    data = json.dumps(payload).encode()
    req = urllib.request.Request("http://127.0.0.1:11434/api/generate", data=data,
                                headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read()).get("response", "").strip()


def _openai_generate(prompt, system, model, api_key, timeout=120):
    messages = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": prompt})
    payload = {"model": model, "messages": messages, "temperature": 0.3}
    data = json.dumps(payload).encode()
    req = urllib.request.Request("https://api.openai.com/v1/chat/completions", data=data,
                                headers={"Content-Type": "application/json",
                                         "Authorization": f"Bearer {api_key}"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        out = json.loads(r.read())
    return out["choices"][0]["message"]["content"].strip()


def _anthropic_generate(prompt, system, model, api_key, timeout=120):
    payload = {"model": model, "max_tokens": 2048,
               "messages": [{"role": "user", "content": prompt}]}
    if system:
        payload["system"] = system
    data = json.dumps(payload).encode()
    req = urllib.request.Request("https://api.anthropic.com/v1/messages", data=data,
                                headers={"Content-Type": "application/json",
                                         "x-api-key": api_key,
                                         "anthropic-version": "2023-06-01"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        out = json.loads(r.read())
    return out["content"][0]["text"].strip()


def generate(prompt, system=None, settings=None):
    settings = settings or load_settings()
    provider = settings.get("provider", "ollama")
    model = settings.get("model") or ("qwen2.5:3b" if provider == "ollama" else
                                     "gpt-4o-mini" if provider == "openai" else
                                     "claude-3-5-haiku-latest")
    if provider == "ollama":
        return _ollama_generate(prompt, system, model)
    if provider == "openai":
        key = settings.get("openai_key") or os.environ.get("OPENAI_API_KEY")
        if not key:
            raise RuntimeError("OpenAI API key not set. Add it in Settings.")
        return _openai_generate(prompt, system, model, key)
    if provider == "anthropic":
        key = settings.get("anthropic_key") or os.environ.get("ANTHROPIC_API_KEY")
        if not key:
            raise RuntimeError("Anthropic API key not set. Add it in Settings.")
        return _anthropic_generate(prompt, system, model, key)
    raise RuntimeError(f"Unknown provider: {provider}")


def masked_settings():
    s = load_settings()
    out = dict(s)
    for k in ("openai_key", "anthropic_key"):
        if k in out and out[k]:
            out[k] = out[k][:4] + "…" + out[k][-4:]
    return out
