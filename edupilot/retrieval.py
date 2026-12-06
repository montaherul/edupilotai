"""Offline, persistent retrieval over the course notes in ``data/materials/``.

A tiny deterministic hash embedding keeps this module completely local: there
are no API keys and no model downloads, so it works on a fresh machine. Every
failure is logged and swallowed because retrieval is an optional enhancement,
never a reason for the tutor to crash.
"""

from __future__ import annotations

import hashlib
import logging
import math
import re
from pathlib import Path
from typing import Any

from . import config

logger = logging.getLogger(__name__)

_WORD_RE = re.compile(r"[a-z0-9]+")

try:
    import chromadb
    from chromadb.api.types import Documents, Embeddings
    from chromadb.utils.embedding_functions import register_embedding_function

    _IMPORT_ERROR: Exception | None = None
except Exception as exc:  # pragma: no cover - chromadb may be an optional extra
    chromadb = None  # type: ignore[assignment]
    Documents = list[str]  # type: ignore[assignment,misc]
    Embeddings = list[list[float]]  # type: ignore[assignment,misc]

    def register_embedding_function(cls: Any) -> Any:  # type: ignore[no-redef]
        """No-op fallback so the module still imports without Chroma."""
        return cls

    _IMPORT_ERROR = exc

_EMBEDDING_BASE = chromadb.EmbeddingFunction if chromadb is not None else object


@register_embedding_function
class HashingEmbeddingFunction(_EMBEDDING_BASE):  # type: ignore[misc,valid-type]
    """Deterministic 256-dimensional local embeddings for notes and queries.

    Chosen over Chroma's default embedding function because this machine has
    no API keys and must work offline: hashing needs no model download, no
    setup, and produces identical vectors on every run. Lowercased word
    unigrams and bigrams are hashed into fixed buckets with blake2b (stable
    across processes, unlike Python's salted ``hash()``) and the resulting
    vector is L2-normalised.
    """

    DIMENSIONS = 256

    def __init__(self, dimensions: int = DIMENSIONS) -> None:
        self.dimensions = max(1, int(dimensions))

    @staticmethod
    def name() -> str:
        """Return the stable name Chroma persists with the collection."""
        return "edupilot_hashing_256"

    def get_config(self) -> dict[str, Any]:
        """Return the serialisable configuration stored by Chroma."""
        return {"dimensions": self.dimensions}

    @staticmethod
    def build_from_config(settings: dict[str, Any]) -> HashingEmbeddingFunction:
        """Rebuild an instance from the configuration loaded by Chroma."""
        return HashingEmbeddingFunction(int(settings.get("dimensions", 256)))

    def __call__(self, input: Documents) -> Embeddings:
        """Embed a batch of documents (or a search query) as float vectors."""
        return [self._embed_one(str(text)) for text in input]

    def _embed_one(self, text: str) -> list[float]:
        """Hash unigrams and bigrams into one L2-normalised vector."""
        vector = [0.0] * self.dimensions
        words = _WORD_RE.findall(text.lower())
        tokens = words + [f"{first}_{second}" for first, second in zip(words, words[1:])]
        for token in tokens:
            digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
            vector[int.from_bytes(digest, "big") % self.dimensions] += 1.0
        norm = math.sqrt(sum(value * value for value in vector))
        if norm == 0.0:
            return vector
        return [value / norm for value in vector]


_EMBEDDING_FUNCTION = HashingEmbeddingFunction()


def _topic_for_filename(filename: str) -> str:
    """Map a markdown filename to a configured topic name.

    Files are named after a leading keyword (``conditionals.md`` ->
    "Conditionals (if/else)"). If nothing matches, a readable title derived
    from the stem is used so the material is still indexed.
    """
    stem = Path(filename).stem
    words = _WORD_RE.findall(stem.lower())
    if not words:
        return stem
    names = config.topic_names()
    for name in names:
        if _WORD_RE.findall(name.lower()) == words:
            return name
    candidates = [name for name in names if words[0] in _WORD_RE.findall(name.lower())]
    if candidates:
        return min(candidates, key=len)
    return " ".join(word.capitalize() for word in words)


def _split_blocks(text: str) -> list[str]:
    """Split markdown into heading-led blocks and paragraphs, keeping fences."""
    blocks: list[str] = []
    current: list[str] = []
    in_fence = False
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("```"):
            in_fence = not in_fence
            current.append(line)
            continue
        is_heading = (not in_fence) and stripped.startswith("#")
        if is_heading and current:
            blocks.append("\n".join(current).strip())
            current = [line]
        elif not stripped and not in_fence:
            if current:
                blocks.append("\n".join(current).strip())
                current = []
        else:
            current.append(line)
    if current:
        blocks.append("\n".join(current).strip())
    return [block for block in blocks if block]


def _slice_block(block: str, size: int) -> list[str]:
    """Break an oversized block at a line or sentence boundary."""
    if len(block) <= size:
        return [block]
    pieces: list[str] = []
    rest = block
    while len(rest) > size:
        window = rest[:size]
        cut = max(
            window.rfind("\n"),
            window.rfind(". "),
            window.rfind("? "),
            window.rfind("! "),
        )
        cut = cut + 1 if cut >= size // 2 else size
        pieces.append(rest[:cut].strip())
        rest = rest[cut:].lstrip()
    if rest.strip():
        pieces.append(rest.strip())
    return pieces


def _chunk_text(text: str) -> list[str]:
    """Chunk markdown by headings/paragraphs, with a character overlap."""
    size = max(1, int(config.CHUNK_SIZE))
    overlap = max(0, min(int(config.CHUNK_OVERLAP), size // 2))

    chunks: list[str] = []
    current = ""
    for block in _split_blocks(text):
        for piece in _slice_block(block, size):
            candidate = f"{current}\n\n{piece}" if current else piece
            if len(candidate) <= size:
                current = candidate
                continue
            if current:
                chunks.append(current)
                tail = ""
                if overlap:
                    # Start the overlap at a line/word boundary so retrieved
                    # chunks do not begin in the middle of a word or code token.
                    raw_tail = current[-overlap:]
                    line_break = raw_tail.find("\n")
                    if line_break >= 0:
                        tail = raw_tail[line_break + 1:].lstrip()
                    else:
                        separator = re.search(r"\s", raw_tail)
                        tail = (raw_tail[separator.end():] if separator else raw_tail).lstrip()
                current = f"{tail}\n\n{piece}" if tail else piece
            else:
                current = piece
            while len(current) > size:
                chunks.append(current[:size])
                current = current[size - overlap:] if overlap else current[size:]
    if current.strip():
        chunks.append(current)
    return [chunk.strip() for chunk in chunks if chunk.strip()]


def collection_name(course_code: str | None = None) -> str:
    """Return the Chroma collection for a course (None = legacy collection)."""
    if not str(course_code or "").strip():
        return config.CHROMA_COLLECTION
    safe = re.sub(r"[^a-z0-9_-]+", "-", str(course_code).lower()).strip("-")
    return f"{config.CHROMA_COLLECTION}--{safe}" if safe else config.CHROMA_COLLECTION


def _get_collection(name: str | None = None) -> Any:
    """Open a persistent Chroma collection, or return None on any problem."""
    if chromadb is None or _IMPORT_ERROR is not None:
        return None
    client = chromadb.PersistentClient(path=str(config.CHROMA_PATH))
    return client.get_or_create_collection(
        name=name or config.CHROMA_COLLECTION,
        embedding_function=_EMBEDDING_FUNCTION,
        metadata={"hnsw:space": "cosine"},
    )


def build_index(force: bool = False) -> int:
    """Index every markdown file under ``MATERIALS_DIR`` into Chroma.

    Existing chunks are reused unless ``force`` is True. Any problem is logged
    and reported as zero rather than raising into the application.

    Args:
        force: Rebuild the collection from scratch even if it has chunks.

    Returns:
        The number of chunks in the collection, or 0 on failure.
    """
    try:
        if chromadb is None or _IMPORT_ERROR is not None:
            raise RuntimeError(f"chromadb unavailable: {_IMPORT_ERROR}")
        if not config.MATERIALS_DIR.is_dir():
            logger.warning("Materials directory missing: %s", config.MATERIALS_DIR)
            return 0

        client = chromadb.PersistentClient(path=str(config.CHROMA_PATH))
        if force:
            try:
                client.delete_collection(name=config.CHROMA_COLLECTION)
            except Exception:  # noqa: BLE001 - no collection to delete yet
                logger.debug("No previous retrieval collection to delete", exc_info=True)
        collection = client.get_or_create_collection(
            name=config.CHROMA_COLLECTION,
            embedding_function=_EMBEDDING_FUNCTION,
            metadata={"hnsw:space": "cosine"},
        )
        if collection.count() > 0 and not force:
            logger.info("Retrieval index already has %d chunks; skipping build", collection.count())
            return int(collection.count())

        documents: list[str] = []
        ids: list[str] = []
        metadatas: list[dict[str, str]] = []
        files = sorted(config.MATERIALS_DIR.glob("*.md"))
        for path in files:
            topic = _topic_for_filename(path.name)
            text = path.read_text(encoding="utf-8")
            for index, chunk in enumerate(_chunk_text(text)):
                documents.append(chunk)
                ids.append(f"{path.stem}-{index:04d}")
                metadatas.append({"topic": topic, "source": path.name})
        if not documents:
            logger.warning("No usable markdown found in %s", config.MATERIALS_DIR)
            return 0

        embeddings = _EMBEDDING_FUNCTION(documents)
        collection.add(ids=ids, documents=documents, metadatas=metadatas, embeddings=embeddings)
        total = int(collection.count())
        logger.info("Indexed %d chunks from %d material files", total, len(files))
        return total
    except Exception as exc:  # noqa: BLE001 - retrieval must not crash the app
        logger.exception("Could not build retrieval index: %s", exc)
        return 0


def build_course_index(
    course_code: str,
    items: list[dict[str, Any]],
    force: bool = False,
) -> int:
    """Index one course's material files into its own Chroma collection.

    ``items`` are course topic rows with ``title`` and ``source_file``. The
    source file is resolved inside ``data/materials/<course_code>/`` (or the
    materials root for legacy files). Topic metadata uses the exact title so
    retrieval can filter to the selected topic only.
    """
    try:
        if chromadb is None or _IMPORT_ERROR is not None:
            raise RuntimeError(f"chromadb unavailable: {_IMPORT_ERROR}")
        name = collection_name(course_code)
        client = chromadb.PersistentClient(path=str(config.CHROMA_PATH))
        if force:
            try:
                client.delete_collection(name=name)
            except Exception:  # noqa: BLE001 - nothing to delete yet
                logger.debug("No previous course collection to delete", exc_info=True)
        collection = client.get_or_create_collection(
            name=name,
            embedding_function=_EMBEDDING_FUNCTION,
            metadata={"hnsw:space": "cosine"},
        )
        if int(collection.count()) > 0 and not force:
            return int(collection.count())
        documents: list[str] = []
        ids: list[str] = []
        metadatas: list[dict[str, str]] = []
        base = config.MATERIALS_DIR / str(course_code)
        for item in items:
            title = str(item.get("title") or "").strip()
            source = str(item.get("source_file") or "").strip()
            if not title or not source:
                continue
            path = base / Path(source).name
            if not path.exists():
                path = config.MATERIALS_DIR / Path(source).name
            if not path.exists():
                continue
            text = path.read_text(encoding="utf-8", errors="ignore")
            for index, chunk in enumerate(_chunk_text(text)):
                documents.append(chunk)
                ids.append(f"{Path(source).stem}-{index:04d}")
                metadatas.append(
                    {
                        "topic": title,
                        "course_id": str(item.get("course_id") or ""),
                        "source": path.name,
                    }
                )
        if not documents:
            logger.warning("No material files found for course %s", course_code)
            return 0
        embeddings = _EMBEDDING_FUNCTION(documents)
        collection.add(
            ids=ids, documents=documents, metadatas=metadatas, embeddings=embeddings
        )
        total = int(collection.count())
        logger.info("Indexed %d chunks for course %s", total, course_code)
        return total
    except Exception as exc:  # noqa: BLE001 - retrieval never crashes the app
        logger.exception("Could not build course index for %s: %s", course_code, exc)
        return 0


def course_index_ready(course_code: str | None) -> bool:
    """Return True when a course collection has at least one chunk."""
    try:
        collection = _get_collection(collection_name(course_code))
        return collection is not None and int(collection.count()) > 0
    except Exception as exc:  # noqa: BLE001
        logger.exception("Could not check course index: %s", exc)
        return False


def retrieve(
    topic: str,
    query: str = "",
    k: int = config.RETRIEVAL_K,
    course_code: str | None = None,
) -> list[str]:
    """Return up to ``k`` indexed chunks for one topic.

    A non-empty query ranks matching chunks by local embedding similarity;
    otherwise the first chunks for the topic are returned. Missing indexes and
    all errors yield an empty list.

    Args:
        topic: Configured topic name used as the metadata filter.
        query: Optional free text to rank chunks by similarity.
        k: Maximum number of chunks to return.

    Returns:
        A list of chunk texts, longest at most ``k``.
    """
    hits: list[str] = []
    try:
        limit = max(0, int(k))
        collection = _get_collection(collection_name(course_code))
        if collection is not None and limit > 0 and collection.count() > 0:
            where = {"topic": str(topic)} if str(topic or "").strip() else None
            if str(query or "").strip():
                result = collection.query(
                    query_texts=[str(query)],
                    n_results=min(limit, int(collection.count())),
                    where=where,
                )
                documents = (result.get("documents") or [[]])[0] or []
            else:
                result = collection.get(limit=limit, where=where)
                documents = result.get("documents") or []
            hits = [str(document) for document in documents if document][:limit]
    except Exception as exc:  # noqa: BLE001 - retrieval is best-effort
        logger.exception("Retrieval failed for topic %s: %s", topic, exc)
    logger.info("Retrieval hits | topic=%s | k=%s | count=%d", topic, k, len(hits))
    return hits


def retrieval_info() -> dict:
    """Describe the current index with safe defaults.

    Returns:
        A dictionary with ``chunks`` (int) and ``topics`` (sorted names).
    """
    info: dict[str, Any] = {"chunks": 0, "topics": []}
    try:
        collection = _get_collection()
        if collection is None:
            return info
        info["chunks"] = int(collection.count())
        records = collection.get(include=["metadatas"]).get("metadatas") or []
        info["topics"] = sorted(
            {
                str(metadata.get("topic"))
                for metadata in records
                if isinstance(metadata, dict) and metadata.get("topic")
            }
        )
    except Exception as exc:  # noqa: BLE001 - diagnostics must never crash
        logger.exception("Could not read retrieval info: %s", exc)
    return info


def is_ready() -> bool:
    """Return True when at least one chunk is indexed and readable."""
    try:
        collection = _get_collection()
        return collection is not None and int(collection.count()) > 0
    except Exception as exc:  # noqa: BLE001 - readiness must never crash
        logger.exception("Could not check retrieval readiness: %s", exc)
        return False
