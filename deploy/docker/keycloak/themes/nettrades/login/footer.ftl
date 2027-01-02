<#--
  FILE: deploy/docker/keycloak/themes/nettrades/login/footer.ftl
  PURPOSE: Says on the sign-in page where help is when somebody forgot their
    password and there is no "Forgot password?" (#905). That link needs a mail
    server. Without one an administrator gives a new password, and whoever runs
    a Coordinator alone gets one on its computer.
  Keycloak leaves this file to themes: its own is empty, and it stands below
  every page. So the first line chooses the pages that ask for the password.
  SPDX-License-Identifier: LicenseRef-NETTRADES-SourceAvailable-1.0 OR LicenseRef-NETTRADES-Commercial
-->
<#macro content>
    <#if ["login", "login-password"]?seq_contains(pageId!"") && realm.password && !realm.resetPasswordAllowed>
        <p id="nettrades-no-mail" class="${properties.kcInputHelperTextClass!}">${msg("nettradesForgotNoMail")}</p>
    </#if>
</#macro>
