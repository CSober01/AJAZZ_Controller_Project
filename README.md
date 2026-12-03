# AJAZZ Analog Controller

Modular Python/Tkinter project split from `ajazz_controller_gui.py`. The original source is retained as `ajazz_controller_gui_original.py`.

## Project layout

- `main.py` — application entry point
- `app/constants.py` — hardware, input, mapping and default settings
- `config/config_manager.py` — JSON configuration load/save
- `core/analog.py` — analog normalization, response curve and virtual output mapping
- `core/sensor.py` — AJAZZ raw-row HID decoding and analog scan helpers
- `core/blocker.py` — Interceptor keyboard blocking loop
- `gui/controller.py` — persistent virtual Xbox lifecycle and analog input worker
- `gui/` — dashboard, button mapping/scanner, profiles and main window
- `utils/admin.py` — Windows Administrator elevation

## Requirements

- Windows 10/11, Python 3.10+ (64-bit recommended)
- AJAZZ-compatible raw-row Hall Effect sensor interface (this adapter is AJAZZ-specific)
- ViGEmBus and Interception driver installed separately

The virtual Xbox 360 controller is initialized when the application opens and remains connected while the app is open. Start/Stop controls only keyboard capture and analog input. Closing the application unplugs the virtual controller. If ViGEmBus is not ready immediately after Windows startup, the app retries in the background.

Install Python dependencies:

```powershell
python -m pip install -r requirements.txt
```

Run from source (will request Administrator privileges):

```powershell
python main.py
```

## Build (onedir)

Install PyInstaller and build with the native DLLs included. Adjust the Python site-packages path if your installation differs:

```bat
python -m PyInstaller --clean --noconfirm --windowed --uac-admin --name AJAZZ_Controller --collect-all vgamepad --collect-all interceptor_keyboard_mouse --add-binary "C:\Users\SEA_Beach\AppData\Local\Python\pythoncore-3.14-64\Lib\site-packages\vgamepad\win\vigem\client\x64\ViGEmClient.dll;vgamepad\win\vigem\client\x64" --add-binary "C:\Users\SEA_Beach\AppData\Local\Python\pythoncore-3.14-64\Lib\site-packages\interceptor_keyboard_mouse\InterceptorKeyboardMouseBridge.dll;interceptor_keyboard_mouse" main.py
copy /Y config.json dist\AJAZZ_Controller\config.json
```

Before building, verify both native DLL paths in PowerShell:

```powershell
$vigem = "C:\Users\SEA_Beach\AppData\Local\Python\pythoncore-3.14-64\Lib\site-packages\vgamepad\win\vigem\client\x64\ViGEmClient.dll"
$interceptor = "C:\Users\SEA_Beach\AppData\Local\Python\pythoncore-3.14-64\Lib\site-packages\interceptor_keyboard_mouse\InterceptorKeyboardMouseBridge.dll"
if (!(Test-Path $vigem)) { throw "Missing ViGEmClient.dll: $vigem" }
if (!(Test-Path $interceptor)) { throw "Missing InterceptorKeyboardMouseBridge.dll: $interceptor" }
```

The build command assumes both DLL paths exist exactly as written. Hardware behavior still needs to be validated on the target keyboard and Windows installation.
