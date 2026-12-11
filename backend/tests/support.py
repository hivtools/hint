"""What the tests share: constants, a helper that makes a zip, and one that vouches for a version."""

import io
import zipfile
from collections.abc import Mapping

from app.core.ownership import OwnedVersion

USER = "test.user@example.com"
OTHER_USER = "naomi-support@imperial.ac.uk"

# Credentials for ADR. They are made up, and no test may find them in a log (see `no_personal_data_in_logs`).
ADR_KEY = "an-adr-api-key-for-tests"
ADR_TOKEN = "an-auth0-access-token-for-tests"
ADR_WAF_SECRET = "a-secret-for-the-firewall-of-adr-for-tests"

# The key that encrypts the Auth0 tokens in the sessions (HINT_SESSION_ENCRYPTION_KEYS), set for every test in
# tests/conftest.py. Made up for the tests.
SESSION_ENCRYPTION_KEY = "1lq3g1_bzNDFsvGtab9Y95JcddazDVlNEzZVkto9vKA="

# GitHub tokens, made up. No test may find them in a log (see `no_personal_data_in_logs`).
GITHUB_TOKEN = "ghp_a-token-of-a-team-member-for-tests"
GITHUB_OTHER_TOKEN = "ghp_a-token-of-a-user-not-in-the-team"

# The key in the address of the error report flow, made up. No test may find it in a log (see `no_personal_data_in_logs`).
TEAMS_FLOW_SIG = "a-flow-signature-for-tests"


def make_zip(entries: Mapping[str, str | bytes], method: int = zipfile.ZIP_DEFLATED, comment: bytes = b"") -> bytes:
    """A zip with these entries, as bytes."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", method) as archive:
        archive.comment = comment
        for name, content in entries.items():
            archive.writestr(name, content)
    return out.getvalue()


def version_to_test(version_id: str) -> OwnedVersion:
    """A version that a test made and may use, to give to the repository directly. The app only gets one from an
    ownership check. The queries of a version's files only use its id, so the project is left out."""
    return OwnedVersion(id=version_id, project=None)
