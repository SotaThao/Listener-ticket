"""Legacy import surface. Interactive browser sessions do not use script schemas."""
from .gd2_browser import (
    CATEGORY, TAGS, FIELDS, auto_name, bug_verdict, is_staff_module, label, measure,
    original_request, preparation_routes, requested, routes, staff_routes, validate, view, writable,
)

OPS = ("read", "click", "tab", "fill", "select", "prepare")
