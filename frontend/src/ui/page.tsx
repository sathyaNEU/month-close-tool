// Closewise's building blocks for a page (Stage 14): one way to head a page, frame a section, show a figure and a
// status, so every module reads alike.

import { Anchor, Badge, Breadcrumbs, Group, Paper, Stack, Text, Title, type MantineSpacing } from "@mantine/core";
import type { ReactNode } from "react";
import { Link } from "react-router";

import { statusColour } from "../app/brand";

export interface Crumb {
  label: string;
  to?: string;
}

/** A page's head: where it sits, its title, what it is about, and what can be done from it. */
export function PageHeader({
  title,
  subtitle,
  crumbs,
  actions,
  status,
}: {
  title: string;
  subtitle?: ReactNode;
  crumbs?: Crumb[];
  actions?: ReactNode;
  status?: ReactNode;
}) {
  return (
    <Stack gap={6} mb="lg">
      {crumbs !== undefined && crumbs.length > 0 && (
        <Breadcrumbs separator="/" separatorMargin={6} fz="sm">
          {crumbs.map((c) =>
            c.to === undefined ? (
              <Text key={c.label} size="sm" c="dimmed">
                {c.label}
              </Text>
            ) : (
              <Anchor key={c.label} component={Link} to={c.to} size="sm">
                {c.label}
              </Anchor>
            ),
          )}
        </Breadcrumbs>
      )}
      <Group justify="space-between" align="flex-start" wrap="wrap" gap="md">
        <Stack gap={4} style={{ minWidth: 0 }}>
          <Group gap="sm" align="center">
            <Title order={1} fz={28} fw={650} style={{ letterSpacing: "-0.015em" }}>
              {title}
            </Title>
            {status}
          </Group>
          {subtitle !== undefined && (
            <Text c="dimmed" size="sm">
              {subtitle}
            </Text>
          )}
        </Stack>
        {actions !== undefined && <Group gap="sm">{actions}</Group>}
      </Group>
    </Stack>
  );
}

/** A framed section of a page, with its heading and an optional action beside it. */
export function Panel({
  title,
  action,
  children,
  padding = "lg",
  headingLevel = 2,
}: {
  title?: string;
  action?: ReactNode;
  children: ReactNode;
  padding?: MantineSpacing;
  headingLevel?: 2 | 3;
}) {
  return (
    <Paper withBorder p={padding} radius="md" shadow="xs" component="section" aria-label={title}>
      {(title !== undefined || action !== undefined) && (
        <Group justify="space-between" mb="md" wrap="nowrap">
          {title !== undefined && (
            <Title order={headingLevel} fz={16} fw={650}>
              {title}
            </Title>
          )}
          {action}
        </Group>
      )}
      {children}
    </Paper>
  );
}

/** One figure that matters, what it counts, and where to act on it. */
export function StatCard({
  label,
  value,
  hint,
  to,
  tone = "default",
}: {
  label: string;
  value: ReactNode;
  hint?: ReactNode;
  to?: string;
  tone?: "default" | "attention";
}) {
  const body = (
    <Stack gap={6}>
      <Title order={2} fz={13} fw={600} c="dimmed" tt="none">
        {label}
      </Title>
      <Text fz={32} fw={700} lh={1.1} c={tone === "attention" ? "orange.7" : undefined} style={{ fontVariantNumeric: "tabular-nums" }}>
        {value}
      </Text>
      {hint !== undefined && (
        <Text size="xs" c="dimmed">
          {hint}
        </Text>
      )}
    </Stack>
  );
  return to === undefined ? (
    <Paper withBorder p="lg" radius="md" shadow="xs">
      {body}
    </Paper>
  ) : (
    <Paper
      withBorder
      p="lg"
      radius="md"
      shadow="xs"
      component={Link}
      to={to}
      className="cw-stat-link"
      style={{ textDecoration: "none", color: "inherit", display: "block" }}
    >
      {body}
    </Paper>
  );
}

/** A status, coloured as it is everywhere in the product. */
export function StatusBadge({ status, label }: { status: string; label: string }) {
  return (
    <Badge color={statusColour(status)} variant="light" radius="sm" tt="none" fw={600}>
      {label}
    </Badge>
  );
}

/** What a section shows when there is nothing in it. */
export function Empty({ children }: { children: ReactNode }) {
  return (
    <Text c="dimmed" size="sm" py="xs">
      {children}
    </Text>
  );
}
