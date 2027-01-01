<#--
  FILE: deploy/docker/keycloak/themes/nettrades/login/password-commons.ftl
  PURPOSE: What the pages say about other devices when somebody chooses a new
    password or sets up a second factor. Keycloak has a box for it there, which
    isn't ticked. Whoever changes a password may do it because somebody else
    knows it (#624), so here the other devices are always signed out, and the
    page says so. Keycloak ends the long sessions of the Launcher too.
  The name of the macro and of the field are Keycloak's. With a new version of
  Keycloak, test_keycloak_forgot_password.py says whether they still are.
  SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
-->
<#macro logoutOtherSessions>
    <input type="hidden" name="logout-sessions" value="on">
    <p class="${properties.kcInputHelperTextClass!}">${msg("nettradesOtherDevices")}</p>
</#macro>
