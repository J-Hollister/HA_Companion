"""Altavoz del reloj: los avisos de HA (tts.speak / play_media) suenan en el Amazfit.

Adaptado del prototipo «J.A.R.V.I.S. Watch». HA no puede llamar al reloj:
es HA Companion (en el móvil) quien pregunta cada poco por
POST /api/ha_companion/speaker/poll y confirma con /report. La cola vive en
memoria (máx. 8 avisos, caducan a los 5 min) y se vacía al reiniciar HA.
"""
from __future__ import annotations

from datetime import timedelta
from time import monotonic

from homeassistant.components.media_player import (
    MediaPlayerDeviceClass,
    MediaPlayerEntity,
    MediaPlayerEntityFeature,
    MediaPlayerState,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.helpers.event import async_track_time_interval

from .speaker_queue import AnnouncementQueue, supported_media

DOMAIN = "ha_companion"
SPEAKERS = "speakers"  # hass.data[DOMAIN][SPEAKERS][username] = entidad


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry, async_add_entities: AddEntitiesCallback
) -> None:
    """Un altavoz por reloj (por entrada de la integración)."""
    async_add_entities([WatchSpeaker(entry.data["username"])])


class WatchSpeaker(MediaPlayerEntity):
    """Reproduce en el reloj los avisos de Home Assistant."""

    _attr_device_class = MediaPlayerDeviceClass.SPEAKER
    _attr_has_entity_name = True
    _attr_translation_key = "speaker"
    _attr_should_poll = False
    _attr_supported_features = MediaPlayerEntityFeature.PLAY_MEDIA
    _attr_available = False
    _attr_state = MediaPlayerState.IDLE

    def __init__(self, username: str) -> None:
        self.username = username
        self._attr_unique_id = f"{username}_speaker"
        # Mismo dispositivo que los sensores del reloj.
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, f"{username}_watch")})
        self.queue = AnnouncementQueue()

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.hass.data.setdefault(DOMAIN, {}).setdefault(SPEAKERS, {})[self.username] = self
        self.async_on_remove(
            async_track_time_interval(self.hass, self.async_refresh_state, timedelta(seconds=15))
        )

    async def async_will_remove_from_hass(self) -> None:
        self.hass.data.get(DOMAIN, {}).get(SPEAKERS, {}).pop(self.username, None)
        await super().async_will_remove_from_hass()

    @callback
    def async_refresh_state(self, _now=None) -> None:
        """Disponible mientras el reloj pregunte; estado según lo que confirme."""
        now = monotonic()
        self.queue.expire(now)
        available = self.queue.online(now)
        state = MediaPlayerState.IDLE
        if self.queue.playing:
            state = MediaPlayerState.PLAYING
        elif self.queue.active:
            state = MediaPlayerState.BUFFERING
        if available != self._attr_available or state != self._attr_state:
            self._attr_available = available
            self._attr_state = state
            self.async_write_ha_state()

    async def async_play_media(self, media_type: str, media_id: str, **kwargs) -> None:
        """Encola un mensaje TTS de HA o un MP3 de /local/."""
        try:
            valid = supported_media(media_id)
        except ValueError:
            valid = False
        if not valid:
            raise ServiceValidationError(
                "The watch accepts Home Assistant TTS messages of up to 360 characters and /local/ MP3 files."
            )
        if not self.queue.enqueue(media_id, monotonic()):
            raise ServiceValidationError("The watch announcement queue is full.")
