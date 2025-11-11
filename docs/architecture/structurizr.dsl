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
        component Gepetto_WorkerBee_Core_f563dd98 "Worker Bee Core Orchestrator" "Synchronous state machine for local reasoning: retrieve → score → decide → respond, with policy-driven escalation." "Component, Layer-Orchestration, DocType-Code"
        component Gepetto_WorkerBee_Generate_417abe6f "Worker Bee Prompt Builder" "Deterministic prompt builder: rag-lite (conversational) vs strict (numbered evidence). Truncates excerpts to 350 chars, top-3 only." "Component, Layer-Orchestration, DocType-Code"
        component Gepetto_WorkerBee_Intents_5380283b "Worker Bee Intent Classification" "Deterministic keyword-based intent classification: maps query to Intent enum and top_k value." "Component, Layer-Orchestration, DocType-Code"
        component Gepetto_WorkerBee_Score_cba595dd "Worker Bee Snippet Scoring" "Snippet confidence scoring: min-max FTS normalization + freshness bonus. Formula: 0.8*rel + 0.2*fresh." "Component, Layer-Orchestration, DocType-Code"
        component Gepetto_WorkerBee_Types_2227d578 "Worker Bee Core Data Models" "Pydantic models for Worker Bee Core: QueryRequest, QueryResponse, SourceSnippet, ResponseMetadata, Intent enum." "Component, Layer-Orchestration, DocType-Code"
        component Gepetto_WorkerBee_Init_f0a91b48 "Worker Bee Core Package Init" "Worker Bee Core package initialization - exports public API." "Component, Layer-Orchestration, DocType-Code"
        component Gepetto_WorkerBee_Adapters_Cordis_8bbdd689 "CORDIS HTTP Client Adapter (sync)" "Synchronous HTTP client for CORDIS: search snippets, health check, fail-open behavior." "Component, DocType-Code"
        component Gepetto_WorkerBee_Adapters_Ollama_d7c84662 "Ollama Client Adapter (sync)" "Synchronous Ollama client with fallback chain and model tracking." "Component, DocType-Code"
        component Gepetto_WorkerBee_Adapters_6a559dec "Worker Bee Adapters Package" "Namespace package for Worker Bee adapters (CORDIS, Ollama)." "Component, DocType-Code"
        component Gepetto_WorkerBee_Adapters_Test_ead4f98f "Worker Bee Adapters Mini-Test" "Mini smoke tests for CORDIS and Ollama adapters using httpx.MockTransport (no real network calls)." "Component, DocType-Test"
        component Gepetto_WorkerBee_Tests_Core_ff9b0b22 "Worker Bee Core Tests" "Unit tests for core.py state machine: fail-open, escalation logic, threshold behavior, and error handling." "Component, Layer-Orchestration, DocType-Test"
        component Gepetto_WorkerBee_Tests_CoreLogic_8b6b83fb "Worker Bee Core Logic Tests" "Unit tests for intents.py, score.py, generate.py: intent classification, confidence scoring, prompt building." "Component, Layer-Orchestration, DocType-Test"
        component Gepetto_WorkerBee_Types_Test_6eff90b1 "Worker Bee Data Models Smoke Test" "Smoke tests for Worker Bee Pydantic models: instantiation, validation, TZ handling, conlist bounds." "Component, Layer-Orchestration, DocType-Test"
        component Gepetto_System_SecurityGateway_d2bdb621 "Security Gateway Service" "Authenticates and validates inter-agent operations; enforces trust levels and confirmation rules; logs activity.
" "Component, Layer-Validation, DocType-Code"
        component Gepetto_Gateway_Adapters_WorkerBee_5f84aef2 "Worker Bee Client Adapter with Retry" "HMAC-authenticated client for Worker Bee /v1/llm/generate with retry/backoff and timeout handling." "Component, Layer-Orchestration, DocType-Code"
        component Gepetto_Gateway_API_3e6e1d12 "Gateway API Server" "FastAPI server with HMAC auth, routing to Worker Bee and CORDIS." "Component, Layer-Presentation, DocType-Code"
        component Gepetto_Gateway_Auth_Allowlist_ffb7fa60 "Client Allowlist Validation" "Client-ID and API-Key validation against trust policy allowlist." "Component, Layer-Validation, DocType-Code"
        component Gepetto_Gateway_Auth_HMAC_aa6f1901 "HMAC Signature Verification" "Timing-safe HMAC-SHA256 signature verification for Gateway authentication." "Component, Layer-Validation, DocType-Code"
        component Gepetto_Gateway_Auth_Replay_69051142 "Replay Attack Protection" "LRU nonce cache with TTL for replay attack prevention." "Component, Layer-Validation, DocType-Code"
        component Gepetto_WorkerBee_Config_9b388597 "Worker Bee Policy Configuration" "Ollama model configuration for Worker Bee Core: primary model, fallback chain, timeout, temperature." "Component, DocType-Config"
        component Gepetto_Gateway_Config_19c97afb "Gateway Configuration Loader" "Environment and trust policy configuration loader with validation." "Component, DocType-Code"
        component Gepetto_Gateway_Observability_Health_0e05c0d4 "Gateway Health Check with Cache and Parallel Probes" "Aggregated health probe for Gateway, CORDIS, and Worker Bee with 2s cache and parallel async probes." "Component, DocType-Code"
        component Gepetto_Gateway_Observability_Metrics_a068d803 "Gateway Metrics Collector (Epoptis v0.1)" "Thread-safe metrics collector with Prometheus and JSON export for Gateway telemetry." "Component, DocType-Code"
        component Gepetto_Security_Gateway_Budget_c7a7e26c "Two-Phase Token Budget Manager" "In-memory two-phase token budget tracker with hourly+daily limits, reserve/confirm/rollback, and lazy cleanup. Race-safe with asyncio.Lock." "Component, Layer-Orchestration, DocType-Code"
        component Gepetto_Security_Gateway_Redaction_ad9fa784 "Redaction Engine - Field-Selective with Soft-Cap" "Field-selective redaction with 64KB soft-cap. Applies regex patterns from redaction_patterns.json to specified fields only." "Component, Layer-Orchestration, DocType-Code"
        component Gepetto_Security_Gateway_Router_98c8c72a "Policy Router - Trust Enforcement & Model Allowlist" "Policy enforcement: trust level validation, model allowlist checking, and request routing decisions." "Component, Layer-Orchestration, DocType-Code"
        component Gepetto_Security_Gateway_Policy_8e8ca6d5 "Policy Module - Config Loader & Fallbacks" "Policy config loader with v2.1 backward-compatible fallbacks for trust levels, token limits, and redaction settings." "Component, Layer-Orchestration, DocType-Code"
        component Gepetto_Gateway_Tests_Auth_fa98bbc7 "Gateway Authentication Tests" "Pytest suite for HMAC, replay, allowlist, and timestamp validation." "Component, Layer-Validation, DocType-Test"
        component Gepetto_Gateway_Tests_Integration_6b22e506 "Sprint-2 Integration Tests" "End-to-end integration tests for Sprint-2 policy flow with WorkerBee stubs" "Component, DocType-Test"
        component Gepetto_Gateway_Tests_Metrics_47178688 "Metrics Module Unit Tests" "Unit tests for Sprint-3 Metrics module: collection, Prometheus export, JSON export" "Component, DocType-Test"
        component Gepetto_Gateway_Tests_3c06d491 "Policy Module Unit Tests" "Unit tests for Sprint-2 Policy modules: Router, Budget, Redaction" "Component, DocType-Test"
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
        component CORDIS_Storage_Database_V2_1bd251df "CORDIS Database v2" "Phase 2B database layer with SQLite/FTS5. Hybrid ID strategy: UUID (TEXT) for logical IDs, INTEGER sdoc for FTS5 rowid. Implements schema initialization and BM25-based search with filters." "Component, DocType-Code"
        component CORDIS_src_debug_db_64d34874 "debug_db" "Migrated from legacy CORDIS Phase 2 implementation" "Component, DocType-Code"
        component CORDIS_Data_KnowledgeNode_404bd528 "knowledge_node" "Migrated from legacy CORDIS Phase 2 implementation" "Component, DocType-Code"
        component CORDIS_Storage_SourceHandler_8f61abf5 "source_handler" "Migrated from legacy CORDIS Phase 2 implementation" "Component, DocType-Code"
        component CORDIS_src_test_holofeeling_2b66b4e4 "test_holofeeling" "Migrated from legacy CORDIS Phase 2 implementation" "Component, DocType-Test"
        component CORDIS_Persistence_TrustLogWriter_18dd99be "CORDIS Trust Log Writer" "Idempotent trust_log writer (SQLite): UNIQUE(request_id), WAL + synchronous=NORMAL per connection" "Component, DocType-Code"
        component Gepetto_CORDIS_Tests_eaeb81ab "DB Writer Transaction Tests" "Unit tests for SAVEPOINT-aware transaction manager in db_writer.py. Covers top-level, nested, rollback, and reentrancy scenarios." "Component, Layer-Validation, DocType-Test"
        component CORDIS_Tests_16f304be "CORDIS Search Tests v2" "WP-1 acceptance tests for CORDIS v2 search. Covers schema init, empty DB, basic search, filters, Unicode/diacritics, and performance smoke test (<500ms)." "Component, DocType-Code"
        component CORDIS_Tests_Utils_0b8a7e5f "CORDIS Test Mock Data" "Test helper for inserting mock data into CORDIS v2. Creates 3 nodes + 3 sources with diverse content for testing FTS5 search, filters, and Unicode handling." "Component, DocType-Code"
        component Gepetto_CORDIS_Tools_DBWriter_86f78677 "CORDIS Database Writer" "Upserts sources into CORDIS v2.1 with rename detection, change classification, and metadata validation." "Component, DocType-Code"
        component Gepetto_CORDIS_Tools_Tools_Ingestor_16d8c7ca "Gepetto Ingestion CLI" "CLI to scan workspace, extract snippets, and upsert into CORDIS. Dry-run by default with realistic action simulation using read-only DB checks." "Component, Layer-Orchestration, DocType-Code"
        component Gepetto_CORDIS_Tools_Reporting_28add304 "Ingestion Report Generator" "Generate dry-run reports for ingestion CLI. Supports console (human-readable with ANSI colors) and JSON (machine-parseable) formats. Deterministic output with sorted files, TTY-aware coloring, and separate warnings/errors sections." "Component, Layer-Orchestration, DocType-Code"
        component Gepetto_CORDIS_Tools_SnippetExtractor_3fd84ecc "Context-Aware Snippet Extractor" "Extracts context-aware snippets from markdown/code files for FTS5 indexing with priority scoring, heading sanitization, and budget enforcement." "Component, DocType-Code"
        component CORDIS_adapters_debug_relevance_0f0eb01e "debug_relevance" "Migrated from legacy CORDIS Phase 2 implementation" "Component, DocType-Code"
        component CORDIS_Tests_test_provenance_4b4ee0a5 "test_provenance" "Migrated from legacy CORDIS Phase 2 implementation" "Component, DocType-Test"
        component CORDIS_Tests_test_relevance_0c585ae9 "test_relevance" "Migrated from legacy CORDIS Phase 2 implementation" "Component, DocType-Test"
        component Gepetto_Security_Gateway_Config_TrustPolicy_68fc5e3f "Gateway Trust Policy" "Trust model and access rules for the Secure Gateway." "Component, Layer-Validation, DocType-Config"
        component Gepetto_Security_Gateway_Config_RedactionPatterns_75016dbe "Gateway Redaction Patterns" "Defines pattern rules for redacting PII and sensitive data at the Secure Gateway layer." "Component, Layer-Validation, DocType-Config"
        component Gepetto_CORDIS_66dc3f4d "Ingest Rules" "Include/exclude patterns and fulltext rules for CORDIS knowledge base ingestion. Defines which files are indexed and how." "Component, DocType-Config"
        Gepetto_Start_Launcher_f843aa45 -> Gepetto_Start_Main_f0175687 "calls"
        Gepetto_WorkerBee_Score_cba595dd -> Gepetto_WorkerBee_Types_2227d578 "calls"
        Gepetto_WorkerBee_Intents_5380283b -> Gepetto_WorkerBee_Types_2227d578 "calls"
        Gepetto_WorkerBee_Tests_CoreLogic_8b6b83fb -> Gepetto_WorkerBee_Score_cba595dd "calls"
        Gepetto_WorkerBee_Tests_CoreLogic_8b6b83fb -> Gepetto_WorkerBee_Types_2227d578 "calls"
        Gepetto_Gateway_API_3e6e1d12 -> Gepetto_Gateway_Auth_Allowlist_ffb7fa60 "calls"
        Gepetto_Diagnostics_DebugMenu_e1e58ec0 -> Gepetto_Start_Main_f0175687 "calls"
        Gepetto_Gateway_API_3e6e1d12 -> Gepetto_Gateway_Observability_Health_0e05c0d4 "calls"
        Gepetto_WorkerBee_Core_f563dd98 -> Gepetto_WorkerBee_Score_cba595dd "calls"
        Gepetto_WorkerBee_Core_f563dd98 -> Gepetto_WorkerBee_Types_2227d578 "calls"
        Gepetto_Gateway_API_3e6e1d12 -> Gepetto_Gateway_Config_19c97afb "calls"
        Gepetto_Gateway_API_3e6e1d12 -> Gepetto_Gateway_Auth_HMAC_aa6f1901 "calls"
        CORDIS_Tests_16f304be -> CORDIS_Storage_Database_ae499b28 "calls"
        Gepetto_WorkerBee_Core_f563dd98 -> Gepetto_WorkerBee_Generate_417abe6f "calls"
        Gepetto_Security_Gateway_Redaction_ad9fa784 -> Gepetto_Security_Gateway_Policy_8e8ca6d5 "calls"
        Gepetto_WorkerBee_Adapters_Test_ead4f98f -> Gepetto_WorkerBee_Adapters_Ollama_d7c84662 "calls"
        Gepetto_Security_Gateway_Budget_c7a7e26c -> Gepetto_Security_Gateway_Policy_8e8ca6d5 "calls"
        Gepetto_Gateway_Tests_Auth_fa98bbc7 -> Gepetto_Gateway_Auth_Allowlist_ffb7fa60 "calls"
        Gepetto_WorkerBee_Tests_CoreLogic_8b6b83fb -> Gepetto_WorkerBee_Generate_417abe6f "calls"
        Gepetto_WorkerBee_Adapters_Ollama_d7c84662 -> Gepetto_WorkerBee_Types_2227d578 "calls"
        Gepetto_System_SecurityGateway_d2bdb621 -> Gepetto_Diagnostics_DebugMenu_e1e58ec0 "calls"
        Gepetto_WorkerBee_Adapters_Cordis_8bbdd689 -> Gepetto_WorkerBee_Types_2227d578 "calls"
        Gepetto_Gateway_Tests_Integration_6b22e506 -> Gepetto_Gateway_Adapters_WorkerBee_5f84aef2 "calls"
        Gepetto_WorkerBee_Tests_Core_ff9b0b22 -> Gepetto_WorkerBee_Types_2227d578 "calls"
        Gepetto_Gateway_Tests_Auth_fa98bbc7 -> Gepetto_Gateway_Auth_HMAC_aa6f1901 "calls"
        Gepetto_Start_Launcher_f843aa45 -> Gepetto_System_SecurityGateway_d2bdb621 "calls"
        Gepetto_WorkerBee_Types_Test_6eff90b1 -> Gepetto_WorkerBee_Types_2227d578 "calls"
        Gepetto_WorkerBee_Tests_Core_ff9b0b22 -> Gepetto_WorkerBee_Core_f563dd98 "calls"
        CORDIS_API_Search_ab2d21ba -> CORDIS_Storage_Database_ae499b28 "calls"
        Gepetto_System_SecurityGateway_d2bdb621 -> Gepetto_Start_Main_f0175687 "calls"
        Gepetto_Gateway_Tests_Metrics_47178688 -> Gepetto_Gateway_Observability_Metrics_a068d803 "calls"
        Gepetto_WorkerBee_Generate_417abe6f -> Gepetto_WorkerBee_Types_2227d578 "calls"
        Gepetto_Gateway_API_3e6e1d12 -> Gepetto_Gateway_Adapters_WorkerBee_5f84aef2 "calls"
        Gepetto_WorkerBee_Adapters_Test_ead4f98f -> Gepetto_WorkerBee_Adapters_Cordis_8bbdd689 "calls"
        Gepetto_Security_Gateway_Router_98c8c72a -> Gepetto_Security_Gateway_Policy_8e8ca6d5 "calls"
        Gepetto_Gateway_Tests_Integration_6b22e506 -> Gepetto_Gateway_Observability_Health_0e05c0d4 "calls"
        CORDIS_Tests_16f304be -> CORDIS_Tests_Utils_0b8a7e5f "calls"
        Gepetto_Gateway_API_3e6e1d12 -> Gepetto_Gateway_Auth_Replay_69051142 "calls"
        Gepetto_WorkerBee_Core_f563dd98 -> Gepetto_WorkerBee_Intents_5380283b "calls"
        Gepetto_WorkerBee_Tests_CoreLogic_8b6b83fb -> Gepetto_WorkerBee_Intents_5380283b "calls"
        Gepetto_Gateway_Tests_Auth_fa98bbc7 -> Gepetto_Gateway_Auth_Replay_69051142 "calls"
        Gepetto_Gateway_Adapters_WorkerBee_5f84aef2 -> Gepetto_WorkerBee_Core_f563dd98 "calls"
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