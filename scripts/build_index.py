"""Runbook'lardan FAISS index'ini önceden oluşturur (ilk çalıştırmada beklemeyi önler).

Kullanım:  python -m scripts.build_index
"""

from incident_assistant.rag import get_rag


def main() -> None:
    rag = get_rag()
    print(f"Retriever: {rag.mode} | parça sayısı: {len(rag.retriever.chunks)}")
    for hit in rag.search("connection pool exhausted DB_TIMEOUT"):
        print(f"  {hit.chunk.source} / {hit.chunk.section}  skor={hit.score:.3f}")


if __name__ == "__main__":
    main()
