import voluptuous as vol
from homeassistant import config_entries
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import config_validation as cv, selector

from .client import DOMAIN, Client, PigwatchError


class PigwatchFlow(config_entries.ConfigFlow, domain=DOMAIN):
    async def async_step_user(self, user_input=None):
        return await self._form("user", user_input)

    async def async_step_reconfigure(self, user_input=None):
        return await self._form("reconfigure", user_input, self._get_reconfigure_entry())

    async def async_step_reauth(self, entry_data):
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(self, user_input=None):
        return await self._form("reauth_confirm", user_input, self._get_reauth_entry())

    async def _form(self, step, data, entry=None):
        errors = {}
        if data is not None:
            data["host"] = data["host"].strip()
            data["api_key"] = data["api_key"].strip()
            try:
                status = await Client(self.hass, data).status()
            except ConfigEntryAuthFailed:
                errors["base"] = "invalid_auth"
            except (PigwatchError, ValueError):
                errors["base"] = "cannot_connect"
            else:
                await self.async_set_unique_id(status["instance_id"])
                if entry:
                    self._abort_if_unique_id_mismatch()
                    return self.async_update_reload_and_abort(entry, data_updates=data)
                self._abort_if_unique_id_configured()
                return self.async_create_entry(title="Pigwatch", data=data)

        defaults = data or (entry.data if entry else {})
        schema = vol.Schema({
            vol.Required("host", default=defaults.get("host", "")): str,
            vol.Required("port", default=defaults.get("port", 8765)): cv.port,
            vol.Required("ssl", default=defaults.get("ssl", False)): bool,
            vol.Required("api_key"): selector.TextSelector(
                selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
            ),
        })
        return self.async_show_form(step_id=step, data_schema=schema, errors=errors)
