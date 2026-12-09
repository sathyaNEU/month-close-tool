// The frame around every page (Stage 9a): Carbon's UI shell with navigation by permission, the user's panel, and the
// working context (entity and period). It loads who is signed in first; a 401 shows the signed-out page.

import {
  Content,
  Header,
  HeaderContainer,
  HeaderGlobalAction,
  HeaderGlobalBar,
  HeaderMenuButton,
  HeaderName,
  HeaderPanel,
  RadioButton,
  RadioButtonGroup,
  Select,
  SelectItem,
  SideNav,
  SideNavItems,
  SideNavLink,
  SideNavMenu,
  SideNavMenuItem,
  SkipToContent,
  Theme,
} from "@carbon/react";
import { Box, Calendar, Catalog, Home, Repeat, Settings, TaskApproved, UserAvatar, UserFollow } from "@carbon/icons-react";
import { useState, type ComponentType, type ReactNode } from "react";
import { Link, Outlet, useLocation } from "react-router";

import { isApiError } from "../api/problem";
import { usePeriods, useWhoAmI } from "../api/queries";
import { Loading, ProblemNotice } from "../components/common";
import { formatPeriod } from "../i18n/format";
import { t } from "../i18n/i18n";
import { SignedOut } from "../pages/SignedOut";
import type { ThemeChoice } from "./preferences";
import { useThemeChoice } from "./theme";
import { useWorkspace, WorkspaceProvider } from "./workspace";

export function Shell() {
  const whoami = useWhoAmI();
  if (whoami.isPending) return <Loading />;
  if (whoami.isError) {
    if (isApiError(whoami.error) && whoami.error.status === 401) return <SignedOut />;
    return (
      <main className="page-standalone">
        <ProblemNotice error={whoami.error} onRetry={() => void whoami.refetch()} />
      </main>
    );
  }
  return (
    <WorkspaceProvider me={whoami.data}>
      <Frame />
    </WorkspaceProvider>
  );
}

function NavItem({ to, icon, children, end = false }: {
  to: string;
  icon: ComponentType;
  children: ReactNode;
  end?: boolean;
}) {
  const { pathname } = useLocation();
  const active = end ? pathname === to : pathname === to || pathname.startsWith(`${to}/`);
  return (
    <SideNavLink as={Link} to={to} renderIcon={icon} isActive={active} aria-current={active ? "page" : undefined}>
      {children}
    </SideNavLink>
  );
}

function NavMenuItem({ to, children }: { to: string; children: ReactNode }) {
  const { pathname } = useLocation();
  const active = pathname === to || pathname.startsWith(`${to}/`);
  return (
    <SideNavMenuItem as={Link} to={to} isActive={active} aria-current={active ? "page" : undefined}>
      {children}
    </SideNavMenuItem>
  );
}

function Frame() {
  const workspace = useWorkspace();
  const reads = workspace.can("journal.read");
  const exports = workspace.can("journal.export");
  const delegates = workspace.can("journal.delegate");
  const configures = workspace.can("config.read");
  const administers = workspace.can("access.read", "GLOBAL");
  const audits = workspace.can("audit.read");
  const reviewsAccess = workspace.can("access.read"); // Stage 11a: anyone who may see some of the access
  const personal = workspace.can("pii.read") || workspace.can("pii.erase", "GLOBAL"); // Stage 11d
  return (
    <HeaderContainer
      render={({ isSideNavExpanded, onClickSideNavExpand }) => (
        <>
          <Theme theme="g100">
            <Header aria-label={t("app.name")}>
              <SkipToContent href="#main-content">{t("app.skipToContent")}</SkipToContent>
              <HeaderMenuButton
                aria-label={t("nav.label")}
                onClick={onClickSideNavExpand}
                isActive={isSideNavExpanded}
                aria-expanded={isSideNavExpanded}
              />
              <HeaderName as={Link} to="/" prefix="">
                {t("app.name")}
              </HeaderName>
              <HeaderGlobalBar>
                <UserMenu />
              </HeaderGlobalBar>
              <SideNav aria-label={t("nav.label")} expanded={isSideNavExpanded} onSideNavBlur={onClickSideNavExpand}>
                <SideNavItems>
                  <NavItem to="/" icon={Home} end>
                    {t("nav.home")}
                  </NavItem>
                  {reads && (
                    <NavItem to="/journals" icon={Catalog}>
                      {t("nav.journals")}
                    </NavItem>
                  )}
                  {reads && (
                    <NavItem to="/batches" icon={Box}>
                      {t("nav.batches")}
                    </NavItem>
                  )}
                  {reads && (
                    <NavItem to="/recurring" icon={Repeat}>
                      {t("nav.recurring")}
                    </NavItem>
                  )}
                  {reads && (
                    <NavItem to="/approvals" icon={TaskApproved}>
                      {t("nav.approvals")}
                    </NavItem>
                  )}
                  {reads && (
                    <SideNavMenu renderIcon={Calendar} title={t("nav.close")} defaultExpanded>
                      <NavMenuItem to="/periods">{t("nav.periods")}</NavMenuItem>
                      <NavMenuItem to="/close">{t("nav.checklist")}</NavMenuItem>
                      <NavMenuItem to="/flux">{t("nav.flux")}</NavMenuItem>
                      <NavMenuItem to="/reconciliations">{t("nav.reconciliations")}</NavMenuItem>
                      <NavMenuItem to="/ledger">{t("nav.ledger")}</NavMenuItem>
                      {exports && <NavMenuItem to="/tie-outs">{t("nav.tieouts")}</NavMenuItem>}
                      <NavMenuItem to="/runs">{t("nav.runs")}</NavMenuItem>
                    </SideNavMenu>
                  )}
                  {delegates && (
                    <NavItem to="/delegations" icon={UserFollow}>
                      {t("nav.delegations")}
                    </NavItem>
                  )}
                  {(configures || administers || audits || reviewsAccess || personal) && (
                    <SideNavMenu renderIcon={Settings} title={t("nav.admin")}>
                      {configures && <NavMenuItem to="/admin/configurations">{t("nav.configurations")}</NavMenuItem>}
                      {administers && <NavMenuItem to="/admin/access">{t("nav.access")}</NavMenuItem>}
                      {reviewsAccess && <NavMenuItem to="/admin/access-reviews">{t("nav.accessReviews")}</NavMenuItem>}
                      {audits && <NavMenuItem to="/admin/audit">{t("nav.audit")}</NavMenuItem>}
                      {personal && <NavMenuItem to="/admin/personal-data">{t("nav.personalData")}</NavMenuItem>}
                    </SideNavMenu>
                  )}
                </SideNavItems>
              </SideNav>
            </Header>
          </Theme>
          <Content id="main-content" className="app-content" tabIndex={-1}>
            <ContextBar />
            <Outlet />
          </Content>
        </>
      )}
    />
  );
}

/** The entity and period the pages work in, kept as a UI preference. */
function ContextBar() {
  const workspace = useWorkspace();
  const periods = usePeriods(workspace.entity); // Stage 12a: the chosen entity's, not every entity's
  const visible = (periods.data?.items ?? []).filter(
    (p) => workspace.entity === undefined || p.entity_id === workspace.entity,
  );
  const options = [...new Set(visible.map((p) => p.period))].sort().reverse();
  if (workspace.entities.length === 0) return null;
  return (
    <section className="context-bar" aria-label={t("context.label")}>
      <Select
        id="context-entity"
        labelText={t("context.entity")}
        size="sm"
        inline
        value={workspace.entity ?? ""}
        onChange={(e) => {
          workspace.setEntity(e.target.value === "" ? undefined : e.target.value);
        }}
      >
        <SelectItem value="" text={t("context.allEntities")} />
        {workspace.entities.map((entity) => (
          <SelectItem key={entity} value={entity} text={entity} />
        ))}
      </Select>
      <Select
        id="context-period"
        labelText={t("context.period")}
        size="sm"
        inline
        value={workspace.period ?? ""}
        onChange={(e) => {
          workspace.setPeriod(e.target.value === "" ? undefined : e.target.value);
        }}
      >
        <SelectItem value="" text={t("context.allPeriods")} />
        {options.map((period) => (
          <SelectItem key={period} value={period} text={formatPeriod(period)} />
        ))}
      </Select>
    </section>
  );
}

function UserMenu() {
  const { me } = useWorkspace();
  const [open, setOpen] = useState(false);
  const [choice, setChoice] = useThemeChoice();
  return (
    <>
      <HeaderGlobalAction
        aria-label={t("user.menu")}
        aria-expanded={open}
        isActive={open}
        tooltipAlignment="end"
        onClick={() => {
          setOpen((value) => !value);
        }}
      >
        <UserAvatar size={20} />
      </HeaderGlobalAction>
      <HeaderPanel expanded={open} className="user-panel">
        {open && (
          <section className="user-panel__body" aria-label={t("user.menu")}>
            <p className="user-panel__name">{t("user.signedInAs", { name: me.display_name })}</p>
            <p className="user-panel__email">{me.email}</p>
            <RadioButtonGroup
              legendText={t("user.theme")}
              name="theme"
              orientation="vertical"
              valueSelected={choice}
              onChange={(value) => {
                setChoice(value as ThemeChoice);
              }}
            >
              <RadioButton id="theme-light" labelText={t("user.theme.light")} value="light" />
              <RadioButton id="theme-dark" labelText={t("user.theme.dark")} value="dark" />
              <RadioButton id="theme-system" labelText={t("user.theme.system")} value="system" />
            </RadioButtonGroup>
          </section>
        )}
      </HeaderPanel>
    </>
  );
}
