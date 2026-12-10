// The theme (Stage 14): Closewise's, light or dark or the system's choice, kept as a UI preference. Mantine draws the
// product; until every page has moved to it (14c), Carbon's theme still wraps the pages that use Carbon's components.

import { Theme } from "@carbon/react";
import { MantineProvider } from "@mantine/core";
import { Notifications } from "@mantine/notifications";
import { createContext, useContext, useEffect, useState, type ReactNode } from "react";

import { cssVariables, theme } from "./brand";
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
  const scheme = choice === "dark" || (choice === "system" && dark) ? "dark" : "light";
  const carbon = scheme === "dark" ? "g100" : "white"; // Carbon's theme, for the pages still on it (until 14c)
  useEffect(() => {
    document.documentElement.dataset.theme = carbon;
  }, [carbon]);
  const choose = (next: ThemeChoice) => {
    preferences.setTheme(next);
    setChoice(next);
  };
  return (
    <Context.Provider value={[choice, choose]}>
      <MantineProvider theme={theme} cssVariablesResolver={cssVariables} forceColorScheme={scheme}>
        <Notifications position="top-right" />
        <Theme theme={carbon} className="app-theme">
          {children}
        </Theme>
      </MantineProvider>
    </Context.Provider>
  );
}
