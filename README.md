# VIMLworks RESONANCE Conductor

Local FastAPI middleware + PWA for controlling AIMP and VLC through their HTTP APIs.

## Requirements

RESONANCE Conductor to use AIMP requires the "AIMP HTTP Remote Control" plugin to be installed:
[AIMP-HTTP-Remote-Control-Server](https://github.com/slv-tech/AIMP-HTTP-Remote-Control-Server)

For VLC, enable its HTTP interface and configure its HTTP password. The default VLC HTTP port is `8080`.

### VLC: required HTTP interface configuration

To use VLC from another device, enable the VLC web/HTTP interface, set its password in the Lua HTTP configuration, and allow the connecting device or network in VLC's `.hosts` file. Restart VLC after changing these files.

VLC blocks incoming connections from external devices by default. Allow only the address range you actually need:

- **Windows:** `C:\Program Files\VideoLAN\VLC\lua\http\.hosts` (or `C:\Program Files (x86)\VideoLAN\VLC\lua\http\.hosts`)
- **Linux:** `/usr/share/vlc/lua/http/.hosts`
- **macOS:** `/Applications/VLC.app/Contents/MacOS/share/lua/http/.hosts`

Open `.hosts` in a text editor (on Windows, run the editor as Administrator). Find the section for your network and remove the leading `#` from the appropriate line, for example `127.0.0.1` for local access or `192.168.0.0/16` for a home network. Save the file and restart VLC.

Do not enable a broader network range than necessary. The VLC password should also be entered in RESONANCE Conductor's VLC settings, where it is kept out of the browser response.

## Getting Started

Windows:
```bat
start.bat
```
or use standalone .exe (from Releases)

Linux:
```bash
./start.sh
```

## Building the Windows executable

On Windows, run:
```bat
build-exe.bat
```

The script creates an isolated `.build-venv`, installs the build dependencies, and writes the result to `dist\Conductor.exe`. It uses `icon.ico` and preserves the metadata of the previous executable. The existing `Conductor.exe` in the project root is not overwritten.

Default panel address: `http://localhost:5000`. From a tablet, computer, or phone, go to the IP address of the computer running the middleware, e.g. `http://192.168.1.20:5000`.

## First-time Setup

If `config.json` does not exist, the app displays a setup wizard. Default AIMP settings:
- AIMP IP: `127.0.0.1`
- AIMP port: `19122`
- Type: `AIMP (Direct HTTP API)`

After saving, the wizard creates `config.json`. The file can be edited manually afterward, e.g.:
```json
{
  "connection_type": "AIMP (Direct HTTP API)",
  "aimp_ip": "127.0.0.1",
  "aimp_port": 19122,
  "vlc_ip": "127.0.0.1",
  "vlc_port": 8080,
  "vlc_password": "",
  "custom_management_name": "Your name",
  "custom_logo_url": "/static/logo.png",
  "theme_color": "#1fbf75",
  "default_playlist_id": "0"
}
```

## Screenshots:

<img width="1866" height="922" alt="c1s1" src="https://github.com/user-attachments/assets/79a3c6b6-ba21-4206-822f-4fd8018fc9d4" />

<img width="1866" height="1057" alt="c1s2" src="https://github.com/user-attachments/assets/50dace46-3bbb-46b8-852c-dd830eb84905" />


