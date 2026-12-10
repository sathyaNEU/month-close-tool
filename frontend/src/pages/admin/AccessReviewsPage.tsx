// Access reviews (Stage 11a; Closewise's design since Stage 14): every role assignment in scope, kept or revoked by
// someone accountable for it. A platform administrator opens and closes a review; an entity's controller decides its
// items, and nobody decides their own access (the server's rules).

import { Add } from "@carbon/icons-react";
import {
  Alert,
  Anchor,
  Badge,
  Button,
  Checkbox,
  Group,
  Modal,
  Paper,
  Stack,
  Switch,
  Text,
  Textarea,
  TextInput,
  VisuallyHidden,
} from "@mantine/core";
import { useState, type ReactNode } from "react";
import { Link, useParams } from "react-router";

import { useAccessReview, useAccessReviewChanges, useAccessReviews } from "../../api/queries";
import type { AccessReview, AccessReviewGroupItem, AccessReviewItem } from "../../api/types";
import { useWorkspace } from "../../app/workspace";
import { Loading, PageHeader, PersonName, ProblemNotice } from "../../components/common";
import { Pager, usePager } from "../../components/Pager";
import { formatDate, formatDateTime } from "../../i18n/format";
import { t } from "../../i18n/i18n";
import { Empty, Panel, RecordTable, type Crumb } from "../../ui/page";
import { LeaverTag } from "./Leavers";

const GLOBAL = "GLOBAL";
const CRUMBS: Crumb[] = [{ label: t("nav.admin") }, { label: t("reviews.title"), to: "/admin/access-reviews" }];

export function AccessReviewsPage() {
  const workspace = useWorkspace();
  const reviews = useAccessReviews();
  const [opening, setOpening] = useState(false);
  if (!workspace.can("access.read")) {
    return <PageHeader title={t("reviews.title")} subtitle={t("reviews.notAllowed")} crumbs={CRUMBS.slice(0, 1)} />;
  }
  const items = reviews.data?.items ?? [];
  const mayOpen = workspace.can("access.grant", GLOBAL) && !items.some((r) => r.status === "open");
  return (
    <>
      <PageHeader
        title={t("reviews.title")}
        subtitle={t("reviews.intro")}
        crumbs={CRUMBS.slice(0, 1)}
        actions={
          mayOpen && (
            <Button
              leftSection={<Add size={16} />}
              onClick={() => {
                setOpening(true);
              }}
            >
              {t("reviews.open")}
            </Button>
          )
        }
      />
      {reviews.isPending ? (
        <Loading />
      ) : reviews.isError ? (
        <ProblemNotice error={reviews.error} onRetry={() => void reviews.refetch()} />
      ) : items.length === 0 ? (
        <Paper withBorder radius="md" p="xl">
          <Empty>{t("reviews.empty")}</Empty>
        </Paper>
      ) : (
        <Paper withBorder radius="md" p="md" shadow="xs">
          <RecordTable
            label={t("reviews.title")}
            rows={items}
            rowKey={(r) => r.review_id}
            columns={[
              {
                key: "review",
                header: t("reviews.col.review"),
                cell: (r) => (
                  <Anchor component={Link} to={`/admin/access-reviews/${r.review_id}`} size="sm" fw={600}>
                    {t("reviews.openedOn", { when: formatDateTime(r.opened_at) })}
                  </Anchor>
                ),
              },
              { key: "scopes", header: t("reviews.col.scopes"), cell: (r) => r.scopes.join(", ") },
              { key: "due", header: t("reviews.col.due"), cell: (r) => formatDate(r.due_on) },
              {
                key: "status",
                header: t("reviews.col.status"),
                cell: (r) => (
                  <Badge color={r.status === "open" ? "blue" : "gray"} variant="light" radius="sm" tt="none">
                    {r.status === "open" ? t("reviews.status.open") : t("reviews.status.closed")}
                  </Badge>
                ),
              },
              {
                key: "items",
                header: t("reviews.col.items"),
                cell: (r) =>
                  r.status === "closed" ? t("reviews.revokedOf", { revoked: r.revoked ?? 0, count: r.item_count }) : r.item_count,
              },
            ]}
          />
        </Paper>
      )}
      {opening && (
        <OpenReview
          entities={workspace.entitiesWhere("access.read")}
          onDone={() => {
            setOpening(false);
          }}
        />
      )}
    </>
  );
}

function OpenReview({ entities, onDone }: { entities: string[]; onDone: () => void }) {
  const { open } = useAccessReviewChanges();
  const [scopes, setScopes] = useState<string[]>([...entities, GLOBAL]);
  const [due, setDue] = useState("");
  return (
    <Modal opened onClose={onDone} title={t("reviews.open")} closeButtonProps={{ "aria-label": t("app.close") }} size="lg">
      <Stack gap="md">
        <Checkbox.Group label={t("reviews.scopes")} value={scopes} onChange={setScopes}>
          <Group gap="md" mt={6}>
            {[...entities, GLOBAL].map((scope) => (
              <Checkbox key={scope} id={`scope-${scope}`} value={scope} label={scope === GLOBAL ? t("reviews.global") : scope} />
            ))}
          </Group>
        </Checkbox.Group>
        <TextInput
          id="review-due"
          type="date"
          label={t("reviews.dueOn")}
          value={due}
          w={220}
          onChange={(event) => {
            setDue(event.currentTarget.value);
          }}
        />
        {open.error !== null && <ProblemNotice error={open.error} />}
        <Group justify="flex-end" gap="sm">
          <Button variant="default" onClick={onDone}>
            {t("journal.confirm.back")}
          </Button>
          <Button
            disabled={scopes.length === 0 || due === ""}
            loading={open.isPending}
            onClick={() => {
              open.mutate({ scopes, due_on: due }, { onSuccess: onDone });
            }}
          >
            {t("reviews.open")}
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}

/** One review: its items, the decisions the caller may make, and, for an administrator, closing it. Stage 12a: the
 * items a page at a time, or only those still to decide. */
export function AccessReviewPage() {
  const { reviewId = "" } = useParams();
  const workspace = useWorkspace();
  const [undecided, setUndecided] = useState(false);
  const pager = usePager({ reviewId, undecided });
  const review = useAccessReview(reviewId, { undecided, ...(pager.cursor ? { cursor: pager.cursor } : {}) });
  const { close } = useAccessReviewChanges();
  if (review.isPending) return <Loading />;
  if (review.isError) return <ProblemNotice error={review.error} onRetry={() => void review.refetch()} />;
  const r = review.data;
  const mayClose = r.status === "open" && workspace.can("access.grant", GLOBAL);
  return (
    <>
      <PageHeader
        title={t("reviews.reviewOf", { scopes: r.scopes.join(", ") })}
        subtitle={
          r.status === "open"
            ? t("reviews.openSubtitle", { due: formatDate(r.due_on), undecided: r.undecided })
            : t("reviews.closedSubtitle", { when: formatDateTime(r.closed_at ?? ""), revoked: r.revoked ?? 0 })
        }
        crumbs={CRUMBS}
        actions={
          mayClose && (
            <Button
              color="red"
              disabled={r.undecided > 0}
              loading={close.isPending}
              onClick={() => {
                close.mutate(r.review_id);
              }}
            >
              {t("reviews.close")}
            </Button>
          )
        }
      />
      <Stack gap="lg">
        {mayClose && r.undecided > 0 && (
          <Alert color="blue" variant="light">
            {t("reviews.closeWaits", { count: r.undecided })}
          </Alert>
        )}
        {close.error !== null && <ProblemNotice error={close.error} />}
        <Panel title={t("reviews.items")}>
          <Stack gap="sm">
            <Switch
              id="review-undecided"
              label={t("reviews.undecidedOnly")}
              checked={undecided}
              onChange={(event) => {
                setUndecided(event.currentTarget.checked);
              }}
            />
            <Items review={r} />
            <Pager pager={pager} nextCursor={r.next_cursor} busy={review.isPlaceholderData} />
          </Stack>
        </Panel>
        <GroupItems review={r} />
      </Stack>
    </>
  );
}

/** A decision as the row shows it: still to make, or kept or revoked by whom and why. */
function Decision({ item }: { item: AccessReviewItem | AccessReviewGroupItem }) {
  if (item.decision === null) {
    return (
      <Badge color="yellow" variant="light" radius="sm" tt="none">
        {t("reviews.undecided")}
      </Badge>
    );
  }
  return (
    <Stack gap={2}>
      <Group>
        <Badge color={item.decision === "keep" ? "teal" : "red"} variant="light" radius="sm" tt="none">
          {item.decision === "keep" ? t("reviews.decision.keep") : t("reviews.decision.revoke")}
        </Badge>
      </Group>
      <Text size="xs" c="dimmed">
        <PersonName id={item.decided_by} />
        {item.reason !== null && `: ${item.reason}`}
      </Text>
    </Stack>
  );
}

/** Keep or revoke, the item named for screen readers. */
function DecideButtons({ named, busy, onKeep, onRevoke }: {
  named: string;
  busy: boolean;
  onKeep: () => void;
  onRevoke: () => void;
}) {
  return (
    <Group gap={4} wrap="nowrap">
      <Button variant="light" size="compact-sm" disabled={busy} onClick={onKeep}>
        {t("reviews.keep")}
        <VisuallyHidden> {named}</VisuallyHidden>
      </Button>
      <Button variant="subtle" color="red" size="compact-sm" disabled={busy} onClick={onRevoke}>
        {t("reviews.revoke")}
        <VisuallyHidden> {named}</VisuallyHidden>
      </Button>
    </Group>
  );
}

function Items({ review }: { review: AccessReview }) {
  const [revoking, setRevoking] = useState<AccessReviewItem | null>(null);
  const { decide } = useAccessReviewChanges();
  if (review.items.length === 0) return <Empty>{t("reviews.noItems")}</Empty>;
  return (
    <>
      <RecordTable
        label={t("reviews.items")}
        rows={review.items}
        rowKey={(item) => item.assignment_id}
        columns={[
          {
            key: "person",
            header: t("access.col.person"),
            cell: (item) => (
              <>
                <PersonName id={item.user_id} />
                <LeaverTag item={item} />
                {item.leaver !== null && item.last_groups.length > 0 && (
                  <Text size="xs" c="dimmed">
                    {t("leavers.lastGroups", { groups: item.last_groups.join(", ") })}
                  </Text>
                )}
              </>
            ),
          },
          { key: "role", header: t("access.col.role"), cell: (item) => item.role },
          { key: "scope", header: t("access.col.scope"), cell: (item) => item.scope },
          { key: "granted", header: t("access.col.granted"), cell: (item) => formatDateTime(item.granted_at) },
          { key: "decision", header: t("reviews.col.decision"), cell: (item) => <Decision item={item} /> },
          {
            key: "actions",
            header: t("reviews.col.actions"),
            cell: (item) =>
              item.may_decide && (
                <DecideButtons
                  named={`${item.user_id} ${item.role} ${item.scope}`}
                  busy={decide.isPending}
                  onKeep={() => {
                    decide.mutate({ reviewId: review.review_id, assignmentId: item.assignment_id, decision: "keep" });
                  }}
                  onRevoke={() => {
                    setRevoking(item);
                  }}
                />
              ),
          },
        ]}
      />
      {decide.error !== null && <ProblemNotice error={decide.error} />}
      {revoking !== null && (
        <RevokeDialog
          title={t("reviews.revokeTitle", { role: revoking.role, scope: revoking.scope })}
          who={<PersonName id={revoking.user_id} />}
          busy={decide.isPending}
          error={decide.error}
          onClose={() => {
            setRevoking(null);
          }}
          onRevoke={(reason) => {
            decide.mutate(
              { reviewId: review.review_id, assignmentId: revoking.assignment_id, decision: "revoke", reason },
              {
                onSuccess: () => {
                  setRevoking(null);
                },
              },
            );
          }}
        />
      )}
    </>
  );
}

/** Revoking an item needs a reason, which the review keeps. */
function RevokeDialog({ title, who, busy, error, onClose, onRevoke }: {
  title: string;
  who: ReactNode;
  busy: boolean;
  error: unknown;
  onClose: () => void;
  onRevoke: (reason: string) => void;
}) {
  const [reason, setReason] = useState("");
  return (
    <Modal opened onClose={onClose} title={title} closeButtonProps={{ "aria-label": t("app.close") }} size="lg">
      <Stack gap="md">
        <Text size="sm" fw={600}>
          {who}
        </Text>
        <Textarea
          id="revoke-reason"
          label={t("reviews.reason")}
          description={t("reviews.reasonHelp")}
          value={reason}
          autosize
          minRows={3}
          data-autofocus
          onChange={(event) => {
            setReason(event.currentTarget.value);
          }}
        />
        {error !== null && <ProblemNotice error={error} />}
        <Group justify="flex-end" gap="sm">
          <Button variant="default" onClick={onClose}>
            {t("journal.confirm.back")}
          </Button>
          <Button
            color="red"
            disabled={reason.trim() === ""}
            loading={busy}
            onClick={() => {
              onRevoke(reason.trim());
            }}
          >
            {t("reviews.revoke")}
          </Button>
        </Group>
      </Stack>
    </Modal>
  );
}

/** Stage 13a: the review's roles granted to groups: kept or revoked as a person's are, by a reviewer of the scope who
 * isn't in the group. */
export function GroupItems({ review }: { review: AccessReview }) {
  const { decideGroup } = useAccessReviewChanges();
  const [revoking, setRevoking] = useState<AccessReviewGroupItem | null>(null);
  if (review.group_items.length === 0) return null;
  return (
    <Panel title={t("reviews.groupItems")}>
      <Stack gap="sm">
        <Text size="sm" c="dimmed">
          {t("reviews.groupItems.intro")}
        </Text>
        <RecordTable
          label={t("reviews.groupItems")}
          rows={review.group_items}
          rowKey={(item) => item.assignment_id}
          columns={[
            { key: "group", header: t("groups.col.group"), cell: (item) => item.group },
            { key: "role", header: t("access.col.role"), cell: (item) => item.role },
            { key: "scope", header: t("access.col.scope"), cell: (item) => item.scope },
            { key: "members", header: t("groups.col.members"), numeric: true, cell: (item) => item.members_known },
            { key: "decision", header: t("reviews.col.decision"), cell: (item) => <Decision item={item} /> },
            {
              key: "actions",
              header: t("reviews.col.actions"),
              cell: (item) =>
                item.may_decide && (
                  <DecideButtons
                    named={`${item.group} ${item.role} ${item.scope}`}
                    busy={decideGroup.isPending}
                    onKeep={() => {
                      decideGroup.mutate({ reviewId: review.review_id, assignmentId: item.assignment_id, decision: "keep" });
                    }}
                    onRevoke={() => {
                      setRevoking(item);
                    }}
                  />
                ),
            },
          ]}
        />
        {decideGroup.error !== null && <ProblemNotice error={decideGroup.error} />}
      </Stack>
      {revoking !== null && (
        <RevokeDialog
          title={t("reviews.revokeTitle", { role: revoking.role, scope: revoking.scope })}
          who={revoking.group}
          busy={decideGroup.isPending}
          error={decideGroup.error}
          onClose={() => {
            setRevoking(null);
          }}
          onRevoke={(reason) => {
            decideGroup.mutate(
              { reviewId: review.review_id, assignmentId: revoking.assignment_id, decision: "revoke", reason },
              {
                onSuccess: () => {
                  setRevoking(null);
                },
              },
            );
          }}
        />
      )}
    </Panel>
  );
}
