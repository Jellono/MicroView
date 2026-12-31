# Contributing to Micro View

Thank you for your help. This page tells you how to send a change.

## How changes get in

The `main` branch is protected. Only the maintainer, David Libby, can change it. All other work goes through a branch and a pull request.

1. Fork the repository, or create a branch if you are a collaborator.
2. Give the branch a short name that says what it does, for example `fix-scale-bar` or `add-ellipse-tool`.
3. Make your change. Keep one subject for each pull request.
4. Run the tests (see below).
5. Push the branch and open a pull request to `main`.
6. The maintainer reviews the pull request and merges it when it is ready.

## Set up

You need Python 3.12 or later. Windows is the tested system.

```
python -m pip install -r requirements-dev.txt
```

## Run the tests

```
python -m pytest
```

The tests need no microscope and open no window. Add a test when you add a function that works without the window, such as a calculation or a file format.

Then start the app and try your change by hand:

```
python -m microview
```

## Code style

- Keep lines at 120 characters or fewer.
- Give each function and class a docstring that says what it does and why. A test does not need one, because its name says it.
- Give each colour a name. The colours of the window are roles of the theme in `microview/themes.py`. A colour that is drawn into a picture or a report is a constant at the top of a file.
- Write comments in plain, direct sentences.
- Each source file names its author in the header. Add your name under "Author" for a file you create.
- Texts that the user sees are short and use simple words.

`ruff check .` finds most style problems, and `tests/test_style.py` finds the others. Both run on GitHub for each push and pull request.

## Where things are

| Path | Contents |
|---|---|
| `microview.pyw` | Launcher. Double-click it to start the app |
| `microview/app.py` | The main window, the camera and engine threads, and all tools |
| `microview/help.py` | Tooltips, the guided tour and the Help menu |
| `microview/project.py` | Project files (SQLite) |
| `microview/pictures.py` | Opens a picture file. Use it for each picture from a file: it reads only the types of the app and refuses a damaged picture |
| `microview/actionlog.py` | The project log: the name of the signed-in user, the entries and the changed settings |
| `microview/calibration.py` | Calibration grid PDFs |
| `microview/analysis.py` | Image analysis: edge snap, object count, lens correction, code reader, difference, PDF report |
| `microview/stitch.py` | Live stitching: joins the frames of a moving part into one picture |
| `microview/lineup.py` | The final line-up of stitching: moves all pieces together until they fit best |
| `packaging/` | The Windows installer: `microview.spec` (PyInstaller) and `installer.iss` (Inno Setup) |
| `microview/watch.py` | Snapshot at a change: compares the live picture with the last snapshot and says when to save |
| `microview/websearch.py` | The web search: the list of search engines, and the copy of a picture to the clipboard |
| `microview/themes.py` | The colour themes. A new theme is one more entry in `THEMES` |
| `microview/paths.py` | Where the app keeps its files; opening and printing on each system |
| `docs/` | The user manual, the guide that F1 opens, and their pictures |
| `tools/make_wiki.py` | Builds the wiki pages |
| `tools/stitch_sim.py` | Simulates a microscope in the hand and measures stitching: the error of each piece in pixels, the sharpness and the time |
| `tests/` | Automated tests |

When you add an action that changes a project, call `App.record()` when the action is done, so the project log has it. A new setting goes into the log by itself. Add its name to `SETTINGS` in `microview/actionlog.py`.

When you add a control, also add its tip to `TIPS` in `microview/help.py` and its entry to `docs/guide.html`.

## Build the wiki

The wiki pages come from the manual, `README.md` and this file. Do not change them on GitHub, because the next build replaces them. Change the source and build the wiki again:

1. Get a copy of the wiki, next to the repository:

   ```
   git clone https://github.com/Jellono/MicroView.wiki.git ../MicroView.wiki
   ```

2. Build the pages:

   ```
   python tools/make_wiki.py ../MicroView.wiki
   ```

3. Look at the changes with `git diff` in the folder of the wiki.
4. Commit and push them there. Only the maintainer does this, after the change of the manual is in `main`.

The script stops with a message when a link or a picture does not work. If you add a section to the manual, also add it to `PAGES` in the script.

## Make a release

1. Set the new version in `microview/__init__.py` and add it to `CHANGELOG.md`.
2. Merge the change into `main`.
3. Create and push a tag with the same version, for example `v1.4.0`.

GitHub then builds `MicroView-Setup-<version>.exe`, tests it and publishes it on the releases page. The workflow is `.github/workflows/installer.yml`. Only the maintainer makes releases.

## The Windows installer

GitHub builds `MicroView-Setup-<version>.exe` when the maintainer pushes a version tag, for example `v1.4.0`. The workflow packs the app with PyInstaller, makes the setup program with Inno Setup, installs it, runs `MicroView.exe --self-test`, and publishes it on the [releases page](https://github.com/Jellono/MicroView/releases).

## The project file format

A project (`.mvproj`) is one SQLite database with four tables:

| Table | Contents |
|---|---|
| `meta` | Name, notes, creation date and the settings (as JSON) |
| `files` | One row for each file: name, kind, size, date, note and a small preview |
| `chunks` | The bytes of each file, in pieces of 4 MB |
| `log` | The project log: time, user, action and detail |

While a project is open, its files are also unpacked in a temporary work folder, so other programs can open them. The project file is always the master copy.

## Report a problem

Open an issue on GitHub. Say what you did, what you expected and what happened. Add the file `microview.log` if the app showed an error. To find it, click **Project**, then **File locations…**
