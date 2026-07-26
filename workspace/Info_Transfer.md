# Historical W5 Review Transfer

> **SUPERSEDED 2026-07-26.** This file records the earlier ChatGPT review that shaped W5 v1.0. Its AP-6, paper-profile, sequencing, and blocker statements are no longer normative after Framework v1.3/I12 and W5 v1.1. Current truth: `BL-052_Framework_Assessment_Runtime_Renewal.md`, `BL-052_W5_Concept.md`, `BL-052A_Integration_Requirements.md`, and `master.md`. Do not derive work-orders or live starts from this file.

## BLOCK — historical ruling

Der fachliche W5-Kern ist tragfähig. Vor Freigabe bestehen jedoch sieben strukturelle Blocker.

### 1. Spark-only kann G3 nicht global schließen

**Finding →** Framework-G3 verlangt, dass der Contract **every approved candidate** ausdrückt. Der Entwurf prüft ausschließlich Spark, bezeichnet AP-5 aber als vollständiges G3.

**Consequence →** W5/G3 würde geschlossen, obwohl sämtliche ProArt-Kandidaten ungeprüft bleiben.

**Required change →**

* Gate als **G3-Spark** bezeichnen.
* **G3-ProArt** ausdrücklich offenlassen.
* Im Framework/Handoff festhalten, dass W6 nach G3-Spark mit einem plattformneutralen Contract beginnen darf, ProArt aber vor seiner Kampagne einen eigenen Contract-Fit-Nachweis benötigt.
* W5 erst als `DONE-SPARK`, nicht global `DONE`, markieren.

Referenz: [Framework v1.1](sandbox:/mnt/data/BL-052_Framework_Assessment_Runtime_Renewal.md), §4.

---

### 2. W1 und W2 dürfen nicht archiviert werden

**Finding →** AP-7 archiviert W1 und W2, obwohl:

* W1 die unangetasteten ProArt-Kandidaten enthält;
* die W2-ProArt-Spalte noch offen ist;
* das Framework W2 weiterhin als Live-Referenz nennt;
* Guidance, Konflikte und Hypothesen laut I10 nicht aus späteren Run-Daten rekonstruierbar sind.

**Consequence →** Die Spark-only-Arbeit würde Grundlagen des späteren ProArt-Kapitels entziehen. „Archive-on-Consumption“ ist sachlich nicht erfüllt.

**Required change →**

* AP-7-Archivierung streichen.
* W1/W2 als aktive Provenienz behalten.
* Höchstens den Spark-Anteil als `CONSUMED_BY_W5-SPARK` markieren.
* Archivierung erst nach ProArt-Verbrauch und nachweislich vollständiger Übernahme aller nicht regenerierbaren Inhalte.

---

### 3. W5 greift in S2-Eigentum ein und lässt Generatorwahrheit offen

**Finding →**

* Der Profile Contract verlangt konkrete `device_descriptor_id@version`-Bindungen, obwohl Descriptor-Schema und Autorisierung erst S2 gehören.
* AP-3 beschreibt den Contract als etwas, das „S2 stores in the DB“; nach I10 indexiert S2 Records lediglich in eine Projektion.
* `launch_command_hash` und Env-Hashes sind keine regenerierbaren Generatorinputs.
* Profil-Lifecycle und technische Profilidentität sind noch nicht getrennt.

**Consequence →** W5 würde entweder S2 vorwegnehmen oder Papierprofile erzeugen, die G3 nur scheinbar erfüllen.

**Required change →**

* W5 definiert einen **opaken, typisierten Descriptor-Reference-Slot**; S2 erzeugt und autorisiert den konkreten Descriptor.
* S2 **indexes/projects**, nicht „stores original truth“.
* Der Contract muss den vollständigen kanonischen Launch Descriptor enthalten:

  * image tag + digest;
  * command/entrypoint;
  * arguments;
  * environment names and resolved non-secret values;
  * secret references;
  * mounts;
  * resource limits;
  * parser/backend/mode;
  * endpoint/readiness configuration.
* Hashes sind Integritäts-/Identitätswerte, kein Ersatz für strukturierte Generatorinputs.
* Immutable `profile_spec` von mutable `profile_stage`/decision projection trennen.
* Explizit entscheiden, welche Felder in `startup_profile_hash` eingehen; der Run-gebundene Device Descriptor darf nicht still Teil der Profilidentität werden.

---

### 4. Harvest- und Provenienzschema fehlt vor der Massenproduktion

**Finding →** AP-2 erzeugt dauerhafte I10-Specification-Records, bevor deren Schema definiert und validiert wurde. Die vier Provenienzklassen

```text
harvest | S1-empiric | operator | default
```

reichen zudem nicht:

* AP-6 erzeugt W5-Empirie, nicht S1-Empirie;
* abgeleitete Constraints sind keine direkten Harvest-Facts;
* mehrere Quellen können einen Wert gemeinsam tragen;
* `ABSENT_VERIFIED` benötigt überprüfbaren Suchumfang.

**Consequence →** Wave 1 könnte heterogene, später unveränderliche Records erzeugen und müsste nach AP-3 umgebaut werden. Agent-Consumability wäre nicht bewiesen.

**Required change →** AP-2 beginnt mit einem kleinen **Guidance Harvest Record Schema v1 + Validator**. Mindestinhalt:

```text
record_schema_version
candidate/artifact applicability
source type + immutable locator/version
retrieved_at
verbatim excerpt or absence status
absence search scope
source digest
parameter/constraint target
derivation rule + version
confidence
authority
supersedes/reference lineage
```

`parameter_provenance` sollte mindestens unterscheiden:

```text
GUIDANCE_FACT
DERIVED_CONSTRAINT
EMPIRICAL_OBSERVATION
OPERATOR_OVERRIDE
CONTRACT_DEFAULT
```

Jeder Wert bindet an konkrete Record-Refs/Digests. Erst danach beginnt Wave 1.

---

### 5. Triangle-Reihenfolge ist prozessual falsch

**Finding →** Der Header sagt, der Triangle feuere nur einmal bei AP-3. AP-1 und AP-2 würden damit bereits vor Konzeptfreigabe implementiert. Außerdem lautet AP-3:

> Claude draft → Windows-CC formalization → Triangle

Damit würde die formale Schemaumsetzung vor der Schemaentscheidung erfolgen.

**Consequence →** Verstoß gegen den Concept Lifecycle und gegen I7: Schemaarbeit beginnt vor Triangle-Freigabe.

**Required change →** Zwei verschiedene Gates klar trennen:

1. **Concept Triangle jetzt:** Scope, AP-Schnitt, Ownership und Sequenz.
2. **Profile Contract Triangle in AP-3:** konkrete normative Schemaentscheidung.

AP-3-Reihenfolge:

```text
draft contract
→ validate against wave-1 examples
→ Triangle review
→ operator approval
→ formalize schema/tests
→ commit
```

Falls wirklich nur ein Triangle-Zyklus gewünscht ist, dürfen AP-1/AP-2 nicht vorher beginnen. Das wäre jedoch weniger sinnvoll.

Referenz: [Development Concept Master](sandbox:/mnt/data/DevelopmentconceptMaster.md), Artifact Lifecycle.

---

### 6. AP-6 liegt hinter dem finalen G3-Nachweis

**Finding →** AP-5 schließt G3; AP-6 darf danach noch Parameterkonflikte empirisch entscheiden.

**Consequence →** AP-6 kann Parameter Research und Papierprofile verändern, nachdem deren Vollständigkeit bereits bestätigt wurde.

**Required change →**

```text
AP-4 harvest + draft profiles
→ AP-6 probe/no-probe decision
→ optional probes
→ update evidence and parameter report
→ AP-5 final all-candidate contract-fit proof
→ G3-Spark
```

Alternativ muss AP-5 nach jedem AP-6-Probe vollständig wiederholt werden.

Open Point 1 ist außerdem **kein „no blocker“**: Die Qwen3.5/3.6-Auflösung blockiert AP-4 und AP-5, nur nicht AP-1 bis AP-3.

---

### 7. Der Concept Cold-Start Contract ist unvollständig

**Finding →** Gegenüber dem verbindlichen Development Concept Master fehlen:

* explizite Decisions-Tabelle;
* Affected Files;
* exakte Testbefehle und Baseline;
* Coding Invariants Check;
* Branch und Commit-Schnitt;
* penultimate Findings Collector;
* persistierbarer Handoff;
* Deferred mit Reopen-Triggern;
* Work-Order-Fences.

AP-0 ist außerdem kein Branch-AP.

**Consequence →** Ein frischer Executor kann den BL nicht zuverlässig ohne Chatkontext durchführen oder sauber abschließen.

**Required change →** Kompakt ergänzen:

* tatsächlichen Branch und Baseline nennen;
* AP-0 wieder als Branch beziehungsweise bereits erledigten Branch-Stand dokumentieren;
* vor Close-out einen Findings Collector einsetzen;
* AP-7 zu Docs + Merge machen;
* exakte Testcommands je Code-AP und Gesamt-Golden-Path aufnehmen;
* §9-Handoff gemäß Master ergänzen.

Referenzen: [Development Concept Master](sandbox:/mnt/data/DevelopmentconceptMaster.md) und [Coding Invariants](sandbox:/mnt/data/Coding_Invariants.md).

### Minor

* Qwen3.5/3.6-Bucketauflösung als versionierten Mapping-/Decision-Record persistieren; W1 nicht still umschreiben.
* Für Quellen neben `FOUND` und `ABSENT_VERIFIED` auch `NOT_APPLICABLE` zulassen.
* AP-1 braucht konkrete Dateien, Suite-Befehl und bekannte grüne Baseline.
* Der Profile Contract sollte den vollständigen Launch Descriptor abbilden; `gmu/kv/context/parser/quant` allein beweist G3 nicht.
