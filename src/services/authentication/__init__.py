"""Authentication: what evidence verifies a person - see ``methods.py``."""

from src.services.authentication.methods import (
    IMPLEMENTED,
    NOT_AVAILABLE,
    RECOVERY_TODAY,
    Assurance,
    AuthenticationMethod,
    Factor,
    MethodUnavailable,
    RecognitionSignal,
    assurance_for,
    declared_methods,
    method,
    register_method,
    require_implemented,
)

__all__ = [
    "IMPLEMENTED", "NOT_AVAILABLE", "RECOVERY_TODAY", "Assurance", "AuthenticationMethod", "Factor",
    "MethodUnavailable", "RecognitionSignal", "assurance_for", "declared_methods", "method", "register_method",
    "require_implemented",
]
