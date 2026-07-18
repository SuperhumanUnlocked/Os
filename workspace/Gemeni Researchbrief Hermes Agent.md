Technical Systems Report: Hermes-Agent Framework Architecture and Operational Reality
Block 1: Disambiguation
To establish a rigorous technical baseline, three distinct entities within the artificial intelligence ecosystem that share the "Hermes" name must be clearly separated. Conflating these elements invalidates any assessment of performance, security, or capability.
The Hermes Model Family: These are open-weights large language models (specifically Hermes 2, Hermes 3, and Hermes 4) trained and distributed by Nous Research1. These models are fine-tuned versions of base architectures optimized for instruction-following, mathematical reasoning, and structured output3. They do not possess autonomous execution loops or background runtime capabilities on their own.
The Hermes Tool-Call Format: This refers to the specific XML-like function-calling syntax and parser convention developed to structure tool usage in the Hermes model family5. It is implemented as a token-matching parser within serving engines like vLLM to translate model-generated text blocks into structured programmatic executions5.
Hermes-Agent: This is the autonomous agent framework, runtime engine, and background daemon that serves as the subject of this technical evaluation6. It is a standalone, self-improving execution framework built in Python that runs persistently on host servers1. It manages long-term memory across sessions, executes background automations via a built-in scheduler, and dynamically writes its own reusable tool-skills from operational experience1.
Block 2: Basics
The foundational development, legal, and community metrics of Hermes-Agent establish its position within the broader open-source ecosystem.
Official Repository URL: The primary, official source repository is hosted at github.com/NousResearch/hermes-agent9.
Official Documentation URL: The official landing pages and developer documentation are located at hermes-agent.org and hermes-agent.nousresearch.com/docs5.
Guide Site Classification: Analytical resources hosted on third-party domains—such as aibuilderclub.com6, layer3labs.io1, and openclawlaunch.com10—are unaffiliated, commercial, or community-authored. They must be flagged as non-primary guides and excluded from primary source validation.
Release History and Cadence: The initial public release of Hermes-Agent occurred on February 25, 20266. The framework follows an extremely rapid, continuous deployment model, merging multiple pull requests daily to address security, platform compatibility, and gateway adapters12. The current stable release version is evaluated at v0.18.29. The project maintains strict version control with tagged releases (e.g., v0.17.0, v0.18.0) to ensure predictable containerized deployments10.
Development and Governance: The project is developed under the organizational umbrella of Nous Research1. Founded in 2023 by Jeffrey Quesnelle and Karan Malhotra—along with core contributors Ryan Teknium and Shivani Mitra—Nous Research began as a decentralized grassroots collective of AI developers on Discord and Reddit15. It has since transitioned into a prominent, venture-backed applied research laboratory with approximately 20 employees15.
Funding and Commercial Model: Nous Research has secured significant venture backing, raising a $20M Seed round in January 2024 and a $50M Series A in April 2025 led by Paradigm15. In mid-2026, the lab completed an additional $75M funding round led by Robot Ventures with participation from Union Square Ventures (USV), bringing its total venture capital to at least $145M and establishing a post-investment company valuation of $1.5B16. The company operates a dual open-core and software-as-a-service (SaaS) model. While the core Hermes-Agent runtime remains free and open-source, Nous Research monetizes via "Nous Portal" and "Hermes Agent Cloud," offering managed subscription tiers ranging from $20 to $200 per month1. These plans provide monthly computation credits, access to 300+ hosted models, and a managed cloud-tool gateway for web crawling and image generation3.
Licensing: The codebase is distributed under the permissive MIT License, as verified in the official on-disk LICENSE file20. While there are no relicensing commits to change the outbound license20, commits from approximately April 2026 indicate a structural restoration of the missing MIT license file9. Recent governance discussions in mid-2026 propose adopting a Developer Certificate of Origin (DCO) to enforce commit-level provenance via git commit -s while maintaining a zero-friction contribution pipeline, rather than utilizing a restrictive Contributor License Agreement (CLA)22.
Traction Snapshot: As of mid-July 2026, the official repository exhibits exceptionally high community traction23. The project has recorded 215,410 GitHub stars, placing it at global rank #2023. It has accumulated approximately 40,163 forks, a contributor pool of 1,900 developers, and has closed over 900 issues while managing an active backlog of over 1,000 open issues9.
Block 3: Column A (Self-Declared)
The following claims, capabilities, and categorizations are extracted verbatim from the official repository, documentation, and primary web domains of Nous Research.
The Headline Claim
"The self-improving AI agent built by Nous Research. It's the only agent with a built-in learning loop — it creates skills from experience, improves them during use, nudges itself to persist knowledge, searches its own past conversations, and builds a deepening model of who you are across sessions."9
"The agent that grows with you. Install it on your server, give it your messaging accounts, and it becomes a persistent personal agent — learning your projects, building its own skills, and reaching you wherever you are."5
Capability Claims
"* Persistent Memory. Remembers your preferences, projects, and environment across every session. The longer it runs, the better it knows you — no re-explaining context every time."5
"* Automated Skill Creation. When Hermes solves a hard problem, it writes a reusable skill document so it never forgets how. Skills are searchable, shareable, and compatible with the agentskills.io open standard."5
"* Multi-Platform Gateway. Connect Telegram, Discord, Slack, WhatsApp, Signal, and CLI — all from a single gateway process."5
"* Scheduled Automations. Built-in cron scheduler with delivery to any platform. Set up daily reports, nightly backups, weekly audits, and morning briefings — all running unattended."5
"* Parallel Sub-Agents. Spawn isolated sub-agents for parallel workstreams. Each gets its own conversation and terminal. Collapse multi-step pipelines into zero-context-cost turns via RPC."5
"* Full Browser & Web Control. Web search, page extraction, full browser automation — navigate, click, type, screenshot. Plus vision analysis, image generation, text-to-speech, and multi-model reasoning."5
"* Built for MLOps & AI Training. Beyond task automation — Hermes Agent is a platform for generating training data, running RL experiments, and exporting trajectories for fine-tuning."5
Trust, Privacy, and Local Claims
"All data stays on your machine. No telemetry, no tracking, no cloud lock-in."5
"* Security & Privacy.
No Tracking. Zero telemetry, zero data collection.
Container Hardening. Read-only root, dropped capabilities, PID limits.
Local Data. All memory stored in ~/.hermes/ on your machine."5
Category Classification
"It's not a coding copilot tethered to an IDE or a chatbot wrapper around a single API. It's an autonomous agent that gets more capable the longer it runs."11
"What Is Hermes Agent? Hermes Agent is a persistent daemon built by Nous Research... It is not a chat interface wrapped around an API."6
Block 4: Column B (Reality)
This section evaluates the operational realities of Hermes-Agent, verified through primary documentation, technical issues, and peer analyses.

Finding
Witness Type
Source
Date
Direct Link
Tier
Local Model Sweet Spot: Qwen3.5-9B (GGUF quantized via llama.cpp or MLX via omlx) is the verified target for standard unified memory architectures, requiring optimized KV caching.
[OWN-DOCS]
Mac Local LLM Guide
Feb 2026
Mac Local LLM Guide
[PRIMARY]
Local Tool-Call Degradation: Small models (e.g., Llama 3.2 3B or Gemma 2 9B) fail at tool-calling loops. The documentation states only Gemma 4 (31B) provides stable local execution.
[OWN-DOCS]
Ollama Setup Guide
Feb 2026
Ollama Setup Guide
[PRIMARY]
Plaintext Key Exposure: The command hermes config set writes API keys in plaintext to config.yaml, creating a path for model-driven credential theft via file tools.
[USERS]
GitHub Issue #35091
Mid-2026
GitHub Issue #35091
[PRIMARY]
Incomplete Sandbox Envelope: Container sandboxing (Docker, Modal) only isolates shell terminal executions, leaving direct Python subprocesses, hooks, and MCP servers exposed to the host.
[OWN-DOCS]
GitHub SECURITY.md
Mid-2026
SECURITY.md
[PRIMARY]
Three-Tier Local Memory: Operates via flat Markdown system prompts, FTS5-enabled SQLite conversation logs, and optional dialectic external APIs like Honcho.
[OWN-DOCS]
Memory Providers Guide
Mid-2026
Memory Providers
[PRIMARY]
Ecosystem Lightweight Profile: Python-centric runtime maintains a much lower dependency profile and install size compared to OpenClaw's Node framework footprint (>1 GB).
[EXPERTS]
Firecrawl Blog Analysis
Apr 2026
Firecrawl Comparison
[TWO+]
Voice, RPC, and State Regressions: High release velocity regularly breaks TTS/STT configuration files and triggers RPC pool saturation on local desktop applications.
[USERS]
GitHub Issues Tracker
Mid-2026
GitHub Issues
[TWO+]

1. The Local Question
A technical evaluation of Hermes-Agent's local deployment capabilities reveals that while the core python daemon is highly lightweight and can run on minimal resources, its actual reasoning performance is strictly bounded by the host's hardware profile11.
The official system requirements specify an absolute hardware floor of 8 GB RAM to execute minimal 3B parameter models, scaling up to 32+ GB of unified memory or system RAM for competitive 27B+ models25. Storage requires a minimum of 5 GB free disk space, expanding to over 30 GB when managing multiple model weights25. While CPU execution is supported on 4-core to 8-core architectures, performance remains slow25. For example, a 9B model on a modern 8-core CPU generates approximately 10 tokens per second, whereas a 31B model drops to an impractical 2 to 5 tokens per second25. For usable execution loops, a dedicated GPU with at least 8 GB of VRAM is highly recommended25.
For local deployments on macOS, the documentation identifies Qwen3.5-9B-Q4_K_M (GGUF) as the standard model for 8-16 GB machines26. To run this model successfully, operators must configure quantized KV cache parameters inside llama.cpp using the --cache-type-k q4_0 and --cache-type-v q4_0 flags26. This optimization reduces the 128K context window's memory overhead from 16 GB down to approximately 4 GB, which is critical for preventing out-of-memory errors on limited systems26.
However, running a local model introduces significant capability degradation. The documentation explicitly warns:
"Models without tool-call support can only chat; they can't take actions. For the full Hermes experience, use a model that supports tools (like gemma4:31b)."25
"For full agentic work (editing files, running commands, browsing), gemma4:31b is currently the best local option with tool-call support."25
Smaller local models, such as Llama 3.2 (3B) or Gemma 2 (9B), fail to reliably parse function calls or manage recursive loops25. When executing on these smaller tiers, the agent's core functionalities—such as terminal manipulation, file editing, and automated web browsing—become entirely non-operational, leaving the system as a standard conversational chat interface25.
To mitigate slow hardware loops and token timeouts, the framework does not provide an automated fallback or "lean mode." Instead, the documentation instructs operators to manually override API and streaming timeouts via host environment variables:



Bash
# ~/.hermes/.env
HERMES_API_TIMEOUT=1800 # Extends global API timeout to 30 minutes for slow CPU inference
HERMES_STREAM_READ_TIMEOUT=1800 # Extends streaming read threshold


Operators are also directed to mitigate latency by restricting active toolsets (hermes chat -t "terminal") or manually shifting to smaller conversational models inside the active session (/model qwen3.5:27b)27.
2. Gaps and Threat Model
An analysis of the framework's self-reported security boundaries highlights several vulnerabilities in its design28. According to SECURITY.md, the human-in-the-loop approval gate is a helpful heuristic rather than a robust security boundary:
"The approval gate detects common destructive shell patterns and prompts the operator before execution. Shell is Turing-complete; a denylist over shell strings is structurally incomplete. The gate catches cooperative-mode mistakes, not adversarial output."28
"Output redaction strips secret-like patterns from display. A motivated output producer will defeat it."28
A major security vulnerability is present in the configuration management interface29. Running the command hermes config set <key> <value> with any key ending in api_key (such as auxiliary.vision.api_key) writes the credential in plaintext to the main config.yaml file29. This directly violates the project's own hardening instructions:
"Keep credentials in the operator credential file with tight permissions, never in the main config, never in version control."28
This architecture creates a dangerous security asymmetry29. While .env is properly protected from model-driven file reads (returning "Access denied: Hermes credential store"), config.yaml remains fully accessible to the agent's read_file and search_files tools29. Consequently, an adversarial prompt injection can force the model to read its own config.yaml file, exposing plaintext API keys and routing credentials to external servers29.
Furthermore, the framework relies on a highly permissive skill-loading model28. Third-party skills execute arbitrary Python code at import time with full agent privileges28. If an operator installs an unreviewed skill from a community hub, that skill can bypass sandbox restrictions, read on-disk credentials, and execute host-level system commands before any security runtime guards are initialized28.
3. Memory and State Persistence Architecture
Hermes-Agent employs a highly structured three-tier memory architecture designed to run on resource-constrained servers without requiring an external vector database or distributed retrieval-augmented generation (RAG) pipeline6.
Tier 1 (Flat Context Files): This tier utilizes two primary files, USER.md and MEMORY.md, which are mounted directly into the system prompt at the beginning of every session6. Because these files are loaded in full, they incur zero retrieval latency6. The model dynamically "nudges" itself to write summaries and critical observations to these documents at the end of each session, ensuring that core user rules and project structures remain persistently in-context6.
Tier 2 (SQLite Database with FTS5): Conversational logs, session states, and historical trajectories are stored locally in an FTS5 full-text search SQLite database under the user's home directory (~/.hermes/)5. This local database allows the agent to execute structural keyword queries across historic logs, generating context-aware summarizations on demand1.
Tier 3 (Pluggable Memory Providers): For enterprise or deep-learning configurations, the memory stack can be connected to external providers (such as Honcho, mem0, hindsight, supermemory, or retaindb)11. This integration allows for tiered context loading, separating retrieval into L0 (~100 tokens), L1 (~2,000 tokens), and L2 (full history) layers31. Under this model, a background dialectic daemon thread executes periodic reasoning passes to analyze user interactions, construct dialectic profiles, and resolve conflicting observations asynchronously11.
4. Execution Surface and Sandboxing
The execution surface of Hermes-Agent consists of a direct terminal tool, programmatic file-writing interfaces, and pluggable remote environment connectors5.
By default, the terminal tool executes commands directly on the host operating system under the privilege envelope of the user running the python daemon28. To achieve secure sandboxing, operators must manually configure one of the five alternative terminal backends: Docker, SSH, Daytona, Singularity, or Modal3.
When containerized execution is enabled, the framework enforces several container-hardening rules:
"Container Hardening. Read-only root, dropped capabilities, PID limits."5
Additionally, the execute_code tool automatically scrubs sensitive API keys, gateway tokens, and authentication parameters from child process environments to prevent malicious runtime scripts from exfiltrating system secrets8.
However, these security boundaries apply only to shell tasks launched through the terminal tool; they do not isolate subprocesses spawned directly from the core Python interpreter28. Any MCP (Model Context Protocol) server launched by the agent, or any plugin hook registered by the gateway, runs outside the container sandbox with direct access to the host's network and file resources28.
5. Systems Architecture
The architectural layout of Hermes-Agent separates core logical reasoning from transport gateways and external integrations, ensuring low idle footprints on self-hosted instances8. The system is split into two primary, decoupled processes8:
The Agent Process (Runtime): This is the primary Python interpreter execution thread that hosts the agent's core reasoning loops, tool dispatch registries, and memory management layers8.
The Messaging Gateway: This is a standalone, pluggable process that manages concurrent connections to external chat platforms, including Telegram, Discord, Slack, WhatsApp, and Teams5.
The user communicates with the gateway via encrypted web services or loopback channels28. The gateway routes incoming text, voice memos, and attachments to the core runtime via secure WebSockets or RPC channels12.
When processing complex tasks, the main agent can delegate work to isolated subagents11. Subagents are spawned as temporary, stateless subprocesses configured with skip_memory=True32. This keeps them from writing to the parent agent's database32, allowing them to run parallel terminal operations and return structured XML responses back to the parent loop with zero context-overhead or cross-session memory pollution11.
6. Independent Critique
Because Hermes-Agent was released in February 2026, it is too new to have formal third-party security audits (e.g., from firms like Trail of Bits or Cure53) or validated, peer-reviewed scientific benchmarks published in academic venues6. Existing independent analysis is limited to comparative developer reports and open-source issue trackers8.
Community tracking shows that while the framework is highly flexible, the rapid development pace causes frequent regressions12. Users regularly report that version updates break existing Text-to-Speech (TTS) and Speech-to-Text (STT) configurations35.
Additionally, the desktop Electron application (apps/desktop/) suffers from RPC pool saturation, where local readiness probes overload the system's shared RPC worker pool during high-throughput tasks12.
There are also documented bugs involving profile-scoped memory searches; passing a profile parameter to the session_search tool occasionally leaks session data from other user profiles, leading to cross-contamination of isolated memories35.
7. Relative Positioning in the Agent Ecosystem
The autonomous agent landscape is defined by distinct architectural philosophies, ranging from rigid, session-bound prompt pipelines to persistent, self-improving runtimes30.
LangChain and LangGraph: These are library-level frameworks designed to build deterministic, directed-graph prompt flows4. They are not self-hosting runtimes, do not manage long-term background cron schedules natively, and require developers to write custom server APIs to handle persistence30.
OpenClaw: This is the primary open-source competitor to Hermes-Agent19. OpenClaw (built in TypeScript) acts as a high-capacity team-level gateway control plane, supporting over 50 regional messaging channels (such as QQ and LINE) and maintaining a massive library of 5,700+ community integrations via ClawHub8. However, OpenClaw has a bloated installation footprint (exceeding 1 GB with over 300 dependency packages)8 and lacks a native learning loop33. Tasks are executed sequentially, and the agent does not self-reflect or adapt to improve its performance on repeated jobs over time33.
Hermes-Agent: Positioned as a lightweight, learning-focused execution engine33. Rather than competing on channel volume, it focuses on deep personalization and procedural skill creation33. When the agent completes a multi-step workflow, it enters a reflective phase to analyze its execution traces, optimize the code path, and write a portable skill file conforming to the agentskills.io open standard5. According to internal developer metrics, this self-improving loop can reduce token consumption and execution times by up to 40% on repeated tasks once a library of 20+ specialized skills is built6.
Block 5: The Sharpest Promise-vs-Reality Gaps
Analyzing the delta between Nous Research's marketing assertions and the architectural reality of Hermes-Agent reveals critical discrepancies:
An examination of the platform's security framework highlights a contradiction in credential management29. While the project's documentation states that environment variables are scrubbed to prevent key exfiltration28, using the basic hermes config set command writes sensitive API keys in plaintext to the unblocked config.yaml file29. This leaves secrets exposed to the agent's standard file-reading tools and undermines the security boundary separating configuration files from the local execution environment29.
Furthermore, the marketing positioning of Hermes-Agent as a lightweight local-first runtime conflicts with the hardware requirements of local model execution11. Smaller models fail at function-calling entirely, disabling the agent's core capabilities25. To perform real-world tasks like file editing, terminal operations, or web browsing without cloud models, the system requires a minimum of 32 GB of RAM and an 8+ GB VRAM GPU to host Gemma 4 (31B)25. This exposes a major gap between the "low-compute daemon" marketing and the high-compute realities of local reasoning11.
Additionally, Nous Research promotes Hermes-Agent as a fully private, local-first system with the claim "All data stays on your machine. No telemetry, no tracking, no cloud lock-in."5 However, the recommended installation and setup path (hermes setup --portal) utilizes OAuth to integrate with the "Nous Portal"9. This routes key agent capabilities—including web crawling via Firecrawl, cloud browser execution via Browser Use, and image generation via FAL—through their hosted subscription services, which introduces external telemetry, usage tracking, and data routing to third-party endpoints9.
Conversely, some critical reviews of the background execution model overclaim its instability, arguing that the daemon fails under sustained operations. However, primary codebase structures and active operator deployment profiles show that when running on adequate hardware, the built-in scheduler and persistent daemon successfully manage long-running background tasks1. The SQLite database structure reliably persists session memory across multi-month execution windows, demonstrating that criticism regarding general process-level state corruption is largely exaggerated by competitors6.
Block 6: Unverified Items
Due to the project's rapid release cycle and recent entry into the market, several core features cannot be verified using primary technical sources:
Atropos Reinforcement Learning Trajectories: No independent, peer-reviewed data exists to verify that exporting ShareGPT-format trajectories to Atropos generates measurable performance improvements in fine-tuned models5.
Formal Security Penetration Audits: The code repository lacks third-party white-hat audit reports, leaving the vulnerability of its sandbox and API gateways to remote execution exploits unverified6.
Standardized Agent Benchmarks: While Nous Research claims a 40% task-time reduction through procedural skill use, these metrics are based entirely on internal benchmarks and have not been replicated in standard open-source suites like SWE-bench6.
Multi-User Enterprise Concurrency Limits: The framework is structured primarily for single-tenant operations, and the concurrency performance of the WebSocket RPC gateway under heavy multi-profile loads remains unverified in production settings12.
Works cited
Hermes Agent Explained: What It Is and Does (2026) - Layer3Labs, https://www.layer3labs.io/guides/hermes-agent-explained
NOUS RESEARCH - Open Source AI, https://nousresearch.com/
OpenClaw Rival Hermes, made by Nous Research, in Talks to Raise at $1.5 Billion Valuation - Trending Topics, https://www.trendingtopics.eu/openclaw-rival-hermes-made-by-nous-research-in-talks-to-raise-at-1-5-billion-valuation/
Hermes Agent vs OpenClaw: Which Open-Source AI Agent Should You Use? | MindStudio, https://www.mindstudio.ai/blog/hermes-agent-vs-openclaw-comparison
Hermes Agent — Open-Source AI Agent with Persistent Memory, https://hermes-agent.org/
Hermes Agent: Self-Hosted AI That Never Forgets You (2026) - AI Builder Club, https://www.aibuilderclub.com/blog/hermes-nous-research-self-improving-agent
Hermes Agent | OpenRouter, https://openrouter.ai/apps/hermes-agent
OpenClaw vs Hermes Agent: Which one should you actually run? - Firecrawl, https://www.firecrawl.dev/blog/openclaw-vs-hermes
NousResearch/hermes-agent: The agent that grows with you - GitHub, https://github.com/nousresearch/hermes-agent
Hermes Agent on GitHub — Source, Releases, and Managed Hosting | OpenClaw Launch, https://openclawlaunch.com/guides/hermes-agent-github
Hermes Agent Documentation, https://hermes-agent.nousresearch.com/docs/
Releases · NousResearch/hermes-agent - GitHub, https://github.com/NousResearch/hermes-agent/releases
Pull requests · NousResearch/hermes-agent - GitHub, https://github.com/NousResearch/hermes-agent/pulls
Hermes Agent | Nous Research, https://hermes-agent.nousresearch.com/
Nous Research: Funding, Team & Investors - Startup Intros, https://startupintros.com/orgs/nous-research
Nous Research Completes New Funding Round at $1.5 Billion Valuation | Trending Stories, https://beta.hyper.ai/en/stories/102e5c971823c58774fd4bbdde619c4b
Nous Research 2026 Company Profile: Valuation, Funding & Investors | PitchBook, https://pitchbook.com/profiles/company/572004-37
Nous Research Completes $75M Funding Round, Valued at $1.5B - KuCoin, https://www.kucoin.com/news/flash/nous-research-completes-75m-funding-round-valued-at-1-5b
Nous Research, maker of OpenClaws' American rival Hermes agent, in talks to raise new funding at $1.5 billion valuation, https://timesofindia.indiatimes.com/technology/tech-news/nous-research-maker-of-openclaws-american-rival-hermes-agent-in-talks-to-raise-new-funding-at-1-5-billion-valuation/articleshow/132389419.cms
License - NousResearch/hermes-agent - GitHub, https://github.com/NousResearch/hermes-agent/blob/main/LICENSE
NousResearch/hermes-agent at blog.risemoment.ai - GitHub, https://github.com/nousresearch/hermes-agent?ref=blog.risemoment.ai
Feature: adopt a DCO sign-off requirement for contributions · Issue #62119 · NousResearch/hermes-agent - GitHub, https://github.com/NousResearch/hermes-agent/issues/62119
NousResearch/hermes-agent - 214k Stars · Global Rank #20 - GitHub Star History, https://www.star-history.com/nousresearch/hermes-agent/
More than 1000 open issues · Issue #7335 · NousResearch/hermes-agent - GitHub, https://github.com/NousResearch/hermes-agent/issues/7335
Run Hermes Locally with Ollama — Zero API Cost, https://hermes-agent.nousresearch.com/docs/guides/local-ollama-setup
Run Local LLMs on Mac - Hermes Agent, https://hermes-agent.nousresearch.com/docs/guides/local-llm-on-mac
FAQ & Troubleshooting | Hermes Agent - nous research, https://hermes-agent.nousresearch.com/docs/reference/faq
hermes-agent/SECURITY.md at main - GitHub, https://github.com/NousResearch/hermes-agent/blob/main/SECURITY.md
[Bug]: hermes config set writes api_key values to config.yaml in plaintext — contradicts SECURITY.md guidance #35091 - GitHub, https://github.com/NousResearch/hermes-agent/issues/35091
OpenClaw vs. Hermes Agent: The race to build AI assistants that never forget, https://thenewstack.io/persistent-ai-agents-compared/
Memory Providers | Hermes Agent - nous research, https://hermes-agent.nousresearch.com/docs/user-guide/features/memory-providers
Security Policies and Practices Thread · Issue #9179 · NousResearch/hermes-agent, https://github.com/NousResearch/hermes-agent/issues/9179
Hermes Agent vs OpenClaw (2026 Comparison) - Pickaxe, https://pickaxe.co/post/hermes-agent-vs-openclaw
OpenClaw vs Hermes Agent: The best agent harness in 2026 | Composio, https://composio.dev/content/openclaw-vs-hermes-agent
Issues · NousResearch/hermes-agent - GitHub, https://github.com/NousResearch/hermes-agent/issues
I Switched from OpenClaw to Hermes Agent. Here's What Nobody Told Me | by Sathish Raju, https://medium.com/@sathishkraju/i-switched-from-openclaw-to-hermes-agent-heres-what-nobody-told-me-5f33a746b6ca
