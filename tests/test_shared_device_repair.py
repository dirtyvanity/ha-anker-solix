"""Regression tests for shared-device repairs."""

from inspect import signature
from tempfile import TemporaryDirectory
from unittest import IsolatedAsyncioTestCase, skipUnless
from unittest.mock import AsyncMock, Mock, patch

from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryError

from custom_components import anker_solix as solix


class SharedDeviceRepairTest(IsolatedAsyncioTestCase):
    """Exercise the setup failure without contacting Anker."""

    async def test_repair_links_failed_entry(self):
        """Link the repair to the blocked hub when the registry supports it."""
        entry = Mock(entry_id="blocked", data={"username": "new"}, options={})
        shared = Mock(entry_id="existing", data={"username": "old"}, title="Other hub")
        supports_link = (
            "config_entry_id" in signature(solix.ir.async_create_issue).parameters
        )

        with (
            patch.object(solix, "async_create_clientsession"),
            patch.object(solix.api_client, "AnkerSolixApiClient"),
            patch.object(
                solix, "AnkerSolixDataUpdateCoordinator", autospec=True
            ) as coordinator,
            patch.object(solix, "async_check_and_remove_devices", return_value=shared),
            patch.object(solix.ir, "async_create_issue", autospec=True) as create_issue,
        ):
            coordinator.return_value.client = None
            coordinator.return_value.data = {}
            with self.assertRaises(ConfigEntryError):
                await solix.async_setup_entry(Mock(data={}), entry)

        create_issue.assert_called_once()
        self.assertEqual(
            create_issue.call_args.kwargs["translation_key"], "duplicate_devices"
        )
        if supports_link:
            self.assertEqual(
                create_issue.call_args.kwargs.get("config_entry_id"), entry.entry_id
            )
        else:
            self.assertEqual(create_issue.call_args.args[2], "duplicate_devices")
            self.assertNotIn("config_entry_id", create_issue.call_args.kwargs)

    @skipUnless(
        "config_entry_id" in signature(solix.ir.async_create_issue).parameters,
        "Requires linked repairs",
    )
    async def test_independent_repairs(self):
        """Removing or reloading either hub must preserve the other repair."""
        for action in ("remove", "reload"):
            for first in ("a", "b"):
                with self.subTest(action=action, first=first):
                    await self._exercise_repairs(action, first)

    async def _exercise_repairs(self, action, first):
        hass = HomeAssistant(self.enterContext(TemporaryDirectory()))
        hass.config_entries = Mock(async_forward_entry_setups=AsyncMock())
        registry = solix.ir.async_get(hass)
        shared = Mock(entry_id="other", title="Other hub", data={"username": "owner"})
        hass.data[solix.DOMAIN] = {shared.entry_id: Mock()}
        hubs = {
            key: Mock(entry_id=key, data={"username": f"user-{key}"}, options={})
            for key in ("a", "b")
        }
        configured = [shared, *hubs.values()]
        hass.config_entries.async_entries.return_value = configured

        def check_repairs(expected):
            self.assertCountEqual(
                [issue.config_entry_id for issue in registry.issues.values()], expected
            )
            for issue in registry.issues.values():
                self.assertEqual(issue.translation_key, "duplicate_devices")
                self.assertEqual(issue.severity, solix.ir.IssueSeverity.ERROR)
                self.assertTrue(issue.is_persistent)
                self.assertFalse(issue.is_fixable)
                self.assertEqual(
                    issue.translation_placeholders,
                    {
                        solix.CONF_USERNAME: f"user-{issue.config_entry_id}",
                        solix.SHARED_ACCOUNT: "owner",
                        solix.CONF_NAME: "Other hub",
                    },
                )

        with (
            patch.object(registry, "async_schedule_save"),
            patch.object(solix, "async_create_clientsession"),
            patch.object(solix.api_client, "AnkerSolixApiClient"),
            patch.object(
                solix, "AnkerSolixDataUpdateCoordinator", autospec=True
            ) as coordinator,
            patch.object(
                solix, "async_check_and_remove_devices", return_value=shared
            ) as conflict,
        ):
            coordinator.return_value.client = None
            coordinator.return_value.data = {}
            for key in ("a", "b", "b"):
                hass.config_entries.async_get_entry.return_value = hubs[key]
                with self.assertRaises(ConfigEntryError):
                    await solix.async_setup_entry(hass, hubs[key])
                check_repairs(["a"] if key == "a" else ["a", "b"])

            conflict.return_value = None
            remaining = set(hubs)
            for key in (first, "b" if first == "a" else "a"):
                entry = hubs[key]
                hass.config_entries.async_get_entry.return_value = entry
                if action == "remove":
                    configured.remove(entry)
                    await solix.async_remove_entry(hass, entry)
                    registry.async_clear_config_entry(key)
                else:
                    self.assertTrue(await solix.async_setup_entry(hass, entry))
                remaining.remove(key)
                check_repairs(remaining)
