"""Regression tests for shared-device repairs."""

from inspect import signature
from unittest import IsolatedAsyncioTestCase
from unittest.mock import Mock, patch

from homeassistant.exceptions import ConfigEntryError

from custom_components import anker_solix as solix


class SharedDeviceRepairTest(IsolatedAsyncioTestCase):
    """Exercise the setup failure without contacting Anker."""

    async def test_repair_links_failed_entry(self):
        """Link the repair to the blocked hub when the registry supports it."""
        entry = Mock(entry_id="blocked", data={"username": "new"}, options={})
        shared = Mock(entry_id="existing", data={"username": "old"}, title="Other hub")
        supports_link = "config_entry_id" in signature(solix.ir.async_create_issue).parameters

        with (
            patch.object(solix, "async_create_clientsession"),
            patch.object(solix.api_client, "AnkerSolixApiClient"),
            patch.object(solix, "AnkerSolixDataUpdateCoordinator", autospec=True) as coordinator,
            patch.object(solix, "async_check_and_remove_devices", return_value=shared),
            patch.object(solix.ir, "async_create_issue", autospec=True) as create_issue,
        ):
            coordinator.return_value.client = None
            coordinator.return_value.data = {}
            with self.assertRaises(ConfigEntryError):
                await solix.async_setup_entry(Mock(data={}), entry)

        create_issue.assert_called_once()
        self.assertEqual(create_issue.call_args.args[2], "duplicate_devices")
        if supports_link:
            self.assertEqual(create_issue.call_args.kwargs.get("config_entry_id"), entry.entry_id)
        else:
            self.assertNotIn("config_entry_id", create_issue.call_args.kwargs)
