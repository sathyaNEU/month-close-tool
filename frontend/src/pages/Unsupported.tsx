// Shown instead of the UI in a browser without what it needs to show amounts exactly (support.ts).
import { t } from "../i18n/i18n";

export function Unsupported({ missing }: { missing: string[] }) {
  return (
    <main className="page-standalone" id="main-content">
      <h1 className="page-header__title">{t("unsupported.title")}</h1>
      <p>{t("unsupported.detail")}</p>
      <p className="muted">{t("unsupported.missing", { features: missing.join(", ") })}</p>
    </main>
  );
}
