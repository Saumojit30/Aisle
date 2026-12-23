"""Presidio must actually run when its spaCy model is installed.

The model (en_core_web_sm) is a pinned wheel dependency, so in CI and in
the Docker image these tests exercise the real Presidio path instead of
the regex fallback. They skip cleanly where the model isn't installed.
"""

import pytest

from app.security.content_filter import ContentFilter


def _model_installed() -> bool:
    try:
        import spacy

        return any(
            spacy.util.is_package(m) for m in ("en_core_web_sm", "en_core_web_lg")
        )
    except Exception:
        return False


pytestmark = pytest.mark.skipif(
    not _model_installed(), reason="spaCy model not installed; regex fallback in use"
)


def test_presidio_engine_initializes_with_installed_model():
    cf = ContentFilter()
    assert cf.presidio_model in ("en_core_web_sm", "en_core_web_lg")
    assert cf._presidio_analyzer is not None


def test_presidio_redacts_email_and_card():
    cf = ContentFilter()
    redacted, findings = cf.redact_pii(
        "Email alice@example.com, card 4111-1111-1111-1111"
    )
    assert "alice@example.com" not in redacted
    assert "4111" not in redacted
    types = {f["type"] for f in findings}
    # Presidio entity names, proving the NLP path ran (regex fallback
    # reports "email"/"credit_card" instead).
    assert "email_address" in types
    assert "credit_card" in types
