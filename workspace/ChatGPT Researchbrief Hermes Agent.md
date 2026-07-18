## Researchbrief — Hermes Agent / Nous Research

**Kurzurteil:** Hermes Agent ist für EP7 tatsächlich interessanter als „noch ein weiteres Tool“, weil es am nächsten an deine Gepetto-Fragen heranrückt: dauerhafte Memory, Skill-Erzeugung, Selbstverbesserung, Multi-Surface-Agent, Tool-Governance, Sandbox-Backends. Gleichzeitig ist es ein extrem junges, schnell wachsendes Projekt mit sehr großen Claims. Ich würde Hermes deshalb entweder als eigenes Video behandeln oder am Ende von EP7 als „next field report“ anteasern. Als fünfter Act in derselben Folge könnte es die Struktur überladen.

---

## 1. Identität, Homepage, GitHub

**Offizielle Homepage:** Hermes Agent von Nous Research steht unter `hermes-agent.nousresearch.com`. Die Seite nennt es „The Agent That Grows With You“, Open Source, MIT License, mit Desktop-App für macOS, Windows und Linux sowie Terminal-Installation. ([Hermes Agent][1])

**GitHub:** Das offizielle Repo ist `NousResearch/hermes-agent`. Das README beschreibt Hermes als „self-improving AI agent built by Nous Research“ mit eingebautem Learning Loop: es erstellt Skills aus Erfahrung, verbessert sie während der Nutzung, speichert Wissen, durchsucht vergangene Gespräche und baut über Sessions hinweg ein Modell des Nutzers auf. ([GitHub][2])

**Stand / Hype-Zahlen:** GitHub zeigt aktuell etwa **215k Stars**, **40.1k Forks** und **21 Releases**, mit `Hermes Agent v0.18.2 (2026.7.7.2)` als aktuellem Release vom 8. Juli 2026. Diese Zahlen sollten im Video nur mit sichtbarem Aufnahmedatum gezeigt werden, weil sie offensichtlich schnell driften. ([GitHub][2])

**Seit wann:** Aus den GitHub-Releases lässt sich mindestens eine öffentliche Release-Historie bis **v0.13.0 am 7. Mai 2026** belegen; die Release-Seite zeigt danach v0.14.0 am 16. Mai, v0.15.0 am 28. Mai, v0.16.0 am 5. Juni, v0.17.0 am 19. Juni und v0.18.x Anfang Juli. ([GitHub][3]) Ich habe in den offiziellen Quellen noch keinen eindeutigen „initial launch date“-Satz gefunden. Externe Artikel sprechen schon ab April 2026 über Hermes, aber für On-Screen würde ich vorerst sagen: **“publicly visible by spring 2026; tagged releases visible from May 2026.”**

**Wer entwickelt es:** Offiziell: Nous Research. Die Homepage und Docs sagen „Built by Nous Research“, und das GitHub-Repo trägt ebenfalls „Built by Nous Research“. ([Hermes Agent][4]) Nous Research beschreibt sich selbst als open-source AI lab / company mit Fokus auf offene Sprachmodelle und dezentrale Trainingsinfrastruktur. ([NOUS RESEARCH][5])

---

## 2. Selbstdeklarierte Hauptfeatures

### 2.1 “Grows with you” / Learning Loop

Der zentrale Claim ist der eingebaute Learning Loop: Hermes erstellt Skills aus Erfahrung, verbessert sie während der Nutzung, persistiert Wissen, sucht frühere Conversations und baut ein tieferes Modell des Users über Sessions hinweg. ([GitHub][2])

**Video-taugliche Formulierung:**

> Hermes is not selling a better chat interface. It is selling continuity: memory, skills and self-improvement across sessions.

Später im Script noch ohne die „not X“-Form umbauen.

### 2.2 Persistent Memory

Die Memory-Doku ist konkreter als bei vielen anderen Tools. Hermes speichert zwei Dateien: `MEMORY.md` für Agent Notes und `USER.md` für User Profile. Beide liegen unter `~/.hermes/memories/`, werden am Sessionstart als Snapshot in den System Prompt injiziert und haben harte Zeichenlimits: 2.200 Zeichen für Memory, 1.375 für User Profile. ([Hermes Agent][6])

Die Doku sagt auch: Memory ist bewusst begrenzt, auto-compacted nicht stillschweigend, und bei Overflow gibt das Tool einen Fehler zurück, damit der Agent aktiv konsolidieren oder löschen muss. ([Hermes Agent][6])

**Stark:** Das ist viel näher an Gepetto als klassische Vektor-RAG-Memory. Es ist klein, explizit, injiziert, begrenzt und wird aktiv kuratiert.

**Offene Grenze:** Es ist trotzdem System-Prompt-Memory, nicht automatisch eine kausale, versionierte, konfliktauflösende Wahrheitsschicht.

### 2.3 Session Search

Neben der kompakten Memory gibt es Session Search: Alle CLI- und Messaging-Sessions werden in SQLite gespeichert, mit FTS5 Full-Text Search. Die Doku trennt Memory und Session Search sauber: Memory ist für kritische Fakten im Kontext, Session Search für konkrete vergangene Conversations. ([Hermes Agent][6])

**Das ist ein guter positiver Befund:** Hermes unterscheidet zwischen „immer im Prompt“ und „bei Bedarf aus der Vergangenheit suchen“. Das ist deutlich erwachsener als „wir werfen alles in Memory“.

### 2.4 Skills System

Skills sind on-demand Knowledge Documents, die der Agent laden kann; sie folgen Progressive Disclosure, um Token zu sparen, liegen unter `~/.hermes/skills/`, und der Agent kann sie erstellen, ändern oder löschen. ([Hermes Agent][7])

Die `/learn`-Funktion ist besonders relevant: Der Agent kann aus lokalen Docs, Online-Dokumentation, einer gerade durchlaufenen Konversation oder beschriebenen Prozeduren neue Skills schreiben. ([Hermes Agent][7])

**Gepetto-Relevanz:** Das ist sehr nah an deinem E³-/“what worked”-Gedanken, aber mit einer anderen Architektur: praktische Prozeduren werden als Skills materialisiert.

### 2.5 Multi-Surface Agent / Gateway

Hermes lebt laut Homepage und Docs auf Telegram, Discord, Slack, WhatsApp, Signal, Email, CLI und weiteren Plattformen; laut Docs sind es 20+ Plattformen aus einem Gateway. ([Hermes Agent][1])

Es gibt außerdem DM-Pairing und Allowlist-Mechanismen für den Gateway. Wenn keine Allowlist gesetzt ist und `GATEWAY_ALLOW_ALL_USERS` nicht aktiv ist, werden alle nicht autorisierten Nutzer abgewiesen. ([Hermes Agent][8])

### 2.6 Tools, Terminal Backends, MCP

Die Architektur-Doku zeigt 70+ Tools, 28 Toolsets und Backends für Terminal, Browser, Web, MCP, File, Vision etc. ([Hermes Agent][9]) Terminal-Backends umfassen local, Docker, SSH, Singularity, Modal und Daytona; die Homepage nennt lokale, Docker-, SSH-, Singularity- und Modal-Backends sowie Container-Hardening. ([Hermes Agent][1])

### 2.7 Local / Cloud Model Flexibility

Hermes arbeitet mit OpenRouter, Nous Portal, OpenAI, Anthropic, Google, z.ai, Kimi, MiniMax und lokalen Modellen über Ollama, vLLM, llama.cpp, SGLang oder andere OpenAI-kompatible Server. ([Hermes Agent][10])

Die FAQ sagt auch klar: Hermes sammelt keine Telemetrie, Usage Data oder Analytics; Conversations, Memory und Skills liegen lokal unter `~/.hermes/`. API Calls gehen an den konfigurierten LLM Provider, zum Beispiel OpenRouter oder lokale Ollama-Instanz. ([Hermes Agent][10])

**Wichtig für EP7:** Wieder taucht dieselbe Linie auf: Der Agent kann lokal, aber der einfachste/fähigste Pfad wird oft über Nous Portal/OpenRouter/Frontier-Provider laufen. Das ist kein Betrug, aber es ist der rote Faden: **local path exists; capable path depends on model/runtime choices.**

---

## 3. Was Hermes selbst über Lücken / Grenzen sagt

### 3.1 Memory ist absichtlich klein und prompt-injiziert

Hermes macht kein Geheimnis daraus: `MEMORY.md` und `USER.md` sind klein, werden am Sessionstart als frozen Snapshot in den System Prompt injiziert und ändern sich während der laufenden Session nicht im Prompt, um Prefix Cache zu erhalten. Live-Änderungen erscheinen erst in der nächsten Session im Prompt. ([Hermes Agent][6])

**Kritischer Punkt:** Das ist klar und technisch vernünftig, aber es bedeutet: Memory ist nicht „lebendiges Denken“. Es ist kuratierter Prompt-State plus Session Search.

### 3.2 Memory Writes sind standardmäßig frei

Die Memory-Doku sagt: `memory.write_approval` ist standardmäßig `false`; der Agent darf also Memory frei schreiben, inklusive Background Self-Improvement Review. Wenn man Kontrolle will, kann man Approval aktivieren; dann werden Memory Writes staged und müssen geprüft werden. ([Hermes Agent][6])

**Das ist ein sehr starker Reality-Beat:**

> Hermes hat Consent-Mechanik, aber sie ist optional. Der Default ist lernfreudig, nicht streng-governed.

### 3.3 Skill Writes sind standardmäßig frei

Gleiches Muster bei Skills: `skills.write_approval` ist standardmäßig `false`; bei `true` werden Skill-Änderungen staged, mit Diff-Prüfung. ([Hermes Agent][6])

Das ist zentral. Wenn ein Agent seine Skills selbst ändern kann, ist das genau die Stelle, an der Gepetto Governance verlangen würde.

### 3.4 File Write Safety ist Defense-in-Depth, keine harte Boundary

Hermes hat gute Schutzmechanismen: Denylist für sensible Pfade, optional `HERMES_WRITE_SAFE_ROOT`, protected paths wie `.ssh`, `.aws`, `.kube`, `.env`, `.netrc` usw. ([Hermes Agent][8]) Aber die Doku sagt ausdrücklich: Diese Write Guards gelten nur für `write_file` und `patch`; das `terminal`-Tool läuft als derselbe OS-User und kann weiterhin Pfade per Shell lesen oder überschreiben. Die Doku nennt das selbst „Defense-in-depth, not a hard boundary.“ ([Hermes Agent][8])

**Das ist ehrlich und stark.** Für ein Video wäre das eine bessere Kritik als „Security bad“: Hermes kennt die Grenze und dokumentiert sie.

### 3.5 Local Terminal hat keine Isolation

Die Security-Doku vergleicht Terminal-Backends: `local` hat Isolation “None — runs on host”, SSH läuft remote, Docker/Singularity/Modal/Daytona dienen als Boundary. ([Hermes Agent][8]) Für Production Gateways empfiehlt Hermes Docker, Modal oder Daytona, um Agent Commands vom Host zu isolieren. ([Hermes Agent][8])

### 3.6 Credential Passthrough bleibt ein bewusster Trust Boundary

Hermes filtert Environment Variables und MCP-Umgebungen stark, aber Skills können benötigte Env Vars oder Credential Files deklarieren, die dann in Docker/Modal-Sandboxes weitergereicht oder read-only gemountet werden. Die Doku warnt selbst: Was man in `docker_forward_env` gibt, kann Code im Container lesen und exfiltrieren. ([Hermes Agent][8])

### 3.7 SSRF / Internal URL Schutz ist vorhanden, aber abschaltbar

Hermes blockt standardmäßig private Netzwerke, Loopback, Link-Local, Cloud Metadata Hosts usw. für URL-fähige Tools. Es gibt aber `allow_private_urls: true`; die Doku nennt das ausdrücklich eine Trust Boundary und sagt, man solle es nur aktivieren, wenn prompt-injizierte URLs gegen lokale Netzwerke akzeptabel sind. ([Hermes Agent][8])

### 3.8 Security Scanner kann fail-open laufen

Hermes integriert Tirith für Pre-Exec Security Scanning. Default ist `tirith_fail_open: true`: Wenn Tirith nicht verfügbar ist oder timeoutet, laufen Commands weiter. Man kann in High-Security-Umgebungen auf fail-closed stellen. Unter Windows wird Tirith ohne prebuilt binary still übersprungen, wenn man nicht WSL nutzt. ([Hermes Agent][8])

**Das ist ein guter, fairer Befund:** Hermes hat mehr Security-Mechanik als viele andere Tools, aber die Defaults sind usability-orientiert.

---

## 4. Externe Kritik / Artikel / Kontroversen

### 4.1 Copying / Architektur-Plagiatsvorwurf durch EvoMap

Es gibt eine Kontroverse um EvoMap/Evolver. Mehrere Artikel berichten, EvoMap habe Hermes Agent vorgeworfen, Architektur/Begriffe/Loop-Struktur kopiert zu haben. 36Kr beschreibt eine harte Anschuldigung, aber die Quelle ist journalistisch/sekundär und offensichtlich konfliktgeladen. ([36Kr][11]) Phemex formuliert ausgewogener: EvoMap habe über zehn Ähnlichkeiten behauptet; zugleich werde argumentiert, Hermes Agent sei sechs Monate vor Evolver erstellt worden und nutze ein anderes akademisches Framework. ([Phemex][12])

**Für Video:** Nur als **kontroverse, nicht als bewiesene Tatsache**. Sagen: “There is an attribution controversy around architectural similarity; I did not find a neutral technical adjudication.”

### 4.2 Funding / Hype

TechCrunch berichtet, Nous Research befinde sich in Gesprächen über eine neue Finanzierungsrunde von mindestens 75 Mio. USD bei rund 1,5 Mrd. USD Bewertung; Nous Research habe dazu nicht kommentiert. ([TechCrunch][13])

**Für Video:** Das ist ein guter Hype-Indikator, aber kein technischer Befund. Wenn du Hermes im Outro anteaserst, ist dieser Punkt nützlich: Nicht nur GitHub-Hype, sondern Investor-Hype.

### 4.3 Externe Reviews: Self-improvement category

AgentConn beschreibt Hermes Agent als “self-improving framework” und fragt, ob Self-Improving AI eine echte Kategorie ist; laut Suchsnippet habe Hermes 7.450 Stars in 24h erreicht und wurde gegen andere Agent-Frameworks getestet. ([AgentConn][14]) Ich würde diese Quelle nicht als hart verwenden, bevor wir den Artikel genauer extrahieren, aber als Hinweis: Externe Kritik stellt eher die Kategoriefrage als einen einzelnen Bug.

### 4.4 User Issues / GitHub-Bugs

Die GitHub Issues zeigen sehr hohe Aktivität und viele konkrete Bug-Reports: unter anderem `/learn` schreibt Skills an falsche Pfade, Updates brechen STT/TTS-Konfigurationen, Desktop Runtime Readiness Probes saturieren RPC-Pools, Provider-IDs verursachen Fehler, SSE-Stream-Korruptionen werden falsch klassifiziert. ([GitHub][15])

Ein besonders inhaltlich interessanter Issue behauptet: Hermes liest Memory/Skills, befolgt sie aber nicht zuverlässig; es gebe keinen Mechanismus, der erzwingt, dass eine passende Skill geladen wurde oder Memory-Regeln vor Output eingehalten werden. ([GitHub][16]) Das ist nur ein User-/Issue-Signal, aber es trifft genau deinen Punkt: **Lesen ist nicht Befolgen. Dokumentierte Regeln sind keine garantierte Verhaltenskontrolle.**

---

## 5. Stärkste positive Befunde

Hermes sieht deutlich reifer aus als ein bloßer Hype-Wrapper:

1. **Open Source / MIT** — kein LM-Studio-Problem des geschlossenen Cores. ([Hermes Agent][1])
2. **Memory ist konkret dokumentiert** — `MEMORY.md`, `USER.md`, Limits, Injection, Session Search, Approval-Gates. ([Hermes Agent][6])
3. **Skills sind konkrete Artefakte** — Markdown-basierte Skills unter `~/.hermes/skills/`, Progressive Disclosure, `/learn`, agent-created skills. ([Hermes Agent][7])
4. **Security ist ungewöhnlich detailliert dokumentiert** — approval modes, hardline blocklist, file write denylist, optional safe root, container backends, env filtering, MCP filtering, SSRF protection, website blocklists. ([Hermes Agent][8])
5. **Es trennt verschiedene Gedächtnisschichten besser als viele Tools** — compact always-on memory vs unlimited session search vs external memory providers. ([Hermes Agent][6])

Das ist vermutlich der erste Kandidat in deiner Reihe, bei dem man wirklich sagen kann:

> Das geht in Richtung Gepetto, aber mit anderen Prioritäten.

---

## 6. Stärkste kritische Befunde

### Kritischer Befund 1: Selbstverbesserung ist standardmäßig erlaubt, Governance optional

Memory- und Skill-Write-Approval sind standardmäßig `false`. Hermes kann also standardmäßig Memory und Skills frei schreiben; Kontrolle ist möglich, aber muss aktiviert werden. ([Hermes Agent][6])

**Delta:**

> The agent grows by default. Governance is available, but not the default stance.

### Kritischer Befund 2: Memory ist stark dokumentiert, aber noch kein Wahrheitsmodell

Hermes-Memory ist eine knappe, kuratierte Prompt-Schicht plus Session Search. Sehr gut, aber nicht automatisch versionierte, konfliktauflösende, evidenzgebundene Truth-State. ([Hermes Agent][6])

**Delta:**

> It remembers; the question is how it decides what deserves to remain true.

### Kritischer Befund 3: Lokaler Betrieb existiert, aber Fähigkeit hängt stark an Runtime/Provider

Hermes kann lokale Modelle via Ollama/vLLM/llama.cpp/SGLang nutzen, erwartet aber bei lokalen Setups z.B. einen passenden Kontext wie 64k im Beispiel und lockert Timeouts für große lokale Kontexte. ([Hermes Agent][10]) Gleichzeitig bewirbt die Doku Nous Portal / OpenRouter / OpenAI / Anthropic prominent als Provider-Wege. ([Hermes Agent][10])

**Delta:**

> Local is supported, but serious agentic work still pressures the runtime and model layer.

### Kritischer Befund 4: Defense-in-depth ist ehrlich, aber lokale Shell bleibt lokale Shell

Die Doku sagt selbst: lokale Terminalausführung hat keine Isolation, und Write Guards sind keine harte Sandbox gegen einen hostile oder kompromittierten Agenten. ([Hermes Agent][8])

**Delta:**

> Hermes documents the boundary better than most. The boundary still has to be chosen deliberately.

### Kritischer Befund 5: Hype + sehr hoher Churn

Die Release Notes zeigen enorme Aktivität: v0.18.1 rollte etwa 660 PRs seit v0.18.0 zusammen; v0.18.0 nennt rund 1.720 Commits, 998 merged PRs und 949 Issues closed seit v0.17.0. ([GitHub][3]) Das ist beeindruckend, aber für ein “load-bearing” System auch ein Stabilitätszeichen: viel Bewegung, viele Fixes, schnelle Oberfläche.

---

## 7. Möglicher EP7-Einsatz

### Option A — Nur kurzer Outro-Teaser

Das ist vermutlich die beste EP7-Option.

**Warum:** Du hast bereits vier Acts. Hermes ist zu reichhaltig, um es in zwei Minuten fair zu behandeln. Ein kurzer Teaser könnte lauten:

> “There is one more system I did not put into this survey, because it deserves its own field report: Hermes Agent by Nous Research. It comes much closer to the question I am actually chasing — memory, skills, self-improvement and continuity. And that is exactly why it needs a slower look.”

### Option B — Eigener Act 5, aber mit Strukturbruch

Wenn du Hermes doch in EP7 bringst, würde ich ihn nicht im normalen 2-Minuten-Muster behandeln. Eher als **extended coda**:

**Beat 1:** Hermes appears: “The agent that grows with you.”
**Beat 2:** The architecture of growth: Memory + Skills + Session Search + Background Review.
**Beat 3:** The boundary: Writes are free by default; approval gates exist but must be enabled.
**Beat 4:** Open question: When an agent can change what it knows and how it acts, what governs its self-change?

Das wäre ein starker Übergang zu Gepetto.

---

## 8. Vorschlag für die Hermes-Delta-Card

| Claim                     | Reality                                                           | Delta                                            |
| ------------------------- | ----------------------------------------------------------------- | ------------------------------------------------ |
| Agent that grows with you | Memory, skills and session search are real, documented mechanisms | Strongest “continuity” candidate                 |
| Self-improving skills     | Agent can create/modify skills; approval exists                   | Self-change needs governance                     |
| Persistent memory         | Small prompt memory + session search + external providers         | Memory is layered, not magic                     |
| Runs anywhere             | Local, Docker, SSH, Modal, Daytona, cloud providers               | Local path exists, capable path is runtime-heavy |
| Defense-in-depth security | Strong docs, but local terminal has no isolation                  | Boundary must be chosen, not assumed             |

---

## 9. Meine klare Empfehlung

**Hermes Agent nicht in die aktuelle Folge als normalen fünften Act stopfen.**
Er ist zu nah an Gepetto und zu groß für einen 2-Minuten-Case. Wenn du ihn nur nach demselben Muster behandelst, verschenkst du den eigentlichen Wert.

Für EP7:

> Kurz im Outro erwähnen: Hermes ist der nächste Kandidat, weil es Memory, Skills und Self-Improvement wirklich ernst nimmt.

Für eine eigene Folge:

> Hermes wird dann nicht “Why I don’t use it”, sondern “The First Local Agent That Actually Points Toward What I’m Building?”

Das Fragezeichen ist wichtig. Hermes verdient keine Abrechnung. Es verdient eine ernsthafte Vermessung.

[1]: https://hermes-agent.nousresearch.com/ "Hermes Agent | Nous Research"
[2]: https://github.com/nousresearch/hermes-agent "GitHub - NousResearch/hermes-agent: The agent that grows with you · GitHub"
[3]: https://github.com/NousResearch/hermes-agent/releases "Releases · NousResearch/hermes-agent · GitHub"
[4]: https://hermes-agent.nousresearch.com/docs/ "Hermes Agent Documentation | Hermes Agent"
[5]: https://nousresearch.com/?utm_source=chatgpt.com "NOUS RESEARCH - Open Source AI"
[6]: https://hermes-agent.nousresearch.com/docs/user-guide/features/memory "Persistent Memory | Hermes Agent"
[7]: https://hermes-agent.nousresearch.com/docs/user-guide/features/skills "Skills System | Hermes Agent"
[8]: https://hermes-agent.nousresearch.com/docs/user-guide/security "Security | Hermes Agent"
[9]: https://hermes-agent.nousresearch.com/docs/developer-guide/architecture "Architecture | Hermes Agent"
[10]: https://hermes-agent.nousresearch.com/docs/reference/faq "FAQ & Troubleshooting | Hermes Agent"
[11]: https://eu.36kr.com/en/p/3767967755371011?utm_source=chatgpt.com "Hermes Agent Caught Copying Chinese Team's Code"
[12]: https://phemex.com/news/article/evomap-accuses-hermes-agent-of-architectural-copying-nous-research-rebuts-73500?utm_source=chatgpt.com "EvoMap Accuses Hermes Agent of Copying"
[13]: https://techcrunch.com/2026/07/13/hermes-agent-maker-nous-research-in-talks-for-new-funding-at-1-5b-valuation/?utm_source=chatgpt.com "Hermes agent maker Nous Research in talks for new ..."
[14]: https://agentconn.com/blog/nousresearch-hermes-agent-self-improving-framework-review/?utm_source=chatgpt.com "hermes-agent: Is Self-Improving AI a Real Category?"
[15]: https://github.com/NousResearch/hermes-agent/issues?utm_source=chatgpt.com "Issues · NousResearch/hermes-agent"
[16]: https://github.com/NousResearch/hermes-agent/issues/49764?utm_source=chatgpt.com "[Bug]: Hermes Agent fails to follow rules in memory and skills"
