"""Official DeepSeek API host checks and shared provider lookup."""
from urllib.parse import urlsplit

DEEPSEEK_OFFICIAL_HOST = "api.deepseek.com"
DEEPSEEK_BASE_URL = "https://api.deepseek.com"
DEEPSEEK_SEARCH_URL = "https://api.deepseek.com/v1/tools/search"
DEEPSEEK_ASR_URL = "https://api.deepseek.com/v1/tools/asr"
DEEPSEEK_TTS_URL = "https://api.deepseek.com/v1/tools/tts"

_VALID_OFFICIAL_PATHS = frozenset(("", "/v1", "/anthropic", "/anthropic/v1", "/beta"))


def is_official_deepseek_base_url(base_url: str | None) -> bool:
    """Return True only for exact HTTPS official DeepSeek endpoints."""
    try:
        parsed = urlsplit(str(base_url or "").strip())
        if (
            parsed.scheme == "https"
            and (parsed.hostname or "").lower() == DEEPSEEK_OFFICIAL_HOST
            and parsed.port in (None, 443)
            and not (parsed.username or parsed.password or parsed.query or parsed.fragment)
            and parsed.path.rstrip("/") in _VALID_OFFICIAL_PATHS
        ):
            return True
    except ValueError:
        return False
    return False


def get_official_deepseek_provider(provider_id: str | None = None) -> dict | None:
    """Locate an enabled official DeepSeek provider with a configured API key."""
    from app.services.provider import ProviderService

    if provider_id:
        provider = ProviderService.get_provider_by_id(provider_id)
        if (
            provider
            and provider.get("enabled", True)
            and provider.get("api_key")
            and is_official_deepseek_base_url(provider.get("base_url"))
        ):
            return provider
        return None

    direct = ProviderService.get_provider_by_id("deepseek")
    if (
        direct
        and direct.get("enabled", True)
        and direct.get("api_key")
        and is_official_deepseek_base_url(direct.get("base_url"))
    ):
        return direct

    try:
        providers = ProviderService.get_all_providers()
    except Exception:
        return None
    for row in providers or []:
        if (
            row
            and row.get("enabled", True)
            and row.get("api_key")
            and is_official_deepseek_base_url(row.get("base_url"))
        ):
            return row
    return None
