# Phase 2: ILE Evaluation (6 Layers) - Challenges & Defense

**Module:** Inner Logic Engine Core Evaluation  
**Challenges:** 8 | **Solved:** 6 | **Mitigated:** 2

---

## Challenge 2.1: Natural Language Fuzziness ✅

### LAYER 1: FORMAL COHERENCE

### Problem
Real language isn't formal logic.

### Issues
- Probabilistic statements ("usually", "60% chance")
- Context-dependent meanings ("bank" = financial vs. river)
- Metaphor and analogy
- Implicit assumptions

### Defense: ✅ SOLVED via P6 - Scoped Logic

**Mitigations:**

1. **Modus Tags**
   ```python
   class Statement:
       text: str
       mode: StatementMode  # STATISTICAL, ABSOLUTE, CONTEXTUAL
       scope: Scope  # Domain, jurisdiction, timeframe
       
   class StatementMode(Enum):
       ABSOLUTE = "absolute"      # "2+2=4"
       STATISTICAL = "statistical" # "usually true"
       CONTEXTUAL = "contextual"   # "in EU law..."
       QUANTUM = "quantum"         # "wave-particle duality"
   ```

2. **Scoped Logic Checking**
   - Contradiction only within *same scope* penalized
   - Cross-scope statements don't conflict
   - Example:
     ```
     "Water boils at 100°C" [scope: sea_level, standard_pressure]
     "Water boils at 85°C" [scope: high_altitude]
     → NO CONTRADICTION (different scopes)
     ```

3. **Context-Aware Evaluation**
   - Different logical standards per domain
   - Physics: Stricter coherence
   - Philosophy: Dialectical contradictions OK
   - Quantum: Superposition allowed

**Design Philosophy:** *Scoping* is core of "I" (Internal) in CORDIS

---

## Challenge 2.2: Productive Contradiction ⚠️

### Problem
Some contradictions are valuable.

### Examples
- Quantum: "Light is wave AND particle"
- Dialectics: Thesis + antithesis both valid
- Koans: "What is the sound of one hand clapping?"

### Defense: ⚠️ MITIGATED via Scope + Paradox Tags

**Approach:**

1. **Paradox Database**
   ```yaml
   known_paradoxes:
     wave_particle_duality:
       domain: quantum_physics
       status: productive
       explanation: "Complementarity principle"
       
     liar_paradox:
       domain: logic
       status: productive
       explanation: "Self-reference limitation"
   ```

2. **Meta-Level Consistency**
   - Object-level: "A and ¬A" (contradiction)
   - Meta-level: "In quantum domain, superposition is valid"
   - System checks meta-level for resolution

3. **Human Review for Novel Paradoxes**
   - Unknown contradictions flagged
   - Steward evaluates: Bug or breakthrough?
   - Can add to paradox database

**Resolution:** ⚠️ MITIGATED - Known paradoxes preserved, novel ones need review

---

## Challenge 2.3: Semantic Depth Gaming ✅

### LAYER 2: SEMANTIC DEPTH

### Problem
How to prevent keyword stuffing and jargon abuse?

### Gaming Strategies
- Pack text with rare/technical terms
- Use synonyms excessively  
- Domain jargon without substance
- Out-of-vocabulary noise

### Defense: ✅ SOLVED via P7 - Multi-Metric Depth

**Mitigations:**

1. **Per-Token Density Cap**
   ```python
   def calculate_depth(text):
       tokens = tokenize(text)
       rare_tokens = [t for t in tokens if is_rare(t)]
       
       # Prevent stuffing
       density = len(rare_tokens) / len(tokens)
       if density > 0.3:  # Max 30% rare
           penalty = (density - 0.3) * 2
       else:
           penalty = 0
   ```

2. **Burst Penalty**
   - Consecutive rare terms penalized
   - Natural text has variety
   ```python
   def burst_penalty(tokens):
       consecutive_rare = 0
       max_burst = 0
       
       for token in tokens:
           if is_rare(token):
               consecutive_rare += 1
               max_burst = max(max_burst, consecutive_rare)
           else:
               consecutive_rare = 0
       
       return min(max_burst / 10, 0.5)  # Cap at 0.5
   ```

3. **Idiom Diversity**
   - Measures genuine semantic range
   - Not just vocabulary size
   - Sentence structure variety

4. **Separate OOV Scoring**
   - Out-of-vocabulary ≠ depth
   - Evaluated independently as novelty
   - Not auto-counted as "deep"

5. **Domain-Calibrated Exemplars**
   ```yaml
   # Physics exemplars
   high_depth_physics:
     - "Einstein_Relativity_1905.txt"
     - "Feynman_QED_Lectures.txt"
   
   low_depth_physics:
     - "PopSci_Article_Sample.txt"
     - "Student_Blog_Post.txt"
   ```

**Resolution:** Gaming detectable via statistical outliers

---

## Challenge 2.4: Emergence vs. Nonsense ✅

### LAYER 3: CONCEPTUAL EMERGENCE

### Problem
How to distinguish genuine emergence from random novelty?

### Issues
- High novelty + low coherence = ?
- Word salad can score high on "emergence"
- No grounding check

### Defense: ✅ SOLVED via P8 - Multiplicative Gating

**Core Formula:**
```python
def effective_emergence(novelty, coherence):
    # Emergence only counts WITH coherence foundation
    
    coherence_floor = 0.30
    
    if coherence < coherence_floor:
        # Below floor: No emergence credit
        return 0.0
    else:
        # Linear ramp from floor to 1.0
        coherence_factor = (coherence - coherence_floor) / (1.0 - coherence_floor)
        return novelty * coherence_factor
```

**Visualization:**
```
Coherence  Novelty  →  Effective Emergence
   0.20      0.90    →      0.00  (Below floor)
   0.30      0.90    →      0.00  (At floor)
   0.50      0.90    →      0.26  (Ramping up)
   0.70      0.90    →      0.51  
   1.00      0.90    →      0.90  (Full credit)
```

**A/B Corroboration:**
```python
def validate_emergence(content):
    # Multiple independent evaluation paths
    path_a = evaluate_with_model_a(content)
    path_b = evaluate_with_model_b(content)
    
    agreement = similarity(path_a, path_b)
    
    if agreement < 0.70:
        # Paths disagree → suspicious
        return min(path_a, path_b) * 0.5
    else:
        return mean(path_a, path_b)
```

**Design:** CORDIS favors **integrated** novelty, not noise

---

## Challenge 2.5: Dialectical Forcing & False Balance ✅

### LAYER 4: DIALECTICAL DEPTH

### Problem
Not everything needs/deserves an antithesis.

### Issues
- "Earth is round" forced to debate "Earth is flat"
- Settled science vs. pseudoscience
- False balance ("both sides")

### Defense: ✅ SOLVED via P9 - Quality-Gated Dialectics

**Three-Tier Approach:**

1. **No-Opposition Mode** (Settled Claims)
   ```yaml
   settled_claims:
     - claim: "Earth is approximately spherical"
       status: settled
       evidence_level: overwhelming
       opposition_required: false
       
     - claim: "Vaccines prevent disease"
       status: settled
       evidence_level: overwhelming
       opposition_required: false
   ```

2. **Opposition Quality Threshold**
   ```python
   def require_antithesis(thesis):
       if is_settled(thesis):
           return False
       
       candidate_antitheses = find_oppositions(thesis)
       
       quality_antitheses = [
           a for a in candidate_antitheses
           if quality_score(a) > 0.40
       ]
       
       return len(quality_antitheses) > 0
   ```

3. **Sustained Tension State**
   - If synthesis fails BUT both high-quality
   - Don't force resolution
   - Preserve as SUSTAINED_TENSION
   ```python
   def dialectic_outcome(thesis, antithesis):
       synthesis = attempt_synthesis(thesis, antithesis)
       
       if synthesis.delta_rki > 0.05:
           return "SYNTHESIS", synthesis
       elif min(thesis.rki, antithesis.rki) > 0.70:
           return "SUSTAINED_TENSION", [thesis, antithesis]
       else:
           return "DECAY", None
   ```

**Design:** Dialectic is *option*, not dogma

---

## Challenge 2.6: Reality Resonance Domain Mismatch ⚠️

### LAYER 5: REALITY RESONANCE

### Problem
Physics vs. humanities needs different resonance weights.

### Issues
- Physics: High physical resonance required
- Philosophy: High symbolic/cognitive, low physical OK
- One-size-fits-all scoring fails

### Defense: ⚠️ MITIGATED via P10 - Domain Profiles

**Domain-Specific Weights:**
```yaml
# See Implementation/domain_weights.yml

physics:
  resonance:
    physical: 0.70    # Empirical validation crucial
    symbolic: 0.20
    cognitive: 0.10
  
philosophy:
  resonance:
    physical: 0.10
    symbolic: 0.50    # Logical consistency key
    cognitive: 0.20   # Capped to prevent groupthink
    
mathematics:
  resonance:
    physical: 0.05
    symbolic: 0.80    # Proof-based
    cognitive: 0.15
```

**Deferred Proof Mode:**
```python
class ProvisionalTheory:
    """Theory without immediate physical validation"""
    status = "PROVISIONAL"
    physical_resonance_required = False
    review_timer = 180  # days
    
    def evaluate(self):
        if self.symbolic_resonance > 0.70:
            # Strong theoretical foundation
            # Can remain PROVISIONAL while awaiting empirical test
            return self.extend_timer(180)
```

**Cognitive Resonance Cap:**
- Maximum 20% weight to prevent popularity bias
- Expert panel > crowd wisdom
- Prevents "everyone believes it so it must be true"

**Resolution:** Domain-adaptive, but still imperfect (hence MITIGATED)

---

## Challenge 2.7: Transparency Tyranny ✅

### LAYER 6: TRANSPARENCY

### Problem
Valuable but opaque sources get excluded.

### Examples
- Whistleblowers (must hide identity)
- Unpublished research (competitive advantage)
- Experiential knowledge (no formal provenance)
- Indigenous wisdom (oral tradition)

### Defense: ✅ SOLVED via P11 - Protected Pathways

**Three-Track System:**

1. **Standard Track** (Full Transparency)
   ```python
   transparency_score = (
       source_attribution * 0.40 +
       method_disclosure * 0.30 +
       data_availability * 0.30
   )
   ```

2. **Protected-Source Track** (Identity Masked)
   ```python
   class ProtectedSource:
       # Identity hidden, but verified via escrow
       escrow_verified: bool
       method_disclosed: bool
       
       def transparency_score(self):
           if not self.escrow_verified:
               return 0.0
           
           if self.method_disclosed:
               return 0.50  # Reduced, not nulled
           else:
               return 0.20  # Minimal
   ```

3. **Experiential Track** (Oral/Informal Knowledge)
   ```python
   transparency_score = (
       cultural_documentation * 0.40 +
       cross_validation * 0.30 +
       expert_attestation * 0.30
   )
   ```

**Key Insight:** Transparency is **weight regulator**, not gate

```
High transparency (1.0):  RKI multiplied by 1.0
Medium transparency (0.5): RKI multiplied by 0.5
Low transparency (0.2):    RKI multiplied by 0.2
Zero transparency (0.0):   RKI multiplied by 0.0 → Rejected
```

**Trusted Escrow Service:**
- Third-party verification
- Identity protection guaranteed
- Cryptographic attestation
- Emergency reveal protocol (legal compliance)

---

## Challenge 2.8: Overfitting to Metrics ⚠️

### Problem
Optimizing for RKI destroys actual value.

### Goodhart's Law
"When a measure becomes a target, it ceases to be a good measure"

### Defense: ⚠️ MITIGATED via M4 - Human-in-Loop

**Multi-Pronged Approach:**

1. **Score Pluralism**
   ```python
   class RKIReport:
       aggregate: float        # 0.0-1.0
       components: dict        # Per-layer scores
       confidence_interval: tuple  # (low, high)
       qualitative_notes: str  # Steward observations
       
       def display(self):
           return f"""
           RKI: {self.aggregate:.2f} ± {self.ci_width:.2f}
           
           Components:
             Coherence: {self.components['coherence']:.2f}
             Depth: {self.components['depth']:.2f}
             Emergence: {self.components['emergence']:.2f}
             ...
           
           Notes: {self.qualitative_notes}
           """
   ```

2. **Metrics Steer, Don't Decide**
   ```python
   def final_decision(content, rki):
       if rki > 0.85:
           # Very high: Auto-approve
           return "ACTIVE"
       elif rki < 0.40:
           # Very low: Auto-quarantine
           return "QUARANTINE"
       else:
           # Gray zone: Human review
           return steward_review(content, rki)
   ```

3. **Regular Metric Audits**
   - Check for gaming patterns
   - Rotate/update scoring formulas
   - A/B test new metrics

**Resolution:** ⚠️ ACCEPTABLE TRADEOFF - Imperfect but monitored

---

## Phase 2 Summary

| Layer | Challenge | Status | Key Mitigation |
|-------|-----------|--------|----------------|
| L1 Coherence | 2.1 Fuzziness | ✅ | Scoped logic |
| L1 Coherence | 2.2 Paradox | ⚠️ | Paradox DB + review |
| L2 Depth | 2.3 Gaming | ✅ | Multi-metric depth |
| L3 Emergence | 2.4 Nonsense | ✅ | Multiplicative gating |
| L4 Dialectic | 2.5 False Balance | ✅ | Quality threshold |
| L5 Resonance | 2.6 Domain Mismatch | ⚠️ | Domain profiles |
| L6 Transparency | 2.7 Tyranny | ✅ | Protected tracks |
| Meta | 2.8 Goodhart | ⚠️ | Human-in-loop |

**Config Files:** 
- `Implementation/domain_weights.yml`
- `Implementation/paradox_database.yml`

---

**Next Module:** [Phase 3: RKI Aggregation](Phase3_RKI_Aggregation.md)  
**Back to:** [Overview](00_Overview.md)
