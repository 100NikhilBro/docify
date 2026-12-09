"""Validate Docify's bracketed citations before releasing them in the stream."""

import re


TIMESTAMP = r"\d{1,2}:\d{2}(?::\d{2})?"
CITATION = re.compile(
    rf"\[(?P<file>[^\[\]\n]+),\s*(?P<ref>page\s*\d+|summary|document|\[?{TIMESTAMP}\]?)\]",
    re.IGNORECASE,
)


def _reference(value):
    value = value.strip("[]").lower()
    if value.startswith("page"):
        return f"page {int(value[4:])}"
    if ":" in value:
        seconds = 0
        for part in value.split(":"):
            seconds = seconds * 60 + int(part)
        return seconds
    return value


def chunk_references(chunks):
    references = set()
    for chunk in chunks:
        filename = chunk.get("source_file")
        if not filename:
            continue
        page = str(chunk.get("page"))
        if page.isdecimal():
            references.add((filename, _reference(f"page {page}")))
        if filename.startswith("YouTube - "):
            for timestamp in re.findall(rf"\[({TIMESTAMP})\]", chunk.get("text", "")):
                references.add((filename, _reference(timestamp)))
    return references


def validate_citations(text, references):
    def replace(match):
        filename = match["file"].strip()
        reference = _reference(match["ref"])
        if isinstance(reference, int) and not filename.endswith(".txt"):
            filename += ".txt"
        if (filename, reference) in references:
            return match[0]
        return "(unverified source omitted)"

    return CITATION.sub(replace, text)


async def validate_citation_stream(tokens, references):
    pending = ""
    async for token in tokens:
        pending += token
        # Hold the unfinished bracketed span, including nested timestamp brackets.
        depth = 0
        end = 0
        for index, char in enumerate(pending):
            if char == "[":
                depth += 1
            elif char == "]" and depth:
                depth -= 1
            elif char == "\n":
                depth = 0
            if not depth:
                end = index + 1
        if end:
            yield validate_citations(pending[:end], references)
            pending = pending[end:]
    if pending:
        yield validate_citations(pending, references)
