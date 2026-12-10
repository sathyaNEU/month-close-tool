// The frame around every page (Stage 14, Closewise): a top bar with the mark, the working context (entity and period)
// and the person's menu, and a navigation grouped by module, each entry shown only to whoever may use it. It loads who
// is signed in first; a 401 shows the signed-out page.

import { Analytics, Book, ChartLine, DocumentTasks, Home, ListChecked, Matching, Settings, UserAvatar } from "../ui/icons";
import {
  ActionIcon,
  AppShell,
  Box,
  Burger,
  Group,
  Menu,
  NavLink,
  ScrollArea,
  Select,
  Stack,
  Text,
  UnstyledButton,
} from "@mantine/core";
import { useDisclosure } from "@mantine/hooks";
import type { ComponentType } from "react";
import { Link, Outlet, useLocation } from "react-router";

import { isApiError } from "../api/problem";
import { usePeriods, useWhoAmI } from "../api/queries";
import { Loading, ProblemNotice } from "../components/common";
import { formatPeriod } from "../i18n/format";
import { t, type MessageKey } from "../i18n/i18n";
import { SignedOut } from "../pages/SignedOut";
import { Logo } from "../ui/Logo";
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

interface Entry {
  to: string;
  label: MessageKey;
  end?: boolean;
  shown: boolean;
}

interface Module {
  label: MessageKey;
  icon: ComponentType<{ size?: number }>;
  entries: Entry[];
}

function isActive(pathname: string, to: string, end = false): boolean {
  return end ? pathname === to : pathname === to || pathname.startsWith(`${to}/`);
}

function ModuleNav({ module }: { module: Module }) {
  const { pathname } = useLocation();
  const shown = module.entries.filter((e) => e.shown);
  if (shown.length === 0) return null;
  const Icon = module.icon;
  const [first] = shown;
  if (module.entries.length === 1 && first !== undefined) {
    // A module of one page is a link to that page, under the module's name.
    const active = isActive(pathname, first.to, first.end);
    return (
      <NavLink
        component={Link}
        to={first.to}
        label={t(module.label)}
        leftSection={<Icon size={18} />}
        active={active}
        aria-current={active ? "page" : undefined}
      />
    );
  }
  // A module of several pages folds open, and starts open when it holds the page shown. A button, so the keyboard
  // reaches it (Mantine's default is an anchor without an address, which it doesn't).
  const opened = shown.some((e) => isActive(pathname, e.to, e.end));
  return (
    <NavLink
      component="button"
      label={t(module.label)}
      leftSection={<Icon size={18} />}
      defaultOpened={opened}
      childrenOffset={30}
    >
      {shown.map((e) => {
        const active = isActive(pathname, e.to, e.end);
        return (
          <NavLink
            key={e.to}
            component={Link}
            to={e.to}
            label={t(e.label)}
            active={active}
            aria-current={active ? "page" : undefined}
          />
        );
      })}
    </NavLink>
  );
}

function Frame() {
  const workspace = useWorkspace();
  const [opened, { toggle, close }] = useDisclosure();
  const reads = workspace.can("journal.read");
  const exports = workspace.can("journal.export");
  const delegates = workspace.can("journal.delegate");
  const configures = workspace.can("config.read");
  const administers = workspace.can("access.read", "GLOBAL");
  const audits = workspace.can("audit.read");
  const reviewsAccess = workspace.can("access.read"); // Stage 11a: anyone who may see some of the access
  const personal = workspace.can("pii.read") || workspace.can("pii.erase", "GLOBAL"); // Stage 11d
  const modules: Module[] = [
    { label: "nav.home", icon: Home, entries: [{ to: "/", label: "nav.home", end: true, shown: true }] },
    {
      label: "nav.module.reconciliations",
      icon: DocumentTasks,
      entries: [
        { to: "/reconciliations", label: "nav.reconciliations", shown: reads },
        { to: "/action-plans", label: "nav.actionPlans", shown: reads }, // Stage 17c-1
      ],
    },
    {
      label: "nav.module.matching", // Stage 15c
      icon: Matching,
      entries: [
        { to: "/matching/sets", label: "nav.matchSets", shown: configures },
        { to: "/matching/data-sources", label: "nav.dataSources", shown: configures },
        { to: "/matching/tables", label: "nav.matchingTables", shown: configures }, // Stage 15e-2
        { to: "/matching/runs", label: "nav.matchingRuns", shown: workspace.can("matching.read") },
        { to: "/matching/exceptions", label: "nav.matchingExceptions", shown: workspace.can("matching.read") },
      ],
    },
    {
      label: "nav.module.journals",
      icon: Book,
      entries: [
        { to: "/journals", label: "nav.journals", shown: reads },
        { to: "/approvals", label: "nav.approvals", shown: reads },
        { to: "/batches", label: "nav.batches", shown: reads },
        { to: "/recurring", label: "nav.recurring", shown: reads },
        { to: "/journal-rules", label: "nav.rules", shown: reads }, // Stage 16b-3
        { to: "/journaling", label: "nav.definitions", shown: configures }, // Stage 16e-3
        { to: "/delegations", label: "nav.delegations", shown: delegates },
      ],
    },
    {
      label: "nav.module.tasks",
      icon: ListChecked,
      entries: [
        { to: "/close", label: "nav.checklist", shown: reads },
        { to: "/periods", label: "nav.periods", shown: reads },
      ],
    },
    {
      label: "nav.module.variance",
      icon: ChartLine,
      entries: [{ to: "/flux", label: "nav.flux", shown: reads }],
    },
    {
      label: "nav.module.reporting",
      icon: Analytics,
      entries: [
        { to: "/ledger", label: "nav.ledger", shown: reads },
        { to: "/tie-outs", label: "nav.tieouts", shown: reads && exports },
        { to: "/extracts", label: "nav.extracts", shown: reads && exports }, // Stage 16c
        { to: "/runs", label: "nav.runs", shown: reads },
      ],
    },
    {
      label: "nav.admin",
      icon: Settings,
      entries: [
        { to: "/admin/configurations", label: "nav.configurations", shown: configures },
        { to: "/admin/access", label: "nav.access", shown: administers },
        { to: "/admin/access-reviews", label: "nav.accessReviews", shown: reviewsAccess },
        { to: "/admin/audit", label: "nav.audit", shown: audits },
        { to: "/admin/personal-data", label: "nav.personalData", shown: personal },
      ],
    },
  ];
  return (
    <AppShell
      header={{ height: 60 }}
      navbar={{ width: 272, breakpoint: "md", collapsed: { mobile: !opened } }}
      padding={0}
      className="cw-shell"
    >
      <a className="cw-skip-link" href="#main-content">
        {t("app.skipToContent")}
      </a>
      <AppShell.Header component="header" aria-label={t("app.name")} className="cw-header">
        <Group h="100%" px="md" justify="space-between" wrap="nowrap">
          <Group gap="sm" wrap="nowrap">
            <Burger opened={opened} onClick={toggle} hiddenFrom="md" size="sm" aria-label={t("nav.label")} />
            <UnstyledButton component={Link} to="/" aria-label={t("app.name")}>
              <Logo />
            </UnstyledButton>
          </Group>
          <Group gap="md" wrap="nowrap">
            <ContextBar />
            <UserMenu />
          </Group>
        </Group>
      </AppShell.Header>
      <AppShell.Navbar p="xs" component="nav" aria-label={t("nav.label")} className="cw-navbar">
        <AppShell.Section grow component={ScrollArea}>
          <Stack gap={2} onClick={close}>
            {modules.map((m) => (
              <ModuleNav key={m.label} module={m} />
            ))}
          </Stack>
        </AppShell.Section>
      </AppShell.Navbar>
      <AppShell.Main id="main-content" tabIndex={-1} className="app-content cw-main">
        <Outlet />
      </AppShell.Main>
    </AppShell>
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
    <Group component="section" aria-label={t("context.label")} gap="xs" wrap="nowrap" visibleFrom="sm">
      <Select
        id="context-entity"
        label={t("context.entity")}
        size="xs"
        w={150}
        allowDeselect={false}
        data={[
          { value: "", label: t("context.allEntities") },
          ...workspace.entities.map((e) => ({ value: e, label: e })),
        ]}
        value={workspace.entity ?? ""}
        onChange={(value) => {
          workspace.setEntity(value === null || value === "" ? undefined : value);
        }}
        comboboxProps={{ withinPortal: true }}
        styles={{ root: { display: "flex", alignItems: "center", gap: 6 }, label: { marginBottom: 0 } }}
      />
      <Select
        id="context-period"
        label={t("context.period")}
        size="xs"
        w={190}
        allowDeselect={false}
        data={[
          { value: "", label: t("context.allPeriods") },
          ...options.map((p) => ({ value: p, label: formatPeriod(p) })),
        ]}
        value={workspace.period ?? ""}
        onChange={(value) => {
          workspace.setPeriod(value === null || value === "" ? undefined : value);
        }}
        comboboxProps={{ withinPortal: true }}
        styles={{ root: { display: "flex", alignItems: "center", gap: 6 }, label: { marginBottom: 0 } }}
      />
    </Group>
  );
}

function UserMenu() {
  const { me } = useWorkspace();
  const [choice, setChoice] = useThemeChoice();
  const themes: [ThemeChoice, MessageKey][] = [
    ["light", "user.theme.light"],
    ["dark", "user.theme.dark"],
    ["system", "user.theme.system"],
  ];
  return (
    <Menu position="bottom-end" width={260} withinPortal>
      <Menu.Target>
        <ActionIcon variant="subtle" color="gray" size="lg" radius="xl" aria-label={t("user.menu")}>
          <UserAvatar size={22} />
        </ActionIcon>
      </Menu.Target>
      <Menu.Dropdown aria-label={t("user.menu")}>
        <Box px="sm" py={6}>
          <Text fw={600} size="sm">
            {t("user.signedInAs", { name: me.display_name })}
          </Text>
          <Text size="xs" c="dimmed">
            {me.email}
          </Text>
        </Box>
        <Menu.Divider />
        <Menu.Label>{t("user.theme")}</Menu.Label>
        {themes.map(([value, label]) => (
          <Menu.Item
            key={value}
            role="menuitemradio"
            aria-checked={choice === value}
            onClick={() => {
              setChoice(value);
            }}
            rightSection={choice === value ? <Text size="xs">✓</Text> : null}
          >
            {t(label)}
          </Menu.Item>
        ))}
      </Menu.Dropdown>
    </Menu>
  );
}
