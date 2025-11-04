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
        component Gepetto_CORDIS_Tools "CORDIS Database Writer" "Upserts sources into CORDIS v2.1 with rename detection, change classification, and metadata validation." "Component, DocType-Code"
        component Gepetto_CORDIS_Tools "Context-Aware Snippet Extractor" "Extracts context-aware snippets from markdown/code files for FTS5 indexing with priority scoring, heading sanitization, and budget enforcement." "Component, DocType-Code"
        component Gepetto_Security_Gateway "Gateway Trust Policy" "Unified trust policy combining local action permissions and LLM governance policies. Maps trust levels 1-5 to behavior rules for both local operations and external LLM communication." "Component, DocType-Config"
        component Gepetto_Security_Gateway "Redaction Patterns" "Patterns for masking secrets, paths and PII in outbound requests. Protects sensitive information when escalating to external LLMs." "Component, DocType-Config"
        component Gepetto_CORDIS "Ingest Rules" "Include/exclude patterns and fulltext rules for CORDIS knowledge base ingestion. Defines which files are indexed and how." "Component, DocType-Config"
        Gepetto_System_SecurityGateway -> Gepetto_Diagnostics_DebugMenu "calls"
        Gepetto_System_SecurityGateway -> Gepetto_Start_Main "calls"
        Gepetto_Diagnostics_DebugMenu -> Gepetto_Start_Main "calls"
        Gepetto_Start_Launcher -> Gepetto_Start_Main "calls"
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