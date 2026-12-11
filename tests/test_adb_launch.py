"""Starting apps over ADB (1.2.0)."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from custom_components.tcl_android_tv_remote.const import (
    CONF_APP_ADB,
    CONF_APP_ICON,
    CONF_APP_NAME,
    CONF_APPS,
    CONF_ENABLE_ADB,
)
from custom_components.tcl_android_tv_remote.sources import adb_launch_command
from homeassistant.core import HomeAssistant

from .conftest import CLASSIC_OPTIONS, make_entry
from .test_init import MEDIA_PLAYER, _fake_adb, _setup

pytestmark = pytest.mark.usefixtures("mock_api")

MONKEY = "monkey -p pl.example.tv -c android.intent.category.LEANBACK_LAUNCHER 1"
STARTED = "Events injected: 1\n## Network stats: elapsed time=20ms"


def _options(adb: bool = True) -> dict:
    return {
        **CLASSIC_OPTIONS,
        CONF_APPS: {
            "pl.example.tv": {
                CONF_APP_NAME: "Example TV",
                CONF_APP_ICON: "",
                CONF_APP_ADB: adb,
            },
            "com.plexapp.android": {CONF_APP_NAME: "Plex", CONF_APP_ICON: ""},
        },
    }


async def _pick(hass: HomeAssistant, source: str) -> None:
    await hass.services.async_call(
        "media_player",
        "select_source",
        {"entity_id": MEDIA_PLAYER, "source": source},
        blocking=True,
    )


def test_only_package_names_reach_the_shell() -> None:
    assert adb_launch_command("pl.example.tv") == MONKEY
    assert adb_launch_command("https://www.example.com/watch") is None
    assert adb_launch_command("pl.example.tv; reboot") is None
    assert adb_launch_command("example") is None


async def test_app_set_to_adb_starts_over_adb(
    hass: HomeAssistant, mock_api: MagicMock
) -> None:
    adb = _fake_adb()
    adb.shell.return_value = STARTED
    await _setup(hass, make_entry(_options()), adb)

    await _pick(hass, "Example TV")
    adb.shell.assert_called_with(MONKEY)
    mock_api.send_launch_app_command.assert_not_called()

    # Other apps still go over the remote protocol.
    adb.shell.reset_mock()
    await _pick(hass, "Plex")
    mock_api.send_launch_app_command.assert_called_with("com.plexapp.android")
    adb.shell.assert_not_called()

    # So does an app played as media, unless it's set to ADB.
    await hass.services.async_call(
        "media_player",
        "play_media",
        {
            "entity_id": MEDIA_PLAYER,
            "media_content_type": "app",
            "media_content_id": "pl.example.tv",
        },
        blocking=True,
    )
    adb.shell.assert_called_with(MONKEY)


async def test_adb_failure_falls_back_to_the_remote(
    hass: HomeAssistant, mock_api: MagicMock
) -> None:
    adb = _fake_adb()
    adb.shell.return_value = "** No activities found to run, monkey aborted."
    await _setup(hass, make_entry(_options()), adb)

    await _pick(hass, "Example TV")
    adb.shell.assert_called_with(MONKEY)
    mock_api.send_launch_app_command.assert_called_with("pl.example.tv")


async def test_without_adb_the_remote_is_used(
    hass: HomeAssistant, mock_api: MagicMock
) -> None:
    await _setup(hass, make_entry({**_options(), CONF_ENABLE_ADB: False}))
    await _pick(hass, "Example TV")
    mock_api.send_launch_app_command.assert_called_with("pl.example.tv")


async def test_options_save_the_adb_choice(hass: HomeAssistant) -> None:
    entry = make_entry({CONF_ENABLE_ADB: False})
    entry.add_to_hass(hass)

    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "apps"}
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_APPS: "add_new"}
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {"app_id": "pl.example.tv", "app_name": "Example TV", CONF_APP_ADB: True},
    )
    assert entry.options[CONF_APPS]["pl.example.tv"][CONF_APP_ADB] is True

    # The form shows it ticked next time; unticking removes it.
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "apps"}
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {CONF_APPS: "pl.example.tv"}
    )
    defaults = {
        str(k): k.default()
        for k in result["data_schema"].schema
        if callable(getattr(k, "default", None))
    }
    assert defaults[CONF_APP_ADB] is True
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"app_name": "Example TV", CONF_APP_ADB: False}
    )
    assert CONF_APP_ADB not in entry.options[CONF_APPS]["pl.example.tv"]
    await hass.async_block_till_done()
