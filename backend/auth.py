"""Fixed local test identities.

These bearer tokens are fake fixtures for local development and automated tests.
They are not production secrets and do not correspond to any real account,
merchant, customer, or payment credential.
"""

from __future__ import annotations

TEST_TOKENS: dict[str, dict[str, str]] = {
    "local-test-merchant": {"role": "merchant", "id": "merchant-test-1"},
    "local-test-merchant-2": {"role": "merchant", "id": "merchant-test-2"},
    "local-test-reviewer": {"role": "platform_reviewer", "id": "reviewer-test-1"},
    "local-test-operator": {"role": "platform_operator", "id": "operator-test-1"},
}

ROLE_MERCHANT = "merchant"
ROLE_REVIEWER = "platform_reviewer"
ROLE_OPERATOR = "platform_operator"
