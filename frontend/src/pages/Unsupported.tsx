// Shown instead of the UI in a browser without what it needs to show amounts exactly (support.ts).

import { Text, Title } from "@mantine/core";

import { t } from "../i18n/i18n";
import { Standalone } from "./Standalone";

export function Unsupported({ missing }: { missing: string[] }) {
  return (
    <Standalone>
      <Title order={1} fz={26}>
        {t("unsupported.title")}
      </Title>
      <Text>{t("unsupported.detail")}</Text>
      <Text size="sm" c="dimmed">
        {t("unsupported.missing", { features: missing.join(", ") })}
      </Text>
    </Standalone>
  );
}
