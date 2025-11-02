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
        Gepetto_Diagnostics_DebugMenu -> Gepetto_Start_Main "calls"
        Gepetto_Start_Launcher -> Gepetto_System_SecurityGateway "calls"
        Gepetto_System_SecurityGateway -> Gepetto_Start_Main "calls"
        Gepetto_System_SecurityGateway -> Gepetto_Diagnostics_DebugMenu "calls"
        Gepetto_Start_Launcher -> Gepetto_Start_Main "calls"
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