# VIMLworks RESONANCE Conductor

from __future__ import annotations

import json
import os
import platform
import sys
from pathlib import Path
from typing import Any

import httpx
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, field_validator


APP_FULL_NAME = "VIMLworks RESONANCE Conductor"
APP_UI_NAME = "RESONANCE Conductor"


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def get_resource_dir() -> Path:
    if is_frozen():
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            return Path(meipass)
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def get_app_dir() -> Path:
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


BASE_DIR = get_resource_dir()
APP_DIR = get_app_dir()
STATIC_DIR = BASE_DIR / "static"
CONFIG_PATH = APP_DIR / "config.json"

DEFAULT_AIMP_PORT = 19122
DEFAULT_VLC_PORT = 8080
DEFAULT_FOOBAR_PORT = 8880
VLC_NORMAL_VOLUME = 256
REQUEST_TIMEOUT = 2.5
LOGO_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".svg", ".ico"}
VLC_PLAYLIST_ID = "vlc:root"


def clear_console() -> None:
    os.system("cls" if platform.system().lower().startswith("win") else "clear")


class AppConfig(BaseModel):
    connection_type: str = "AIMP (Direct HTTP API)"
    language: str = "en"
    aimp_ip: str = "127.0.0.1"
    aimp_port: int = DEFAULT_AIMP_PORT
    vlc_ip: str = "127.0.0.1"
    vlc_port: int = DEFAULT_VLC_PORT
    vlc_password: str = ""
    foobar_ip: str = "127.0.0.1"
    foobar_port: int = DEFAULT_FOOBAR_PORT
    custom_management_name: str = "Grupa Techniczna Audio"
    custom_logo_url: str = ""
    theme_color: str = "#1fbf75"
    default_playlist_id: str = "0"

    @field_validator("connection_type")
    @classmethod
    def validate_connection_type(cls, value: str) -> str:
        if value not in {"AIMP (Direct HTTP API)", "VLC (HTTP API)", "foobar2000 (beefweb)"}:
            raise ValueError("Obslugiwane sa polaczenia AIMP (Direct HTTP API), VLC (HTTP API) i foobar2000 (beefweb).")
        return value

    @field_validator("language")
    @classmethod
    def validate_language(cls, value: str) -> str:
        normalized = value.strip().lower()
        if normalized not in {"en", "pl"}:
            raise ValueError("Language must be 'en' or 'pl'.")
        return normalized

    @field_validator("aimp_port", "vlc_port", "foobar_port")
    @classmethod
    def validate_port(cls, value: int) -> int:
        if value < 1 or value > 65535:
            raise ValueError("Port musi byc w zakresie 1-65535.")
        return value

    @field_validator("theme_color")
    @classmethod
    def validate_theme_color(cls, value: str) -> str:
        if not value.startswith("#") or len(value) not in (4, 7):
            raise ValueError("Kolor motywu musi byc w formacie HEX, np. #1fbf75.")
        return value


class SetupPayload(AppConfig):
    pass


app = FastAPI(title=APP_FULL_NAME, version="1.3.0")
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")


def read_config() -> AppConfig | None:
    if not CONFIG_PATH.exists():
        return None
    try:
        with CONFIG_PATH.open("r", encoding="utf-8") as handle:
            return AppConfig.model_validate(json.load(handle))
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        raise HTTPException(status_code=500, detail=f"Nie mozna odczytac config.json: {exc}") from exc


def write_config(config: AppConfig) -> None:
    try:
        CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with CONFIG_PATH.open("w", encoding="utf-8") as handle:
            json.dump(config.model_dump(), handle, ensure_ascii=False, indent=2)
            handle.write("\n")
    except OSError as exc:
        raise HTTPException(status_code=500, detail=f"Nie mozna zapisac config.json: {exc}") from exc


def require_config() -> AppConfig:
    config = read_config()
    if config is None:
        raise HTTPException(status_code=428, detail="Aplikacja wymaga pierwszej konfiguracji.")
    return config


def aimp_base_url(config: AppConfig) -> str:
    return f"http://{config.aimp_ip}:{config.aimp_port}"


def vlc_base_url(config: AppConfig) -> str:
    return f"http://{config.vlc_ip}:{config.vlc_port}"


def is_vlc(config: AppConfig) -> bool:
    return config.connection_type == "VLC (HTTP API)"


def config_for_client(config: AppConfig) -> dict[str, Any]:
    data = config.model_dump(exclude={"vlc_password"})
    data["vlc_password_configured"] = bool(config.vlc_password)
    return data


def resolve_logo_path(config: AppConfig) -> Path | None:
    raw_value = config.custom_logo_url.strip()
    if not raw_value:
        return None
    if raw_value.startswith(("http://", "https://")):
        return None

    candidates: list[Path] = []
    normalized = raw_value.replace("\\", "/")

    if normalized.startswith("/static/"):
        candidates.append(BASE_DIR / normalized.lstrip("/"))
        candidates.append(BASE_DIR / normalized.removeprefix("/static/"))
    elif normalized.startswith("static/"):
        candidates.append(BASE_DIR / normalized)
        candidates.append(BASE_DIR / normalized.removeprefix("static/"))
    else:
        raw_path = Path(raw_value)
        if raw_path.is_absolute():
            candidates.append(raw_path)
        candidates.append(APP_DIR / raw_value)
        candidates.append(BASE_DIR / raw_value)
        candidates.append(STATIC_DIR / raw_value)

    for candidate in candidates:
        try:
            resolved = candidate.expanduser().resolve()
        except OSError:
            continue
        if resolved.is_file() and resolved.suffix.lower() in LOGO_EXTENSIONS:
            return resolved
    return None


async def raw_aimp_request(
    method: str,
    path: str,
    *,
    params: dict[str, Any] | None = None,
    json_body: dict[str, Any] | None = None,
) -> httpx.Response:
    config = require_config()
    url = f"{aimp_base_url(config)}{path}"
    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
        return await client.request(method, url, params=params, json=json_body)


def response_payload(response: httpx.Response) -> Any:
    content_type = response.headers.get("content-type", "")
    if "application/json" in content_type:
        return response.json()
    text = response.text.strip()
    if not text:
        return {"ok": True}
    try:
        return response.json()
    except ValueError:
        return {"text": text}


async def proxy_aimp_request(
    method: str,
    path: str,
    *,
    params: dict[str, Any] | None = None,
    json_body: dict[str, Any] | None = None,
) -> Any:
    try:
        response = await raw_aimp_request(method, path, params=params, json_body=json_body)
    except httpx.RequestError as exc:
        raise HTTPException(status_code=502, detail=f"Brak polaczenia z AIMP: {exc}") from exc
    if response.status_code >= 400:
        raise HTTPException(status_code=502, detail={"aimp_status": response.status_code, "body": response.text})
    return response_payload(response)


async def raw_vlc_request(
    path: str,
    *,
    params: dict[str, Any] | None = None,
) -> httpx.Response:
    config = require_config()
    auth = httpx.BasicAuth("", config.vlc_password) if config.vlc_password else None
    url = f"{vlc_base_url(config)}{path}"
    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT, auth=auth) as client:
        return await client.get(url, params=params)


async def proxy_vlc_request(path: str, *, params: dict[str, Any] | None = None) -> Any:
    try:
        response = await raw_vlc_request(path, params=params)
    except httpx.RequestError as exc:
        raise HTTPException(status_code=502, detail=f"Brak polaczenia z VLC: {exc}") from exc
    if response.status_code >= 400:
        raise HTTPException(status_code=502, detail={"vlc_status": response.status_code, "body": response.text})
    return response_payload(response)


def pick(data: dict[str, Any], *keys: str, default: Any = None) -> Any:
    for key in keys:
        if key in data and data[key] not in (None, ""):
            return data[key]
    return default


def bool_from_state(value: Any) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value == 1
    normalized = str(value or "").strip().lower()
    return normalized in {"play", "playing", "played", "1", "true", "yes", "odtwarzanie"}


def normalize_track(item: Any, index: int = 0) -> dict[str, Any] | None:
    if not isinstance(item, dict):
        return None
    track_id = pick(item, "id", "track_id", "file_id", "playlist_item_id", default=index)
    title = pick(item, "title", "name", "track", "file_name", default=f"Utwor {index + 1}")
    artist = pick(item, "artist", "author", "album_artist", default="")
    playlist_id = pick(item, "playlist_id", default=None)
    position = pick(item, "position_in_playlist", "position", "index", default=index + 1)
    state = pick(item, "state", "status", default=None)
    return {
        "id": str(track_id),
        "playlist_id": None if playlist_id is None else str(playlist_id),
        "position": position,
        "title": str(title),
        "artist": str(artist),
        "duration": pick(item, "duration", "length", default=0),
        "state": state,
        "raw": item,
    }


def normalize_playlist(item: Any) -> dict[str, Any] | None:
    if not isinstance(item, dict):
        return None
    playlist_id = pick(item, "id", "playlist_id", default="")
    name = pick(item, "name", "title", default=f"Playlista {playlist_id}")
    return {
        "id": str(playlist_id),
        "aimp_id": pick(item, "aimp_id", default=""),
        "name": str(name),
        "state": pick(item, "state", "status", default=""),
        "track_count": pick(item, "track_count", "tracks_count", "count", default=0),
        "duration": pick(item, "duration", default=0),
        "raw": item,
    }


def normalize_status(raw: Any) -> dict[str, Any]:
    source = raw.get("data", raw) if isinstance(raw, dict) else {}
    if not isinstance(source, dict):
        source = {}

    playing_track = normalize_track(pick(source, "playing_track", default={})) or {}
    focus_track = normalize_track(pick(source, "focus_track", default={})) or {}
    next_track = normalize_track(pick(source, "next_track", default={})) or {}
    playing_playlist = normalize_playlist(pick(source, "playing_playlist", default={}))
    focus_playlist = normalize_playlist(pick(source, "focus_playlist", default={}))

    title = pick(
        playing_track,
        "title",
        default=pick(source, "title", "track", "track_title", "name", "file_name", default="Brak aktywnego utworu"),
    )
    artist = pick(playing_track, "artist", default=pick(source, "artist", "author", "album_artist", default=""))
    state = pick(source, "state", "status", "playback_state", "player_state", default="")
    volume = pick(source, "volume", "vol", "sound_volume", default=0)

    try:
        volume = int(float(volume))
    except (TypeError, ValueError):
        volume = 0

    return {
        "connected": True,
        "title": str(title),
        "artist": str(artist),
        "status": str(state or ""),
        "playing": bool_from_state(state),
        "volume": max(0, min(100, volume)),
        "position": pick(source, "position", "pos", "elapsed", "current_position", default=0),
        "duration": pick(source, "duration", "length", "total", default=0),
        "muted": bool_from_state(pick(source, "muted", "mute", default=False)),
        "playing_track": playing_track or None,
        "focus_track": focus_track or None,
        "next_track": next_track or None,
        "playing_playlist": playing_playlist,
        "focus_playlist": focus_playlist,
        "playlist_count": pick(source, "playlist_count", default=0),
        "auto_jump": bool_from_state(pick(source, "auto_jump", default=False)),
        "repeat": bool_from_state(pick(source, "repeat", default=False)),
        "shuffle": bool_from_state(pick(source, "shuffle", default=False)),
        "raw": raw,
    }


def normalize_tracks(raw: Any) -> list[dict[str, Any]]:
    source = raw.get("data", raw) if isinstance(raw, dict) else raw
    if isinstance(source, dict):
        source = pick(source, "tracks", "items", "list", default=[])
    if not isinstance(source, list):
        return []
    tracks: list[dict[str, Any]] = []
    for index, item in enumerate(source):
        track = normalize_track(item, index)
        if track is not None:
            tracks.append(track)
    return tracks


def normalize_playlists(raw: Any) -> list[dict[str, Any]]:
    source = raw.get("data", raw) if isinstance(raw, dict) else raw
    if isinstance(source, dict):
        source = pick(source, "playlists", "items", "list", default=[])
    if not isinstance(source, list):
        return []
    playlists: list[dict[str, Any]] = []
    for item in source:
        playlist = normalize_playlist(item)
        if playlist is not None:
            playlists.append(playlist)
    return playlists


# ---------------------------------------------------------------------------
# VLC module
# ---------------------------------------------------------------------------

def vlc_meta(raw: dict[str, Any]) -> dict[str, Any]:
    information = raw.get("information", {})
    if not isinstance(information, dict):
        return {}
    category = information.get("category", {})
    if not isinstance(category, dict):
        return {}
    meta = category.get("meta", {})
    return meta if isinstance(meta, dict) else {}


def normalize_vlc_status(raw: Any) -> dict[str, Any]:
    source = raw if isinstance(raw, dict) else {}
    meta = vlc_meta(source)
    raw_volume = pick(source, "volume", default=0)
    try:
        volume = round(float(raw_volume) * 100 / VLC_NORMAL_VOLUME)
    except (TypeError, ValueError):
        volume = 0

    current_id = pick(source, "currentplid", "currentplId", default=None)
    title = pick(meta, "title", "filename", default=pick(source, "title", default="Brak aktywnego utworu"))
    artist = pick(meta, "artist", "album_artist", default="")
    playing_track = None
    if current_id is not None or title != "Brak aktywnego utworu":
        playing_track = {
            "id": "" if current_id is None else str(current_id),
            "playlist_id": VLC_PLAYLIST_ID,
            "position": None,
            "title": str(title),
            "artist": str(artist),
            "duration": pick(source, "length", default=0),
            "state": pick(source, "state", default=""),
            "raw": source,
        }

    return {
        "connected": True,
        "title": str(title),
        "artist": str(artist),
        "status": str(pick(source, "state", default="")),
        "playing": str(pick(source, "state", default="")).lower() == "playing",
        "volume": max(0, min(100, volume)),
        "position": pick(source, "time", default=0),
        "duration": pick(source, "length", default=0),
        "muted": False,
        "playing_track": playing_track,
        "focus_track": None,
        "next_track": None,
        "playing_playlist": {"id": VLC_PLAYLIST_ID, "name": "VLC Playlist", "state": "active", "track_count": 0, "duration": 0, "raw": {}},
        "focus_playlist": None,
        "playlist_count": 1,
        "auto_jump": False,
        "repeat": bool_from_state(pick(source, "repeat", default=False)),
        "shuffle": bool_from_state(pick(source, "random", default=False)),
        "capabilities": {"focus": False, "mute": False, "playlist_selection": False},
        "raw": raw,
    }


def collect_vlc_tracks(raw: Any) -> list[dict[str, Any]]:
    source = raw if isinstance(raw, dict) else {}
    tracks: list[dict[str, Any]] = []

    def visit(node: Any) -> None:
        if not isinstance(node, dict):
            return
        children = node.get("children", [])
        if isinstance(children, list) and children:
            for child in children:
                visit(child)
            return
        track_id = node.get("id")
        if track_id in (None, ""):
            return
        meta = node.get("meta", {})
        if not isinstance(meta, dict):
            meta = {}
        title = pick(meta, "title", default=pick(node, "name", "title", default=f"Utwor {len(tracks) + 1}"))
        artist = pick(meta, "artist", "album_artist", default="")
        tracks.append({
            "id": str(track_id),
            "playlist_id": VLC_PLAYLIST_ID,
            "position": len(tracks) + 1,
            "title": str(title),
            "artist": str(artist),
            "duration": pick(node, "duration", default=0),
            "state": "",
            "raw": node,
        })

    visit(source)
    return tracks


async def vlc_playlist_tracks() -> tuple[list[dict[str, Any]], Any]:
    raw = await proxy_vlc_request("/requests/playlist.json")
    return collect_vlc_tracks(raw), raw


async def vlc_command(command: str, value: Any | None = None) -> Any:
    params: dict[str, Any] = {"command": command}
    if value is not None:
        params["val"] = value
    return await proxy_vlc_request("/requests/status.json", params=params)


# ---------------------------------------------------------------------------
# Foobar2000 / beefweb module
# ---------------------------------------------------------------------------

def foobar_base_url(config: AppConfig) -> str:
    return f"http://{config.foobar_ip}:{config.foobar_port}"


def is_foobar(config: AppConfig) -> bool:
    return config.connection_type == "foobar2000 (beefweb)"


async def raw_foobar_request(
    method: str,
    path: str,
    *,
    params: dict[str, Any] | None = None,
    json_body: dict[str, Any] | None = None,
) -> httpx.Response:
    config = require_config()
    url = f"{foobar_base_url(config)}{path}"
    async with httpx.AsyncClient(timeout=REQUEST_TIMEOUT) as client:
        return await client.request(method, url, params=params, json=json_body)


async def proxy_foobar_request(
    method: str,
    path: str,
    *,
    params: dict[str, Any] | None = None,
    json_body: dict[str, Any] | None = None,
) -> Any:
    try:
        response = await raw_foobar_request(method, path, params=params, json_body=json_body)
    except httpx.RequestError as exc:
        raise HTTPException(status_code=502, detail=f"Brak polaczenia z foobar2000: {exc}") from exc
    if response.status_code >= 400:
        raise HTTPException(status_code=502, detail={"foobar_status": response.status_code, "body": response.text})
    return response_payload(response)


def normalize_foobar_status(raw: Any) -> dict[str, Any]:
    source = raw if isinstance(raw, dict) else {}
    player = source.get("player", {})
    if not isinstance(player, dict):
        player = {}

    active_item = player.get("activeItem", {})
    if not isinstance(active_item, dict):
        active_item = {}

    playback_state = player.get("playbackState", "stopped")
    volume_obj = player.get("volume", {})
    if not isinstance(volume_obj, dict):
        volume_obj = {}

    vol_type = volume_obj.get("type", "db")
    vol_value = volume_obj.get("value", 0)
    try:
        vol_value = float(vol_value)
    except (TypeError, ValueError):
        vol_value = 0.0

    if vol_type == "linear":
        volume_pct = round(vol_value * 100)
    else:
        # dB: 0 = 100%, -100 = 0%
        volume_pct = max(0, min(100, round(vol_value + 100)))

    is_muted = bool(volume_obj.get("isMuted", False))

    columns = active_item.get("columns", [])
    if not isinstance(columns, list):
        columns = []

    title = columns[0] if len(columns) > 0 else ""
    artist = columns[1] if len(columns) > 1 else ""
    duration_raw = columns[2] if len(columns) > 2 else 0
    try:
        duration = float(duration_raw)
    except (TypeError, ValueError):
        duration = 0.0

    playlist_id = str(active_item.get("playlistId", ""))
    track_index = active_item.get("index", -1)
    position = active_item.get("position", 0)

    playing_track = None
    if playlist_id or title:
        playing_track = {
            "id": str(track_index) if track_index >= 0 else "",
            "playlist_id": playlist_id,
            "position": track_index + 1 if track_index >= 0 else None,
            "title": str(title) if title else "Brak aktywnego utworu",
            "artist": str(artist),
            "duration": duration,
            "state": playback_state,
            "raw": active_item,
        }

    playing_playlist = None
    if playlist_id:
        playing_playlist = {
            "id": playlist_id,
            "aimp_id": "",
            "name": f"Playlista {playlist_id}",
            "state": "active",
            "track_count": 0,
            "duration": 0,
            "raw": {},
        }

    return {
        "connected": True,
        "title": str(title) if title else "Brak aktywnego utworu",
        "artist": str(artist),
        "status": str(playback_state),
        "playing": playback_state == "playing",
        "volume": max(0, min(100, volume_pct)),
        "position": float(position) if position else 0,
        "duration": duration,
        "muted": is_muted,
        "playing_track": playing_track,
        "focus_track": None,
        "next_track": None,
        "playing_playlist": playing_playlist,
        "focus_playlist": None,
        "playlist_count": 0,
        "auto_jump": False,
        "repeat": False,
        "shuffle": bool(player.get("playbackMode", 0) in (2, 4)),
        "capabilities": {"focus": False, "mute": True, "playlist_selection": True},
        "raw": raw,
    }


async def foobar_get_playlists() -> list[dict[str, Any]]:
    raw = await proxy_foobar_request("GET", "/api/playlists")
    source = raw if isinstance(raw, dict) else {}
    items = source.get("playlists", [])
    if not isinstance(items, list):
        return []
    result = []
    for item in items:
        if not isinstance(item, dict):
            continue
        result.append({
            "id": str(item.get("id", "")),
            "aimp_id": "",
            "name": str(item.get("title", f"Playlista {item.get('id', '')}")),
            "state": "active" if item.get("isCurrent") else "",
            "track_count": int(item.get("itemCount", 0)),
            "duration": float(item.get("totalTime", 0)),
            "raw": item,
        })
    return result


async def foobar_get_tracks(playlist_id: str) -> list[dict[str, Any]]:
    params = {"columns": "%title%,%artist%,%length_seconds%"}
    raw = await proxy_foobar_request(
        "GET",
        f"/api/playlists/{playlist_id}/items/0:10000",
        params=params,
    )
    source = raw if isinstance(raw, dict) else {}
    playlist_items = source.get("playlistItems", {})
    if not isinstance(playlist_items, dict):
        return []
    items = playlist_items.get("items", [])
    if not isinstance(items, list):
        return []
    tracks = []
    for index, item in enumerate(items):
        if not isinstance(item, dict):
            continue
        columns = item.get("columns", [])
        if not isinstance(columns, list):
            columns = []
        title = columns[0] if len(columns) > 0 else f"Utwor {index + 1}"
        artist = columns[1] if len(columns) > 1 else ""
        duration_raw = columns[2] if len(columns) > 2 else 0
        try:
            duration = float(duration_raw)
        except (TypeError, ValueError):
            duration = 0.0
        tracks.append({
            "id": str(index),
            "playlist_id": playlist_id,
            "position": index + 1,
            "title": str(title),
            "artist": str(artist),
            "duration": duration,
            "state": "",
            "raw": item,
        })
    return tracks


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------

@app.get("/")
async def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/favicon.ico")
async def favicon() -> FileResponse:
    return FileResponse(STATIC_DIR / "icons" / "favicon.ico")


@app.get("/api/app/logo")
async def app_logo() -> Response:
    config = read_config()
    if config is None:
        return Response(status_code=204)
    logo_path = resolve_logo_path(config)
    if logo_path is None:
        return Response(status_code=204)
    return FileResponse(logo_path)


@app.get("/api/app/config")
async def app_config() -> dict[str, Any]:
    config = read_config()
    logo_path = resolve_logo_path(config) if config else None
    return {
        "configured": config is not None,
        "app_full_name": APP_FULL_NAME,
        "app_ui_name": APP_UI_NAME,
        "config": config_for_client(config) if config else config_for_client(AppConfig()),
        "logo_available": logo_path is not None,
        "logo_url": "/api/app/logo" if logo_path is not None else "",
        "platform": platform.system(),
    }


@app.put("/api/app/config")
async def update_app_config(payload: SetupPayload) -> dict[str, Any]:
    current = read_config()
    if "vlc_password" not in payload.model_fields_set and current is not None:
        payload = payload.model_copy(update={"vlc_password": current.vlc_password})
    write_config(payload)
    return {"ok": True, "configured": True, "config": config_for_client(payload)}


@app.post("/api/setup")
async def setup(payload: SetupPayload) -> dict[str, Any]:
    write_config(payload)
    return {"ok": True, "configured": True, "config": config_for_client(payload)}


@app.get("/api/player/status")
async def player_status() -> dict[str, Any]:
    config = require_config()
    try:
        if is_foobar(config):
            raw = await proxy_foobar_request(
                "GET", "/api/player",
                params={"columns": "%title%,%artist%,%length_seconds%"},
            )
            return normalize_foobar_status(raw)
        if is_vlc(config):
            raw = await proxy_vlc_request("/requests/status.json")
            return normalize_vlc_status(raw)
        raw = await proxy_aimp_request("GET", "/api/player/status")
        result = normalize_status(raw)
        result["capabilities"] = {"focus": True, "mute": True, "playlist_selection": True}
        return result
    except HTTPException as exc:
        if exc.status_code == 428:
            raise
        if is_foobar(config):
            player_label = "foobar2000 niedostepny"
        elif is_vlc(config):
            player_label = "VLC niedostepny"
        else:
            player_label = "AIMP niedostepny"
        return {
            "connected": False,
            "title": player_label,
            "artist": "",
            "status": "offline",
            "playing": False,
            "volume": 0,
            "position": 0,
            "duration": 0,
            "muted": False,
            "playing_track": None,
            "focus_track": None,
            "next_track": None,
            "playing_playlist": None,
            "focus_playlist": None,
            "capabilities": {
                "focus": not is_vlc(config) and not is_foobar(config),
                "mute": not is_vlc(config),
                "playlist_selection": not is_vlc(config),
            },
            "error": exc.detail,
        }


@app.post("/api/player/skip/{direction}")
async def player_skip(direction: str) -> dict[str, Any]:
    if direction not in {"next", "prev"}:
        raise HTTPException(status_code=404, detail="Nieznany kierunek przeskoku.")
    config = require_config()
    if is_foobar(config):
        cmd = "next" if direction == "next" else "previous"
        raw = await proxy_foobar_request("POST", f"/api/player/{cmd}")
        return {"ok": True, "direction": direction, "foobar": raw}
    if is_vlc(config):
        raw = await vlc_command("pl_next" if direction == "next" else "pl_previous")
        return {"ok": True, "direction": direction, "vlc": raw}
    focus = await proxy_aimp_request("POST", f"/api/focus/track/{direction}")
    played = await proxy_aimp_request("POST", "/api/focus/play")
    return {"ok": True, "direction": direction, "focus": focus, "aimp": played}


@app.post("/api/player/{command}")
async def player_command(command: str) -> dict[str, Any]:
    allowed = {"play", "pause", "stop", "next", "prev", "mute"}
    if command not in allowed:
        raise HTTPException(status_code=404, detail="Nieznana komenda odtwarzacza.")
    config = require_config()
    if is_foobar(config):
        foobar_map = {
            "play": ("POST", "/api/player/play"),
            "pause": ("POST", "/api/player/pause/toggle"),
            "stop": ("POST", "/api/player/stop"),
            "next": ("POST", "/api/player/next"),
            "prev": ("POST", "/api/player/previous"),
            "mute": ("POST", "/api/player/volume/mute"),
        }
        method, path = foobar_map[command]
        raw = await proxy_foobar_request(method, path)
        return {"ok": True, "command": command, "foobar": raw}
    if is_vlc(config):
        if command == "mute":
            raise HTTPException(status_code=409, detail="VLC HTTP API nie udostepnia bezpiecznego przelacznika wyciszenia.")
        vlc_commands = {"pause": "pl_forcepause", "stop": "pl_stop", "next": "pl_next", "prev": "pl_previous"}
        if command == "play":
            status = await proxy_vlc_request("/requests/status.json")
            state = str(pick(status, "state", default="")).lower() if isinstance(status, dict) else ""
            if state == "paused":
                raw = await vlc_command("pl_forceresume")
            elif state == "stopped":
                raw = await vlc_command("pl_pause")
            else:
                raw = await vlc_command("pl_play")
        else:
            raw = await vlc_command(vlc_commands[command])
        return {"ok": True, "command": command, "vlc": raw}
    raw = await proxy_aimp_request("POST", f"/api/player/{command}")
    return {"ok": True, "command": command, "aimp": raw}


@app.put("/api/player/volume")
async def player_volume(volume: int = Query(..., ge=0, le=100)) -> dict[str, Any]:
    config = require_config()
    if is_foobar(config):
        # beefweb przyjmuje volume w dB (0 = max, -100 = min)
        db_value = volume - 100
        raw = await proxy_foobar_request("POST", "/api/player", json_body={"volume": db_value})
        return {"ok": True, "volume": volume, "foobar": raw}
    if is_vlc(config):
        vlc_volume = round(volume * VLC_NORMAL_VOLUME / 100)
        raw = await vlc_command("volume", vlc_volume)
        return {"ok": True, "volume": volume, "vlc": raw}
    raw = await proxy_aimp_request("PUT", "/api/player/volume", params={"volume": volume})
    return {"ok": True, "volume": volume, "aimp": raw}


@app.get("/api/focus")
async def focus_status() -> dict[str, Any]:
    config = require_config()
    if is_vlc(config) or is_foobar(config):
        raise HTTPException(status_code=409, detail="Ten odtwarzacz nie obsluguje fokusa playlisty.")
    raw = await proxy_aimp_request("GET", "/api/focus")
    source = raw.get("data", raw) if isinstance(raw, dict) else raw
    if not isinstance(source, dict):
        source = {}
    return {
        "ok": True,
        "focus_playlist": normalize_playlist(pick(source, "playlist", "focus_playlist", default=source)),
        "focus_track": normalize_track(pick(source, "track", "focus_track", default=source)),
        "raw": raw,
    }


@app.post("/api/focus/track/{direction}")
async def focus_track(direction: str) -> dict[str, Any]:
    if direction not in {"next", "prev"}:
        raise HTTPException(status_code=404, detail="Nieznany kierunek fokusa.")
    config = require_config()
    if is_vlc(config) or is_foobar(config):
        raise HTTPException(status_code=409, detail="Ten odtwarzacz nie obsluguje fokusa utworu.")
    raw = await proxy_aimp_request("POST", f"/api/focus/track/{direction}")
    return {"ok": True, "direction": direction, "aimp": raw}


@app.post("/api/focus/playlist/{direction}")
async def focus_playlist(direction: str) -> dict[str, Any]:
    if direction not in {"next", "prev"}:
        raise HTTPException(status_code=404, detail="Nieznany kierunek playlisty.")
    config = require_config()
    if is_vlc(config) or is_foobar(config):
        raise HTTPException(status_code=409, detail="Ten odtwarzacz nie obsluguje fokusa playlisty.")
    raw = await proxy_aimp_request("POST", f"/api/focus/playlist/{direction}")
    return {"ok": True, "direction": direction, "aimp": raw}


@app.post("/api/focus/play")
async def focus_play() -> dict[str, Any]:
    config = require_config()
    if is_vlc(config) or is_foobar(config):
        raise HTTPException(status_code=409, detail="Ten odtwarzacz nie obsluguje odtwarzania fokusa.")
    raw = await proxy_aimp_request("POST", "/api/focus/play")
    return {"ok": True, "aimp": raw}


@app.get("/api/playlists")
async def playlists() -> dict[str, Any]:
    config = require_config()
    if is_foobar(config):
        items = await foobar_get_playlists()
        return {"ok": True, "playlists": items, "raw": {}}
    if is_vlc(config):
        tracks, raw = await vlc_playlist_tracks()
        playlist = {"id": VLC_PLAYLIST_ID, "aimp_id": "", "name": "VLC Playlist", "state": "active", "track_count": len(tracks), "duration": 0, "raw": {}}
        return {"ok": True, "playlists": [playlist], "raw": raw}
    raw = await proxy_aimp_request("GET", "/api/playlists")
    return {"ok": True, "playlists": normalize_playlists(raw), "raw": raw}


@app.get("/api/playlists/{playlist_id}")
async def playlist_details(playlist_id: str) -> dict[str, Any]:
    config = require_config()
    if is_foobar(config):
        items = await foobar_get_playlists()
        found = next((p for p in items if p["id"] == playlist_id), items[0] if items else {})
        return {"ok": True, "playlist": found, "raw": {}}
    if is_vlc(config):
        tracks, raw = await vlc_playlist_tracks()
        playlist = {"id": VLC_PLAYLIST_ID, "aimp_id": "", "name": "VLC Playlist", "state": "active", "track_count": len(tracks), "duration": 0, "raw": {}}
        return {"ok": True, "playlist": playlist, "raw": raw}
    raw = await proxy_aimp_request("GET", f"/api/playlists/{playlist_id}")
    return {"ok": True, "playlist": normalize_playlist(raw), "raw": raw}


@app.post("/api/playlists/{playlist_id}/{action}")
async def playlist_action(playlist_id: str, action: str) -> dict[str, Any]:
    if action not in {"play", "resume", "select"}:
        raise HTTPException(status_code=404, detail="Nieznana akcja playlisty.")
    config = require_config()
    if is_foobar(config):
        if action == "select":
            return {"ok": True, "playlist_id": playlist_id, "action": action, "foobar": None}
        raw = await proxy_foobar_request("POST", f"/api/player/play/{playlist_id}/0")
        return {"ok": True, "playlist_id": playlist_id, "action": action, "foobar": raw}
    if is_vlc(config):
        if action == "select":
            return {"ok": True, "playlist_id": VLC_PLAYLIST_ID, "action": action, "vlc": None}
        if action == "play":
            raw = await vlc_command("pl_play")
            return {"ok": True, "playlist_id": VLC_PLAYLIST_ID, "action": action, "vlc": raw}
        raw = await vlc_command("pl_forceresume")
        return {"ok": True, "playlist_id": VLC_PLAYLIST_ID, "action": action, "vlc": raw}
    raw = await proxy_aimp_request("POST", f"/api/playlists/{playlist_id}/{action}")
    return {"ok": True, "playlist_id": playlist_id, "action": action, "aimp": raw}


@app.get("/api/playlists/{playlist_id}/tracks")
async def playlist_tracks(playlist_id: str) -> dict[str, Any]:
    config = require_config()
    if is_foobar(config):
        try:
            tracks = await foobar_get_tracks(playlist_id)
            return {"ok": True, "playlist_id": playlist_id, "tracks": tracks, "raw": {}}
        except HTTPException as exc:
            if exc.status_code == 428:
                raise
            return {"ok": False, "playlist_id": playlist_id, "tracks": [], "error": exc.detail}
    if is_vlc(config):
        try:
            tracks, raw = await vlc_playlist_tracks()
            return {"ok": True, "playlist_id": VLC_PLAYLIST_ID, "tracks": tracks, "raw": raw}
        except HTTPException as exc:
            if exc.status_code == 428:
                raise
            return {"ok": False, "playlist_id": VLC_PLAYLIST_ID, "tracks": [], "error": exc.detail}
    resolved_playlist_id = config.default_playlist_id if playlist_id == "current" else playlist_id
    try:
        raw = await proxy_aimp_request("GET", f"/api/playlists/{resolved_playlist_id}/tracks")
        return {"ok": True, "playlist_id": resolved_playlist_id, "tracks": normalize_tracks(raw), "raw": raw}
    except HTTPException as exc:
        if exc.status_code == 428:
            raise
        return {"ok": False, "playlist_id": resolved_playlist_id, "tracks": [], "error": exc.detail}


@app.post("/api/playlists/{playlist_id}/tracks/{track_id}/{action}")
async def playlist_track_action(playlist_id: str, track_id: str, action: str) -> dict[str, Any]:
    if action not in {"play", "select"}:
        raise HTTPException(status_code=404, detail="Nieznana akcja utworu.")
    config = require_config()
    if is_foobar(config):
        if action == "select":
            raise HTTPException(status_code=409, detail="foobar2000 nie obsluguje wyboru fokusa utworu.")
        raw = await proxy_foobar_request("POST", f"/api/player/play/{playlist_id}/{track_id}")
        return {"ok": True, "playlist_id": playlist_id, "track_id": track_id, "action": action, "foobar": raw}
    if is_vlc(config):
        if action == "select":
            raise HTTPException(status_code=409, detail="VLC nie obsluguje wyboru fokusa utworu.")
        raw = await proxy_vlc_request("/requests/status.json", params={"command": "pl_play", "id": track_id})
        return {"ok": True, "playlist_id": VLC_PLAYLIST_ID, "track_id": track_id, "action": action, "vlc": raw}
    raw = await proxy_aimp_request("POST", f"/api/playlists/{playlist_id}/tracks/{track_id}/{action}")
    return {"ok": True, "playlist_id": playlist_id, "track_id": track_id, "action": action, "aimp": raw}


@app.post("/api/tracks/{track_id}/play")
async def play_track(track_id: str, playlist_id: str = Query("current")) -> dict[str, Any]:
    config = require_config()
    if is_foobar(config):
        raw = await proxy_foobar_request("POST", f"/api/player/play/{playlist_id}/{track_id}")
        return {"ok": True, "playlist_id": playlist_id, "track_id": track_id, "action": "play", "foobar": raw}
    if is_vlc(config):
        raw = await proxy_vlc_request("/requests/status.json", params={"command": "pl_play", "id": track_id})
        return {"ok": True, "playlist_id": VLC_PLAYLIST_ID, "track_id": track_id, "action": "play", "vlc": raw}
    resolved_playlist_id = config.default_playlist_id if playlist_id == "current" else playlist_id
    raw = await proxy_aimp_request("POST", f"/api/playlists/{resolved_playlist_id}/tracks/{track_id}/play")
    return {"ok": True, "playlist_id": resolved_playlist_id, "track_id": track_id, "action": "play", "aimp": raw}


if __name__ == "__main__":
    import multiprocessing
    multiprocessing.freeze_support()
    clear_console()
    import uvicorn
    print(f"{APP_FULL_NAME} starting on http://0.0.0.0:5000")
    print(f"Config file: {CONFIG_PATH}")
    uvicorn.run(app, host="0.0.0.0", port=5000, reload=False)
