"""
API views for the AIBlocker API.
Maintains exact API contract compatibility with the original TypeScript implementation.
"""

import logging
import time
from collections import defaultdict

from django.conf import settings
from django.db import IntegrityError, transaction
from django.db.models import F, Sum

from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from .models import (
    AIReport, AIReportVote, Vote, VideoAIStatus,
    UserStat, VIPUser, BannedUser, ContentType, AILikelihood
)
from .serializers import (
    ReportCreateSerializer, ReportResponseSerializer,
    VoteCreateSerializer, VoteResponseSerializer,
    VideoStatusSerializer, VideoReportsSerializer,
    VideoReportsSummarySerializer, BatchQuerySerializer,
    BatchResponseSerializer, HealthCheckSerializer
)
from .utils.hashing import hash_video_id, hash_user_id, hash_ip
from .tasks import recalculate_video_likelihood

logger = logging.getLogger(__name__)


def get_client_ip(request) -> str:
    """Extract client IP from request."""
    x_forwarded_for = request.META.get('HTTP_X_FORWARDED_FOR')
    if x_forwarded_for:
        return x_forwarded_for.split(',')[0].strip()
    return request.META.get('REMOTE_ADDR', '')


class HealthCheckView(APIView):
    """
    GET /api/health
    Health check endpoint.
    """

    def get(self, request):
        return Response({
            'status': 'ok',
            'timestamp': int(time.time() * 1000)
        })


class ReportCreateView(APIView):
    """
    POST /api/reports
    Submit a new AI content report.
    """

    def post(self, request):
        # Validate request
        serializer = ReportCreateSerializer(data=request.data)
        if not serializer.is_valid():
            errors = serializer.errors
            # Format error message to match original API
            if 'videoID' in errors or 'userID' in errors:
                return Response(
                    {'error': 'videoID and userID are required'},
                    status=status.HTTP_400_BAD_REQUEST
                )
            if 'userID' in errors:
                return Response(
                    {'error': 'userID must be at least 30 characters'},
                    status=status.HTTP_400_BAD_REQUEST
                )
            if 'contentType' in errors:
                return Response(
                    {
                        'error': 'Invalid contentType',
                        'validTypes': [c[0] for c in ContentType.choices]
                    },
                    status=status.HTTP_400_BAD_REQUEST
                )
            if 'confidenceLevel' in errors:
                return Response(
                    {'error': 'confidenceLevel must be between 0 and 100'},
                    status=status.HTTP_400_BAD_REQUEST
                )
            if 'notes' in errors:
                return Response(
                    {'error': 'notes must be 255 characters or less'},
                    status=status.HTTP_400_BAD_REQUEST
                )
            return Response(
                {'error': str(errors)},
                status=status.HTTP_400_BAD_REQUEST
            )

        data = serializer.validated_data
        video_id = data['videoID']
        user_id = data['userID']
        content_type = data['contentType']
        confidence_level = data.get('confidenceLevel', 50)
        notes = data.get('notes')

        # Hash user ID
        hashed_user_id = hash_user_id(user_id, settings.USER_ID_SALT)

        # Check if user is banned
        if BannedUser.objects.filter(user_id=hashed_user_id).exists():
            return Response(
                {'error': 'User is banned'},
                status=status.HTTP_403_FORBIDDEN
            )

        # Hash video ID
        video_id_hash, _ = hash_video_id(video_id)

        try:
            with transaction.atomic():
                current_time = int(time.time() * 1000)

                # Create the report
                report = AIReport.objects.create(
                    video_id=video_id,
                    video_id_hash=video_id_hash,
                    user_id=hashed_user_id,
                    content_type=content_type,
                    confidence_level=confidence_level,
                    notes=notes,
                    time_submitted=current_time
                )

                # Create vote aggregate for the report
                AIReportVote.objects.create(ai_report=report)

                # Update or create user stats
                user_stat, created = UserStat.objects.get_or_create(
                    user_id=hashed_user_id,
                    defaults={'total_report_count': 1}
                )
                if not created:
                    UserStat.objects.filter(user_id=hashed_user_id).update(
                        total_report_count=F('total_report_count') + 1
                    )

                # Update or create video status
                video_status, created = VideoAIStatus.objects.get_or_create(
                    video_id=video_id,
                    defaults={
                        'video_id_hash': video_id_hash,
                        'total_report_count': 1,
                        'last_updated': current_time
                    }
                )
                if not created:
                    VideoAIStatus.objects.filter(video_id=video_id).update(
                        total_report_count=F('total_report_count') + 1,
                        last_updated=current_time
                    )

            # Trigger async likelihood recalculation
            recalculate_video_likelihood.delay(video_id)

            return Response({
                'reportId': report.ai_report_id,
                'videoID': video_id,
                'contentType': content_type,
                'confidenceLevel': confidence_level,
                'timeSubmitted': report.time_submitted
            })

        except Exception as e:
            logger.error(f"Error creating report: {e}")
            return Response(
                {'error': 'Internal server error'},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


class VoteCreateView(APIView):
    """
    POST /api/reports/{reportId}/vote
    Vote on an existing report.
    """

    def post(self, request, report_id):
        # Validate request
        serializer = VoteCreateSerializer(data=request.data)
        if not serializer.is_valid():
            errors = serializer.errors
            if 'userID' in errors:
                if 'min_length' in str(errors['userID']):
                    return Response(
                        {'error': 'userID must be at least 30 characters'},
                        status=status.HTTP_400_BAD_REQUEST
                    )
                return Response(
                    {'error': 'reportId and userID are required'},
                    status=status.HTTP_400_BAD_REQUEST
                )
            if 'type' in errors:
                return Response(
                    {'error': 'type must be 0 (downvote) or 1 (upvote)'},
                    status=status.HTTP_400_BAD_REQUEST
                )
            return Response(
                {'error': str(errors)},
                status=status.HTTP_400_BAD_REQUEST
            )

        data = serializer.validated_data
        user_id = data['userID']
        vote_type = data['type']

        # Hash user ID
        hashed_user_id = hash_user_id(user_id, settings.USER_ID_SALT)

        # Check if user is banned
        if BannedUser.objects.filter(user_id=hashed_user_id).exists():
            return Response(
                {'error': 'User is banned'},
                status=status.HTTP_403_FORBIDDEN
            )

        # Check if report exists
        try:
            report = AIReport.objects.get(ai_report_id=report_id)
        except AIReport.DoesNotExist:
            return Response(
                {'error': 'Report not found'},
                status=status.HTTP_404_NOT_FOUND
            )

        # Get client IP for tracking
        client_ip = get_client_ip(request)
        hashed_ip = hash_ip(client_ip)

        try:
            with transaction.atomic():
                current_time = int(time.time() * 1000)

                # Check for existing vote
                existing_vote = Vote.objects.filter(
                    ai_report=report,
                    user_id=hashed_user_id
                ).first()

                if existing_vote:
                    if existing_vote.type == vote_type:
                        return Response(
                            {'error': 'You already voted this way'},
                            status=status.HTTP_400_BAD_REQUEST
                        )

                    # Change vote - update vote type
                    old_vote_type = existing_vote.type
                    existing_vote.type = vote_type
                    existing_vote.time_submitted = current_time
                    existing_vote.save()

                    # Update vote aggregate
                    vote_agg = AIReportVote.objects.get(ai_report=report)
                    if old_vote_type == Vote.UPVOTE:
                        vote_agg.upvote_count = max(0, vote_agg.upvote_count - 1)
                        vote_agg.downvote_count += 1
                        rep_change = -1.5  # Remove +1, add -0.5
                    else:
                        vote_agg.downvote_count = max(0, vote_agg.downvote_count - 1)
                        vote_agg.upvote_count += 1
                        rep_change = 1.5  # Remove -0.5, add +1
                    vote_agg.save()

                else:
                    # New vote
                    Vote.objects.create(
                        ai_report=report,
                        user_id=hashed_user_id,
                        hashed_ip=hashed_ip,
                        type=vote_type,
                        time_submitted=current_time
                    )

                    # Update vote aggregate
                    vote_agg = AIReportVote.objects.get(ai_report=report)
                    if vote_type == Vote.UPVOTE:
                        vote_agg.upvote_count += 1
                        rep_change = 1
                    else:
                        vote_agg.downvote_count += 1
                        rep_change = -0.5
                    vote_agg.save()

                # Update reporter's stats
                reporter_stat, created = UserStat.objects.get_or_create(
                    user_id=report.user_id,
                    defaults={
                        'total_vote_received_count': 1,
                        'reputation': rep_change
                    }
                )
                if not created:
                    UserStat.objects.filter(user_id=report.user_id).update(
                        total_vote_received_count=F('total_vote_received_count') + 1,
                        reputation=F('reputation') + rep_change
                    )
                    reporter_stat.refresh_from_db()

                # Check for VIP promotion (reputation >= 100)
                if reporter_stat.reputation >= 100:
                    VIPUser.objects.get_or_create(user_id=report.user_id)

            # Trigger async likelihood recalculation
            recalculate_video_likelihood.delay(report.video_id)

            # Get updated counts
            vote_agg = AIReportVote.objects.get(ai_report=report)

            return Response({
                'success': True,
                'upvoteCount': vote_agg.upvote_count,
                'downvoteCount': vote_agg.downvote_count
            })

        except IntegrityError:
            return Response(
                {'error': 'You already voted on this report'},
                status=status.HTTP_400_BAD_REQUEST
            )
        except Exception as e:
            logger.error(f"Error creating vote: {e}")
            return Response(
                {'error': 'Internal server error'},
                status=status.HTTP_500_INTERNAL_SERVER_ERROR
            )


class VideoStatusView(APIView):
    """
    GET /api/videos/{hashPrefix}/status
    Get video AI status by hash prefix.
    """

    def get(self, request, hash_prefix):
        if len(hash_prefix) < 4:
            return Response(
                {'error': 'Hash prefix must be at least 4 characters'},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Query videos matching the prefix
        videos = VideoAIStatus.objects.filter(
            video_id_hash__startswith=hash_prefix
        )[:100]

        if not videos:
            return Response([])

        results = []
        for video in videos:
            results.append({
                'videoId': video.video_id,
                'aiLikelihood': video.ai_likelihood,
                'totalReports': video.total_report_count,
                'contentTypeSummary': video.content_type_summary or {},
                'lastUpdated': video.last_updated
            })

        return Response(results)


class VideoReportsView(APIView):
    """
    GET /api/videos/{hashPrefix}/reports
    Get detailed reports for a video.
    """

    def get(self, request, hash_prefix):
        if len(hash_prefix) < 4:
            return Response(
                {'error': 'Hash prefix must be at least 4 characters'},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Query parameters
        content_type_filter = request.query_params.get('contentType')
        limit = min(int(request.query_params.get('limit', 50)), 200)
        sort_by = request.query_params.get('sortBy', 'votes')

        # Find videos matching the prefix
        videos = VideoAIStatus.objects.filter(
            video_id_hash__startswith=hash_prefix
        )[:100]

        if not videos:
            return Response({'reports': []})

        # Get VIP users for lookup
        vip_user_ids = set(VIPUser.objects.values_list('user_id', flat=True))

        results = []
        for video in videos:
            # Build query for reports
            reports_query = AIReport.objects.filter(
                video_id=video.video_id,
                hidden=False
            ).select_related('vote_aggregate')

            if content_type_filter:
                reports_query = reports_query.filter(content_type=content_type_filter)

            # Sort
            if sort_by == 'votes':
                # Sort by net votes (upvotes - downvotes) descending
                reports = list(reports_query[:limit])
                reports.sort(
                    key=lambda r: (
                        getattr(r, 'vote_aggregate', None) and
                        (r.vote_aggregate.upvote_count - r.vote_aggregate.downvote_count)
                        or 0
                    ),
                    reverse=True
                )
            else:  # recent
                reports = list(reports_query.order_by('-time_submitted')[:limit])

            report_list = []
            for report in reports:
                try:
                    vote_agg = report.vote_aggregate
                    upvotes = vote_agg.upvote_count
                    downvotes = vote_agg.downvote_count
                    locked = vote_agg.locked
                except AIReportVote.DoesNotExist:
                    upvotes = 0
                    downvotes = 0
                    locked = False

                report_list.append({
                    'reportId': report.ai_report_id,
                    'contentType': report.content_type,
                    'confidenceLevel': report.confidence_level,
                    'notes': report.notes,
                    'timeSubmitted': report.time_submitted,
                    'upvoteCount': upvotes,
                    'downvoteCount': downvotes,
                    'isVipUser': report.user_id in vip_user_ids,
                    'locked': locked
                })

            results.append({
                'videoId': video.video_id,
                'reports': report_list
            })

        # Return single object if only one video, array if multiple
        if len(results) == 1:
            return Response(results[0])
        return Response(results)


class VideoReportsSummaryView(APIView):
    """
    GET /api/videos/{hashPrefix}/reports/summary
    Get aggregated content type statistics for a video.
    """

    def get(self, request, hash_prefix):
        if len(hash_prefix) < 4:
            return Response(
                {'error': 'Hash prefix must be at least 4 characters'},
                status=status.HTTP_400_BAD_REQUEST
            )

        # Find video matching the prefix
        video = VideoAIStatus.objects.filter(
            video_id_hash__startswith=hash_prefix
        ).first()

        if not video:
            return Response(
                {'error': 'Video not found'},
                status=status.HTTP_404_NOT_FOUND
            )

        # Get reports grouped by content type
        reports = AIReport.objects.filter(
            video_id=video.video_id,
            hidden=False
        ).select_related('vote_aggregate')

        # Aggregate by content type
        content_type_stats = defaultdict(lambda: {
            'count': 0,
            'total_confidence': 0,
            'upvotes': 0,
            'downvotes': 0
        })

        for report in reports:
            ct = report.content_type
            content_type_stats[ct]['count'] += 1
            content_type_stats[ct]['total_confidence'] += report.confidence_level

            try:
                vote_agg = report.vote_aggregate
                content_type_stats[ct]['upvotes'] += vote_agg.upvote_count
                content_type_stats[ct]['downvotes'] += vote_agg.downvote_count
            except AIReportVote.DoesNotExist:
                pass

        # Build content types list
        content_types = []
        for ct, stats in sorted(
            content_type_stats.items(),
            key=lambda x: x[1]['count'],
            reverse=True
        ):
            avg_confidence = (
                round(stats['total_confidence'] / stats['count'])
                if stats['count'] > 0 else 0
            )
            content_types.append({
                'type': ct,
                'reportCount': stats['count'],
                'avgConfidence': avg_confidence,
                'upvoteCount': stats['upvotes'],
                'downvoteCount': stats['downvotes']
            })

        return Response({
            'videoId': video.video_id,
            'aiLikelihood': video.ai_likelihood,
            'totalReports': video.total_report_count,
            'contentTypes': content_types
        })


class VideoBatchView(APIView):
    """
    POST /api/videos/batch
    Batch query multiple video hash prefixes.
    """

    def post(self, request):
        # Validate request
        serializer = BatchQuerySerializer(data=request.data)
        if not serializer.is_valid():
            errors = serializer.errors
            if 'videoHashPrefixes' in errors:
                error_msg = str(errors['videoHashPrefixes'])
                if 'empty' in error_msg.lower():
                    return Response(
                        {'error': 'videoHashPrefixes cannot be empty'},
                        status=status.HTTP_400_BAD_REQUEST
                    )
                if '100' in error_msg:
                    return Response(
                        {'error': 'videoHashPrefixes cannot exceed 100 items'},
                        status=status.HTTP_400_BAD_REQUEST
                    )
                if '4 characters' in error_msg:
                    return Response(
                        {'error': 'Each hash prefix must be at least 4 characters'},
                        status=status.HTTP_400_BAD_REQUEST
                    )
                return Response(
                    {'error': 'videoHashPrefixes must be an array'},
                    status=status.HTTP_400_BAD_REQUEST
                )
            return Response(
                {'error': str(errors)},
                status=status.HTTP_400_BAD_REQUEST
            )

        prefixes = serializer.validated_data['videoHashPrefixes']

        # Query videos for all prefixes
        results = []
        for prefix in prefixes:
            videos = VideoAIStatus.objects.filter(
                video_id_hash__startswith=prefix
            )[:10]

            for video in videos:
                results.append({
                    'videoHashPrefix': prefix,
                    'videoId': video.video_id,
                    'videoIdHash': video.video_id_hash,
                    'aiLikelihood': video.ai_likelihood,
                    'totalReports': video.total_report_count
                })

            # Limit total results
            if len(results) >= 1000:
                break

        return Response({'videos': results})
