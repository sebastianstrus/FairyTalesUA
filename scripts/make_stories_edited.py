#!/usr/bin/env python3
"""Builds stories_ua_edited.json for TTS: drops questions, prepends the title to the text."""
import json
from pathlib import Path

src = Path("FairyTalesUA/Resources/stories_ua.json")
dst = src.with_name("stories_ua_edited.json")

stories = json.loads(src.read_text(encoding="utf-8"))["stories"]
out = []
for s in stories:
    title = s["title"].strip()
    # Title already ending with "." or "?" only gets a space; otherwise add ". "
    prefix = title + " " if title.endswith((".", "?")) else title + ". "
    out.append({"id": s["id"], "title": s["title"], "text": prefix + s["text"].strip()})

dst.write_text(json.dumps({"stories": out}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
print(f"Wrote {len(out)} stories to {dst}")
