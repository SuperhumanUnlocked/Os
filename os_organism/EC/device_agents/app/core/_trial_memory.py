"""Installed counterpart of EC composed_memory_plan. No limit is applied here."""


def _plan(policy, *, total_mib, available_mib, explicit_gmu_millis):
    if (policy.keys() != {"version", "memory"} or type(policy["version"]) is not int
            or policy["version"] != 1):
        raise ValueError("unsupported Trial resource policy")
    memory = policy["memory"]
    if memory.keys() != {
        "auto_reserve_gib", "auto_kv_target_gib", "fixed_estimate_mib", "min_kv_mib",
        "cgroup_slack_gib", "cgroup_host_reserve_gib", "admission_extra_gib", "watchdog",
        "context_tokens", "max_sequences",
    }:
        raise ValueError("invalid Trial memory policy")
    watchdog = memory["watchdog"]
    if watchdog.keys() != {
        "poll_seconds", "grace_seconds", "consecutive_samples", "available_floor_gib",
        "free_floor_gib", "free_available_ceiling_gib",
    }:
        raise ValueError("invalid Trial watchdog")
    for key, value in {**memory, **watchdog}.items():
        limit = 1048576 if key.endswith(("_mib", "_tokens")) else 65536
        if key != "watchdog" and (type(value) is not int or not 0 < value <= limit):
            raise ValueError("invalid Trial resource threshold")
    minimum = memory["min_kv_mib"]
    target = 1024 * memory["auto_kv_target_gib"]
    if (memory["auto_reserve_gib"] != 26 or not 16 <= memory["cgroup_host_reserve_gib"] <= 26
            or memory["admission_extra_gib"] < 4 or target < minimum
            or not watchdog["free_floor_gib"] < watchdog["available_floor_gib"]
            < watchdog["free_available_ceiling_gib"]):
        raise ValueError("unsafe Trial resource thresholds")
    if type(total_mib) is not int or type(available_mib) is not int or not 0 < available_mib <= total_mib:
        raise ValueError("invalid Linux memory facts")
    fixed = memory["fixed_estimate_mib"]
    ceiling = total_mib - 1024 * memory["auto_reserve_gib"]
    gmu = explicit_gmu_millis
    if gmu is None:
        gmu = 1000 * min(fixed + target, ceiling) // total_mib
    elif type(gmu) is not int or not 0 < gmu <= 1000:
        raise ValueError("invalid explicit GMU")
    budget = total_mib * gmu // 1000
    if budget - fixed < minimum:
        raise ValueError("insufficient KV budget")
    cap = budget // 1024 + memory["cgroup_slack_gib"]
    if cap > total_mib // 1024 - memory["cgroup_host_reserve_gib"]:
        raise ValueError("cgroup cap exceeds host ceiling")
    if available_mib < 1024 * (cap + memory["admission_extra_gib"]):
        raise ValueError("insufficient available memory")
    return dict(gmu_millis=gmu, estimated_kv_mib=budget - fixed,
                explicit_reserve_warning=explicit_gmu_millis is not None and budget > ceiling,
                memory_bytes=cap << 30, memory_swap_bytes=cap << 30, watchdog=dict(watchdog))
