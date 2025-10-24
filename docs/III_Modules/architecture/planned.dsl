workspace "GepettoOS" "First-pass architecture map generated from WP1–WP4." {

    model {
        // People
        user = person "User" "Human operator" "Person"

        // System + its containers
        gepetto = softwareSystem "GepettoOS" "Hybrid intelligence platform" "System" {

            gateway = container "Security Gateway" "Validates and mediates all inter-agent comms" "Python"
            epoptis = container "Epoptis" "Observation layer (signals + events; no decisions)" "Python"
            melissokomos = container "Melissokomos" "Decision fabric (what should happen and why)" "YAML policies + Python"
            e3 = container "E3" "Executor/optimizer (how to do it best; QMI & learning)" "Python"
            cordis = container "CORDIS" "Epistemic truth store (validated knowledge graph)" "DuckDB/Graph store"
        }

        // Relationships
        user -> gateway "Issues requests / starts workflows"
        gateway -> epoptis "Emits signals/events (observed)"
        epoptis -> melissokomos "Provides telemetry window"
        melissokomos -> e3 "Issues decisions (DECISION.v1)"
        e3 -> epoptis "Writes execution outcomes (observed)"
        e3 -> cordis "Submits learnings via Adaptive Membrane"
        cordis -> e3 "Returns validated guidance via Membrane"
    }

    views {
        systemContext gepetto "context" {
            include *
            autolayout lr
            title "GepettoOS — System Context"
        }

        container gepetto "containers" {
            include *
            autolayout lr
            title "GepettoOS — Containers"
        }

        styles {
            element "Person" {
                shape Person
                background #08427B
                color #ffffff
            }
            element "Software System" {
                background #1168BD
                color #ffffff
            }
            element "Container" {
                background #438DD5
                color #ffffff
            }
        }
    }
}