// An address the UI doesn't have: say so, and offer the way home.

import { Anchor } from "@mantine/core";
import { Link } from "react-router";

import { PageHeader } from "../components/common";
import { t } from "../i18n/i18n";

export function NotFound() {
  return (
    <>
      <PageHeader title={t("notFound.title")} subtitle={t("notFound.detail")} />
      <Anchor component={Link} to="/">
        {t("notFound.home")}
      </Anchor>
    </>
  );
}
