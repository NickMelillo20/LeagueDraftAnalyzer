"""Errors raised by the Riot client.

Messages never contain the API key: the key only ever travels in a request header.
"""


class RiotError(Exception):
    """Any failed Riot API call that is not covered by a more specific error."""


class NotFound(RiotError):
    """HTTP 404: the player or match does not exist (or was deleted)."""


class InvalidApiKey(RiotError):
    """HTTP 401/403: Riot rejected the key."""
