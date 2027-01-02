"""``settings.anthropic``: access to the Claude API, used only by ``evaluate``."""

from pydantic import SecretStr

from shared.schemas.base import StrictModel


class AnthropicSettings(StrictModel):
    # Optional, so the functions that never call the API start without it.
    api_key: SecretStr | None = None
