"""Local daemon for explainer voice, stills, layout checks, and render."""

SERVICE_VERSION = "1.3.0"
# Bump when narration assembly changes its output for the same clips.
ASSEMBLER_VERSION = "1"
# Bump when the same scene and time would produce different pixels. Service upgrades alone keep the frame cache.
RENDER_VERSION = "1"
