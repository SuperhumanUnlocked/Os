Perfekt. Dann baue ich dir jetzt ein **Developer State-Paket** für `rag_theater`.
Das kannst du als `SESSION_NOTES.md` ins Projekt legen und beim Chat-Neustart einfach wieder hochziehen.

---

# `SESSION_NOTES.md`

## Project: RAG Theater – State of Play (2025-08-18)

### 📂 Directory structure (relevant parts)

```
D:\ai\rag_theater\
 ├─ app\
 │   ├─ run_pipeline.py     # main entrypoint
 │   ├─ config_utils.py     # dynamic model picking
 │   ├─ roles.py            # pipeline roles (SecurityGuard, Collector, Cleaner…)
 │   ├─ tfidf_simple.py     # Simple TF-IDF ranker
 │   ├─ answerers.py        # LocalAnswerer class
 │   └─ ... (tools, helpers)
 ├─ data\
 │   ├─ raw\                # incoming source docs (demo.txt, demo2.txt, demo3.md)
 │   ├─ stage\              # archivist snapshots
 │   └─ chunks\             # processed chunks + catalog.json
 └─ SESSION_NOTES.md        # portable session state
```

---

### ✅ Current Status

* Pipeline runs end-to-end (`python -m app.run_pipeline …`).
* **Roles** wired: SecurityGuard → Collector → Cleaner → Archivist → Slicer → Indexer → Cartographer → Critic → StageDesigner → Answerer.
* Auto-ingest from `data/raw/`.
* Deduplication working via `tools.dedupe_chunks.py`.
* TF-IDF retrieval + reranking + context building confirmed.
* Answerer successfully calls **local LLM** through `LocalAnswerer`.

---

### ⚙️ Model Setup

* Installed:

  * `qwen2.5:7b-instruct` (fast, currently favored for answering).
  * `llama3.2-vision:11b` (larger, can act as fallback).
* **Dynamic model selection**: `pick_model()` in `config_utils.py` chooses default, can override with `--model`.
* Command examples:

  ```bash
  # default question
  python -m app.run_pipeline

  # custom question
  python -m app.run_pipeline --q "Summarize all demo docs"

  # force model override
  python -m app.run_pipeline --q "Explain indexing" --model qwen2.5:7b-instruct
  ```

---

### 📊 Demo Run Results

* 3 demo files ingested.
* Slicing produces 3 chunks (after dedupe).
* Answerer output confirms retrieval works, though phrasing varies.

---

### 📝 Known Issues / Next TODOs

1. **Double ingestion** per run (raw files reprocessed every time).
   → Option: track processed files to avoid duplication.

2. **Cartographer role** is currently stub.
   → Needs implementation (knowledge graph / cross-linking).

3. **Answerer flexibility**: currently bound to `LocalAnswerer`; may later support multiple roles (planner vs executor).

4. **Performance**: responses slower when context grows.
   → Possible caching layer or selective re-indexing.

5. **Extensibility**: want flexible handling when models update.
   → Already solved via `pick_model()`, but can extend to role-specific defaults.

---

### 🔮 Next Steps

* [ ] Add file-tracking to prevent redundant ingestion.
* [ ] Flesh out `Cartographer`.
* [ ] Improve logging (timings per role).
* [ ] Add test cases (`pytest`) for ingestion + retrieval.
* [ ] Experiment with Qwen vs Llama as **answerer** and measure quality vs speed.

---

👉 Damit kannst du jederzeit einen neuen Chat starten, `SESSION_NOTES.md` reinkopieren, und wir haben **sofort denselben Stand**.

Willst du, dass ich dir zusätzlich eine **ultraknappe One-Liner-Version** (3–4 Zeilen) schreibe, die du beim Chatstart als Intro posten kannst, falls du die ganze Datei nicht mitschleppen willst?
