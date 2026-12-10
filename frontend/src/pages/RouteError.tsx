// A page that failed to load or render: what went wrong, and a way back.

import { Anchor, Title } from "@mantine/core";
import { isRouteErrorResponse, Link, useRouteError } from "react-router";

import { ProblemNotice } from "../components/common";
import { t } from "../i18n/i18n";
import { NotFound } from "./NotFound";
import { Standalone } from "./Standalone";

export function RouteError() {
  const error = useRouteError();
  if (isRouteErrorResponse(error) && error.status === 404) return <NotFound />;
  return (
    <Standalone>
      <Title order={1} fz={26}>
        {t("problem.unexpected.title")}
      </Title>
      <ProblemNotice
        error={error}
        onRetry={() => {
          window.location.reload();
        }}
      />
      <Anchor component={Link} to="/">
        {t("notFound.home")}
      </Anchor>
    </Standalone>
  );
}
