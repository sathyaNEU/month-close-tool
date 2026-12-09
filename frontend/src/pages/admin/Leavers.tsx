// Leavers (Stage 13c, ADR-0029): a grantee who hasn't signed in for a while (dormant), or whom the workspace lists as
// inactive or not at all (gone). The app marks them; a reviewer decides what happens to their grants.

import { InlineNotification, Tag } from "@carbon/react";

import { useWorkspaceDirectory } from "../../api/queries";
import { formatDate } from "../../i18n/format";
import { t } from "../../i18n/i18n";

interface Marked {
  leaver?: "dormant" | "gone" | null;
  gone_reason?: "inactive" | "unknown" | null;
  last_seen_on?: string | null;
}

/** What the tag says about a grantee: nothing for someone still here. */
export function leaverLabel(item: Marked): string | null {
  if (item.leaver === "gone") return item.gone_reason === "inactive" ? t("leavers.inactive") : t("leavers.unlisted");
  if (item.leaver === "dormant") {
    return item.last_seen_on ? t("leavers.dormantSince", { date: formatDate(item.last_seen_on) }) : t("leavers.neverSeen");
  }
  return null;
}

export function LeaverTag({ item }: { item: Marked }) {
  const label = leaverLabel(item);
  if (label === null) return null;
  return (
    <Tag type={item.leaver === "gone" ? "red" : "warm-gray"} size="sm">
      {label}
    </Tag>
  );
}

/** Said on the access page when the app couldn't read the workspace's users at its last try, or read them and held
 * back from marking many people gone at once. */
export function DirectoryNotice() {
  const directory = useWorkspaceDirectory();
  const refused = directory.data?.refused ?? 0;
  if (directory.data?.readable === false) {
    return (
      <InlineNotification
        kind="info"
        lowContrast
        hideCloseButton
        title={t("leavers.directoryUnreadable.title")}
        subtitle={t("leavers.directoryUnreadable")}
      />
    );
  }
  if (refused > 0) {
    return (
      <InlineNotification
        kind="warning"
        lowContrast
        hideCloseButton
        title={t("leavers.refused.title")}
        subtitle={t("leavers.refused", { count: refused })}
      />
    );
  }
  return null;
}
