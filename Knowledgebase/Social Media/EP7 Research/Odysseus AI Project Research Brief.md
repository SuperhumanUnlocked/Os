# **Technical Evaluation of Project Odysseus: Architectures, Vulnerabilities, and Strategic Competitiveness**

## **Repository Status and Verification Metrics**

Project Odysseus represents a highly publicized entry in the self-hosted, consumer-oriented artificial intelligence workspace ecosystem.1 Officially released on May 31, 2026, by content creator Felix Kjellberg (PewDiePie), who maintains a verified platform reach of approximately 110 million subscribers, the repository attempts to bridge the gap between complex local model management and consumer-friendly productivity features.1 Technical metrics retrieved directly from the repository verify the project's scale and developer engagement.3

| Metric Parameter | Baseline Target (May 2026\) | Current Verified Value (June 2026\) | Source Citation |
| :---- | :---- | :---- | :---- |
| **Repository Path** | pewdiepie-archdaemon/odysseus | pewdiepie-archdaemon/odysseus | 3 |
| **Primary Creator** | Felix Kjellberg (PewDiePie) | Felix Kjellberg (PewDiePie) | 2 |
| **Platform Subscriber Reach** | \~110 Million Subscribers | \~110 Million Subscribers | 2 |
| **Official Launch Date** | May 31, 2026 | May 31, 2026 | 1 |
| **Public GitHub Stars** | \~77,000 (three weeks after launch) | \~78,400 to 78,500 | 3 |
| **Public GitHub Forks** | \~10,100 to 10,200 | \~10,200 | 3 |
| **Public GitHub Watchers** | \~440 to 448 | 448 | 3 |
| **Primary Open Source License** | MIT / Disputed | AGPL-3.0-or-later | 3 |

## **Licensing and Security Audits**

The project's licensing history has been a source of significant technical and legal debate within the open-source community.5 Although early deployment guides and third-party mirrors described Odysseus as an MIT-licensed application, the main repository officially transitioned its operational license to the GNU Affero General Public License v3.0 (AGPL-3.0-or-later) approximately three weeks after launch.4 This transition was implemented via a commit titled "Change project license to AGPL-3.0-or-later" to establish a strong legal defense against commercial entities seeking to incorporate the workspace into closed-source, subscription-based products.5  
To minimize copyleft friction for standard users, the project's maintainers systematically refactored the core execution paths to maintain MIT compatibility by separating AGPL-licensed dependencies.8 As documented in the repository's acknowledgments, the application transitioned its PDF extraction engine from PyMuPDF (which carries a strict AGPL-3.0 license) to pypdf (BSD-3-Clause) and charset-normalizer (MIT).8 PyMuPDF was relegated to an optional form-filling module isolated in the requirements-optional.txt configuration and lazy-imported during execution.8 Consequently, the baseline workspace runs entirely on permissive, MIT-compatible libraries, while the overall platform framework remains protected under the AGPL-3.0 copyleft requirements.8  
Regarding formal security audits, no dedicated analysis or whitepaper has been published by any established cybersecurity firm (not found in credible sources). Instead, the system's security profile is documented through the efforts of independent offensive security researchers and bug bounty hunters.9 Most notably, technical vulnerability assessments have been published by Jamieson O'Reilly, founder of the CREST-certified offensive security firm Dvuln, alongside detailed security disclosures and reproduction scripts from security researcher Yunus Aydın.9 These independent investigations highlight a highly volatile security landscape where advanced agent execution environments interface directly with unhardened web-application endpoints.9

## **Strengths**

The core architectural objective of Project Odysseus is the democratization of sovereign, local-first artificial intelligence.1 By developing a highly integrated user interface that executes entirely within localized Docker containers, the project successfully replicates the rich operational depth of major cloud-based productivity consoles on user-controlled hardware.1

### **Claim 1**

Odysseus delivers a fully self-hosted, local-first artificial intelligence workspace that guarantees absolute user data privacy by executing all core computations and vector indexing locally.

* **Source Name \+ Author/Org**: MindStudio Team / MindStudio  
* **Publication Date**: June 18, 2026  
* **Direct Link**: [https://www.mindstudio.ai/blog/what-is-odysseus-pewdiepie-open-source-ai-workspace](https://www.mindstudio.ai/blog/what-is-odysseus-pewdiepie-open-source-ai-workspace)  
* **Confidence**: \[strong\]

### **Claim 2**

The platform features high multi-model flexibility, allowing users to seamlessly route requests between local model engines such as Ollama and external proprietary APIs.

* **Source Name \+ Author/Org**: Miraiyo / Adrita  
* **Publication Date**: June 2, 2026  
* **Direct Link**: [https://miraiyo.com/pewdiepie-ai-tool-how-to-install-pewdiepie-odysseus/](https://miraiyo.com/pewdiepie-ai-tool-how-to-install-pewdiepie-odysseus/)  
* **Confidence**: \[strong\]

### **Claim 3**

The hardware-aware Cookbook scanning utility dynamically assesses host system parameters and VRAM capacity to automatically recommend, score, and serve optimized GGUF model files.

* **Source Name \+ Author/Org**: Zero-Human Company / Brian Roemmele  
* **Publication Date**: June 2026  
* **Direct Link**: [https://medium.com/@brianroemmele/odysseus-has-landed-pewdiepies-self-hosted-ai-revolution-and-how-we-re-stress-testing-the-e8553b78f4f8](https://medium.com/@brianroemmele/odysseus-has-landed-pewdiepies-self-hosted-ai-revolution-and-how-we-re-stress-testing-the-e8553b78f4f8)  
* **Confidence**: \[strong\]

### **Claim 4**

Reviewers confirm that the workspace successfully unifies complex productivity features including deep research agents, blind side-by-side model benchmarking, persistent vector storage, notes, calendars, and IMAP email integrations.

* **Source Name \+ Author/Org**: XDA-Developers Review / XDA-Developers  
* **Publication Date**: June 2026  
* **Direct Link**: [https://www.xda-developers.com/tried-pewdiepie-open-source-ai-workspace-odysseus-weirdly-great/](https://www.xda-developers.com/tried-pewdiepie-open-source-ai-workspace-odysseus-weirdly-great/)  
* **Confidence**: \[strong\]

### **Claim 5**

A core strength of the architecture is its mobile portability, as major components of the interface and localized shell configurations were developed natively on mobile platforms utilizing Termux.

* **Source Name \+ Author/Org**: Hacker News / reconnecting  
* **Publication Date**: June 2026  
* **Direct Link**: [https://news.ycombinator.com/item?id=48346693](https://news.ycombinator.com/item?id=48346693)  
* **Confidence**: \[moderate\]

## **Weaknesses**

Despite its feature-dense design, the rapid development of Project Odysseus has introduced critical software vulnerabilities, platform crashes, and architectural inefficiencies.13 These challenges stem primarily from its "vibe-coded" origins, where extensive code synthesis was generated using large language models without comprehensive human review.13

### **Claim 1**

The project's vibe-coded origin has introduced structural code bloat, with thousands of lines of unoptimized frontend wrappers and excessive dependencies for basic functions.

* **Source Name \+ Author/Org**: Hacker News / johntheswan  
* **Publication Date**: June 2026  
* **Direct Link**: [https://news.ycombinator.com/item?id=48346693](https://news.ycombinator.com/item?id=48346693)  
* **Confidence**: \[strong\]

### **Claim 2**

Native Windows deployments face critical execution failures within the hardware mapping Cookbook because the background download manager relies on non-standard tmux utilities rather than cross-platform terminal libraries.

* **Source Name \+ Author/Org**: GitHub Issues / bitboody (Issue \#162)  
* **Publication Date**: May 2026  
* **Direct Link**: [https://github.com/pewdiepie-archdaemon/odysseus/issues/162](https://github.com/pewdiepie-archdaemon/odysseus/issues/162)  
* **Confidence**: \[strong\]

### **Claim 3**

A severe Server-Side Request Forgery vulnerability was identified in the custom embedding health-check router, which permitted unauthenticated outbound requests to private network interfaces before being patched.

* **Source Name \+ Author/Org**: GitHub Issues / aydinnyunus (Issue \#132)  
* **Publication Date**: June 2026  
* **Direct Link**: [https://github.com/pewdiepie-archdaemon/odysseus/issues/132](https://github.com/pewdiepie-archdaemon/odysseus/issues/132)  
* **Confidence**: \[strong\]

### **Claim 4**

The system's Model Context Protocol management is susceptible to remote code execution because user commands were parsed into direct terminal invocations before being hardened with interpreter restrictions.

* **Source Name \+ Author/Org**: GitHub Issues / vdmkenny & RaresKeY (Issue \#2891)  
* **Publication Date**: June 2026  
* **Direct Link**: [https://github.com/pewdiepie-archdaemon/odysseus/issues/2891](https://github.com/pewdiepie-archdaemon/odysseus/issues/2891)  
* **Confidence**: \[strong\]

### **Claim 5**

Critical tenant isolation was broken across multiple endpoints, allowing authenticated attackers to steal another user's private session transcripts and personal data by targeting unvalidated session identifiers.

* **Source Name \+ Author/Org**: GitHub Issues / (Issue \#1918)  
* **Publication Date**: June 2026  
* **Direct Link**: [https://github.com/pewdiepie-archdaemon/odysseus/issues/1918](https://github.com/pewdiepie-archdaemon/odysseus/issues/1918)  
* **Confidence**: \[strong\]

### **Claim 6**

The workspace’s strict local privacy guarantee is invalidated the moment a user configures proprietary remote APIs, exposing query histories to standard cloud-provider exfiltration vectors.

* **Source Name \+ Author/Org**: Pasquale Pillitteri News / Pasquale Pillitteri  
* **Publication Date**: June 2026  
* **Direct Link**: [https://pasqualepillitteri.it/en/news/4016/odysseus-pewdiepie-local-ai-workspace](https://pasqualepillitteri.it/en/news/4016/odysseus-pewdiepie-local-ai-workspace)  
* **Confidence**: \[strong\]

### **Claim 7**

Brittle parsing operations prevent the native email engine from processing basic standard folders whose names contain space characters due to a failure to quote mailbox parameters in the backend IMAP client.

* **Source Name \+ Author/Org**: GitHub Issues / (Issue \#2156)  
* **Publication Date**: June 2026  
* **Direct Link**: [https://github.com/pewdiepie-archdaemon/odysseus/issues/2156](https://github.com/pewdiepie-archdaemon/odysseus/issues/2156)  
* **Confidence**: \[strong\]

### **Claim 8**

Path traversal vulnerabilities in the MCP OAuth configuration allowed users to read and write arbitrary files outside the authorized data directories because of unsanitized directory parameter expansions.

* **Source Name \+ Author/Org**: GitHub Issues / (Issue \#2267)  
* **Publication Date**: June 2026  
* **Direct Link**: [https://github.com/pewdiepie-archdaemon/odysseus/issues/2267](https://github.com/pewdiepie-archdaemon/odysseus/issues/2267)  
* **Confidence**: \[strong\]

### **Claim 9**

The excessive administrative permissions given to local agents create highly critical exploit routes where standard cross-site request forgery vulnerabilities can be abused to perform complete machine takeovers.

* **Source Name \+ Author/Org**: Dvuln Security Advisory / Jamieson O'Reilly  
* **Publication Date**: June 2026  
* **Direct Link**: [https://dvuln.com](https://dvuln.com)  
* **Confidence**: \[strong\]

### **Claim 10**

Docker deployments heavily limit the active capabilities of the AI agents by restricting headless browser processes and sandboxing script executions within host-bounded containers.

* **Source Name \+ Author/Org**: Samuel Gregory Walkthrough / Samuel Gregory  
* **Publication Date**: June 2026  
* **Direct Link**: [https://samuelgregory.co.uk/videos/i-tried-pewdiepies-odysseus-is-it-any-good](https://samuelgregory.co.uk/videos/i-tried-pewdiepies-odysseus-is-it-any-good)  
* **Confidence**: \[moderate\]

## **Competitive Landscape: The Open WebUI Conflict**

The strategic utility of Project Odysseus is most clearly understood when compared directly against Open WebUI, the dominant open-source platform for self-hosted model interaction.16 Within the developer community, two distinct perspectives have emerged regarding the structural relationship between these platforms.17

### **The Overlap and Redundancy Critique**

From one perspective, Odysseus represents a highly bloated, unoptimized duplicate of Open WebUI.18 This viewpoint highlights the platform's redundant implementation of standard chat interfaces, model API routing, and basic document Retrieval-Augmented Generation (RAG).17 Critics point to the platform's note-taking system, which spans over 5,200 lines of complex, unvetted Python and JavaScript code, compared to Open WebUI's highly optimized, modular \~700-line implementation.18 Furthermore, the addition of unrelated "offtopic" modules—such as multi-layered image editors with brushes, CalDAV calendar syncing, and background IMAP mail triage—is seen as unnecessary feature creep.2 This complexity can overwhelm the user interface and strain the small, early-stage open-source community tasked with maintaining the code.2

### **The Sovereign Innovation Argument**

Conversely, supporters argue that Odysseus offers a distinct, productivity-centric architecture that addresses fundamental limitations in Open WebUI.21 This perspective emphasizes that while Open WebUI restricts users to conversational sidebars and standard chat blocks, Odysseus integrates a dedicated "Document Editor Mode".21 This mode functions as an interactive word processor where the local model acts as an in-line collaborator rather than a detached chatbot.23 Additionally, the hardware-aware Cookbook simplifies local deployment by scanning system configurations and downloading targeted model weights with a single click—tasks that require manual CLI operations and external software in the Open WebUI ecosystem.2 Proponents also point out that Open WebUI imposes strict brand guidelines that prevent users from modifying its visual identity, whereas Odysseus provides a fully customizable framework under a copyleft AGPL-3.0 license.4

| Functional Capability | Open WebUI | Project Odysseus |
| :---- | :---- | :---- |
| **Primary License Model** | MIT (Non-rebrandable guidelines) | AGPL-3.0-or-later (Copyleft) |
| **Core Note Integration** | \~700 lines of highly optimized code | \~5,200 lines of monolithic logic |
| **Hardware Mapping & Serving** | Requires manual configurations / command line | Cookbook scanner with automatic quantization recommendations |
| **Writing Interaction** | Conversational sidebars / standard chat | Native "Document Editor Mode" with in-line edits |
| **Productivity Tools** | Limited to standard AI extensions | Monolithic Calendar, IMAP mail client, background image editor |
| **Community Support** | Large-scale, corporate, highly active | Early-stage, hobbyist, consumer-driven |

## **Operational Hardening and Conclusions**

The development of Project Odysseus illustrates a common trend in AI-assisted software generation: rapid, feature-dense feature expansion that comes at the cost of basic application security and system stability.13 While the workspace succeeds in providing an accessible interface for local model interactions, its integration of unvetted, LLM-generated code blocks makes it highly vulnerable to severe security exploits.13 These vulnerabilities must be resolved before the software can be safely recommended for production or sensitive data environments.9  
For institutions and power users utilizing Odysseus, several operational hardening guidelines must be enforced:

* **Isolate Agent Shell Execution**: Because local agents are granted direct system shell and file system access 23, the application must never run under administrative or root permissions on the host system.1 It should be strictly isolated within unprivileged, CPU/GPU-capped Docker containers or sandboxed virtual machines to prevent host-level lateral movement.24  
* **Restrict Access Network Boundaries**: By default, Docker Compose binds the Odysseus web interface strictly to the loopback interface (127.0.0.1).1 If remote or local network access is required, the application must be put behind a secure reverse proxy or private overlay network (such as Tailscale) utilizing locally-trusted SSL certificates generated via utilities like mkcert.26  
* **Enforce Authentication Integrity**: Administrators must disable open public registration endpoints within data/auth.json immediately after the initial installation.23 Additionally, setting the environment variable EMBEDDING\_BLOCK\_PRIVATE\_IPS=true is highly recommended to mitigate Server-Side Request Forgery risks across custom embedding routers.27  
* **Audit External Connectivity**: To maintain complete data privacy, users must avoid configuring external, proprietary API keys.28 The deployment should rely solely on local inference runtimes (such as Ollama or local vLLM instances) to guarantee that no query histories leave local hardware boundaries.1

For advanced environments, routing the workspace's outputs through a multi-model consensus layer can significantly improve reliability.12 This approach—modeled on workflows deployed by organizations like the Zero-Human Company—uses a five-model jury system to critique and verify outputs.12 The consensus process is moderated mathematically using a state equation designed to penalize hallucination and reward coherence:  
![][image1]  
where ![][image2] represents constructive coherence, ![][image3] represents destructive divergence, and ![][image4] represents the overall alignment of the output.12 Utilizing this structure to validate agent actions helps mitigate the risks of vibe-coded platforms while retaining their functional benefits.12

#### **Works cited**

1. PewDiePie AI Tool: How to Install PewDiePie Odysseus? \- Miraiyo, accessed June 27, 2026, [https://miraiyo.com/pewdiepie-ai-tool-how-to-install-pewdiepie-odysseus/](https://miraiyo.com/pewdiepie-ai-tool-how-to-install-pewdiepie-odysseus/)  
2. I tried PewDiePie's open-source AI workspace, and it's weirdly great, accessed June 27, 2026, [https://www.xda-developers.com/tried-pewdiepie-open-source-ai-workspace-odysseus-weirdly-great/](https://www.xda-developers.com/tried-pewdiepie-open-source-ai-workspace-odysseus-weirdly-great/)  
3. pewdiepie-archdaemon/odysseus: Self-hosted AI workspace. \- GitHub, accessed June 27, 2026, [https://github.com/pewdiepie-archdaemon/odysseus](https://github.com/pewdiepie-archdaemon/odysseus)  
4. pewdiepie-archdaemon/odysseus at selfh.st \- GitHub, accessed June 27, 2026, [https://github.com/pewdiepie-archdaemon/odysseus?ref=selfh.st](https://github.com/pewdiepie-archdaemon/odysseus?ref=selfh.st)  
5. Make the project AGPL \- Protect the Open Source · pewdiepie-archdaemon odysseus · Discussion \#1342 \- GitHub, accessed June 27, 2026, [https://github.com/pewdiepie-archdaemon/odysseus/discussions/1342](https://github.com/pewdiepie-archdaemon/odysseus/discussions/1342)  
6. Why use MIT license? · Issue \#235 · pewdiepie-archdaemon/odysseus \- GitHub, accessed June 27, 2026, [https://github.com/pewdiepie-archdaemon/odysseus/issues/235](https://github.com/pewdiepie-archdaemon/odysseus/issues/235)  
7. pewdiepie-archdaemon/odysseus at implicator.ai \- GitHub, accessed June 27, 2026, [https://github.com/pewdiepie-archdaemon/odysseus?ref=implicator.ai](https://github.com/pewdiepie-archdaemon/odysseus?ref=implicator.ai)  
8. odysseus/ACKNOWLEDGMENTS.md at dev · pewdiepie-archdaemon/odysseus \- GitHub, accessed June 27, 2026, [https://github.com/pewdiepie-archdaemon/odysseus/blob/dev/ACKNOWLEDGMENTS.md](https://github.com/pewdiepie-archdaemon/odysseus/blob/dev/ACKNOWLEDGMENTS.md)  
9. I Installed PewDiePie's Self-Hosted AI... Here's the Truth \- YouTube, accessed June 27, 2026, [https://www.youtube.com/watch?v=InKHg6WZ9-E](https://www.youtube.com/watch?v=InKHg6WZ9-E)  
10. Jamieson O'Reilly, accessed June 27, 2026, [https://theonejvo.com/](https://theonejvo.com/)  
11. Tuesday Morning Threat Report: Feb 10, 2026 TMTR | by Mark Maguire \- Medium, accessed June 27, 2026, [https://medium.com/@cyber\_securiti/tuesday-morning-threat-report-feb-10-2026-tmtr-41ef780358df](https://medium.com/@cyber_securiti/tuesday-morning-threat-report-feb-10-2026-tmtr-41ef780358df)  
12. Odysseus Has Landed: PewDiePie's Self-Hosted AI Revolution ..., accessed June 27, 2026, [https://medium.com/@brianroemmele/odysseus-has-landed-pewdiepies-self-hosted-ai-revolution-and-how-we-re-stress-testing-the-e8553b78f4f8](https://medium.com/@brianroemmele/odysseus-has-landed-pewdiepies-self-hosted-ai-revolution-and-how-we-re-stress-testing-the-e8553b78f4f8)  
13. Have you Guys Used PewDiePie's Odysseus AI? : r/theprimeagen \- Reddit, accessed June 27, 2026, [https://www.reddit.com/r/theprimeagen/comments/1tyln30/have\_you\_guys\_used\_pewdiepies\_odysseus\_ai/](https://www.reddit.com/r/theprimeagen/comments/1tyln30/have_you_guys_used_pewdiepies_odysseus_ai/)  
14. Odysseus Megathread. Information and conversation. : r/pewdiepie \- Reddit, accessed June 27, 2026, [https://www.reddit.com/r/pewdiepie/comments/1tu0nni/odysseus\_megathread\_information\_and\_conversation/](https://www.reddit.com/r/pewdiepie/comments/1tu0nni/odysseus_megathread_information_and_conversation/)  
15. Windows: Cookbook feature needs tmux for work · Issue \#162 · pewdiepie-archdaemon/odysseus \- GitHub, accessed June 27, 2026, [https://github.com/pewdiepie-archdaemon/odysseus/issues/162](https://github.com/pewdiepie-archdaemon/odysseus/issues/162)  
16. Home / Open WebUI, accessed June 27, 2026, [https://docs.openwebui.com/](https://docs.openwebui.com/)  
17. What Is Odysseus (Project Odysius)? PewDiePie's Open-Source Self-Hosted AI Workspace, accessed June 27, 2026, [https://www.mindstudio.ai/blog/what-is-odysseus-pewdiepie-open-source-ai-workspace](https://www.mindstudio.ai/blog/what-is-odysseus-pewdiepie-open-source-ai-workspace)  
18. Alternatives to Odysseus · pewdiepie-archdaemon odysseus · Discussion \#2058 \- GitHub, accessed June 27, 2026, [https://github.com/pewdiepie-archdaemon/odysseus/discussions/2058](https://github.com/pewdiepie-archdaemon/odysseus/discussions/2058)  
19. 10 Best AnythingLLM Alternatives in 2026: Reviewed & Compared, accessed June 27, 2026, [https://www.vellum.ai/blog/best-anythingllm-alternatives](https://www.vellum.ai/blog/best-anythingllm-alternatives)  
20. thoughts on odysseus? : r/LocalLLM \- Reddit, accessed June 27, 2026, [https://www.reddit.com/r/LocalLLM/comments/1tui7z7/thoughts\_on\_odysseus/](https://www.reddit.com/r/LocalLLM/comments/1tui7z7/thoughts_on_odysseus/)  
21. Odysseus – self-hosted AI workspace | Hacker News, accessed June 27, 2026, [https://news.ycombinator.com/item?id=48346693](https://news.ycombinator.com/item?id=48346693)  
22. Why not just use open webui? \- Hacker News, accessed June 27, 2026, [https://news.ycombinator.com/item?id=48346990](https://news.ycombinator.com/item?id=48346990)  
23. Install Odysseus \- self-hosted AI workspace. · GitHub, accessed June 27, 2026, [https://github.com/pewdiepie-odysseus/odysseus](https://github.com/pewdiepie-odysseus/odysseus)  
24. I Tried PewDiePie's Odysseus: Is it Any Good?, accessed June 27, 2026, [https://www.youtube.com/watch?v=6js5\_ljZeRs](https://www.youtube.com/watch?v=6js5_ljZeRs)  
25. odysseus/docs/setup.md at dev · pewdiepie-archdaemon/odysseus \- GitHub, accessed June 27, 2026, [https://github.com/pewdiepie-archdaemon/odysseus/blob/dev/docs/setup.md](https://github.com/pewdiepie-archdaemon/odysseus/blob/dev/docs/setup.md)  
26. pewdiepie-archdaemon/odysseus at teknikministeriet.se \- GitHub, accessed June 27, 2026, [https://github.com/pewdiepie-archdaemon/odysseus?ref=teknikministeriet.se](https://github.com/pewdiepie-archdaemon/odysseus?ref=teknikministeriet.se)  
27. Security \- Improper Authentication · Issue \#132 · pewdiepie-archdaemon/odysseus \- GitHub, accessed June 27, 2026, [https://github.com/pewdiepie-archdaemon/odysseus/issues/132](https://github.com/pewdiepie-archdaemon/odysseus/issues/132)  
28. Odysseus: PewDiePie's Local AI Workspace Taking On ChatGPT (2026), accessed June 27, 2026, [https://pasqualepillitteri.it/en/news/4016/odysseus-pewdiepie-local-ai-workspace](https://pasqualepillitteri.it/en/news/4016/odysseus-pewdiepie-local-ai-workspace)

[image1]: <data:image/png;base64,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>

[image2]: <data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAABAAAAAaCAYAAAC+aNwHAAABE0lEQVR4Xu3TP0tCURjH8SciKBIiBEkolGzR3oEQhDg0BrW3utpUIdHi2NDkElFtvYAImkRBh95BTkLUHtJgYH0f7rmmD8c/c/iDDxzOc+659/y5Iv8+EeziEGnMu/5lrLu2Nxk00cEDjnGPZ2zjCfn+6IEsoIQuTrA0XJYdfOJNPF+gD1fwjQNTC7OIR0fbQyngB6eYM7XB3OHMdm7hHS1smJrNtXjWfyHB28um35cVCZbbjx5VFT3xzDxN4mjjA5umNlXCCZS2x0U3Oms7V/EikyeI4gYxW9BcSrAHe7bgoseqt3HU/ZAEXlHDmqnpbTxHUcbfD0migS/c4ghXqCMnEx4Oo4OS2HdS8vcHzjLLyPwC1vkp/WcUoisAAAAASUVORK5CYII=>

[image3]: <data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAABIAAAAZCAYAAAA8CX6UAAAA+UlEQVR4Xu3Tv0sCcRjH8UdQUFRcBIWcGgShLdSlhsA5on/C/0caW9oaWoSChgbRv0FcKwJByKYCk9L38Xi/HtPLzeE+8ILjPndf+D53X5E4u+YMYywCppisrr9xj6r7QlSuMceJuV9BFx9omG4teQwwRNF0TkoY4REZ04VSwzvukDSdmxvRZ5xnN+ZcdB5tWwTiLPSFui2C6cjf83GTxRM+cWw6Lzn0ZPN8nBzgWfTrHoYrP/+ZTwu/eEDadF6i5pPAlehCl6bzEvXZy+iLzqdgulCORH80u60ULkTncitbFjnFi/hH4gdveBU9GjPRY9EU3VqcOPufJU75NY0EHNwQAAAAAElFTkSuQmCC>

[image4]: <data:image/png;base64,iVBORw0KGgoAAAANSUhEUgAAABAAAAAbCAYAAAB1NA+iAAABA0lEQVR4XmNgGAXowBOI/xOJi6B6sIKFQPwbiG3QxBmB2AiIHwJxEJocHAgC8WkgfgDE0qhScDAHiF3QBWFAH4g/AfEaIGaBioFoAyBmhfInQtVhBdEMED+WI4mBXAKylRvKBzlfACGNCkAK/wBxABBLArE8EM8E4lZkRbgAzP9/gfgJED8C4ldQPk4/IwNjIP7KgOp/XiBeBcRKUD4zVAwrgPkfOY7FgXgyEHNA+RFAnIWQRgUUGQBKJPMZsCcgGOAB4sVArIguAQKwALzLALEVG4hhgLgGZBkGwBaAMACK/wogfg3Elmhy4Oh5xoDIJMhRCMK/kOR2ADEnRNsoGAVUBAB1QjwbjaJGWAAAAABJRU5ErkJggg==>