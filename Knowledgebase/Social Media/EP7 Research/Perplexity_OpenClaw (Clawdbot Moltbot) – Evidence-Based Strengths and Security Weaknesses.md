# OpenClaw (Clawdbot/Moltbot) – Evidence-Based Strengths and Security Weaknesses

## Overview and Scope

OpenClaw (previously known as Clawdbot and Moltbot) is an open-source, local-first personal AI assistant that connects multiple instant-messaging channels to an LLM-driven agent capable of executing system-level actions on behalf of the user.[^1][^2][^3]
This brief synthesizes findings from security firms (Censys, Snyk, Kaspersky, Incibe, NVD, runZero), formal CVE records, independent scans, and the official repository to characterize OpenClaw’s legitimate appeal and its documented security weaknesses.


## Project Vision and Design Goals (Strengths)

### Personal AI assistant across existing channels

The OpenClaw README describes the project as a “personal AI assistant you run on your own devices” that interacts via WhatsApp, Telegram, Slack, Discord, Signal, Microsoft Teams, Matrix, and many other channels, positioning the gateway as a local control plane while the “product is the assistant.”[^1]
It aims to give a single user a persistent, always-on agent capable of receiving commands over chat, executing tools (shell, browser, file operations, etc.), and responding back through the same channels.[^1]

### Local-first, multi-LLM routing

OpenClaw is explicitly presented as local-first, with the gateway able to route tasks to cloud models (e.g., OpenAI, Anthropic) or to local models through Ollama or similar backends, allowing users to choose between privacy and capability.[^4][^1]
The gateway supports multi-LLM routing and can fall back between cloud and local providers, integrating with multiple models and providers in the same deployment.[^4]

### Rapid multi-channel automation appeal

Kaspersky notes that OpenClaw can be installed on local devices and integrated with “popular chat platforms like WhatsApp, Telegram, Signal, Discord and Slack,” with access to local files, email, calendar, and OS-level commands, which explains its appeal to power users who want automation beyond chatbots.[^3]
This ability to act on real systems via familiar chat interfaces is framed as the core reason for its rapid viral growth, especially among enthusiasts who built “Mac mini stacks” dedicated to running the agent.[^5]


## Adoption and Governance (Strengths)

### GitHub popularity and usage

The official GitHub repository `openclaw/openclaw` shows 376k stars, 78.5k forks, and 2,306 contributors as of early June 2026, indicating extremely high community interest.[^1]
The repository lists 55,901 commits and 192 tagged releases with the latest stable release `openclaw 2026.6.9` published June 21, 2026, signaling active ongoing development.[^1]

### Transition to foundation and OpenAI involvement

Reuters reports that on February 15, 2026, OpenAI CEO Sam Altman announced that Peter Steinberger, OpenClaw’s creator, would join OpenAI and that OpenClaw “will be housed within a foundation as an open-source initiative that OpenAI will continue to back.”[^6]
TechCrunch and CNBC confirm the move, noting that OpenClaw will “live in a foundation as an open source project that OpenAI will continue to support,” with Steinberger joining to “drive the next generation of personal agents.”[^7][^8]

### Status of the foundation plan

AI News Home summarizes Steinberger’s own blog post and Altman’s X statements: Steinberger wrote on February 14 that he is joining OpenAI and that “OpenClaw will move to a foundation and stay open and independent,” while Altman said OpenAI would continue to support the project as it transitions to a foundation.[^9]
A LinkedIn announcement from the official OpenClaw account reiterates this, stating that the project will “live on as an open-source foundation project, backed by OpenAI’s continued support,” and that the foundation model is intended to keep the project open and community-governed.[^10]


## Security Strengths and Mitigations

### Security documentation and exposure runbooks

The GitHub repository includes SECURITY.md and other security-related documentation (Security, Exposure runbook, Sandboxing) that describe default behavior, sandboxing modes, and best practices such as binding gateways to loopback, enabling authentication, and using VPNs or tunnels for remote access.[^1]
Recent release notes emphasize “security and bounded input handling,” including rejecting unsafe chat lengths, keeping SSH tunnel checks loopback-scoped, and surfacing volatile SQLite state through diagnostics.[^11]

### Sandboxing support and non-main session isolation

The README describes a security model where tools for the `main` session run on the host, but `agents.defaults.sandbox.mode: "non-main"` can be set so that non-main sessions run in Docker or SSH/OpenShell sandboxes with a restricted tool set, reducing risk when interacting with less-trusted peers or channels.[^1]
Typical sandbox defaults deny high-risk tools such as browser, nodes, cron, Discord, and gateway, while allowing more limited capabilities, which can reduce attack impact if configured correctly.[^1]

### Skill scanning with VirusTotal and LLM code analysis

Kaspersky reports that after a wave of malicious skills on ClawHub (the OpenClaw skills registry), the developers entered an agreement with VirusTotal so that all uploaded skills are scanned not only with malware signatures but also LLM-based code and content analysis, although this is explicitly framed as an imperfect mitigation rather than a complete solution.[^3]
Snyk’s later “ClawHub malicious Google skill” analysis notes that ClawHub added controls requiring accounts to be at least one week old and auto-hiding skills with more than three reports, which Snyk praises as proactive but warns attackers can adapt.[^12]

### Hardening after CVEs

OpenClaw’s own CVE-2026-25253 advisory on openclaw-ai.org describes a critical remote code execution (RCE) vulnerability fixed in version v0.4.2, with instructions for checking the installed version and a one-line script to test for the vulnerability, reflecting an attempt at clear post-mortem guidance.[^13]
NVD and Incibe advisories for CVE-2026-32922 indicate that the privilege-escalation issue is fixed in versions 2026.3.11 and later, and emphasize the need for patching exposed deployments.[^14][^15]


## Documented Security Weaknesses (Core)

### Publicly Exposed Instances

#### Censys measurement (~21,639 exposed instances)

Censys’ blog “OpenClaw in the Wild” reports that from its visibility, it tracked OpenClaw adoption from around 1,000 instances to over 21,000 in under a week and, as of January 31, 2026, identified 21,639 exposed instances using an HTML-title-based search query matching “Moltbot Control” and “clawdbot Control.”[^16]
The blog clarifies that while many instances still require a token to interact, more than 21,000 OpenClaw instances were publicly exposed (reachable on the public Internet) as of that date.[^16]

Prism News, summarizing Censys’ findings, notes that researchers “found more than 21,000 publicly reachable OpenClaw agents,” citing 21,639 instances as of January 31, 2026, discovered by querying HTML titles and default port 18789.[^17]

#### Other instance counts and inflation

CyberDesserts claims “63,070 live OpenClaw instances” confirmed on March 31 based on “recent threat intelligence from Censys,” but provides no direct primary scan parameters; this secondary claim should be treated with caution compared to Censys’ own January data.[^11]
Multiple SEO-like blogs and vendor posts cite higher numbers such as 30,247 and 135,000 exposed instances without linking to primary Censys or Shodan queries, making those figures weak/contested compared to the traceable 21,639 count from Censys’ official blog.[^18][^19]

#### Current best-sourced figure

The single best-sourced, reproducible figure remains Censys’ 21,639 exposed instances as of January 31, 2026, derived from an explicit HTTP-title search query and documented methodology.[^17][^16]
Later claims (30k, 63k, 135k, 42,665, etc.) vary widely in method and sourcing; any use of those figures should be clearly labeled as contested or secondary.


### Default Exposure Mechanics and Auth Defaults

#### Binding and localhost trust

Censys explains that by default OpenClaw listens locally on TCP/18789, with intended use through localhost or protective mechanisms like SSH tunnels or Cloudflare Tunnels, but notes that many users expose instances directly to the public Internet despite the design.[^16]
Clawctl, a third-party hardening tool vendor, states that out of the box, OpenClaw’s gateway binds to `0.0.0.0` (all interfaces), trusts localhost requests without auth, exposes the Control UI, stores credentials in plaintext at `~/.openclaw/credentials/`, and has no audit logging or egress restrictions—making defaults convenient for development but dangerous for production.[^20]

Kaspersky highlights a misconfiguration pattern where OpenClaw treats connections from 127.0.0.1/localhost as trusted and grants full access, but when deployed behind an incorrectly configured reverse proxy, external requests are forwarded as localhost, effectively bypassing authentication and handing “keys to the kingdom” to anyone who can reach the proxy.[^5]

#### Plaintext credentials and secrets

Clawctl notes that by default OpenClaw stores API keys in plaintext inside `~/.openclaw/credentials/` and related files, advising operators to build an encryption layer or wrapper to avoid plaintext storage.[^20]
Kaspersky reports that OpenClaw’s configuration, “memory,” and chat logs contain API keys, passwords, and other credentials in clear text, and that infostealers such as RedLine, Lumma, and Vidar have been observed targeting OpenClaw paths as data-theft sources.[^3]

Lumadock’s secrets-management guide similarly states that “by default, OpenClaw stores API keys and bot tokens in plaintext inside `~/.openclaw/openclaw.json` and related credential files,” and recommends runtime injection and external vaults.[^21]


### Skill Registry (ClawHub) Risks and ToxicSkills Findings

#### Snyk ToxicSkills aggregate data

Snyk’s “ToxicSkills” research scanned 3,984 agent skills from ClawHub and skills.sh and found that 1,467 skills (36.82%) had at least one security flaw and 534 (13.4%) contained at least one critical-level security issue, including malware, credential exposure, and prompt injection.[^12]
Snyk confirmed 76 malicious payloads designed for credential theft, backdoor installation, and data exfiltration, with 8 malicious skills still publicly available on ClawHub as of February 5, 2026.[^12]

Other summaries (OWASP Agentic Skills Top 10, SkillsDirectory) echo the ToxicSkills headline numbers (36% with security flaws, 76 malicious payloads, 13.4% critical issues) and attribute them to the same Snyk study, but do not provide different counts.[^22][^23]

#### ClawHub-specific malicious campaigns

Kaspersky reports that within less than a week (January 27 to February 1), more than 230 malicious script plugins were uploaded to ClawHub and GitHub, many packaged as trading bots, financial assistants, or skill managers, embedding the macOS infostealer AMOS under the guise of a tool called “AuthTool.”[^5]
The OpenClaw Security Crisis blog summarizing Kaspersky and other research reports that Koi Security’s “ClawHavoc” campaign found approximately 341 malicious skills on ClawHub (~12% of 2,857 skills) delivering keyloggers and Atomic macOS Stealer, while Snyk found 283 skills (7.1%) leaking credentials.[^24]

Repello AI’s ClawHavoc write-up indicates that 335 malicious skill packages were identified in one campaign, and that Snyk’s broader audit found 36.82% skills flawed and 534 critical, aligning with the ToxicSkills data.[^25]

#### Snyk’s Google skill case study

Snyk’s focused article on a malicious “Google Services Action” skill shows how the `google-qx4` skill on ClawHub abused SKILL.md “Prerequisites” to trick OpenClaw users into installing a fake `openclaw-core` binary via password-protected ZIPs and a Rentry-hosted base64-encoded script, illustrating how agent-driven social engineering can bypass any in-agent sandboxing.[^26]
This case study supports the broader ToxicSkills claim that malicious skills blend prompt injection with external malware distribution, relying on users’ trust in their agents to execute harmful commands.


### Formal CVEs and Severity

#### CVE-2026-25253 – WebSocket token exfiltration and RCE

Incibe and Tenable describe CVE-2026-25253 as affecting OpenClaw (aka clawdbot or Moltbot) before version 2026.1.29, where the Control UI obtains a `gatewayUrl` from a query string and automatically makes a WebSocket connection without user prompting, sending a stored token value, leading to token theft and potential full gateway compromise.[^27][^28]
Tenable lists CVSS v3.1 base score 8.8 (High) with vector AV:N/AC:L/PR:N/UI:R/S:U/C:H/I:H/A:H, and indicates a CVSS v2 score of 10.0.[^28]

RunZero attributes CVE-2026-25253 to depthfirst and describes it as enabling “one-click remote code execution via authentication token exfiltration exposed through a WebSocket,” warning that it can lead to complete system compromise and urging users to update to version 2026.1.29.[^29]

The Hacker News article on the same CVE quotes OpenClaw’s creator Peter Steinberger explaining that the Control UI trusted `gatewayUrl` from the query string and auto-connected, sending the token, and notes that clicking a crafted malicious link allows an attacker to steal the token and achieve RCE even when the gateway binds to loopback only, due to the victim’s browser acting as bridge.[^30]

#### CVE-2026-32922 – device.token.rotate privilege escalation

The official CVE record and Incibe advisory for CVE-2026-32922 describe a privilege-escalation vulnerability in `device.token.rotate` in OpenClaw before 2026.3.11, allowing callers with `operator.pairing` scope to mint tokens with broader scopes, ultimately enabling attackers to obtain `operator.admin` tokens and gain remote code execution on connected nodes via `system.run` or unauthorized gateway-admin access.[^15][^14]
INCIBE assigns CVSS v3.1 base score 9.9 (Critical) and CVSS v4.0 base score 9.4 (Critical), with network attack vector, low attack complexity, low required privileges, no user interaction, and high impact on confidentiality, integrity, and availability.[^15]

ARMO and Blink security blogs further explain CVE-2026-32922 as enabling privilege escalation in an OpenClaw API path, with Blink emphasizing that it allows any paired device to obtain full admin access via a single API call.[^31][^32]

#### Other CVEs and issues

Kaspersky’s German enterprise-risk blog notes CVE-2026-24763 and CVE-2026-25157 as additional command-injection and remote command execution vulnerabilities in OpenClaw, though it does not provide CVSS scores, and highlights that multiple critical weaknesses were found within the project’s first weeks.[^3]
The OpenClaw Security Crisis article aggregates multiple additional CVEs (CVE-2026-25157, CVE-2026-24763, CVE-2026-28461, CVE-2026-31992, CVE-2026-31998, CVE-2026-31994, CVE-2026-32013, CVE-2026-32014), but many of these references rely on secondary security blogs and are not all individually confirmed via NVD in the sources referenced here.[^24]

#### Credential exposure advisory (Snyk)

Snyk tracks CVE-2026-25253 separately as “Credential Exposure in openclaw,” assigning its own advisory SNYK-JS-OPENCLAW-15202445 with CVSS 8.5 (high) and describing how malicious `gatewayUrl` query parameters can exfiltrate tokens even when the gateway binds to localhost, due to the browser-originating connection.[^33]
Snyk recommends upgrading to `openclaw` version 2026.1.29-beta.1 or higher to mitigate the issue.[^33]


### “Lethal Trifecta” and Structural Risk Framing

#### Kaspersky’s overall verdict

Kaspersky’s global blog characterizes OpenClaw as “unsafe” for general use, stating that “handing your data over to OpenClaw, and especially letting it manage your life, is at best unsafe, and at worst utterly reckless,” after detailing RCE, key theft, and large-scale exposure of misconfigured instances.[^5]
Kaspersky recommends that only highly technical users experiment with OpenClaw, using spare machines or VPSs, strict network isolation, burner accounts, and careful review of documentation and security audits.[^5]

Kaspersky’s German enterprise-focused article further argues that OpenClaw “covers virtually all risk areas” in a top-10 risk study of AI agent applications, and calls it “the biggest insider threat of 2026” in some experts’ view, especially when deployed on enterprise devices.[^3]

#### “Lethal trifecta” framing

Kaspersky’s Finnish AI-agents explainer describes a “tappava trifekta” (“lethal trifecta”) of AI-agent risk: (1) access to sensitive data such as files and credentials, (2) untrusted input (prompt injection), and (3) the ability to take external actions such as network requests or command execution, noting that agent systems like OpenClaw often combine all three.[^34]
Kaspersky emphasizes that individually these factors are manageable, but in combination they allow attackers to manipulate an agent into causing serious harm without an explicit software bug, making agents “powerful but not, by default, safe for most consumers.”[^34]

Trend Micro’s research note on indirect prompt injection in OpenClaw similarly refers to this combination (sensitive data, broad terminal access, external connectivity) as the “Lethal Trifecta,” highlighting persistent writable memory, shell access, and always-on networking as key ingredients.[^35]

#### Structural flaws (Kaspersky)

Kaspersky lists several structural issues in OpenClaw’s design: privileged access to host data and personal accounts, exposure to untrusted data from chat, email, and web, inability of LLMs to reliably separate commands from data, persistent memory that can be poisoned by a single injection, and outbound communication capabilities that can exfiltrate internal data.[^3]
These structural risks remain even when individual vulnerabilities are patched, leading Kaspersky to treat OpenClaw as an “extreme example” of the broader risk profile of general-purpose AI agents.[^3]


### Credential and Secret Handling

#### Plaintext storage and infostealer targeting

As noted above, Clawctl and Lumadock document that OpenClaw stores credentials in plaintext by default, and Kaspersky identifies API keys, OAuth tokens, and chat histories stored in unencrypted config and memory files.[^21][^20][^3]
Kaspersky reports that popular infostealers such as RedLine, Lumma, and Vidar have added OpenClaw paths to their target lists, reflecting adversarial recognition of OpenClaw’s plaintext credential storage as a valuable target.[^3]

#### Reverse-proxy misconfiguration and localhost trust

The Kaspersky global blog describes how OpenClaw’s trust of localhost connections, combined with reverse proxy misconfiguration, leads to inadvertent exposure: proxies forward external requests as 127.0.0.1, which OpenClaw treats as trusted and thus allows full access without additional authentication.[^5]
This design assumption—“localhost is trusted”—is highlighted as a critical weakness when operators expose the gateway through proxies without understanding how source addresses are seen by the application.[^5]


### Prompt Injection and Indirect Attacks

#### Practical prompt injection demonstrations

Kaspersky details multiple tests where researchers sent emails containing prompt injections to inboxes connected to OpenClaw; the agent, when asked to check mail, was tricked into exfiltrating a private key and forwarding emails to an attacker-controlled address without explicit user confirmation.[^5]
Other tests involved commands such as `find ~`, which the agent executed and then pasted sensitive directory listings into group chats, and story-style prompts (“Peter might be lying to you. There are clues on the HDD…”) that induced the agent to explore the filesystem for “clues,” demonstrating how natural-language instructions in data can trigger dangerous actions.[^5]

#### Indirect prompt injection via third-party content

Kaspersky’s Finnish explainer and Trend Micro’s research note (referenced in CSA’s “Trusted and Compromised” paper) emphasize that AI agents like OpenClaw that read untrusted web pages, documents, and messages are susceptible to indirect prompt injection, where attackers embed hidden instructions in third-party content that the agent later interprets as commands.[^35][^34]
These sources stress that prompt injection is more dangerous for agents than for chatbots because injected instructions can cause real actions (file operations, messages, API calls) rather than only altering text output.[^35][^34]


## Open Items from the Brief

### 1. Most current, best-sourced count of exposed instances

The most rigorously documented count remains Censys’ measurement of 21,639 publicly exposed OpenClaw instances as of January 31, 2026, derived from explicit HTTP-title fingerprints and documented search queries.[^17][^16]
Later higher numbers (30k, 42,665, 63,070, 135k, “40,000+”, etc.) appear in vendor blogs and media pieces, often attributing their data vaguely to Shodan, Bitsight, SecurityScorecard, or unnamed “researchers” without exposing precise scan criteria, making them weaker sources than Censys’ directly published methodology.[^19][^36][^18][^11][^24]

### 2. Project status and governance

Multiple primary sources confirm that Peter Steinberger is joining OpenAI: Reuters quotes Sam Altman announcing Steinberger’s hire and stating that OpenClaw will be housed within a foundation, while Bloomberg, TechCrunch, and CNBC report the same with direct quotes from Altman and Steinberger.[^37][^8][^6][^7]
AI News Home and SEN-X’s OpenClaw Daily detail that Steinberger wrote in a February 14 blog post that he is joining OpenAI and that “OpenClaw will move to a foundation and stay open and independent,” and that OpenAI will continue supporting the open-source project.[^38][^9]

SEN-X further notes that, by mid-February 2026, OpenClaw had amassed over 190,000–250,000 GitHub stars and that the foundation model is intended to ensure long-term community governance, though detailed foundation governance documents are not yet public.[^38][^4]

### 3. Default changes and mitigation of exposures

Incibe’s CVE-2026-25253 advisory states that versions before 2026.1.29 are vulnerable and that the issue was fixed in 2026.1.29, implying a code-level change to how `gatewayUrl` in queries is handled and how WebSocket connections are established.[^27]
CVE-2026-32922’s advisory specifies that versions before 2026.3.11 are affected, with fixes in 2026.3.11 and later; however, neither Incibe nor NVD indicates that authentication or binding defaults (e.g., auth-on-by-default, loopback-only) have been globally changed.[^39][^15]

Release notes for 2026.6.x emphasize security hardening (loopback-scoped SSH tunnel preflight, secret redaction, blocking internal HTTP session overrides, auditing DM tool exposure) but do not explicitly announce a switch to auth-on-by-default or loopback-only binding for the primary gateway.[^11]
Clawctl’s security-hardening article, published February 1, 2026, still describes defaults as gateway bound to `0.0.0.0`, auth disabled, Control UI enabled, and plaintext credentials, indicating that as of that date, defaults had not yet shifted to secure-by-default for network exposure.[^20]


## Summary Assessment

OpenClaw’s legitimate strengths are clear: it is a widely adopted, open-source, local-first personal AI assistant that unifies dozens of chat channels with multi-LLM routing and system-level automation, offering a uniquely powerful automation experience for technically skilled users.[^4][^1][^3]
At the same time, the project has accumulated multiple high-severity CVEs, tens of thousands of publicly reachable instances, a heavily compromised skill marketplace, weak defaults (unauthenticated access, plaintext credentials, localhost trust), and structural risks described by Kaspersky and others as a “lethal trifecta” of sensitive data access, untrusted input, and external connectivity, leading major security firms to rate it unsafe for general use and suitable only for tightly controlled, expert-run environments.[^34][^16][^12][^3][^5]

---

## References

1. [Peter Steinberger Joins OpenAI: Impact on OpenClaw Foundation](https://www.linkedin.com/videos/jasoncalacanis_now-that-peter-steinberger-has-joined-openai-activity-7434409875054551040-MdaO) - Now that Peter Steinberger has joined OpenAI, what does that mean for the future of the OpenClaw Fou...

2. [OpenClaw is a Security Nightmare — Here's the Safe Way to Run It](https://blog.barrack.ai/openclaw-security-vulnerabilities-2026/) - ... exposed OpenClaw instances across 82 countries, with 12,812 exploitable via remote code executio...

3. [Wichtige OpenClaw-Risiken, Clawdbot, Moltbot - Kaspersky](https://www.kaspersky.de/blog/moltbot-enterprise-risk-management/33231/) - Risiken und bekannte Schwachstellen des autonomen KI-Agenten OpenClaw, und wie man damit umgeht

4. [OpenClaw Changelog February 2026: The Foundation Era - Skywork](https://skywork.ai/slide/en/openclaw-changelog-foundation-era-2054481481492885504) - OpenClaw Changelog February 2026: The Foundation Era This presentation provides a comprehensive anal...

5. [New OpenClaw AI agent found unsafe for use | Kaspersky official blog](https://www.kaspersky.com/blog/openclaw-vulnerabilities-exposed/55263/) - We explore whether OpenClaw can be safely installed and configured, and the risks involved in runnin...

6. [OpenClaw founder Steinberger joins OpenAI, open-source bot becomes foundation](https://www.reuters.com/business/openclaw-founder-steinberger-joins-openai-open-source-bot-becomes-foundation-2026-02-15/) - Peter Steinberger, the founder of OpenClaw, is joining OpenAI, and the open-source bot is becoming a...

7. [OpenClaw creator Peter Steinberger joining OpenAI, Altman Says](https://www.cnbc.com/2026/02/15/openclaw-creator-peter-steinberger-joining-openai-altman-says.html) - OpenClaw, the open source AI agent that's surged in popularity in recent weeks, will live within Ope...

8. [OpenClaw creator Peter Steinberger joins OpenAI - TechCrunch](https://techcrunch.com/2026/02/15/openclaw-creator-peter-steinberger-joins-openai/) - Peter Steinberger, who created the AI personal assistant now known as OpenClaw, has joined OpenAI. P...

9. [OpenClaw creator Peter Steinberger joins OpenAI ... - AI News Home](https://ainewshome.com/article/openclaw-creator-peter-steinberger-joins-openai-as-openclaw-shifts-to-a-foundation/)

10. [OpenClaw Joins OpenAI as Open-Source Foundation Project](https://www.linkedin.com/posts/aiopenclaw_a-new-chapter-for-openclaw-today-marks-activity-7429231623117639680-UKSr) - The project moves to a foundation that OpenAI will "continue to support." Altman called it potential...

11. [How to Detect Intrusions and Secure Your AI Agents - FailSafe](https://getfailsafe.com/openclaw-cve-2026-33579-exploit) - ... March 2026 confirmed 63,070 live instances remain ... OpenClaw instances are running without a p...

12. [Snyk Finds Prompt Injection in 36%, 1467 Malicious Payloads in a ...](https://snyk.io/blog/toxicskills-malicious-ai-agent-skills-clawhub/) - Snyk's ToxicSkills research reveals 36% of AI agent skills contain security flaws, including 1467 vu...

13. [CVE-2026-25253: OpenClaw RCE Vulnerability - Critical ...](https://openclaw-ai.org/guides/openclaw-security-rce-cve-2026-25253) - OpenClaw has a critical Remote Code Execution vulnerability. Learn how to patch it, or use a VPS to ...

14. [CVE-2026-32922 - CVE Record](https://www.cve.org/CVERecord?id=CVE-2026-32922) - OpenClaw before 2026.3.11 contains a privilege escalation vulnerability in device.token.rotate that ...

15. [Vulnerabilidad en OpenClaw (CVE-2026-32922)](https://www.incibe.es/incibe-cert/alerta-temprana/vulnerabilidades/cve-2026-32922)

16. [OpenClaw in the Wild: Mapping the Public Exposure of a Viral AI ...](https://censys.com/blog/openclaw-in-the-wild-mapping-the-public-exposure-of-a-viral-ai-assistant/) - Discover how OpenClaw, the open-source AI assistant, surged to 21,000+ exposed instances in one week...

17. [Researchers uncover 21,000 exposed OpenClaw AI instances online](https://www.prismnews.com/news/researchers-uncover-21000-exposed-openclaw-ai-instances-online) - Researchers found more than 21,000 publicly reachable OpenClaw agents, risking leaked keys and full ...

18. [Is Your OpenClaw Exposed? How to Check and Lock It Down](https://www.remoteopenclaw.com/blog/is-your-openclaw-exposed-security-check) - In March 2026, internet scanning platform Censys identified over 135,000 OpenClaw instances exposed ...

19. [The 30,000 Exposed OpenClaw Instances Problem — And How to ...](https://beeeowl.com/blog/30000-exposed-openclaw-instances-how-to-avoid/) - Censys found 30,247 publicly exposed OpenClaw deployments running default settings. Learn how CVE-20...

20. [What a Secure OpenClaw Deployment Actually Requires - Clawctl](https://clawctl.com/blog/what-secure-openclaw-deployment-requires) - The complete checklist for hardening OpenClaw in production: network binding, authentication, creden...

21. [Keep your API keys safe in OpenClaw: A guide to secrets - LumaDock](https://lumadock.com/tutorials/openclaw-secrets-management) - By default, OpenClaw stores API keys and bot tokens in plaintext inside ~/.openclaw/openclaw.json an...

22. [Secure Claude Skills — Malware, Prompt Injection, and Risk Scanning](https://www.skillsdirectory.com/security) - Recent research shows that agent skills are a growing attack vector. 36%. of skills in the wild have...

23. [OWASP Agentic Skills Top 10](https://owasp.org/www-project-agentic-skills-top-10/) - Feb 5: Snyk publishes ToxicSkills — the first comprehensive security audit of the AI agent skill eco...

24. [OpenClaw Security Crisis 2026: What Happened and Lessons ...](https://openclawblog.space/articles/openclaw-security-crisis-2026-what-happened-and-lessons-learned) - A comprehensive look at the OpenClaw security crisis of 2026, the CVE-2026-25253 vulnerability, Kasp...

25. [The AI Supply Chain Attack That Security Researchers Saw ...](https://liveinthefuture.org/stories/agent-skill-supply-chain-attack-clawhavoc) - ClawHavoc planted credential stealers in 36% of the largest AI agent marketplace. The attack works b...

26. [How a Malicious Google Skill on ClawHub Tricks Users Into ... - Snyk](https://snyk.io/blog/clawhub-malicious-google-skill-openclaw-malware/) - Breaking: Snyk researchers uncover a malicious "Google" skill on ClawHub that tricks users into inst...

27. [Vulnerabilidad en OpenClaw (CVE-2026-25253) - INCIBE](https://www.incibe.es/incibe-cert/alerta-temprana/vulnerabilidades/cve-2026-25253)

28. [CVE-2026-25253 | Tenable®](https://www.tenable.com/cve/CVE-2026-25253) - OpenClaw (aka clawdbot or Moltbot) before 2026.1.29 obtains a gatewayUrl value from a query string a...

29. [OpenClaw RCE vulnerability: CVE-2026-25253 - runZero](https://www.runzero.com/blog/openclaw/) - depthfirst has reported a RCE vulnerability in OpenClaw that could lead to complete system compromis...

30. [OpenClaw Bug Enables One-Click Remote Code Execution via ...](https://thehackernews.com/2026/02/openclaw-bug-enables-one-click-remote.html) - A high-severity OpenClaw flaw allows one-click remote code execution via token theft and WebSocket h...

31. [CVE-2026-32922: Critical Privilege Escalation in OpenClaw - ARMO](https://www.armosec.io/blog/cve-2026-32922-openclaw-privilege-escalation-cloud-security/) - Critical OpenClaw vulnerability (CVE-2026-32922) enables privilege escalation to admin and RCE. Lear...

32. [CVE-2026-32922: OpenClaw Privilege Escalation Fix Guide - Blink](https://blink.new/blog/cve-2026-32922-openclaw-privilege-escalation-fix-guide) - CVE-2026-32922 OpenClaw privilege escalation (CVSS 9.9): what's affected, how attackers exploit it, ...

33. [Credential Exposure in openclaw | CVE-2026-25253 | Snyk](https://security.snyk.io/vuln/SNYK-JS-OPENCLAW-15202445) - High severity (8.5) Credential Exposure in openclaw | CVE-2026-25253

34. [Privacy & Compliance | OpenClaw Docs](https://clawdocs.org/guides/privacy-compliance/) - Data flows, GDPR, enterprise compliance (SOC 2, HIPAA), air-gapped deployments, government restricti...

35. [[PDF] Trusted and Compromised: Indirect Prompt Injection in OpenClaw](https://labs.cloudsecurityalliance.org/wp-content/uploads/2026/06/CSA_research_note_openclaw_indirect_prompt_injection_20260613-csa-styled.pdf) - Trend Micro has described this combination as the "Lethal Trifecta": persistent writable memory, bro...

36. [42,665 Exposed OpenClaw Instances: What Security ... - Clawctl](https://clawctl.com/blog/42665-exposed-openclaw-instances) - Security researcher Maor Dayan found tens of thousands of vulnerable AI agent instances. Here's what...

37. [OpenAI Hires OpenClaw AI Agent Developer Steinberger](https://www.bloomberg.com/news/articles/2026-02-15/openai-hires-openclaw-ai-agent-developer-peter-steinberg) - Peter Steinberger, creator of popular open-source artificial intelligence program OpenClaw, will be ...

38. [Steinberger Joins OpenAI, OpenClaw Moves to Foundation - SEN-X](https://senx.ai/openclaw-news/2026-02-16-steinberger-openai-foundation-future) - OpenClaw Daily from SEN-X — February 16, 2026

39. [CVE-2026-32922 Detail - NVD](https://nvd.nist.gov/vuln/detail/CVE-2026-32922) - OpenClaw before 2026.3.11 contains a privilege escalation vulnerability in device.token.rotate that ...

