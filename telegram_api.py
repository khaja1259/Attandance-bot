"""Telegram Bot API requests with error messages that never expose the bot token."""

import requests


class TelegramAPIError(RuntimeError):
    """A safe-to-display Telegram API failure."""


def telegram_api_call(token, method, *, params=None, payload=None, timeout=30):
    url = f"https://api.telegram.org/bot{token}/{method}"
    try:
        response = requests.post(
            url,
            params=params,
            json=payload,
            timeout=timeout,
        )
    except requests.RequestException as error:
        raise TelegramAPIError(
            f"Telegram {method} request failed ({type(error).__name__})."
        ) from None

    try:
        body = response.json()
    except ValueError:
        body = None

    if not response.ok or not isinstance(body, dict) or not body.get("ok"):
        description = (
            body.get("description")
            if isinstance(body, dict) and isinstance(body.get("description"), str)
            else "Telegram returned an unreadable error response."
        )
        raise TelegramAPIError(
            f"Telegram {method} failed (HTTP {response.status_code}): {description}"
        )

    return body.get("result")
