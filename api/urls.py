"""
URL routing for the AIBlocker API.
Maintains exact API contract compatibility with the original TypeScript implementation.
"""

from django.urls import path

from .views import (
    HealthCheckView,
    ReportCreateView,
    VoteCreateView,
    VideoStatusView,
    VideoReportsView,
    VideoReportsSummaryView,
    VideoBatchView,
)

urlpatterns = [
    # Health check
    path('api/health', HealthCheckView.as_view(), name='health'),

    # Reports
    path('api/reports', ReportCreateView.as_view(), name='report-create'),
    path(
        'api/reports/<str:report_id>/vote',
        VoteCreateView.as_view(),
        name='vote-create'
    ),

    # Videos - batch must come before parameterized routes
    path('api/videos/batch', VideoBatchView.as_view(), name='video-batch'),

    # Videos - parameterized routes
    path(
        'api/videos/<str:hash_prefix>/status',
        VideoStatusView.as_view(),
        name='video-status'
    ),
    path(
        'api/videos/<str:hash_prefix>/reports/summary',
        VideoReportsSummaryView.as_view(),
        name='video-reports-summary'
    ),
    path(
        'api/videos/<str:hash_prefix>/reports',
        VideoReportsView.as_view(),
        name='video-reports'
    ),
]
