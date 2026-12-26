"""
Client authentication for Python wrappers using API keys.
Usage: VF.login('username', 'your_api_key_here')
Sets global current_user_id for injection into Project/wrappers.
"""

from visiofirm.accounts.user import get_user_by_api_key

current_user_id = None  # Global: Set by login, used by wrappers/Project methods


def login(identifier: str, api_key: str) -> bool:
    """
    Authenticate via API key (from profile).
    Verifies api_key matches user, and identifier == username or email.
    Returns True if successful; sets current_user_id.
    """
    global current_user_id
    account = get_user_by_api_key(api_key)
    if account is None or not account.api_key:
        return False
    if identifier not in (account.username, account.email):
        return False
    current_user_id = account.id
    return True


def logout() -> None:
    """Clear auth state."""
    global current_user_id
    current_user_id = None


def get_current_user_id() -> int | None:
    """Helper: Get current user ID (for debugging)."""
    global current_user_id
    return current_user_id
