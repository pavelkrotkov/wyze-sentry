# Wyze Sentry

A single Linux worker that sends private Telegram text alerts when a person appears in a Wyze cloud event clip. Requires a Wyze account with playable cloud videos and developer credentials, paid OpenAI API access to `gpt-6-luna`, and a Telegram bot. The unofficial Wyze endpoints can change. This is a convenience filter, unsuitable as a sole safety or alarm system.

## How it decides

| Evidence | Action |
| --- | --- |
| YOLOv5n or full-frame YOLO26s person score ≥ 0.70 | Alert directly |
| Lower-confidence candidate, SSD hit, motion-crop hit or car candidate | Ask Luna whether a human is visible, including occupants |
| No candidate | Skip |
| Thumbnail without video after 90 seconds | Count separately |
| Review or processing failure | Retry, then record failure |

The local cascade samples early and late frames and stops at the first qualifying hit. Camera nicknames in `SENSITIVE` use a 0.15 review threshold. Other cameras use 0.50. Scores are model outputs, not calibrated probabilities. A moving car alone does not justify an alert. Cameras in `OUTDOOR` share a 30-second grouping window. Other alerts are queued immediately. Processing and cloud latency can split groups.

## Privacy

Wyze receives login and event requests. Signed media links are transient. The worker downloads each MP4 into a Linux anonymous memory file and closes it even on failure. Memory can be swapped by the OS. For cloud review the worker sends up to 13 chronological 640×360 JPEGs to OpenAI with `store=false`. This setting does not guarantee zero provider retention. Telegram receives text containing camera names and local event time. Bot chats are not end-to-end encrypted. A verified chat ID prevents sending to groups. Confirm the intended owner separately.

SQLite keeps IDs, camera names, timestamps, processing and delivery state for seven days, pruned during successful polling. Journal messages include verdicts and error types. Protect both the service account and backups. Never commit configuration, model files, clips, signed URLs or logs.

## Install

Use Linux with Python 3.12, FFmpeg including ffprobe, systemd, and a user session that persists after logout. Clone the repository into `~/dev/wyze-sentry`. Review model terms before use, particularly [Ultralytics](https://github.com/ultralytics/ultralytics) and [MobileNet-SSD](https://github.com/chuanqi305/MobileNet-SSD). Model binaries are downloaded separately.

```sh
cd ~/dev/wyze-sentry
umask 077
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
mkdir -p .private/models
(
  set -e
  cd .private/models
  curl -fLO https://github.com/ultralytics/yolov5/releases/download/v7.0/yolov5n.onnx
  curl -fLO https://github.com/ultralytics/assets/releases/download/v8.4.0/yolo26s.onnx
  base=https://raw.githubusercontent.com/chuanqi305/MobileNet-SSD/master
  curl -fLO "$base/deploy.prototxt"
  curl -fL "$base/mobilenet_iter_73000.caffemodel" -o ssd.caffemodel
  sha256sum -c ../../models.sha256
)
```

Create `.private/config.json` with mode 0600 inside the 0700 directory. Use the exact Wyze camera nicknames without leading or trailing spaces. Update the lists after renaming a camera. Start a private conversation with your bot first.

```json
{
  "WYZE_EMAIL": "", "WYZE_PASSWORD": "",
  "WYZE_KEY_ID": "", "WYZE_API_KEY": "",
  "OPENAI_API_KEY": "",
  "TELEGRAM_BOT_TOKEN": "", "TELEGRAM_CHAT_ID": "",
  "TZ": "UTC", "SENSITIVE": [], "OUTDOOR": []
}
```

Run the text-only test and confirm receipt before enabling. The bot uses outbound HTTPS only. It never consumes incoming bot updates.

```sh
.venv/bin/python -B -m sentry --test
systemctl --user enable --now "$PWD/wyze-sentry.service"
systemctl --user is-active wyze-sentry
loginctl show-user "$USER" -p Linger
```

Enable user lingering with your administrator if required for unattended boot.

## Operations

Polling starts at first launch and runs roughly every 20 seconds with two minutes of overlap. One worker serializes inference, polling and deliveries. A slow request delays the next poll. Outages back off to five minutes. Events older than 15 minutes are excluded from catch-up and queued alerts expire. Failed jobs retry after 15, 60 and 180 seconds. Telegram connection timeouts and explicit refusals can retry. Ambiguous delivery or a crash during send leaves an uncertain record to prevent duplicate sends. A lost receipt can mean a missed alert.

Inspect the last successful poll and queue without opening a second worker. Check the journal for repeated errors, especially if the checkpoint is several minutes old. A running process alone does not prove camera coverage.

```sh
journalctl --user -u wyze-sentry -n 30
.venv/bin/python - <<'PY'
import sqlite3
db = sqlite3.connect("file:.private/events.sqlite?mode=ro", uri=True)
print("Last poll UTC", db.execute("SELECT datetime(through/1000,'unixepoch') FROM checkpoint").fetchone())
for table in ("events", "alerts"):
    print(table, db.execute(f"SELECT status,count(*) FROM {table} GROUP BY status").fetchall())
PY
```

To rotate secrets stop the unit, update the owner-only file, run the delivery test and start the unit. For rollback stop it, check out a known compatible revision, restore its dependencies, run `systemctl --user daemon-reload`, then start it. Keep the SQLite file to preserve deduplication. Disable with `systemctl --user disable --now wyze-sentry`.

## Development

On Linux install `development.txt` with pip using `-r`. Run `python -m pytest -q`, `ruff check sentry tests quality.py`, `ruff format --check sentry tests quality.py` and `python quality.py`. CI uses synthetic inputs without credentials or models. Radon gates cyclomatic complexity at 8 maximum and maintainability index at 50 minimum. See [the implementation plan](PLAN.md) and [domain terms](CONTEXT.md).
