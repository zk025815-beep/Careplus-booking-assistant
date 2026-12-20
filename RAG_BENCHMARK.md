# CarePlus Clinic — RAG Retrieval Benchmark

- **Generated:** 2026-12-20 17:00 UTC
- **Queries Evaluated:** 15
- **Top-K:** 3 | **RRF k:** 60

## Overall Comparison

| Mode | Hit Rate @ 1 (%) | Hit Rate @ 3 (%) | MRR | Avg Latency (ms) |
| :--- | :---: | :---: | :---: | :---: |
| Vector (ChromaDB) | 80.0% (12/15) | 100.0% (15/15) | 0.9000 | 26.15 |
| BM25 (Keyword) | 80.0% (12/15) | 86.7% (13/15) | 0.8333 | 0.26 |
| **Hybrid (Vector + BM25 + RRF)** | 93.3% (14/15) | 93.3% (14/15) | 0.9333 | 32.37 |

## Category Breakdown

| Category | Vector Hit@3 / MRR | BM25 Hit@3 / MRR | Hybrid Hit@3 / MRR |
| :--- | :---: | :---: | :---: |
| Exact Pricing & Service | 100% / 1.00 | 100% / 0.90 | 100% / 1.00 |
| Semantic / Symptom | 100% / 0.90 | 80% / 0.80 | 100% / 1.00 |
| Policy & Timing | 100% / 0.80 | 80% / 0.80 | 80% / 0.80 |

## Per-Query Rank Details

| # | Category | Query | Expected Topic | Vector | BM25 | Hybrid |
| :---: | :--- | :--- | :--- | :---: | :---: | :---: |
| 1 | Exact Pricing & Service | How much is Dental Checkup? | Services & Pricing | #1 | #1 | #1 |
| 2 | Exact Pricing & Service | Rs. 2,500 | Services & Pricing | #1 | #1 | #1 |
| 3 | Exact Pricing & Service | What is the fee for Physiotherapy? | Services & Pricing | #1 | #2 | #1 |
| 4 | Exact Pricing & Service | Do you accept SadaPay or JazzCash? | Insurance & Payment | #1 | #1 | #1 |
| 5 | Exact Pricing & Service | What is your contact phone number in Multan? | Clinic Name & Location | #1 | #1 | #1 |
| 6 | Semantic / Symptom | I have a skin rash, who should I see? | Services & Pricing | #1 | #1 | #1 |
| 7 | Semantic / Symptom | My teeth have plaque and need a deep clean | Services & Pricing | #2 | #1 | #1 |
| 8 | Semantic / Symptom | My knee hurts badly after running, do you offer rehab? | Services & Pricing | #1 | #1 | #1 |
| 9 | Semantic / Symptom | Can I get a receipt to claim money back from my company health plan? | Insurance & Payment | #1 | Miss | #1 |
| 10 | Semantic / Symptom | What should I pack or bring with me before my visit? | Preparation & Arrival | #1 | #1 | #1 |
| 11 | Policy & Timing | What is the cancellation policy? | Booking & Cancellation Policy | #1 | #1 | #1 |
| 12 | Policy & Timing | Clinic timings on Saturday | Operating Hours & Timings | #2 | #1 | #1 |
| 13 | Policy & Timing | Are you open on Sundays? | Operating Hours & Timings | #1 | #1 | #1 |
| 14 | Policy & Timing | What happens if I miss my appointment without telling anyone? | Booking & Cancellation Policy | #2 | #1 | #1 |
| 15 | Policy & Timing | How early should I reach the clinic before my appointment? | Preparation & Arrival | #1 | Miss | Miss |
