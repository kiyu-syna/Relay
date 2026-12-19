"""What a Fingerprint Chromium profile reports beyond its seed: platform, window size, and time zone and language from its proxy's address."""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from typing import Any, Callable

import requests

from services.browser.local_chromium_config import (
    LocalProxyConfig,
    fingerprint_launch_args,
    resolve_local_proxy_config,
)

GEO_URL = "https://ipwho.is/?fields=success,ip,country_code,timezone"
GEO_TTL_SECONDS = 6 * 3600
GEO_RETRY_SECONDS = 600

WINDOW_SIZES = ((1366, 768), (1440, 900), (1536, 864), (1600, 900), (1920, 1080), (1280, 800))

_LOCALE_BY_COUNTRY = {
    "VN": "vi-VN", "US": "en-US", "GB": "en-GB", "CA": "en-CA", "AU": "en-AU", "NZ": "en-NZ", "IE": "en-IE",
    "SG": "en-SG", "IN": "en-IN", "PH": "en-PH", "JP": "ja-JP", "KR": "ko-KR", "CN": "zh-CN", "HK": "zh-HK",
    "TW": "zh-TW", "TH": "th-TH", "ID": "id-ID", "MY": "ms-MY", "DE": "de-DE", "FR": "fr-FR", "ES": "es-ES",
    "IT": "it-IT", "PT": "pt-PT", "BR": "pt-BR", "MX": "es-MX", "AR": "es-AR", "NL": "nl-NL", "PL": "pl-PL",
    "RU": "ru-RU", "UA": "uk-UA", "TR": "tr-TR", "SA": "ar-SA", "AE": "ar-AE",
}

_cache: dict[str, tuple[float, dict[str, str] | None]] = {}
_lock = threading.Lock()


@dataclass(frozen=True)
class FingerprintTraits:
    window_size: tuple[int, int]
    timezone: str = ""
    locale: str = ""

    def launch_args(self) -> list[str]:
        args = [
            "--fingerprint-platform=windows",
            "--fingerprint-brand=Chrome",
            f"--window-size={self.window_size[0]},{self.window_size[1]}",
        ]
        if self.timezone:
            args.append(f"--timezone={self.timezone}")
        if self.locale:
            language = self.locale.split("-")[0]
            accept = [self.locale, language] if language != self.locale else [self.locale]
            if language != "en":
                accept += ["en-US", "en"]
            args += [f"--lang={self.locale}", f"--accept-lang={','.join(dict.fromkeys(accept))}"]
        return args


def _proxy_url(proxy: LocalProxyConfig) -> str:
    server = proxy.server if "://" in proxy.server else f"http://{proxy.server}"
    scheme, rest = server.split("://", 1)
    if proxy.username:
        rest = f"{proxy.username}:{proxy.password}@{rest}"
    return f"{scheme}://{rest}"


def _fetch_geo(proxy: LocalProxyConfig) -> dict[str, str] | None:
    url = _proxy_url(proxy)
    try:
        data = requests.get(GEO_URL, proxies={"http": url, "https": url}, timeout=8).json()
    except (requests.RequestException, ValueError):
        return None
    if not isinstance(data, dict) or not data.get("success"):
        return None
    timezone = str((data.get("timezone") or {}).get("id") or "")
    return {"country": str(data.get("country_code") or "").upper(), "timezone": timezone, "ip": str(data.get("ip") or "")}


def proxy_geo(
    proxy: LocalProxyConfig | None,
    *,
    fetch: Callable[[LocalProxyConfig], dict[str, str] | None] = _fetch_geo,
    now: Callable[[], float] = time.monotonic,
) -> dict[str, str] | None:
    """Country and time zone of the address this proxy leaves from, remembered for a while."""
    if proxy is None:
        return None
    key = _proxy_url(proxy)
    with _lock:
        cached = _cache.get(key)
        if cached and cached[0] > now():
            return cached[1]
    geo = fetch(proxy)
    with _lock:
        _cache[key] = (now() + (GEO_TTL_SECONDS if geo else GEO_RETRY_SECONDS), geo)
    return geo


def fingerprint_traits(seed: int, geo: dict[str, str] | None = None) -> FingerprintTraits:
    geo = geo or {}
    return FingerprintTraits(
        window_size=WINDOW_SIZES[seed % len(WINDOW_SIZES)],
        timezone=geo.get("timezone", ""),
        locale=_LOCALE_BY_COUNTRY.get(geo.get("country", ""), ""),
    )


def profile_fingerprint_args(seed: int | None, proxy: dict[str, Any] | LocalProxyConfig | None) -> list[str]:
    """Every fingerprint flag for one profile launch. Without a proxy the real time zone and language stay."""
    if seed is None:
        return []
    config = proxy if isinstance(proxy, LocalProxyConfig) or proxy is None else resolve_local_proxy_config(proxy)
    args = [*fingerprint_launch_args(seed), *fingerprint_traits(seed, proxy_geo(config)).launch_args()]
    if config is not None:
        # WebRTC may not send UDP around the proxy, or the real address shows through it.
        args.append("--disable-non-proxied-udp")
    return args
