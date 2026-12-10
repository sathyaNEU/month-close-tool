// Closewise's mark and wordmark (Stage 14): two ledger columns closing into a check, in the brand colour.

import { Group, Text } from "@mantine/core";

import { PRODUCT } from "../app/brand";

export function Mark({ size = 28 }: { size?: number }) {
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true" focusable="false">
      <rect width="32" height="32" rx="8" fill="var(--mantine-color-closewise-7)" />
      <path d="M9 9v14" stroke="var(--mantine-color-closewise-1)" strokeWidth="2.5" strokeLinecap="round" />
      <path d="M15 9v6" stroke="var(--mantine-color-closewise-2)" strokeWidth="2.5" strokeLinecap="round" />
      <path
        d="M14 20.5l3.2 3.2L24 16.5"
        fill="none"
        stroke="#ffffff"
        strokeWidth="2.75"
        strokeLinecap="round"
        strokeLinejoin="round"
      />
    </svg>
  );
}

export function Logo() {
  return (
    <Group gap={8} wrap="nowrap">
      <Mark />
      <Text fw={700} fz={18} lh={1} c="var(--mantine-color-text)" style={{ letterSpacing: "-0.01em" }}>
        {PRODUCT}
      </Text>
    </Group>
  );
}
