# EP6: NVIDIA DGX Spark: My Local AI Harness Worked. That Was the Problem.

### Subtitle: Why I Had to Rewire Gepetto's Information Flow Even Though Nothing Was Broken

#### Theory: LIFM Section 11 Preview, System Layer, Orchestration and Memory

---

## INTRO

### Series Opening

"Intelligence, the final frontier.

These are the field reports from Project Gepetto. A continuing mission to explore what emerges between human intuition and machine reasoning, and to boldly build what no single intelligence could create alone."

---

### Gepetto's Log, Entry Six

"Log. Entry 6. Mission status: Refactoring Hell.

Six weeks ago, I sat down to update a runtime and to install new local LLMs. A routine task, one of those innocent maintenance rituals that engineers perform with the quiet optimism of people who have clearly not suffered enough. Forty-eight hours later, that routine task had opened the chest cavity of the entire system, not because Gepetto had failed in any way that would have been merciful, but by continuing to work while quietly revealing that every future change would cost more than the last.

---

### Bridge: Personal Introduction

*STAGE: Cut from stylized Log Entry to Gepetto facing camera. Real environment, desk visible, Spark in frame.*

"When I closed Episode Five, I thought the next mission would be about adding a second device and trying out a few new models. That was six weeks ago.

What I actually want to show you in this field report is less visible than the previous missions and, unfortunately, much more important than another benchmark would have been. Gepetto barely changed on the surface and yet had to be rewired underneath so thoroughly that calling it a cleanup would be almost insulting.

This matters beyond my own little laboratory of local intelligence, because the current generation of self-hosted AI workspaces and agent harnesses that everyone is excited about right now all fail different parts of the same trust equation. Some are local but too slow or too weak at reliable tool calling to do serious work. Some feel fast because the serious work quietly happens through cloud APIs, while the local interface mostly performs the ceremony of control. Some give models deep shell or file access before anything like a real trust layer exists underneath. Some call retrieval memory, when in practice it is a vector database feeding yesterday's noise back into today's context window. Some look polished on the surface, but hide their architecture behind closed-source assumptions and hardware appetite.

The question underneath is always the same. Would I let this system touch my actual data, plan real appointments, or write a personal email on my behalf? For all of them, today, my answer is no. I could bolt a vector database onto Gepetto this afternoon and demonstrate a memory feature by tomorrow. I could wrap a few tool calls in a planning loop and call it an agent. Both would look impressive in a ninety-second demo and solve none of the real problems underneath.

What this episode is about is something much smaller and much more necessary: the foundation that has to exist before those real problems can even be approached honestly.”

*STAGE: Transition to Act 1.*

---

## ACT 1: IT WORKED

*STAGE: Screen recording. Gepetto startup sequence. Five services come up in order: Access Service, Router Service, S5 WorkerBee, M2 Service, Caddy HTTP server. Status lights turn green. UI appears.*

"This is Gepetto as it existed six weeks ago.

Five services start in sequence: the Access Service comes online, the Router follows, the WorkerBee is ready, M2 joins the system, Caddy serves the interface, and the workbench opens with the kind of visual calm that makes software look more trustworthy than it has any right to be.

On the surface, the system already looked like a real local AI workbench. The chat window was split into two paths, one for Ollama and one for vLLM and TensorRT.

The approval flow worked through session approval for reads and case-by-case approval for writes, with auto-approval available when I trusted the workflow.

The Runtime Launcher had its own tabs for Ollama, vLLM, and TensorRT. 

And then there was the shortcut I had postponed for too long: one global root directory, applied to every client, as if every intelligence touching the system needed the same boundary. 

Gepetto already had a target architecture, and that was what made the diagnosis more uncomfortable. I was not looking at a system without direction. I was looking at a living prototype that had moved far enough toward its future shape to expose the cost of every place where the foundation was still too vague. 

If those questions stay blurred, the future does not become intelligent. It becomes performative. And Gepetto, at that moment, was suspiciously loyal to its own history. Nothing was failing loudly enough to be honest."

*STAGE: Transition to Act 2.*

---

## ACT 2: THE ROUTINE TASK

*STAGE: Screen recording. NVIDIA release page for TensorRT-LLM containers. Then Hugging Face — NVIDIA, Unsloth, Red Hat AI repositories with their NVFP4 model pages. Brief terminal cut: current runtime versions, then a `docker pull` for the latest TensorRT-LLM container.*

"The ground under a local AI stack does not freeze. NVIDIA ships TensorRT-LLM multiple updates a month and a new vLLM/SG-Lang container once a month.

New NVFP4 models appear faster than I can test them. And the harder part is, that none of these moving parts are interchangeable. The same model can behave differently after a runtime update. A new model can bring a different parser, a different tool-calling reliability or a different precision profile. A serious local AI stack has to absorb that complexity, or it is not really operational — it is only temporarily assembled.

Most people picture local AI as something like Ollama: choose a model, download it, run it. The reality of integrating a model into a working stack is closer to hiring. You do not just bring someone in and hand them the keys. You run them through an assessment — hardware fit, inference speed, tool-call reliability, parser behavior, thinking-block handling, all of it in combination with the specific runtime version they will live under. Skip that step and you find out which questions matter teh hard way. And the competitive reality is unforgiving. A local stack that is not seriously optimized cannot compete with cloud AI on quality.

The system has to deeply understand what that engine can do, where it breaks, and what it should never be trusted with. Without that, the local layer loses the only argument it had in the first place.

So I sat down with three ordinary tasks. Update the runtimes to the latest containers. Test a few new NVFP4 models for real tool calling. And bring my ASUS ProArt P16 online as a second worker device.

The first task alone consumed a day. Configuration that should have lived in one place lived in several, and runtime selection, model registry, launch parameters, and governance assumptions all had to be synchronized by hand. The human had become the integration layer. The new models exposed the next layer — the old workbench treated runtimes too much like names in a dropdown, when a runtime is really a behavioral contract with the machine. And then the ProArt. The routing logic, governance roots, worker assumptions, and launch paths had all grown around the presence of one primary local machine. Not as a design principle, just as what the system had become. The ProArt did not fail because it lacked capability. It failed to fit because Gepetto had no clean language for a second device.

Three ordinary tasks, all blocked by the same hidden condition. The system could function inside the exact shape it had grown into, but every movement sideways revealed the cost of that growth."

So I sat down with three ordinary tasks. Update the runtimes. Test a few new NVFP4 models for real tool calling. And bring my ASUS ProArt P16 online as a second worker device.

What I want from Gepetto, and from any system like it, is maximum flexibility with the best possible quality control and speed. None of the three tasks survived contact with that requirement. The first consumed a day because configuration that should have lived in one place lived in several. The second exposed that the workbench treated runtimes like dropdown names instead of distinct capabilities. And the ProArt failed to fit because Gepetto had no clean language for a second device.

Three ordinary tasks, all blocked by the same hidden condition. The system could function inside the exact shape it had grown into, but every movement sideways revealed the cost of that growth."

---

## ACT 3: GEPETTO OS — TODAY

*STAGE: Screen recording. The Gepetto OS workbench, full view. Three main tabs along the top: Governance, Runtime Launcher, Chat. Cursor at rest. Nothing flashy.*

This is Gepetto today. 
The UI stays basic until the engine in Gepetto makes it worth to let it shine.
The last weeks I completely rewired the engine underneath it.

There are three tabs, and for each one I want to do the same thing: show what it does now, and which old ambiguity it removes."

---

### Tab 1 — Governance

*STAGE: Click the Governance tab. Client list with per-client Read, Write, and Root Directory columns. Plain screen, no beauty shot.*

"I start with Governance, because this is where the old system looked simpler than it actually was. Access is now scoped per client. Reads run on a three-hour session approval, or auto-approval where I trust the flow. Writes stay stricter, case by case. And the root directory — where a client may read and write at all — is the column that actually changed."

*STAGE: Before/After graphic beside the UI. Only the footer line is spoken. Title: "Governance — Before / Now".*

> **Before → Now**
> 
> - Hardcoded client assumptions → clients in a database, cleanly extensible
> - Mixed internal / external clients → internal and external separated
> - Inoperative clients on the surface → inoperative clients hidden
> - Global root boundary → per-client root boundary
> 
> *Footer: Governance moved from a configuration habit to system structure.*
> 

*STAGE: Small overlay, not narrated: "Claude → MCP Adapter · Local stack → HTTP Adapter (tool calling)".*

Both paths — Claude through the MCP adapter, the local stack through the HTTP adapter — now pass through the same governance logic, instead of each carrying its own private set of assumptions. Cloud APIs could flow through that same logic later, but I keep them out as long as I can. Using cloud inference here would only let me buy my way around the very problems Gepetto is supposed to solve locally.”

*STAGE: Transition to Runtime Launcher.*

---

### Tab 2 — Runtime Launcher

*STAGE: Click the Runtime Launcher tab. Along the top, a tab per execution client — Spark, ProArt. Select the Spark client; its runtime cards appear: Ollama, vLLM, TensorRT-LLM, each collapsed to its header with a status lamp, the runtime name, and start and stop buttons.*

"The next tab is the Runtime Launcher, and it carries the change I hit when I tried to bring the ProArt online. The old version had three tabs, one per runtime, which was fine for exactly one machine. The moment a second device shows up, that layout falls apart. So now there is one tab per client, and inside it only the runtimes that client actually offers. 

"The three runtimes are not interchangeable, and what separates them here is what each one can be trusted to do. Ollama is still on the board, a tribute to the beginning — but I do not run it anymore. It is slow next to the others and the weakest at tool calling, though a new Ollama model still drops in without me changing a thing.

TensorRT-LLM is NVIDIA's own runtime, built for NVFP4 and Blackwell, but it has no native tool-call parser, so a worker cannot call tools through it without building a whole stack around it — which would defeat the point of cleaning up the stack.

vLLM is where the real work runs: NVFP4, fast enough, and reliable parsing — which is why vLLM is the only runtime that hosts the WorkerBee models that can reach the HTTP adapter and actually call tools."

*STAGE: Expand the vLLM card. Select a profile — NVIDIA Nemotron-3 Nano 30B-A3B, FP8. The parameter groups are visible: KV-cache budget, dtype, context. At the bottom, the "Effective Launch" preview. Press start; the lamp moves from grey through warming to green over several seconds.*

"So let me start a worker and watch what it does.

Every model carries its own limits, stored in Gepetto's model database, and new models that want into the stack will first be measured in the Assessment Center before they are trusted with a profile."

*`STAGE: Small overlay, not narrated: "A runtime moved from a label to a configuration the system can resolve."*

*STAGE: Transition to Chat.*

---

### 

### Tab 3 — Chat

*STAGE: Click the Chat tab. A worker model is running through vLLM from the previous step. The window is plain — a status line, the message thread, an input box. Enter a simple read request: "List the files in the current workspace."*

"The third tab is the Chat window. With a worker running, let me send one simple tool call through it."

*STAGE: Send the prompt. The model emits a tool call through the HTTP adapter. Cut briefly to the Governance tab — the read approval appears. Approve it. Cut back to Chat; the tool result returns and the model answers.*

"That is the whole workflow in one move: my prompt, the model deciding it needs a tool, the HTTP adapter, the governance approval that just appeared in the other tab, the tool result, the answer. From the outside it looks like a chat with a few tools bolted on. Underneath, every time the model is asked to think, Gepetto assembles a specific inference package. So let me slow down and show what is actually in it."

*STAGE: Transition to the synthesis graphic.*

---

### What Shapes Inference

*STAGE: The chat gives way to the full graphic — "WHAT SHAPES INFERENCE?". Left: the Chat UI. Center, dominant: the CONTEXT PACKAGE stack — User Prompt, Relevant History, Retrieved Context, System Frame, Tool Contract, Tool Results, Governance / Workflow State. Right, a narrower side rail: the RUNTIME ENVELOPE — Model, Runtime, Parser, Context / KV Cache Budget, Device. Both feed a box labeled "Local LLM Inference".*

I already knew a vector database would not solve this by itself, and I knew context was something I would have to shape by hand. What I had underestimated was how many different pieces already enter a single call."

*STAGE: The Context Package stack and the Runtime Envelope rail light up in turn.*

On one side, the context package: the prompt, the history that still matters, anything retrieved, the system frame, the tool contract, the results that came back and the state of the workflow. On the other, the runtime envelope: the model, the runtime, the parser, the KV cache budget, the device, everything I set back in the Runtime tab. The package carries the meaning; the envelope decides how fast and how reliably that meaning gets executed."

*STAGE: Highlight the Context Package; cut briefly to the chat's telemetry from the demo — token count and response time rising across turns.*

"Every layer in that package becomes tokens the model has to read, all competing for one finite window. A raw model does not carry semantic memory between calls, so the application rebuilds the relevant context each turn. vLLM can reuse cached KV blocks for an unchanged prefix, which spares some recomputation, but a growing context is never free — every token still costs memory to hold and time to read. Hand the model too little and it loses orientation. Hand it everything, and the latency you saw rising in the chat keeps climbing, while drift becomes more and more likely."

*STAGE: Small overlay, not narrated: "→ Context window & KV cache: LIFM 3A.2.1, 3A.2.2".*

"That was the real shift for me. I came in thinking about history — keep the conversation short enough — and the deeper problem turned out to be composition: deciding what each layer contributes, in what form and at what detail, before the window fills."

*STAGE: The footer line resolves on the graphic: "Every unnecessary token costs speed. Every wrong token costs orientation."*

"And that finally places the vector database where it belongs. I will need something like it later, because history and memory do not scale as raw chat logs — that part was never in doubt. But a vector database only retrieves candidates from what I already stored. It cannot tell me what was worth storing, what should be compressed, what should be ignored, or what deserves to enter this specific call. That is the missing step: deciding what part of an exchange carries meaning forward, and what part has piled up into noise, even though every piece of it was once valid. I have started thinking of it as essence selection — selection before memory."

*STAGE: Small overlay, not narrated: "→ Memory & retrieval: LIFM 11B".*

"Gepetto can now trace the whole path — prompt, tool call, governance, inference. But before it can remember, act, or improve, it needs something harder than storage: a way to choose what deserves to survive into the next context. Remembering more is the easy part."

*STAGE: Bridge to the closing.*

---

*[Editor note — Stand: Der Synthese-Beat endet jetzt sauber auf „essence selection / selection before memory" und öffnet nur die Tür. Biologie, Selektion und Bedeutungsalgorithmen sind in Act 4 verschoben — kein Vorgriff mehr hier (Act 3 = technische Diagnose, Act 4 = Denkteaser). Term auf „essence selection" gesetzt statt „communication-essence selection", leicht änderbar. Gerät-als-Teilnehmer ist über Tab 2 abgedeckt. Offen: der KI-Debt-Gedanke (toter Code, Audit-Kommentare, Test-Suite 1.400 → 1.000 → 1.894) hat weiter keinen Ort — kurzer eigener Beat im Closing oder bewusst gestrichen.]*

---

## ACT 4 — CLOSING

*STAGE: The UI fades. Gepetto away from the screens, reflective.*

"There is something curious about human perception. At any given moment your eyes take in millions of bits, countless details that never reach awareness.

And yet when you look at a tree, you do not experience millions of data points." "You experience a tree."

*STAGE: Beat. Let it sit.*

"Somewhere between perception and awareness, almost all of that input is filtered away, and what reaches you has already been distilled into meaning. Memory works the same way — you keep what mattered and almost nothing else."

*STAGE: Back toward the desk. The Spark in frame.*

"This constraint is deliberate. I have kept this system small enough that I cannot simply spend my way out of the problem with more and more hardware or a huge databse.

That limit works on me a little like evolutionary pressure — it pushes the question back to where it belongs instead of letting me bury it under more compute."

*STAGE: Beat. Direct to camera.*

"What if the harder part of intelligence is choosing what reaches the process at all? 

"What is meaning, and how little information is actually required to preserve it?"

Roboto-BLK
Font Size: 6
-900
Effects: 1

NVIDIA DGX Spark: My Local AI Operating System Worked. That Was the Problem. Part1#localai #dgxspark

Archiv