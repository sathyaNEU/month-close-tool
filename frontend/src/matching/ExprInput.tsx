// An expression in the builders (Stage 15c): its text form, read as it is typed, with a picker for the fields the side
// (or the landing table) has. What doesn't read says where it stops; the builder saves only what reads.

import { ActionIcon, Menu, ScrollArea, TextInput } from "@mantine/core";
import { useEffect, useState } from "react";

import { t } from "../i18n/i18n";
import { Add } from "../ui/icons";
import { type Expr, ExprSyntaxError, parseExpr, printExpr } from "./expr";

export interface ExprInputProps {
  id: string;
  label: string;
  value: Expr | null | undefined;
  /** Called with each expression that reads, or null when an optional one is emptied. */
  onChange: (expr: Expr | null) => void;
  /** Whether the text reads, so the builder can hold saving while something doesn't. */
  onValidity: (id: string, ok: boolean) => void;
  fields: readonly string[];
  optional?: boolean;
  description?: string;
  error?: string | undefined;
  /** Name the input for assistive technology only, where a table's row already labels it on screen. */
  hideLabel?: boolean;
}

export function ExprInput({
  id,
  label,
  value,
  onChange,
  onValidity,
  fields,
  optional = false,
  description,
  error,
  hideLabel = false,
}: ExprInputProps) {
  const printed = value === null || value === undefined ? "" : printExpr(value);
  const [text, setText] = useState(printed);
  const [problem, setProblem] = useState<string | null>(null);
  // The expression the text last stood for. When the value changes from outside (a rule moved, the JSON was used, the
  // condition's kind changed), the text starts again from it; what the person typed themself is left as typed.
  const [synced, setSynced] = useState(printed);
  if (printed !== synced) {
    setSynced(printed);
    setText(printed);
    setProblem(null);
  }
  useEffect(() => {
    onValidity(id, problem === null);
    return () => {
      onValidity(id, true); // gone, or about to say again: it holds nothing up any more
    };
  }, [id, problem, onValidity]);
  const take = (next: string) => {
    setText(next);
    if (next.trim() === "" && optional) {
      setProblem(null);
      setSynced("");
      onChange(null);
      return;
    }
    try {
      const expr = parseExpr(next);
      setProblem(null);
      setSynced(printExpr(expr));
      onChange(expr);
    } catch (thrown) {
      setProblem(thrown instanceof ExprSyntaxError ? thrown.message : String(thrown));
    }
  };
  return (
    <TextInput
      id={id}
      label={hideLabel ? undefined : label}
      aria-label={hideLabel ? label : undefined}
      description={description}
      value={text}
      error={problem ?? error}
      required={!optional}
      styles={{ input: { fontFamily: "var(--mantine-font-family-monospace)", fontSize: 13 } }}
      onChange={(event) => {
        take(event.currentTarget.value);
      }}
      rightSectionWidth={36}
      rightSection={
        fields.length > 0 && (
          <Menu position="bottom-end" withinPortal shadow="md">
            <Menu.Target>
              <ActionIcon variant="subtle" aria-label={t("matching.builder.pickField", { label })}>
                <Add size={16} />
              </ActionIcon>
            </Menu.Target>
            <Menu.Dropdown>
              <ScrollArea.Autosize mah={280} type="auto">
                {fields.map((field) => (
                  <Menu.Item
                    key={field}
                    className="column-name"
                    onClick={() => {
                      take(field);
                    }}
                  >
                    {field}
                  </Menu.Item>
                ))}
              </ScrollArea.Autosize>
            </Menu.Dropdown>
          </Menu>
        )
      }
    />
  );
}
