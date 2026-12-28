# Domain

An **event** is a Wyze cloud record. It may offer only a thumbnail. A **clip** is its playable video.

A **candidate** is evidence that warrants cloud review. A vehicle is a candidate because an occupant may be visible. A **person** verdict can come from a high-confidence local person detection or affirmative visual review. A failed review stays distinct from a negative.

An **alert** groups positive events for delivery. A **receipt** means Telegram accepted a message for the configured chat. An **uncertain** alert may have been accepted and is held to prevent duplicate notifications.

A **preview** is the full-frame image at the selected clip offset. For direct local alerts the first eligible person detection selects it. For reviewed events Terra returns a one-based frame number. A value of zero with empty evidence means no visible person. Only the corresponding offset is persisted.
