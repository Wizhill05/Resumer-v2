"""DB-free submission and finalization state machine for client-authored drafts."""

from __future__ import annotations

import copy
import json
from dataclasses import dataclass, field
from typing import Any, Literal

from resumer_core import draft as client_draft
from resumer_core.config import get_config
from resumer_core.draft import FinalizedResume

MAX_UNVERIFIED_ATTEMPTS = 3


class DraftSessionError(Exception):
    """Domain error raised by DraftSession state transitions."""

    def __init__(self, code: str, message: str, *, details: Any = None) -> None:
        self.code = code
        self.message = message
        self.details = details
        super().__init__(message)


class DraftNotActiveError(DraftSessionError):
    """Raised when mutating or finalizing a non-drafting session."""


class DraftRevisionConflictError(DraftSessionError):
    """Raised when expected_draft_revision does not match the current draft revision."""


class FinalizeBlockedError(DraftSessionError):
    """Raised when finalization cannot proceed (blocking issues, no draft, or render failure)."""


def _max_invalid_submissions() -> int:
    try:
        return max(0, int(getattr(get_config(), "max_invalid_submissions", 10)))
    except (TypeError, ValueError):
        return 10


@dataclass
class DraftSession:
    """Stateful, JSON-serializable controller for the brief -> evaluate -> revise -> finalize loop."""

    snapshot: dict[str, Any]
    client_model: str | None = None
    status: Literal["drafting", "completed", "failed"] = "drafting"
    client_draft: dict[str, Any] | None = None
    draft_revision: int = 0
    submissions: int = 0
    invalid_submissions: int = 0
    attempts: dict[str, Any] = field(default_factory=dict)
    latest: dict[str, Any] | None = None
    best: dict[str, Any] | None = None
    last_report: dict[str, Any] | None = None
    unverified_attempts: int = 0
    unverified_revisions: list[int] = field(default_factory=list)
    finalized_reason: str | None = None
    finalized_draft_revision: int | None = None
    finalized_warnings: list[str] = field(default_factory=list)

    @classmethod
    def create(
        cls,
        snapshot: dict[str, Any],
        *,
        client_model: str | None = None,
    ) -> DraftSession:
        return cls(snapshot=copy.deepcopy(snapshot), client_model=client_model)

    @classmethod
    def from_json(cls, state: dict[str, Any] | str) -> DraftSession:
        raw = json.loads(state) if isinstance(state, str) else state
        if not isinstance(raw, dict):
            raise ValueError("DraftSession state must be a JSON object.")
        if "snapshot" not in raw or not isinstance(raw["snapshot"], dict):
            raise ValueError("DraftSession state missing 'snapshot'.")
        return cls(
            snapshot=copy.deepcopy(raw["snapshot"]),
            client_model=raw.get("client_model"),
            status=raw.get("status", "drafting"),
            client_draft=copy.deepcopy(raw.get("client_draft")),
            draft_revision=int(raw.get("draft_revision", 0)),
            submissions=int(raw.get("submissions", 0)),
            invalid_submissions=int(raw.get("invalid_submissions", 0)),
            attempts=copy.deepcopy(raw.get("attempts") or {}),
            latest=copy.deepcopy(raw.get("latest")),
            best=copy.deepcopy(raw.get("best")),
            last_report=copy.deepcopy(raw.get("last_report")),
            unverified_attempts=int(raw.get("unverified_attempts", 0)),
            unverified_revisions=[int(r) for r in (raw.get("unverified_revisions") or [])],
            finalized_reason=raw.get("finalized_reason"),
            finalized_draft_revision=raw.get("finalized_draft_revision"),
            finalized_warnings=list(raw.get("finalized_warnings") or []),
        )

    def to_json(self) -> dict[str, Any]:
        return {
            "snapshot": copy.deepcopy(self.snapshot),
            "client_model": self.client_model,
            "status": self.status,
            "client_draft": copy.deepcopy(self.client_draft),
            "draft_revision": self.draft_revision,
            "submissions": self.submissions,
            "invalid_submissions": self.invalid_submissions,
            "attempts": copy.deepcopy(self.attempts),
            "latest": copy.deepcopy(self.latest),
            "best": copy.deepcopy(self.best),
            "last_report": copy.deepcopy(self.last_report),
            "unverified_attempts": self.unverified_attempts,
            "unverified_revisions": list(self.unverified_revisions),
            "finalized_reason": self.finalized_reason,
            "finalized_draft_revision": self.finalized_draft_revision,
            "finalized_warnings": list(self.finalized_warnings),
        }

    @property
    def submissions_left(self) -> int:
        return max(0, client_draft.max_submissions() - self.submissions)

    def state_summary(self) -> dict[str, Any]:
        return {
            "draft_revision": self.draft_revision,
            "best_draft_revision": self.best["draft_revision"] if self.best else None,
            "submissions_used": self.submissions,
            "submissions_left": self.submissions_left,
        }

    def _verification_given_up(self, revision: int) -> bool:
        return (
            self.unverified_attempts >= MAX_UNVERIFIED_ATTEMPTS
            and revision in self.unverified_revisions
        )

    def submit(
        self,
        resume_json: dict[str, Any] | None = None,
        revisions: list[dict[str, Any]] | None = None,
        *,
        expected_draft_revision: int | None = None,
    ) -> dict[str, Any]:
        """Validate, normalize, and evaluate a full draft or revision patch list."""
        if self.status != "drafting":
            msg = (
                "This resume is already completed."
                if self.status == "completed"
                else "This draft session is no longer active."
            )
            raise DraftNotActiveError("draft_not_active", msg, details=self.state_summary())

        if expected_draft_revision is not None and expected_draft_revision != self.draft_revision:
            raise DraftRevisionConflictError(
                "draft_revision_conflict",
                "Expected draft revision does not match current revision.",
                details=self.state_summary(),
            )

        cap = client_draft.max_submissions()
        previous_used = self.submissions
        if previous_used >= cap:
            raise DraftSessionError(
                "submissions_exhausted",
                "No submissions are left. Call finalize_resume to save the best available measured draft.",
                details=self.state_summary(),
            )

        used = previous_used + 1
        errors: list[dict[str, Any]] = []
        normalized: dict[str, Any] | None = None

        if resume_json is not None and revisions is not None:
            errors = [
                {
                    "path": "",
                    "code": "exclusive_arguments",
                    "message": "Send one of resume_json or revisions.",
                }
            ]
        elif revisions is not None:
            if self.client_draft is None:
                errors = [
                    {
                        "path": "revisions",
                        "code": "no_draft",
                        "message": "Submit a full draft first.",
                    }
                ]
            else:
                patched, errors = client_draft.apply_revisions(self.client_draft, revisions)
                if not errors:
                    normalized, errors = client_draft.normalize_draft(self.snapshot, patched)
        elif resume_json is not None:
            normalized, errors = client_draft.normalize_draft(self.snapshot, resume_json)
        else:
            errors = [
                {
                    "path": "resume_json",
                    "code": "no_draft",
                    "message": "Submit a full draft first.",
                }
            ]

        if errors and used > previous_used:
            if self.invalid_submissions < _max_invalid_submissions():
                self.invalid_submissions += 1
                used = previous_used
        self.submissions = used
        exhausted = self.submissions >= cap

        if errors:
            evaluation = client_draft.DraftEvaluation(
                status="invalid_draft",
                errors=errors,
                issues=[],
                more_issues=0,
                layout={},
                client_draft=None,
                tailored_resume=None,
                score=[],
                attempts=self.attempts,
            )
            if exhausted:
                if self.client_draft is not None or self.best is not None:
                    next_step = (
                        "No submissions are left. Call finalize_resume to save the best available measured draft."
                    )
                else:
                    next_step = "No submissions are left. No valid draft was submitted."
            else:
                next_step = "Fix the listed errors and submit an updated draft."
            report = {
                "success": False,
                **client_draft.evaluation_report(evaluation),
                "next_step": next_step,
                **self.state_summary(),
            }
            self.last_report = report
            return report

        assert normalized is not None
        self.client_draft = normalized
        self.draft_revision += 1

        evaluation = client_draft.evaluate_draft(
            snapshot=self.snapshot,
            client_draft=normalized,
            submissions=self.submissions,
            attempts=self.attempts,
        )
        self.attempts = evaluation.attempts

        if evaluation.tailored_resume is not None:
            candidate = client_draft.finalize_candidate(evaluation, normalized, self.draft_revision)
            self.latest = candidate
            if self.best is None or candidate["score"] >= self.best["score"]:
                self.best = candidate

        if evaluation.status == "ready":
            next_step = "Draft is ready. Call finalize_resume to compile the final PDF."
        elif exhausted:
            next_step = (
                "No submissions are left. Call finalize_resume to save the best available measured draft."
            )
        else:
            next_step = "Address the listed issues and submit revisions using apply_revisions."
            if self.best is not None and self.best["draft_revision"] != self.draft_revision:
                next_step += (
                    f" Revision {self.best['draft_revision']} measured better and is kept as a fallback."
                )

        report = {
            "success": evaluation.status != "invalid_draft",
            **client_draft.evaluation_report(evaluation),
            "next_step": next_step,
            **self.state_summary(),
        }
        self.last_report = report
        return report

    def finalize(self, force: bool = False) -> FinalizedResume:
        """Verify layout and render final PDF + markdown according to submission/blocking rules."""
        if self.status != "drafting":
            msg = (
                "This resume is already completed."
                if self.status == "completed"
                else "This draft session is no longer active."
            )
            raise DraftNotActiveError("draft_not_active", msg, details=self.state_summary())

        cap = client_draft.max_submissions()
        exhausted = self.submissions >= cap

        if self.latest is None and self.best is None:
            if exhausted:
                self.status = "failed"
            raise FinalizeBlockedError(
                "no_valid_draft",
                "No valid draft has been submitted and evaluated yet.",
                details=self.state_summary(),
            )

        last_status = (self.last_report or {}).get("status")
        blocking_remain = last_status != "ready"
        if blocking_remain and not force and not exhausted:
            raise FinalizeBlockedError(
                "blocking_issues_remain",
                "Blocking layout issues remain. Fix them with apply_revisions, or pass force=True to finalize anyway.",
                details={
                    "issues": (self.last_report or {}).get("issues") or [],
                    "status": last_status,
                    **self.state_summary(),
                },
            )

        if not blocking_remain:
            reason = "ready"
        elif exhausted and not force:
            reason = "submission_cap"
        else:
            reason = "requested"

        latest = self.latest
        best = self.best
        unverifiable: int | None = None
        if latest is not None and self._verification_given_up(latest["draft_revision"]):
            unverifiable = latest["draft_revision"]
            latest = None
        if best is not None and self._verification_given_up(best["draft_revision"]):
            unverifiable = best["draft_revision"]
            best = None

        final_draft = client_draft.pick_final_draft(reason, latest=latest, best=best)
        if final_draft is not None:
            unverifiable = None

        if final_draft is None:
            if exhausted:
                self.status = "failed"
            raise FinalizeBlockedError(
                "draft_render_attempts_exhausted",
                (
                    f"Could not verify the final layout of draft revision {unverifiable}. "
                    "Submit revisions that change the draft."
                    if unverifiable is not None
                    else "No verifiable draft is available to finalize."
                ),
                details={
                    "unverifiable_draft_revisions": list(self.unverified_revisions),
                    **self.state_summary(),
                },
            )

        chosen_revision = final_draft["draft_revision"]
        last_chance = self.unverified_attempts + 1 >= MAX_UNVERIFIED_ATTEMPTS
        candidates = [final_draft]
        if last_chance:
            for alt in (self.latest, self.best):
                if (
                    alt is not None
                    and alt.get("tailored_resume") is not None
                    and alt["draft_revision"] != chosen_revision
                    and not self._verification_given_up(alt["draft_revision"])
                ):
                    candidates.append(alt)
                    break

        result: FinalizedResume | None = None
        failed_revisions_now: list[int] = []
        for candidate in candidates:
            try:
                result = client_draft.finalize_draft(
                    snapshot=self.snapshot,
                    tailored_resume=candidate["tailored_resume"],
                    submissions=self.submissions,
                    finalized_reason=reason,
                    client_model=self.client_model,
                    pinned_font_size=candidate.get("pinned_font_size"),
                )
            except client_draft.FinalizeUnverified:
                if candidate["draft_revision"] == chosen_revision:
                    failed_revisions_now.append(chosen_revision)
                continue
            final_draft = candidate
            break

        if result is None:
            self.unverified_attempts += 1
            revs = set(self.unverified_revisions)
            revs.update(failed_revisions_now or [chosen_revision])
            self.unverified_revisions = sorted(revs)
            if exhausted and self.unverified_attempts >= MAX_UNVERIFIED_ATTEMPTS:
                self.status = "failed"
            code = (
                "draft_render_attempts_exhausted"
                if self.unverified_attempts >= MAX_UNVERIFIED_ATTEMPTS
                else "draft_render_failed"
            )
            raise FinalizeBlockedError(
                code,
                f"Could not verify the final layout of draft revision {chosen_revision}.",
                details={
                    "unverifiable_draft_revisions": list(self.unverified_revisions),
                    "unverified_attempts": self.unverified_attempts,
                    **self.state_summary(),
                },
            )

        extra_warnings: list[str] = []
        if final_draft["draft_revision"] != self.draft_revision:
            extra_warnings.append(
                f"Saved the better measured draft at revision {final_draft['draft_revision']}."
            )

        self.status = "completed"
        self.finalized_reason = reason
        self.finalized_draft_revision = final_draft["draft_revision"]
        self.finalized_warnings = extra_warnings
        return result
