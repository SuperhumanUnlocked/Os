workspace "GepettoOS v1 Blueprint" "Planned reference model from WP1–WP4" {

    model {
        person "User" as user "Human operator"

        softwareSystem "GepettoOS" as geppetto "Hybrid intelligence runtime" {
            container "Security Gateway" as c_gateway "Validates and brokers requests" "Python 3.11"
            container "Epoptis" as c_epoptis "Observation layer (signals/events, append-only)" "Collectors + DuckDB"
            container "Melissokomos" as c_melis "Decision fabric (policies, explanations)" "Policy Engine"
            container "E³" as c_e3 "Executor/optimizer (QMI, provenance)" "Executors"
            container "CORDIS" as c_cordis "Epistemic memory (validated knowledge)" "Graph/DB"
            container "Launcher" as c_launcher "Entry launcher for secure startup" "Batch/Pwsh"

            user -> c_launcher "starts"
            c_launcher -> c_gateway "boots and hands off"

            c_gateway -> c_epoptis "emits signals/events"
            c_epoptis -> c_melis "feeds observations"
            c_melis -> c_e3 "issues decisions (WHAT)"
            c_e3 -> c_epoptis "reports outcomes (events)"
            c_e3 -> c_cordis "submits learnings via membrane"
            c_cordis -> c_e3 "returns validated guidance via membrane"
        }

        // Component detail (representative)
        component c_launcher "GepettoOS.Start.Launcher" "Primary launcher script" "Batch" {
        }
        component c_gateway "GepettoOS.SecurityGateway" "Broker and validator" "Python" {
        }
        component c_melis "GepettoOS.Policy.Throttle" "Adaptive throttle policy v1" "YAML" {
        }
    }

    views {
        systemContext geppetto {
            include user
            include geppetto
            autolayout lr
        }

        container geppetto {
            include *
            autolayout lr
        }

        dynamic "Throttle Pilot" {
            user -> c_launcher "start"
            c_launcher -> c_gateway "init"
            c_gateway -> c_epoptis "emit: request.rate, error.rate_1m, latency.p95_ms"
            c_epoptis -> c_melis "windowed metrics"
            c_melis -> c_e3 "Decision: apply_throttle(120/min, 5m)"
            c_e3 -> c_epoptis "Execution event: success, QMI"
            autolayout lr
        }

        styles {
            element "Person" { shape person; }
            element "Container" { background #0e5; color #fff; }
            element "Software System" { background #065; color #fff; }
            element "Component" { background #333; color #eee; }
            relationship { routing orthogonal; }
        }
    }
}
