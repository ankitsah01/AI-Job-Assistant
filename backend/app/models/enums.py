from enum import Enum


class ContactVerificationStatus(str, Enum):
    VERIFIED = "Verified"
    PUBLIC_UNVERIFIED = "Public-unverified"
    UNKNOWN = "Unknown"


class ApplicationStatus(str, Enum):
    DISCOVERED = "Discovered"
    ANALYZED = "Analyzed"
    APPLY_VIA_URL = "Apply via URL"
    PENDING_APPROVAL = "Pending Approval"
    APPROVED = "Approved"
    SAVED_FOR_LATER = "Saved for Later"
    SKIPPED = "Skipped"
    SENT = "Sent"
    SEND_FAILED = "Send Failed"
    REPLIED = "Replied"
    INTERVIEW_SCHEDULED = "Interview Scheduled"
    REJECTED = "Rejected"
    NO_RESPONSE = "No Response"
