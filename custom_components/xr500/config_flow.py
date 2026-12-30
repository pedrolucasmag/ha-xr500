"""Setup. The Tuya developer key is optional: without it everything but the map works."""

import aiohttp
import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult, OptionsFlowWithReload
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (SelectSelector, SelectSelectorConfig, TextSelector, TextSelectorConfig, TextSelectorType)

from .cloud import HOSTS, Cloud, CloudError
from .robot import CONF_ID, CONF_REGION, CONF_ROOMS, CONF_SECRET, DOMAIN, find_device

FORM = vol.Schema({
    vol.Optional(CONF_ID): TextSelector(),
    vol.Optional(CONF_SECRET): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)),
    vol.Required(CONF_REGION, default="us"): SelectSelector(SelectSelectorConfig(options=list(HOSTS), translation_key="region")),
})


class RobotFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def _form(self, step: str, user_input: dict | None) -> ConfigFlowResult | dict:
        errors, detail = {}, ""
        if user_input is not None:
            data = {k: v.strip() for k, v in user_input.items()}
            if not (found := find_device(self.hass)):
                errors["base"] = "no_robot"
            elif bool(data.get(CONF_ID)) != bool(data.get(CONF_SECRET)):
                errors["base"] = "both"
            elif not data.get(CONF_ID):
                return {}
            else:
                try:
                    cloud = Cloud(async_get_clientsession(self.hass), data[CONF_ID], data[CONF_SECRET], data[CONF_REGION])
                    await cloud.files(found[1].id)
                    return data
                except CloudError as err:
                    errors["base"], detail = "no_map" if err.code == "no-map" else "cloud", str(err)
                except (aiohttp.ClientError, TimeoutError, KeyError, ValueError) as err:
                    errors["base"], detail = "cloud", type(err).__name__
        return self.async_show_form(step_id=step, data_schema=FORM, errors=errors, description_placeholders={"detail": detail})

    async def async_step_user(self, user_input: dict | None = None) -> ConfigFlowResult:
        result = await self._form("user", user_input)
        if "type" in result:
            return result
        return self.async_create_entry(title="XR500", data=result)

    async def async_step_reconfigure(self, user_input: dict | None = None) -> ConfigFlowResult:
        result = await self._form("reconfigure", user_input)
        if "type" in result:
            return result
        return self.async_update_reload_and_abort(self._get_reconfigure_entry(), data=result)

    @staticmethod
    @callback
    def async_get_options_flow(_entry) -> OptionsFlowWithReload:
        return RoomNames()


class RoomNames(OptionsFlowWithReload):
    async def async_step_init(self, user_input: dict | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        old = self.config_entry.options.get(CONF_ROOMS, "")
        return self.async_show_form(step_id="init", data_schema=vol.Schema({
            vol.Optional(CONF_ROOMS, description={"suggested_value": old}): TextSelector(TextSelectorConfig(multiline=True))}))
