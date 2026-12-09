// Access reviews (Stage 11a): every role assignment in scope, kept or revoked by someone accountable for it. A
// platform administrator opens and closes a review; an entity's controller decides its items, and nobody decides
// their own access (the server's rules).

import {
  Button,
  Checkbox,
  InlineNotification,
  Modal,
  Table,
  TableBody,
  TableCell,
  TableContainer,
  TableHead,
  TableHeader,
  TableRow,
  Tag,
  TextArea,
  TextInput,
} from "@carbon/react";
import { Add } from "@carbon/icons-react";
import { useState } from "react";
import { Link, useParams } from "react-router";

import { useAccessReview, useAccessReviewChanges, useAccessReviews } from "../../api/queries";
import type { AccessReview, AccessReviewGroupItem, AccessReviewItem } from "../../api/types";
import { useWorkspace } from "../../app/workspace";
import { Loading, PageHeader, PersonName, ProblemNotice } from "../../components/common";
import { Pager, usePager, type PagerState } from "../../components/Pager";
import { formatDate, formatDateTime } from "../../i18n/format";
import { t } from "../../i18n/i18n";
import { LeaverTag } from "./Leavers";

const GLOBAL = "GLOBAL";

export function AccessReviewsPage() {
  const workspace = useWorkspace();
  const reviews = useAccessReviews();
  const [opening, setOpening] = useState(false);
  if (!workspace.can("access.read")) {
    return <PageHeader title={t("reviews.title")} subtitle={t("reviews.notAllowed")} />;
  }
  const items = reviews.data?.items ?? [];
  const mayOpen = workspace.can("access.grant", GLOBAL) && !items.some((r) => r.status === "open");
  return (
    <>
      <PageHeader
        title={t("reviews.title")}
        subtitle={t("reviews.intro")}
        actions={
          mayOpen && (
            <Button
              renderIcon={Add}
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
        <p className="empty-state">{t("reviews.empty")}</p>
      ) : (
        <TableContainer>
          <Table size="md" aria-label={t("reviews.title")}>
            <TableHead>
              <TableRow>
                <TableHeader>{t("reviews.col.review")}</TableHeader>
                <TableHeader>{t("reviews.col.scopes")}</TableHeader>
                <TableHeader>{t("reviews.col.due")}</TableHeader>
                <TableHeader>{t("reviews.col.status")}</TableHeader>
                <TableHeader>{t("reviews.col.items")}</TableHeader>
              </TableRow>
            </TableHead>
            <TableBody>
              {items.map((r) => (
                <TableRow key={r.review_id}>
                  <TableCell>
                    <Link to={`/admin/access-reviews/${r.review_id}`}>
                      {t("reviews.openedOn", { when: formatDateTime(r.opened_at) })}
                    </Link>
                  </TableCell>
                  <TableCell>{r.scopes.join(", ")}</TableCell>
                  <TableCell>{formatDate(r.due_on)}</TableCell>
                  <TableCell>
                    <Tag type={r.status === "open" ? "blue" : "gray"}>
                      {r.status === "open" ? t("reviews.status.open") : t("reviews.status.closed")}
                    </Tag>
                  </TableCell>
                  <TableCell>
                    {r.status === "closed"
                      ? t("reviews.revokedOf", { revoked: r.revoked ?? 0, count: r.item_count })
                      : r.item_count}
                  </TableCell>
                </TableRow>
              ))}
            </TableBody>
          </Table>
        </TableContainer>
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
    <Modal
      open
      modalHeading={t("reviews.open")}
      primaryButtonText={t("reviews.open")}
      secondaryButtonText={t("journal.confirm.back")}
      primaryButtonDisabled={scopes.length === 0 || due === "" || open.isPending}
      onRequestClose={onDone}
      onRequestSubmit={() => {
        open.mutate({ scopes, due_on: due }, { onSuccess: onDone });
      }}
    >
      <fieldset className="cds--fieldset">
        <legend className="cds--label">{t("reviews.scopes")}</legend>
        {[...entities, GLOBAL].map((scope) => (
          <Checkbox
            key={scope}
            id={`scope-${scope}`}
            labelText={scope === GLOBAL ? t("reviews.global") : scope}
            checked={scopes.includes(scope)}
            onChange={(_, { checked }) => {
              setScopes(checked ? [...scopes, scope] : scopes.filter((s) => s !== scope));
            }}
          />
        ))}
      </fieldset>
      <TextInput
        id="review-due"
        type="date"
        labelText={t("reviews.dueOn")}
        value={due}
        onChange={(e) => {
          setDue(e.target.value);
        }}
      />
      {open.error !== null && <ProblemNotice error={open.error} lowContrast />}
    </Modal>
  );
}

/** One review: its items, the decisions the caller may make, and, for an administrator, closing it. Stage 12a: the
items a page at a time, or only those still to decide. */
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
        actions={
          mayClose && (
            <Button
              kind="danger"
              disabled={r.undecided > 0 || close.isPending}
              onClick={() => {
                close.mutate(r.review_id);
              }}
            >
              {t("reviews.close")}
            </Button>
          )
        }
      />
      {mayClose && r.undecided > 0 && (
        <InlineNotification kind="info" lowContrast hideCloseButton title={t("reviews.closeWaits", { count: r.undecided })} />
      )}
      {close.error !== null && <ProblemNotice error={close.error} lowContrast />}
      <Checkbox
        id="review-undecided"
        labelText={t("reviews.undecidedOnly")}
        checked={undecided}
        onChange={(_event, { checked }) => {
          setUndecided(checked);
        }}
      />
      <Items review={r} />
      <ReviewPager pager={pager} review={review.data} busy={review.isPlaceholderData} />
      <GroupItems review={r} />
    </>
  );
}

function ReviewPager({ pager, review, busy }: { pager: PagerState; review: AccessReview; busy: boolean }) {
  return <Pager pager={pager} nextCursor={review.next_cursor} busy={busy} />;
}

function Items({ review }: { review: AccessReview }) {
  const [revoking, setRevoking] = useState<AccessReviewItem | null>(null);
  const { decide } = useAccessReviewChanges();
  if (review.items.length === 0) return <p className="empty-state">{t("reviews.noItems")}</p>;
  return (
    <>
      <TableContainer>
        <Table size="md" aria-label={t("reviews.items")}>
          <TableHead>
            <TableRow>
              <TableHeader>{t("access.col.person")}</TableHeader>
              <TableHeader>{t("access.col.role")}</TableHeader>
              <TableHeader>{t("access.col.scope")}</TableHeader>
              <TableHeader>{t("access.col.granted")}</TableHeader>
              <TableHeader>{t("reviews.col.decision")}</TableHeader>
              <TableHeader>{t("reviews.col.actions")}</TableHeader>
            </TableRow>
          </TableHead>
          <TableBody>
            {review.items.map((item) => (
              <TableRow key={item.assignment_id}>
                <TableCell>
                  <PersonName id={item.user_id} /> <LeaverTag item={item} />
                  {item.leaver !== null && item.last_groups.length > 0 && (
                    <span className="secondary-text"> {t("leavers.lastGroups", { groups: item.last_groups.join(", ") })}</span>
                  )}
                </TableCell>
                <TableCell>{item.role}</TableCell>
                <TableCell>{item.scope}</TableCell>
                <TableCell>{formatDateTime(item.granted_at)}</TableCell>
                <TableCell>
                  {item.decision === null ? (
                    <Tag type="warm-gray">{t("reviews.undecided")}</Tag>
                  ) : (
                    <>
                      <Tag type={item.decision === "keep" ? "green" : "red"}>
                        {item.decision === "keep" ? t("reviews.decision.keep") : t("reviews.decision.revoke")}
                      </Tag>
                      <span className="secondary-text">
                        {" "}
                        <PersonName id={item.decided_by} />
                        {item.reason !== null && `: ${item.reason}`}
                      </span>
                    </>
                  )}
                </TableCell>
                <TableCell>
                  {item.may_decide && (
                    <div className="row-actions">
                      <Button
                        kind="tertiary"
                        size="sm"
                        disabled={decide.isPending}
                        onClick={() => {
                          decide.mutate({ reviewId: review.review_id, assignmentId: item.assignment_id, decision: "keep" });
                        }}
                      >
                        {t("reviews.keep")}
                        <span className="cds--visually-hidden"> {`${item.user_id} ${item.role} ${item.scope}`}</span>
                      </Button>
                      <Button
                        kind="ghost"
                        size="sm"
                        disabled={decide.isPending}
                        onClick={() => {
                          setRevoking(item);
                        }}
                      >
                        {t("reviews.revoke")}
                        <span className="cds--visually-hidden"> {`${item.user_id} ${item.role} ${item.scope}`}</span>
                      </Button>
                    </div>
                  )}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </TableContainer>
      {decide.error !== null && <ProblemNotice error={decide.error} lowContrast />}
      {revoking !== null && (
        <Revoke
          review={review}
          item={revoking}
          onDone={() => {
            setRevoking(null);
          }}
        />
      )}
    </>
  );
}

function Revoke({ review, item, onDone }: { review: AccessReview; item: AccessReviewItem; onDone: () => void }) {
  const { decide } = useAccessReviewChanges();
  const [reason, setReason] = useState("");
  return (
    <Modal
      open
      danger
      modalHeading={t("reviews.revokeTitle", { role: item.role, scope: item.scope })}
      primaryButtonText={t("reviews.revoke")}
      secondaryButtonText={t("journal.confirm.back")}
      primaryButtonDisabled={reason.trim() === "" || decide.isPending}
      onRequestClose={onDone}
      onRequestSubmit={() => {
        decide.mutate(
          { reviewId: review.review_id, assignmentId: item.assignment_id, decision: "revoke", reason: reason.trim() },
          { onSuccess: onDone },
        );
      }}
    >
      <p>
        <PersonName id={item.user_id} />
      </p>
      <TextArea
        id="revoke-reason"
        labelText={t("reviews.reason")}
        helperText={t("reviews.reasonHelp")}
        value={reason}
        onChange={(e) => {
          setReason(e.target.value);
        }}
      />
      {decide.error !== null && <ProblemNotice error={decide.error} lowContrast />}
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
    <section className="journal-section" aria-labelledby="review-group-items">
      <h2 id="review-group-items" className="section-title">
        {t("reviews.groupItems")}
      </h2>
      <p className="muted">{t("reviews.groupItems.intro")}</p>
      <TableContainer>
        <Table size="md" aria-label={t("reviews.groupItems")}>
          <TableHead>
            <TableRow>
              <TableHeader>{t("groups.col.group")}</TableHeader>
              <TableHeader>{t("access.col.role")}</TableHeader>
              <TableHeader>{t("access.col.scope")}</TableHeader>
              <TableHeader className="cell-number">{t("groups.col.members")}</TableHeader>
              <TableHeader>{t("reviews.col.decision")}</TableHeader>
              <TableHeader>{t("reviews.col.actions")}</TableHeader>
            </TableRow>
          </TableHead>
          <TableBody>
            {review.group_items.map((item) => (
              <TableRow key={item.assignment_id}>
                <TableCell>{item.group}</TableCell>
                <TableCell>{item.role}</TableCell>
                <TableCell>{item.scope}</TableCell>
                <TableCell className="cell-number">{item.members_known}</TableCell>
                <TableCell>
                  {item.decision === null ? (
                    <Tag type="warm-gray">{t("reviews.undecided")}</Tag>
                  ) : (
                    <>
                      <Tag type={item.decision === "keep" ? "green" : "red"}>
                        {item.decision === "keep" ? t("reviews.decision.keep") : t("reviews.decision.revoke")}
                      </Tag>
                      <span className="secondary-text">
                        {" "}
                        <PersonName id={item.decided_by} />
                        {item.reason !== null && `: ${item.reason}`}
                      </span>
                    </>
                  )}
                </TableCell>
                <TableCell>
                  {item.may_decide && (
                    <div className="row-actions">
                      <Button
                        kind="tertiary"
                        size="sm"
                        disabled={decideGroup.isPending}
                        onClick={() => {
                          decideGroup.mutate({
                            reviewId: review.review_id,
                            assignmentId: item.assignment_id,
                            decision: "keep",
                          });
                        }}
                      >
                        {t("reviews.keep")}
                        <span className="cds--visually-hidden"> {`${item.group} ${item.role} ${item.scope}`}</span>
                      </Button>
                      <Button
                        kind="ghost"
                        size="sm"
                        disabled={decideGroup.isPending}
                        onClick={() => {
                          setRevoking(item);
                        }}
                      >
                        {t("reviews.revoke")}
                        <span className="cds--visually-hidden"> {`${item.group} ${item.role} ${item.scope}`}</span>
                      </Button>
                    </div>
                  )}
                </TableCell>
              </TableRow>
            ))}
          </TableBody>
        </Table>
      </TableContainer>
      {decideGroup.error !== null && <ProblemNotice error={decideGroup.error} lowContrast />}
      {revoking !== null && (
        <RevokeGroup
          review={review}
          item={revoking}
          onDone={() => {
            setRevoking(null);
          }}
        />
      )}
    </section>
  );
}

function RevokeGroup({ review, item, onDone }: { review: AccessReview; item: AccessReviewGroupItem; onDone: () => void }) {
  const { decideGroup } = useAccessReviewChanges();
  const [reason, setReason] = useState("");
  return (
    <Modal
      open
      danger
      modalHeading={t("reviews.revokeTitle", { role: item.role, scope: item.scope })}
      primaryButtonText={t("reviews.revoke")}
      secondaryButtonText={t("journal.confirm.back")}
      primaryButtonDisabled={reason.trim() === "" || decideGroup.isPending}
      onRequestClose={onDone}
      onRequestSubmit={() => {
        decideGroup.mutate(
          { reviewId: review.review_id, assignmentId: item.assignment_id, decision: "revoke", reason: reason.trim() },
          { onSuccess: onDone },
        );
      }}
    >
      <p>{item.group}</p>
      <TextArea
        id="revoke-group-reason"
        labelText={t("reviews.reason")}
        helperText={t("reviews.reasonHelp")}
        value={reason}
        onChange={(e) => {
          setReason(e.target.value);
        }}
      />
      {decideGroup.error !== null && <ProblemNotice error={decideGroup.error} lowContrast />}
    </Modal>
  );
}
