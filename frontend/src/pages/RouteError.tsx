// A page that failed to load or render: what went wrong, and a way back.
import { isRouteErrorResponse, Link, useRouteError } from "react-router";

import { PageHeader, ProblemNotice } from "../components/common";
import { t } from "../i18n/i18n";
import { NotFound } from "./NotFound";

export function RouteError() {
  const error = useRouteError();
  if (isRouteErrorResponse(error) && error.status === 404) return <NotFound />;
  return (
    <main className="page-standalone" id="main-content">
      <PageHeader title={t("problem.unexpected.title")} />
      <ProblemNotice
        error={error}
        onRetry={() => {
          window.location.reload();
        }}
      />
      <Link to="/">{t("notFound.home")}</Link>
    </main>
  );
}
