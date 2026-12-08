"""Wiki-link parsing and backlinks for studyMD notes."""
import os, re
from pathlib import Path

VAULT = Path(os.environ.get("STUDYMD_VAULT", str(Path.home() / "labs" / "studymd" / "vault")))

LINK_RE = re.compile(r"\[\[([^\]|]+)(?:\|([^\]]+))?\]\]")


def _md_files():
    out = []
    for root, _, fs in os.walk(VAULT):
        for fn in fs:
            if fn.endswith(".md"):
                out.append(os.path.relpath(os.path.join(root, fn), VAULT))
    return sorted(out)


def _resolve(name):
    # find a md file whose stem matches name (case-insensitive)
    name = name.strip()
    for rel in _md_files():
        if Path(rel).stem.lower() == name.lower():
            return rel
        if rel.lower() == (name + ".md").lower():
            return rel
    return None


def parse_links(content):
    links = []
    for m in LINK_RE.finditer(content):
        target = m.group(1).strip()
        alias = m.group(2)
        links.append({"target": target, "alias": alias, "resolved": _resolve(target)})
    return links


def build_graph():
    nodes = []
    edges = []
    files = _md_files()
    for rel in files:
        try:
            content = (VAULT / rel).read_text(encoding="utf-8")
        except Exception:
            content = ""
        nodes.append({"id": rel, "label": Path(rel).stem})
        for lk in parse_links(content):
            if lk["resolved"]:
                edges.append({"from": rel, "to": lk["resolved"]})
    return {"nodes": nodes, "edges": edges}


def backlinks_for(rel):
    result = []
    for other in _md_files():
        if other == rel:
            continue
        try:
            content = (VAULT / other).read_text(encoding="utf-8")
        except Exception:
            content = ""
        for lk in parse_links(content):
            if lk["resolved"] == rel:
                result.append(other)
                break
    return result


def outgoing_for(rel):
    try:
        content = (VAULT / rel).read_text(encoding="utf-8")
    except Exception:
        content = ""
    return [lk["resolved"] for lk in parse_links(content) if lk["resolved"]]
