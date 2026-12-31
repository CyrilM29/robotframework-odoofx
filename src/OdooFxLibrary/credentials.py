"""The password or API key `Connect To Odoo` received, checked before anything is sent."""
from typing import Union

from robot.api.types import Secret

from .rpc import OdooRpcError

MISNAMED_KEY = "api_key="


def credential_text(password: Union[Secret, str]) -> str:
    """The value to send, refused when it is empty or an argument the keyword does not have.

    Robot Framework hands ``api_key=${KEY}`` over as the password itself when no
    argument has that name: Odoo then refuses a key that is right."""
    text = password.value if isinstance(password, Secret) else str(password)
    if not text:
        raise OdooRpcError("Empty password or API key")
    if text.lower().startswith(MISNAMED_KEY):
        raise OdooRpcError(
            "Connect To Odoo has no argument named api_key, so Robot Framework gave « api_key=... » as the password. "
            "Give the key in the place of the password, the fourth argument, or as password=${KEY}. Nothing was sent.")
    return text
