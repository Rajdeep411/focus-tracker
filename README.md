# Focus Tracker

A desktop timer, written in Python, that records your work sessions and shows your progress by day, week and month.

## Run it

You need Python 3.10 or newer. In a terminal, go to this folder.

macOS or Linux:

    python3 -m venv .venv
    .venv/bin/pip install -r requirements.txt
    .venv/bin/python main.py

Windows:

    py -m venv .venv
    .venv\Scripts\pip install -r requirements.txt
    .venv\Scripts\python main.py

The first two lines are only needed once.

## Use it

- **Start a session.** Type a name and, if you like, a description. Pick 25 min, 50 min, a custom length or no limit, then press Start. Ctrl+Enter (Cmd+Enter on a Mac) also starts and stops.
- **When time is up** you get an alert and the timer keeps counting. Save everything, or only the planned length.
- **Pausing** stops the count. Paused time and breaks are never added to your progress.
- **Progress.** Switch between Day, Week and Month, and use the arrows to go back. Click a bar in Week or Month to open that day. Weeks run Monday to Sunday.
- **Fix a session.** Edit renames, shortens or deletes a saved one.

If you close the app with the timer running, you can stop and save, or let it keep counting.

## Your data

Sessions are kept on your computer in `.focus-tracker/sessions.db` in your home folder, outside this folder. To use another location, set the `FOCUS_TRACKER_DB` environment variable to a file path.

**Updating.** Close the app, replace this folder with the new version, install the requirements again and open it. Your sessions are not in this folder, so they stay. If a new version stores data differently, it copies your data first and then converts it. If the conversion fails, your data is left as it was.

**Backups.** The app makes a copy on the first launch of each day in `.focus-tracker/backups` and keeps the newest 14. Copies made before a conversion are never removed. These are on the same computer, so copy the `.focus-tracker` folder elsewhere if you want protection from a lost or broken computer.

**Restoring.** Close the app, copy the backup you want over `sessions.db`, and open the app again.

## Tests

    pip install pytest
    python -m pytest
