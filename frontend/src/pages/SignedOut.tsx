// Shown when the API says nobody is signed in. In a Databricks App the Apps proxy signs everyone in first, so this is
// rare there; locally, devproxy's dev login stands in for it.

import { Button, Group, Stack, Text, Title } from "@mantine/core";

import { t } from "../i18n/i18n";
import { Standalone } from "./Standalone";

const DEV_USERS = ["alice", "bob", "carol", "dave", "erin"];

export function SignedOut() {
  return (
    <Standalone>
      <Title order={1} fz={26}>
        {t("signedOut.title")}
      </Title>
      <Text>{t("signedOut.detail")}</Text>
      {import.meta.env.DEV && (
        <Stack gap="xs" component="section" aria-labelledby="dev-login">
          <Title order={2} fz={15} id="dev-login">
            {t("signedOut.dev")}
          </Title>
          <Group gap="xs">
            {DEV_USERS.map((user) => (
              <Button
                key={user}
                variant="default"
                size="xs"
                onClick={() => {
                  void fetch(`/__dev/login/${user}`).then(() => {
                    window.location.reload();
                  });
                }}
              >
                {user}
              </Button>
            ))}
          </Group>
        </Stack>
      )}
      <Group>
        <Button
          onClick={() => {
            window.location.reload();
          }}
        >
          {t("app.reload")}
        </Button>
      </Group>
    </Standalone>
  );
}
