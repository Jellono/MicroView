# Micro View

[![Tests](https://github.com/Jellono/MicroView/actions/workflows/tests.yml/badge.svg)](https://github.com/Jellono/MicroView/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)](LICENSE)
![Python 3.12+](https://img.shields.io/badge/Python-3.12%2B-blue.svg)
![Platform: Windows; macOS and Linux untested](https://img.shields.io/badge/Platform-Windows%20%7C%20macOS%20%7C%20Linux%20(untested)-lightgrey.svg)

An app to view, measure and inspect parts with a USB microscope. It is built and tested on Windows.

![Micro View with the sample project open](docs/img/screen.png)

## Contents

- [Features](#features)
- [Install](#install)
- [Start the app](#start-the-app)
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
- **Capture**: snapshots, video, time-lapse and focus stacking
- **Inspection**: pass/fail log (CSV) and reports
- **Compare**: split, blend, difference or blink against a reference picture
- **Projects**: one file with the settings, calibrations, pictures and videos of a job
- **Calibration grids**: print a page of 1 cm or 1 inch squares when you have no ruler
- **Built-in help**: a guided tour, animated tips and F1 help for the control under the mouse

![Measuring a distance](docs/img/Distance.gif)

## Install

You need Python 3.12 or later with Tkinter (included in the python.org installer). Windows is the tested system. See [macOS and Linux](#macos-and-linux) for the others.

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

## Microscope

![Illustration of the round digital microscope, front and side](docs/img/scope.svg)

*Illustration, not to scale.*

Micro View is built for a round 3.56" 500x digital microscope (USB ID `349C:3601`, shown by Windows as "HD video"). Choose **PC Camera** on the microscope's own screen when you plug it in.

You can pick another camera in the Capture tab, but other models have not been tested.

## Calibrate before you measure

Sizes show in pixels until you calibrate with something of known size, such as a ruler. Calibrate again whenever you change the magnification.

If you have no ruler, click **Print calibration grid…** on the Measure tab. It prints a page of 1 cm or 1 inch squares with fine ticks. The same pages are in the [`calibration`](calibration) folder.

The guide explains each step: press F1 in the app, or open [`docs/guide.html`](docs/guide.html).

## User manual

The [user manual](docs/manual/README.md) shows each feature with pictures and step-by-step instructions.

## Projects

A project keeps one job together in a single `.mvproj` file. The file holds the settings, the calibrations and every picture and video of that job.

- Click **Project**, then **New project…** to create one.
- Micro View opens the last project again when it starts. A green badge at the top right shows its name.
- Click the badge to add, export, delete and annotate the files in the project.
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

The app has code for macOS and Linux, but it has **not been tested** on them. Windows is the only tested system.

- Settings and log go to `~/Library/Application Support/MicroView` (macOS) or `~/.config/MicroView` (Linux).
- Linux: install Tk if your Python does not have it, for example `sudo apt install python3-tk`. "Auto" finds the microscope by its USB ID.
- macOS: the system asks for permission to use the camera at the first start. The camera list shows "Camera 0" to "Camera 3", because macOS gives no names. "Auto" uses the first camera.
- The buttons and fonts can look different from the pictures in the guide.

Please open an issue to report what works and what does not.

## Repository layout

| Path | Contents |
|---|---|
| `microview.pyw` | Launcher. Double-click it to start the app |
| `microview/` | The app: `app.py` (window, camera, tools), `help.py` (tips and tour), `project.py` (project files), `calibration.py` (calibration grids), `paths.py` (file locations) |
| `docs/` | The user manual (`manual/`), the guide that F1 opens (`guide.html`) and their pictures |
| `calibration/` | The two calibration grids as PDF |
| `Sample Project/` | A project that shows each feature |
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

## License

[MIT](LICENSE). Copyright (c) 2026 David Libby and Micro View contributors.

## Author

David Libby
