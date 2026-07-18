Für Beat 3 würde ich **nicht** sagen: „Open WebUI hat keine echte Memory.“ Das wäre unfair, weil Beat 2 gerade sauber gezeigt hat, dass Open WebUI Knowledge und Memory trennt.

Der kritische Teil sollte daher präziser sein:

> Open WebUI hat Memory. Die offene Grenze ist, ob diese Memory-Schicht bereits **governed state** ist: versioniert, konfliktfähig, nachvollziehbar, mit klarer Verantwortung für Wahrheit, Alterung und Löschung.

Dafür würde ich drei Quellenkarten nehmen:

1. **Memory & Personalization Docs**
   Zeigt: Open WebUI nennt es selbst „model-managed long-term memory“ und listet Tools wie `add_memory`, `search_memories`, `replace_memory_content`, `delete_memory`, `list_memories`. Das ist der faire Einstieg. ([Open WebUI][1])

2. **Environment Config: Memory System Context**
   Zeigt: Stored memories können in den System Context injiziert werden; man kann diese Injection abschalten, während die Memory Tools weiter verfügbar bleiben. Das ist wichtig, weil es den Mechanismus sichtbar macht: gespeicherte Fakten + Toolzugriff + Kontextinjektion. ([Open WebUI][2])

3. **Scaling / RAG / Vector DB Docs**
   Zeigt: Sobald Open WebUI skaliert, wird die Architektur anspruchsvoll. Die Docs sagen ausdrücklich, dass Default ChromaDB bei mehreren Uvicorn-Workers oder Replicas nicht reicht und bei Multi-Process-Setups crashen kann; dann braucht man externe Vector DBs und sauberere Infrastruktur. ([Open WebUI][3])

Mein Vorschlag für **Beat 3**:

*STAGE: Three source cards. First: Memory & Personalization docs. Highlight “model-managed long-term memory” and the native memory tools. Second: Environment Config. Highlight the Memory System Context toggle: stored memories can be injected into the system context, while the tools can remain available. Third: Scaling / RAG troubleshooting docs. Highlight that default ChromaDB with SQLite is not safe for multi-worker setups and requires external infrastructure at scale.*

> "That separation is exactly why the criticism has to be careful.
>
> Open WebUI really has a memory layer. But the docs describe it as stored facts, tool calls and context injection. The model can add, search, replace and delete memories, and those memories can be placed back into the system context.
>
> What I do not see there is governed memory in the stronger sense: versioned state, conflict resolution, source lineage, decay rules, and a clear process for deciding which fact should survive when two memories disagree.
>
> The same pattern appears operationally. Open WebUI can start as a simple self-hosted platform, but once you scale retrieval and memory, the docs move you toward external vector databases and more careful deployment architecture."

Das ist kritisch, ohne unfair zu werden.

Der zentrale Satz ist:

> “The docs describe it as stored facts, tool calls and context injection.”

Das ist kein Angriff. Es ist eine nüchterne Mechanismusbeschreibung. Danach kannst du deine stärkere Anforderung dagegenstellen: Memory als governed state.

Für Beat 4 wäre die Delta Card dann:

| Promise                      | Reality                                  | Delta                                      |
| ---------------------------- | ---------------------------------------- | ------------------------------------------ |
| Mature self-hosted platform  | Real platform depth                      | Strongest reference point                  |
| Knowledge + Memory separated | Correct conceptual split                 | More mature than simple RAG                |
| Model-managed memory         | Stored facts + tools + context injection | Useful personalization, not governed state |
| Self-hosted deployment       | Scaling retrieval needs external infra   | Memory becomes architecture                |

**Open question:**

> When does stored personalization become memory strong enough to carry truth over time?

[1]: https://docs.openwebui.com/features/chat-conversations/memory/?utm_source=chatgpt.com "Memory & Personalization"
[2]: https://docs.openwebui.com/reference/env-configuration/?utm_source=chatgpt.com "Environment Variable Configuration"
[3]: https://docs.openwebui.com/getting-started/advanced-topics/scaling/?utm_source=chatgpt.com "Scaling Open WebUI"
