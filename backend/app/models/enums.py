# File Path: backend/app/models/enums.py
# Timestamp: 2026-05-25T12:00:00+08:00
# Version: v0.1

from enum import Enum


class RoleCode(str, Enum):
    ADMIN = "ADMIN"
    FINANCE = "FINANCE"
    MANAGER = "MANAGER"
    EMPLOYEE = "EMPLOYEE"
    AUDITOR = "AUDITOR"
    SECURITY = "SECURITY"


class ResourceStatus(str, Enum):
    ACTIVE = "ACTIVE"
    INACTIVE = "INACTIVE"
    DISABLED = "DISABLED"
    ARCHIVED = "ARCHIVED"


class ApprovalStatus(str, Enum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"


class GatewayRequestStatus(str, Enum):
    PENDING = "PENDING"
    IN_FLIGHT = "IN_FLIGHT"
    SUCCESS = "SUCCESS"
    FAILED_RETRYABLE = "FAILED_RETRYABLE"
    FAILED_FINAL = "FAILED_FINAL"
    UNKNOWN_PROVIDER_STATE = "UNKNOWN_PROVIDER_STATE"
    RECONCILING = "RECONCILING"


class ReservationStatus(str, Enum):
    RESERVED = "RESERVED"
    SETTLED = "SETTLED"
    RELEASED = "RELEASED"
    PENDING_RECONCILIATION = "PENDING_RECONCILIATION"


class LedgerType(str, Enum):
    CHARGE = "CHARGE"
    ADJUSTMENT = "ADJUSTMENT"


class AlertStatus(str, Enum):
    OPEN = "OPEN"
    ACKNOWLEDGED = "ACKNOWLEDGED"
    RESOLVED = "RESOLVED"


class JobStatus(str, Enum):
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    SUCCESS = "SUCCESS"
    FAILED = "FAILED"


class AttributionStatus(str, Enum):
    """Plan section 25.4 (SAI-MS v1.2.0-rc.3): whether the attribution of a usage row was proven by the system.

    The three fields reliability, granularity and status are independent; resource_usage_events carries only the
    status (revision e7a0c3d8b567). Only VERIFIED rows count as personal measured usage."""

    VERIFIED = "VERIFIED"  # identity proven by the system (gateway, a key bound to one user, a per-user report)
    REPORTED = "REPORTED"  # a user named explicitly by an ADMIN or FINANCE recorder; not verified
    UNKNOWN = "UNKNOWN"  # no attribution information
    LEGACY_UNVERIFIED = "LEGACY_UNVERIFIED"  # history: named or defaulted to the recorder cannot be told apart
