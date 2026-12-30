"""Adding Pulsar: paste the address from its settings."""
from __future__ import annotations

import voluptuous as vol
from homeassistant.config_entries import ConfigFlow
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .link import Link, Refused, read_address


class PulsarFlow(ConfigFlow, domain="pulsar"):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        errors = {}
        if user_input is not None:
            try:
                base, token = read_address(user_input["address"])
                await Link(async_get_clientsession(self.hass), base, token).ask("GET", "/api/now-playing")
            except ValueError:
                errors["base"] = "address"
            except Refused:
                errors["base"] = "refused"
            except Exception:
                errors["base"] = "unreachable"
            else:
                await self.async_set_unique_id(base)
                self._abort_if_unique_id_configured(updates={"base": base, "token": token})
                return self.async_create_entry(title="Pulsar", data={"base": base, "token": token})
        return self.async_show_form(step_id="user", data_schema=vol.Schema({vol.Required("address"): str}), errors=errors)
