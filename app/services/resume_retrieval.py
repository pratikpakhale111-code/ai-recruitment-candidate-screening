"""Retrieve source passages for verified resume evidence using a per-candidate Chroma index."""
import hashlib
import math
import re
from collections import Counter
from uuid import uuid4

import chromadb

from app.services.resume_text import LIST_MARKERS, PDF_MARKERS, list_text
from app.services.profile_analyzer import candidate_contribution_text


PASSAGE = re.compile(
    rf"\S[\s\S]*?(?=(?<=[.!?])\s|\n[ \t]*[A-Z{re.escape(LIST_MARKERS)}]|\n\s*\n|\Z)"
)


def _vector(text):
    # Local hashed term frequencies keep indexing independent of hosted embedding models.
    values = [0.0] * 384
    for word, count in Counter(re.findall(r"[\w+#]+", text.casefold())).items():
        index = int.from_bytes(hashlib.blake2s(word.encode(), digest_size=4).digest(), "big")
        values[index % len(values)] += 1 + math.log(count)
    return values


def add_resume_citations(candidate_id, text, evidence):
    for item in evidence:
        item["citations"] = []
    if not text or not any(item.get("snippets") for item in evidence):
        return

    # Keep PDF-wrapped sentences together. Offsets refer to the original extracted text.
    passages = []
    for match in PASSAGE.finditer(text):
        first = match.start()
        if text[first] in PDF_MARKERS:
            first = match.end() - len(list_text(match[0]))
        for start in range(first, match.end(), 1000):
            end = min(start + 1000, match.end())
            passages.append((start, end, text[start:end]))
    if not passages:
        return

    client = chromadb.EphemeralClient()
    collection = client.create_collection("resume-" + uuid4().hex, embedding_function=None)
    try:
        for offset in range(0, len(passages), 256):
            batch = passages[offset:offset + 256]
            indices = range(offset, offset + len(batch))
            collection.add(
                ids=[str(i) for i in indices],
                embeddings=[_vector(p[2]) for p in batch],
                metadatas=[{"passage": i} for i in indices],
            )
        for item in evidence:
            if item.get("source") != "resume" or not item.get("snippets"):
                continue
            patterns = [
                re.compile(r"(?<!\w)" + r"\s+".join(map(re.escape, cleaned.split())) + r"(?!\w)", re.I)
                for quote in item["snippets"] if (cleaned := list_text(quote).strip())
            ]
            eligible = []
            for i, (_, _, passage) in enumerate(passages):
                source = candidate_contribution_text(passage) if item.get("status") == "matched" else passage
                if any(pattern.search(source) for pattern in patterns):
                    eligible.append(i)
            if not eligible:
                continue
            query = " ".join([item["criterion"], *item["snippets"]])
            hits = collection.query(query_embeddings=[_vector(query)], where={"passage": {"$in": eligible}},
                                    n_results=min(3, len(eligible)), include=[])
            for index in hits["ids"][0]:
                start, end, quote = passages[int(index)]
                item["citations"].append({"candidate_id": candidate_id, "start_char": start,
                                          "end_char": end, "quote": quote})
    finally:
        client.delete_collection(collection.name)
