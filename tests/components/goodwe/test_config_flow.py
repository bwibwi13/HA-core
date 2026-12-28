"""Test the Goodwe config flow."""

from unittest.mock import MagicMock, patch

from goodwe import InverterError
from goodwe.const import GOODWE_UDP_PORT
import pytest
from pytest_homeassistant.common import MockConfigEntry

from homeassistant.components.goodwe.const import (
    CONF_MODEL_FAMILY,
    DEFAULT_NAME,
    DOMAIN,
)
from homeassistant.config_entries import SOURCE_DHCP, SOURCE_USER, ConfigEntryState
from homeassistant.const import CONF_HOST, CONF_PORT
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.service_info.dhcp import DhcpServiceInfo

from .conftest import TEST_SERIAL

TEST_HOST = "1.2.3.4"
TEST_HOST_2 = "5.6.7.8"
TEST_PORT = GOODWE_UDP_PORT

DHCP_DISCOVERY = DhcpServiceInfo(
    ip=TEST_HOST_2, hostname="hf-lpt230", macaddress="34eae716b406"
)


async def test_manual_setup(hass: HomeAssistant, mock_inverter: MagicMock) -> None:
    """Test manually setting up."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert not result["errors"]

    with (
        patch(
            "homeassistant.components.goodwe.async_setup_entry", return_value=None
        ) as mock_setup_entry,
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_HOST: TEST_HOST}
        )
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == DEFAULT_NAME
    assert result["data"] == {
        CONF_HOST: TEST_HOST,
        CONF_PORT: TEST_PORT,
        CONF_MODEL_FAMILY: "MagicMock",
    }
    assert result["result"].unique_id == TEST_SERIAL
    assert len(mock_setup_entry.mock_calls) == 1


async def test_manual_setup_already_exists(
    hass: HomeAssistant, mock_inverter: MagicMock
) -> None:
    """Test manually setting up and the device already exists."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        data={CONF_HOST: TEST_HOST},
        unique_id=TEST_SERIAL,
    )
    entry.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert not result["errors"]

    with patch("homeassistant.components.goodwe.async_setup_entry", return_value=None):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_HOST: TEST_HOST}
        )
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


@pytest.mark.usefixtures("mock_inverter")
async def test_manual_setup_device_offline(hass: HomeAssistant) -> None:
    """Test manually setting up, device offline."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert not result["errors"]

    with patch(
        "homeassistant.components.goodwe.config_flow.connect",
        side_effect=InverterError,
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_HOST: TEST_HOST}
        )
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {CONF_HOST: "connection_error"}

    with patch("homeassistant.components.goodwe.async_setup_entry", return_value=None):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_HOST: TEST_HOST}
        )
    assert result["type"] is FlowResultType.CREATE_ENTRY


def _configured_entry() -> MockConfigEntry:
    """Return a config entry for an inverter at TEST_HOST."""
    return MockConfigEntry(
        version=2,
        domain=DOMAIN,
        data={
            CONF_HOST: TEST_HOST,
            CONF_PORT: TEST_PORT,
            CONF_MODEL_FAMILY: "MagicMock",
        },
        unique_id=TEST_SERIAL,
    )


async def test_dhcp_updates_host(hass: HomeAssistant, mock_inverter: MagicMock) -> None:
    """Test discovery updating the host of a configured inverter."""
    entry = _configured_entry()
    entry.add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_DHCP}, data=DHCP_DISCOVERY
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert entry.data[CONF_HOST] == TEST_HOST_2
    assert entry.unique_id == TEST_SERIAL


async def test_dhcp_updates_host_loaded_entry(
    hass: HomeAssistant, mock_inverter: MagicMock
) -> None:
    """Test discovery updating a loaded entry, which has an update listener."""
    entry = _configured_entry()
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.update_listeners

    with patch(
        "homeassistant.components.goodwe.connect", return_value=mock_inverter
    ) as mock_connect:
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_DHCP}, data=DHCP_DISCOVERY
        )
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert entry.data[CONF_HOST] == TEST_HOST_2
    assert entry.state is ConfigEntryState.LOADED
    # The reload must reconnect to the new address, not just store it.
    assert mock_connect.call_args.kwargs["host"] == TEST_HOST_2


async def test_dhcp_unknown_inverter(
    hass: HomeAssistant, mock_inverter: MagicMock
) -> None:
    """Test discovery of an inverter that is not configured does not set it up."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_DHCP}, data=DHCP_DISCOVERY
    )
    await hass.async_block_till_done()

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "not_configured"
    assert not hass.config_entries.async_entries(DOMAIN)


@pytest.mark.parametrize(
    "error",
    [InverterError, OSError(101, "Network unreachable")],
)
@pytest.mark.usefixtures("mock_inverter")
async def test_dhcp_device_offline(
    hass: HomeAssistant, error: Exception | type[Exception]
) -> None:
    """Test discovery of an unreachable address leaves the entry untouched."""
    entry = _configured_entry()
    entry.add_to_hass(hass)

    with patch(
        "homeassistant.components.goodwe.config_flow.connect",
        side_effect=error,
    ):
        result = await hass.config_entries.flow.async_init(
            DOMAIN, context={"source": SOURCE_DHCP}, data=DHCP_DISCOVERY
        )
        await hass.async_block_till_done()

    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "cannot_connect"
    assert entry.data[CONF_HOST] == TEST_HOST
