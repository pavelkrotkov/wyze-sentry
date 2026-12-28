# Implementation plan

1. Keep the public code reproducible without household data. Load private settings at runtime, verify model hashes, and restrict each network destination.
2. Port the measured sparse inference cascade. Keep alert policy separate so recorded decisions can be replayed without sending footage again.
3. Use one systemd worker and SQLite. Commit poll progress with the inbox and positive verdicts with their outbox entries. Bound recovery time and retention.
4. Validate the Telegram destination before sending. Combine outdoor detections and report ambiguous delivery separately.
5. Exercise failure and restart paths offline. Review privacy and reliability independently. Check complexity, maintainability and tests on Linux.
6. Replay private benchmark decisions, verify a real clip and a private test receipt, then enable the service. Check the checkpoint and queue after a controlled restart.

## Subscription and photo rollout

1. Preserve the tested camera thresholds. Use a per-camera sound exclusion and require a second time sample for direct local alerts.
2. Verify the ChatGPT login for every Terra review. Require an explicit negative or an in-range frame with supporting evidence.
3. Store a frame offset alongside the positive verdict. Send a protected photo with the caption in one request. Check restart recovery before claiming delivery.
4. Replay known failures and real positives without sending historical events. Run independent privacy and reliability reviews, quality gates and Linux CI.
5. Verify a synthetic Telegram image receipt. Update the unit, restart gracefully and confirm that the live checkpoint advances. Keep the previous revision available for rollback.
