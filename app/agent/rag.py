"""Tiny keyword search over shop/courses.md (the RAG feature, no vector DB).

courses.md is split into sections by "## " headings (one section per course). A query is
matched by overlap of word stems: a stem is the first 5 letters of a lowercased word, which
is a cheap way to ignore Russian endings ("преподаватель" / "преподавателя"). A match in the
heading weighs more than a match in the body, so "Машинное обучение" finds its own section
and not the LLM course that merely mentions "основы машинного обучения".
"""

import re

from app.config import ROOT

COURSES_FILE = ROOT / "shop" / "courses.md"
TITLE_WEIGHT = 3
MAX_RESULTS = 2
STEM_LEN = 5
# Question words that appear in every query and say nothing about the topic.
STOPWORDS = {"какая", "какой", "какие", "кто", "что", "как", "его", "ее", "для", "про", "есть", "это", "или"}


def stems(text: str) -> set[str]:
    words = re.findall(r"\w+", text.lower().replace("ё", "е"))
    return {w[:STEM_LEN] for w in words if len(w) > 2 and w not in STOPWORDS}


def load_sections() -> list[dict]:
    """[{"title", "text", "title_stems", "body_stems"}] for every "## " section."""
    sections = []
    for chunk in re.split(r"^## ", COURSES_FILE.read_text(encoding="utf-8"), flags=re.M)[1:]:
        title, _, body = chunk.partition("\n")
        sections.append({"title": title.strip(), "text": body.strip(),
                         "title_stems": stems(title), "body_stems": stems(body)})
    return sections


def search_courses(query: str) -> dict:
    """Return the 1-2 best sections for the query, or an {"error": ...} the model can read."""
    query_stems = stems(query or "")
    if not query_stems:
        return {"error": "Пустой запрос: опишите, что нужно узнать о курсах"}
    scored = []
    for sec in load_sections():
        score = len(query_stems & sec["body_stems"]) + TITLE_WEIGHT * len(query_stems & sec["title_stems"])
        if score:
            scored.append((score, sec))
    if not scored:
        return {"error": "В описаниях курсов ничего не найдено по этому запросу"}
    scored.sort(key=lambda x: -x[0])  # stable: equal scores keep the file order
    return {"results": [{"title": s["title"], "text": s["text"]} for _, s in scored[:MAX_RESULTS]]}
