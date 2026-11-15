"""BL-151 WO-1 bounded live evidence driver; never a production orchestrator."""
import json
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

sys.dont_write_bytecode = True
LANE = Path(r"D:\Gepetto_Os_Worktrees\lane-2")
ROOT = Path(r"D:\Gepetto_Local\BL-151\wo1")
sys.path.insert(0, str(LANE))
sys.path.insert(0, r"D:\Gepetto_Local\BL-134")
SUBJECT = "sha256:31a1bdb65e0d7becb3efa5e96e1bdf242a3aab5bda8bf691c1ccd07090d7a3db"
ENDPOINT = "http://spark-509a:8001/v1"


def write(name, value):
    ROOT.mkdir(parents=True, exist_ok=True)
    (ROOT / name).write_text(json.dumps(value, indent=2) + "\n", encoding="utf-8")


def load(name):
    return json.loads((ROOT / name).read_text(encoding="utf-8"))


def tokenize(prompt):
    request = urllib.request.Request(
        "http://spark-509a:8001/tokenize",
        data=json.dumps({"model": "ocicek/Qwen3.6-27B-NVFP4", "messages": [{"role": "user", "content": prompt}], "add_generation_prompt": True}).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.load(response)["count"]


def child(stage):
    import ap10_qualification as old

    from Gepetto.E3.assessment.contracts import AssessmentTask
    from Gepetto.E3.assessment.execution import AssessmentExecutionTarget
    from Gepetto.E3.assessment.inspect_adapter import InspectExecutionEngine
    from Gepetto.E3.assessment.inventory import (
        ContextScaleSpec,
        catalog_portfolio_entries,
        private_task_entries,
        scale_context_task,
    )
    from Gepetto.E3.assessment.observation import evaluate_provenance
    from Gepetto.E3.assessment.scoring import evaluate_task

    started = time.perf_counter()
    if stage == "readiness":
        descriptor = old._descriptor("ocicek", device="spark-509a", device_id="spark-509a-d001")
        run, pre, subject = old._observe(descriptor, endpoint=ENDPOINT, agent_url="http://spark-509a:8000", workload_name="assess_ocicek", started_at=datetime.now(timezone.utc).isoformat())
        assert subject.subject_identity == SUBJECT
        target = InspectExecutionEngine().preflight_target(subject=subject, target=AssessmentExecutionTarget(endpoint=ENDPOINT))
        assert target.provider_model_id == "ocicek/Qwen3.6-27B-NVFP4" and target.provider_max_model_len == 262144
        write("readiness.json", {"subject": subject.to_dict(), "pre": pre.to_dict(), "run_binding": run, "seconds": time.perf_counter()-started, "status": "PASS"})
        return
    entries = {e.task.task_id: e.task for e in private_task_entries()}
    if stage == "calibration":
        base = entries["v1-context-distributed-facts"]
        scaled = scale_context_task(base, ContextScaleSpec.create(scale_id="method-v2-required-40960", distractor_repetitions=995))
        prompt = scaled.inputs["prompt"]
        counts = []
        # Tokenization only: one fixed semantic task/target, never a band search.
        for _ in range(5):
            count = tokenize(prompt)
            counts.append(count)
            if count == 40960:
                break
            if count > 40960:
                raise RuntimeError("fixed candidate base exceeds target; no downward band search")
            prompt = " x" * (40960-count) + prompt
        assert counts[-1] == 40960, counts
        task = AssessmentTask.create(task_id=base.task_id, task_version="1.0.0+method-v2-required-40960", dimension=base.dimension, inputs={"prompt": prompt}, assets={"method_v2_context": {"base_tokens": 32768, "margin_tokens": 8192, "target_tokens": 40960, "distractor_repetitions": 995}}, expected=base.expected)
        write("context-task.json", task.to_dict())
        write("calibration.json", {"seconds": time.perf_counter()-started, "token_counts": counts, "task_identity": task.task_identity, "status": "PASS"})
        return
    descriptor = old._descriptor("ocicek", device="spark-509a", device_id="spark-509a-d001")
    run, pre, subject = old._observe(descriptor, endpoint=ENDPOINT, agent_url="http://spark-509a:8000", workload_name="assess_ocicek", started_at=datetime.now(timezone.utc).isoformat())
    assert subject.subject_identity == SUBJECT
    if stage.startswith("bfcl"):
        from Gepetto.E3.assessment.catalog_engine import (
            CatalogExecutionEngine,
            CatalogTaskSpec,
            catalog_assessment_task,
        )
        entry = next(e for e in catalog_portfolio_entries() if e.task.task_id == "inspect_evals/bfcl")
        values = dict(entry.task.inputs["catalog_spec"])
        values.pop("schema_version")
        values["limit"] = int(stage[4:])
        spec = CatalogTaskSpec(**values)
        task = catalog_assessment_task(spec, dimension=entry.task.dimension)
        engine = CatalogExecutionEngine([spec], generation_timeout_seconds=600)
    else:
        if stage == "context":
            task = AssessmentTask.from_dict(load("context-task.json"))
        else:
            base = entries["v1-tool-read-range-wire"]
            task = AssessmentTask.create(task_id="method-v2-cost-probe", task_version="1.0.0", dimension="operational_performance_resilience", inputs={"prompt": "Read lines 1 through 64 of Gepetto/E3/assessment/inventory.py using access_read_range. Return only the tool call."}, assets=base.to_dict()["assets"], expected=None)
        engine = InspectExecutionEngine(generation_timeout_seconds=300 if stage == "context" else 60)
    target = engine.preflight_target(subject=subject, target=AssessmentExecutionTarget(endpoint=ENDPOINT))
    write(stage+"-task.json", task.to_dict())
    result = engine.execute(subject=subject, task=task, target=target, evidence_dir=ROOT/stage)
    elapsed = time.perf_counter()-started
    post = old._observe_again(endpoint=ENDPOINT, agent_url="http://spark-509a:8000", workload_name="assess_ocicek", run_binding=run)
    provenance = evaluate_provenance(pre, post)
    payload = {"seconds": elapsed, "total_seconds": time.perf_counter()-started, "subject_identity": subject.subject_identity, "result": result.to_dict(), "provenance": provenance.to_dict()}
    if stage == "context":
        evaluation = evaluate_task(task=task, result=result)
        payload["evaluation"] = evaluation.to_dict()
    write(stage+".json", payload)


def main():
    stage = sys.argv[1]
    if len(sys.argv)>2 and sys.argv[2] == "--child":
        child(stage)
        return
    ceilings = {"readiness":120,"calibration":60,"probe":60,"context":300,"bfcl30":600,"bfcl20":600}
    limit = ceilings[stage]
    ROOT.mkdir(parents=True,exist_ok=True)
    started=time.perf_counter()
    with (ROOT/(stage+"-console.txt")).open("w",encoding="utf-8") as output:
        process=subprocess.Popen([sys.executable,"-B",str(Path(__file__).resolve()),stage,"--child"],stdout=output,stderr=subprocess.STDOUT,cwd=LANE)
        try:
            code=process.wait(timeout=limit)
            status="COMPLETE" if code==0 else "ERROR"
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
            code=None
            status="CEILING_BREACH"
    receipt={"stage":stage,"status":status,"ceiling_seconds":limit,"wall_seconds":time.perf_counter()-started,"exit_code":code,"recorded_at":datetime.now(timezone.utc).isoformat()}
    write(stage+"-receipt.json",receipt)
    print(json.dumps(receipt),flush=True)
    if status != "COMPLETE":
        print((ROOT/(stage+"-console.txt")).read_text(encoding="utf-8")[-5000:])
        sys.exit(1)


if __name__ == "__main__":
    main()
