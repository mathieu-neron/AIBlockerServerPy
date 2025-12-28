"""
Django REST Framework serializers for the AIBlocker API.
"""

from rest_framework import serializers

from .models import ContentType


class ReportCreateSerializer(serializers.Serializer):
    """Serializer for creating a new AI report."""
    videoID = serializers.CharField(required=True)
    userID = serializers.CharField(required=True, min_length=30)
    contentType = serializers.ChoiceField(choices=ContentType.choices, required=True)
    confidenceLevel = serializers.IntegerField(
        required=False,
        default=50,
        min_value=0,
        max_value=100
    )
    notes = serializers.CharField(
        required=False,
        allow_blank=True,
        allow_null=True,
        max_length=255
    )

    def validate_userID(self, value):
        if len(value) < 30:
            raise serializers.ValidationError('userID must be at least 30 characters')
        return value

    def validate_contentType(self, value):
        valid_types = [choice[0] for choice in ContentType.choices]
        if value not in valid_types:
            raise serializers.ValidationError({
                'error': 'Invalid contentType',
                'validTypes': valid_types
            })
        return value


class ReportResponseSerializer(serializers.Serializer):
    """Serializer for report creation response."""
    reportId = serializers.CharField()
    videoID = serializers.CharField()
    contentType = serializers.CharField()
    confidenceLevel = serializers.IntegerField()
    timeSubmitted = serializers.IntegerField()


class VoteCreateSerializer(serializers.Serializer):
    """Serializer for creating/updating a vote."""
    userID = serializers.CharField(required=True, min_length=30)
    type = serializers.IntegerField(required=True)

    def validate_userID(self, value):
        if len(value) < 30:
            raise serializers.ValidationError('userID must be at least 30 characters')
        return value

    def validate_type(self, value):
        if value not in (0, 1):
            raise serializers.ValidationError('type must be 0 (downvote) or 1 (upvote)')
        return value


class VoteResponseSerializer(serializers.Serializer):
    """Serializer for vote response."""
    success = serializers.BooleanField()
    upvoteCount = serializers.IntegerField()
    downvoteCount = serializers.IntegerField()


class VideoStatusSerializer(serializers.Serializer):
    """Serializer for video AI status."""
    videoId = serializers.CharField()
    aiLikelihood = serializers.CharField()
    totalReports = serializers.IntegerField()
    contentTypeSummary = serializers.DictField()
    lastUpdated = serializers.IntegerField()


class ReportDetailSerializer(serializers.Serializer):
    """Serializer for detailed report information."""
    reportId = serializers.CharField()
    contentType = serializers.CharField()
    confidenceLevel = serializers.IntegerField()
    notes = serializers.CharField(allow_null=True)
    timeSubmitted = serializers.IntegerField()
    upvoteCount = serializers.IntegerField()
    downvoteCount = serializers.IntegerField()
    isVipUser = serializers.BooleanField()
    locked = serializers.BooleanField()


class VideoReportsSerializer(serializers.Serializer):
    """Serializer for video reports response."""
    videoId = serializers.CharField()
    reports = ReportDetailSerializer(many=True)


class ContentTypeSummarySerializer(serializers.Serializer):
    """Serializer for content type summary."""
    type = serializers.CharField()
    reportCount = serializers.IntegerField()
    avgConfidence = serializers.IntegerField()
    upvoteCount = serializers.IntegerField()
    downvoteCount = serializers.IntegerField()


class VideoReportsSummarySerializer(serializers.Serializer):
    """Serializer for video reports summary."""
    videoId = serializers.CharField()
    aiLikelihood = serializers.CharField()
    totalReports = serializers.IntegerField()
    contentTypes = ContentTypeSummarySerializer(many=True)


class BatchQuerySerializer(serializers.Serializer):
    """Serializer for batch video query."""
    videoHashPrefixes = serializers.ListField(
        child=serializers.CharField(min_length=4),
        allow_empty=False,
        max_length=100
    )

    def validate_videoHashPrefixes(self, value):
        if not value:
            raise serializers.ValidationError('videoHashPrefixes cannot be empty')
        if len(value) > 100:
            raise serializers.ValidationError('videoHashPrefixes cannot exceed 100 items')
        for prefix in value:
            if len(prefix) < 4:
                raise serializers.ValidationError(
                    'Each hash prefix must be at least 4 characters'
                )
        return value


class BatchVideoResultSerializer(serializers.Serializer):
    """Serializer for a single video in batch response."""
    videoHashPrefix = serializers.CharField()
    videoId = serializers.CharField()
    videoIdHash = serializers.CharField()
    aiLikelihood = serializers.CharField()
    totalReports = serializers.IntegerField()


class BatchResponseSerializer(serializers.Serializer):
    """Serializer for batch query response."""
    videos = BatchVideoResultSerializer(many=True)


class HealthCheckSerializer(serializers.Serializer):
    """Serializer for health check response."""
    status = serializers.CharField()
    timestamp = serializers.IntegerField()


class ErrorSerializer(serializers.Serializer):
    """Serializer for error responses."""
    error = serializers.CharField()
