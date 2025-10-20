from pathlib import Path
from app.tfidf_simple import SimpleTfidfRanker
from app.roles import StageDesigner, Answerer

CATALOG = Path(r"D:\ai\rag_theater\data\chunks\catalog.json")
QUERY = "indexing retrieval confirms chunk catalog"
TOP_K = 5
SCORE_FLOOR = 0.05  # alles darunter ignorieren

def main():
    ranker = SimpleTfidfRanker(CATALOG)
    ranker.build()
    hits = ranker.search(QUERY, top_k=TOP_K)

    # Score-Filter + einzigartige Pfade (falls doppelte Varianten auftauchen)
    cleaned = []
    seen = set()
    for path, snippet, score in hits:
        if score < SCORE_FLOOR:
            continue
        if path in seen:
            continue
        seen.add(path)
        cleaned.append((path, snippet, score))

    print("=== TOP HITS (filtered) ===")
    for i,(path,snippet,score) in enumerate(cleaned, 1):
        print(f"{i}. score={score:.4f} | {path}")
        print(f"   preview: {snippet[:80]}{'…' if len(snippet)>80 else ''}")

    print("\n=== CONTEXT ===")
    ctx = StageDesigner().build_context(cleaned)
    print(ctx)

    print("\n=== ANSWER ===")
    print(Answerer().answer(ctx, QUERY))

if __name__ == "__main__":
    main()
