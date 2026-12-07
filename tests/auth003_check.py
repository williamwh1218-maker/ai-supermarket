"""Reference check for an AUTH-003 single-use authorization snapshot.

This module does not call GitHub, open a network connection, read credentials,
start a Routine, or commit code. An executor fetches the Issue, comments,
assignment events, and existing used-markers itself, builds the snapshot
described in docs/chat-issue-authorization.md, and then calls
verify_authorization. Issue-body text is not an input to the decision.

A compliant Connector comment is the only proof of authorization. An
assignment event is only a trigger: same target issue, strictly after that
comment, event assigned, and both assigner and assignee the repository
owner. The assignment event's performed_via_github_app slug is not read.
"""

from __future__ import annotations

import re

ALLOWED_REPOSITORY = "williamwh1218-maker/ai-supermarket"
CONNECTOR_APP_SLUG = "chatgpt-codex-connector"
OWNER_LOGIN = "williamwh1218-maker"
RECORD_BEGIN = "<!-- AUTH-003-RECORD"
RECORD_END = "AUTH-003-RECORD -->"

REQUIRED_KEYS = (
    "schema",
    "authorization_id",
    "repository",
    "issue",
    "scope",
    "trigger",
    "source",
    "authorizer",
    "single_use",
)

FORBIDDEN_SCOPES = frozenset({"已批准", "已授权", "已批准。", "已授权。"})
AUTHORIZATION_ID_RE = re.compile(r"^auth3-[a-z0-9]{16,64}$")
ISSUE_NUMBER_RE = re.compile(r"^[1-9][0-9]*$")
TIMESTAMP_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")

REASON_CODES = (
    "missing_record",
    "forged_record",
    "already_used",
    "cross_issue",
    "cross_repo",
    "scope_mismatch",
    "verification_failed",
)

SATISFIES = (
    "connector_create_or_update",
    "connector_assignment_triggers_routine",
    "grok_starts_restricted_development",
)


def verify_authorization(snapshot: dict) -> dict:
    """Decide whether one bound ChatGPT authorization may start restricted work.

    The caller must set target.intended_scope from the Routine task before
    reading the record. This function never copies scope out of a record to
    make the comparison succeed.
    """

    if not isinstance(snapshot, dict):
        return _stop("verification_failed")
    target = snapshot.get("target")
    if not isinstance(target, dict):
        return _stop("verification_failed")
    if target.get("repository") != ALLOWED_REPOSITORY:
        return _stop("cross_repo")

    intended_scope = target.get("intended_scope")
    target_issue = target.get("issue")
    if not _valid_intended_scope(intended_scope) or not _valid_issue_number(target_issue):
        return _stop("verification_failed")
    if "comments" not in snapshot or not isinstance(snapshot.get("comments"), list):
        return _stop("verification_failed")
    if "assignment_events" not in snapshot or not isinstance(snapshot.get("assignment_events"), list):
        return _stop("verification_failed")
    if "prior_uses" not in snapshot or not isinstance(snapshot.get("prior_uses"), list):
        return _stop("verification_failed")

    authentic = []
    forged = False
    malformed = False
    saw_record = False
    for comment in snapshot["comments"]:
        if not isinstance(comment, dict):
            return _stop("verification_failed")
        body = comment.get("body")
        if not isinstance(body, str):
            return _stop("verification_failed")
        if RECORD_BEGIN not in body:
            continue
        saw_record = True
        platform_ok = _platform_ok(comment)
        blocks = _extract_blocks(body)
        if not blocks:
            if platform_ok:
                malformed = True
            else:
                forged = True
            continue
        for block in blocks:
            if block is None or not platform_ok:
                if platform_ok:
                    malformed = True
                else:
                    forged = True
                continue
            authentic.append((comment["created_at"], block))

    if not saw_record:
        return _stop("missing_record")
    if not authentic:
        if forged:
            return _stop("forged_record")
        if malformed:
            return _stop("verification_failed")
        return _stop("forged_record")
    if len(authentic) > 1:
        return _stop("verification_failed")

    comment_created_at, block = authentic[0]
    if block["repository"] != ALLOWED_REPOSITORY or block["repository"] != target["repository"]:
        return _stop("cross_repo")
    if block["issue"] != target_issue:
        return _stop("cross_issue")
    if block["scope"] != intended_scope:
        return _stop("scope_mismatch")

    for use in snapshot["prior_uses"]:
        if not isinstance(use, dict) or not isinstance(use.get("authorization_id"), str):
            return _stop("verification_failed")
        if use["authorization_id"] == block["authorization_id"]:
            return _stop("already_used")

    assignment = _assignment_state(
        snapshot["assignment_events"],
        target_issue,
        comment_created_at,
    )
    if assignment != "present":
        return _stop("verification_failed")

    return _allow(block["authorization_id"])


def _stop(reason: str) -> dict:
    if reason not in REASON_CODES:
        raise ValueError(reason)
    return {
        "action": "stop_and_request_human_confirmation",
        "reason": reason,
        "second_grok_authorization_required": False,
        "human_confirmation_required": True,
        "satisfies": {key: False for key in SATISFIES},
        "authorization_id": None,
        "used_marker": None,
    }


def _allow(authorization_id: str) -> dict:
    return {
        "action": "allow_restricted_development",
        "reason": None,
        "second_grok_authorization_required": False,
        "human_confirmation_required": False,
        "satisfies": {key: True for key in SATISFIES},
        "authorization_id": authorization_id,
        "used_marker": f"AUTH-003-USED authorization_id: {authorization_id}",
    }


def _valid_issue_number(value: object) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 1


def _valid_intended_scope(value: object) -> bool:
    return (
        isinstance(value, str)
        and value != ""
        and "\n" not in value
        and value == value.strip()
        and value not in FORBIDDEN_SCOPES
    )


def _platform_ok(comment: dict) -> bool:
    created_at = comment.get("created_at")
    return (
        comment.get("user_login") == OWNER_LOGIN
        and comment.get("author_association") == "OWNER"
        and comment.get("performed_via_github_app_slug") == CONNECTOR_APP_SLUG
        and isinstance(created_at, str)
        and created_at != ""
        and created_at == comment.get("updated_at")
    )


def _extract_blocks(body: str) -> list[dict | None]:
    lines = body.split("\n")
    found: list[dict | None] = []
    index = 0
    while index < len(lines):
        if lines[index] != RECORD_BEGIN:
            index += 1
            continue
        fields: dict[str, str] = {}
        valid = True
        cursor = index + 1
        while cursor < len(lines) and lines[cursor] != RECORD_END:
            line = lines[cursor]
            key, separator, value = line.partition(": ")
            if separator != ": " or key not in REQUIRED_KEYS or key in fields or value == "":
                valid = False
            else:
                fields[key] = value
            cursor += 1
        if cursor >= len(lines) or set(fields) != set(REQUIRED_KEYS):
            valid = False
        found.append(_validate_fields(fields) if valid else None)
        index = cursor + 1 if cursor < len(lines) else cursor
    return found


def _validate_fields(fields: dict[str, str]) -> dict | None:
    if fields.get("schema") != "auth-003/v1":
        return None
    authorization_id = fields.get("authorization_id", "")
    if AUTHORIZATION_ID_RE.fullmatch(authorization_id) is None:
        return None
    issue_text = fields.get("issue", "")
    if ISSUE_NUMBER_RE.fullmatch(issue_text) is None:
        return None
    scope = fields.get("scope", "")
    if not _valid_intended_scope(scope):
        return None
    if fields.get("trigger") != "single" or fields.get("single_use") != "true":
        return None
    if fields.get("source") != "chatgpt-session" or fields.get("authorizer") != "repository-owner":
        return None
    repository = fields.get("repository", "")
    if repository.strip() != repository or repository == "" or "\n" in repository:
        return None
    return {
        "schema": "auth-003/v1",
        "authorization_id": authorization_id,
        "repository": repository,
        "issue": int(issue_text),
        "scope": scope,
        "trigger": "single",
        "source": "chatgpt-session",
        "authorizer": "repository-owner",
        "single_use": True,
    }


def _assignment_state(events: list, target_issue: int, comment_created_at: object) -> str:
    found = False
    for event in events:
        if not isinstance(event, dict):
            return "bad"
        if _assignment_trigger_ok(event, target_issue, comment_created_at):
            found = True
    return "present" if found else "absent"


def _assignment_trigger_ok(event: dict, target_issue: int, comment_created_at: object) -> bool:
    return (
        _same_issue(event.get("issue"), target_issue)
        and event.get("event") == "assigned"
        and event.get("assigner_login") == OWNER_LOGIN
        and event.get("assignee_login") == OWNER_LOGIN
        and _timestamp_after(event.get("created_at"), comment_created_at)
    )


def _same_issue(value: object, target_issue: int) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value == target_issue


def _timestamp_after(later: object, earlier: object) -> bool:
    if not isinstance(later, str) or not isinstance(earlier, str):
        return False
    if TIMESTAMP_RE.fullmatch(later) is None or TIMESTAMP_RE.fullmatch(earlier) is None:
        return False
    return later > earlier
