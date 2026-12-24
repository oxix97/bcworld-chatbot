from .base import Provider
from .gemini import GeminiProvider
from .openai import OpenAIProvider

PROVIDERS: dict[str, Provider] = {
    p.name: p for p in (GeminiProvider(), OpenAIProvider())
}
