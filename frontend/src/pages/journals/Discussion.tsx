// A journal's comments and links (Stage 16d-1). Anyone who may read the journal comments on it, at any status, and a
// comment stays as written. Its preparer adds https links while it is a draft, as attachments are, and each opens in
// a new tab without the app as its referrer.

import { Anchor, Button, Group, Stack, Text, TextInput, Textarea } from "@mantine/core";
import { useState } from "react";

import { useAddComment, useJournalComments, useJournalLinks, useLinkChanges } from "../../api/queries";
import type { Journal } from "../../api/types";
import { Loading, PersonName, ProblemNotice } from "../../components/common";
import { formatDateTime } from "../../i18n/format";
import { t } from "../../i18n/i18n";
import { Empty, Panel } from "../../ui/page";
import { hostOf, isHttpsLink } from "./links";

const MAX_COMMENT = 4000;

export function Comments({ journal }: { journal: Journal }) {
  const comments = useJournalComments(journal.journal_id);
  const add = useAddComment(journal.journal_id);
  const [body, setBody] = useState("");
  const items = comments.data?.items ?? [];
  return (
    <Panel title={t("journal.comments.title")}>
      <Stack gap="sm">
        {comments.isPending ? (
          <Loading />
        ) : comments.isError ? (
          <ProblemNotice error={comments.error} onRetry={() => void comments.refetch()} />
        ) : items.length === 0 ? (
          <Empty>{t("journal.comments.none")}</Empty>
        ) : (
          <Stack gap="sm" component="ol" style={{ listStyle: "none", margin: 0, padding: 0 }}>
            {items.map((c) => (
              <li key={c.comment_id}>
                <Text size="xs" c="dimmed">
                  <PersonName id={c.author} /> · {formatDateTime(c.created_at)}
                </Text>
                <Text size="sm" style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>
                  {c.body}
                </Text>
              </li>
            ))}
          </Stack>
        )}
        {comments.data !== undefined && comments.data.total > items.length && (
          <Text size="xs" c="dimmed">
            {t("journal.comments.more", { shown: items.length, total: comments.data.total })}
          </Text>
        )}
        <Textarea
          label={t("journal.comments.label")}
          description={t("journal.comments.help")}
          value={body}
          maxLength={MAX_COMMENT}
          autosize
          minRows={2}
          onChange={(event) => {
            setBody(event.currentTarget.value);
          }}
        />
        <Group justify="flex-end">
          <Button
            size="xs"
            disabled={body.trim() === "" || add.isPending}
            loading={add.isPending}
            onClick={() => {
              add.mutate(body, {
                onSuccess: () => {
                  setBody("");
                },
              });
            }}
          >
            {t("journal.comments.add")}
          </Button>
        </Group>
        {add.isError && <ProblemNotice error={add.error} />}
      </Stack>
    </Panel>
  );
}

export function Links({ journal }: { journal: Journal }) {
  const links = useJournalLinks(journal.journal_id);
  const { add, remove } = useLinkChanges(journal.journal_id);
  const canChange = journal.allowed_actions.includes("attach"); // the preparer, on a draft: as attachments are
  const [url, setUrl] = useState("");
  const [label, setLabel] = useState("");
  const live = (links.data?.items ?? []).filter((link) => link.removed_at === null);
  if (!canChange && links.isSuccess && live.length === 0) return null; // nothing to show, nothing to add
  const ready = isHttpsLink(url) && label.trim() !== "";
  return (
    <Panel title={t("journal.links.title")}>
      <Stack gap="sm">
        {links.isPending ? (
          <Loading />
        ) : links.isError ? (
          <ProblemNotice error={links.error} onRetry={() => void links.refetch()} />
        ) : live.length === 0 ? (
          <Empty>{t("journal.links.none")}</Empty>
        ) : (
          <Stack gap={6} component="ul" style={{ listStyle: "none", margin: 0, padding: 0 }}>
            {live.map((link) => (
              <Group key={link.link_id} component="li" gap="xs" wrap="nowrap">
                <Anchor
                  href={link.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  size="sm"
                  fw={600}
                  aria-label={t("journal.links.opens", { label: link.label })}
                >
                  {link.label}
                </Anchor>
                <Text size="sm" c="dimmed" truncate>
                  {hostOf(link.url)}
                </Text>
                {canChange && (
                  <Button
                    variant="subtle"
                    color="red"
                    size="compact-xs"
                    ml="auto"
                    aria-label={t("journal.links.removeLabel", { label: link.label })}
                    onClick={() => {
                      remove.mutate(link.link_id);
                    }}
                  >
                    {t("journal.links.remove")}
                  </Button>
                )}
              </Group>
            ))}
          </Stack>
        )}
        {canChange && (
          <Stack gap="xs">
            <TextInput
              label={t("journal.links.url")}
              description={t("journal.links.urlHelp")}
              value={url}
              maxLength={2000}
              onChange={(event) => {
                setUrl(event.currentTarget.value.trim());
              }}
            />
            <TextInput
              label={t("journal.links.label")}
              value={label}
              maxLength={200}
              onChange={(event) => {
                setLabel(event.currentTarget.value);
              }}
            />
            <Group justify="space-between">
              <Text size="xs" c="dimmed">
                {t("journal.links.help")}
              </Text>
              <Button
                size="xs"
                variant="light"
                disabled={!ready || add.isPending}
                loading={add.isPending}
                onClick={() => {
                  add.mutate(
                    { url, label: label.trim() },
                    {
                      onSuccess: () => {
                        setUrl("");
                        setLabel("");
                      },
                    },
                  );
                }}
              >
                {t("journal.links.add")}
              </Button>
            </Group>
          </Stack>
        )}
        {add.isError && <ProblemNotice error={add.error} />}
        {remove.isError && <ProblemNotice error={remove.error} />}
      </Stack>
    </Panel>
  );
}
