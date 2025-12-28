"""
Celery async tasks for the AIBlocker API.
"""

import logging

from celery import shared_task

from .utils.likelihood import calculate_ai_likelihood

logger = logging.getLogger(__name__)


@shared_task(
    bind=True,
    autoretry_for=(Exception,),
    retry_backoff=True,
    retry_backoff_max=300,
    retry_kwargs={'max_retries': 3}
)
def recalculate_video_likelihood(self, video_id: str) -> str:
    """
    Async task to recalculate AI likelihood for a video.

    This task is triggered after:
    - A new report is submitted
    - A vote is cast on a report

    Args:
        video_id: The video ID to recalculate

    Returns:
        The calculated AI likelihood level
    """
    logger.info(f"Recalculating AI likelihood for video: {video_id[:8]}...")

    try:
        likelihood = calculate_ai_likelihood(video_id)
        logger.info(
            f"AI likelihood calculation complete for video {video_id[:8]}...: "
            f"{likelihood}"
        )
        return likelihood
    except Exception as e:
        logger.error(
            f"Error calculating AI likelihood for video {video_id[:8]}...: {e}"
        )
        raise
