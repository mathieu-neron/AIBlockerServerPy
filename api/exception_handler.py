"""
Custom exception handler to match the original API error format.
"""

from rest_framework.views import exception_handler
from rest_framework.response import Response
from rest_framework import status


def custom_exception_handler(exc, context):
    """
    Custom exception handler that returns errors in the format:
    {"error": "Human readable message"}
    """
    # Call REST framework's default exception handler first
    response = exception_handler(exc, context)

    if response is not None:
        # Convert to our error format
        if isinstance(response.data, dict):
            if 'detail' in response.data:
                response.data = {'error': str(response.data['detail'])}
            elif 'error' not in response.data:
                # Handle validation errors
                errors = []
                for field, messages in response.data.items():
                    if isinstance(messages, list):
                        errors.extend([f"{field}: {msg}" for msg in messages])
                    else:
                        errors.append(f"{field}: {messages}")
                response.data = {'error': '; '.join(errors) if errors else 'Validation error'}
        elif isinstance(response.data, list):
            response.data = {'error': '; '.join(str(e) for e in response.data)}

    return response
