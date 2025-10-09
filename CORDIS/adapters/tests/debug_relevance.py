"""
Debug helper for relevance gate
"""
import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from relevance import is_relevant, tokenize

def debug_case(name, query, summary, title=""):
    """Debug a specific test case"""
    print(f"\n{'='*60}")
    print(f"DEBUG: {name}")
    print(f"{'='*60}")
    
    print(f"\nQuery: '{query}'")
    query_tokens = tokenize(query)
    print(f"Query tokens: {query_tokens}")
    
    print(f"\nSummary: '{summary}'")
    summary_tokens = tokenize(summary)
    print(f"Summary tokens: {summary_tokens}")
    
    print(f"\nTitle: '{title}'")
    title_tokens = tokenize(title)
    print(f"Title tokens: {title_tokens}")
    
    print(f"\nIntersection: {query_tokens & summary_tokens}")
    print(f"Union: {query_tokens | summary_tokens}")
    
    result = is_relevant(query, summary, title)
    print(f"\nResult: {result}")

if __name__ == "__main__":
    # Debug the failing German test
    debug_case(
        "German Umlauts",
        query="Was ist Gematrie?",
        summary="Gematrie ist ein System der Zahlenmystik, das jedem Buchstaben einen Wert zuordnet.",
        title="Gematrie Einführung"
    )
    
    # Debug the failing English test
    debug_case(
        "English High Jaccard",
        query="What is Kabbalah mysticism?",
        summary="Kabbalah is a mystical Jewish tradition that explores divine nature and cosmic secrets.",
        title="Kabbalah Overview"
    )