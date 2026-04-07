## INTRO (~30s)

### Series Opening (recurring, every episode, ~10s)

"Intelligence, the final frontier.

These are the field reports from Project Gepetto. A continuing mission to explore what emerges between human intuition and machine reasoning — and to boldly build what no single intelligence could create alone."

*Runs every episode. Word-for-word. The ritual that places the viewer in the universe.*

### Gepetto's Log — Entry Three (~15-20s)

"Log. Entry 3. Mission status: Reassessment.

From the beginning, the mission was to reduce dependency on cloud AI. Before I build further — I need to understand what this system actually rests on.

Objective: map the full process."


## I. WHAT I BUILT — "It Works" (~4-5 min)

> The NIVIDIA DGX Spark works. We proved that. But building with it, that’s a different experiment. Let me show you what almost nobody benchmarks.

### OLD Workbench

This is what the system looked like before the cleanup. Three windows. Two services that need to start manually. And a UI that doesn't load until the FileAccess Service is up.”

**\[Du startest den File Service. Dann den Router Service.\]**

"Access Service. Router. Nothing complicated — but manual, every single time."

**\[Refresh. UI kommt hoch. Drei grüne Statusleuchten.\]**

**\[Chat mit DeepSeek via Ollama. Ein paar Interaktionen.\]**

"The chat works. DeepSeek responds through Ollama.

**\[Kurzer Schwenk auf Pending Tab und Ops Tab.\]**

But Gepetto’s Workbench aims to be much more than a chat. A file access approval workflow — every read request goes through explicit permission. And an operations tab for directory access and session permissions.

**\[Claude via MCP greift auf Access Service zu.\]**

Claude can access files in several ways. None of them solved my problem. The platform's own file tools eat tokens from an already limited budget. External MCP servers run third-party code. We disabled automatic updates — but that means no patches, no fixes either. You trade one risk for another. So I built my own. The Gepetto File Service.

**\[Beat.\]**

It worked. But the start process was clumsy. Parts of the Access Service were scattered across places where they didn't logically belong. And the biggest limitation: I couldn't switch between runtimes from the UI. Ollama, vLLM, TensorRT — they all work differently. And the Workbench couldn't talk to any of them interchangeably.


## Part 1: One-Click Start — Control (~20s)

"That needed fixing. So I fixed it."

**\[Desktop. Starticon sichtbar.\]**

"One click."

**\[Klick. PowerShell öffnet sich. Startsequenz. Drei Fenster: Caddy, Access Service, Router Service. Services fahren hoch. Browser öffnet automatisch. UI erscheint.\]**

"One entry point."

**\[UI: Gepetto Workbench. Zwei Statusleuchten rechts oben — grün.\]**

"Router. Access. Healthy."


## Part 2: The New Structure — Decision (~30s)

**\[UI Übersicht: Drei Main Tabs — Chat, Governance, Runtime Launch.\]**

"The Workbench now has three areas. Chat, Governance, Runtime Launch."

**\[Chat Tab. Zwei Subtabs: Ollama aktiv, Spark Runtimes.\]**

**\[Klick auf Ollama Dropdown — verfügbare Modelle sichtbar.\]**

"Ollama is always available. It manages its own configuration."

**\[Klick auf Spark Runtimes Tab. "No runtime active".\]**

"Spark Runtimes need to be launched explicitly. Which brings us to the control room."

**\[Kurzer Klick auf Governance Tab.\]**

"Governance moved here. Approvals, directory permissions, session control. Same workflow as before — just in the right place now."


## Part 3: Runtime Launch — Energy (~60-90s)

**\[Klick auf Runtime Launch Tab. Drei Fenster: Ollama, vLLM, TensorRT.\]**

"This is not just a chat window. It's a runtime control layer."

**\[vLLM: Offline. Low Level Parameters Dropdown öffnen.\]**

"These parameters define how aggressively the model occupies memory and context."

**\[Parameter sichtbar: KV Cache Budget, KV Cache Dtype, Max Context. Cursor pausiert kurz.\]**

"This is where things can go wrong."

**\[Kurz TensorRT zeigen — ähnliche Struktur, leicht andere Parameter: Max Batch Size.\]**

"TensorRT has a similar structure. Slightly different parameters. Same principle — you decide how the hardware is allocated."

**\[TensorRT: Modell-Dropdown öffnen. Llama-4 Scout 17B MoE auswählen. Start Button.\]**

**\[Startmeldungen. Statusleuchte blinkt Orange. Healthchecks zählen hoch.\]**

**\[NVIDIA Dashboard parallel — Memory steigt.\]**

As soon as the runtime starts, the memory footprint ramps up. The model is occupying the machine.

**\[Zeitraffer: Warming Up → Status grün. Llama-4 Scout active.\]**


## Part 4: The Payoff — Proof (~30s)

**\[Wechsel zu Chat Tab → Spark Runtimes. Grüne Statusleuchte. Modellname sichtbar.\]**

"Same Workbench. Different engine underneath."

**\[Kurze Chat-Demo mit Llama-4 Scout.\]**

"That's the flexibility the old system couldn't offer."


## Part 5: Clean Shutdown (~15s)

**\[Zurück zu Runtime Launch. Stop Button für TensorRT.\]**

**\[NVIDIA Dashboard parallel — Memory fällt dramatisch.\]**

"Cloud AI never gives you this moment."


## Part 6: Bridge to Section II (~15s)

**\[Beat. Ruhiger.\]**

I know how the local infrastructure behaves because I can observe it directly. But development in this project doesn't happen only on this machine. A large part of the thinking and coding process still involves cloud models. So let me walk you through how that process actually works — and where the dependencies sit.”


# PART II. The Real Workflow


## Movement A — The Inverted Developer (~60-90s)

**\[Gepetto am Schreibtisch. Kein Screen Recording — direkt in die Kamera oder Bild-im-Bild.\]**

"The classical approach to writing software is to start with code. Developers think in syntax. Editors like VS Code — or AI-assisted ones like Cursor — are their native environment. An idea shows up, fingers translate it into functions and classes. Millions of people build great things this way.

My path is inverted.

I don't start with code. I start with context — how things connect, what breaks when something moves. I can't write the syntax that makes it real.

**\[Kurze Pause. Leichtes Grinsen.\]**

So my development process is AI-mediated. The AI helps translate my architectural thinking into executable code.

**\[Beat.\]**

And once your thinking depends on that mediation, the mediator becomes part of the architecture."

**\[Grafik 1 — Cognitive Topology erscheint.\]**

One human, two — sometimes three — AI partners and one bottleneck: me.


# Section II, Face 1: Ephemerality — "It Disappears"


> No AI partner remembers yesterday's session. Every conversation starts at almost zero.

> You can minimize that with a structured frame. We use a [Master.md](http://master.md/) — similar to [CLAUDE.md](http://claude.md/) in Claude Code, but tool-agnostic. The concepts are modular — sized so only what's relevant needs to be loaded.

> But of course sessions still break mid-flow.

> Your continuity depends on a context window you don't control.


# Section II, Face 2: Fragmentation — "It Falls Apart"

> ChatGPT, Claude, Gemini — none of them talk to each other. Right now, that's by design. Everything routes through me. But I'm not just carrying messages — I'm filtering and questioning every output before it moves forward. Without a filter between them, they'd reinforce each other's blind spots.

> Fragmentation is a cost. But it also forces perspectives to collide. That's where the system evolves."


# Section II, Face 3: Variability — "It Shifts Under You" (Revised v2)

> Ephemerality you can architect around. Fragmentation you can manage through discipline. Variability is different. You can't prepare for something you can't predict.

> Last year, I had a stable system. I’d worked with my two main AI partners ChatGPT and Claude for months. Then, within three weeks, both shifted due to upstream model changes. Business priorities realigning infrastructure underneath active work.

> Claude became inconsistent: shallow reasoning, higher implementation variance. ChatGPT spiked in quality for a few days, then regressed. Weeks of reduced output. Significant rework. A forced switch to my backup partner Gemeni I hadn't integrated deeply enough to trust.

> Quality isn’t plannable. Agendas aren’t transparent. That’s baseline. But the Collapse doubled the overhead. Every session now starts with a more expensive question: is this a good day or a shallow one?


# Section II, Face 4: Exposure — "It Sees Everything"

> "The first three faces are things you can feel. This one is different. It's structural. And most of the time, invisible.

> Every prompt I send passes through infrastructure I don't control. Code on GitHub. Planning in Notion. Strategy in ChatGPT. Implementation in Claude.

> That's the topology. And in that topology, information flows outward by default. Inward only when I actively pull.

> I don't know what happens to my reasoning after a session ends. The asymmetry is structural. The systems simply aren't built for that kind of transparency.

> That's not a privacy preference. That's a sovereignty gap."


# Section III: What Question Emerged

> "I reorganized the Workbench. But it still doesn't remember.

> Persistent memory was on the roadmap. So was local filesystem access. That part was clear. But the moment you give local models real capabilities — reading files, carrying state — you realize how passive they are without coordination. They generate text, but they don't act. That forced a shift in how I think about the system.

> I'd been thinking in building blocks — file service, database, API. I'd planned an orchestrator to connect them. But I underestimated what that layer really is. It's not routing traffic. It's coordination intelligence — deciding what flows where and under which rules. And that's where I hit my own limit. What almost nobody benchmarks is this coordination cost. Throughput isn't enough. I need to understand how AI actually works — not the interface, but the mechanics underneath. The system needs to grow. So does my understanding. So I went back to fundamentals.

