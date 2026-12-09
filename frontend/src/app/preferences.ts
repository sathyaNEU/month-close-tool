// UI preferences: the only things the UI keeps in the browser (plan decision 5). Never data, never tokens.

export type ThemeChoice = "light" | "dark" | "system";

const PREFIX = "close.ui.";

function read(name: string): string | null {
  try {
    return localStorage.getItem(PREFIX + name);
  } catch {
    return null; // storage can be refused (private windows, policies): preferences are then not kept
  }
}

function write(name: string, value: string | null): void {
  try {
    if (value === null) localStorage.removeItem(PREFIX + name);
    else localStorage.setItem(PREFIX + name, value);
  } catch {
    // as above
  }
}

export const preferences = {
  theme: (): ThemeChoice => {
    const value = read("theme");
    return value === "light" || value === "dark" ? value : "system";
  },
  setTheme: (choice: ThemeChoice) => {
    write("theme", choice === "system" ? null : choice);
  },
  entity: (): string | null => read("entity"),
  setEntity: (entity: string | null) => {
    write("entity", entity);
  },
  period: (): string | null => read("period"),
  setPeriod: (period: string | null) => {
    write("period", period);
  },
};
