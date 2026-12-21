import logging
import re
import threading
import chromadb
from chromadb.utils import embedding_functions
from rank_bm25 import BM25Plus

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)

CLINIC_DOCS = [
    "Clinic Name & Location: CarePlus Medical & Dental Clinic, located at Main Boulevard, Gulgasht Colony, Multan. Contact phone: +92-300-1234567.",
    "Operating Hours & Timings: We are open Monday to Saturday from 9:00 AM to 5:00 PM PKT (Asia/Karachi). All appointments are 1-hour slots starting on the hour (09:00, 10:00, 11:00, 12:00, 13:00, 14:00, 15:00, 16:00). We are closed on Sundays.",
    "Services & Pricing: 1) General Consultation (Rs. 2,000) - Complete physical checkup and diagnosis. 2) Dental Checkup & Scaling (Rs. 3,500) - Teeth cleaning, plaque removal, and dental exam. 3) Skin & Dermatology Consultation (Rs. 2,500) - Acne, allergy, and skin treatment. 4) Physiotherapy Session (Rs. 3,000) - Joint pain and rehab therapy.",
    "Booking & Cancellation Policy: Customers must provide their full name, email address, service type, and preferred date and time to book an appointment. Cancellations or rescheduling must be done at least 24 hours in advance. No-shows may be charged a 50% booking fee.",
    "FAQ - Insurance & Payment: We accept cash, bank transfer, SadaPay, JazzCash, and major credit/debit cards. We provide stamped medical invoices for corporate insurance reimbursement.",
    "FAQ - Preparation & Arrival: Please arrive 10 minutes prior to your scheduled slot and bring any previous medical reports or prescriptions.",
]

_rag_lock = threading.Lock()
_rag_resources: dict | None = None

_STOPWORDS = frozenset({
    "a", "an", "and", "are", "as", "at", "be", "by", "can", "could", "did",
    "do", "does", "for", "from", "has", "have", "how", "i", "in", "is", "it",
    "me", "much", "my", "of", "on", "or", "our", "should", "that", "the",
    "this", "to", "was", "we", "were", "what", "when", "where", "who", "will",
    "with", "would", "you", "your",
})

_VALID_MODES = frozenset({"hybrid", "vector", "bm25"})


def _tokenize(text: str) -> list[str]:
    """Lowercase alphanumeric tokenization with comma-stripped numbers and light singularization."""
    if not text:
        return []
    # Normalize formatted currency/numbers so "2,500" and "2500" match identically.
    normalized = re.sub(r"(?<=\d),(?=\d)", "", text.lower())
    raw_tokens = re.findall(r"[a-z0-9]+", normalized)

    stemmed = []
    for token in raw_tokens:
        if len(token) > 3 and token.endswith("s") and not token.endswith(("ss", "us", "is")):
            token = token[:-1]
        stemmed.append(token)

    filtered = [t for t in stemmed if t not in _STOPWORDS]
    return filtered if filtered else stemmed


def _load_corpus_and_build_bm25(target_collection) -> tuple[list[str], list[str], dict[str, str], BM25Plus | None]:
    """Loads corpus from ChromaDB (with CLINIC_DOCS fallback) and builds an in-memory BM25Plus index."""
    doc_ids: list[str] = []
    documents: list[str] = []

    try:
        stored = target_collection.get(include=["documents"])
        stored_ids = stored.get("ids") or []
        stored_docs = stored.get("documents") or []
        for doc_id, doc_text in zip(stored_ids, stored_docs):
            if doc_text is not None:
                doc_ids.append(str(doc_id))
                documents.append(str(doc_text))
    except Exception as exc:
        logger.warning("Failed to read corpus from ChromaDB for BM25 index: %s", exc)

    if not documents:
        doc_ids = [f"doc_{i}" for i in range(len(CLINIC_DOCS))]
        documents = list(CLINIC_DOCS)

    doc_by_id = dict(zip(doc_ids, documents))

    if not documents:
        return [], [], {}, None

    tokenized_corpus = [_tokenize(doc) for doc in documents]
    if not any(tokenized_corpus):
        return doc_ids, documents, doc_by_id, None

    # BM25Plus uses log((N + 1) / df), preventing zero/negative IDF on small corpora.
    index = BM25Plus(tokenized_corpus)
    return doc_ids, documents, doc_by_id, index


def get_rag_resources() -> dict:
    """Thread-safe singleton loader for ChromaDB, SentenceTransformer embeddings, and BM25 index."""
    global _rag_resources
    if _rag_resources is None:
        with _rag_lock:
            if _rag_resources is None:
                client = chromadb.PersistentClient(path="./chroma_db")
                emb_fn = embedding_functions.SentenceTransformerEmbeddingFunction(
                    model_name="all-MiniLM-L6-v2"
                )
                col = client.get_or_create_collection(
                    name="clinic_knowledge_base",
                    embedding_function=emb_fn,
                )
                if col.count() == 0:
                    col.add(
                        documents=CLINIC_DOCS,
                        ids=[f"doc_{i}" for i in range(len(CLINIC_DOCS))],
                    )

                doc_ids, documents, doc_by_id, bm25 = _load_corpus_and_build_bm25(col)
                _rag_resources = {
                    "chroma_client": client,
                    "embedding_fn": emb_fn,
                    "collection": col,
                    "doc_ids": doc_ids,
                    "documents": documents,
                    "doc_by_id": doc_by_id,
                    "bm25_index": bm25,
                }
                # Lightweight one-time warmup so the first user query avoids cold model overhead.
                try:
                    emb_fn(["clinic"])
                except Exception as exc:
                    logger.warning("Embedding warmup skipped: %s", exc)
                logger.info(
                    "RAG singleton resources initialized (docs=%d, bm25_ready=%s)",
                    len(documents),
                    bm25 is not None,
                )
    return _rag_resources


_resources = get_rag_resources()
chroma_client = _resources["chroma_client"]
embedding_fn = _resources["embedding_fn"]
collection = _resources["collection"]
DOC_IDS = _resources["doc_ids"]
DOCUMENTS = _resources["documents"]
DOC_BY_ID = _resources["doc_by_id"]
bm25_index = _resources["bm25_index"]


def _vector_search(query: str, top_k: int) -> list[dict]:
    """Runs dense semantic search in ChromaDB and returns 1-based ranked results."""
    doc_count = collection.count()
    n_results = min(top_k, doc_count)
    if n_results <= 0:
        return []

    raw = collection.query(
        query_texts=[query],
        n_results=n_results,
        include=["documents", "distances"],
    )
    ids = (raw.get("ids") or [[]])[0]
    docs = (raw.get("documents") or [[]])[0]
    distances = (raw.get("distances") or [[]])[0]

    ranked: list[dict] = []
    for idx, (doc_id, doc_text, dist) in enumerate(zip(ids, docs, distances), start=1):
        dist_val = float(dist)
        ranked.append({
            "doc_id": str(doc_id),
            "text": str(doc_text),
            "score": round(1.0 / (1.0 + dist_val), 6),
            "distance": round(dist_val, 6),
            "rank": idx,
        })
    return ranked


def _bm25_search(query: str, top_k: int) -> list[dict]:
    """Runs sparse BM25Plus keyword search and returns only positively matched ranked results."""
    if bm25_index is None or not query.strip() or top_k <= 0:
        return []

    query_tokens = _tokenize(query)
    if not query_tokens:
        return []

    raw_scores = bm25_index.get_scores(query_tokens)
    # BM25Plus adds a constant delta*idf baseline even when tf == 0; subtract it
    # so documents with zero matching query tokens are excluded from ranking.
    baseline = sum(
        bm25_index.idf.get(token, 0.0) * bm25_index.delta
        for token in query_tokens
    )

    matches: list[tuple[str, float]] = []
    for doc_id, raw_score in zip(DOC_IDS, raw_scores):
        net_score = float(raw_score) - baseline
        if net_score > 1e-9:
            matches.append((doc_id, net_score))

    matches.sort(key=lambda item: (-item[1], item[0]))

    ranked: list[dict] = []
    for idx, (doc_id, net_score) in enumerate(matches[:top_k], start=1):
        ranked.append({
            "doc_id": doc_id,
            "text": DOC_BY_ID[doc_id],
            "score": round(net_score, 6),
            "rank": idx,
        })
    return ranked


def reciprocal_rank_fusion(
    vector_results: list[dict],
    bm25_results: list[dict],
    top_k: int = 3,
    rrf_k: int = 60,
) -> list[dict]:
    """Combines dense and sparse ranked lists using Reciprocal Rank Fusion: sum(1 / (k + rank))."""
    rrf_scores: dict[str, float] = {}
    texts: dict[str, str] = {}
    vector_ranks: dict[str, int] = {}
    bm25_ranks: dict[str, int] = {}

    for item in vector_results:
        doc_id = item["doc_id"]
        rank = item["rank"]
        texts[doc_id] = item["text"]
        vector_ranks[doc_id] = rank
        rrf_scores[doc_id] = rrf_scores.get(doc_id, 0.0) + (1.0 / (rrf_k + rank))

    for item in bm25_results:
        doc_id = item["doc_id"]
        rank = item["rank"]
        texts[doc_id] = item["text"]
        bm25_ranks[doc_id] = rank
        rrf_scores[doc_id] = rrf_scores.get(doc_id, 0.0) + (1.0 / (rrf_k + rank))

    sorted_ids = sorted(
        rrf_scores.keys(),
        key=lambda doc_id: (
            -rrf_scores[doc_id],
            vector_ranks.get(doc_id, 9999),
            bm25_ranks.get(doc_id, 9999),
            doc_id,
        ),
    )

    fused: list[dict] = []
    for doc_id in sorted_ids[:top_k]:
        score = round(rrf_scores[doc_id], 6)
        fused.append({
            "doc_id": doc_id,
            "text": texts[doc_id],
            "retrieval_mode": "hybrid",
            "rrf_score": score,
            "score": score,
            "vector_rank": vector_ranks.get(doc_id),
            "bm25_rank": bm25_ranks.get(doc_id),
        })
    return fused


def search_clinic_knowledge_base(
    query: str,
    mode: str = "hybrid",
    top_k: int = 3,
    rrf_k: int = 60,
) -> dict:
    """Queries the clinic knowledge base using hybrid (Vector + BM25 + RRF), vector, or bm25 retrieval."""
    normalized_mode = (mode or "hybrid").strip().lower()
    if normalized_mode not in _VALID_MODES:
        raise ValueError(
            f"Unsupported retrieval mode: {mode}. Choose from 'hybrid', 'vector', or 'bm25'."
        )

    try:
        query_text = str(query or "")
        if not query_text.strip() or top_k <= 0:
            return {
                "text": "",
                "chunks": [],
                "status": "Success",
                "retrieval_mode": normalized_mode,
                "rrf_k": rrf_k if normalized_mode == "hybrid" else None,
                "results": [],
            }

        if normalized_mode == "vector":
            raw_results = _vector_search(query_text, top_k)
            results = [
                {
                    "doc_id": item["doc_id"],
                    "text": item["text"],
                    "retrieval_mode": "vector",
                    "rrf_score": None,
                    "score": item["score"],
                    "vector_rank": item["rank"],
                    "bm25_rank": None,
                }
                for item in raw_results
            ]
        elif normalized_mode == "bm25":
            raw_results = _bm25_search(query_text, top_k)
            results = [
                {
                    "doc_id": item["doc_id"],
                    "text": item["text"],
                    "retrieval_mode": "bm25",
                    "rrf_score": None,
                    "score": item["score"],
                    "vector_rank": None,
                    "bm25_rank": item["rank"],
                }
                for item in raw_results
            ]
        else:
            candidate_k = min(max(top_k * 2, 6), len(DOCUMENTS)) if DOCUMENTS else top_k
            vector_results = _vector_search(query_text, candidate_k)
            bm25_results = _bm25_search(query_text, candidate_k)
            results = reciprocal_rank_fusion(
                vector_results,
                bm25_results,
                top_k=top_k,
                rrf_k=rrf_k,
            )

        retrieved_chunks = [item["text"] for item in results]
        logger.info(
            "RAG mode='%s' query='%s' returned %d chunks",
            normalized_mode,
            query_text,
            len(retrieved_chunks),
        )
        return {
            "text": "\n\n".join(retrieved_chunks),
            "chunks": retrieved_chunks,
            "status": "Success",
            "retrieval_mode": normalized_mode,
            "rrf_k": rrf_k if normalized_mode == "hybrid" else None,
            "results": results,
        }
    except Exception as e:
        logger.error(
            "RAG query failed (mode='%s', query='%s'): %s",
            normalized_mode,
            query,
            e,
            exc_info=True,
        )
        return {
            "text": "The clinic knowledge base is temporarily unavailable. Please try again shortly.",
            "chunks": [],
            "status": "Failed",
            "retrieval_mode": normalized_mode,
            "rrf_k": rrf_k if normalized_mode == "hybrid" else None,
            "results": [],
        }
