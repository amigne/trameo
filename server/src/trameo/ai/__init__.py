"""AI providers (ADR 0032): keys at three levels, provider adapters, chatbot, writing,
editing, images."""

from trameo.ai.crypto import KeyBox, MasterKeyError, Unreadable, generate_master_key
from trameo.ai.network import BlockedAddress, InvalidUrl, check_url
from trameo.ai.prompts import (
    ContextPage,
    edit_prompt,
    fit_history,
    fit_pages,
    system_prompt,
    write_prompt,
)
from trameo.ai.providers import (
    PRESETS,
    PROVIDERS,
    Delta,
    Done,
    GeneratedImage,
    Message,
    ModelInfo,
    Provider,
    ProviderError,
    Shape,
)
from trameo.ai.service import (
    AiService,
    AiUnavailable,
    ConversationInfo,
    KeyInfo,
    MessageInfo,
    UsageLine,
)
from trameo.ai.settings import FEATURES, LEVELS, AiSettings, Feature, Level

__all__ = [
    "FEATURES",
    "LEVELS",
    "PRESETS",
    "PROVIDERS",
    "AiService",
    "AiSettings",
    "AiUnavailable",
    "BlockedAddress",
    "ContextPage",
    "ConversationInfo",
    "Delta",
    "Done",
    "Feature",
    "GeneratedImage",
    "InvalidUrl",
    "KeyBox",
    "KeyInfo",
    "Level",
    "MasterKeyError",
    "Message",
    "MessageInfo",
    "ModelInfo",
    "Provider",
    "ProviderError",
    "Shape",
    "Unreadable",
    "UsageLine",
    "check_url",
    "edit_prompt",
    "fit_history",
    "fit_pages",
    "generate_master_key",
    "system_prompt",
    "write_prompt",
]
