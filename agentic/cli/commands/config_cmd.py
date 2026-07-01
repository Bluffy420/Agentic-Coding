"""/config and /models — inspect config profiles and Ollama model VRAM fit.

/config lists available config profiles or switches the default used by /run.
/models lists installed Ollama models with a rough 6 GB fit verdict so you can
pick a model without trial and error.
"""
from __future__ import annotations

import json
import urllib.request
from typing import List

from ..context import CliContext
from ..dispatch import command

# Target budget for the fit verdict (RTX 4050 Laptop usable VRAM, MiB).
_VRAM_BUDGET_MIB = 5500


@command("config", "list config profiles or set the default", "/config [NAME|show]")
def config_cmd(args: List[str], ctx: CliContext) -> int:
    if not args:
        names = ctx.available_configs()
        print("Available config profiles (use /config NAME to select):")
        for n in names:
            mark = " *active*" if n == ctx.config_name else ""
            try:
                c = ctx.load_config(n)
                print(f"  {n:<8} num_ctx={c.num_ctx:<7} "
                      f"implementor={c.model_for('implementor_model')}{mark}")
            except Exception as exc:  # noqa: BLE001
                print(f"  {n:<8} (unreadable: {exc})")
        print(f"\nActive: {ctx.config_name}")
        return 0

    if args[0] == "show":
        c = ctx.load_config()
        print(f"Active config: {ctx.config_name}  ({ctx.config_path()})")
        print(f"  num_ctx     : {c.num_ctx}")
        print(f"  keep_alive  : {c.keep_alive}")
        print(f"  num_predict : {c.num_predict}")
        print(f"  brief_budget: {c.brief_char_budget}")
        print("  models:")
        for role, model in c.models.items():
            print(f"    {role:<18} {model}")
        return 0

    name = args[0]
    if name not in ctx.available_configs():
        print(f"No such config profile: {name}. "
              f"Available: {', '.join(ctx.available_configs())}")
        return 1
    ctx.set_default_config(name)
    print(f"Default config set to '{name}' (used by /run and /resume).")
    return 0


def _fetch_models(base_url: str):
    with urllib.request.urlopen(f"{base_url}/api/tags", timeout=5) as resp:
        return json.loads(resp.read().decode("utf-8")).get("models", [])


@command("models", "list Ollama models with a 6GB fit verdict", "/models")
def models_cmd(args: List[str], ctx: CliContext) -> int:
    import os as _os

    from ...llm import split_provider

    cfg = ctx.load_config()

    # Report any cloud-provider roles first (they don't live in Ollama).
    cloud_roles = {
        role: split_provider(m)
        for role, m in cfg.models.items()
        if split_provider(m)[0] != "ollama"
    }
    if cloud_roles:
        print("Cloud roles:")
        key_ok = bool(_os.environ.get("MISTRAL_API_KEY"))
        for role, (prov, name) in sorted(cloud_roles.items()):
            if prov == "mistral":
                status = "MISTRAL_API_KEY set" if key_ok else "MISTRAL_API_KEY MISSING"
            else:
                status = "?"
            print(f"  {role:<18} {prov}:{name}  [{status}]")
        print()

    try:
        models = _fetch_models(cfg.base_url)
    except Exception as exc:  # noqa: BLE001
        if cloud_roles:
            print(f"(Ollama not reachable at {cfg.base_url}: {exc} — "
                  f"fine if every role is cloud.)")
            return 0
        print(f"Could not reach Ollama at {cfg.base_url}: {exc}")
        print("Start it with `ollama serve`.")
        return 1

    if not models:
        print("No models installed. Pull one, e.g. `ollama pull qwen2.5-coder:7b`.")
        return 0

    # Rough KV-cache estimate for the configured context window. ~0.5 MiB per
    # 1k tokens is a conservative ballpark for a 7B model at fp16 KV.
    kv_mib = (cfg.num_ctx / 1000.0) * 0.5
    print(f"Local (Ollama) @ {cfg.base_url} — fit verdict vs ~{_VRAM_BUDGET_MIB} MiB "
          f"usable, num_ctx={cfg.num_ctx} (+~{kv_mib:.0f} MiB KV):\n")
    # Only the local roles' models matter for the "used by active config" mark.
    in_use = {split_provider(m)[1] for m in cfg.models.values()
              if split_provider(m)[0] == "ollama"}
    for m in sorted(models, key=lambda x: x.get("name", "")):
        name = m.get("name", "?")
        size_mib = m.get("size", 0) / (1024 * 1024)
        total = size_mib + kv_mib
        if total <= _VRAM_BUDGET_MIB:
            verdict = "fits on GPU"
        elif size_mib <= _VRAM_BUDGET_MIB:
            verdict = "fits weights, KV may spill to CPU"
        else:
            verdict = "TOO BIG — will offload to CPU (slow)"
        star = " <- used by active config" if name in in_use else ""
        print(f"  {name:<22} {size_mib:6.0f} MiB  {verdict}{star}")
    print("\nTip: on 6 GB, use ONE local model for every role (config.6gb.yaml), "
          "or offload reasoning to the cloud (config.hybrid.yaml).")
    return 0
