workspace "Gepetto Architecture" "Third Intelligence Hybrid System" {

    model {

        mirko = person "Mirko" "Human director of the system"
        external_ai = person "External LLMs" "Claude, ChatGPT, Gemini, Grok (Queens)"

        gepetto = softwareSystem "Gepetto" "Self-evolving orchestration framework for hybrid intelligences (Human + AI)" {

            cordis = container "CORDIS" "Epistemic Center (Heart) - Cognitive orchestration, knowledge integration, truth validation" "Python + Markdown knowledge corpus + MCP connectors" {
                worker_bees = component "Worker Bees" "Local LLMs (Ollama) with private knowledge graphs, unfiltered quality processing" "Ollama (Qwen 2.5 7B, Llama 3.2 Vision 11B)"
                queens = component "Queens" "Cloud LLMs accessing Worker Bee knowledge, 10x cost reduction via caching" "Claude API, ChatGPT API, Gemini API"
                evidence_gate = component "Evidence Gate" "3-tier source validation before knowledge integration" ""
                ile_rki = component "ILE v2.1 (RKI Scoring)" "6-layer evaluation: Coherence, Depth, Emergence, Dialectics, Resonance, Transparency" ""
                private_graph = component "Private Graph" "Encrypted local knowledge storage, default private" ""
                hive_graph = component "Hive Graph" "Shared knowledge federation, explicit publishing only" ""
                dialectics = component "Dialectics Engine" "Automated antithesis search, thesis + antithesis → synthesis" ""
            }

            e3 = container "E³" "Operative Center (Hand) - Execution, embodiment, process optimization, self-improvement" "Node/Python + 3D engine + interaction shells" {
                qmi_scoring = component "QMI Scoring" "Quality/Maintainability/Impact scoring for operative patterns" ""
                failure_memory = component "Failure Memory" "Persistent learning from failed approaches" ""
                tool_generation = component "Tool Generation" "Self-creating development tools based on observed needs" ""
                workflow_optimizer = component "Workflow Optimizer" "Self-improving development processes" ""
            }

            hub = container "HUB" "Synchronization Layer (Nervous System) - Session management, API orchestration, data flow control between human, local and external AIs" "Python microservices + WebSockets + APIs" {
            }

            membrane = container "Adaptive Membrane" "Trust and Security Shell (Immune System) - Interface between CORDIS and E³, trust enforcement, context boundaries, promotion protocols" "Policy engine + key-store" {
            }

            gateway = container "Security Gateway" "Access Control - Trust Levels L1-L5, MCP policy enforcement" "JSON policy files + runtime validation" {
            }

            infra = container "Infrastructure" "Hardware Foundation (Skeleton) - GPU clusters, local MCP servers, file systems, Git, backup" "RTX 4070 + Ollama + Docker + GitHub CI/CD" {
            }

        }

        mirko -> gepetto "creates, observes, directs evolution"
        external_ai -> hub "provides large-scale cognition and dialogue"
        hub -> cordis "routes queries and results"
        cordis -> hub "routes queries and results"
        cordis -> e3 "triggers execution and visualization"
        e3 -> cordis "triggers execution and visualization"
        membrane -> cordis "enforces trust and validates sources"
        membrane -> e3 "controls promotion of operative patterns"
        gateway -> hub "enforces L1-L5 trust levels"
        infra -> cordis "provides compute and storage"
        infra -> e3 "provides compute and storage"
        infra -> hub "provides infrastructure"
        hub -> worker_bees "sends queries to local LLMs"
        hub -> queens "orchestrates cloud LLMs"
        worker_bees -> evidence_gate "submits artifacts for validation"
        evidence_gate -> ile_rki "validated artifacts for RKI scoring"
        ile_rki -> private_graph "scored knowledge nodes"
        private_graph -> hive_graph "explicit publishing of curated knowledge"
        private_graph -> dialectics "triggers antithesis search"
        queens -> private_graph "reads cached knowledge"
        e3 -> qmi_scoring "evaluates operative patterns"
        qmi_scoring -> failure_memory "logs failed approaches"
        failure_memory -> workflow_optimizer "informs process improvements"
        workflow_optimizer -> tool_generation "triggers creation of new tools"
    }

    views {

        systemContext gepetto "SystemContext" {
            include *
            autoLayout
        }

        container gepetto "Containers" {
            include *
            autoLayout
        }

        component cordis "CORDIS_Components" {
            include *
            autoLayout
        }

        component e3 "E3_Components" {
            include *
            autoLayout
        }

        styles {
            element "Person" {
                shape Person
            }
        }
    }
}