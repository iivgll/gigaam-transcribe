"""История транскрипций — JSON в ~/Library/Application Support/GigaAM/."""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import List


HISTORY_DIR = Path.home() / "Library" / "Application Support" / "GigaAM"
HISTORY_FILE = HISTORY_DIR / "history.json"


@dataclass
class HistoryEntry:
    video_path: str
    txt_path: str
    srt_path: str
    timestamp: str  # ISO
    duration_sec: float = 0.0
    num_speakers: int = 0
    num_segments: int = 0
    speakers_arg: str = "auto"  # что юзер указал ("auto" / "2" / ...)


@dataclass
class History:
    entries: List[HistoryEntry] = field(default_factory=list)

    @classmethod
    def load(cls) -> "History":
        if not HISTORY_FILE.exists():
            return cls()
        try:
            data = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
            return cls(entries=[HistoryEntry(**e) for e in data.get("entries", [])])
        except (json.JSONDecodeError, TypeError):
            return cls()

    def save(self) -> None:
        HISTORY_DIR.mkdir(parents=True, exist_ok=True)
        HISTORY_FILE.write_text(
            json.dumps({"entries": [asdict(e) for e in self.entries]}, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def add(self, **kw) -> HistoryEntry:
        entry = HistoryEntry(timestamp=datetime.now().isoformat(timespec="seconds"), **kw)
        self.entries.insert(0, entry)
        # держим последние 200
        self.entries = self.entries[:200]
        self.save()
        return entry

    def remove(self, idx: int) -> None:
        if 0 <= idx < len(self.entries):
            del self.entries[idx]
            self.save()

    def clear(self) -> None:
        self.entries = []
        self.save()
