"""
Database models for the AIBlocker API.
Mirrors the original SQLite schema from the TypeScript implementation.
"""

import time
from django.db import models
from django.core.exceptions import ValidationError

from .utils.hashing import generate_prefixed_id


class ContentType(models.TextChoices):
    """Valid content types for AI reports."""
    THUMBNAIL = 'thumbnail', 'AI-generated thumbnail'
    NARRATION = 'narration', 'AI voice narration'
    SCRIPT = 'script', 'AI-written script'
    VIDEO = 'video', 'AI-generated video content'
    BACKGROUND_MUSIC = 'background_music', 'AI-generated background music'
    VOICE_CLONE = 'voice_clone', 'Voice cloning detected'
    DEEPFAKE = 'deepfake', 'Deepfake detected'
    EFFECTS = 'effects', 'AI-generated visual effects'


class AILikelihood(models.TextChoices):
    """AI likelihood levels."""
    LOW = 'low', 'Low'
    MEDIUM = 'medium', 'Medium'
    HIGH = 'high', 'High'
    VERY_HIGH = 'very_high', 'Very High'


class OptimisticLockError(Exception):
    """Raised when an optimistic lock conflict occurs."""
    pass


class OptimisticLockMixin:
    """
    Mixin for models that use optimistic locking.
    Provides save_with_lock method that handles version conflicts.
    """

    def save_with_lock(self, max_retries: int = 3, **kwargs):
        """
        Save with optimistic locking.

        Args:
            max_retries: Maximum number of retry attempts
            **kwargs: Additional arguments passed to save()

        Raises:
            OptimisticLockError: If all retries fail
        """
        import time as time_module

        for attempt in range(max_retries):
            current_version = self.version
            self.version = current_version + 1

            # Try to update only if version matches
            if self.pk:
                updated = type(self).objects.filter(
                    pk=self.pk,
                    version=current_version
                ).update(**self._get_update_fields())

                if updated == 0:
                    # Version conflict - reload and retry
                    if attempt < max_retries - 1:
                        time_module.sleep((2 ** attempt) * 0.1)  # Exponential backoff
                        self.refresh_from_db()
                        continue
                    raise OptimisticLockError(
                        f"Failed to update {type(self).__name__} after {max_retries} attempts"
                    )
                return
            else:
                # New object, just save
                super().save(**kwargs)
                return

        raise OptimisticLockError(
            f"Failed to update {type(self).__name__} after {max_retries} attempts"
        )

    def _get_update_fields(self):
        """Get fields to update. Override in subclasses."""
        raise NotImplementedError


class VideoAIStatus(models.Model, OptimisticLockMixin):
    """
    Aggregated AI likelihood status per video.
    """
    video_ai_status_id = models.CharField(
        max_length=255,
        primary_key=True,
        editable=False
    )
    video_id = models.CharField(max_length=255, unique=True, db_index=True)
    video_id_hash = models.CharField(max_length=255, db_index=True)
    total_report_count = models.IntegerField(default=0)
    ai_likelihood = models.CharField(
        max_length=20,
        choices=AILikelihood.choices,
        default=AILikelihood.LOW,
        db_index=True
    )
    content_type_summary = models.JSONField(default=dict)
    last_updated = models.BigIntegerField()  # Epoch milliseconds
    version = models.PositiveIntegerField(default=1)

    class Meta:
        db_table = 'video_ai_status'
        verbose_name = 'Video AI Status'
        verbose_name_plural = 'Video AI Statuses'

    def save(self, *args, **kwargs):
        if not self.video_ai_status_id:
            self.video_ai_status_id = generate_prefixed_id('vid')
        if not self.last_updated:
            self.last_updated = int(time.time() * 1000)
        super().save(*args, **kwargs)

    def _get_update_fields(self):
        return {
            'total_report_count': self.total_report_count,
            'ai_likelihood': self.ai_likelihood,
            'content_type_summary': self.content_type_summary,
            'last_updated': self.last_updated,
            'version': self.version,
        }

    def __str__(self):
        return f"{self.video_id} - {self.ai_likelihood}"


class AIReport(models.Model):
    """
    Individual AI content reports submitted by users.
    """
    ai_report_id = models.CharField(
        max_length=255,
        primary_key=True,
        editable=False
    )
    video_id = models.CharField(max_length=255, db_index=True)
    video_id_hash = models.CharField(max_length=255, db_index=True)
    user_id = models.CharField(max_length=255, db_index=True)  # Hashed
    content_type = models.CharField(
        max_length=50,
        choices=ContentType.choices,
        db_index=True
    )
    confidence_level = models.IntegerField(default=50)  # 0-100
    notes = models.CharField(max_length=255, blank=True, null=True)
    time_submitted = models.BigIntegerField()  # Epoch milliseconds
    locked = models.BooleanField(default=False)
    hidden = models.BooleanField(default=False)
    shadow_hidden = models.BooleanField(default=False)

    class Meta:
        db_table = 'ai_report'
        verbose_name = 'AI Report'
        verbose_name_plural = 'AI Reports'

    def clean(self):
        if self.confidence_level < 0 or self.confidence_level > 100:
            raise ValidationError('Confidence level must be between 0 and 100')

    def save(self, *args, **kwargs):
        if not self.ai_report_id:
            self.ai_report_id = generate_prefixed_id('air')
        if not self.time_submitted:
            self.time_submitted = int(time.time() * 1000)
        self.full_clean()
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.ai_report_id} - {self.content_type}"


class AIReportVote(models.Model, OptimisticLockMixin):
    """
    Aggregated vote counts per report.
    """
    ai_report = models.OneToOneField(
        AIReport,
        on_delete=models.CASCADE,
        primary_key=True,
        related_name='vote_aggregate'
    )
    upvote_count = models.IntegerField(default=0)
    downvote_count = models.IntegerField(default=0)
    locked = models.BooleanField(default=False)
    removed = models.BooleanField(default=False)
    version = models.PositiveIntegerField(default=1)

    class Meta:
        db_table = 'ai_report_vote'
        verbose_name = 'AI Report Vote Aggregate'
        verbose_name_plural = 'AI Report Vote Aggregates'

    def _get_update_fields(self):
        return {
            'upvote_count': self.upvote_count,
            'downvote_count': self.downvote_count,
            'locked': self.locked,
            'removed': self.removed,
            'version': self.version,
        }

    def __str__(self):
        return f"{self.ai_report_id} - +{self.upvote_count}/-{self.downvote_count}"


class Vote(models.Model):
    """
    Individual votes on reports (private tracking).
    """
    UPVOTE = 1
    DOWNVOTE = 0
    VOTE_CHOICES = [
        (UPVOTE, 'Upvote'),
        (DOWNVOTE, 'Downvote'),
    ]

    vote_id = models.CharField(
        max_length=255,
        primary_key=True,
        editable=False
    )
    ai_report = models.ForeignKey(
        AIReport,
        on_delete=models.CASCADE,
        related_name='votes'
    )
    user_id = models.CharField(max_length=255, db_index=True)  # Hashed
    hashed_ip = models.CharField(max_length=255)
    type = models.IntegerField(choices=VOTE_CHOICES)
    time_submitted = models.BigIntegerField()  # Epoch milliseconds

    class Meta:
        db_table = 'vote'
        verbose_name = 'Vote'
        verbose_name_plural = 'Votes'
        constraints = [
            models.UniqueConstraint(
                fields=['ai_report', 'user_id'],
                name='unique_vote_per_user_per_report'
            )
        ]

    def save(self, *args, **kwargs):
        if not self.vote_id:
            self.vote_id = generate_prefixed_id('vot')
        if not self.time_submitted:
            self.time_submitted = int(time.time() * 1000)
        super().save(*args, **kwargs)

    def __str__(self):
        vote_type = 'Upvote' if self.type == self.UPVOTE else 'Downvote'
        return f"{vote_type} on {self.ai_report_id}"


class UserStat(models.Model, OptimisticLockMixin):
    """
    User reputation and statistics.
    """
    user_stat_id = models.CharField(
        max_length=255,
        primary_key=True,
        editable=False
    )
    user_id = models.CharField(max_length=255, unique=True, db_index=True)  # Hashed
    user_name = models.CharField(max_length=255, blank=True, null=True)
    total_report_count = models.IntegerField(default=0)
    total_vote_received_count = models.IntegerField(default=0)
    reputation = models.FloatField(default=0.0)
    version = models.PositiveIntegerField(default=1)

    class Meta:
        db_table = 'user_stat'
        verbose_name = 'User Stat'
        verbose_name_plural = 'User Stats'

    def save(self, *args, **kwargs):
        if not self.user_stat_id:
            self.user_stat_id = generate_prefixed_id('usr')
        super().save(*args, **kwargs)

    def _get_update_fields(self):
        return {
            'user_name': self.user_name,
            'total_report_count': self.total_report_count,
            'total_vote_received_count': self.total_vote_received_count,
            'reputation': self.reputation,
            'version': self.version,
        }

    def __str__(self):
        return f"{self.user_id[:8]}... - Rep: {self.reputation}"


class VIPUser(models.Model):
    """
    Trusted contributors with elevated weight in calculations.
    """
    user_id = models.CharField(max_length=255, primary_key=True)  # Hashed

    class Meta:
        db_table = 'vip_user'
        verbose_name = 'VIP User'
        verbose_name_plural = 'VIP Users'

    def __str__(self):
        return f"VIP: {self.user_id[:8]}..."


class BannedUser(models.Model):
    """
    Blocked users who cannot submit reports or vote.
    """
    user_id = models.CharField(max_length=255, primary_key=True)  # Hashed
    reason = models.CharField(max_length=255, blank=True, null=True)

    class Meta:
        db_table = 'banned_user'
        verbose_name = 'Banned User'
        verbose_name_plural = 'Banned Users'

    def __str__(self):
        return f"Banned: {self.user_id[:8]}..."
