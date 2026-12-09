"""Context for the frozen real-vault copy (profile fixture lives in its project dir)."""

from __future__ import annotations

import os
from pathlib import Path

from parity_oracle import PROJECT_REL

from expnote.research.profile import read_profile_note
from expnote.research.registry import ProjectContext, ProjectEntry, ResolvedProject

# The project folder (`EXPNOTE_PARITY_PROJECT`, shared with parity_oracle) and its
# images folder (`EXPNOTE_PARITY_IMAGES`) inside the vault copy.
IMAGES_REL = os.environ.get(
    "EXPNOTE_PARITY_IMAGES", "40 Resources/42 Assets/Images/New Toy RL"
)
PROFILE_NAME = "expnote 项目配置.md"


def real_context(vault: Path) -> ProjectContext:
    project = vault / PROJECT_REL
    profile_path = project / PROFILE_NAME
    note = read_profile_note(profile_path)
    assert note.profile is not None, note.problems
    images = vault / IMAGES_REL
    entry = ProjectEntry(
        "off2on",
        Path(PROJECT_REL).name,
        "parity",
        str(vault),
        str(project),
        str(images),
        str(profile_path),
    )
    resolved = ResolvedProject(entry, vault, project, images, profile_path)
    return ProjectContext(resolved, note.profile, note.sha256)
