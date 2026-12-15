"""BLE coordinator for the Govee TV Backlight 3 Lite (H6097)."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Iterable, Sequence
from datetime import timedelta
from time import monotonic
from typing import TYPE_CHECKING, Any

from bleak.exc import BleakError
from bleak_retry_connector import (
    BleakAbortedError,
    BleakClientWithServiceCache,
    BleakConnectionError,
    BleakNotFoundError,
    establish_connection,
)

if TYPE_CHECKING:
    from bleak import BleakClient

from homeassistant.components import bluetooth
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.helpers.network import get_url

from .const import (
    COMMAND_PACING_DELAY,
    CONNECTION_MODE_ON_DEMAND,
    CONNECTION_MODE_PERSISTENT,
    DOMAIN,
    GOVEE_NOTIFY_UUID,
    GOVEE_WRITE_UUID,
    H6097_NUM_SEGMENTS,
    HANDSHAKE_TIMEOUT,
    HEARTBEAT_INTERVAL,
    MAX_RECONNECT_INTERVAL,
    MEDIA_ART_BOOST_DEFAULT,
    MEDIA_ART_SPEED_DEFAULT,
    MEDIA_ART_STYLE_DEFAULT,
    MEDIA_ART_TRANSITION_DEFAULT,
    ON_DEMAND_IDLE_TIMEOUT,
    RECONNECT_INTERVAL,
)
from .govee.crypto import (
    PROTO_READ,
    encrypt_command,
    make_hs1_frame,
    make_hs2_frame,
    parse_hs1_response,
)
from .govee.dynamic_scene import (
    CUSTOM_DYNAMIC_SCENE_ID,
    DynamicStyle,
    cmd_custom_dynamic_scene,
)
from .govee.kelvin import clamp_kelvin, kelvin_to_rgb
from .govee.palette import (
    boost_color_for_led,
    extract_palette_from_image,
    interpolate_palette,
)
from .govee.protocol import (
    NotificationType,
    cmd_all_segments_brightness,
    cmd_black_border_remove,
    cmd_black_screen,
    cmd_brightness,
    cmd_color_rgb,
    cmd_color_rgb_frames,
    cmd_color_temp,
    cmd_color_temp_frames,
    cmd_gradual,
    cmd_keepalive,
    cmd_music_mode,
    cmd_power,
    cmd_power_memory,
    cmd_query_black_border_remove,
    cmd_query_black_screen,
    cmd_query_brightness,
    cmd_query_gradual,
    cmd_query_mode,
    cmd_query_power,
    cmd_query_power_memory,
    cmd_query_side_relative_brightness,
    cmd_query_video_whole_brightness,
    cmd_query_white_balance,
    cmd_scene,
    cmd_scene_frames,
    cmd_segment_brightness,
    cmd_side_relative_brightness,
    cmd_video_mode,
    cmd_video_whole_brightness,
    cmd_white_balance,
    parse_notification,
)
from .govee.state import (
    GoveeH6097State,
    MusicEffect,
    OperatingMode,
    PowerOnMemory,
    StateUpdate,
    VideoArea,
    VideoContent,
)

_LOGGER = logging.getLogger(__name__)


class GoveeH6097Coordinator:
    """Manages BLE connectivity, session encryption, and state for one H6097."""

    def __init__(
        self,
        hass: HomeAssistant,
        address: str,
        connection_mode: str,
        *,
        media_player_entity_id: str | None = None,
        media_art_style: str = MEDIA_ART_STYLE_DEFAULT,
        media_art_speed: int = MEDIA_ART_SPEED_DEFAULT,
        media_art_color_boost: bool = MEDIA_ART_BOOST_DEFAULT,
        media_art_transition: bool = MEDIA_ART_TRANSITION_DEFAULT,
    ) -> None:
        self._hass = hass
        self.address = address
        self.connection_mode = connection_mode
        self.state = GoveeH6097State()

        self.media_player_entity_id: str | None = media_player_entity_id or None
        try:
            self.media_art_style: DynamicStyle = DynamicStyle(media_art_style)
        except ValueError:
            self.media_art_style = DynamicStyle.AURORA
        self.media_art_speed: int = max(1, min(100, int(media_art_speed)))
        self.media_art_color_boost: bool = bool(media_art_color_boost)
        self.media_art_transition: bool = bool(media_art_transition)
        self._last_official_scene_id: int = 215

        self._client: BleakClient | None = None
        self._session_key: bytes | None = None
        self._listeners: list[Callable[[], None]] = []

        self._heartbeat_unsub: Callable[[], None] | None = None
        self._media_track_unsub: Callable[[], None] | None = None
        self._media_sync_task: asyncio.Task[None] | None = None
        self._last_art_signature: str | None = None
        self.last_extracted_colors: list[str] = []
        self._reconnect_task: asyncio.Task[None] | None = None
        self._connect_lock = asyncio.Lock()
        self._write_lock = asyncio.Lock()
        self._shutdown = False
        self._reconnect_attempt = 0
        self._od_idle_timer: asyncio.TimerHandle | None = None
        self._last_cmd_sent_at: float = 0.0

    @property
    def _repair_issue_id(self) -> str:
        clean = self.address.lower().replace(":", "_").replace("-", "_")
        return f"unreachable_{clean}"

    @property
    def available(self) -> bool:
        if self.connection_mode == CONNECTION_MODE_ON_DEMAND:
            return True
        return self._session_key is not None

    @property
    def is_connected(self) -> bool:
        return bool(self._client and self._client.is_connected)

    @property
    def has_session_key(self) -> bool:
        return self._session_key is not None

    @property
    def reconnect_attempt(self) -> int:
        return self._reconnect_attempt

    @property
    def media_art_sync_enabled(self) -> bool:
        """Return True when OperatingMode.MEDIA_ART is active."""
        return self.state.mode == OperatingMode.MEDIA_ART

    def register_update_callback(self, cb: Callable[[], None]) -> Callable[[], None]:
        """Register an entity state callback and return an unsubscribe function."""
        self._listeners.append(cb)

        def _remove() -> None:
            try:
                self._listeners.remove(cb)
            except ValueError:
                pass

        return _remove

    # ── Lifecycle ──────────────────────────────────────────────────────────────

    async def async_start(self) -> None:
        self._shutdown = False
        if self.connection_mode == CONNECTION_MODE_PERSISTENT:
            self._hass.async_create_task(self._async_connect())
        self._refresh_media_art_listener()

    async def async_stop(self) -> None:
        self._shutdown = True
        self._cancel_heartbeat()
        self._cancel_od_idle_timer()
        self._cancel_media_art_listener()
        if self._media_sync_task and not self._media_sync_task.done():
            self._media_sync_task.cancel()
        if self._reconnect_task and not self._reconnect_task.done():
            self._reconnect_task.cancel()
        await self._async_disconnect()

    async def async_set_connection_mode(self, mode: str) -> None:
        if mode == self.connection_mode:
            return
        _LOGGER.info(
            "[%s] Switching connection mode: %s -> %s",
            self.address,
            self.connection_mode,
            mode,
        )
        self._cancel_heartbeat()
        self._cancel_od_idle_timer()
        await self._async_disconnect()
        self.connection_mode = mode
        if mode == CONNECTION_MODE_PERSISTENT:
            self._hass.async_create_task(self._async_connect())

    # ── High-level command API ─────────────────────────────────────────────────

    async def async_set_power(self, on: bool) -> bool:
        if await self._send_command(cmd_power(on), label="POWER_ON" if on else "POWER_OFF"):
            self.state.is_on = on
            self._notify_listeners()
            if on and self.media_art_sync_enabled and self.media_player_entity_id:
                mp_state = self._hass.states.get(self.media_player_entity_id)
                if mp_state and mp_state.state == "playing":
                    self._schedule_media_art_sync(force=False)
            return True
        return False

    async def async_set_brightness(self, level: int) -> bool:
        clamped = max(1, min(100, int(level)))
        if await self._send_command(cmd_brightness(clamped), label=f"BRIGHTNESS({clamped})"):
            self.state.brightness = clamped
            self._notify_listeners()
            return True
        return False

    async def async_set_rgb(self, r: int, g: int, b: int) -> bool:
        rgb = (max(0, min(255, int(r))), max(0, min(255, int(g))), max(0, min(255, int(b))))
        frames = cmd_color_rgb_frames(*rgb)
        ok = True
        for idx, frame in enumerate(frames):
            if not await self._send_command(frame, label=f"RGB{rgb}[{idx + 1}/{len(frames)}]"):
                ok = False
                break
        if ok:
            self._exit_media_art_mode()
            self.state.mode = OperatingMode.COLOR
            self.state.rgb = rgb
            self.state.color_temp_kelvin = None
            self.state.scene_id = None
            for seg in self.state.segments:
                seg.rgb = rgb
                seg.color_temp_kelvin = None
            self._notify_listeners()
            return True
        return False

    async def async_set_color_temp(self, kelvin: int) -> bool:
        k = clamp_kelvin(kelvin)
        approx_rgb = kelvin_to_rgb(k)
        frames = cmd_color_temp_frames(k)
        ok = True
        for idx, frame in enumerate(frames):
            if not await self._send_command(frame, label=f"KELVIN({k})[{idx + 1}/{len(frames)}]"):
                ok = False
                break
        if ok:
            self._exit_media_art_mode()
            self.state.mode = OperatingMode.COLOR
            self.state.color_temp_kelvin = k
            self.state.rgb = approx_rgb
            self.state.scene_id = None
            for seg in self.state.segments:
                seg.color_temp_kelvin = k
                seg.rgb = approx_rgb
            self._notify_listeners()
            return True
        return False

    async def async_set_segment_rgb(
        self,
        segments: Iterable[int],
        r: int,
        g: int,
        b: int,
    ) -> bool:
        seg_list = [s for s in segments if 0 <= s < H6097_NUM_SEGMENTS]
        if not seg_list:
            return False
        rgb = (max(0, min(255, int(r))), max(0, min(255, int(g))), max(0, min(255, int(b))))
        frames = cmd_color_rgb_frames(*rgb, segments=seg_list)
        ok = True
        for idx, frame in enumerate(frames):
            if not await self._send_command(
                frame, label=f"SEG_RGB({seg_list},{rgb})[{idx + 1}/{len(frames)}]"
            ):
                ok = False
                break
        if ok:
            self._exit_media_art_mode()
            self.state.mode = OperatingMode.COLOR
            self.state.scene_id = None
            for idx in seg_list:
                self.state.segments[idx].rgb = rgb
                self.state.segments[idx].color_temp_kelvin = None
            self._notify_listeners()
            return True
        return False

    async def async_set_segment_color_temp(
        self,
        segments: Iterable[int],
        kelvin: int,
    ) -> bool:
        seg_list = [s for s in segments if 0 <= s < H6097_NUM_SEGMENTS]
        if not seg_list:
            return False
        k = clamp_kelvin(kelvin)
        approx_rgb = kelvin_to_rgb(k)
        frames = cmd_color_temp_frames(k, segments=seg_list)
        ok = True
        for idx, frame in enumerate(frames):
            if not await self._send_command(
                frame, label=f"SEG_KELVIN({seg_list},{k})[{idx + 1}/{len(frames)}]"
            ):
                ok = False
                break
        if ok:
            self._exit_media_art_mode()
            self.state.mode = OperatingMode.COLOR
            self.state.scene_id = None
            for idx in seg_list:
                self.state.segments[idx].color_temp_kelvin = k
                self.state.segments[idx].rgb = approx_rgb
            self._notify_listeners()
            return True
        return False

    async def async_set_segment_brightness(
        self,
        segments: Iterable[int],
        brightness: int,
    ) -> bool:
        seg_list = [s for s in segments if 0 <= s < H6097_NUM_SEGMENTS]
        if not seg_list:
            return False
        val = max(0, min(100, int(brightness)))
        if await self._send_command(
            cmd_segment_brightness(val, segments=seg_list),
            label=f"SEG_BRIGHT({seg_list},{val})",
        ):
            self._exit_media_art_mode()
            self.state.mode = OperatingMode.COLOR
            for idx in seg_list:
                self.state.segments[idx].brightness = val
            self._notify_listeners()
            return True
        return False

    async def async_set_all_segments_brightness(self, levels: list[int]) -> bool:
        clamped = [max(0, min(100, int(v))) for v in levels[:H6097_NUM_SEGMENTS]]
        if await self._send_command(
            cmd_all_segments_brightness(clamped),
            label="ALL_SEG_BRIGHT",
        ):
            self._exit_media_art_mode()
            self.state.mode = OperatingMode.COLOR
            for idx, val in enumerate(clamped):
                self.state.segments[idx].brightness = val
            self._notify_listeners()
            return True
        return False

    async def async_set_scene(self, scene_id: int) -> bool:
        frames = cmd_scene_frames(scene_id)
        ok = True
        for idx, frame in enumerate(frames):
            # Give the H6097 a moment after the final 0xA3 packet before 33 05 04
            if len(frames) > 1 and idx == len(frames) - 1:
                await asyncio.sleep(0.08)
            label = f"SCENE({scene_id})[{idx + 1}/{len(frames)}]"
            if not await self._send_command(frame, label=label):
                ok = False
                break
        if ok:
            self._exit_media_art_mode()
            self.state.mode = OperatingMode.SCENE
            self.state.scene_id = scene_id
            if scene_id != CUSTOM_DYNAMIC_SCENE_ID:
                self._last_official_scene_id = scene_id
            self._notify_listeners()
            return True
        return False

    # ── Dynamic album-art / custom palette sync ────────────────────────────────

    async def _async_fade_brightness(self, start: int, end: int) -> None:
        """Send a quick 3-step brightness ramp without altering tracked state."""
        if start == end:
            return
        steps = [
            round(start + (end - start) * 0.40),
            round(start + (end - start) * 0.78),
            end,
        ]
        prev = start
        for lvl in steps:
            clamped = max(1, min(100, lvl))
            if clamped == prev:
                continue
            prev = clamped
            await self._send_command(cmd_brightness(clamped), label=f"FADE({clamped})")

    async def async_set_dynamic_palette(
        self,
        colors: Sequence[tuple[int, int, int]],
        *,
        style: DynamicStyle | None = None,
        speed: int | None = None,
        color_boost: bool | None = None,
        transition: bool | None = None,
        as_media_art: bool = False,
    ) -> bool:
        """Apply a custom RGB palette as an animated 0xA3 scene or 14-segment gradient."""
        if not colors:
            return False
        keep_media_art = as_media_art or self.state.mode == OperatingMode.MEDIA_ART
        chosen_style = style if style is not None else self.media_art_style
        chosen_speed = (
            max(1, min(100, int(speed))) if speed is not None else self.media_art_speed
        )
        use_boost = (
            color_boost if color_boost is not None else self.media_art_color_boost
        )
        use_transition = (
            transition if transition is not None else self.media_art_transition
        )

        final_colors = (
            [boost_color_for_led(c) for c in colors] if use_boost else list(colors)
        )
        self.last_extracted_colors = [
            f"#{r:02x}{g:02x}{b:02x}" for r, g, b in final_colors
        ]

        if chosen_style == DynamicStyle.STATIC:
            seg_colors = interpolate_palette(final_colors, H6097_NUM_SEGMENTS)
            grouped: dict[tuple[int, int, int], list[int]] = {}
            for idx, rgb in enumerate(seg_colors):
                grouped.setdefault(rgb, []).append(idx)
            ok = True
            for rgb, seg_indices in grouped.items():
                for f_idx, frame in enumerate(
                    cmd_color_rgb_frames(*rgb, segments=seg_indices)
                ):
                    if not await self._send_command(
                        frame, label=f"ART_STATIC({seg_indices},{rgb})[{f_idx + 1}]"
                    ):
                        ok = False
                        break
                if not ok:
                    break
            if ok:
                self.state.mode = (
                    OperatingMode.MEDIA_ART if keep_media_art else OperatingMode.COLOR
                )
                self.state.scene_id = None
                self.state.rgb = final_colors[0]
                self.state.color_temp_kelvin = None
                for idx, rgb in enumerate(seg_colors):
                    self.state.segments[idx].rgb = rgb
                    self.state.segments[idx].color_temp_kelvin = None
                self._notify_listeners()
                return True
            return False

        frames = cmd_custom_dynamic_scene(
            final_colors,
            style=chosen_style,
            speed=chosen_speed,
            scene_id=CUSTOM_DYNAMIC_SCENE_ID,
        )

        orig_brightness = self.state.brightness
        dip_floor = max(3, round(orig_brightness * 0.08))
        do_dip = use_transition and self.state.is_on and orig_brightness > 15
        ok = True

        if do_dip:
            await self._async_fade_brightness(orig_brightness, dip_floor)

        try:
            for idx, frame in enumerate(frames):
                if len(frames) > 1 and idx == len(frames) - 1:
                    await asyncio.sleep(0.08)
                label = f"ART_{chosen_style.value.upper()}[{idx + 1}/{len(frames)}]"
                if not await self._send_command(frame, label=label):
                    ok = False
                    break
        finally:
            if do_dip:
                await self._async_fade_brightness(dip_floor, orig_brightness)

        if ok:
            self.state.mode = (
                OperatingMode.MEDIA_ART if keep_media_art else OperatingMode.SCENE
            )
            self.state.scene_id = CUSTOM_DYNAMIC_SCENE_ID
            self._notify_listeners()
            return True
        return False

    async def async_sync_from_media_player(
        self,
        entity_id: str | None = None,
        *,
        style: DynamicStyle | None = None,
        speed: int | None = None,
        color_boost: bool | None = None,
        transition: bool | None = None,
        num_colors: int = 5,
        force: bool = False,
        power_on_if_off: bool = False,
    ) -> bool:
        """Fetch album art from a HA media_player and push a matching palette."""
        target = entity_id or self.media_player_entity_id
        if not target:
            _LOGGER.warning("[%s] Media art sync skipped: no media_player configured", self.address)
            return False

        mp_state = self._hass.states.get(target)
        if mp_state is None:
            _LOGGER.debug("[%s] Media player %s not found", self.address, target)
            return False

        art_sig = mp_state.attributes.get("entity_picture")
        if not art_sig:
            _LOGGER.debug("[%s] Media player %s has no entity_picture", self.address, target)
            return False

        use_boost = (
            color_boost if color_boost is not None else self.media_art_color_boost
        )
        cache_key = (
            f"{target}|{art_sig}|{(style or self.media_art_style).value}|"
            f"{speed or self.media_art_speed}|{num_colors}|{use_boost}"
        )
        if not force and cache_key == self._last_art_signature:
            return True

        if not self.state.is_on:
            if power_on_if_off:
                await self.async_set_power(True)
            else:
                _LOGGER.debug("[%s] Skipping background media art sync while light is off", self.address)
                return False

        image_bytes = await self._async_fetch_media_art(target, str(art_sig))
        if not image_bytes:
            _LOGGER.debug("[%s] No artwork bytes returned for %s", self.address, target)
            return False

        try:
            colors = await self._hass.async_add_executor_job(
                extract_palette_from_image, image_bytes, num_colors
            )
        except Exception as exc:  # noqa: BLE001
            _LOGGER.warning("[%s] Palette extraction failed for %s: %s", self.address, target, exc)
            return False

        _LOGGER.debug(
            "[%s] Extracted %d raw colors from %s (boost=%s): %s",
            self.address,
            len(colors),
            target,
            use_boost,
            colors,
        )
        ok = await self.async_set_dynamic_palette(
            colors,
            style=style,
            speed=speed,
            color_boost=use_boost,
            transition=transition,
            as_media_art=self.state.mode == OperatingMode.MEDIA_ART,
        )
        if ok:
            self._last_art_signature = cache_key
        return ok

    async def _async_fetch_media_art(
        self, entity_id: str, entity_picture: str
    ) -> bytes | None:
        """Fetch raw cover-art bytes from a HA media_player entity."""
        # 1. Preferred: call MediaPlayerEntity.async_get_media_image() directly in-memory
        component = self._hass.data.get("entity_components", {}).get("media_player")
        if component is None:
            component = self._hass.data.get("media_player")
        entity = (
            component.get_entity(entity_id)
            if component is not None and hasattr(component, "get_entity")
            else None
        )
        if entity is not None and hasattr(entity, "async_get_media_image"):
            try:
                content, _mime = await entity.async_get_media_image()
                if content:
                    return bytes(content)
            except Exception as exc:  # noqa: BLE001
                _LOGGER.debug(
                    "[%s] async_get_media_image failed for %s: %s",
                    self.address,
                    entity_id,
                    exc,
                )

        # 2. Fallback: fetch entity_picture URL via HA's aiohttp client session
        url = entity_picture
        if url.startswith("/"):
            try:
                base_url = get_url(self._hass, prefer_external=False)
                url = f"{base_url.rstrip('/')}{url}"
            except Exception as exc:  # noqa: BLE001
                _LOGGER.debug("[%s] Could not resolve internal HA URL: %s", self.address, exc)
                return None
        try:
            session = async_get_clientsession(self._hass)
            async with session.get(url, timeout=10) as resp:
                if resp.status == 200:
                    return await resp.read()
                _LOGGER.debug(
                    "[%s] Artwork HTTP %s for %s", self.address, resp.status, entity_id
                )
        except Exception as exc:  # noqa: BLE001
            _LOGGER.debug(
                "[%s] Artwork HTTP fetch failed for %s: %s", self.address, entity_id, exc
            )
        return None

    def _exit_media_art_mode(self) -> None:
        """Stop listening for media-player track changes and cancel pending syncs."""
        self._cancel_media_art_listener()
        if self._media_sync_task and not self._media_sync_task.done():
            self._media_sync_task.cancel()
        self._last_art_signature = None

    def restore_media_art_mode(self) -> None:
        """Restore OperatingMode.MEDIA_ART on HA startup if a media_player is configured."""
        if not self.media_player_entity_id:
            return
        self.state.mode = OperatingMode.MEDIA_ART
        self._refresh_media_art_listener()
        self._notify_listeners()

    async def async_set_media_art_boost(self, enabled: bool) -> None:
        self.media_art_color_boost = bool(enabled)
        self._last_art_signature = None
        self._notify_listeners()
        if self.media_art_sync_enabled and self.media_player_entity_id:
            mp_state = self._hass.states.get(self.media_player_entity_id)
            if mp_state and mp_state.state == "playing":
                self._schedule_media_art_sync(force=True)

    async def async_set_media_art_transition(self, enabled: bool) -> None:
        self.media_art_transition = bool(enabled)
        self._notify_listeners()

    async def async_configure_media_art(
        self,
        *,
        entity_id: str | None,
        style: str,
        speed: int,
        color_boost: bool | None = None,
        transition: bool | None = None,
    ) -> None:
        self.media_player_entity_id = entity_id or None
        try:
            self.media_art_style = DynamicStyle(style)
        except ValueError:
            self.media_art_style = DynamicStyle.AURORA
        self.media_art_speed = max(1, min(100, int(speed)))
        if color_boost is not None:
            self.media_art_color_boost = bool(color_boost)
        if transition is not None:
            self.media_art_transition = bool(transition)
        self._last_art_signature = None

        if self.state.mode == OperatingMode.MEDIA_ART and not self.media_player_entity_id:
            self._exit_media_art_mode()
            self.state.mode = OperatingMode.COLOR
            self._notify_listeners()
            return

        self._refresh_media_art_listener()
        self._notify_listeners()

        if self.media_art_sync_enabled and self.media_player_entity_id:
            mp_state = self._hass.states.get(self.media_player_entity_id)
            if mp_state and mp_state.state == "playing":
                self._schedule_media_art_sync(force=True)

    def _cancel_media_art_listener(self) -> None:
        if self._media_track_unsub is not None:
            self._media_track_unsub()
            self._media_track_unsub = None

    def _refresh_media_art_listener(self) -> None:
        self._cancel_media_art_listener()
        if (
            not self._shutdown
            and self.media_art_sync_enabled
            and self.media_player_entity_id
        ):
            self._media_track_unsub = async_track_state_change_event(
                self._hass,
                [self.media_player_entity_id],
                self._on_media_player_event,
            )

    @callback
    def _on_media_player_event(self, event: Event) -> None:
        new_state = event.data.get("new_state")
        if new_state is None or new_state.state != "playing":
            return
        if not new_state.attributes.get("entity_picture"):
            return
        self._schedule_media_art_sync(force=False)

    @callback
    def _schedule_media_art_sync(self, *, force: bool = False) -> None:
        if self._media_sync_task and not self._media_sync_task.done():
            self._media_sync_task.cancel()

        async def _run() -> None:
            # Tiny debounce so rapid metadata/art updates settle into one BLE upload
            await asyncio.sleep(0.35)
            await self.async_sync_from_media_player(force=force, power_on_if_off=False)

        self._media_sync_task = self._hass.async_create_task(_run())

    async def async_set_video_mode(
        self,
        *,
        area: VideoArea | None = None,
        content: VideoContent | None = None,
        saturation: int | None = None,
        sound_effects: bool | None = None,
        sound_sensitivity: int | None = None,
    ) -> bool:
        v = self.state.video
        new_area = area if area is not None else v.area
        new_content = content if content is not None else v.content
        new_sat = (
            max(1, min(100, int(saturation)))
            if saturation is not None
            else v.saturation
        )
        new_sound = sound_effects if sound_effects is not None else v.sound_effects
        new_ssens = (
            max(0, min(100, int(sound_sensitivity)))
            if sound_sensitivity is not None
            else v.sound_sensitivity
        )
        frame = cmd_video_mode(
            area=new_area,
            content=new_content,
            saturation=new_sat,
            sound_effects=new_sound,
            sound_sensitivity=new_ssens,
        )
        if await self._send_command(frame, label="VIDEO_MODE"):
            self._exit_media_art_mode()
            self.state.mode = OperatingMode.VIDEO
            self.state.scene_id = None
            v.area = new_area
            v.content = new_content
            v.saturation = new_sat
            v.sound_effects = new_sound
            v.sound_sensitivity = new_ssens
            self._notify_listeners()
            return True
        return False

    async def async_set_video_whole_brightness(self, brightness: int) -> bool:
        val = max(1, min(100, int(brightness)))
        if await self._send_command(
            cmd_video_whole_brightness(val), label=f"VIDEO_REL_BRIGHT({val})"
        ):
            self.state.video.whole_relative_brightness = val
            self._notify_listeners()
            return True
        return False

    async def async_set_white_balance(self, progress: int) -> bool:
        val = max(0, min(100, int(progress)))
        if await self._send_command(cmd_white_balance(val), label=f"WHITE_BALANCE({val})"):
            self.state.video.white_balance = val
            self._notify_listeners()
            return True
        return False

    async def async_set_black_border_remove(self, enabled: bool) -> bool:
        if await self._send_command(
            cmd_black_border_remove(enabled), label=f"BLACK_BORDER({enabled})"
        ):
            self.state.video.black_border_remove = enabled
            self._notify_listeners()
            return True
        return False

    async def async_set_blank_screen_detect(self, enabled: bool) -> bool:
        bs = self.state.video.blank_screen
        if await self._send_command(
            cmd_black_screen(
                enabled,
                mode=bs.mode,
                delay_seconds=bs.delay_seconds,
                threshold=bs.threshold,
            ),
            label=f"BLANK_SCREEN({enabled})",
        ):
            bs.enabled = enabled
            self._notify_listeners()
            return True
        return False

    async def async_set_side_brightness(
        self,
        *,
        left: int | None = None,
        top: int | None = None,
        right: int | None = None,
        bottom: int | None = None,
    ) -> bool:
        sb = self.state.video.side_brightness
        nl = max(1, min(100, int(left))) if left is not None else sb.left
        nt = max(1, min(100, int(top))) if top is not None else sb.top
        nr = max(1, min(100, int(right))) if right is not None else sb.right
        nb = max(1, min(100, int(bottom))) if bottom is not None else sb.bottom
        if await self._send_command(
            cmd_side_relative_brightness(nl, nt, nr, nb),
            label=f"SIDE_BRIGHT({nl},{nt},{nr},{nb})",
        ):
            sb.left, sb.top, sb.right, sb.bottom = nl, nt, nr, nb
            self._notify_listeners()
            return True
        return False

    async def async_set_music_mode(
        self,
        *,
        effect: MusicEffect | None = None,
        sensitivity: int | None = None,
        dynamic: bool | None = None,
        auto_color: bool | None = None,
        rgb: tuple[int, int, int] | None = None,
    ) -> bool:
        m = self.state.music
        ne = effect if effect is not None else m.effect
        ns = max(0, min(99, int(sensitivity))) if sensitivity is not None else m.sensitivity
        nd = dynamic if dynamic is not None else m.dynamic
        na = auto_color if auto_color is not None else m.auto_color
        nr = rgb if rgb is not None else m.rgb
        frame = cmd_music_mode(
            effect=ne, sensitivity=ns, dynamic=nd, auto_color=na, rgb=nr
        )
        if await self._send_command(frame, label=f"MUSIC({ne.value},{ns})"):
            self._exit_media_art_mode()
            self.state.mode = OperatingMode.MUSIC
            self.state.scene_id = None
            m.effect, m.sensitivity, m.dynamic, m.auto_color, m.rgb = ne, ns, nd, na, nr
            self._notify_listeners()
            return True
        return False

    async def async_set_gradual(self, enabled: bool) -> bool:
        if await self._send_command(cmd_gradual(enabled), label=f"GRADUAL({enabled})"):
            self.state.gradual_transition = enabled
            self._notify_listeners()
            return True
        return False

    async def async_set_power_memory(self, mode: PowerOnMemory) -> bool:
        if await self._send_command(
            cmd_power_memory(mode), label=f"POWER_MEMORY({mode.value})"
        ):
            self.state.power_on_memory = mode
            self._notify_listeners()
            return True
        return False

    async def async_set_operating_mode(self, mode: OperatingMode) -> bool:
        if mode == OperatingMode.MEDIA_ART:
            if not self.media_player_entity_id:
                raise HomeAssistantError(
                    "Select a media player in Govee H6097 Configure options before enabling Media Art mode."
                )
            self.state.mode = OperatingMode.MEDIA_ART
            self._last_art_signature = None
            self._refresh_media_art_listener()
            self._notify_listeners()
            mp_state = self._hass.states.get(self.media_player_entity_id)
            if (
                self.state.is_on
                and mp_state is not None
                and mp_state.state in ("playing", "paused")
                and mp_state.attributes.get("entity_picture")
            ):
                await self.async_sync_from_media_player(
                    force=True, power_on_if_off=False
                )
            return True
        if mode == OperatingMode.COLOR:
            if self.state.color_temp_kelvin is not None:
                return await self.async_set_color_temp(self.state.color_temp_kelvin)
            return await self.async_set_rgb(*self.state.rgb)
        if mode == OperatingMode.VIDEO:
            return await self.async_set_video_mode()
        if mode == OperatingMode.MUSIC:
            return await self.async_set_music_mode()
        if mode == OperatingMode.SCENE:
            target_scene = (
                self.state.scene_id
                if self.state.scene_id is not None
                and self.state.scene_id != CUSTOM_DYNAMIC_SCENE_ID
                else self._last_official_scene_id
            )
            return await self.async_set_scene(target_scene)
        return False

    # ── BLE connection & handshake ─────────────────────────────────────────────

    async def _async_connect(self) -> bool:
        async with self._connect_lock:
            if self._client and self._client.is_connected and self._session_key:
                return True

            ble_device = bluetooth.async_ble_device_from_address(
                self._hass, self.address, connectable=True
            )
            if ble_device is None:
                _LOGGER.debug("[%s] Device not in Bluetooth cache yet", self.address)
                if self.connection_mode == CONNECTION_MODE_PERSISTENT:
                    self._schedule_reconnect()
                return False

            try:
                client = await establish_connection(
                    client_class=BleakClientWithServiceCache,
                    device=ble_device,
                    name=self.address,
                    disconnected_callback=self._on_disconnected,
                    max_attempts=3,
                )
            except (BleakAbortedError, BleakConnectionError, BleakNotFoundError) as exc:
                _LOGGER.warning("[%s] Connection failed: %s", self.address, exc)
                if self.connection_mode == CONNECTION_MODE_PERSISTENT:
                    self._schedule_reconnect()
                return False
            except BleakError as exc:
                _LOGGER.error("[%s] Unexpected BLE error: %s", self.address, exc)
                if self.connection_mode == CONNECTION_MODE_PERSISTENT:
                    self._schedule_reconnect()
                return False

            self._client = client
            session_key = await self._perform_handshake(client)
            if session_key is None:
                _LOGGER.error("[%s] Handshake failed", self.address)
                await client.disconnect()
                self._client = None
                if self.connection_mode == CONNECTION_MODE_PERSISTENT:
                    self._schedule_reconnect()
                return False

            self._session_key = session_key
            try:
                await client.start_notify(GOVEE_NOTIFY_UUID, self._on_notification)
            except BleakError as exc:
                _LOGGER.warning(
                    "[%s] Could not subscribe to notifications: %s", self.address, exc
                )

            if self.connection_mode == CONNECTION_MODE_PERSISTENT:
                self._start_heartbeat()

            self._reconnect_attempt = 0
            ir.async_delete_issue(self._hass, DOMAIN, self._repair_issue_id)
            _LOGGER.info("[%s] Connected and handshake complete", self.address)

            # Query live device state in persistent mode
            if self.connection_mode == CONNECTION_MODE_PERSISTENT:
                self._hass.async_create_task(self._async_query_initial_state())

            self._notify_listeners()
            return True

    async def _async_query_initial_state(self) -> None:
        """Send 0xAA read queries after connecting to synchronize HA with hardware."""
        queries = [
            (cmd_query_power(), "QUERY_POWER"),
            (cmd_query_brightness(), "QUERY_BRIGHTNESS"),
            (cmd_query_mode(), "QUERY_MODE"),
            (cmd_query_gradual(), "QUERY_GRADUAL"),
            (cmd_query_power_memory(), "QUERY_POWER_MEMORY"),
            (cmd_query_video_whole_brightness(), "QUERY_VIDEO_BRIGHT"),
            (cmd_query_white_balance(), "QUERY_WHITE_BALANCE"),
            (cmd_query_black_border_remove(), "QUERY_BLACK_BORDER"),
            (cmd_query_black_screen(), "QUERY_BLACK_SCREEN"),
            (cmd_query_side_relative_brightness(), "QUERY_SIDE_BRIGHT"),
        ]
        for frame, label in queries:
            if not self.is_connected or self._shutdown:
                break
            await self._send_persistent(frame, label)
            await asyncio.sleep(COMMAND_PACING_DELAY)

    async def _async_disconnect(self) -> None:
        self._cancel_heartbeat()
        client = self._client
        self._client = None
        self._session_key = None
        if client and client.is_connected:
            try:
                await client.disconnect()
            except BleakError as exc:
                _LOGGER.debug("[%s] Disconnect error ignored: %s", self.address, exc)
        self._notify_listeners()

    @callback
    def _on_disconnected(self, _client: BleakClient) -> None:
        _LOGGER.warning("[%s] BLE connection lost", self.address)
        self._client = None
        self._session_key = None
        self._cancel_heartbeat()
        self._notify_listeners()
        if not self._shutdown and self.connection_mode == CONNECTION_MODE_PERSISTENT:
            self._schedule_reconnect()

    def _schedule_reconnect(self) -> None:
        if self._reconnect_task and not self._reconnect_task.done():
            return
        self._reconnect_attempt += 1
        delay = min(
            RECONNECT_INTERVAL * (2 ** (self._reconnect_attempt - 1)),
            MAX_RECONNECT_INTERVAL,
        )
        if delay >= MAX_RECONNECT_INTERVAL:
            ir.async_create_issue(
                self._hass,
                DOMAIN,
                self._repair_issue_id,
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key="device_unreachable",
                translation_placeholders={"address": self.address},
            )

        async def _reconnect() -> None:
            _LOGGER.info(
                "[%s] Reconnecting in %ds (attempt %d)",
                self.address,
                delay,
                self._reconnect_attempt,
            )
            await asyncio.sleep(delay)
            if not self._shutdown:
                await self._async_connect()

        self._reconnect_task = self._hass.async_create_task(_reconnect())

    async def _perform_handshake(self, client: BleakClient) -> bytes | None:
        notify_queue: asyncio.Queue[bytes] = asyncio.Queue(maxsize=8)

        def _queue_cb(_char: Any, data: bytearray) -> None:
            try:
                notify_queue.put_nowait(bytes(data))
            except asyncio.QueueFull:
                pass

        try:
            await client.start_notify(GOVEE_NOTIFY_UUID, _queue_cb)
        except BleakError as exc:
            _LOGGER.error("[%s] Notify subscribe failed: %s", self.address, exc)
            return None

        await asyncio.sleep(0.05)

        try:
            await client.write_gatt_char(GOVEE_WRITE_UUID, make_hs1_frame(), response=False)
            resp1 = await asyncio.wait_for(notify_queue.get(), timeout=HANDSHAKE_TIMEOUT)
        except (BleakError, asyncio.TimeoutError) as exc:
            _LOGGER.error("[%s] HS1 failed: %s", self.address, exc)
            await client.stop_notify(GOVEE_NOTIFY_UUID)
            return None

        session_key = parse_hs1_response(resp1)
        if session_key is None:
            await client.stop_notify(GOVEE_NOTIFY_UUID)
            return None

        try:
            await client.write_gatt_char(GOVEE_WRITE_UUID, make_hs2_frame(), response=False)
            await asyncio.wait_for(notify_queue.get(), timeout=1.0)
        except (BleakError, asyncio.TimeoutError):
            pass

        await client.stop_notify(GOVEE_NOTIFY_UUID)
        return session_key

    # ── Command dispatch ───────────────────────────────────────────────────────

    async def _send_command(self, plain_frame: bytes, label: str = "CMD") -> bool:
        if self.connection_mode == CONNECTION_MODE_ON_DEMAND:
            return await self._send_on_demand(plain_frame, label)
        return await self._send_persistent(plain_frame, label)

    async def _send_persistent(self, plain_frame: bytes, label: str) -> bool:
        if not self.is_connected:
            if not await self._async_connect():
                return False

        session_key = self._session_key
        client = self._client
        if session_key is None or client is None:
            return False

        encrypted = encrypt_command(session_key, plain_frame)
        _LOGGER.debug("[%s] -> %s: %s", self.address, label, plain_frame.hex())
        try:
            async with self._write_lock:
                await client.write_gatt_char(
                    GOVEE_WRITE_UUID, encrypted, response=False
                )
                await asyncio.sleep(COMMAND_PACING_DELAY)
            if plain_frame[0] != PROTO_READ:
                self._last_cmd_sent_at = monotonic()
            return True
        except BleakError as exc:
            _LOGGER.warning("[%s] Write failed for %s: %s", self.address, label, exc)
            return False

    async def _send_on_demand(self, plain_frame: bytes, label: str) -> bool:
        self._cancel_od_idle_timer()
        if not (self.is_connected and self._session_key):
            if not await self._async_connect():
                return False
        ok = await self._send_persistent(plain_frame, label)
        self._schedule_od_disconnect()
        return ok

    # ── Notifications ──────────────────────────────────────────────────────────

    @callback
    def _on_notification(self, _char: Any, data: bytearray) -> None:
        raw = bytes(data)
        parsed = parse_notification(raw, self._session_key)
        if parsed.type == NotificationType.STATE_UPDATE and parsed.state_update:
            self._apply_state_update(parsed.state_update)

    @callback
    def _apply_state_update(self, u: StateUpdate) -> None:
        changed = False
        s = self.state

        # Suppress stale power readback within 2s of an explicit control write
        within_suppression = (monotonic() - self._last_cmd_sent_at) < 2.0
        if u.is_on is not None and not within_suppression and s.is_on != u.is_on:
            s.is_on = u.is_on
            changed = True

        if u.brightness is not None and s.brightness != u.brightness:
            s.brightness = u.brightness
            changed = True
        if u.mode is not None:
            incoming_mode = u.mode
            if (
                u.mode == OperatingMode.SCENE
                and u.scene_id == CUSTOM_DYNAMIC_SCENE_ID
                and self.media_player_entity_id
            ):
                incoming_mode = OperatingMode.MEDIA_ART
            elif (
                s.mode == OperatingMode.MEDIA_ART
                and u.mode == OperatingMode.COLOR
                and self.media_art_style == DynamicStyle.STATIC
            ):
                incoming_mode = OperatingMode.MEDIA_ART

            if s.mode != incoming_mode:
                if (
                    s.mode == OperatingMode.MEDIA_ART
                    and incoming_mode != OperatingMode.MEDIA_ART
                ):
                    self._exit_media_art_mode()
                s.mode = incoming_mode
                if incoming_mode == OperatingMode.MEDIA_ART:
                    self._refresh_media_art_listener()
                changed = True
        if u.rgb is not None and s.rgb != u.rgb:
            s.rgb = u.rgb
            s.color_temp_kelvin = None
            changed = True
        if u.color_temp_kelvin is not None and s.color_temp_kelvin != u.color_temp_kelvin:
            s.color_temp_kelvin = u.color_temp_kelvin
            s.rgb = kelvin_to_rgb(u.color_temp_kelvin)
            changed = True
        if u.scene_id is not None:
            if u.scene_id != CUSTOM_DYNAMIC_SCENE_ID:
                self._last_official_scene_id = u.scene_id
            if s.scene_id != u.scene_id:
                s.scene_id = u.scene_id
                changed = True
        if (
            u.gradual_transition is not None
            and s.gradual_transition != u.gradual_transition
        ):
            s.gradual_transition = u.gradual_transition
            changed = True
        if u.power_on_memory is not None and s.power_on_memory != u.power_on_memory:
            s.power_on_memory = u.power_on_memory
            changed = True

        # Video mode updates
        v = s.video
        for src_attr, dst_attr in (
            ("video_area", "area"),
            ("video_content", "content"),
            ("video_saturation", "saturation"),
            ("video_sound_effects", "sound_effects"),
            ("video_sound_sensitivity", "sound_sensitivity"),
            ("video_whole_relative_brightness", "whole_relative_brightness"),
            ("video_white_balance", "white_balance"),
            ("video_black_border_remove", "black_border_remove"),
            ("video_blank_screen", "blank_screen"),
            ("video_side_brightness", "side_brightness"),
        ):
            val = getattr(u, src_attr)
            if val is not None and getattr(v, dst_attr) != val:
                setattr(v, dst_attr, val)
                changed = True

        # Music mode updates
        m = s.music
        for src_attr, dst_attr in (
            ("music_effect", "effect"),
            ("music_sensitivity", "sensitivity"),
            ("music_dynamic", "dynamic"),
            ("music_auto_color", "auto_color"),
            ("music_rgb", "rgb"),
        ):
            val = getattr(u, src_attr)
            if val is not None and getattr(m, dst_attr) != val:
                setattr(m, dst_attr, val)
                changed = True

        if changed:
            self._notify_listeners()

    # ── Timers & listeners ─────────────────────────────────────────────────────

    def _start_heartbeat(self) -> None:
        self._cancel_heartbeat()

        @callback
        def _send_keepalive(_now: Any) -> None:
            if self.is_connected and self._session_key:
                self._hass.async_create_task(
                    self._send_persistent(cmd_keepalive(), "KEEPALIVE")
                )

        self._heartbeat_unsub = async_track_time_interval(
            self._hass, _send_keepalive, timedelta(seconds=HEARTBEAT_INTERVAL)
        )

    def _cancel_heartbeat(self) -> None:
        if self._heartbeat_unsub is not None:
            self._heartbeat_unsub()
            self._heartbeat_unsub = None

    def _cancel_od_idle_timer(self) -> None:
        if self._od_idle_timer is not None:
            self._od_idle_timer.cancel()
            self._od_idle_timer = None

    def _schedule_od_disconnect(self) -> None:
        def _do_disconnect() -> None:
            self._od_idle_timer = None
            self._hass.async_create_task(self._async_disconnect())

        self._od_idle_timer = self._hass.loop.call_later(
            ON_DEMAND_IDLE_TIMEOUT, _do_disconnect
        )

    @callback
    def _notify_listeners(self) -> None:
        for cb in list(self._listeners):
            try:
                cb()
            except Exception:  # noqa: BLE001
                _LOGGER.exception("[%s] Error in entity update callback", self.address)
