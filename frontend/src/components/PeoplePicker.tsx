// A colleague, found by name, email or id as they type (Stage 9c): what granting a role, delegating approvals and
// reassigning a close task need. The server finds them, among the people the caller may see.

import { ComboBox } from "@carbon/react";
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
  const found = usePeopleSearch(query);
  const items = (found.data?.items ?? []).filter((person) => !exclude.includes(person.user_id));
  return (
    <ComboBox<Person>
      id={id}
      titleText={label}
      helperText={helper ?? t("people.searchHelp")}
      placeholder={t("people.search")}
      items={items}
      itemToString={(person) => (person ? `${person.display_name} (${person.email})` : "")}
      shouldFilterItem={() => true} // the server already searched
      onInputChange={(text) => {
        setQuery(text);
      }}
      onChange={({ selectedItem }) => {
        onChange(selectedItem ?? null);
      }}
    />
  );
}
