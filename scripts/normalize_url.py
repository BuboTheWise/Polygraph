"""URL normalizer for Polygraph runner."""
import re


def normalize_base_url(url: str | None) -> str | None:
    """Canonicalize URLs by removing trailing slashes, default ports, and whitespace.

    Args:
        url: URL to normalize, or None/empty string

    Returns:
        Normalized URL with /v1/chat/completions endpoint appended.
        None when the input is None. Empty string when the input is empty
        after stripping. Never invents a host.
    """
    if url is None:
        return None

    url = url.strip()
    if url == "":
        return ""

    from urllib.parse import urlparse

    parsed = urlparse(url if "://" in url else "http://" + url)

    scheme = (parsed.scheme or "http").lower()
    netloc = parsed.netloc.lower()
    if not netloc:
        return ""

    if parsed.port is not None:
        if (parsed.scheme == "http" and parsed.port == 80) or \
           (parsed.scheme == "https" and parsed.port == 443):
            netloc = netloc.split(":")[0]

    if netloc.endswith("."):
        netloc = netloc[:-1]

    collapsed = re.sub(r"/{2,}", "/", parsed.path or "")
    segments = [seg for seg in collapsed.split("/") if seg != ""]

    tail = ["v1", "chat", "completions"]
    if len(segments) >= len(tail) and [s.lower() for s in segments[-len(tail):]] == tail:
        canonical = segments
    else:
        while segments and segments[-1].lower() == "v1":
            segments.pop()
        canonical = segments + tail

    return f"{scheme}://{netloc}/" + "/".join(canonical)
