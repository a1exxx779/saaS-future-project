"""The AI providers an organization can use with its own key, and how each one is called.

Two API styles:
- OpenAI-style `POST {base_url}/chat/completions`: Groq, OpenAI, Azure OpenAI (its v1 API), Ollama and any compatible
  service. The gateway calls these with its own IP-pinned HTTP client (`app.core.egress`).
- Anthropic's Messages API for Claude, through the official `anthropic` SDK. The SDK has its own HTTP client, which
  can't use the pinned transport, so Claude is only ever called at `ANTHROPIC_BASE_URL`: a customer can't point it
  elsewhere.
"""

from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple
from urllib.parse import urlparse

import anthropic

from app.services.ai_investigation import ToolCall, ToolSpec, Turn

ANTHROPIC_BASE_URL = "https://api.anthropic.com"

OPENAI_API = "openai"
ANTHROPIC_API = "anthropic"


@dataclass(frozen=True)
class ProviderSpec:
    id: str
    label: str
    api: str
    # Empty when the customer must give it (their Azure resource, a compatible service).
    base_url: str
    default_model: str
    fallback_models: Tuple[str, ...]
    # Claude: only ANTHROPIC_BASE_URL is accepted.
    fixed_base_url: bool = False
    # Ollama: no key needed, and localhost is allowed outside production.
    local: bool = False
    # Azure OpenAI takes the key in an `api-key` header; the others take `Authorization: Bearer`.
    key_header: str = "bearer"
    # Serves OpenAI's reasoning models (GPT-5, the o-series): they take `max_completion_tokens` instead of
    # `max_tokens`, accept only the default temperature and think before they answer, so calls wait longer.
    reasoning_models: bool = False


PROVIDERS: Dict[str, ProviderSpec] = {
    spec.id: spec
    for spec in (
        ProviderSpec(
            id="groq",
            label="Groq",
            api=OPENAI_API,
            base_url="https://api.groq.com/openai/v1",
            default_model="openai/gpt-oss-120b",
            fallback_models=("openai/gpt-oss-120b", "openai/gpt-oss-20b", "qwen/qwen3.6-27b", "groq/compound", "groq/compound-mini"),
        ),
        ProviderSpec(
            id="openai",
            label="OpenAI",
            api=OPENAI_API,
            base_url="https://api.openai.com/v1",
            default_model="gpt-4o-mini",
            fallback_models=("gpt-4o", "gpt-4o-mini", "gpt-4-turbo", "o1-preview", "o3-mini"),
            reasoning_models=True,
        ),
        ProviderSpec(
            id="anthropic",
            label="Anthropic",
            api=ANTHROPIC_API,
            base_url=ANTHROPIC_BASE_URL,
            default_model="claude-opus-5-5",
            fallback_models=("claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"),
            fixed_base_url=True,
        ),
        ProviderSpec(
            id="azure_openai",
            label="Azure OpenAI",
            api=OPENAI_API,
            base_url="",
            # The model is the customer's own deployment name: there is no default to guess.
            default_model="",
            fallback_models=("gpt-4o", "gpt-4o-mini", "gpt-35-turbo"),
            key_header="api-key",
            reasoning_models=True,
        ),
        ProviderSpec(
            id="ollama",
            label="Ollama",
            api=OPENAI_API,
            base_url="http://localhost:11434/v1",
            default_model="llama3.2",
            fallback_models=("llama3.2", "qwen2.5-coder", "mistral", "deepseek-r1"),
            local=True,
        ),
        ProviderSpec(
            id="openai_compatible",
            label="OpenAI-compatible",
            api=OPENAI_API,
            base_url="",
            default_model="",
            fallback_models=(),
        ),
    )
}

_AZURE_HOST_SUFFIXES = (".openai.azure.com", ".services.ai.azure.com", ".cognitiveservices.azure.com")


def get_provider(provider: Optional[str]) -> ProviderSpec:
    """The provider an admin chose. Unknown names are refused (a 400 at the API)."""
    clean = (provider or "").strip().lower()
    spec = PROVIDERS.get(clean)
    if spec is None:
        raise ValueError(f"Unknown AI provider '{clean}'. Supported: {', '.join(PROVIDERS)}.")
    return spec


def stored_provider(provider: Optional[str]) -> ProviderSpec:
    """The provider of a saved setting. A name saved before the list existed is called as OpenAI-compatible."""
    return PROVIDERS.get((provider or "").strip().lower()) or PROVIDERS["openai_compatible"]


def infer_provider(base_url: Optional[str]) -> str:
    """The provider a base URL belongs to, for requests that don't name one."""
    parsed = urlparse((base_url or "").strip())
    host = (parsed.hostname or "").lower()
    if host == "api.anthropic.com":
        return "anthropic"
    if host.endswith(_AZURE_HOST_SUFFIXES):
        return "azure_openai"
    if host == "api.groq.com":
        return "groq"
    if host == "api.openai.com":
        return "openai"
    if parsed.port == 11434 and host in ("localhost", "127.0.0.1", "::1"):
        return "ollama"
    return "openai_compatible"


def resolve_base_url(spec: ProviderSpec, base_url: Optional[str]) -> str:
    """The base URL to save for this provider. Raises ValueError when it can't be used (the SSRF checks run later)."""
    cleaned = (base_url or "").strip().rstrip("/")
    if spec.fixed_base_url:
        if cleaned and cleaned != spec.base_url:
            raise ValueError(f"{spec.label} is called at {spec.base_url} only; a custom URL isn't supported.")
        return spec.base_url
    if not cleaned:
        if not spec.base_url:
            raise ValueError(f"{spec.label} needs a base URL.")
        return spec.base_url
    if spec.id == "azure_openai" and not urlparse(cleaned).path.rstrip("/").endswith("/openai/v1"):
        raise ValueError(
            "Azure OpenAI needs the v1 endpoint of your resource: https://<resource>.openai.azure.com/openai/v1"
        )
    return cleaned


def openai_style_headers(spec: ProviderSpec, api_key: Optional[str]) -> Dict[str, str]:
    """Headers for an OpenAI-style call. No key header without a key (keyless Ollama)."""
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "ZelqoraCopilot/1.0",
    }
    clean_key = (api_key or "").strip()
    if clean_key:
        if spec.key_header == "api-key":
            headers["api-key"] = clean_key
        else:
            headers["Authorization"] = f"Bearer {clean_key}"
    return headers


class ProviderHTTPError(Exception):
    """The provider answered with an error status. Carries the status only: an error body can echo the prompt."""

    def __init__(self, status_code: int):
        super().__init__(f"HTTP {status_code}")
        self.status_code = status_code


@dataclass
class ClaudeReply:
    text: str
    # "end_turn", "max_tokens", "refusal", ...
    stop_reason: Optional[str]


def _claude_client(api_key: str, timeout: float, max_retries: int) -> anthropic.AsyncAnthropic:
    clean_key = (api_key or "").strip()
    if not clean_key:
        # The SDK would otherwise look for credentials of its own (ANTHROPIC_API_KEY and others on this server).
        raise ValueError("Claude needs the organization's API key.")
    return anthropic.AsyncAnthropic(
        api_key=clean_key,
        base_url=ANTHROPIC_BASE_URL,
        timeout=timeout,
        max_retries=max_retries,
        open_telemetry=False,
    )


async def claude_complete(
    api_key: str,
    model: str,
    system: str,
    messages: Sequence[Dict[str, str]],
    *,
    max_tokens: int,
    timeout: float,
    max_retries: int = 1,
    json_schema: Optional[Dict[str, Any]] = None,
) -> ClaudeReply:
    """One Messages API call. Raises ProviderHTTPError for an error status; network errors propagate.

    Asks for low effort: diagnoses and chat replies are short, and the newest models think by default. Sampling
    settings (temperature) aren't sent: current models reject them. If the model refuses the effort setting or the
    JSON schema (older models), the call is repeated once without them; the answer is validated by the caller anyway.
    """
    output_config: Dict[str, Any] = {"effort": "low"}
    if json_schema is not None:
        output_config["format"] = {"type": "json_schema", "schema": json_schema}

    async with _claude_client(api_key, timeout, max_retries) as client:
        try:
            try:
                response = await client.messages.create(
                    model=model,
                    max_tokens=max_tokens,
                    system=system,
                    messages=list(messages),
                    output_config=output_config,
                )
            except anthropic.BadRequestError:
                response = await client.messages.create(
                    model=model,
                    max_tokens=max_tokens,
                    system=system,
                    messages=list(messages),
                )
        except anthropic.APIStatusError as exc:
            raise ProviderHTTPError(exc.status_code) from None

    text = "".join(block.text for block in response.content if block.type == "text")
    return ClaudeReply(text=text, stop_reason=response.stop_reason)


class ClaudeConversation:
    """An investigation with Claude (`ai_investigation.Conversation`): each turn is one Messages API call.

    The history only grows, and Claude's turns go back unchanged with their thinking blocks: the newest models refuse
    an edited history. `tool_choice` is never forced, which they refuse too. As in `claude_complete`, a model that
    refuses the effort setting, the JSON schema or strict tools (older models) is asked again without them. Raises
    ProviderHTTPError for an error status; network errors propagate.
    """

    def __init__(
        self,
        api_key: str,
        model: str,
        system: str,
        user_prompt: str,
        tools: Sequence[ToolSpec],
        *,
        max_tokens: int,
        timeout: float,
        json_schema: Dict[str, Any],
        max_retries: int = 1,
    ):
        self._api_key = api_key
        self._timeout = timeout
        self._max_retries = max_retries
        self._messages: List[Dict[str, Any]] = [{"role": "user", "content": user_prompt}]
        self._request: Dict[str, Any] = {"model": model, "max_tokens": max_tokens, "system": system}
        self._tools = [{"name": t.name, "description": t.description, "input_schema": t.parameters} for t in tools]
        self._structured: Dict[str, Any] = {
            "tools": [{**tool, "strict": True} for tool in self._tools],
            "output_config": {"effort": "low", "format": {"type": "json_schema", "schema": json_schema}},
        }

    async def ask(self, *, final: bool) -> Turn:
        request = {**self._request, "messages": list(self._messages), "tool_choice": {"type": "none" if final else "auto"}}
        async with _claude_client(self._api_key, self._timeout, self._max_retries) as client:
            try:
                try:
                    response = await client.messages.create(**request, **self._structured)
                except anthropic.BadRequestError:
                    # Only on the first turn: the tools can't change once Claude has answered with thinking blocks.
                    if len(self._messages) > 1 or "output_config" not in self._structured:
                        raise
                    self._structured = {"tools": self._tools}
                    response = await client.messages.create(**request, **self._structured)
            except anthropic.APIStatusError as exc:
                raise ProviderHTTPError(exc.status_code) from None
        if response.stop_reason in ("refusal", "max_tokens"):
            return Turn(text="")  # a lookup cut off by the token limit can't be run
        self._messages.append({"role": "assistant", "content": response.content})
        return Turn(
            text="".join(block.text for block in response.content if block.type == "text"),
            calls=[ToolCall(b.id, b.name, b.input) for b in response.content if b.type == "tool_use"],
        )

    def add_results(self, results: Sequence[Tuple[ToolCall, str]]) -> None:
        self._messages.append(
            {
                "role": "user",
                "content": [{"type": "tool_result", "tool_use_id": call.id, "content": text} for call, text in results],
            }
        )


async def claude_models(api_key: str, timeout: float = 8.0) -> List[str]:
    """The Claude models this key can use, newest first. Raises ProviderHTTPError for an error status."""
    async with _claude_client(api_key, timeout, max_retries=1) as client:
        try:
            return [model.id async for model in client.models.list(limit=100)]
        except anthropic.APIStatusError as exc:
            raise ProviderHTTPError(exc.status_code) from None


def claude_messages(messages: Sequence[Dict[str, Any]]) -> List[Dict[str, str]]:
    """Chat history in the Messages API's form: user and assistant turns only, starting with a user turn."""
    turns = [
        {"role": str(m.get("role")), "content": str(m.get("content") or "")}
        for m in messages
        if m.get("role") in ("user", "assistant") and str(m.get("content") or "").strip()
    ]
    while turns and turns[0]["role"] != "user":
        turns.pop(0)
    return turns
