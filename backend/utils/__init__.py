"""
Email validation utilities package

This package provides utilities for validating email addresses,
including format validation and MX record checking.
"""

from .validators import is_valid_format, has_mx_record

__version__ = "1.0.0"
__author__ = "Your Name"
__email__ = "your.email@example.com"

__all__ = [
    'is_valid_format',
    'has_mx_record'
]