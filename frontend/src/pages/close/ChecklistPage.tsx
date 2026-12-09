// The close checklist (Stage 9b): a period's tasks as a board, from preparing to review to done. A task opens its
// instructions, evidence and history, with the actions open to the signed-in person, by role and status.

import { Button, InlineNotification, Modal, ProgressBar, Tag, TextArea } from "@carbon/react";
import { useState } from "react";

import { stringifyJson } from "../../api/json";
import { isApiError } from "../../api/problem";
import { useChecklist, useChecklistChanges, usePeriods, useTask } from "../../api/queries";
import type { CloseTask, Person, TaskEvent } from "../../api/types";
import type { TaskVerb } from "../../api/endpoints";
import { useWorkingContext, useWorkspace } from "../../app/workspace";
import { Loading, PageHeader, PersonName, ProblemNotice } from "../../components/common";
import { PeoplePicker } from "../../components/PeoplePicker";
import { formatDate, formatDateTime, formatPeriod } from "../../i18n/format";
import { t } from "../../i18n/i18n";

const COLUMNS: CloseTask["status"][] = ["open", "prepared", "done"];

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
  if (entity === undefined) return <PageHeader title={t("checklist.title")} subtitle={t("context.pickEntity")} />;
  if (period === undefined) return <PageHeader title={t("checklist.title")} subtitle={t("context.pickPeriod")} />;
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
  return (
    <>
      <PageHeader
        title={t("checklist.title")}
        subtitle={t("checklist.intro", { entity, period: name, done: checklist.data.done, total: tasks.length })}
      />
      <ProgressBar
        label={t("checklist.intro", { entity, period: name, done: checklist.data.done, total: tasks.length })}
        hideLabel
        value={checklist.data.done}
        max={Math.max(tasks.length, 1)}
        status={checklist.data.complete ? "finished" : "active"}
      />
      {checklist.data.complete && (
        <InlineNotification kind="success" lowContrast hideCloseButton title={t("checklist.complete")} />
      )}
      <div className="board">
        {COLUMNS.map((status) => {
          const column = tasks.filter((task) => task.status === status);
          return (
            <section key={status} className="board__column" aria-labelledby={`column-${status}`}>
              <h2 id={`column-${status}`} className="board__title">
                {t(`checklist.column.${status}`)} <span className="muted">({column.length})</span>
              </h2>
              <ul className="board__cards">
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
              </ul>
            </section>
          );
        })}
      </div>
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
        actions={
          manages && (
            <Button
              disabled={generate.isPending}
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
    <button type="button" className="task-card" onClick={onOpen}>
      <span className="task-card__name">{task.name}</span>
      <span className="task-card__tags">
        <Tag size="sm" type={task.kind === "automatic" ? "teal" : "gray"}>
          {task.kind === "automatic" ? t("checklist.automatic") : t("checklist.manual")}
        </Tag>
        {overdue && (
          <Tag size="sm" type="red">
            {t("checklist.overdue")}
          </Tag>
        )}
      </span>
      <span className="task-card__meta">{t("checklist.due", { date: formatDate(task.due_on) })}</span>
      <span className="task-card__meta">
        {t("checklist.preparer")}: {task.preparer === null ? t("checklist.unassigned") : <PersonName id={task.preparer} />}
      </span>
      {waitsFor.length > 0 && (
        <span className="task-card__meta">
          {t("checklist.dependsOn")}: {waitsFor.join(", ")}
        </span>
      )}
    </button>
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
  return (
    <Modal open passiveModal size="md" modalHeading={data?.name ?? t("app.loading")} onRequestClose={onClose}>
      {task.isPending ? (
        <Loading />
      ) : task.isError ? (
        <ProblemNotice error={task.error} />
      ) : (
        <div className="task-panel">
          <dl className="facts">
            <div className="facts__row">
              <dt>{t("journals.col.status")}</dt>
              <dd>{t(`checklist.column.${task.data.status}`)}</dd>
            </div>
            <div className="facts__row">
              <dt>{t("checklist.preparer")}</dt>
              <dd>{task.data.preparer === null ? t("checklist.unassigned") : <PersonName id={task.data.preparer} />}</dd>
            </div>
            <div className="facts__row">
              <dt>{t("checklist.reviewer")}</dt>
              <dd>{task.data.reviewer === null ? t("checklist.unassigned") : <PersonName id={task.data.reviewer} />}</dd>
            </div>
            <div className="facts__row">
              <dt>{t("journal.date")}</dt>
              <dd>{t("checklist.due", { date: formatDate(task.data.due_on) })}</dd>
            </div>
          </dl>
          {task.data.status === "open" && waitsFor.length > 0 && (
            <InlineNotification
              kind="info"
              lowContrast
              hideCloseButton
              title={`${t("checklist.dependsOn")}: ${waitsFor.join(", ")}`}
            />
          )}
          {task.data.instructions !== "" && (
            <section>
              <h3 className="section-title">{t("checklist.instructions")}</h3>
              <p className="prewrap">{task.data.instructions}</p>
            </section>
          )}
          {task.data.evidence !== null && (
            <section>
              <h3 className="section-title">{t("checklist.evidence")}</h3>
              <dl className="facts">
                {Object.entries(task.data.evidence).map(([key, value]) => (
                  <div className="facts__row" key={key}>
                    <dt>{key}</dt>
                    <dd>{typeof value === "object" ? stringifyJson(value) : String(value)}</dd>
                  </div>
                ))}
              </dl>
            </section>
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
          <section>
            <h3 className="section-title">{t("checklist.history")}</h3>
            <ol className="timeline">
              {task.data.history.map((event, i) => (
                <li key={`${event.at}-${String(i)}`}>
                  <span className="timeline__what">{eventText(event)}</span> <PersonName id={event.actor} />
                  <span className="muted"> · {formatDateTime(event.at)}</span>
                  {event.note !== null && <blockquote className="timeline__reason">{event.note}</blockquote>}
                </li>
              ))}
            </ol>
          </section>
          {asking !== null && (
            <TextArea
              id="task-text"
              labelText={asking.field === "reason" ? t("checklist.reason") : t("checklist.note")}
              value={text}
              maxLength={asking.field === "reason" ? 2000 : 4000}
              onChange={(e) => {
                setText(e.target.value);
              }}
            />
          )}
          {move.error !== null && <ProblemNotice error={move.error} lowContrast />}
          <div className="form-actions">
            {asking !== null ? (
              <>
                <Button
                  kind={asking.verb === "send-back" || asking.verb === "reopen" ? "danger" : "primary"}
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
                  kind="ghost"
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
                  kind={danger === true ? "danger--tertiary" : "primary"}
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
          </div>
        </div>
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
    <section className="reassign">
      <h3 className="section-title">{t("checklist.reassign")}</h3>
      {!automatic && <PeoplePicker id="reassign-preparer" label={t("checklist.newPreparer")} onChange={setPreparer} />}
      <PeoplePicker id="reassign-reviewer" label={t("checklist.newReviewer")} onChange={setReviewer} />
      <Button
        kind="tertiary"
        size="sm"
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
    </section>
  );
}
