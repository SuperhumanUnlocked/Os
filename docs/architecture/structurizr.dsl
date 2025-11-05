workspace "GepettoOS Architecture" "Auto-generated from headers" {
  model {
    softwareSystem GepettoOS "Gepetto Operating System" {
      container Core "Core logical container" {
        component Gepetto_Start_Main "Gepetto AI Full System Startup" "Main orchestration script for full Gepetto AI system startup. Validates Ollama service, initializes RAG indexer, and performs health checks.
" "Component, Layer-Orchestration, DocType-Code"
        component Gepetto_Start_Launcher "Start Gepetto Secure Gateway" "Primary launcher with venv bootstrap: creates venv if missing, installs dependencies, activates environment, starts security gateway (non-blocking), and launches full system.
" "Component, Layer-Presentation, DocType-Code"
        component Gepetto_Diagnostics_DebugMenu "Gepetto Debug Control Menu" "Interactive debug menu for Gepetto AI system. Provides manual control over venv, Ollama, logs, and full system startup.
" "Component, Layer-Presentation, DocType-Code"
        component Gepetto_System_SecurityGateway "Security Gateway Service" "Authenticates and validates inter-agent operations; enforces trust levels and confirmation rules; logs activity.
" "Component, Layer-Validation, DocType-Code"
        component CORDIS_Adapters_Contracts "contracts" "Migrated from legacy CORDIS Phase 2 implementation" "Component, DocType-Code"
        component CORDIS_Adapters_Crawler "crawler" "Migrated from legacy CORDIS Phase 2 implementation" "Component, DocType-Code"
        component CORDIS_Adapters_Persister "persister" "Migrated from legacy CORDIS Phase 2 implementation" "Component, DocType-Code"
        component CORDIS_Data_Provenance "provenance" "Migrated from legacy CORDIS Phase 2 implementation" "Component, DocType-Code"
        component CORDIS_Validation_RelevanceGate "relevance" "Migrated from legacy CORDIS Phase 2 implementation" "Component, DocType-Code"
        component CORDIS_Adapters_Summarizer "summarizer" "Migrated from legacy CORDIS Phase 2 implementation" "Component, DocType-Code"
        component CORDIS_API_Service "cordis_service" "Migrated from legacy CORDIS Phase 2 implementation" "Component, Layer-Presentation, DocType-Code"
        component CORDIS_API_Search "CORDIS Search API v2" "Phase 2B search endpoint POST /v2/search. Flask Blueprint with BM25-based full-text search, filter support, and validation. Spec §5.2 compliant." "Component, Layer-Presentation, DocType-Code"
        component CORDIS_Crawler_Holofeeling "holofeeling_crawler" "Migrated from legacy CORDIS Phase 2 implementation" "Component, DocType-Code"
        component CORDIS_Models_Ollama "ollama_client" "Migrated from legacy CORDIS Phase 2 implementation" "Component, DocType-Code"
        component CORDIS_Orchestration_ILE "query_orchestrator" "Migrated from legacy CORDIS Phase 2 implementation" "Component, Layer-Orchestration, DocType-Code"
        component CORDIS_planner_test_end_to_end "test_end_to_end" "Migrated from legacy CORDIS Phase 2 implementation" "Component, Layer-Orchestration, DocType-Test"
        component CORDIS_Core_Config "config" "Migrated from legacy CORDIS Phase 2 implementation" "Component, DocType-Code"
        component CORDIS_Storage_Database "database" "Migrated from legacy CORDIS Phase 2 implementation" "Component, DocType-Code"
        component CORDIS_Storage_Database "CORDIS Database v2" "Phase 2B database layer with SQLite/FTS5. Hybrid ID strategy: UUID (TEXT) for logical IDs, INTEGER sdoc for FTS5 rowid. Implements schema initialization and BM25-based search with filters." "Component, DocType-Code"
        component CORDIS_src_debug_db "debug_db" "Migrated from legacy CORDIS Phase 2 implementation" "Component, DocType-Code"
        component CORDIS_Data_KnowledgeNode "knowledge_node" "Migrated from legacy CORDIS Phase 2 implementation" "Component, DocType-Code"
        component CORDIS_Storage_SourceHandler "source_handler" "Migrated from legacy CORDIS Phase 2 implementation" "Component, DocType-Code"
        component CORDIS_src_test_holofeeling "test_holofeeling" "Migrated from legacy CORDIS Phase 2 implementation" "Component, DocType-Test"
        component CORDIS_Tests "CORDIS Search Tests v2" "WP-1 acceptance tests for CORDIS v2 search. Covers schema init, empty DB, basic search, filters, Unicode/diacritics, and performance smoke test (<500ms)." "Component, DocType-Code"
        component CORDIS_Tests_Utils "CORDIS Test Mock Data" "Test helper for inserting mock data into CORDIS v2. Creates 3 nodes + 3 sources with diverse content for testing FTS5 search, filters, and Unicode handling." "Component, DocType-Code"
        component Gepetto_CORDIS_Tools "CORDIS Database Writer" "Upserts sources into CORDIS v2.1 with rename detection, change classification, and metadata validation." "Component, DocType-Code"
        component Gepetto_CORDIS_Tools "Gepetto Ingestion CLI" "CLI to scan workspace, extract snippets, and upsert into CORDIS. Dry-run by default with realistic action simulation using read-only DB checks." "Component, Layer-Orchestration, DocType-Code"
        component Gepetto_CORDIS_Tools "Ingestion Report Generator" "Generate dry-run reports for ingestion CLI. Supports console (human-readable with ANSI colors) and JSON (machine-parseable) formats. Deterministic output with sorted files, TTY-aware coloring, and separate warnings/errors sections." "Component, Layer-Orchestration, DocType-Code"
        component Gepetto_CORDIS_Tools "Context-Aware Snippet Extractor" "Extracts context-aware snippets from markdown/code files for FTS5 indexing with priority scoring, heading sanitization, and budget enforcement." "Component, DocType-Code"
        component CORDIS_adapters_debug_relevance "debug_relevance" "Migrated from legacy CORDIS Phase 2 implementation" "Component, DocType-Code"
        component CORDIS_Tests_test_provenance "test_provenance" "Migrated from legacy CORDIS Phase 2 implementation" "Component, DocType-Test"
        component CORDIS_Tests_test_relevance "test_relevance" "Migrated from legacy CORDIS Phase 2 implementation" "Component, DocType-Test"
        component Gepetto_Security_Gateway "Gateway Trust Policy" "Unified trust policy combining local action permissions and LLM governance policies. Maps trust levels 1-5 to behavior rules for both local operations and external LLM communication." "Component, DocType-Config"
        component Gepetto_Security_Gateway "Redaction Patterns" "Patterns for masking secrets, paths and PII in outbound requests. Protects sensitive information when escalating to external LLMs." "Component, DocType-Config"
        component Gepetto_CORDIS "Ingest Rules" "Include/exclude patterns and fulltext rules for CORDIS knowledge base ingestion. Defines which files are indexed and how." "Component, DocType-Config"
        CORDIS_Tests -> CORDIS_Storage_Database "calls"
        Gepetto_Diagnostics_DebugMenu -> Gepetto_Start_Main "calls"
        Gepetto_System_SecurityGateway -> Gepetto_Diagnostics_DebugMenu "calls"
        Gepetto_Start_Launcher -> Gepetto_Start_Main "calls"
        CORDIS_Tests -> CORDIS_Tests_Utils "calls"
        CORDIS_API_Search -> CORDIS_Storage_Database "calls"
        Gepetto_System_SecurityGateway -> Gepetto_Start_Main "calls"
        Gepetto_Start_Launcher -> Gepetto_System_SecurityGateway "calls"
      }
    }
  }
  views {
    systemLandscape systemLandscape "Gepetto Landscape" {
      include *
      autoLayout
    }
    styles {
      element "Signal" { shape RoundedBox; background #FFF8E1; color #3E2723; }
      element "Layer-Presentation" { background #E3F2FD; }
      element "Layer-Orchestration" { background #E8F5E9; }
      element "Layer-Validation" { background #FFF3E0; }
      element "Layer-Persistence" { background #F3E5F5; }
      element "Layer-Utility" { background #ECEFF1; }
      element "Layer-Documentation" { background #FFFDE7; }
    }
  }
}