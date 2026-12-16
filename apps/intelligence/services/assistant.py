"""Retrieval-augmented assistant over internal documents.

Rules enforced here, not just asked for in the prompt:
* Only approved, verified documents are retrieved for public users.
* Every citation marker in the answer is checked against the retrieved documents;
  markers that do not match are stripped and reported as unsupported.
* If no document matches, the assistant says the information is missing.
* If no provider is configured, the assistant degrades to database search and
  says so instead of inventing an answer.
* Fact and interpretation are requested as separate labelled sections.
"""
import re

from apps.core.services.search import search_chunks, snippet

from . import llm

SYSTEM_PROMPT = """You are the research assistant of the PNG Political Observatory.
Answer only from the numbered documents supplied. Rules:
1. Cite every factual claim with its document marker, e.g. [D2]. Never cite a document that is not supplied.
2. If the documents do not answer the question, say "The internal documents do not establish this." Do not guess.
3. Separate fact from interpretation with the headings "Facts" and "Interpretation". Interpretation must be
   labelled as analysis.
4. Never state that a person is guilty, corrupt or criminal. Report the accountability stage exactly as recorded.
5. State uncertainty and gaps explicitly, and include document dates when you cite them.
6. Do not use outside knowledge. Do not invent names, numbers, dates or events."""

MAX_DOCUMENTS = 6
CITATION_RE = re.compile(r"\[D(\d+)\]")


def build_context(pairs):
    blocks = []
    citations = []
    for index, (chunk, document) in enumerate(pairs, start=1):
        marker = f"D{index}"
        date = document.published_date.isoformat() if document.published_date else "date not recorded"
        blocks.append(f"[{marker}] {document.title} ({date})\n{snippet(chunk.text, '', 1200)}")
        citations.append({
            "marker": marker,
            "document_id": document.pk,
            "title": document.title,
            "date": document.published_date,
            "chunk_index": chunk.index,
        })
    return "\n\n".join(blocks), citations


def _validate_citations(answer, citations):
    valid = {citation["marker"] for citation in citations}
    used = CITATION_RE.findall(answer or "")
    unsupported = sorted({f"D{number}" for number in used} - valid)
    for marker in unsupported:
        answer = answer.replace(f"[{marker}]", "")
    return answer, unsupported


def answer_question(question, *, include_unapproved=False, limit=MAX_DOCUMENTS):
    question = (question or "").strip()
    result = {
        "question": question,
        "answer": "",
        "mode": "search",
        "citations": [],
        "unsupported_citations": [],
        "documents": [],
        "error": "",
        "fact_separated": False,
    }
    if len(question) < 3:
        result["answer"] = "Please ask a longer question."
        return result

    pairs = search_chunks(question, include_unapproved=include_unapproved, limit=limit)
    if not pairs:
        result["answer"] = ("The internal documents do not establish this. No approved document matches the "
                            "question, so no answer is given.")
        return result

    context, citations = build_context(pairs)
    result["citations"] = citations
    result["documents"] = [citation["title"] for citation in citations]

    if not llm.is_configured():
        lines = ["No language-model provider is configured, so this is a document search result, not a "
                 "generated answer. The matching passages are listed below."]
        for citation in citations:
            lines.append(f"[{citation['marker']}] {citation['title']}")
        result["answer"] = "\n".join(lines)
        result["error"] = "No LLM provider configured; showing retrieved documents only."
        return result

    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {"role": "user", "content": f"Documents:\n{context}\n\nQuestion: {question}"},
    ]
    try:
        text = llm.chat(messages)
    except llm.LLMUnavailable as exc:
        result["answer"] = ("The assistant could not reach its language-model provider. The matching documents are "
                            "listed below; no generated answer is given.")
        result["error"] = str(exc)
        return result

    text, unsupported = _validate_citations(text, citations)
    result["answer"] = text
    result["mode"] = "llm"
    result["unsupported_citations"] = unsupported
    result["fact_separated"] = "facts" in text.lower() and "interpretation" in text.lower()
    return result
