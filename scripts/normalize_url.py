"""URL normalizer for Polygraph runner."""
import re


def normalize_base_url(url: str | None) -> str | None:
    """Canonicalize URLs by removing trailing slashes, default ports, and whitespace.

    Args:
        url: URL to normalize, or None/empty string

    Returns:
        Normalized URL with /v1/chat/completions endpoint appended, or the original input if None/empty
    """
    # Handle None and empty cases explicitly
    if url is None or url == "":
        return None if url is None else "http://127.0.0.1:11434/v1/chat/completions"
    
    # Strip leading/trailing whitespace
    url = url.strip()
    
    # If now empty after stripping, return empty string (will use local Ollama default)
    if url == "":
        return ""
    
    from urllib.parse import urlparse
    
    parsed = urlparse(url)
    
    # Normalize scheme to lowercase
    scheme = parsed.scheme.lower()
    
    # Normalize the netloc (lowercase)
    netloc = parsed.netloc.lower()
    
    # Remove default ports
    if parsed.port is not None:
        if (parsed.scheme == "http" and parsed.port == 80) or \
           (parsed.scheme == "https" and parsed.port == 443):
            netloc = netloc.split(":")[0]
    
    # Remove trailing dot from domain (if present)
    if netloc.endswith("."):
        netloc = netloc[:-1]
    
    # Collapse repeated slashes, then keep only non-empty path segments.
    collapsed = re.sub(r"/{2,}", "/", parsed.path or "")
    segments = [seg for seg in collapsed.split("/") if seg != ""]

    tail = ["v1", "chat", "completions"]
    if len(segments) >= len(tail) and [s.lower() for s in segments[-len(tail):]] == tail:
        # Already a canonical endpoint -> preserve it (idempotency).
        canonical = segments
    else:
        while segments and segments[-1].lower() == "v1":
            segments.pop()
        canonical = segments + tail

    reconstructed = f"{scheme}://{netloc}/" + "/".join(canonical) if url.strip() != "" else ""
    return reconstructed
