// Closewise's building blocks for a page (Stage 14): one way to head a page, frame a section, show a figure and a
// status, so every module reads alike.

import {
  Alert,
  Anchor,
  Badge,
  Box,
  Breadcrumbs,
  Button,
  Group,
  Modal,
  Paper,
  Stack,
  Table,
  Text,
  Title,
  type MantineSpacing,
} from "@mantine/core";
import type { ReactNode } from "react";
import { Link } from "react-router";

import { statusColour } from "../app/brand";
import { t } from "../i18n/i18n";

export interface Crumb {
  label: string;
  to?: string;
}

/** A page's head: where it sits, its title, what it is about, and what can be done from it. ``children`` show above
 * the title: a page not yet moved to ``crumbs`` puts its own breadcrumb there. */
export function PageHeader({
  title,
  subtitle,
  crumbs,
  actions,
  status,
  children,
}: {
  title: string;
  subtitle?: ReactNode;
  crumbs?: Crumb[];
  actions?: ReactNode;
  status?: ReactNode;
  children?: ReactNode;
}) {
  return (
    <Stack gap={6} mb="lg" component="header">
      {children}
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

export interface Fact {
  label: string;
  value: ReactNode;
  key?: string;
}

/** What something is, as label and value pairs (a definition list): the facts of a journal, a batch, a schedule. */
export function Facts({ items }: { items: Fact[] }) {
  return (
    <dl className="cw-facts">
      {items.map((fact) => (
        <div key={fact.key ?? fact.label} className="cw-facts__row">
          <dt>{fact.label}</dt>
          <dd>{fact.value}</dd>
        </div>
      ))}
    </dl>
  );
}

/** What a move did, said where the eye is, until the person closes it. Read out politely by screen readers. */
export function Notice({ children, onClose }: { children: ReactNode; onClose: () => void }) {
  return (
    <div aria-live="polite">
      <Alert color="teal" variant="light" withCloseButton closeButtonLabel={t("app.closeNotice")} onClose={onClose} my="sm">
        <Text size="sm" fw={600}>
          {children}
        </Text>
      </Alert>
    </div>
  );
}

export interface TableColumn<T> {
  key: string;
  header: ReactNode;
  cell: (row: T) => ReactNode;
  numeric?: boolean;
  width?: number | string;
}

/** A short list of records with something to do on each row (add, remove, decide): a plain table, which keyboards
 * and screen readers work row by row. Lists to browse, sort and filter are DataGrids. */
export function RecordTable<T>({
  label,
  rows,
  columns,
  rowKey,
}: {
  label: string;
  rows: T[];
  columns: TableColumn<T>[];
  rowKey: (row: T) => string;
}) {
  return (
    <Box className="table-scroll" role="region" aria-label={label} tabIndex={0}>
      <Table aria-label={label} verticalSpacing="sm" horizontalSpacing="md" highlightOnHover className="cw-table">
        <Table.Thead>
          <Table.Tr>
            {columns.map((c) => (
              <Table.Th key={c.key} ta={c.numeric === true ? "right" : undefined} w={c.width}>
                {c.header}
              </Table.Th>
            ))}
          </Table.Tr>
        </Table.Thead>
        <Table.Tbody>
          {rows.map((row) => (
            <Table.Tr key={rowKey(row)}>
              {columns.map((c) => (
                <Table.Td
                  key={c.key}
                  ta={c.numeric === true ? "right" : undefined}
                  style={c.numeric === true ? { fontVariantNumeric: "tabular-nums" } : undefined}
                >
                  {c.cell(row)}
                </Table.Td>
              ))}
            </Table.Tr>
          ))}
        </Table.Tbody>
      </Table>
    </Box>
  );
}

/** A file chooser that is a real, labelled file input: the label looks like a button and opens the browser's file
 * dialog, and the input stays in reach of the keyboard and of tests (``getByLabel``). Choosing the same file again
 * counts as a new choice. */
export function FilePicker({
  id,
  label,
  accept,
  disabled = false,
  onFile,
}: {
  id: string;
  label: string;
  accept: string;
  disabled?: boolean;
  onFile: (file: File | undefined) => void;
}) {
  return (
    <span className="cw-file-picker">
      <input
        id={id}
        type="file"
        accept={accept}
        disabled={disabled}
        className="cw-file-picker__input"
        onChange={(event) => {
          onFile(event.currentTarget.files?.[0]);
          event.currentTarget.value = "";
        }}
      />
      <Button component="label" htmlFor={id} variant="default" disabled={disabled}>
        {label}
      </Button>
    </span>
  );
}

/** Ask before an act that can't simply be undone (revoke, retire, end): the act's own name on the button that does
 * it, and a way back. */
export function ConfirmDialog({
  opened,
  title,
  children,
  confirmLabel,
  danger = true,
  busy = false,
  onConfirm,
  onClose,
}: {
  opened: boolean;
  title: string;
  children?: ReactNode;
  confirmLabel: string;
  danger?: boolean;
  busy?: boolean;
  onConfirm: () => void;
  onClose: () => void;
}) {
  return (
    <Modal opened={opened} onClose={onClose} title={title} closeButtonProps={{ "aria-label": t("app.close") }}>
      <Stack gap="md">
        {children !== undefined && <Text size="sm">{children}</Text>}
        <Group justify="flex-end" gap="sm">
          <Button variant="default" onClick={onClose}>
            {t("journal.confirm.back")}
          </Button>
          <Button color={danger ? "red" : undefined} loading={busy} onClick={onConfirm}>
            {confirmLabel}
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}
