"""A fake GitHub Issues REST API (see ``server.py`` and ``README.md``)."""

from tests.fake_github.server import FakeGitHub, ReceivedRequest, StoredComment, StoredIssue

__all__ = ["FakeGitHub", "ReceivedRequest", "StoredComment", "StoredIssue"]
