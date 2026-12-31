# Micro View

[![Tests](https://github.com/Jellono/MicroView/actions/workflows/tests.yml/badge.svg)](https://github.com/Jellono/MicroView/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-blue.svg)
![Platform: Windows; macOS and Linux untested](https://img.shields.io/badge/Platform-Windows%20%7C%20macOS%20%7C%20Linux%20(untested)-lightgrey.svg)

An app to view, measure and inspect parts with a USB microscope. It is built and tested on Windows.

![Micro View with the sample project open](docs/img/screen.png)

## Contents

- [Features](#features)
- [Requirements](#requirements)
- [Install](#install)
- [Start the app](#start-the-app)
- [Update the app](#update-the-app)
- [Microscope](#microscope)
- [Calibrate before you measure](#calibrate-before-you-measure)
- [User manual](#user-manual)
- [Projects](#projects)
- [Your files](#your-files)
- [macOS and Linux](#macos-and-linux)
- [Repository layout](#repository-layout)
- [Development](#development)
- [Contributing](#contributing)
- [License](#license)

## Features

- **Live view** with zoom, pan, freeze, rotate, mirror and full screen
- **Image adjustments**: brightness, contrast, gamma, sharpening, noise reduction, white balance, false colour and focus highlighting
- **Measuring**: distance, rectangle, circle, angle and area, in mm, µm, inches or mil once calibrated
- **Precise measuring**: snap to edges, tolerance check (OK / OUT), object count, reusable marks and lens correction
- **Capture**: snapshots, also by itself when the picture changes, video, time-lapse, and focus stacking with a height map
- **Live stitching**: slide a large part below the lens and get one large picture that you can measure
- **Inspection**: pass/fail log (CSV), reports as a web page or PDF, part names from a QR code or barcode
- **Compare**: split, blend, difference, highlight or blink against a reference picture, with a difference alarm. The app lines the part up with the reference and checks each marked area
- **Projects**: one file with the settings, calibrations, pictures and videos of a job
- **Calibration grids**: print a page of 1 cm or 1 inch squares when you have no ruler
- **Themes**: eight colour themes, light and dark, plus one that follows Windows
- **Built-in help**: a guided tour, animated tips and F1 help for the control under the mouse
- **Updates**: the app tells you when a newer version is on GitHub, and updates itself in its own folder

![Measuring a distance](docs/img/Distance.gif)

## Requirements

### All systems

| Item | Requirement |
|---|---|
| Python | Version 3.12 or later, with Tkinter |
| Python packages | `opencv-python-headless`, `numpy`, `pillow` (installed from `requirements.txt`) |
| Microscope | A USB microscope that the system shows as a camera (UVC). See [Microscope](#microscope). |
| USB | One free USB port. Connect the microscope directly, not through a hub. |
| Screen | 1440 x 900 or larger is recommended |
| Disk space | About 150 MB for Python packages, plus space for your pictures and videos |

### Windows (tested)

- Windows 10 or Windows 11, 64-bit.
- Python from [python.org](https://www.python.org/downloads/). This installer includes Tkinter.
- A PDF program, to print the calibration grids. Microsoft Edge is sufficient.
- No driver is necessary. Windows shows the microscope as the camera "HD video".

### Linux (not tested)

- A desktop with X11 or Wayland.
- Tkinter for your Python. On Debian and Ubuntu: `sudo apt install python3-tk`
- Permission to use the camera. On most systems your user must be in the `video` group: `sudo usermod -aG video $USER`, then log out and in again.
- `xdg-open`, to open folders, reports and the guide. Most desktops have it.
- CUPS (`lp`), to print the calibration grids directly. Without it, open the PDF and print from the viewer.

### macOS (not tested)

- macOS 12 or later.
- Python from [python.org](https://www.python.org/downloads/). This installer includes Tkinter. The Python of Homebrew needs `brew install python-tk`.
- Permission to use the camera. macOS asks at the first start. You can change it in **System Settings > Privacy & Security > Camera**.

GitHub runs the automated tests on Windows and Linux at each change, and on macOS one time each week. Those tests open no window and use no camera. Only Windows was used with a real microscope. See [macOS and Linux](#macos-and-linux) for known limits.

## Install

### Windows: the installer

You do not need Python for this.

1. Open the [releases page](https://github.com/Jellono/MicroView/releases/latest).
2. Download `MicroView-Setup-<version>.exe`.
3. Run the file. Windows can show the warning "Windows protected your PC", because the installer is not signed. Click **More info**, then **Run anyway**.
4. Start **Micro View** from the Start menu.

The installer needs no administrator rights. To remove the app, close it, and then use **Settings > Apps** in Windows. Your pictures, projects and settings stay.

### All systems: from the source

First make sure that your computer meets the [requirements](#requirements).

```
git clone https://github.com/Jellono/MicroView.git
cd MicroView
python -m pip install -r requirements.txt
```

## Start the app

Double-click `microview.pyw`, or run:

```
python -m microview
```

A tour starts the first time you run the app. Press F1 at any time for help.

## Update the app

The app asks GitHub for the newest release at each start. It sends no data about you or your computer. Without an internet connection, nothing happens.

1. Look at the button at the top right of the toolbar. **Check version** means that the app knows of no newer version. A green **New version** button with a number means that GitHub has one.
2. Click **Check version** to ask GitHub now.
3. Click the green **New version** button. The app tells you what it will do.
4. Click **Yes**.

The app updates the copy that runs, in the folder that it runs from:

| Your copy | What the update does |
|---|---|
| The installed Windows program, in any folder | Downloads the setup program, closes, updates the folder, and starts again |
| A Git clone | Runs `git pull --ff-only` in the folder, then starts again |
| The source files without Git (from a ZIP file) | Downloads the source files of the release and replaces the files in the folder, then starts again |
| Any other copy | Opens the download page in your browser |

Your settings, pictures and projects are in other folders. An update does not change them.

To stop the check at each start, click **Help**, then **Check at each start**. The button **Check version** still works.

If the list of Python packages changed, the app shows the command to install them. Run it before the next start.

## Microscope

<img src="docs/img/my_microscope.jpg" alt="The round digital microscope on a printed calibration grid" width="420">

*The author's microscope on a printed Micro View calibration grid. Its own screen shows the grid lines under the lens.*

![Illustration of the round digital microscope, front and side](docs/img/scope.svg)

*Illustration, not to scale.*

Micro View is built for a round 3.56" 500x digital microscope (USB ID `349C:3601`, shown by Windows as "HD video"). Choose **PC Camera** on the microscope's own screen when you plug it in.

Other microscopes work too when the system shows them as a camera. The app asks you one time which camera is your microscope. After that, **Auto** finds it. One other model was tested: "H1612 Camera" (USB ID `0AC8:3420`).

## Calibrate before you measure

Sizes show in pixels until you calibrate with something of known size, such as a ruler. Calibrate again whenever you change the magnification.

If you have no ruler, click **Print calibration grid…** on the Measure tab. It prints a page of 1 cm or 1 inch squares with fine ticks. The same pages are in the [`calibration`](calibration) folder.

The guide explains each step: press F1 in the app, or open [`docs/guide.html`](docs/guide.html).

## User manual

The [user manual](docs/manual/README.md) shows each feature with pictures and step-by-step instructions.

The same content is in the [wiki](https://github.com/Jellono/MicroView/wiki), with one page for each subject.

## Projects

A project keeps one job together in a single `.mvproj` file. The file holds the settings, the calibrations and every picture and video of that job.

- Click **Project**, then **New project…** to create one.
- Micro View opens the last project again when it starts. A green badge at the top right shows its name.
- Click the badge to add, export, delete and annotate the files in the project.
- Click **Project**, then **Project log…** to see who did what, and when.
- The app warns you when you close a project with changes that are not saved.

To see a project, open [`Sample Project/Sample Project.mvproj`](Sample%20Project) with **Project > Open project…** It has one picture for each feature, and each picture has a note that says what it shows.

## Your files

Your files stay on your computer, in your own user folders. The app does not write into its program folder, so each user of the computer has separate files.

| What | Standard place on Windows |
|---|---|
| Snapshots and videos that are not in a project | `Pictures\MicroView` |
| Project files | `Documents\MicroView` |
| Settings (`settings.json`) and log (`microview.log`) | `%APPDATA%\MicroView` |

To see or change these places, click **Project**, then **File locations…**

For a portable copy, set the environment variable `MICROVIEW_HOME` to a folder. The app then keeps the settings and the log in that folder.

## macOS and Linux

The app has code for macOS and Linux, but it has **not been tested** on them with a microscope. Windows is the only tested system. The [requirements](#requirements) list what each system needs.

- Settings and log go to `~/Library/Application Support/MicroView` (macOS) or `~/.config/MicroView` (Linux).
- Linux: "Auto" finds the microscope by its USB ID, as on Windows.
- macOS: the system asks for permission to use the camera at the first start. The camera list shows "Camera 0" to "Camera 3", because macOS gives no names. The app asks you which one is the microscope, and remembers it.
- The buttons and fonts can look different from the pictures in the guide.

Please open an issue to report what works and what does not.

## Repository layout

| Path | Contents |
|---|---|
| `microview.pyw` | Launcher. Double-click it to start the app |
| `microview/` | The app: `app.py` (window, camera, tools), `help.py` (tips and tour), `project.py` (project files), `actionlog.py` (log of the user actions), `pictures.py` (safe reading of picture files), `calibration.py` (calibration grids), `paths.py` (file locations), `themes.py` (colour themes), `stitch.py` (live stitching), `analysis.py` (edge snap, object count, lens correction and more), `update.py` (version check and update), `controls.py` (camera controls), `align.py` (line up with the reference), `single.py` (one window for each settings folder), `websearch.py` (web search for the picture), `watch.py` (snapshot when the picture changes) |
| `docs/` | The user manual (`manual/`), the guide that F1 opens (`guide.html`) and their pictures |
| `calibration/` | The two calibration grids as PDF |
| `Sample Project/` | A project that shows each feature |
| `tools/` | `make_wiki.py` builds the wiki pages from the manual |
| `tests/` | Automated tests |

## Development

```
python -m pip install -r requirements-dev.txt
python -m pytest
```

The tests need no microscope and open no window. GitHub runs them for each push and pull request.

## Contributing

Contributions are welcome. The `main` branch is protected: push your work to a branch and open a pull request. See [CONTRIBUTING.md](CONTRIBUTING.md).

Changes are listed in [CHANGELOG.md](CHANGELOG.md).

### Contributors

Thank you to each person who made Micro View better.

- [sakuramisakas-max](https://github.com/sakuramisakas-max): the correct area of long, thin objects in **Count objects** ([pull request 15](https://github.com/Jellono/MicroView/pull/15)).

## License

[MIT](LICENSE). Copyright (c) 2026 David Libby and Micro View contributors.

## Author

David Libby
