# ---
# Header_Standard: "V1.4"
# Title: "LLMAC L4 Warm Measurement Test Support"
# DocType: "Test"
# System: "E3"
# Component: "E3.Llmac.L4MeasurementTestSupport"
# FilePath: "tests/e3/l4_measurement_test_support.py"
# Layer: "Validation"
# C4_Level: "Component"
# Owner: "Mirko Kubin"
# Created_Date: "2026-08-03"
# Maturity: "2 - Draft"
# Status: "Active"
# Summary: >
#   Synthetic device artifacts and warm-measurement builders for the three L4 test files:
#   one observation and one descriptor built through the production descriptor chain, and
#   trial and record builders that default to a conforming warm measurement.
# Version: "0.1.0"
# DocID: "e3-llmac-l4-measurement-test-support-001"
# Visibility: "Visible"
# Calls: ["E3.LlmacContracts.L4WarmMeasurementV1", "Gepetto.E3.LLMAC.Ledger"]
# DependsOn: []
# ---

"""The device artifacts are built through the production chain, never hand-written: a
hand-written descriptor could carry a digest the real functions would never produce, and every
agreement test here would then be proving something about the fixture.

Synthetic rather than the committed spark artifacts on purpose. Those describe one real machine
and are evidence; a test that pinned them would fail the day the machine is re-observed, and it
would be testing the estate's inventory rather than this instrument.
"""

from Gepetto.E3.llmac.contracts import l4_warm_measurement_v1 as wm
from Gepetto.E3.llmac.ledger import descriptor as device

DEVICE_ID = "test-509a"
DESCRIPTOR_ID = "test-platform"
FROZEN = "a" * 64
DEFAULT_OUTPUT_TOKENS = 64
DEFAULT_INPUT_TOKENS = 118

RAW_CAPTURE = {
    "os_release": 'NAME="Ubuntu"\nVERSION_ID="24.04"',
    "kernel": "Linux 6.11.0-1004-generic",
    "proc_version": "Linux version 6.11.0",
    "wsl_marker": "absent",
    "gpu_driver": "580.95.05",
    "nvidia_smi_version": "CUDA Version : 13.0",
    "firmware": "1.2.3",
    "product_name": "Test Platform",
    "container_runtime": "28.1.1",
}


def observation(**overrides):
    block = device.build_observation(
        device_id=DEVICE_ID,
        captured_at="2026-08-03T00:00:00Z",
        capture_channel=device.CAPTURE_CHANNEL_SSH,
        raw=RAW_CAPTURE,
    )
    block.update(overrides)
    return block


def descriptor(**overrides):
    block = device.strip_draft_markers(
        device.derive_draft(observation(), device_descriptor_id=DESCRIPTOR_ID)
    )
    block.update(overrides)
    return block


def observation_reading(axis, value):
    """One platform axis changed. The reading moves, so the observation digest moves with it."""
    block = observation()
    block["readings"] = {**block["readings"], axis: value}
    return block


def device_block_for(descriptor_block, observation_block, **overrides):
    """The block a record would honestly carry for this pair: digests taken from the artifacts.

    Built from whatever pair it is given, so a test can hand over two artifacts that disagree
    with each other and still have the record name them truthfully -- which is the only way the
    descriptor gate's own refusals are reachable.
    """
    block = {
        "device_id": observation_block["device_id"],
        "device_descriptor_binding_ref": (
            f"{wm.BINDING_SCHEME}:{descriptor_block['device_descriptor_id']}"
            f"/{descriptor_block['entry_version']}/{FROZEN}"
        ),
        "descriptor_digest": device.descriptor_digest(descriptor_block),
        "observation_digest": device.observation_digest(observation_block),
    }
    block.update(overrides)
    return block


def device_block(**overrides):
    return device_block_for(descriptor(), observation(), **overrides)


def trial(index, **overrides):
    """A conforming measured trial. Values vary with the index so a distribution has spread."""
    fields = dict(
        trial_index=index,
        ttft_s=0.20 + index * 0.01,
        end_to_end_s=2.0 + index * 0.1,
        input_tokens=DEFAULT_INPUT_TOKENS,
        output_tokens=DEFAULT_OUTPUT_TOKENS,
        peak_accelerator_memory_bytes=30_000_000_000 + index,
        steady_accelerator_memory_bytes=28_000_000_000,
        host_memory_bytes=12_000_000_000,
        finish_reason="length",
    )
    fields.update(overrides)
    return wm.build_trial(**fields)


def record(measured=None, warmup=None, *, task_kind="L4_WARM_PREFILL", **overrides):
    block = wm.build(
        task_kind=task_kind,
        measurement_device=device_block(),
        warmup_trials=[trial(0)] if warmup is None else warmup,
        measured_trials=[trial(index) for index in range(3)] if measured is None else measured,
    )
    block.update(overrides)
    return block
