"""Standalone retrieval benchmark for CarePlus Clinic RAG (vector vs bm25 vs hybrid).

Usage:
    python eval_rag.py
    python eval_rag.py --top-k 3 --rrf-k 60 --output RAG_BENCHMARK.md
    python eval_rag.py --no-save
"""

import argparse
import logging
import time
from datetime import datetime, timezone
from pathlib import Path

from rag_engine import search_clinic_knowledge_base

# Keep benchmark stdout clean Markdown by suppressing per-query INFO logs.
logging.getLogger("rag_engine").setLevel(logging.WARNING)

MODES = ("vector", "bm25", "hybrid")

TEST_CASES: list[dict] = [
    # Exact Pricing & Service (5)
    {
        "query": "How much is Dental Checkup?",
        "category": "Exact Pricing & Service",
        "expected_topic": "Services & Pricing",
        "expected_keywords": ["Dental Checkup", "Rs. 3,500"],
    },
    {
        "query": "Rs. 2,500",
        "category": "Exact Pricing & Service",
        "expected_topic": "Services & Pricing",
        "expected_keywords": ["Rs. 2,500", "Dermatology"],
    },
    {
        "query": "What is the fee for Physiotherapy?",
        "category": "Exact Pricing & Service",
        "expected_topic": "Services & Pricing",
        "expected_keywords": ["Physiotherapy", "Rs. 3,000"],
    },
    {
        "query": "Do you accept SadaPay or JazzCash?",
        "category": "Exact Pricing & Service",
        "expected_topic": "Insurance & Payment",
        "expected_keywords": ["SadaPay", "JazzCash"],
    },
    {
        "query": "What is your contact phone number in Multan?",
        "category": "Exact Pricing & Service",
        "expected_topic": "Clinic Name & Location",
        "expected_keywords": ["+92-300-1234567", "Multan"],
    },
    # Semantic / Symptom (5)
    {
        "query": "I have a skin rash, who should I see?",
        "category": "Semantic / Symptom",
        "expected_topic": "Services & Pricing",
        "expected_keywords": ["Skin & Dermatology", "allergy"],
    },
    {
        "query": "My teeth have plaque and need a deep clean",
        "category": "Semantic / Symptom",
        "expected_topic": "Services & Pricing",
        "expected_keywords": ["Teeth cleaning", "plaque"],
    },
    {
        "query": "My knee hurts badly after running, do you offer rehab?",
        "category": "Semantic / Symptom",
        "expected_topic": "Services & Pricing",
        "expected_keywords": ["Physiotherapy", "Joint pain"],
    },
    {
        "query": "Can I get a receipt to claim money back from my company health plan?",
        "category": "Semantic / Symptom",
        "expected_topic": "Insurance & Payment",
        "expected_keywords": ["stamped medical invoices", "corporate insurance reimbursement"],
    },
    {
        "query": "What should I pack or bring with me before my visit?",
        "category": "Semantic / Symptom",
        "expected_topic": "Preparation & Arrival",
        "expected_keywords": ["previous medical reports", "prescriptions"],
    },
    # Policy & Timing (5)
    {
        "query": "What is the cancellation policy?",
        "category": "Policy & Timing",
        "expected_topic": "Booking & Cancellation Policy",
        "expected_keywords": ["24 hours", "50% booking fee"],
    },
    {
        "query": "Clinic timings on Saturday",
        "category": "Policy & Timing",
        "expected_topic": "Operating Hours & Timings",
        "expected_keywords": ["Monday to Saturday", "9:00 AM to 5:00 PM"],
    },
    {
        "query": "Are you open on Sundays?",
        "category": "Policy & Timing",
        "expected_topic": "Operating Hours & Timings",
        "expected_keywords": ["closed on Sundays"],
    },
    {
        "query": "What happens if I miss my appointment without telling anyone?",
        "category": "Policy & Timing",
        "expected_topic": "Booking & Cancellation Policy",
        "expected_keywords": ["No-shows", "50% booking fee"],
    },
    {
        "query": "How early should I reach the clinic before my appointment?",
        "category": "Policy & Timing",
        "expected_topic": "Preparation & Arrival",
        "expected_keywords": ["10 minutes prior"],
    },
]


def _chunk_matches(chunk: str, expected_keywords: list[str]) -> bool:
    lower_chunk = chunk.lower()
    return all(kw.lower() in lower_chunk for kw in expected_keywords)


def _find_match_rank(chunks: list[str], expected_keywords: list[str]) -> int | None:
    for rank, chunk in enumerate(chunks, start=1):
        if _chunk_matches(chunk, expected_keywords):
            return rank
    return None


def run_benchmark(top_k: int = 3, rrf_k: int = 60) -> tuple[dict[str, dict], list[dict]]:
    """Evaluates vector, bm25, and hybrid modes across TEST_CASES."""
    # Warm up embedding model and ChromaDB HNSW index before timing.
    search_clinic_knowledge_base("warmup query", mode="hybrid", top_k=top_k, rrf_k=rrf_k)

    summary: dict[str, dict] = {}
    per_query: list[dict] = [
        {
            "index": idx,
            "query": case["query"],
            "category": case["category"],
            "expected_topic": case["expected_topic"],
            "ranks": {},
            "latencies_ms": {},
        }
        for idx, case in enumerate(TEST_CASES, start=1)
    ]

    for mode in MODES:
        hits_at_1 = 0
        hits_at_k = 0
        reciprocal_ranks: list[float] = []
        latencies_ms: list[float] = []
        category_stats: dict[str, dict] = {}

        for row, case in zip(per_query, TEST_CASES):
            start = time.perf_counter()
            result = search_clinic_knowledge_base(
                case["query"],
                mode=mode,
                top_k=top_k,
                rrf_k=rrf_k,
            )
            elapsed_ms = (time.perf_counter() - start) * 1000.0
            latencies_ms.append(elapsed_ms)

            chunks = result.get("chunks", [])
            rank = _find_match_rank(chunks, case["expected_keywords"])

            row["ranks"][mode] = rank
            row["latencies_ms"][mode] = elapsed_ms

            cat = case["category"]
            if cat not in category_stats:
                category_stats[cat] = {"total": 0, "hits_at_k": 0, "rr_sum": 0.0}
            category_stats[cat]["total"] += 1

            if rank is not None and rank <= top_k:
                hits_at_k += 1
                category_stats[cat]["hits_at_k"] += 1
                rr = 1.0 / rank
                reciprocal_ranks.append(rr)
                category_stats[cat]["rr_sum"] += rr
                if rank == 1:
                    hits_at_1 += 1
            else:
                reciprocal_ranks.append(0.0)

        total = len(TEST_CASES)
        summary[mode] = {
            "hit_rate_1": (hits_at_1 / total) * 100.0,
            "hit_rate_k": (hits_at_k / total) * 100.0,
            "mrr": sum(reciprocal_ranks) / total,
            "avg_latency_ms": sum(latencies_ms) / total,
            "hits_at_1": hits_at_1,
            "hits_at_k": hits_at_k,
            "total": total,
            "categories": category_stats,
        }

    return summary, per_query


def _format_rank(rank: int | None) -> str:
    return f"#{rank}" if rank is not None else "Miss"


def format_markdown_report(
    summary: dict[str, dict],
    per_query: list[dict],
    top_k: int,
    rrf_k: int,
) -> str:
    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    lines = [
        "# CarePlus Clinic — RAG Retrieval Benchmark",
        "",
        f"- **Generated:** {timestamp}",
        f"- **Queries Evaluated:** {len(per_query)}",
        f"- **Top-K:** {top_k} | **RRF k:** {rrf_k}",
        "",
        "## Overall Comparison",
        "",
        f"| Mode | Hit Rate @ 1 (%) | Hit Rate @ {top_k} (%) | MRR | Avg Latency (ms) |",
        "| :--- | :---: | :---: | :---: | :---: |",
    ]

    display_names = {
        "vector": "Vector (ChromaDB)",
        "bm25": "BM25 (Keyword)",
        "hybrid": "**Hybrid (Vector + BM25 + RRF)**",
    }

    for mode in MODES:
        m = summary[mode]
        lines.append(
            f"| {display_names[mode]} | {m['hit_rate_1']:.1f}% ({m['hits_at_1']}/{m['total']}) | "
            f"{m['hit_rate_k']:.1f}% ({m['hits_at_k']}/{m['total']}) | "
            f"{m['mrr']:.4f} | {m['avg_latency_ms']:.2f} |"
        )

    lines.extend([
        "",
        "## Category Breakdown",
        "",
        f"| Category | Vector Hit@{top_k} / MRR | BM25 Hit@{top_k} / MRR | Hybrid Hit@{top_k} / MRR |",
        "| :--- | :---: | :---: | :---: |",
    ])

    categories = list(dict.fromkeys(case["category"] for case in TEST_CASES))
    for cat in categories:
        cells = []
        for mode in MODES:
            c = summary[mode]["categories"][cat]
            hit_pct = (c["hits_at_k"] / c["total"]) * 100.0
            mrr = c["rr_sum"] / c["total"]
            cells.append(f"{hit_pct:.0f}% / {mrr:.2f}")
        lines.append(f"| {cat} | {cells[0]} | {cells[1]} | {cells[2]} |")

    lines.extend([
        "",
        "## Per-Query Rank Details",
        "",
        "| # | Category | Query | Expected Topic | Vector | BM25 | Hybrid |",
        "| :---: | :--- | :--- | :--- | :---: | :---: | :---: |",
    ])

    for row in per_query:
        lines.append(
            f"| {row['index']} | {row['category']} | {row['query']} | {row['expected_topic']} | "
            f"{_format_rank(row['ranks']['vector'])} | "
            f"{_format_rank(row['ranks']['bm25'])} | "
            f"{_format_rank(row['ranks']['hybrid'])} |"
        )

    lines.append("")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Benchmark ChromaDB Vector, BM25, and Hybrid RRF retrieval on CarePlus Clinic queries."
    )
    parser.add_argument("--top-k", type=int, default=3, help="Number of chunks to retrieve (default: 3).")
    parser.add_argument("--rrf-k", type=int, default=60, help="RRF smoothing constant k (default: 60).")
    parser.add_argument(
        "--output",
        type=str,
        default="RAG_BENCHMARK.md",
        help="Path to write the Markdown benchmark report (default: RAG_BENCHMARK.md).",
    )
    parser.add_argument("--no-save", action="store_true", help="Print report only without saving to disk.")
    args = parser.parse_args()

    summary, per_query = run_benchmark(top_k=args.top_k, rrf_k=args.rrf_k)
    report = format_markdown_report(summary, per_query, top_k=args.top_k, rrf_k=args.rrf_k)

    print(report)

    if not args.no_save:
        out_path = Path(args.output)
        out_path.write_text(report, encoding="utf-8")
        print(f"Saved benchmark report to {out_path.resolve()}")


if __name__ == "__main__":
    main()
