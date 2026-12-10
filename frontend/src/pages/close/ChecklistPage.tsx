// The close checklist (Stage 9b; Closewise's design since Stage 14): a period's tasks as a board, from preparing to
// review to done. A task opens its instructions, evidence and history, with the actions open to the signed-in person,
// by role and status.

import { Calendar, UserAvatar } from "@carbon/icons-react";
import {
  Alert,
  Badge,
  Blockquote,
  Button,
  Group,
  Modal,
  Paper,
  Progress,
  SimpleGrid,
  Stack,
  Text,
  Textarea,
  Timeline,
  Title,
  UnstyledButton,
} from "@mantine/core";
import { useState } from "react";

import type { TaskVerb } from "../../api/endpoints";
import { stringifyJson } from "../../api/json";
import { isApiError } from "../../api/problem";
import { useChecklist, useChecklistChanges, usePeriods, useTask } from "../../api/queries";
import type { CloseTask, Person, TaskEvent } from "../../api/types";
import { useWorkingContext, useWorkspace } from "../../app/workspace";
import { Loading, PageHeader, PersonName, ProblemNotice } from "../../components/common";
import { PeoplePicker } from "../../components/PeoplePicker";
import { formatDate, formatDateTime, formatPeriod } from "../../i18n/format";
import { t } from "../../i18n/i18n";
import { Empty, Facts, type Crumb, type Fact } from "../../ui/page";

const COLUMNS: CloseTask["status"][] = ["open", "prepared", "done"];
const CRUMBS: Crumb[] = [{ label: t("nav.module.tasks") }, { label: t("checklist.title") }];

function today(): string {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
}

export function ChecklistPage() {
  const workspace = useWorkspace();
  const periods = usePeriods(workspace.entity); // Stage 12a: the chosen entity's periods
  const { entity, period } = useWorkingContext(periods.data?.items ?? []);
  const checklist = useChecklist(entity, period);
  const [openTask, setOpenTask] = useState<string | undefined>(undefined);
  if (entity === undefined) {
    return <PageHeader title={t("checklist.title")} subtitle={t("context.pickEntity")} crumbs={CRUMBS} />;
  }
  if (period === undefined) {
    return <PageHeader title={t("checklist.title")} subtitle={t("context.pickPeriod")} crumbs={CRUMBS} />;
  }
  const name = formatPeriod(period);
  if (checklist.isPending) return <Loading />;
  if (checklist.isError) {
    if (isApiError(checklist.error) && checklist.error.status === 404) {
      return <NotGenerated entity={entity} period={period} manages={workspace.can("period.manage", entity)} />;
    }
    return <ProblemNotice error={checklist.error} onRetry={() => void checklist.refetch()} />;
  }
  const tasks = checklist.data.tasks;
  const names = new Map(tasks.map((task) => [task.task_id, task.name]));
  const summary = t("checklist.intro", { entity, period: name, done: checklist.data.done, total: tasks.length });
  return (
    <>
      <PageHeader title={t("checklist.title")} subtitle={summary} crumbs={CRUMBS} />
      <Stack gap="lg">
        <Paper withBorder radius="md" p="md" shadow="xs">
          <Stack gap={8}>
            <Group justify="space-between">
              <Text size="sm" fw={600}>
                {t("home.closeProgress")}
              </Text>
              <Text size="sm" c="dimmed">
                {checklist.data.done} / {tasks.length}
              </Text>
            </Group>
            <Progress
              value={(100 * checklist.data.done) / Math.max(tasks.length, 1)}
              size="lg"
              radius="xl"
              aria-label={summary}
            />
          </Stack>
        </Paper>
        {checklist.data.complete && (
          <Alert color="teal" variant="light">
            {t("checklist.complete")}
          </Alert>
        )}
        <SimpleGrid cols={{ base: 1, md: 3 }} spacing="md">
          {COLUMNS.map((status) => {
            const column = tasks.filter((task) => task.status === status);
            return (
              <Paper
                key={status}
                component="section"
                aria-labelledby={`column-${status}`}
                withBorder
                radius="md"
                p="md"
                bg="var(--cw-column)"
              >
                <Group justify="space-between" mb="sm">
                  <Title order={2} fz={15} fw={650} id={`column-${status}`}>
                    {t(`checklist.column.${status}`)}{" "}
                    <Text span c="dimmed" fz={15} fw={500}>
                      ({column.length})
                    </Text>
                  </Title>
                </Group>
                {column.length === 0 ? (
                  <Empty>—</Empty>
                ) : (
                  <Stack gap="sm" component="ul" style={{ listStyle: "none", margin: 0, padding: 0 }}>
                    {column.map((task) => (
                      <li key={task.task_id}>
                        <TaskCard
                          task={task}
                          waitsFor={task.depends_on.map((id) => names.get(id) ?? id)}
                          onOpen={() => {
                            setOpenTask(task.task_id);
                          }}
                        />
                      </li>
                    ))}
                  </Stack>
                )}
              </Paper>
            );
          })}
        </SimpleGrid>
      </Stack>
      {openTask !== undefined && (
        <TaskPanel
          entity={entity}
          period={period}
          taskId={openTask}
          waitsFor={(tasks.find((task) => task.task_id === openTask)?.depends_on ?? [])
            .filter((id) => tasks.find((task) => task.task_id === id)?.status !== "done")
            .map((id) => names.get(id) ?? id)}
          onClose={() => {
            setOpenTask(undefined);
          }}
        />
      )}
    </>
  );
}

function NotGenerated({ entity, period, manages }: { entity: string; period: string; manages: boolean }) {
  const { generate } = useChecklistChanges(entity, period);
  return (
    <>
      <PageHeader
        title={t("checklist.title")}
        subtitle={t("checklist.none", { entity, period: formatPeriod(period) })}
        crumbs={CRUMBS}
        actions={
          manages && (
            <Button
              loading={generate.isPending}
              onClick={() => {
                generate.mutate();
              }}
            >
              {t("checklist.generate")}
            </Button>
          )
        }
      />
      {generate.error !== null && <ProblemNotice error={generate.error} />}
    </>
  );
}

function TaskCard({ task, waitsFor, onOpen }: { task: CloseTask; waitsFor: string[]; onOpen: () => void }) {
  const overdue = task.status !== "done" && task.due_on < today();
  return (
    <UnstyledButton onClick={onOpen} className="cw-task-card" w="100%">
      <Paper withBorder radius="md" p="sm" shadow="xs">
        <Stack gap={6}>
          <Text size="sm" fw={600} lh={1.35}>
            {task.name}
          </Text>
          <Group gap={6}>
            <Badge size="sm" radius="sm" tt="none" variant="light" color={task.kind === "automatic" ? "cyan" : "gray"}>
              {task.kind === "automatic" ? t("checklist.automatic") : t("checklist.manual")}
            </Badge>
            {overdue && (
              <Badge size="sm" radius="sm" tt="none" variant="light" color="red">
                {t("checklist.overdue")}
              </Badge>
            )}
          </Group>
          <Group gap={14}>
            <Group gap={4} wrap="nowrap">
              <Calendar size={14} aria-hidden />
              <Text size="xs" c="dimmed">
                {t("checklist.due", { date: formatDate(task.due_on) })}
              </Text>
            </Group>
            <Group gap={4} wrap="nowrap">
              <UserAvatar size={14} aria-hidden />
              <Text size="xs" c="dimmed">
                {t("checklist.preparer")}:{" "}
                {task.preparer === null ? t("checklist.unassigned") : <PersonName id={task.preparer} />}
              </Text>
            </Group>
          </Group>
          {waitsFor.length > 0 && (
            <Text size="xs" c="dimmed">
              {t("checklist.dependsOn")}: {waitsFor.join(", ")}
            </Text>
          )}
        </Stack>
      </Paper>
    </UnstyledButton>
  );
}

function eventText(event: TaskEvent): string {
  return t(`checklist.event.${event.action}`);
}

type Asking = { verb: TaskVerb; field: "note" | "reason" } | null;

function TaskPanel({ entity, period, taskId, waitsFor, onClose }: {
  entity: string;
  period: string;
  taskId: string;
  waitsFor: string[]; // the names of the tasks it depends on that aren't done
  onClose: () => void;
}) {
  const workspace = useWorkspace();
  const task = useTask(entity, period, taskId);
  const { move } = useChecklistChanges(entity, period);
  const [asking, setAsking] = useState<Asking>(null);
  const [text, setText] = useState("");
  const me = workspace.me.user_id;
  const data = task.data;
  const verbs: { verb: TaskVerb; field?: "note" | "reason"; danger?: boolean }[] = [];
  if (data !== undefined) {
    // An automatic task has no preparer: whoever may prepare runs its check. Neither waits on unfinished work.
    const mayPrepare = workspace.can("close.prepare", entity) && (data.kind === "automatic" || data.preparer === me);
    if (data.status === "open" && mayPrepare && waitsFor.length === 0) {
      verbs.push(data.kind === "automatic" ? { verb: "check" } : { verb: "prepare", field: "note" });
    }
    if (data.status === "prepared" && data.reviewer === me && workspace.can("close.review", entity)) {
      verbs.push({ verb: "review", field: "note" }, { verb: "send-back", field: "reason", danger: true });
    }
    if (data.status !== "open" && workspace.can("period.manage", entity)) {
      verbs.push({ verb: "reopen", field: "reason", danger: true });
    }
  }
  const act = (verb: TaskVerb, field?: "note" | "reason", value?: string) => {
    const body = field === undefined || value === undefined || value === "" ? undefined : { [field]: value };
    move.mutate(body === undefined ? { taskId, verb } : { taskId, verb, body });
  };
  const facts: Fact[] =
    data === undefined
      ? []
      : [
          { label: t("journals.col.status"), value: t(`checklist.column.${data.status}`) },
          {
            label: t("checklist.preparer"),
            value: data.preparer === null ? t("checklist.unassigned") : <PersonName id={data.preparer} />,
          },
          {
            label: t("checklist.reviewer"),
            value: data.reviewer === null ? t("checklist.unassigned") : <PersonName id={data.reviewer} />,
          },
          { label: t("checklist.dueDate"), value: formatDate(data.due_on) },
        ];
  return (
    <Modal
      opened
      onClose={onClose}
      title={data?.name ?? t("app.loading")}
      closeButtonProps={{ "aria-label": t("app.close") }}
      size="lg"
    >
      {task.isPending ? (
        <Loading />
      ) : task.isError ? (
        <ProblemNotice error={task.error} />
      ) : (
        <Stack gap="md">
          <Facts items={facts} />
          {task.data.status === "open" && waitsFor.length > 0 && (
            <Alert color="blue" variant="light">
              {`${t("checklist.dependsOn")}: ${waitsFor.join(", ")}`}
            </Alert>
          )}
          {task.data.instructions !== "" && (
            <Stack gap={4}>
              <Title order={3} fz={14} fw={650}>
                {t("checklist.instructions")}
              </Title>
              <Text size="sm" className="prewrap">
                {task.data.instructions}
              </Text>
            </Stack>
          )}
          {task.data.evidence !== null && (
            <Stack gap={4}>
              <Title order={3} fz={14} fw={650}>
                {t("checklist.evidence")}
              </Title>
              <Facts
                items={Object.entries(task.data.evidence).map(([key, value]) => ({
                  label: key,
                  value: typeof value === "object" ? stringifyJson(value) : String(value),
                }))}
              />
            </Stack>
          )}
          {task.data.status !== "done" && workspace.can("period.manage", entity) && (
            <Reassign
              automatic={task.data.kind === "automatic"}
              busy={move.isPending}
              onReassign={(body) => {
                move.mutate({ taskId, verb: "reassign", body });
              }}
            />
          )}
          <Stack gap={6}>
            <Title order={3} fz={14} fw={650}>
              {t("checklist.history")}
            </Title>
            <Timeline active={task.data.history.length} bulletSize={12} lineWidth={2} color="teal">
              {task.data.history.map((event, i) => (
                <Timeline.Item
                  key={`${event.at}-${String(i)}`}
                  title={
                    <Text span size="sm" fw={600}>
                      {eventText(event)}
                    </Text>
                  }
                >
                  <Text size="sm" c="dimmed">
                    <PersonName id={event.actor} /> · {formatDateTime(event.at)}
                  </Text>
                  {event.note !== null && (
                    <Blockquote color="gray" p="xs" mt={6} fz="sm" radius="sm">
                      {event.note}
                    </Blockquote>
                  )}
                </Timeline.Item>
              ))}
            </Timeline>
          </Stack>
          {asking !== null && (
            <Textarea
              id="task-text"
              label={asking.field === "reason" ? t("checklist.reason") : t("checklist.note")}
              value={text}
              maxLength={asking.field === "reason" ? 2000 : 4000}
              autosize
              minRows={3}
              data-autofocus
              onChange={(event) => {
                setText(event.currentTarget.value);
              }}
            />
          )}
          {move.error !== null && <ProblemNotice error={move.error} />}
          <Group gap="sm">
            {asking !== null ? (
              <>
                <Button
                  color={asking.verb === "send-back" || asking.verb === "reopen" ? "red" : undefined}
                  disabled={move.isPending || (asking.field === "reason" && text.trim() === "")}
                  onClick={() => {
                    act(asking.verb, asking.field, text.trim());
                    setAsking(null);
                    setText("");
                  }}
                >
                  {t(`checklist.action.${asking.verb}`)}
                </Button>
                <Button
                  variant="default"
                  onClick={() => {
                    setAsking(null);
                  }}
                >
                  {t("journal.confirm.back")}
                </Button>
              </>
            ) : (
              verbs.map(({ verb, field, danger }) => (
                <Button
                  key={verb}
                  variant={danger === true ? "outline" : "filled"}
                  color={danger === true ? "red" : undefined}
                  disabled={move.isPending}
                  onClick={() => {
                    if (field === undefined) act(verb);
                    else setAsking({ verb, field });
                  }}
                >
                  {t(`checklist.action.${verb}`)}
                </Button>
              ))
            )}
          </Group>
        </Stack>
      )}
    </Modal>
  );
}

/** Give a task that isn't done a new preparer (a manual task only), a new reviewer, or both (Stage 9c). The server
 * checks that each holds the role it needs and that the reviewer isn't the preparer. */
function Reassign({ automatic, busy, onReassign }: {
  automatic: boolean;
  busy: boolean;
  onReassign: (body: { preparer?: string; reviewer?: string }) => void;
}) {
  const [preparer, setPreparer] = useState<Person | null>(null);
  const [reviewer, setReviewer] = useState<Person | null>(null);
  return (
    <Paper withBorder radius="md" p="md" component="section" aria-labelledby="reassign-title">
      <Stack gap="sm">
        <Title order={3} fz={14} fw={650} id="reassign-title">
          {t("checklist.reassign")}
        </Title>
        {!automatic && <PeoplePicker id="reassign-preparer" label={t("checklist.newPreparer")} onChange={setPreparer} />}
        <PeoplePicker id="reassign-reviewer" label={t("checklist.newReviewer")} onChange={setReviewer} />
        <Group>
          <Button
            variant="light"
            size="xs"
            disabled={busy || (preparer === null && reviewer === null)}
            onClick={() => {
              onReassign({
                ...(preparer === null ? {} : { preparer: preparer.user_id }),
                ...(reviewer === null ? {} : { reviewer: reviewer.user_id }),
              });
            }}
          >
            {t("checklist.action.reassign")}
          </Button>
        </Group>
      </Stack>
    </Paper>
  );
}
