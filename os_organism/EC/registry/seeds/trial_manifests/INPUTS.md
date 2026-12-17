# Trial inputs v1 (incomplete evidence only)

BL-157 Model Set Pretest Card sections 3, 4 and 7.3, observations through 2026-12-15.
Both candidates reference vllm/vllm-openai:qwen38-flash-next with observed RepoDigest sha256:fc120ece0a388cc0aa1caad4a9f1cd92113484ab7ec2fd0efadd62585be05bf8. Historical Primitive container binding unknown.

## Primitive K3

- primitive-ai/Qwen3.8-Flash-Next-mixed-NVFP4-FP8 at 07915ee79ec217c117e8a57bf2557a4a1418c10f. MTP view index has 97 present files. mtp_nvfp4 inventory includes config.json, model.safetensors.index.json, carry-model-bf16-00011.safetensors and mtp-experts-nvfp4.safetensors.
- ples_nvfp4 download metadata 5e57b1daaed1c6161fbbdbbe226cd6b680bfb777, META.json and 128 shards of 225001332 bytes each. Conversion lineage unknown.
- worker_image_quant.py, ple_layer_quant.py and connector_mrv2.py at a0fa93f2b9ed5fcab0cf01b60e88ff1ce13a4763.

## Mia K3

- Mia-AiLab/Qwen3.8-Flash-Next-NVFP4 at 925d7be6c14c6c9442ef83e8f05b5a3c39304f69.
- MiaAI-Lab/Qwen3.8-Flash-Next-Single-DGX-Spark at 7d0712dcb83cc58b467235e24d3a4429ed14518b. Candidate builder files/build_ple_packed_table.py, execution identity unknown.
- ngram_embedding.packed_u8 (28800138240 bytes) plus JSON companion. Snapshot symlink closure unknown.

For both, exact member sets, remaining lengths, content hashes, complete cache inputs and pinned derivation recipes are unknown. No consumable manifests or physical verification.
