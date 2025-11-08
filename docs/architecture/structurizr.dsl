workspace "GepettoOS Architecture" "Auto-generated from headers" {
  model {
    softwareSystem GepettoOS "Gepetto Operating System" {
      container Core "Core logical container" {
        component Gepetto_Start_Main_f0175687 "Gepetto AI Full System Startup" "Main orchestration script for full Gepetto AI system startup. Validates Ollama service, initializes RAG indexer, and performs health checks.
" "Component, Layer-Orchestration, DocType-Code"
        component Gepetto_Start_Launcher_f843aa45 "Start Gepetto Secure Gateway" "Primary launcher with venv bootstrap: creates venv if missing, installs dependencies, activates environment, starts security gateway (non-blocking), and launches full system.
" "Component, Layer-Presentation, DocType-Code"
        component Gepetto_Diagnostics_DebugMenu_e1e58ec0 "Gepetto Debug Control Menu" "Interactive debug menu for Gepetto AI system. Provides manual control over venv, Ollama, logs, and full system startup.
" "Component, Layer-Presentation, DocType-Code"
        component Gepetto_System_SecurityGateway_d2bdb621 "Security Gateway Service" "Authenticates and validates inter-agent operations; enforces trust levels and confirmation rules; logs activity.
" "Component, Layer-Validation, DocType-Code"
        component CORDIS_Adapters_Contracts_c0b63d03 "contracts" "Migrated from legacy CORDIS Phase 2 implementation" "Component, DocType-Code"
        component CORDIS_Adapters_Crawler_abd49791 "crawler" "Migrated from legacy CORDIS Phase 2 implementation" "Component, DocType-Code"
        component CORDIS_Adapters_Persister_152d171a "persister" "Migrated from legacy CORDIS Phase 2 implementation" "Component, DocType-Code"
        component CORDIS_Data_Provenance_b19d03bc "provenance" "Migrated from legacy CORDIS Phase 2 implementation" "Component, DocType-Code"
        component CORDIS_Validation_RelevanceGate_da4fde74 "relevance" "Migrated from legacy CORDIS Phase 2 implementation" "Component, DocType-Code"
        component CORDIS_Adapters_Summarizer_b153f10b "summarizer" "Migrated from legacy CORDIS Phase 2 implementation" "Component, DocType-Code"
        component CORDIS_API_Service_22d1fd2d "cordis_service" "Migrated from legacy CORDIS Phase 2 implementation" "Component, Layer-Presentation, DocType-Code"
        component CORDIS_API_Search_ab2d21ba "CORDIS Search API v2" "Phase 2B search endpoint POST /v2/search. Flask Blueprint with BM25-based full-text search, filter support, and validation. Spec §5.2 compliant." "Component, Layer-Presentation, DocType-Code"
        component CORDIS_Crawler_Holofeeling_f08c69cb "holofeeling_crawler" "Migrated from legacy CORDIS Phase 2 implementation" "Component, DocType-Code"
        component CORDIS_Models_Ollama_98fd7a6f "ollama_client" "Migrated from legacy CORDIS Phase 2 implementation" "Component, DocType-Code"
        component CORDIS_Orchestration_ILE_23b7f845 "query_orchestrator" "Migrated from legacy CORDIS Phase 2 implementation" "Component, Layer-Orchestration, DocType-Code"
        component CORDIS_planner_test_end_to_end_768bd015 "test_end_to_end" "Migrated from legacy CORDIS Phase 2 implementation" "Component, Layer-Orchestration, DocType-Test"
        component CORDIS_Core_Config_d2b21436 "config" "Migrated from legacy CORDIS Phase 2 implementation" "Component, DocType-Code"
        component CORDIS_Storage_Database_ae499b28 "database" "Migrated from legacy CORDIS Phase 2 implementation" "Component, DocType-Code"
        component CORDIS_Storage_Database_1bd251df "CORDIS Database v2" "Phase 2B database layer with SQLite/FTS5. Hybrid ID strategy: UUID (TEXT) for logical IDs, INTEGER sdoc for FTS5 rowid. Implements schema initialization and BM25-based search with filters." "Component, DocType-Code"
        component CORDIS_src_debug_db_64d34874 "debug_db" "Migrated from legacy CORDIS Phase 2 implementation" "Component, DocType-Code"
        component CORDIS_Data_KnowledgeNode_404bd528 "knowledge_node" "Migrated from legacy CORDIS Phase 2 implementation" "Component, DocType-Code"
        component CORDIS_Storage_SourceHandler_8f61abf5 "source_handler" "Migrated from legacy CORDIS Phase 2 implementation" "Component, DocType-Code"
        component CORDIS_src_test_holofeeling_2b66b4e4 "test_holofeeling" "Migrated from legacy CORDIS Phase 2 implementation" "Component, DocType-Test"
        component CORDIS_Tests_16f304be "CORDIS Search Tests v2" "WP-1 acceptance tests for CORDIS v2 search. Covers schema init, empty DB, basic search, filters, Unicode/diacritics, and performance smoke test (<500ms)." "Component, DocType-Code"
        component CORDIS_Tests_Utils_0b8a7e5f "CORDIS Test Mock Data" "Test helper for inserting mock data into CORDIS v2. Creates 3 nodes + 3 sources with diverse content for testing FTS5 search, filters, and Unicode handling." "Component, DocType-Code"
        component Gepetto_CORDIS_Tools_86f78677 "CORDIS Database Writer" "Upserts sources into CORDIS v2.1 with rename detection, change classification, and metadata validation." "Component, DocType-Code"
        component Gepetto_CORDIS_Tools_16d8c7ca "Gepetto Ingestion CLI" "CLI to scan workspace, extract snippets, and upsert into CORDIS. Dry-run by default with realistic action simulation using read-only DB checks." "Component, Layer-Orchestration, DocType-Code"
        component Gepetto_CORDIS_Tools_28add304 "Ingestion Report Generator" "Generate dry-run reports for ingestion CLI. Supports console (human-readable with ANSI colors) and JSON (machine-parseable) formats. Deterministic output with sorted files, TTY-aware coloring, and separate warnings/errors sections." "Component, Layer-Orchestration, DocType-Code"
        component Gepetto_CORDIS_Tools_3fd84ecc "Context-Aware Snippet Extractor" "Extracts context-aware snippets from markdown/code files for FTS5 indexing with priority scoring, heading sanitization, and budget enforcement." "Component, DocType-Code"
        component CORDIS_adapters_debug_relevance_0f0eb01e "debug_relevance" "Migrated from legacy CORDIS Phase 2 implementation" "Component, DocType-Code"
        component CORDIS_Tests_test_provenance_4b4ee0a5 "test_provenance" "Migrated from legacy CORDIS Phase 2 implementation" "Component, DocType-Test"
        component CORDIS_Tests_test_relevance_0c585ae9 "test_relevance" "Migrated from legacy CORDIS Phase 2 implementation" "Component, DocType-Test"
        component Gepetto_Security_Gateway_68fc5e3f "Gateway Trust Policy" "Unified trust policy combining local action permissions and LLM governance policies. Maps trust levels 1-5 to behavior rules for both local operations and external LLM communication." "Component, DocType-Config"
        component Gepetto_Security_Gateway_75016dbe "Redaction Patterns" "Patterns for masking secrets, paths and PII in outbound requests. Protects sensitive information when escalating to external LLMs." "Component, DocType-Config"
        component Gepetto_CORDIS_66dc3f4d "Ingest Rules" "Include/exclude patterns and fulltext rules for CORDIS knowledge base ingestion. Defines which files are indexed and how." "Component, DocType-Config"
        Gepetto_System_SecurityGateway_d2bdb621 -> Gepetto_Diagnostics_DebugMenu_e1e58ec0 "calls"
        CORDIS_API_Search_ab2d21ba -> CORDIS_Storage_Database_ae499b28 "calls"
        CORDIS_API_Search_ab2d21ba -> CORDIS_Storage_Database_1bd251df "calls"
        Gepetto_System_SecurityGateway_d2bdb621 -> Gepetto_Start_Main_f0175687 "calls"
        Gepetto_Diagnostics_DebugMenu_e1e58ec0 -> Gepetto_Start_Main_f0175687 "calls"
        CORDIS_Tests_16f304be -> CORDIS_Tests_Utils_0b8a7e5f "calls"
        CORDIS_Tests_16f304be -> CORDIS_Storage_Database_ae499b28 "calls"
        CORDIS_Tests_16f304be -> CORDIS_Storage_Database_1bd251df "calls"
        Gepetto_Start_Launcher_f843aa45 -> Gepetto_Start_Main_f0175687 "calls"
        Gepetto_Start_Launcher_f843aa45 -> Gepetto_System_SecurityGateway_d2bdb621 "calls"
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