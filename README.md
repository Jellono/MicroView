# Micro View

A Windows app for viewing, measuring and inspecting parts with a USB microscope.

![Micro View, showing its built-in sample board](help/img/screen.png)

## What it does

- **Live view** with zoom, pan, freeze, rotate, mirror and full screen
- **Image adjustments**: brightness, contrast, gamma, sharpening, noise reduction, white balance, false colour and focus highlighting
- **Measuring**: distance, rectangle, circle, angle and area, in mm, µm, inches or mil once calibrated
- **Capture**: snapshots, video, time-lapse and focus stacking
- **Inspection**: pass/fail log (CSV) and reports
- **Compare**: split, blend, difference or blink against a reference picture
- **Built-in help**: a guided tour, animated tips and F1 help for the control under the mouse

![Measuring a distance](help/img/Distance.gif)

## Install

You need Windows and Python 3 with Tkinter (included in the python.org installer).

```
python -m pip install -r requirements.txt
```

Then double-click `microscope.pyw`. A tour starts the first time you run it.

## Microscope

![Illustration of the round digital microscope, front and side](help/img/scope.svg)

*Illustration, not to scale.*

Built for a round 3.56" 500x digital microscope (USB ID `349C:3601`, shown by Windows as "HD video"). Choose **PC Camera** on the microscope's own screen when you plug it in.

You can pick another camera in the Capture tab, but other models have not been tested. Developed on Windows 11 with Python 3.13.

## Calibrate before you measure

Sizes show in pixels until you calibrate with something of known size, such as a ruler. Calibrate again whenever you change the magnification. The guide explains how: press F1 in the app, or open `help/guide.html`.

## Your files

Snapshots, videos, settings and logs stay on your computer. By default they are saved in the app's folder, and `.gitignore` keeps them out of Git.

## License

[MIT](LICENSE)
