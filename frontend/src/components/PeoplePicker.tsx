// A colleague, found by name, email or id as they type (Stage 9c; Mantine since Stage 14): what granting a role,
// delegating approvals and reassigning a close task need. The server finds them, among the people the caller may see.

import { Select } from "@mantine/core";
import { useState } from "react";

import { usePeopleSearch } from "../api/queries";
import type { Person } from "../api/types";
import { t } from "../i18n/i18n";

export function PeoplePicker({ id, label, helper, onChange, exclude = [] }: {
  id: string;
  label: string;
  helper?: string;
  onChange: (person: Person | null) => void;
  /** People not to offer, such as the caller themself. */
  exclude?: string[];
}) {
  const [query, setQuery] = useState("");
  const [chosen, setChosen] = useState<Person | null>(null);
  const found = usePeopleSearch(query);
  const people = (found.data?.items ?? []).filter((person) => !exclude.includes(person.user_id));
  // The person chosen stays a choice when a later search no longer finds them, so the field still shows them.
  const all = chosen !== null && !people.some((p) => p.user_id === chosen.user_id) ? [chosen, ...people] : people;
  const byId = new Map(all.map((person) => [person.user_id, person]));
  return (
    <Select
      id={id}
      label={label}
      description={helper ?? t("people.searchHelp")}
      placeholder={t("people.search")}
      searchable
      clearable
      data={all.map((person) => ({ value: person.user_id, label: `${person.display_name} (${person.email})` }))}
      value={chosen?.user_id ?? null}
      filter={({ options }) => options} // the server already searched
      comboboxProps={{ withinPortal: true }}
      onSearchChange={setQuery}
      onChange={(value) => {
        const person = value === null ? null : (byId.get(value) ?? null);
        setChosen(person);
        onChange(person);
      }}
    />
  );
}
