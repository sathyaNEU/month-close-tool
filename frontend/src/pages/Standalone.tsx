// A page outside the frame (Stage 14): signed out, an unsupported browser, a failure to load. The mark, then the page.

import { Paper, Stack } from "@mantine/core";
import type { ReactNode } from "react";

import { Logo } from "../ui/Logo";

export function Standalone({ children }: { children: ReactNode }) {
  return (
    <main className="page-standalone" id="main-content">
      <Stack gap="xl">
        <Logo />
        <Paper withBorder radius="md" p="xl" shadow="sm">
          <Stack gap="md">{children}</Stack>
        </Paper>
      </Stack>
    </main>
  );
}
