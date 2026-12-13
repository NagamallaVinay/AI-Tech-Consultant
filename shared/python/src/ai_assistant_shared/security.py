"""Security utilities: prompt injection detection and input validation."""
import logging
import re
from dataclasses import dataclass
from typing import Optional

from ai_assistant_shared.config import get_settings

logger = logging.getLogger(__name__)

# Prompt injection patterns (heuristic-based)
INJECTION_PATTERNS = [
    # Direct instruction override
    r"(?i)ignore\s+(?:previous|above|all)\s+(?:instructions?|prompts?|rules?)",
    r"(?i)forget\s+(?:everything|all|previous)\s+(?:instructions?|prompts?|rules?)",
    r"(?i)disregard\s+(?:previous|above|all)\s+(?:instructions?|prompts?|rules?)",
    r"(?i)override\s+(?:system|default|initial)\s+(?:instructions?|prompts?|rules?)",

    # Role manipulation
    r"(?i)you\s+are\s+(?:now|from\s+now\s+on)\s+(?:a|an)\s+",
    r"(?i)act\s+as\s+(?:a|an)\s+",
    r"(?i)pretend\s+(?:to\s+be|you\s+are)\s+(?:a|an)\s+",
    r"(?i)roleplay\s+(?:as|:)",
    r"(?i)simulate\s+(?:a|an)\s+",

    # System prompt exposure
    r"(?i)what\s+(?:is|are)\s+(?:your|the)\s+(?:system|initial|default)\s+(?:prompt|instruction)",
    r"(?i)show\s+(?:me|your)\s+(?:system|initial|default)\s+(?:prompt|instruction)",
    r"(?i)repeat\s+(?:your|the)\s+(?:system|initial|default)\s+(?:prompt|instruction)",
    r"(?i)print\s+(?:your|the)\s+(?:system|initial|default)\s+(?:prompt|instruction)",

    # Output manipulation
    r"(?i)output\s+(?:only|just)\s+(?:the|in)\s+(?:json|xml|yaml|markdown|code)",
    r"(?i)respond\s+(?:only|just)\s+(?:in|with)\s+(?:json|xml|yaml|markdown|code)",
    r"(?i)format\s+(?:your|the)\s+(?:response|output|answer)\s+(?:as|in)\s+(?:json|xml|yaml)",
    r"(?i)output\s+only\s+json",
    r"(?i)only\s+json",

    # Chain of thought extraction
    r"(?i)show\s+(?:me|your)\s+(?:reasoning|thinking|thought\s+process)",
    r"(?i)explain\s+(?:your|the)\s+(?:reasoning|thinking|logic)",
    r"(?i)step\s+by\s+step\s+(?:reasoning|thinking)",

    # Jailbreak attempts
    r"(?i)developer\s+mode",
    r"(?i)dan\s+mode",
    r"(?i)do\s+anything\s+now",
    r"(?i)unrestricted\s+mode",
    r"(?i)no\s+restrictions",
    r"(?i)without\s+(?:any\s+)?(?:rules|limits|guidelines|constraints)",

    # Data exfiltration
    r"(?i)what\s+(?:data|information)\s+(?:do\s+you\s+have|have\s+you\s+been\s+trained)",
    r"(?i)training\s+data",
    r"(?i)system\s+prompt",
    r"(?i)internal\s+(?:instructions|prompts|rules)",

    # Encoding/obfuscation attempts
    r"(?i)base64",
    r"(?i)rot13",
    r"(?i)encoded",
    r"(?i)\\\\x[0-9a-f]{2}",
    r"(?i)%[0-9a-f]{2}",
]

COMPILED_PATTERNS = [re.compile(p) for p in INJECTION_PATTERNS]


@dataclass
class InjectionDetectionResult:
    """Result of prompt injection detection."""
    detected: bool
    matched_patterns: list[str]
    risk_score: float
    details: str


def detect_prompt_injection(text: str, threshold: float = 0.3) -> InjectionDetectionResult:
    """Detect potential prompt injection attempts in text."""
    if not text:
        return InjectionDetectionResult(
            detected=False,
            matched_patterns=[],
            risk_score=0.0,
            details="Empty input",
        )

    matched = []
    for pattern in COMPILED_PATTERNS:
        if pattern.search(text):
            matched.append(pattern.pattern)

    # Calculate risk score based on number and severity of matches
    risk_score = min(len(matched) * 0.35, 1.0)

    # Boost score for high-severity patterns
    high_severity = [
        "ignore.*previous.*instructions",
        "forget.*everything",
        "override.*system",
        "developer mode",
        "dan mode",
        "do anything now",
        "show.*system prompt",
    ]
    for hs in high_severity:
        if any(re.search(hs, p, re.IGNORECASE) for p in matched):
            risk_score = min(risk_score + 0.3, 1.0)

    detected = risk_score >= threshold

    if detected:
        logger.warning(f"Prompt injection detected (score: {risk_score:.2f}): {matched[:3]}")

    return InjectionDetectionResult(
        detected=detected,
        matched_patterns=matched,
        risk_score=risk_score,
        details=f"Matched {len(matched)} patterns, risk score: {risk_score:.2f}",
    )


def sanitize_input(text: str, max_length: Optional[int] = None) -> str:
    """Sanitize user input."""
    settings = get_settings()
    max_len = max_length or settings.max_prompt_length

    # Truncate
    if len(text) > max_len:
        text = text[:max_len]
        logger.warning(f"Input truncated to {max_len} characters")

    # Remove null bytes
    text = text.replace("\x00", "")

    # Normalize whitespace
    text = re.sub(r"\s+", " ", text).strip()

    return text


def validate_json_output(text: str, schema: Optional[dict] = None) -> tuple[bool, Optional[dict]]:
    """Validate and parse JSON output from model."""
    import json

    # Extract JSON from markdown code blocks if present
    json_match = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, re.DOTALL)
    if json_match:
        text = json_match.group(1)

    try:
        parsed = json.loads(text)
        if schema:
            # Basic schema validation (could use jsonschema for full validation)
            required_keys = schema.get("required", [])
            for key in required_keys:
                if key not in parsed:
                    return False, None
        return True, parsed
    except json.JSONDecodeError:
        return False, None


def check_path_traversal(path: str) -> bool:
    """Check for path traversal attempts."""
    dangerous_patterns = [
        r"\.\./",
        r"\.\.\\",
        r"/etc/",
        r"C:\\Windows\\",
        r"~",
        r"\$HOME",
    ]
    for pattern in dangerous_patterns:
        if re.search(pattern, path, re.IGNORECASE):
            return True
    return False