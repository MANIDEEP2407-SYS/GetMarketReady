"""Imports every model module so that Base.metadata is complete."""

import vibe_audit.activity.models
import vibe_audit.applications.models
import vibe_audit.audits.models
import vibe_audit.builder.models
import vibe_audit.ci.models
import vibe_audit.identity.models
import vibe_audit.improvements.models
import vibe_audit.jobs.models
import vibe_audit.usage.models  # noqa: F401
from vibe_audit.core.database import Base

metadata = Base.metadata
