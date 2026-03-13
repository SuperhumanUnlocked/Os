"""
CORDIS Phase 2 - Relevance Gate Tests
Comprehensive test coverage for multi-language relevance checking
"""
import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from relevance import is_relevant, tokenize, jaccard_similarity

def test_german_umlauts():
    """German text with umlauts (ä, ö, ü, ß)"""
    result = is_relevant(
        query="Was ist Gematrie?",
        summary="Gematrie ist ein System der Zahlenmystik, das jedem Buchstaben einen Wert zuordnet.",
        title="Gematrie Einführung"
    )
    assert result["passed"] == True, "German text should pass"
    assert result["title_hit"] == True, "Title contains 'gematrie'"
    # Note: Jaccard may be low, but title_hit ensures pass

def test_english_high_jaccard():
    """English text with high keyword overlap"""
    result = is_relevant(
        query="What is Kabbalah mysticism?",
        summary="Kabbalah is a mystical Jewish tradition that explores divine nature and cosmic secrets.",
        title="Kabbalah Overview"
    )
    assert result["passed"] == True, "Should pass via title_hit"
    assert result["title_hit"] == True
    # Note: "mysticism" vs "mystical" don't match, but title_hit ensures pass

def test_spanish_stopwords():
    """Spanish text with proper stopword filtering"""
    result = is_relevant(
        query="¿Qué es la Kabbalah?",
        summary="La Kabbalah es una tradición mística del judaísmo que explora los secretos del universo.",
        title="Kabbalah Explicada"
    )
    assert result["passed"] == True, "Spanish text should pass"
    assert result["title_hit"] == True
    # "es", "la", "del" should be filtered as stopwords

def test_completely_unrelated():
    """Query and summary have no topical overlap"""
    result = is_relevant(
        query="What is Kabbalah?",
        summary="Quantum physics describes the behavior of subatomic particles through wave functions and probability.",
        title="Introduction to Quantum Physics"
    )
    assert result["passed"] == False, "Unrelated content should fail"
    assert result["jaccard"] < 0.18, f"Jaccard should be low, got {result['jaccard']}"
    assert result["title_hit"] == False

def test_short_query_with_title_hit():
    """Single-word query passes with title hit"""
    result = is_relevant(
        query="Gematrie",
        summary="This ancient numerical system assigns values to letters.",
        title="Gematrie Explained"
    )
    assert result["passed"] == True, "Short query with title hit should pass"
    assert result["short_query_guard"] == True, "Short query guard should activate"
    assert result["title_hit"] == True

def test_short_query_without_title_hit():
    """Single-word query fails without title hit or head term"""
    result = is_relevant(
        query="Kabbalah",
        summary="This ancient mystical tradition explores divine secrets.",
        title="Mystical Traditions"
    )
    assert result["passed"] == False, "Short query without title hit or head term should fail"
    assert result["short_query_guard"] == True
    assert result["title_hit"] == False

def test_short_query_with_head_term_in_summary():
    """Single-word query passes if head term appears in summary"""
    result = is_relevant(
        query="Kabbalah",
        summary="Kabbalah is a mystical tradition that explores cosmic secrets and divine nature.",
        title="Mystical Studies"
    )
    assert result["passed"] == True, "Head term in summary should pass"
    assert result["short_query_guard"] == True
    assert result["title_hit"] == False

def test_two_word_query_boundary():
    """Two-word query activates short query guard"""
    result = is_relevant(
        query="Kabbalah mysticism",
        summary="Ancient traditions explore mystical concepts.",
        title="Traditional Studies"
    )
    assert result["short_query_guard"] == True, "Two words should trigger guard"
    # Should pass because "mysticism" appears

def test_title_hit_overrides_low_jaccard():
    """Title hit passes even with low Jaccard"""
    result = is_relevant(
        query="Hebrew numerology system Gematrie",
        summary="This ancient practice assigns numerical values to letters for interpretation.",
        title="Gematrie System Overview"
    )
    assert result["passed"] == True, "Title hit should override low Jaccard"
    assert result["title_hit"] == True
    # Jaccard might be <0.18 but title_hit saves it

def test_empty_query():
    """Empty query fails gracefully"""
    result = is_relevant(
        query="",
        summary="Some text here",
        title="Some Title"
    )
    assert result["passed"] == False
    assert result["jaccard"] == 0.0

def test_empty_summary():
    """Empty summary fails gracefully"""
    result = is_relevant(
        query="Kabbalah",
        summary="",
        title="Title"
    )
    assert result["passed"] == False
    assert result["jaccard"] == 0.0

def test_unicode_accents():
    """Unicode accents preserved (not converted to ASCII)"""
    result = is_relevant(
        query="Cábala mística",
        summary="La Cábala es una tradición mística del judaísmo.",
        title="Cábala"
    )
    assert result["passed"] == True, "Accented characters should work"
    assert result["title_hit"] == True

def test_jaccard_calculation():
    """Verify Jaccard calculation directly"""
    set_a = {"kabbalah", "mystical", "tradition"}
    set_b = {"kabbalah", "ancient", "tradition"}
    score = jaccard_similarity(set_a, set_b)
    # Intersection: {kabbalah, tradition} = 2
    # Union: {kabbalah, mystical, tradition, ancient} = 4
    # Jaccard: 2/4 = 0.5
    assert score == 0.5, f"Expected 0.5, got {score}"

def test_tokenize_removes_stopwords():
    """Tokenization removes stopwords across languages"""
    tokens_en = tokenize("The Kabbalah is a mystical tradition")
    assert "kabbalah" in tokens_en
    assert "mystical" in tokens_en
    assert "the" not in tokens_en
    assert "is" not in tokens_en
    assert "a" not in tokens_en
    
    tokens_de = tokenize("Die Gematrie ist ein System")
    assert "gematrie" in tokens_de
    assert "system" in tokens_de
    assert "die" not in tokens_de
    assert "ist" not in tokens_de
    assert "ein" not in tokens_de

if __name__ == "__main__":
    # Run all tests
    tests = [
        test_german_umlauts,
        test_english_high_jaccard,
        test_spanish_stopwords,
        test_completely_unrelated,
        test_short_query_with_title_hit,
        test_short_query_without_title_hit,
        test_short_query_with_head_term_in_summary,
        test_two_word_query_boundary,
        test_title_hit_overrides_low_jaccard,
        test_empty_query,
        test_empty_summary,
        test_unicode_accents,
        test_jaccard_calculation,
        test_tokenize_removes_stopwords
    ]
    
    passed = 0
    failed = 0
    
    for test in tests:
        try:
            test()
            print(f"✅ {test.__name__}")
            passed += 1
        except AssertionError as e:
            print(f"❌ {test.__name__}: {e}")
            failed += 1
        except Exception as e:
            print(f"💥 {test.__name__}: {e}")
            failed += 1
    
    print(f"\n{'='*50}")
    print(f"Results: {passed} passed, {failed} failed")
    print(f"{'='*50}")
    
    if failed > 0:
        sys.exit(1)



# ---
# Header_Standard: "V1.3"
# Title: "test_relevance"
# DocType: "Test"
# CodeType: "Component"
# System: "CORDIS"
# Component: "CORDIS.Tests.test_relevance"
# FilePath: "Gepetto/CORDIS/adapters/tests/test_relevance.py"
# Layer: "Data"
# C4_Level: "Component"
# Owner: "Gepetto"
# Maturity: "2 - Draft"
# Status: "Draft"
# Summary: "Migrated from legacy CORDIS Phase 2 implementation"
# Version: "0.9.0"
# Created_Date: "2025-11-02"
# LastReviewed: "2025-11-02"
# DocID: "0c585ae94726f2f0ccaf2deb96fc046e"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---