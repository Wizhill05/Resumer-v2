"""Tests for shared ProfileDocument/profile_revision and DraftSession state machine."""

from __future__ import annotations

import uuid

import pytest

from resumer_core import config as core_config
from resumer_core import draft as client_draft
from resumer_core.schemas.profile import (
    EMPTY_PROFILE_REVISION,
    ProfileContact,
    ProfileDocument,
    SyncExperience,
    profile_revision,
)
from resumer_core.session import (
    DraftNotActiveError,
    DraftRevisionConflictError,
    DraftSession,
    DraftSessionError,
    FinalizeBlockedError,
)
from tests.client_draft_fixtures import brief_inputs, full_draft


@pytest.fixture(autouse=True)
def _restore_core_config():
    yield
    core_config.reset_config()


def test_profile_document_revision_canonical() -> None:
    empty = ProfileDocument()
    assert profile_revision(empty) == EMPTY_PROFILE_REVISION
    assert profile_revision(empty.model_dump(mode="json")) == EMPTY_PROFILE_REVISION

    exp_id = str(uuid.uuid4())
    doc = ProfileDocument(
        contact=ProfileContact(full_name="Ada Lovelace", email="ada@example.com"),
        skills=["Python", "Math"],
        experiences=[
            SyncExperience(
                id=exp_id,
                role="Mathematician",
                organization="Analytical Engine",
                bullet_points=["Wrote first algorithm."],
                sort_order=0,
            )
        ],
    )
    assert profile_revision(doc) == profile_revision(doc.model_dump(mode="json"))
    assert len(profile_revision(doc)) == 64


def test_draft_session_roundtrip_and_finalize_rules() -> None:
    built = client_draft.build_client_brief(**brief_inputs("rich", "personal-classic"))
    snapshot = built["snapshot"]
    session = DraftSession.create(snapshot, client_model="anthropic:claude-sonnet-5-5")

    # Invalid draft does not consume submission up to cap
    core_config.configure(max_invalid_submissions=2)
    bad = session.submit(resume_json={"summary": "only summary"})
    assert bad["status"] == "invalid_draft"
    assert bad["submissions_used"] == 0
    assert bad["submissions_left"] == 6

    # Re-serialize and restore
    restored = DraftSession.from_json(session.to_json())
    assert restored.submissions == 0
    assert restored.invalid_submissions == 1

    # Revisions before any full draft fail validation
    no_draft = restored.submit(revisions=[{"path": "summary", "text": "x"}])
    assert no_draft["status"] == "invalid_draft"
    assert restored.submissions == 0

    # Valid draft with intentional short orphan bullet -> needs_revision
    draft = full_draft(snapshot)
    draft["experiences"][0]["bullet_points"][0] = "Built fast Python APIs for our team."
    report1 = restored.submit(resume_json=draft)
    assert report1["draft_revision"] == 1
    assert report1["submissions_used"] == 1
    assert report1["submissions_left"] == 5

    # If blocking issues remain and not force/exhausted, finalize refuses
    if report1["status"] == "needs_revision":
        with pytest.raises(FinalizeBlockedError) as exc_info:
            restored.finalize(force=False)
        assert exc_info.value.code == "blocking_issues_remain"

    # Expected draft revision conflict
    with pytest.raises(DraftRevisionConflictError):
        restored.submit(revisions=[{"path": "summary", "text": "Updated"}], expected_draft_revision=99)

    # Apply valid revision restoring a full draft bullet
    good_draft = full_draft(snapshot)
    report2 = restored.submit(
        revisions=[
            {
                "path": "experiences[0].bullet_points[0]",
                "text": good_draft["experiences"][0]["bullet_points"][0],
            }
        ],
        expected_draft_revision=1,
    )
    assert report2["draft_revision"] == 2
    assert report2["submissions_used"] == 2

    # Force finalize succeeds even if any blocking issue remained
    final = restored.finalize(force=True)
    assert final.pdf_bytes.startswith(b"%PDF")
    assert final.page_count == 1
    assert restored.status == "completed"

    # Further mutations or finalize raise DraftNotActiveError
    with pytest.raises(DraftNotActiveError):
        restored.submit(revisions=[{"path": "summary", "text": "x"}])
    with pytest.raises(DraftNotActiveError):
        restored.finalize()


def test_draft_session_submission_cap_auto_allows_finalize() -> None:
    core_config.configure(max_submissions=2)
    built = client_draft.build_client_brief(**brief_inputs("rich", "personal-classic"))
    snapshot = built["snapshot"]
    session = DraftSession.create(snapshot)

    draft = full_draft(snapshot)
    draft["experiences"][0]["bullet_points"][0] = "Short orphan line."
    r1 = session.submit(resume_json=draft)
    assert r1["submissions_left"] == 1

    r2 = session.submit(revisions=[{"path": "experiences[0].bullet_points[0]", "text": "Another short line."}])
    assert r2["submissions_left"] == 0

    with pytest.raises(DraftSessionError) as exc:
        session.submit(revisions=[{"path": "summary", "text": "Too late"}])
    assert exc.value.code == "submissions_exhausted"

    # Exhausted cap permits finalize(force=False) using best-scoring candidate
    final = session.finalize(force=False)
    assert final.pdf_bytes.startswith(b"%PDF")
    assert session.finalized_reason in ("ready", "submission_cap")
