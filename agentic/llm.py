"""LLM abstraction over Ollama (local) and Mistral (cloud).

Provides a single factory, :func:`get_llm`, that returns a configured chat model
for any pipeline role. Swapping models is a matter of editing the config YAML —
no code changes required.

**Provider routing.** A model string may carry a ``provider:`` prefix:

  - ``qwen2.5-coder:7b``            -> local Ollama (default; no prefix)
  - ``mistral:mistral-small-latest`` -> Mistral cloud API (needs MISTRAL_API_KEY)
  - ``ollama:deepseek-r1:latest``  -> explicit Ollama

This lets a single config mix local and cloud roles (e.g. reasoning on Mistral,
the implementor on a local 7B) — the "hybrid" profiles do exactly that.

DeepSeek-R1 is a reasoning model: it emits ``<think>...</think>`` blocks before
its answer. :func:`strip_reasoning` removes them so downstream parsers see only
the final content. We also expose helpers to coerce model output into JSON,
which the agents rely on heavily.
"""
from __future__ import annotations

import json
import os
import re
from functools import lru_cache
from typing import Any, Dict, List, Optional, Tuple

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage
from langchain_ollama import ChatOllama

from .config import Config, load_config

_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
# Some models leave a dangling, unclosed <think> if truncated.
_OPEN_THINK_RE = re.compile(r"<think>.*", re.DOTALL | re.IGNORECASE)

# Recognised provider prefixes. Anything else (or no prefix) is treated as a
# local Ollama model so existing configs keep working unchanged.
_CLOUD_PROVIDERS = {"mistral"}


def split_provider(model: str) -> Tuple[str, str]:
    """Return ``(provider, model_name)`` for a config model string.

    ``"mistral:mistral-small-latest"`` -> ``("mistral", "mistral-small-latest")``;
    a bare ``"qwen2.5-coder:7b"`` (no recognised prefix) -> ``("ollama", "...")``.
    Note Ollama tags also contain a colon (``model:tag``), so only a *recognised*
    leading provider token counts as a prefix.
    """
    head, _, rest = model.partition(":")
    if rest and head.lower() in _CLOUD_PROVIDERS:
        return head.lower(), rest
    if rest and head.lower() == "ollama":
        return "ollama", rest
    return "ollama", model


def strip_reasoning(text: str) -> str:
    """Remove DeepSeek-R1 ``<think>`` reasoning blocks from a response."""
    if not text:
        return ""
    text = _THINK_RE.sub("", text)
    text = _OPEN_THINK_RE.sub("", text)
    return text.strip()


@lru_cache(maxsize=32)
def _build_ollama(
    model: str,
    base_url: str,
    num_ctx: int,
    temperature: float,
    request_timeout: int,
    keep_alive: str,
    num_predict: int,
) -> ChatOllama:
    """Cached ChatOllama builder keyed on its hashable params."""
    kwargs: Dict[str, Any] = dict(
        model=model,
        base_url=base_url,
        num_ctx=num_ctx,
        temperature=temperature,
        keep_alive=keep_alive,
        client_kwargs={"timeout": request_timeout},
    )
    # num_predict < 0 means "unbounded" — only pass a positive cap.
    if num_predict and num_predict > 0:
        kwargs["num_predict"] = num_predict
    return ChatOllama(**kwargs)


@lru_cache(maxsize=16)
def _build_mistral(
    model: str,
    temperature: float,
    request_timeout: int,
    num_predict: int,
    max_retries: int,
):
    """Cached ChatMistralAI builder. Imported lazily so the dependency is only
    required when a Mistral role is actually configured."""
    try:
        from langchain_mistralai import ChatMistralAI
    except ImportError as exc:  # pragma: no cover - clear actionable message
        raise RuntimeError(
            "A role is configured for Mistral but 'langchain-mistralai' is not "
            "installed. Run: pip install langchain-mistralai"
        ) from exc
    if not os.environ.get("MISTRAL_API_KEY"):
        raise RuntimeError(
            "A role is configured for Mistral but MISTRAL_API_KEY is not set. "
            "Export your key: set MISTRAL_API_KEY=... (or add it to the env)."
        )
    kwargs: Dict[str, Any] = dict(
        model=model,
        temperature=temperature,
        timeout=request_timeout,
        max_retries=max_retries,
    )
    if num_predict and num_predict > 0:
        kwargs["max_tokens"] = num_predict
    return ChatMistralAI(**kwargs)


def get_llm(role: str, config: Optional[Config] = None, **overrides: Any):
    """Return a chat model configured for ``role`` (Ollama or Mistral).

    ``role`` is a config key such as ``planner_model`` (or the short ``planner``).
    ``overrides`` can set ``temperature``/``num_ctx`` ad-hoc for a single caller.
    """
    cfg = config or load_config()
    model = cfg.model_for(role)
    role_opts = cfg.options_for(role)
    provider, model_name = split_provider(model)

    temperature = overrides.get(
        "temperature", role_opts.get("temperature", cfg.temperature)
    )
    num_predict = overrides.get(
        "num_predict", role_opts.get("num_predict", cfg.num_predict)
    )

    if provider == "mistral":
        return _build_mistral(
            model=model_name,
            temperature=float(temperature),
            request_timeout=cfg.request_timeout,
            num_predict=int(num_predict),
            max_retries=cfg.cloud_max_retries,
        )

    # Default: local Ollama.
    num_ctx = overrides.get("num_ctx", role_opts.get("num_ctx", cfg.num_ctx))
    return _build_ollama(
        model=model_name,
        base_url=cfg.base_url,
        num_ctx=int(num_ctx),
        temperature=float(temperature),
        request_timeout=cfg.request_timeout,
        keep_alive=cfg.keep_alive,
        num_predict=int(num_predict),
    )


def chat(
    role: str,
    system: str,
    user: str,
    config: Optional[Config] = None,
    strip: bool = True,
    **overrides: Any,
) -> str:
    """Convenience: one system + one user message, return text content.

    Strips DeepSeek reasoning blocks by default.
    """
    llm = get_llm(role, config=config, **overrides)
    messages: List[BaseMessage] = [SystemMessage(content=system), HumanMessage(content=user)]
    resp = llm.invoke(messages)
    content = resp.content if isinstance(resp.content, str) else str(resp.content)
    return strip_reasoning(content) if strip else content


# --------------------------------------------------------------------------
# JSON extraction helpers
# --------------------------------------------------------------------------
_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)


def extract_json(text: str) -> Optional[Any]:
    """Best-effort extraction of a JSON object/array from model text.

    Tries, in order: fenced code blocks, then the first balanced ``{...}`` or
    ``[...]`` span. Returns the parsed object or ``None``.
    """
    if not text:
        return None
    text = strip_reasoning(text)

    candidates: List[str] = []
    candidates.extend(m.group(1).strip() for m in _FENCE_RE.finditer(text))

    # Balanced-span scan for the first { or [.
    for opener, closer in (("{", "}"), ("[", "]")):
        start = text.find(opener)
        if start == -1:
            continue
        depth = 0
        for i in range(start, len(text)):
            ch = text[i]
            if ch == opener:
                depth += 1
            elif ch == closer:
                depth -= 1
                if depth == 0:
                    candidates.append(text[start : i + 1])
                    break

    for cand in candidates:
        try:
            return json.loads(cand)
        except (json.JSONDecodeError, ValueError):
            continue
    # Last resort: try the whole thing.
    try:
        return json.loads(text)
    except (json.JSONDecodeError, ValueError):
        return None


def chat_json(
    role: str,
    system: str,
    user: str,
    config: Optional[Config] = None,
    default: Any = None,
    **overrides: Any,
) -> Any:
    """Call the model and parse JSON from its reply, returning ``default`` on failure."""
    text = chat(role, system, user, config=config, **overrides)
    parsed = extract_json(text)
    return parsed if parsed is not None else default


def healthcheck(config: Optional[Config] = None) -> Dict[str, Any]:
    """Report per-role model availability across providers.

    For local (Ollama) roles: checks the model is pulled and Ollama is up.
    For cloud (Mistral) roles: checks the relevant API key is set. ``reachable``
    is True if every configured *provider* is usable — so an all-cloud config
    doesn't fail just because Ollama isn't running, and vice versa.
    """
    import urllib.request

    cfg = config or load_config()
    info: Dict[str, Any] = {"base_url": cfg.base_url, "reachable": False, "models": {}}

    providers = {split_provider(m)[0] for m in cfg.models.values()}
    need_ollama = "ollama" in providers

    # Probe Ollama only if some role needs it.
    ollama_up = False
    available: set = set()
    if need_ollama:
        try:
            with urllib.request.urlopen(f"{cfg.base_url}/api/tags", timeout=5) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            ollama_up = True
            available = {m["name"] for m in data.get("models", [])}
        except Exception as exc:  # noqa: BLE001
            info["error"] = str(exc)

    mistral_key = bool(os.environ.get("MISTRAL_API_KEY"))

    for role, model in cfg.models.items():
        provider, name = split_provider(model)
        if provider == "mistral":
            avail = mistral_key
            label = f"mistral:{name}"
        else:
            avail = ollama_up and name in available
            label = name
        info["models"][role] = {"model": label, "provider": provider, "available": avail}

    # Reachable iff every provider in use is usable.
    ok = True
    if need_ollama and not ollama_up:
        ok = False
    if "mistral" in providers and not mistral_key:
        ok = False
        info.setdefault("error", "MISTRAL_API_KEY not set")
    info["reachable"] = ok
    return info
