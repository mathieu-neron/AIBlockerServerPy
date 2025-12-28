"""
URL configuration for aiblocker project.
"""

from django.urls import path, include

urlpatterns = [
    path('', include('api.urls')),
]
