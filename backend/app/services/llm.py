import logging
import asyncio
import time
import functools
from typing import Any, Dict, Callable
import httpx

from app.core.config import settings
from app.services.ai_optimizer import ai_cache, token_tracker

logger = logging.getLogger(__name__)


class AIServiceError(Exception):
    def __init__(self, message: str, details: str = None):
        super().__init__(message)
        self.details = details


class NonRetryableAIError(AIServiceError):
    """Raised for client-side failures (auth, billing, unknown model) that retrying cannot fix."""


# Status codes where retrying the same request is pointless.
NON_RETRYABLE_STATUS = {400, 401, 402, 403, 404}


def with_retry(retries: int = 2, delay: float = 1.0):
    def decorator(func: Callable):
        @functools.wraps(func)
        async def wrapper(*args, **kwargs):
            last_exc = None
            for i in range(retries + 1):
                try:
                    return await func(*args, **kwargs)
                except NonRetryableAIError:
                    raise
                except Exception as e:
                    last_exc = e
                    if i < retries:
                        wait = delay * (2 ** i)
                        logger.warning(f"Retry {i+1}/{retries} for {func.__name__} after {wait}s. Error: {e}")
                        await asyncio.sleep(wait)
            raise last_exc
        return wrapper
    return decorator


async def _http_post(url: str, json_data: dict, headers: dict, timeout: float = 30.0) -> dict:
    async with httpx.AsyncClient(timeout=timeout, verify=True) as client:
        response = await client.post(url, json=json_data, headers=headers)
        if response.status_code != 200:
            body = response.text[:500]
            logger.error(f"HTTP {response.status_code}: {body}")
            if response.status_code in NON_RETRYABLE_STATUS:
                raise NonRetryableAIError(
                    f"HTTP {response.status_code} from provider",
                    details=body
                )
            response.raise_for_status()
        return response.json()


@ai_cache(expire=86400)
@with_retry(retries=1)
async def ask_gemini(prompt: str) -> str:
    if not settings.gemini_api_key or settings.gemini_api_key == "change-me":
        raise AIServiceError("Gemini API key is not configured.")

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{settings.gemini_default_model}:generateContent?key={settings.gemini_api_key}"
    headers = {"Content-Type": "application/json"}
    payload = {
        "contents": [{"parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.7,
            "maxOutputTokens": 2048,
            "topP": 0.95,
        }
    }

    result = await _http_post(url, payload, headers)
    candidates = result.get("candidates", [])
    if candidates and candidates[0].get("content", {}).get("parts"):
        text = candidates[0]["content"]["parts"][0].get("text", "")
        token_tracker.track(settings.gemini_default_model, len(prompt) // 4, len(text) // 4)
        return text
    raise AIServiceError("Gemini returned empty response.")


GROQ_FALLBACK_MODEL = "openai/gpt-oss-120b"
OPENROUTER_FALLBACK_MODEL = "nvidia/nemotron-3.5-lightning:free"


def _is_model_not_found_error(exc: Exception) -> bool:
    text = (str(getattr(exc, "details", "") or "") + " " + str(exc)).lower()
    return (
        "model_not_found" in text
        or "model not found" in text
        or ("does not exist" in text and "model" in text)
        or ("invalid_request_error" in text and "model" in text)
    )


def _is_openrouter_credit_error(exc: Exception) -> bool:
    msg = str(exc)
    detail = str(getattr(exc, "details", "") or "").lower()
    return "HTTP 402" in msg or "insufficient credits" in detail or "unavailable for free" in detail


@ai_cache(expire=86400)
@with_retry(retries=1)
async def ask_groq(prompt: str) -> str:
    if not settings.groq_api_key or settings.groq_api_key == "change-me":
        raise AIServiceError("Groq API key is not configured.")

    url = "https://api.groq.com/openai/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {settings.groq_api_key.strip()}",
        "Content-Type": "application/json",
        "User-Agent": settings.user_agent
    }
    requested_model = (settings.groq_default_model or "").strip() or GROQ_FALLBACK_MODEL
    payload = {
        "model": requested_model,
        "messages": [
            {"role": "system", "content": "You are a specialized construction assistant for ConstAI Nigeria."},
            {"role": "user", "content": prompt}
        ],
        "max_tokens": 2048,
        "temperature": 0.7,
    }

    used_model = requested_model
    try:
        result = await _http_post(url, payload, headers)
    except NonRetryableAIError as e:
        if requested_model != GROQ_FALLBACK_MODEL and _is_model_not_found_error(e):
            logger.warning(
                f"Groq model '{requested_model}' unavailable; falling back to '{GROQ_FALLBACK_MODEL}'."
            )
            payload["model"] = GROQ_FALLBACK_MODEL
            used_model = GROQ_FALLBACK_MODEL
            result = await _http_post(url, payload, headers)
        else:
            raise
    text = result.get("choices", [{}])[0].get("message", {}).get("content", "")
    usage = result.get("usage", {})
    token_tracker.track(used_model, usage.get("prompt_tokens", 0), usage.get("completion_tokens", 0))
    return text


@ai_cache(expire=86400)
@with_retry(retries=1)
async def ask_openrouter(prompt: str) -> str:
    if not settings.openrouter_api_key or settings.openrouter_api_key == "change-me":
        raise AIServiceError("OpenRouter API key is not configured.")

    url = "https://openrouter.ai/api/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {settings.openrouter_api_key.strip()}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://constai.nigeria",
        "X-Title": "ConstAI Nigeria",
    }
    requested_model = (settings.openrouter_default_model or "").strip() or OPENROUTER_FALLBACK_MODEL
    payload = {
        "model": requested_model,
        "messages": [{"role": "user", "content": prompt}],
        "max_tokens": 2048,
    }

    try:
        result = await _http_post(url, payload, headers, timeout=40.0)
    except NonRetryableAIError as e:
        if requested_model != OPENROUTER_FALLBACK_MODEL and _is_openrouter_credit_error(e):
            logger.warning(
                f"OpenRouter model '{requested_model}' unavailable on this account; falling back to '{OPENROUTER_FALLBACK_MODEL}'."
            )
            payload["model"] = OPENROUTER_FALLBACK_MODEL
            result = await _http_post(url, payload, headers, timeout=40.0)
        else:
            raise
    text = result.get("choices", [{}])[0].get("message", {}).get("content", "")
    return text


async def get_ai_health() -> Dict[str, bool]:
    return {
        "gemini": bool(settings.gemini_api_key and settings.gemini_api_key != "change-me"),
        "groq": bool(settings.groq_api_key and settings.groq_api_key != "change-me"),
        "openrouter": bool(settings.openrouter_api_key and settings.openrouter_api_key != "change-me")
    }


async def ask_ai(prompt: str) -> str:
    health = await get_ai_health()
    providers = []

    # Ordered by reliability. Groq first: it is confirmed working and has no
    # per-token billing block. Gemini/OpenRouter follow as fallbacks (Gemini is
    # currently credit-depleted, OpenRouter is free-tier rate limited).
    if health["groq"]:
        providers.append(("Groq", ask_groq))
    if health["gemini"]:
        providers.append(("Gemini", ask_gemini))
    if health["openrouter"]:
        providers.append(("OpenRouter", ask_openrouter))

    if not providers:
        raise AIServiceError("No AI providers configured. Connectivity is offline.")

    errors = []
    for name, provider_func in providers:
        try:
            logger.info(f"AI Orchestrator: Attempting {name}...")
            result = await provider_func(prompt)
            if result:
                logger.info(f"AI Orchestrator: {name} Success.")
                return result
        except Exception as e:
            err_msg = f"{name} failed: {str(e)}"
            extra = getattr(e, "details", None)
            if extra:
                err_msg += f" :: {str(extra)[:300]}"
            logger.warning(f"AI Orchestrator: {err_msg}")
            errors.append(err_msg)

    error_summary = " | ".join(errors)
    logger.error(f"AI Orchestrator: All providers failed. {error_summary}")
    raise AIServiceError("AI Strategy Service encountered a complete outage.", details=error_summary)
