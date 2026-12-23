from .base import Provider
from .gemini import GeminiProvider

PROVIDERS: dict[str, Provider] = {p.name: p for p in (GeminiProvider(),)}
