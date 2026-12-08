# studyMD

A lightweight, web-based study tool — think Obsidian/Notion but small and study-focused.
CLI + browser UI. Organizes your Markdown notes, renders them beautifully, generates
study notes & flashcards from books/PDFs using a local LLM (Ollama), and integrates
with [yard](https://github.com/Flaxo49ja/yard) for focus-to-earn-break-time tracking.

## Features

- **Browse & organize** Markdown notes in a vault folder
- **View / Edit / Split** modes with live preview (Mermaid diagrams, math, tables)
- **Themes**: Mocha, Dracula, Light, Nord
- **Generate notes** from pasted text or a PDF (Ollama local, or OpenAI/Anthropic via API key in Settings)
- **Flashcards**: parse `Q:`/`A:` lines or generate with AI; flip-card review
- **Yard integration**: view report, add tasks, bank reading time, spend yard time
- **In-web focus timer**: pomodoro/hour/deep plans with idle detection, lockdown, bail, yard-time earnings (shares state with yard CLI)
- **Reading mode**: auto-grants idle allowance while a note is open
- **SM-2 flashcards**: spaced repetition with due cards, ratings, and stats
- **Note links & graph**: `[[wiki-links]]`, backlinks panel, canvas graph view
- **Export to PDF**: combined HTML export with print-to-PDF
- **GitHub sync**: push vault to a private repo for backup
- **Pomodoro stats**: daily focus minutes + yard earnings chart
- **Music player**: search/download via yt-dlp, play during focus sessions
- **Read-only rendered view** also available via `viewmd` (separate tool)

## Install

```bash
git clone https://github.com/Flaxo49ja/studyMD.git
cd studyMD
pip install -r requirements.txt   # flask
# optional: build yard CLI (Rust) for focus tracking
```

Requirements: Python 3.10+, Flask, Ollama (for AI features), pdftotext (for PDF input), yard CLI (optional).

## Run

```bash
studymd            # or: python app.py
# opens http://127.0.0.1:5000
```

Set `STUDYMD_VAULT` to change the notes folder, `STUDYMD_MODEL` to change the Ollama model.

## Vault

Notes live in `~/labs/studymd/vault` by default. Any `.md` file is picked up.

## License

MIT
