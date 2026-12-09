// The theme: light (Carbon White), dark (Carbon Gray 100), or the system's choice, kept as a UI preference.

import { Theme } from "@carbon/react";
import { createContext, useContext, useEffect, useState, type ReactNode } from "react";

import { preferences, type ThemeChoice } from "./preferences";

const Context = createContext<[ThemeChoice, (choice: ThemeChoice) => void]>(["system", () => undefined]);

export const useThemeChoice = () => useContext(Context);

function systemDark(): boolean {
  return typeof matchMedia === "function" && matchMedia("(prefers-color-scheme: dark)").matches;
}

export function AppTheme({ children }: { children: ReactNode }) {
  const [choice, setChoice] = useState<ThemeChoice>(preferences.theme());
  const [dark, setDark] = useState(systemDark());
  useEffect(() => {
    if (typeof matchMedia !== "function") return undefined;
    const query = matchMedia("(prefers-color-scheme: dark)");
    const update = () => {
      setDark(query.matches);
    };
    query.addEventListener("change", update);
    return () => {
      query.removeEventListener("change", update);
    };
  }, []);
  const theme = choice === "dark" || (choice === "system" && dark) ? "g100" : "white";
  useEffect(() => {
    document.documentElement.dataset.theme = theme;
  }, [theme]);
  const choose = (next: ThemeChoice) => {
    preferences.setTheme(next);
    setChoice(next);
  };
  return (
    <Context.Provider value={[choice, choose]}>
      <Theme theme={theme} className="app-theme">
        {children}
      </Theme>
    </Context.Provider>
  );
}
