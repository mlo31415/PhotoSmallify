@echo off
rem Build PhotoSmallify.exe. If PhotoSmallify.ico is present it becomes the exe's icon and is
rem also bundled inside the exe (ResourcePath finds it at runtime for the window/taskbar icon).
rem If the icon is absent, the build proceeds with the default icon.
if exist PhotoSmallify.ico (
    .\.venv\Scripts\pyinstaller.exe --onefile --windowed --icon=PhotoSmallify.ico --add-data "PhotoSmallify.ico;." PhotoSmallify.py
) else (
    echo No PhotoSmallify.ico found -- building with the default icon.
    .\.venv\Scripts\pyinstaller.exe --onefile --windowed PhotoSmallify.py
)
