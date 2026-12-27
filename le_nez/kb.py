"""Local 6-module perfumery knowledge base and retrieval helper."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .common import DATA, load

KB_MODULES = (
    "materials",
    "ifra_guide",
    "accords",
    "troubleshooting",
    "reverse",
    "supply_chain",
)

_CAS_RE = re.compile(r"\b[1-9][0-9]{1,6}-[0-9]{2}-[0-9]\b")
_LATIN_RE = re.compile(r"[a-z0-9][a-z0-9\-_.]+")
_CJK_SEQ_RE = re.compile(r"[\u4e00-\u9fff]+")


def _tokenize(text: str) -> set[str]:
    lower = text.casefold()
    tokens: set[str] = set(_CAS_RE.findall(lower))
    tokens.update(_LATIN_RE.findall(lower))
    for seq in _CJK_SEQ_RE.findall(lower):
        if len(seq) == 1:
            tokens.add(seq)
            continue
        tokens.add(seq)
        for i in range(len(seq) - 1):
            tokens.add(seq[i : i + 2])
    return tokens


@dataclass(frozen=True)
class Entry:
    module: str
    title: str
    content: str
    cas_numbers: tuple[str, ...]
    tokens: frozenset[str]

    def to_dict(self, score: float) -> dict[str, Any]:
        return {
            "module": self.module,
            "title": self.title,
            "content": self.content,
            "cas_numbers": list(self.cas_numbers),
            "score": round(score, 3),
        }


class KnowledgeBase:
    """Loads the 6 structured KB collections and ranks relevant snippets."""

    def __init__(self, kb_dir: Path | None = None) -> None:
        self.kb_dir = Path(kb_dir or (DATA / "kb"))
        self._raw: dict[str, dict[str, Any]] = {}
        self._entries: list[Entry] = []
        self._load_all()

    def _load_all(self) -> None:
        for name in KB_MODULES:
            data = load(self.kb_dir / f"{name}.json")
            self._raw[name] = data
            self._entries.extend(self._index_module(name, data))

    def _make_entry(
        self,
        module: str,
        title: str,
        content: str,
        extra_text: str = "",
        cas_numbers: tuple[str, ...] = (),
    ) -> Entry:
        joined = f"{title} {content} {extra_text} {' '.join(cas_numbers)}"
        return Entry(
            module=module,
            title=title,
            content=content,
            cas_numbers=cas_numbers,
            tokens=frozenset(_tokenize(joined)),
        )

    def _index_module(self, name: str, data: dict[str, Any]) -> list[Entry]:
        entries: list[Entry] = []
        if name == "materials":
            for item in data["items"]:
                title = f"{item['name_en']} / {item['name_cn']} (CAS {item['cas_number']})"
                risk = "【高造假预警】" if item.get("high_adulteration_risk") else ""
                content = (
                    f"{risk}[{item['tier']}/{item['category']}] 气味：{item['odor']}；"
                    f"推荐稀释：{item['typical_dilution']}；参考比例：{item['typical_usage_ppt']}‰。"
                    f"{item['notes']}"
                )
                entries.append(
                    self._make_entry(name, title, content, cas_numbers=(item["cas_number"],))
                )
        elif name == "ifra_guide":
            for cat in data["categories"]:
                title = f"IFRA {cat['code']} ({cat['name']})"
                content = f"适用：{cat['examples']}。{cat['notes']}"
                entries.append(self._make_entry(name, title, content))
            for rule in data["rules"]:
                entries.append(self._make_entry(name, rule["title"], rule["guidance"]))
        elif name == "accords":
            for item in data["items"]:
                title = f"{item['name']} [{item['family']}]"
                content = f"参考骨架：{item['skeleton']}。说明：{item['notes']}"
                entries.append(self._make_entry(name, title, content))
        elif name == "troubleshooting":
            for item in data["items"]:
                extra = " ".join(item.get("symptoms", []))
                entries.append(
                    self._make_entry(name, item["question"], item["solution"], extra_text=extra)
                )
        elif name == "reverse":
            for p in data.get("perfumes", []):
                title = f"{p['perfume_name']} ({p['focus']})"
                content = f"{p['summary']} 来源：{p['url']}"
                entries.append(self._make_entry(name, title, content))
            for sub in data.get("substitutes", []):
                aliases = " / ".join(sub.get("aliases", []))
                title = f"替代推演：{sub['target']} ({sub['constraint']})"
                content = (
                    f"别名：{aliases}；候选组合：{', '.join(sub['options'])}；"
                    f"差异：{sub['tradeoff']}"
                )
                entries.append(self._make_entry(name, title, content, extra_text=aliases))
            for allergen, note in data.get("inci", {}).items():
                entries.append(self._make_entry(name, f"INCI 致敏原：{allergen}", note))
        elif name == "supply_chain":
            for watch in data.get("high_adulteration_watchlist", []):
                title = f"高造假预警：{watch['name']} (CAS {watch['cas_number']})"
                content = f"风险等级：{watch['risk']}。{watch['rule']}"
                entries.append(
                    self._make_entry(name, title, content, cas_numbers=(watch["cas_number"],))
                )
            for item in data.get("nmpa_compliance", []):
                entries.append(self._make_entry(name, item["topic"], item["details"]))
            for item in data.get("excipients_and_packaging", []):
                entries.append(self._make_entry(name, item["item"], item["notes"]))
        return entries

    def modules(self) -> tuple[str, ...]:
        return KB_MODULES

    def module_data(self, name: str) -> dict[str, Any]:
        if name not in self._raw:
            raise ValueError(f"unknown KB module: {name}")
        return self._raw[name]

    def summary(self) -> dict[str, int]:
        counts = {m: 0 for m in KB_MODULES}
        for entry in self._entries:
            counts[entry.module] += 1
        return counts

    def search(
        self,
        query: str,
        module: str | None = None,
        limit: int = 5,
    ) -> list[dict[str, Any]]:
        if module is not None and module not in self._raw:
            raise ValueError(f"unknown KB module: {module}")
        q_tokens = _tokenize(query)
        q_cas = set(_CAS_RE.findall(query))
        q_lower = query.casefold().strip()
        if not q_tokens and not q_cas:
            return []

        scored: list[tuple[float, Entry]] = []
        for entry in self._entries:
            if module is not None and entry.module != module:
                continue
            score = 0.0
            if q_cas and q_cas.intersection(entry.cas_numbers):
                score += 10.0
            overlap = q_tokens.intersection(entry.tokens)
            if overlap:
                score += sum(2.0 if len(t) >= 3 else 1.0 for t in overlap)
            if q_lower and q_lower in entry.title.casefold():
                score += 4.0
            if score > 0:
                scored.append((score, entry))

        scored.sort(key=lambda pair: (-pair[0], pair[1].module, pair[1].title))
        return [entry.to_dict(score) for score, entry in scored[:limit]]

    def context_for(
        self,
        query: str,
        preferred_modules: tuple[str, ...] | None = None,
        limit: int = 4,
        max_chars: int = 2400,
    ) -> str:
        hits = self.search(query, limit=limit * 2)
        if preferred_modules:
            pref = set(preferred_modules)
            hits.sort(
                key=lambda h: (
                    0 if h["module"] in pref else 1,
                    -float(h["score"]),
                )
            )
        selected = hits[:limit]
        if not selected:
            return ""
        lines = ["[Le Nez Knowledge Base Context]"]
        total = len(lines[0])
        for item in selected:
            line = f"- ({item['module']}) {item['title']}: {item['content']}"
            if total + len(line) + 1 > max_chars:
                break
            lines.append(line)
            total += len(line) + 1
        return "\n".join(lines)
