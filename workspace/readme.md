# Workspace Coordination Hub

*Kompakte Version (alle wichtigen Infos enthalten)*

## 1️⃣ Purpose

Zentrale Orientierung für Entwicklung, Dateirollen und LLM-Arbeitsprozess im Workspace.

---

## 2️⃣ Document Hierarchy (WP-5 Active)

### **Primary (Single Source of Truth)**

Diese Dokumente sind **verbindlich** und immer aktuell:

| File                     | Purpose                                                  |
| ------------------------ | -------------------------------------------------------- |
| **Status.md**            | Vision, Milestones, aktueller Fortschritt, offene Themen |
| **WP5_Master_Design.md** | Aktive Spezifikation für WP-5 (External LLM Adapters)    |
| **LOG.md**               | Chronologische Historie aller Sessions                   |
| **Header_Template.md**   | Aktueller Header-Standard V1.4                           |

---

### **Archived (nicht mehr verändert, nur Referenz)**

Diese Dokumente bleiben bestehen, aber **werden nicht mehr gepflegt**:

| File                        | Status                                               |
| --------------------------- | ---------------------------------------------------- |
| **Phase2_Detailed_Spec.md** | Archiv der Phase-2-Spezifikation, nicht mehr aktuell |
| **WP4_Master_Design.md**    | Gateway Governance abgeschlossen & eingefroren       |

---

### **Outdated (aktuell bewusst NICHT gepflegt, nach WP-5 aktualisiert)**

| File                     | Status                                                    |
| ------------------------ | --------------------------------------------------------- |
| **Architecture.md**      | Veraltet (Phase-2-Struktur); Update nach Sprint-4         |
| **File_Descriptions.md** | Veraltet; Builder regeneriert nach Sprint-4               |
| **docs/architecture/**   | Auto-generierte IST-Modelle, nicht aktualisiert seit WP-4 |

**Hinweis:**
Veraltete Dokumente dürfen **kein Input für WP-5-Entscheidungen** sein.
Sie bleiben nur als strukturelle Orientierung.

---

## 3️⃣ LLM Start Protocol (Kurzfassung)

### **Pflicht: Immer Status.md laden**

```
fs-local:read_text_file → workspace/Status.md
```

### **Context Load Reihenfolge**

1. **Project Knowledge** (Cursor/Claude)
2. Falls nicht vorhanden → MCP `fs-local`
3. Große Files nur mit `head` / `tail` laden

### **Token Essentials**

* MCP-Calls erzeugen 6–8k Token Overhead (Tool-Definitionen)
* Vermeide Mehrfachladen derselben Datei
* LOG.md nur in `tail:50` lesen
* Code nur gezielt mit `head/tail`, niemals komplett

**Niemals verwenden:**

* kein `bash_tool`, kein `curl`, keine doppelten Reads

---

## 4️⃣ 6-Eyes Workflow (ultrakomprimiert)

**ChatGPT** designt & entscheidet.
**Claude** implementiert mit V1.4-Header, Smoke-Test und Rollback.
**Mirko** testet und reviewed produktionsnah.
Ein Chat = ein Modul. Vor Umsetzung immer gemeinsam abstimmen.

---

## 5️⃣ Auto-Generated Architecture (Kurzversion)

### **Architektur.md (manuell, konzeptionell)**

Für: Layer, Flows, Design-Why.
Status: **veraltet** (Phase-2), Update nach WP-5 Sprint-4.

### **docs/architecture/** (auto-generiert, IST-Zustand)

* `system-graph.mmd`
* `build_report.json`
* `structurizr.dsl`

Wird neu generiert sobald WP-5 abgeschlossen ist.
Bis dahin: **nicht verwenden** für Systementscheidungen.

---

## 6️⃣ Maintenance Checklist (reduziert)

**Nach jedem WP-Schritt:**

1. Status.md aktualisieren
2. LOG.md Eintrag
3. Commit + Tag (Claude liefert Befehle, Mirko führt aus)
4. Optional: DB-Snapshot bei Schema-Änderungen

**Nach WP-5 Sprint-4:**

* Builder laufen lassen
* Architecture.md aktualisieren
* File_Descriptions neu generieren
* docs/architecture rebuilden

---

## 7️⃣ Branch Policy

WP-5 Entwicklung passiert ausschließlich in:

```
feature/wp5-external-llm
```

`master` bleibt stabil.
Merge erst nach WP-5 Sprint-4:

```
v1.12.0-wp5-complete
```

---

## 8️⃣ Service Start Commands

### CORDIS (8081)

```powershell
cd D:\ai
python Gepetto/CORDIS/api/cordis_service.py
```

### Gateway (8082)

```powershell
cd D:\ai
python -m uvicorn Gepetto.System.gateway.api.server:app --host 127.0.0.1 --port 8082
```

### WorkerBee

Kein Server; läuft als lokales Modul über Gateway Adapter.

---

## 9️⃣ Open / Deferred Topics

Immer ausschließlich aus:

```
Status.md → Open / Deferred Topics
```

README trägt **keine eigene Liste**.

---

## 🔟 Footer

**Version:** v2.3 (kompakt konsolidiert)  
**Last Updated:** 2025-11-19  
**Maintainer:** Mirko Kubin
