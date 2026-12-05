"""Bring-your-own AI, used by the optional Ask page. Off unless AI_PROVIDER is set.

AI_PROVIDER = none (default) | bedrock | anthropic | openai | openai_compatible
AI_MODEL    = model name for the provider (Anthropic names are mapped to Bedrock's us. profiles)

Credentials come from each SDK's own environment variables, set by the operator and never committed:
  bedrock            AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY (or an instance role), BEDROCK_REGION (us-east-1)
  anthropic          ANTHROPIC_API_KEY
  openai             OPENAI_API_KEY
  openai_compatible  AI_BASE_URL and AI_API_KEY (any OpenAI-compatible endpoint, including a local model)

The SDKs are optional installs (anthropic[bedrock] or openai), imported only when a provider needs them, so
the app runs with AI off and no AI packages at all.

"""
import os

PROVIDERS = ("none", "bedrock", "anthropic", "openai", "openai_compatible")

DEFAULT_MODELS = {
    "bedrock": "claude-sonnet-4-6",
    "anthropic": "claude-sonnet-4-6",
    "openai": "",
    "openai_compatible": "",
}

# us. inference profiles keep Bedrock traffic in US Regions .
_BEDROCK_IDS = {
    "claude-sonnet-4-6": "us.anthropic.claude-sonnet-4-6",
    "claude-sonnet-5-5": "us.anthropic.claude-sonnet-5-5",
    "claude-opus-5-5": "us.anthropic.claude-opus-5-5",
    "claude-haiku-5-5": "us.anthropic.claude-haiku-5-5",
}


class AIDisabled(RuntimeError):
    """Raised when something asks for AI while AI_PROVIDER=none. Callers must have a no-AI path."""


def provider() -> str:
    p = os.getenv("AI_PROVIDER", "none").strip().lower() or "none"
    if p not in PROVIDERS:
        raise ValueError(f"AI_PROVIDER must be one of {', '.join(PROVIDERS)}; got {p!r}")
    return p


def enabled() -> bool:
    return provider() != "none"


def model() -> str:
    p = provider()
    name = os.getenv("AI_MODEL") or DEFAULT_MODELS.get(p, "")
    if p == "bedrock":
        return _BEDROCK_IDS.get(name, name)
    return name


def complete(system: str, prompt: str, max_tokens: int = 1500) -> str:
    """One system + user turn, plain text back. Raises AIDisabled when AI is off."""
    p = provider()
    if p == "none":
        raise AIDisabled("AI is turned off (AI_PROVIDER=none)")
    if not model():
        raise ValueError(f"Set AI_MODEL for AI_PROVIDER={p}")
    if p in ("bedrock", "anthropic"):
        import anthropic
        client = (anthropic.AnthropicBedrock(aws_region=os.getenv("BEDROCK_REGION", "us-east-1"))
                  if p == "bedrock" else anthropic.Anthropic())
        msg = client.messages.create(model=model(), max_tokens=max_tokens, system=system,
                                     messages=[{"role": "user", "content": prompt}])
        return "".join(b.text for b in msg.content if getattr(b, "type", "") == "text")
    import openai
    if p == "openai_compatible":
        client = openai.OpenAI(base_url=os.environ["AI_BASE_URL"], api_key=os.getenv("AI_API_KEY", "none"))
    else:
        client = openai.OpenAI()
    resp = client.chat.completions.create(model=model(), max_tokens=max_tokens, messages=[
        {"role": "system", "content": system}, {"role": "user", "content": prompt}])
    return resp.choices[0].message.content or ""
