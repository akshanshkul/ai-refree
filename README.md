# Arm wrestling referee assistant, phase 1

Runs a match, records it, saves a clip around every event and collects checked labels.
It does not judge anything yet: the referee makes every call. Everything runs on your
own computer. With an online database it needs internet while you use it. With a database on this
computer it needs none.

## Install

You need Python 3.12 or newer and the address (URL) of a PostgreSQL database, version 14 or newer. You do not need a GPU or FFmpeg.

**Windows 11.** Install Python from python.org, unzip this folder and open PowerShell in it.
Run the setup, put your database address in `.env` as `DATABASE_URL`, then start the app:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
powershell -ExecutionPolicy Bypass -File scripts\start.ps1
```

**Ubuntu.** On 24.04 or newer:

```bash
sudo apt install python3-venv
bash scripts/setup.sh
nano .env    # put your database address after DATABASE_URL=
bash scripts/start.sh
```

On 22.04, whose own Python is too old, replace the first line with these two. They add a
separate Python for this app and leave the system one alone:

```bash
sudo apt install -y curl
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Then open http://localhost:8000. Press Ctrl+C in the terminal to stop.

## Try it with a match video

Use a real match with the competitors left and right in the picture and the camera standing still.

1. Copy the video into `videos`, then **Cameras**, **Add video file**.
2. **Mark the table**: click the pads, pegs and centre line. If the camera cannot see a part, say so. Later phases need this. You can skip it today.
3. **Referee**: type two names and open the match.
4. Press **Ready**, then **Play**. Press **Go** when the referee starts the match.
5. Press what you see, such as **Elbow off pad**, on the side of the competitor who did it.
6. At the pin press **Wins by pin** on the winner's side, then **Finish match**.
7. **Review** opens. Step to the exact frame, press **Use this frame**, then **Correct**.
8. **Run this video again** repeats the match with Go at the same moment.

Videos are read in place and never changed.

| Key | Does |
| --- | --- |
| R, G, S | Ready, Go, Stop |
| Space | Play or pause a video |
| Left, right arrow | One frame back or forward |

## Automatic detection

During a match the app finds the two competitors by itself and draws their shoulders, elbows,
wrists and grip on the video: blue for the left competitor, red for the right. It looks at every
picture again, so the camera and the table may move. **Show detection** turns it off and on.

- It says "Competitors not found" rather than guess. This is normal in very wide or very close shots.
- If the referee's arms cover a competitor it can still pick the wrong arm.
- Pads, pegs and the centre line are found after you train the table finder, see below.
- Recordings and clips stay clean, without the drawing.
- It uses the graphics card on Windows if it can. Set `SHOW_DETECTION=false` in `.env` on a slow computer.

## Label table pictures

This teaches a model, in a later phase, to find the pads, pegs and centre line by itself.

1. Copy JPG, PNG or WebP pictures into `table_images`. Folders inside it are fine.
2. Open **Table labels** and click the parts that you can see. The magnifier helps with exact corners.
3. Press Enter to save at any time. Parts you did not mark are saved as not visible. **Check my labels** shows all your marks. It then opens the next picture. You can stop and carry on any time.

| Key | Does |
| --- | --- |
| H | This point is hidden, for example behind an arm. Do not guess |
| J | This part, or the rest of it, is not visible |
| 1 to 7 | Go to that part, for example 3 for the left elbow pad |
| C | Copy the marks of the last saved picture. Hold Shift and drag to move them all, or drag one |
| A | Let the app mark the picture, after training |
| S | Skip a picture that is no use |
| Mouse wheel | Zoom in on a table that is far away |
| Backspace | Undo the last point |
| Left, right arrow | Previous, next picture |

To take pictures out of your own or downloaded match videos, run
`.venv\Scripts\python.exe training\video_pictures.py videos` on Windows, or
`.venv/bin/python training/video_pictures.py videos` on Ubuntu. They appear on the page as well.

Labels are saved as small files in `table_images/labels`. Back up the whole folder. It is not
uploaded to GitHub.

## Train the table finder

Label at least 30 pictures from different matches first, better 135. Then run:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\train.ps1
```

On Ubuntu: `bash scripts/train.sh`. The first time it downloads about 5 GB. An NVIDIA card with a
recent driver makes training much faster. If its memory runs out, training goes on with fewer pictures at once.

It keeps one match in five apart and checks itself on those. At the end it says how often it finds
each part and how far off it is, and puts pictures to look at in `data/training/check`.

The result is `models/table.onnx`. Restart the app, and it draws the table on the match video.
On **Table labels**, press A to let the app mark a picture, correct it, and save. Then train again:
more corrected pictures make it better. To use the result on another computer, copy that file.

## Good to know

- **Near and far.** The pin pads and pegs are at the two sides of the table between the competitors, so one
  is near the camera and one is far. Elbow pads are left and right, one for each competitor.
- **Left and right** are as seen in the picture. For a pin, mark the winner. For anything else, mark the competitor at fault.
- **Warnings and fouls** are counted as two warnings to a foul, and two fouls lose (2023 WAF rules). The app only shows this. The referee finishes the match.
- **Elbow, shoulder and the like** record what was seen. They are not counted until you also press Warning or Foul.
- **Several angles from files** must start at the same moment, because they share one play button.
- **Live cameras** record from "Open match" until the match is finished.
- **A lost camera** is retried until it returns. The match goes on.
- **USB camera slow or dark?** Set `CAMERA_WIDTH`, `CAMERA_HEIGHT` and `CAMERA_FPS` in `.env` to a mode it supports.

## Settings

All settings are in `.env`, with a note on each. Restart the app after a change.

**PostgreSQL** holds the matches, events and labels. Videos stay as files in `data`.
Set `DATABASE_URL` in `.env`. The app makes its tables when it starts, so use a database of its own:
it will not change tables that already exist with the same names.

If an online database cannot be reached, recording goes on, but button presses are not
saved and the dashboard says so. A far away database also makes each press take a second or
two to show, though the saved time is the moment you pressed. For an event with poor internet, use a database on this
computer. On Ubuntu this installs one and writes its address into `.env`:

```bash
bash scripts/setup-postgres.sh
```

To make one by hand, run this in `psql` as the `postgres` user:

```sql
CREATE USER referee WITH PASSWORD 'your-password';
CREATE DATABASE referee OWNER referee;
```

Use only letters and numbers in the password. The tables are made when the app starts.

To back up, copy the `data` folder and run `pg_dump`, using the address from `.env`:

```bash
pg_dump "postgresql://referee:your-password@localhost:5432/referee" > referee-backup.sql
```

**Scoreboard.** Set `WEBHOOK_URL` to receive each result as JSON. It is tried three times.

**Another device.** `HOST=0.0.0.0` opens the dashboard to your network. There is no login.

## Where things are

`app/vision/` finds the competitors, with the model in `models/`.

| Folder | Holds |
| --- | --- |
| `app/cameras` | One interface for USB, network and file. Operating system differences are only in `live.py` |
| `app/match` | Match states, rules for counting fouls, and the service that ties it together |
| `app/recording` | Full recordings and clips |
| `app/detectors` | Where automatic judging plugs in, with a dummy to copy |
| `app/db`, `app/api`, `app/events` | Tables, endpoints, live updates |
| `app/labels.py` | Labels of table pictures |
| `web` | The dashboard. No build step |
| `training` | Export of checked labels |
| `data` | Your recordings and clips. Back this up together with the database |

**Add a detector:** subclass `Detector` in `app/detectors/base.py`, register it in
`app/detectors/__init__.py`, and set `DETECTOR` in `.env`. Try `DETECTOR=dummy` first.

**Export labels:** `python -m training.export_labels labels.csv`, using the Python in `.venv`.

**Tests:** `.venv\Scripts\python -m pytest` on Windows, `.venv/bin/python -m pytest` on Ubuntu.
They use a temporary SQLite file. To test on PostgreSQL, set `TEST_DATABASE_URL` to an **empty test database**. The tests delete its tables.
