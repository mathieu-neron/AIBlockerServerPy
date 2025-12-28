"""
AI likelihood calculation algorithm.
Mirrors the business logic from the original TypeScript implementation.
"""

import logging
import time
from collections import defaultdict
from typing import Optional

from django.db import transaction
from django.db.models import F

logger = logging.getLogger(__name__)


def calculate_ai_likelihood(video_id: str, max_retries: int = 3) -> Optional[str]:
    """
    Calculate and update the AI likelihood for a video based on reports and votes.

    Algorithm:
    1. Filter valid reports (not hidden, meets upvote ratio threshold)
    2. Calculate weighted score for each valid report:
       - voteWeight = 1 + (upvote_count * 0.1)
       - vipWeight = 3 if VIP else 1
       - repWeight = 1 + (reputation / 200)
       - confidenceWeight = confidence_level / 100
       - reportScore = voteWeight * vipWeight * repWeight * confidenceWeight
    3. Aggregate scores and determine likelihood based on:
       - Number of unique reporters
       - Average weighted score

    Args:
        video_id: The video ID to calculate likelihood for
        max_retries: Maximum retry attempts for optimistic locking

    Returns:
        The calculated AI likelihood level, or None if calculation failed
    """
    # Import here to avoid circular imports
    from api.models import (
        AIReport, AIReportVote, VideoAIStatus, UserStat, VIPUser,
        AILikelihood, OptimisticLockError
    )
    from api.utils.hashing import hash_video_id

    video_id_hash, _ = hash_video_id(video_id)

    # Get all non-hidden reports for this video
    reports = AIReport.objects.filter(
        video_id=video_id,
        hidden=False
    ).select_related('vote_aggregate')

    if not reports.exists():
        # No reports, set to low likelihood
        _update_video_status(
            video_id=video_id,
            video_id_hash=video_id_hash,
            ai_likelihood=AILikelihood.LOW,
            total_report_count=0,
            content_type_summary={},
            max_retries=max_retries
        )
        return AILikelihood.LOW

    # Get VIP users set for quick lookup
    vip_user_ids = set(VIPUser.objects.values_list('user_id', flat=True))

    # Get user stats for reputation lookup
    reporter_user_ids = list(reports.values_list('user_id', flat=True))
    user_stats = {
        stat.user_id: stat
        for stat in UserStat.objects.filter(user_id__in=reporter_user_ids)
    }

    valid_reports = []
    content_type_counts = defaultdict(int)
    unique_reporters = set()

    for report in reports:
        # Get vote aggregate
        try:
            vote_agg = report.vote_aggregate
            upvotes = vote_agg.upvote_count
            downvotes = vote_agg.downvote_count
        except AIReportVote.DoesNotExist:
            upvotes = 0
            downvotes = 0

        # Check upvote ratio threshold (30% minimum)
        total_votes = upvotes + downvotes
        if total_votes > 0:
            upvote_ratio = upvotes / total_votes
            if upvote_ratio < 0.3:
                # Report doesn't meet threshold, skip
                continue

        # Calculate weighted score
        vote_weight = 1 + (upvotes * 0.1)
        is_vip = report.user_id in vip_user_ids
        vip_weight = 3 if is_vip else 1

        user_stat = user_stats.get(report.user_id)
        reputation = user_stat.reputation if user_stat else 0
        rep_weight = 1 + (reputation / 200)

        confidence_weight = report.confidence_level / 100

        report_score = vote_weight * vip_weight * rep_weight * confidence_weight

        valid_reports.append({
            'report': report,
            'score': report_score,
            'user_id': report.user_id
        })

        content_type_counts[report.content_type] += 1
        unique_reporters.add(report.user_id)

    # Calculate aggregate values
    num_reporters = len(unique_reporters)
    total_reports = len(valid_reports)

    if total_reports == 0:
        # No valid reports after filtering
        _update_video_status(
            video_id=video_id,
            video_id_hash=video_id_hash,
            ai_likelihood=AILikelihood.LOW,
            total_report_count=reports.count(),
            content_type_summary=dict(content_type_counts),
            max_retries=max_retries
        )
        return AILikelihood.LOW

    total_score = sum(r['score'] for r in valid_reports)
    avg_score = total_score / total_reports

    # Determine likelihood based on unique reporters and average score
    if num_reporters >= 10 or avg_score > 8:
        likelihood = AILikelihood.VERY_HIGH
    elif num_reporters >= 6 or avg_score > 5:
        likelihood = AILikelihood.HIGH
    elif num_reporters >= 3 or avg_score > 3:
        likelihood = AILikelihood.MEDIUM
    else:
        likelihood = AILikelihood.LOW

    # Update video status
    _update_video_status(
        video_id=video_id,
        video_id_hash=video_id_hash,
        ai_likelihood=likelihood,
        total_report_count=reports.count(),
        content_type_summary=dict(content_type_counts),
        max_retries=max_retries
    )

    logger.info(
        f"Calculated AI likelihood for video {video_id[:8]}...: "
        f"{likelihood} (reporters={num_reporters}, avg_score={avg_score:.2f})"
    )

    return likelihood


def _update_video_status(
    video_id: str,
    video_id_hash: str,
    ai_likelihood: str,
    total_report_count: int,
    content_type_summary: dict,
    max_retries: int = 3
) -> None:
    """
    Update or create VideoAIStatus with optimistic locking.

    Args:
        video_id: The video ID
        video_id_hash: SHA256 hash of video ID
        ai_likelihood: Calculated likelihood level
        total_report_count: Total number of reports
        content_type_summary: Dict of content type counts
        max_retries: Maximum retry attempts
    """
    from api.models import VideoAIStatus, OptimisticLockError

    current_time = int(time.time() * 1000)

    for attempt in range(max_retries):
        try:
            with transaction.atomic():
                # Try to get existing status
                try:
                    status = VideoAIStatus.objects.select_for_update().get(
                        video_id=video_id
                    )
                    current_version = status.version

                    # Update with optimistic lock check
                    updated = VideoAIStatus.objects.filter(
                        video_id=video_id,
                        version=current_version
                    ).update(
                        ai_likelihood=ai_likelihood,
                        total_report_count=total_report_count,
                        content_type_summary=content_type_summary,
                        last_updated=current_time,
                        version=F('version') + 1
                    )

                    if updated == 0:
                        raise OptimisticLockError("Version conflict")

                except VideoAIStatus.DoesNotExist:
                    # Create new status
                    VideoAIStatus.objects.create(
                        video_id=video_id,
                        video_id_hash=video_id_hash,
                        ai_likelihood=ai_likelihood,
                        total_report_count=total_report_count,
                        content_type_summary=content_type_summary,
                        last_updated=current_time
                    )

                return  # Success

        except OptimisticLockError:
            if attempt < max_retries - 1:
                # Exponential backoff
                time.sleep((2 ** attempt) * 0.1)
                continue
            logger.error(
                f"Failed to update video status for {video_id} "
                f"after {max_retries} attempts"
            )
            raise
