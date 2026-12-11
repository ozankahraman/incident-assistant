"""Runbook RAG altyapısı.

Eğitimin 3. haftasındaki pipeline'ın runbook'lara uyarlanmış hali:
  Markdown runbook -> başlık bazlı chunking -> Qwen3 Embedding -> FAISS
  Soru -> embedding -> FAISS top-k -> Qwen3 Reranker -> kaynaklı sonuç

Fark: Cevabı burada LLM üretmez. Retriever kaynak (dosya + bölüm) bilgisiyle birlikte
ilgili parçaları döner, kararı Runbook Agent verir. Benzerlik skoru eşiğin altındaysa
"bilgi yok" döner; böylece ajan runbook'ta olmayan bir prosedür uydurmaz.

Embedding modeli indirilemezse (ör. internet yoksa) basit anahtar kelime aramasına düşülür.
"""

from __future__ import annotations

import json
import logging
import re
from dataclasses import asdict, dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from .config import Settings, get_settings

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class Chunk:
    source: str  # dosya adı
    title: str  # runbook başlığı
    section: str  # bölüm başlığı
    text: str

    @property
    def embedding_text(self) -> str:
        return f"{self.title} - {self.section}\n{self.text}"


@dataclass(frozen=True)
class Hit:
    chunk: Chunk
    score: float
    rerank_score: float | None = None

    def as_dict(self) -> dict[str, Any]:
        data = {"source": self.chunk.source, "title": self.chunk.title, "section": self.chunk.section,
                "text": self.chunk.text, "score": round(self.score, 3)}
        if self.rerank_score is not None:
            data["rerank_score"] = round(self.rerank_score, 3)
        return data


# ---------- chunking ----------
def chunk_markdown(path: Path) -> list[Chunk]:
    """Markdown dosyasını '## ' başlıklarına göre bölümlere ayırır."""
    title = path.stem
    chunks: list[Chunk] = []
    section, buffer = "Genel", []

    def flush() -> None:
        body = "\n".join(buffer).strip()
        if body:
            chunks.append(Chunk(path.name, title, section, body))

    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("# "):
            title = line[2:].strip()
        elif line.startswith("## "):
            flush()
            section, buffer = line[3:].strip(), []
        else:
            buffer.append(line)
    flush()
    return chunks


def load_chunks(runbooks_dir: Path) -> list[Chunk]:
    files = sorted(runbooks_dir.glob("*.md"))
    if not files:
        raise FileNotFoundError(f"{runbooks_dir} altında runbook bulunamadı.")
    return [chunk for f in files for chunk in chunk_markdown(f)]


# ---------- retriever'lar ----------
_WORD = re.compile(r"[\wçğıöşü]+", re.IGNORECASE)


def _tokens(text: str) -> set[str]:
    return {w.lower() for w in _WORD.findall(text) if len(w) > 2}


class KeywordRetriever:
    """Yedek retriever: embedding modeli yüklenemezse kullanılır."""

    name = "keyword"

    def __init__(self, chunks: list[Chunk]) -> None:
        self.chunks = chunks
        self._tokens = [_tokens(c.embedding_text) for c in chunks]

    def search(self, query: str, k: int) -> list[Hit]:
        q = _tokens(query)
        if not q:
            return []
        scored = [Hit(c, len(q & t) / len(q)) for c, t in zip(self.chunks, self._tokens)]
        return sorted(scored, key=lambda h: h.score, reverse=True)[:k]


class VectorRetriever:
    name = "faiss"

    def __init__(self, settings: Settings, chunks: list[Chunk]) -> None:
        import faiss
        from sentence_transformers import SentenceTransformer

        self.settings = settings
        self.model = SentenceTransformer(settings.embedding_model)
        index_path = settings.vector_db_dir / "index.faiss"
        chunks_path = settings.vector_db_dir / "chunks.json"

        if index_path.exists() and chunks_path.exists():
            stored = [Chunk(**c) for c in json.loads(chunks_path.read_text(encoding="utf-8"))]
            if stored == chunks:
                self.index = faiss.read_index(str(index_path))
                self.chunks = stored
                return
            logger.info("Runbook'lar değişmiş, FAISS index yeniden oluşturuluyor.")
        self.chunks = chunks
        self.index = self._build(index_path, chunks_path)

    def _build(self, index_path: Path, chunks_path: Path):
        import faiss

        vectors = self.model.encode([c.embedding_text for c in self.chunks], normalize_embeddings=True)
        index = faiss.IndexFlatIP(vectors.shape[1])
        index.add(vectors.astype("float32"))
        index_path.parent.mkdir(parents=True, exist_ok=True)
        faiss.write_index(index, str(index_path))
        chunks_path.write_text(json.dumps([asdict(c) for c in self.chunks], ensure_ascii=False, indent=2),
                               encoding="utf-8")
        return index

    def _encode_query(self, query: str):
        try:  # Qwen3-Embedding sorgular için özel bir talimat (prompt) kullanır
            return self.model.encode([query], prompt_name="query", normalize_embeddings=True)
        except (KeyError, ValueError):
            return self.model.encode([query], normalize_embeddings=True)

    def search(self, query: str, k: int) -> list[Hit]:
        vector = self._encode_query(query).astype("float32")
        scores, indices = self.index.search(vector, min(k, len(self.chunks)))
        return [Hit(self.chunks[i], float(s)) for s, i in zip(scores[0], indices[0]) if i >= 0]


class RunbookRAG:
    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        chunks = load_chunks(self.settings.runbooks_dir)
        self.min_score = self.settings.rag_min_score
        try:
            if self.settings.rag_backend == "keyword":
                raise RuntimeError("RAG_BACKEND=keyword seçildi")
            self.retriever: VectorRetriever | KeywordRetriever = VectorRetriever(self.settings, chunks)
        except Exception as exc:  # model indirilemedi, kütüphane yok vb.
            logger.warning("Embedding modeli yüklenemedi (%s). Anahtar kelime aramasına geçiliyor.", exc)
            self.retriever = KeywordRetriever(chunks)
            self.min_score = 0.15
        self.reranker = self._load_reranker()

    def _load_reranker(self):
        if not self.settings.reranker_enabled or isinstance(self.retriever, KeywordRetriever):
            return None
        try:
            from sentence_transformers import CrossEncoder

            return CrossEncoder(self.settings.reranker_model)
        except Exception as exc:
            logger.warning("Reranker yüklenemedi (%s). Yalnızca vektör skoru kullanılacak.", exc)
            return None

    @property
    def mode(self) -> str:
        return self.retriever.name + ("+reranker" if self.reranker else "")

    def search(self, query: str, top_k: int | None = None) -> list[Hit]:
        top_k = top_k or self.settings.rag_top_k
        candidates = [h for h in self.retriever.search(query, top_k * 2) if h.score >= self.min_score]
        if not candidates:
            return []
        if self.reranker is not None:
            scores = self.reranker.predict([(query, h.chunk.embedding_text) for h in candidates])
            candidates = [Hit(h.chunk, h.score, float(s)) for h, s in zip(candidates, scores)]
            candidates.sort(key=lambda h: h.rerank_score or 0.0, reverse=True)
        return candidates[:top_k]


@lru_cache(maxsize=1)
def get_rag() -> RunbookRAG:
    """Lazy initialization: modeller ilk ihtiyaç anında bir kez yüklenir."""
    return RunbookRAG()
