"""
CORDIS Phase 2 - Provenance Tests
URL normalization and content addressing test coverage
"""
import sys
import os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from provenance import canonical_url, generate_source_id, content_hash

def test_canonical_removes_www():
    """www. prefix should be removed"""
    result = canonical_url("https://www.holofeeling.online/gematrie")
    assert result == "https://holofeeling.online/gematrie", f"Got: {result}"

def test_canonical_lowercase_host():
    """Host should be lowercased"""
    result = canonical_url("https://HoloFeeling.Online/Page")
    assert result == "https://holofeeling.online/Page", f"Got: {result}"
    # Note: path case is preserved

def test_canonical_force_https():
    """HTTP should be forced to HTTPS"""
    result = canonical_url("http://holofeeling.online/page")
    assert result == "https://holofeeling.online/page", f"Got: {result}"

def test_canonical_removes_trailing_slash():
    """Trailing slash should be removed (except root)"""
    result = canonical_url("https://holofeeling.online/gematrie/")
    assert result == "https://holofeeling.online/gematrie", f"Got: {result}"
    
    # Root slash should stay
    result_root = canonical_url("https://holofeeling.online/")
    assert result_root == "https://holofeeling.online/", f"Got: {result_root}"

def test_canonical_removes_index_html():
    """index.html should be removed, trailing slash handled by slash removal rule"""
    result = canonical_url("https://holofeeling.online/index.html")
    assert result == "https://holofeeling.online/", f"Got: {result}"
    
    # /page/index.html → /page/ → /page (trailing slash removed)
    result2 = canonical_url("https://holofeeling.online/page/index.html")
    assert result2 == "https://holofeeling.online/page", f"Got: {result2}"

def test_canonical_removes_query_params():
    """Query parameters should be removed (none whitelisted)"""
    result = canonical_url("https://holofeeling.online/page?utm_source=facebook&id=123")
    assert result == "https://holofeeling.online/page", f"Got: {result}"

def test_canonical_removes_fragment():
    """Fragment (#) should be removed"""
    result = canonical_url("https://holofeeling.online/page#section")
    assert result == "https://holofeeling.online/page", f"Got: {result}"

def test_canonical_complex_case():
    """Complex URL with multiple normalizations"""
    url = "http://www.HoloFeeling.Online/Gematrie/index.html?utm_source=fb&ref=123#top"
    result = canonical_url(url)
    expected = "https://holofeeling.online/Gematrie"
    assert result == expected, f"Got: {result}, Expected: {expected}"

def test_canonical_unicode_normalization():
    """Unicode characters should be NFKC normalized"""
    # NFKC preserves ä, ö, ü but normalizes composed/decomposed forms
    result = canonical_url("https://holofeeling.online/café")
    assert "café" in result, f"Got: {result}"

def test_canonical_empty_url_fails():
    """Empty URL should raise ValueError"""
    try:
        canonical_url("")
        assert False, "Should have raised ValueError"
    except ValueError as e:
        assert "cannot be empty" in str(e).lower()

def test_canonical_no_domain_fails():
    """URL without domain should raise ValueError"""
    try:
        canonical_url("/just/a/path")
        assert False, "Should have raised ValueError"
    except ValueError as e:
        assert "domain" in str(e).lower()

def test_source_id_deterministic():
    """Same URL + content should produce same source_id"""
    url = "https://holofeeling.online/test"
    content = "Test content here"
    
    id1 = generate_source_id(url, content)
    id2 = generate_source_id(url, content)
    
    assert id1 == id2, "Source IDs should be deterministic"
    assert len(id1) == 8, "Source ID should be 8 chars"

def test_source_id_different_content():
    """Same URL + different content should produce different IDs"""
    url = "https://holofeeling.online/test"
    
    id1 = generate_source_id(url, "Content A")
    id2 = generate_source_id(url, "Content B")
    
    assert id1 != id2, "Different content should produce different IDs"

def test_source_id_different_url():
    """Different URL + same content should produce different IDs"""
    content = "Same content"
    
    id1 = generate_source_id("https://holofeeling.online/page1", content)
    id2 = generate_source_id("https://holofeeling.online/page2", content)
    
    assert id1 != id2, "Different URLs should produce different IDs"

def test_source_id_normalized_urls():
    """URLs that normalize to same should produce same ID"""
    content = "Test content"
    
    id1 = generate_source_id("https://www.holofeeling.online/page", content)
    id2 = generate_source_id("https://holofeeling.online/page", content)
    
    assert id1 == id2, "Normalized URLs should produce same ID"

def test_source_id_empty_fails():
    """Empty URL or content should raise ValueError"""
    try:
        generate_source_id("", "content")
        assert False, "Should have raised ValueError"
    except ValueError:
        pass
    
    try:
        generate_source_id("https://example.com", "")
        assert False, "Should have raised ValueError"
    except ValueError:
        pass

def test_content_hash_deterministic():
    """Content hash should be deterministic"""
    text = "Test content for hashing"
    
    hash1 = content_hash(text)
    hash2 = content_hash(text)
    
    assert hash1 == hash2, "Content hash should be deterministic"
    assert len(hash1) == 64, "SHA256 hash should be 64 chars"

def test_content_hash_different_content():
    """Different content should produce different hashes"""
    hash1 = content_hash("Content A")
    hash2 = content_hash("Content B")
    
    assert hash1 != hash2, "Different content should produce different hashes"

def test_content_hash_empty_fails():
    """Empty content should raise ValueError"""
    try:
        content_hash("")
        assert False, "Should have raised ValueError"
    except ValueError as e:
        assert "cannot be empty" in str(e).lower()

if __name__ == "__main__":
    # Run all tests
    tests = [
        test_canonical_removes_www,
        test_canonical_lowercase_host,
        test_canonical_force_https,
        test_canonical_removes_trailing_slash,
        test_canonical_removes_index_html,
        test_canonical_removes_query_params,
        test_canonical_removes_fragment,
        test_canonical_complex_case,
        test_canonical_unicode_normalization,
        test_canonical_empty_url_fails,
        test_canonical_no_domain_fails,
        test_source_id_deterministic,
        test_source_id_different_content,
        test_source_id_different_url,
        test_source_id_normalized_urls,
        test_source_id_empty_fails,
        test_content_hash_deterministic,
        test_content_hash_different_content,
        test_content_hash_empty_fails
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
# Title: "test_provenance"
# DocType: "Test"
# CodeType: "Component"
# System: "CORDIS"
# Component: "CORDIS.Tests.test_provenance"
# FilePath: "Gepetto/CORDIS/adapters/tests/test_provenance.py"
# Layer: "Data"
# C4_Level: "Component"
# Owner: "Gepetto"
# Maturity: "2 - Draft"
# Status: "Draft"
# Summary: "Migrated from legacy CORDIS Phase 2 implementation"
# Version: "0.9.0"
# Created_Date: "2025-11-02"
# LastReviewed: "2025-11-02"
# DocID: "4b4ee0a56180f14c03ad051835dcc66e"
# Visibility: "Visible"
# Calls: []
# DependsOn: []
# ---