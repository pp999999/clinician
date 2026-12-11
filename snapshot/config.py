"""Settings, read from environment variables (or a local .env file)."""
import os

from dotenv import load_dotenv

load_dotenv()

# Oracle Health (Cerner) public "open" R4 sandbox. Synthetic patients only, no login needed.
DEFAULT_FHIR_BASE_URL = "https://fhir-open.cerner.com/r4/ec2458f2-1e24-41c8-b71b-0e701af7583d"
FHIR_BASE_URL = os.getenv("FHIR_BASE_URL", DEFAULT_FHIR_BASE_URL).rstrip("/")

CLAUDE_MODEL = os.getenv("SNAPSHOT_MODEL", "claude-opus-5-5")
CLAUDE_EFFORT = os.getenv("SNAPSHOT_EFFORT", "high")

# Caps so a patient with years of history doesn't produce an enormous request.
MAX_LABS = int(os.getenv("MAX_LABS", "200"))
MAX_REPORTS = int(os.getenv("MAX_REPORTS", "30"))
MAX_REPORT_CHARS = int(os.getenv("MAX_REPORT_CHARS", "6000"))
MAX_PAGES_PER_QUERY = int(os.getenv("MAX_PAGES_PER_QUERY", "5"))


def has_api_key() -> bool:
    key = os.getenv("ANTHROPIC_API_KEY", "")
    return bool(key) and key != "paste-your-key-here"
