"""Wizard page definitions."""
PAGES = (
    ("overview", "Hardware overview", "Review detected hardware"),
    ("profile", "Installation profile", "Choose installation profile"),
    ("storage", "Disk configuration", "Assign disks and configure LUKS2"),
    ("system", "System settings", "Configure identity and filesystem"),
    ("components", "Software selection", "Choose optional software"),
    ("summary", "Review and install", "Validate the destructive installation plan"),
)
DESCRIPTIONS = {
    "overview": "Review detected hardware and platform capabilities.",
    "profile": "Choose the installation target and package baseline.",
    "storage": "Assign system, home and data disks. Unassigned disks are untouched.",
    "system": "Configure hostname, user credentials and filesystem.",
    "components": "Select optional applications and services.",
    "summary": "Review all selected settings before erasing disks.",
}
