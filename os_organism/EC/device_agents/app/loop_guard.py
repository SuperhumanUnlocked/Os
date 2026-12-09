"""
---
Header_Standard: "V1.4"
Title: "Async Loop Safety Guard"
DocType: "Code"
CodeType: "Component"
System: "Gepetto"
Component: "os_organism.EC.DeviceAgents"
FilePath: "os_organism/EC/device_agents/app/loop_guard.py"
Layer: "Orchestration"
C4_Level: "Component"
Owner: "Mirko Kubin"
Maturity: "3 - Review"
Status: "Active"
Summary: "Startup guard: refuse uvloop+debug on 3.14 (uvloop#715 async-gen finalization crash)."
DocID: "da-loop-guard-001"
Visibility: "Visible"
Calls: []
DependsOn: []
---
"""


def assert_loop_safe(loop) -> None:
    # uvloop+debug on 3.14 hits uvloop#715 (async-gen finalization segfault). Barred
    # at startup as a clean RuntimeError; verifies the INITIAL loop state only.
    if type(loop).__module__.startswith("uvloop") and loop.get_debug():
        raise RuntimeError("uvloop+debug on 3.14 forbidden (uvloop#715)")
