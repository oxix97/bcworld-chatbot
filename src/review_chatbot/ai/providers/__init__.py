from .base import Provider
from .openai import OpenAIProvider

PROVIDERS: dict[str, Provider] = {p.name: p for p in (OpenAIProvider(),)}
