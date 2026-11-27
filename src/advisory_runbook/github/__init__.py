"""The GitHub Issues interface the rest of the tool talks to.

``api`` holds the types and the ``GitHubApi`` protocol; the real client over REST lives in
``client``. Code that publishes Issues depends on ``GitHubApi`` only, so tests can pass an
in-memory or a fake-server implementation.
"""
