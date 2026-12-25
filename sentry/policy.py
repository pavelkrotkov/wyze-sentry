"""Keep the routing rule independent of inference, transport and storage."""


def threshold(config, camera):
    return 0.15 if camera.strip() in config["SENSITIVE"] else 0.5


def route(stage, score):
    if stage == "skip":
        return "skip"
    if stage in {"v5", "late", "small"} and score >= 0.70:
        return "person"
    return "review"
