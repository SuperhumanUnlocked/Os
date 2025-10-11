# Phase 3: RKI Aggregation - Challenges & Defense

**Module:** Score Calculation & Threshold Management  
**Challenges:** 2 | **Solved:** 2

---

## Challenge 3.1: Arbitrary Weights & Thresholds ✅

### Problem
Why 0.70 for ACTIVE? Why these layer weights?

### Issues
- Thresholds seem arbitrary
- Static weights don't adapt
- Binary cutoffs create flip-flops

### Defense: ✅ SOLVED via P12 - Data-Driven Calibration

**Domain-Wise Weight Sets:**
```yaml
# Implementation/domain_weights.yml excerpt

default:
  formal_coherence: 0.20
  semantic_depth: 0.20
  emergence: 0.15
  dialectical: 0.15
  resonance: 0.20
  transparency: MULTIPLICATIVE

physics:
  formal_coherence: 0.25
  semantic_depth: 0.15
  emergence: 0.10
  dialectical: 0.10
  resonance: 0.30  # Higher - empirical validation crucial
  transparency: MULTIPLICATIVE
```

**Hysteresis Bands:**
```python
class StateTransition:
    """Prevent flip-flopping with gray bands"""
    
    ACTIVE_MIN = 0.70
    ACTIVE_HYSTERESIS = 0.02
    
    PROVISIONAL_MIN = 0.50
    PROVISIONAL_HYSTERESIS = 0.02
    
    def transition(current_state, new_rki):
        if current_state == "ACTIVE":
            # Need to drop below 0.68 to demote
            if new_rki < (ACTIVE_MIN - ACTIVE_HYSTERESIS):
                return "PROVISIONAL"
            else:
                return "ACTIVE"  # Stay ACTIVE
        
        elif current_state == "PROVISIONAL":
            # Need to rise above 0.70 to promote
            if new_rki > ACTIVE_MIN:
                return "ACTIVE"
            elif new_rki < (PROVISIONAL_MIN - PROVISIONAL_HYSTERESIS):
                return "QUARANTINE"
            else:
                return "PROVISIONAL"  # Stay
```

**Uncertainty Bars:**
```python
class RKIWithUncertainty:
    point_estimate: float
    confidence_interval: tuple  # (low, high)
    
    def display(self):
        low, high = self.confidence_interval
        return f"RKI: {self.point_estimate:.2f} ± {(high-low)/2:.2f}"
    
    def is_clearly_above(self, threshold):
        # Conservative: CI must be entirely above
        return self.confidence_interval[0] > threshold
```

**Calibration Process:**
```python
def calibrate_weights(domain):
    """Data-driven weight tuning"""
    
    # Ground truth test suite
    test_set = load_ground_truth(domain)
    
    # Optimize weights via cross-validation
    best_weights = optimize(
        objective=f1_score,
        search_space=WEIGHT_RANGES,
        test_set=test_set,
        method="bayesian"
    )
    
    return best_weights
```

**Resolution:** Adaptive, evidence-based thresholds

---

## Challenge 3.2: Component Score Independence ✅

### Problem
Layer scores aren't truly independent.

### Issues
- High Coherence often correlates with high Transparency
- Semantic Depth and Emergence overlap
- Double-counting risk

### Defense: ✅ ACKNOWLEDGED & ACCEPTED

**Intentional Design Decision:**

Correlation is **FEATURE, not bug**:

```
Good content naturally scores high on multiple dimensions:
  - Coherent AND deep AND transparent
  - This redundancy provides robustness
  
Bad content fails multiple dimensions:
  - Incoherent OR shallow OR opaque
  - Multiple failures → strong signal
```

**Correlation Monitoring:**
```python
def monitor_correlations():
    """Track expected vs. actual correlations"""
    
    correlations = {
        ('coherence', 'transparency'): 0.65,  # Expected
        ('depth', 'emergence'): 0.45,
        ('dialectical', 'coherence'): 0.30
    }
    
    actual = calculate_actual_correlations()
    
    for pair, expected in correlations.items():
        if abs(actual[pair] - expected) > 0.15:
            alert(f"Unusual correlation: {pair}")
    
    return actual
```

**Outlier Detection:**
```python
def detect_outliers(node):
    """Flag unusual score patterns"""
    
    # High on one, low on others = suspicious
    if (node.emergence > 0.80 and 
        node.coherence < 0.40):
        flag_for_review(node, "High emergence, low coherence")
    
    # All medium = generic content
    if all(0.45 < score < 0.55 for score in node.scores):
        flag_for_review(node, "Uniform mediocrity")
```

**Benefits of Correlation:**
- Provides cross-validation
- Detects gaming (high on one metric only)
- Identifies genuine quality (high across board)
- Redundancy = resilience

**Resolution:** Correlation is informative signal, not noise

---

## Phase 3 Summary

| Challenge | Status | Approach | Benefit |
|-----------|--------|----------|---------|
| 3.1 Arbitrary Weights | ✅ | Data-driven + hysteresis | Adaptive, stable |
| 3.2 Correlation | ✅ | Monitor + embrace | Robustness |

**Key Insight:** Weights and thresholds should be:
- ✅ Evidence-based (not arbitrary)
- ✅ Domain-specific (not universal)
- ✅ Stable with hysteresis (not flip-flopping)
- ✅ Transparent with CI (not false precision)

---

**Next Module:** [Phase 4: Lifecycle States](Phase4_Lifecycle.md)  
**Back to:** [Overview](00_Overview.md)
