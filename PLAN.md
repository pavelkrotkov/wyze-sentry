# Implementation plan

1. Keep the public code reproducible without household data. Load private settings at runtime, verify model hashes, and restrict each network destination.
2. Port the measured sparse inference cascade. Keep alert policy separate so recorded decisions can be replayed without sending footage again.
3. Use one systemd worker and SQLite. Commit poll progress with the inbox and positive verdicts with their outbox entries. Bound recovery time and retention.
4. Validate the Telegram destination before sending. Combine outdoor detections and report ambiguous delivery separately.
5. Exercise failure and restart paths offline. Review privacy and reliability independently. Check complexity, maintainability and tests on Linux.
6. Replay private benchmark decisions, verify a real clip and a private test receipt, then enable the service. Check the checkpoint and queue after a controlled restart.
