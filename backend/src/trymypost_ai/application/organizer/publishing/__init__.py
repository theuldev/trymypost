"""What the publishing integrations of the post organizer share (YouTube today, Instagram next).

* ``worker``: the per-account worker scaffolding (owner guard, loop, shared gate, temporary folders, fetching
  a post's video from Drive);
* ``hub``: one login and one worker per account, the OAuth manager and the loops;
* ``requests``: what the request side of every platform needs (the post, its channel, the login state).

The platform part (what is queued, how a job is claimed, sent and recorded) stays in each platform's modules.
"""
