import argparse
from contextlib import contextmanager
from functools import lru_cache
import hashlib
import json
import math
import os
from pathlib import Path
import tempfile
from threading import Lock
from typing import Iterator

import fitz
import httpx
from pydantic import BaseModel, Field, FiniteFloat, ValidationError, model_validator

from app.core.config import Settings, get_settings
from app.services.resume_service import pdf_lock


INDEX_VERSION = 1
INDEX_FILENAME = "playbook_index.json"
CHUNK_WORDS = 190
OVERLAP_WORDS = 25
EMBED_BATCH_SIZE = 16

# Cache the search vectors for the phases the live interview uses repeatedly.
PLAYBOOK_QUERIES = {
    "opening": "How to start an interview: a brief introduction, explain the format, reduce uncertainty, and ask a job-related opening question.",
    "technical": "Technical interview question bank: role-specific practical questions, debugging, system design, and difficulty matched to the role.",
    "hr": "HR and hiring-manager question bank: role motivation, responsibilities, teamwork, and relevant experience.",
    "behavioral": "Behavioral question bank: ask about a specific past event, individual contribution, actions, and measured outcomes.",
    "mixed": "Design competencies before questions: balance behavioral experience, situational reasoning and technical work evidence in a structured interview.",
    "followup": "Follow-up questions and the evidence funnel: neutral probes for specific context, actions, reasoning, results, and vague answers.",
    "scoring": "Score answers with behavioral anchors: assess demonstrated evidence against competency-specific criteria and identify missing evidence.",
    "coding": "Live coding and system design scoring dimensions: correctness, reasoning, testing, edge cases, practical constraints and communication.",
    "feedback": "How to end the interview and give useful feedback: respectful close, point to specific evidence and give actionable improvements.",
}


class PlaybookPassage(BaseModel):
    source: str
    page: int = Field(ge=1)
    heading: str
    text: str = Field(min_length=1)


class IndexedPassage(PlaybookPassage):
    embedding: list[FiniteFloat] = Field(min_length=1)


class PlaybookIndex(BaseModel):
    version: int
    model: str
    source_hashes: dict[str, str]
    queries: dict[str, str]
    query_embeddings: dict[str, list[FiniteFloat]]
    chunk_words: int
    overlap_words: int
    passages: list[IndexedPassage] = Field(min_length=1)

    @model_validator(mode="after")
    def validate_embeddings(self) -> "PlaybookIndex":
        dimensions = len(self.passages[0].embedding)
        if self.query_embeddings.keys() != self.queries.keys() or any(
            len(vector) != dimensions or not any(vector)
            for vector in [*(entry.embedding for entry in self.passages), *self.query_embeddings.values()]
        ):
            raise ValueError("The playbook index has missing or inconsistent vectors")
        return self


def page_passages(source: str, content: bytes) -> list[PlaybookPassage]:
    passages = []
    with pdf_lock, fitz.open(stream=content, filetype="pdf") as document:
        if document.needs_pass:
            raise ValueError(f"Unlock {source} before indexing it")
        for page_number, page in enumerate(document, start=1):
            lines = [" ".join(line.split()) for line in page.get_text(sort=True).splitlines()]
            lines = [
                line for line in lines if line and not line.startswith("INTERVIEWER PLAYBOOK /")
                and not (line.startswith("THE INTERVIEWER") and "FIELD GUIDE" in line)
            ]
            if not lines:
                continue
            heading = lines[0] if len(lines[0]) <= 110 else ""
            words = " ".join(lines[1:] if heading and len(lines) > 1 else lines).split()
            start = 0
            while start < len(words):
                end = min(start + CHUNK_WORDS, len(words))
                if end < len(words):
                    # Prefer a nearby sentence boundary while keeping the window bounded.
                    end = next(
                        (boundary for boundary in range(end, end - OVERLAP_WORDS, -1)
                         if words[boundary - 1].endswith((".", "?", "!"))),
                        end,
                    )
                passages.append(PlaybookPassage(source=source, page=page_number, heading=heading, text=" ".join(words[start:end])))
                if end == len(words):
                    break
                start = end - OVERLAP_WORDS
    if not passages:
        raise ValueError(f"{source} has no searchable text. Use a PDF with selectable text.")
    return passages


@contextmanager
def index_write_lock(path: Path) -> Iterator[None]:
    # The app runs on Linux locally and in Docker. A process lock lets workers reuse one build.
    import fcntl

    lock_id = hashlib.sha256(str(path.resolve()).encode()).hexdigest()
    lock_path = Path(tempfile.gettempdir()) / f"interviewai-playbook-{lock_id}.lock"
    with lock_path.open("a") as file:
        fcntl.flock(file, fcntl.LOCK_EX)
        yield


class InterviewPlaybook:
    def __init__(self, settings: Settings) -> None:
        self.directory = settings.playbook_dir
        self.path = self.directory / INDEX_FILENAME
        self.model = settings.playbook_embed_model
        self.embed_url = f"{settings.ollama_base_url.strip().rstrip('/')}/api/embed"
        self.timeout = httpx.Timeout(settings.llm_timeout_seconds, connect=3.0)
        self._cached: PlaybookIndex | None = None
        self._lock = Lock()

    def _embed(self, texts: list[str]) -> list[list[float]]:
        vectors = []
        with httpx.Client(timeout=self.timeout, trust_env=False) as client:
            for start in range(0, len(texts), EMBED_BATCH_SIZE):
                batch = texts[start:start + EMBED_BATCH_SIZE]
                try:
                    response = client.post(self.embed_url, json={"model": self.model, "input": batch, "truncate": False})
                except httpx.InvalidURL as error:
                    raise ValueError("Configure a valid OLLAMA_BASE_URL for playbook embeddings") from error
                response.raise_for_status()
                data = response.json()
                batch_vectors = data.get("embeddings") if isinstance(data, dict) else None
                if not isinstance(batch_vectors, list) or len(batch_vectors) != len(batch):
                    raise ValueError("Ollama returned an unexpected number of playbook embeddings")
                vectors.extend(batch_vectors)
        return vectors

    def _read_matching_index(self, metadata: dict) -> PlaybookIndex | None:
        try:
            index = PlaybookIndex.model_validate_json(self.path.read_bytes())
        except (OSError, ValidationError):
            return None
        return index if all(getattr(index, key) == value for key, value in metadata.items()) else None

    def _write_index(self, index: PlaybookIndex) -> None:
        temporary_path = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.directory, delete=False) as file:
                temporary_path = Path(file.name)
                file.write(index.model_dump_json())
                file.write("\n")
            os.replace(temporary_path, self.path)
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)

    def ensure_index(self) -> tuple[PlaybookIndex, bool]:
        with self._lock:
            sources = {
                file.name: file.read_bytes() for file in sorted(self.directory.iterdir())
                if file.is_file() and file.suffix.casefold() == ".pdf"
            }
            if not sources:
                raise FileNotFoundError(f"No playbook PDFs found in {self.directory}")
            metadata = {
                "version": INDEX_VERSION, "model": self.model,
                "source_hashes": {name: hashlib.sha256(content).hexdigest() for name, content in sources.items()},
                "queries": PLAYBOOK_QUERIES, "chunk_words": CHUNK_WORDS, "overlap_words": OVERLAP_WORDS,
            }
            if self._cached and all(getattr(self._cached, key) == value for key, value in metadata.items()):
                return self._cached, False
            index = self._read_matching_index(metadata)
            if index is not None:
                self._cached = index
                return index, False

            with index_write_lock(self.path):
                index = self._read_matching_index(metadata)
                if index is not None:
                    self._cached = index
                    return index, False
                chunks = [chunk for source, content in sources.items() for chunk in page_passages(source, content)]
                inputs = [f"search_document: {chunk.heading}\n{chunk.text}" for chunk in chunks]
                inputs.extend(f"search_query: {query}" for query in PLAYBOOK_QUERIES.values())
                vectors = self._embed(inputs)
                index = PlaybookIndex(
                    **metadata,
                    passages=[IndexedPassage(**chunk.model_dump(), embedding=vector) for chunk, vector in zip(chunks, vectors)],
                    query_embeddings=dict(zip(PLAYBOOK_QUERIES, vectors[len(chunks):], strict=True)),
                )
                self._write_index(index)
                self._cached = index
                return index, True

    def search_interview_playbook(self, query: str, *, limit: int = 3) -> list[PlaybookPassage]:
        """Find relevant passages in the local playbook by topic key or free-text question."""
        if not query.strip() or not 1 <= limit <= 10:
            raise ValueError("Enter a search query and request between 1 and 10 results")
        index, _ = self.ensure_index()
        vector = index.query_embeddings.get(query)
        if vector is None:
            vector = self._embed([f"search_query: {query[:2000]}"])[0]
        return self._rank(index, vector, limit)

    def guidance(self, topics: tuple[str, ...]) -> list[PlaybookPassage]:
        passages = []
        seen_pages = set()
        for topic in topics:
            for match in self.search_interview_playbook(topic):
                page = (match.source, match.page)
                if page not in seen_pages:
                    passages.append(match)
                    seen_pages.add(page)
                    break
        return passages

    @staticmethod
    def _rank(index: PlaybookIndex, vector: list[float], limit: int) -> list[PlaybookPassage]:
        if len(vector) != len(index.passages[0].embedding) or not any(vector):
            raise ValueError("The query embedding does not match the playbook index")
        # Ollama returns unit-length embeddings, so the dot product ranks by cosine similarity.
        ranked = sorted(index.passages, key=lambda passage: math.fsum(x * y for x, y in zip(vector, passage.embedding)), reverse=True)
        matches = []
        seen_pages = set()
        for item in ranked:
            if (item.source, item.page) in seen_pages:
                continue
            matches.append(PlaybookPassage.model_validate(item.model_dump(exclude={"embedding"})))
            seen_pages.add((item.source, item.page))
            if len(matches) == limit:
                break
        return matches


@lru_cache
def get_interview_playbook() -> InterviewPlaybook:
    return InterviewPlaybook(get_settings())


def main() -> None:
    parser = argparse.ArgumentParser(description="Index or search the local interview playbook")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("index", help="Build the JSON index or verify the existing cache")
    search = commands.add_parser("search", help="Search by topic key or free-text query")
    search.add_argument("query")
    search.add_argument("--limit", type=int, default=3)
    args = parser.parse_args()
    playbook = get_interview_playbook()
    try:
        if args.command == "index":
            index, built = playbook.ensure_index()
            print(f"{'Built' if built else 'Reused'} {playbook.path} ({len(index.passages)} passages, {len(index.source_hashes)} PDFs, {index.model})")
        else:
            for result in playbook.search_interview_playbook(args.query, limit=args.limit):
                print(f"{result.source}, p. {result.page} · {result.heading}\n{result.text}\n")
    except (OSError, RuntimeError, ValueError, httpx.HTTPError) as error:
        parser.exit(1, f"Playbook error: {error}\n")


if __name__ == "__main__":
    main()
