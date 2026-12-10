// Paged lists (Stage 12a): a list that grows with people or time comes a page at a time. The server gives each page a
// cursor for the next; the pager keeps the cursors that led to the page shown, so it can go back, and starts again at
// page one when the list's filters change.

import { Button, Group, Text } from "@mantine/core";
import { useEffect, useState } from "react";

import { t } from "../i18n/i18n";

export interface PagerState {
  cursor: string | undefined;
  page: number;
  next: (cursor: string) => void;
  previous: () => void;
}

/** The page of a list with these filters: its cursor (none for the first page) and moves to the next and back. */
export function usePager(filters: unknown): PagerState {
  const key = JSON.stringify(filters);
  const [state, setState] = useState<{ key: string; cursors: string[] }>({ key, cursors: [] });
  const cursors = state.key === key ? state.cursors : []; // a change of filters starts again at page one
  return {
    cursor: cursors.at(-1),
    page: cursors.length + 1,
    next: (cursor) => {
      setState({ key, cursors: [...cursors, cursor] });
    },
    previous: () => {
      setState({ key, cursors: cursors.slice(0, -1) });
    },
  };
}

/** Previous and next for a paged list; nothing when the list fits on its first page. */
export function Pager({ pager, nextCursor, busy = false, label }: {
  pager: PagerState;
  nextCursor: string | null | undefined;
  busy?: boolean;
  /** What the list is, where a page shows more than one paged list (Stage 15d): each pager is named apart. */
  label?: string;
}) {
  if (pager.page === 1 && !nextCursor) return null;
  return (
    <Group
      component="nav"
      aria-label={label === undefined ? t("pager.label", { page: pager.page }) : t("pager.labelOf", { list: label, page: pager.page })}
      justify="flex-end"
      gap="xs"
      mt="sm"
      className="pager"
    >
      <Button variant="subtle" size="xs" disabled={pager.page === 1} onClick={pager.previous}>
        {t("pager.previous")}
      </Button>
      <Text size="sm" c="dimmed">
        {t("pager.page", { page: pager.page })}
      </Text>
      <Button
        variant="subtle"
        size="xs"
        disabled={!nextCursor || busy}
        onClick={() => {
          if (nextCursor) pager.next(nextCursor);
        }}
      >
        {t("pager.next")}
      </Button>
    </Group>
  );
}

/** A value that settles: it follows ``value`` once ``ms`` pass without a change (a search sent as typing pauses). */
export function useDebounced<T>(value: T, ms = 300): T {
  const [settled, setSettled] = useState(value);
  useEffect(() => {
    const timer = setTimeout(() => {
      setSettled(value);
    }, ms);
    return () => {
      clearTimeout(timer);
    };
  }, [value, ms]);
  return settled;
}
