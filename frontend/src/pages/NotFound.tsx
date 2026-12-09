import { Link } from "react-router";

import { PageHeader } from "../components/common";
import { t } from "../i18n/i18n";

export function NotFound() {
  return (
    <>
      <PageHeader title={t("notFound.title")} subtitle={t("notFound.detail")} />
      <Link to="/">{t("notFound.home")}</Link>
    </>
  );
}
