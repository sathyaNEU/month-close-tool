// Shown when the API says nobody is signed in. In a Databricks App the Apps proxy signs everyone in first, so this is
// rare there; locally, devproxy's dev login stands in for it.

import { Button, ButtonSet } from "@carbon/react";

import { t } from "../i18n/i18n";

const DEV_USERS = ["alice", "bob", "carol", "dave", "erin"];

export function SignedOut() {
  return (
    <main className="page-standalone" id="main-content">
      <h1 className="page-header__title">{t("signedOut.title")}</h1>
      <p>{t("signedOut.detail")}</p>
      {import.meta.env.DEV && (
        <section aria-labelledby="dev-login">
          <h2 id="dev-login" className="section-title">
            {t("signedOut.dev")}
          </h2>
          <ButtonSet>
            {DEV_USERS.map((user) => (
              <Button
                key={user}
                kind="tertiary"
                size="sm"
                onClick={() => {
                  void fetch(`/__dev/login/${user}`).then(() => {
                    window.location.reload();
                  });
                }}
              >
                {user}
              </Button>
            ))}
          </ButtonSet>
        </section>
      )}
      <Button
        kind="primary"
        onClick={() => {
          window.location.reload();
        }}
      >
        {t("app.reload")}
      </Button>
    </main>
  );
}
